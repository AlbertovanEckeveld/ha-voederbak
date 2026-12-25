"""Connection with one feeder over MQTT."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
import logging
import time
from typing import Any
from uuid import uuid4

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .protocol import (
    AVAILABILITY,
    COMMAND,
    COMMAND_RESULT,
    CONFIG_SET,
    CONFIG_STATE,
    EVENT,
    EVENT_ACK,
    INFO,
    ONLINE,
    RESULT_TIMEOUT,
    STATE,
    Action,
    CommandResult,
    Event,
    EventType,
    Flap,
    Info,
    ProtocolError,
    Settings,
    State,
    UnsupportedProtocolError,
    build_command,
    build_config,
    build_event_ack,
    parse_command_result,
    parse_config,
    parse_event,
    parse_info,
    parse_state,
    topic,
)

_LOGGER = logging.getLogger(__name__)

INFO_TIMEOUT = 10
# An event that arrives later than this happened while the connection was lost.
DELAYED_AFTER = 30
REJECT_REASONS = {
    "busy",
    "emergency_stop",
    "expired",
    "fault",
    "invalid",
    "no_time",
    "unknown_feeding",
}
CONFIG_REJECT_REASONS = {"invalid", "invalid_schedule", "overlap", "stale_revision"}

type VoederbakConfigEntry = ConfigEntry[Feeder]


def event_store(hass: HomeAssistant, device_id: str) -> Store[dict[str, Any]]:
    """Return the storage of the last event that was handled."""
    return Store(hass, 1, f"{DOMAIN}.{device_id}")


class Feeder:
    """Follow the status of a feeder and send it commands."""

    info: Info

    def __init__(self, hass: HomeAssistant, entry: VoederbakConfigEntry) -> None:
        """Prepare the connection."""
        assert entry.unique_id is not None
        self.id = entry.unique_id
        self.state: State | None = None
        self.settings: Settings | None = None
        self._hass = hass
        self._entry = entry
        self._online = False
        self._info: asyncio.Future[Info] = hass.loop.create_future()
        self._listeners: set[CALLBACK_TYPE] = set()
        self._pending: dict[str, asyncio.Future[CommandResult]] = {}
        self._event_listeners: set[Callable[[Event], None]] = set()
        self._store = event_store(hass, entry.unique_id)
        self._events_started = False
        self._log_id: str | None = None
        self._last_seq = 0
        # First movements during the last time without connection.
        self.first_opened: int | None = None
        self.first_closed: int | None = None
        self.moved_while_away = False
        self._ack_wanted = False
        self._ack_running = False
        self._config_lock = asyncio.Lock()
        # Revision that was sent, and why it was refused or None if accepted.
        self._sent_config: tuple[int, asyncio.Future[str | None]] | None = None

    @property
    def available(self) -> bool:
        """Return whether the feeder is connected and its status is known."""
        return self._online and self.state is not None

    @property
    def flaps(self) -> dict[int, Flap]:
        """Return the status per flap."""
        return self.state.flaps if self.state else {}

    async def async_connect(self) -> None:
        """Subscribe and wait until the feeder has introduced itself.

        Raises TimeoutError or UnsupportedProtocolError.
        """
        for name, handler in (
            (COMMAND_RESULT, self._on_command_result),
            (CONFIG_STATE, self._on_config),
            (STATE, self._on_state),
            (AVAILABILITY, self._on_availability),
            (INFO, self._on_info),
        ):
            self._entry.async_on_unload(
                await mqtt.async_subscribe(
                    self._hass, topic(self.id, name), handler, qos=1
                )
            )
        self._entry.async_on_unload(
            mqtt.async_subscribe_connection_status(self._hass, self._on_connection)
        )
        async with asyncio.timeout(INFO_TIMEOUT):
            self.info = await self._info

    async def async_start_events(self) -> None:
        """Receive events, also those from before Home Assistant started.

        Call this when the entities are ready, because a handled event is
        confirmed to the feeder and never comes again.
        """
        if stored := await self._store.async_load():
            self._log_id = stored["log_id"]
            self._last_seq = stored["seq"]
            self.first_opened = stored.get("first_opened")
            self.first_closed = stored.get("first_closed")
        self._entry.async_on_unload(
            await mqtt.async_subscribe(
                self._hass, topic(self.id, EVENT), self._on_event, qos=1
            )
        )
        # The feeder answers a confirmation with the events that were missed.
        # Wait for the subscription, or that answer is lost.
        self._entry.async_on_unload(
            mqtt.async_on_subscribe_done(
                self._hass, topic(self.id, EVENT), 1, self._on_events_subscribed
            )
        )
        self._entry.async_on_unload(self._stop_events)

    @callback
    def _on_events_subscribed(self) -> None:
        self._events_started = True
        self._confirm_events()

    @callback
    def _stop_events(self) -> None:
        self._events_started = False

    @callback
    def async_add_event_listener(
        self, listener: Callable[[Event], None]
    ) -> Callable[[], None]:
        """Call the listener once for each event, in order."""
        self._event_listeners.add(listener)
        return lambda: self._event_listeners.discard(listener)

    @callback
    def _on_event(self, message: mqtt.ReceiveMessage) -> None:
        try:
            event = parse_event(message.payload)
        except ProtocolError as err:
            _LOGGER.warning("Ignoring invalid event of feeder %s: %s", self.id, err)
            return
        if self.state is None or event.log_id != self.state.log_id:
            return
        self._follow_log(event.log_id)
        if event.seq <= self._last_seq:
            # The feeder missed the confirmation.
            self._confirm_events()
            return
        if event.seq > self._last_seq + 1 and event.seq > self.state.oldest_seq:
            # An earlier event was lost on the way; the feeder sends all
            # unconfirmed events again.
            return
        self._last_seq = event.seq
        self._follow_moves(event)
        for listener in list(self._event_listeners):
            listener(event)
        self._confirm_events()

    def is_older_than_entry(self, event: Event) -> bool:
        """Return whether the event happened before the feeder was added."""
        return event.ts is not None and event.ts < self._entry.created_at.timestamp()

    def is_delayed(self, event: Event) -> bool:
        """Return whether the event happened while the connection was lost."""
        return (
            event.ts is not None
            and time.time() - event.ts > DELAYED_AFTER
            and not self.is_older_than_entry(event)
        )

    @callback
    def _follow_moves(self, event: Event) -> None:
        """Remember when the flaps first moved without a connection."""
        opened = event.type is EventType.OPEN_CONFIRMED
        closed = event.type in (EventType.CLOSE_CONFIRMED, EventType.CLOSE_ASSUMED)
        if not (opened or closed) or not self.is_delayed(event):
            return
        if not self.moved_while_away:
            self.moved_while_away = True
            self.first_opened = self.first_closed = None
        if opened and self.first_opened is None:
            self.first_opened = event.ts
        if closed and self.first_closed is None:
            self.first_closed = event.ts
        self._notify()

    @callback
    def _follow_log(self, log_id: str) -> None:
        """Start from the beginning when the feeder has a new log."""
        if log_id != self._log_id:
            self._log_id = log_id
            self._last_seq = 0

    @callback
    def _confirm_events(self) -> None:
        """Confirm the handled events; the feeder answers with newer ones."""
        if not self._events_started or not self._online or self.state is None:
            return
        self._follow_log(self.state.log_id)
        self._ack_wanted = True
        if not self._ack_running:
            self._ack_running = True
            self._hass.async_create_task(self._async_save_and_ack())

    async def _async_save_and_ack(self) -> None:
        """Save first, so an event is never confirmed and then forgotten."""
        try:
            while self._ack_wanted:
                self._ack_wanted = False
                assert self._log_id is not None
                log_id, seq = self._log_id, self._last_seq
                await self._store.async_save(
                    {
                        "log_id": log_id,
                        "seq": seq,
                        "first_opened": self.first_opened,
                        "first_closed": self.first_closed,
                    }
                )
                await mqtt.async_publish(
                    self._hass,
                    topic(self.id, EVENT_ACK),
                    build_event_ack(log_id, seq),
                    qos=1,
                    retain=False,
                )
        except HomeAssistantError as err:
            # The next connection confirms again.
            _LOGGER.debug("Could not confirm events of feeder %s: %s", self.id, err)
        finally:
            self._ack_running = False

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> Callable[[], None]:
        """Call the listener after each change of the status."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    async def async_command(
        self, action: Action, flap: int | None = None, feeding: int | None = None
    ) -> None:
        """Send a command and wait until the feeder accepts it.

        The command is never repeated: the feeder may have received it.
        """
        command_id = str(uuid4())
        result = self._pending[command_id] = self._hass.loop.create_future()
        try:
            async with asyncio.timeout(RESULT_TIMEOUT):
                await mqtt.async_publish(
                    self._hass,
                    topic(self.id, COMMAND),
                    build_command(command_id, time.time(), action, flap, feeding),
                    qos=1,
                    retain=False,
                )
                answer = await result
        except TimeoutError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_answer"
            ) from err
        finally:
            del self._pending[command_id]
        if not answer.accepted:
            known = answer.reason in REJECT_REASONS
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=f"rejected_{answer.reason if known else 'unknown'}",
            )

    async def async_configure(self, **changes: Any) -> None:
        """Change settings and wait until the feeder uses them."""
        # The feeder only takes a complete configuration, so changes that are
        # made at the same time must build on each other.
        async with self._config_lock:
            assert self.settings is not None
            settings = replace(self.settings, **changes)
            if settings == self.settings:
                return
            settings = replace(settings, revision=settings.revision + 1)
            answer: asyncio.Future[str | None] = self._hass.loop.create_future()
            self._sent_config = (settings.revision, answer)
            try:
                async with asyncio.timeout(RESULT_TIMEOUT):
                    await mqtt.async_publish(
                        self._hass,
                        topic(self.id, CONFIG_SET),
                        build_config(settings),
                        qos=1,
                        retain=True,
                    )
                    reason = await answer
            except TimeoutError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="config_no_answer"
                ) from err
            finally:
                self._sent_config = None
        if reason is not None:
            known = reason in CONFIG_REJECT_REASONS
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=f"config_{reason if known else 'unknown'}",
            )

    @callback
    def _on_config(self, message: mqtt.ReceiveMessage) -> None:
        try:
            self.settings, rejected = parse_config(message.payload)
        except ProtocolError as err:
            _LOGGER.warning("Ignoring invalid config of feeder %s: %s", self.id, err)
            return
        if self._sent_config and not self._sent_config[1].done():
            revision, answer = self._sent_config
            if self.settings.revision == revision:
                answer.set_result(None)
            elif rejected and rejected.revision == revision:
                answer.set_result(rejected.reason)
        self._notify()

    @callback
    def _on_info(self, message: mqtt.ReceiveMessage) -> None:
        try:
            info = parse_info(message.topic, message.payload)
        except UnsupportedProtocolError as err:
            if not self._info.done():
                self._info.set_exception(err)
                return
            # Firmware with another protocol was installed; setup reports it.
            self._hass.config_entries.async_schedule_reload(self._entry.entry_id)
            return
        except ProtocolError as err:
            _LOGGER.warning("Ignoring invalid info of feeder %s: %s", self.id, err)
            return
        if not self._info.done():
            self._info.set_result(info)
        elif self._info.exception() is None and info != self._info.result():
            self._hass.config_entries.async_schedule_reload(self._entry.entry_id)

    @callback
    def _on_availability(self, message: mqtt.ReceiveMessage) -> None:
        online = message.payload == ONLINE
        if online and not self._online:
            self.moved_while_away = False
        self._online = online
        self._notify()
        self._confirm_events()

    @callback
    def _on_connection(self, connected: bool) -> None:
        # After reconnecting the broker sends the retained availability again.
        if not connected:
            self._online = False
            self._notify()

    @callback
    def _on_state(self, message: mqtt.ReceiveMessage) -> None:
        try:
            state = parse_state(message.payload)
        except ProtocolError as err:
            _LOGGER.warning("Ignoring invalid state of feeder %s: %s", self.id, err)
            return
        new_log = self.state is None or state.log_id != self.state.log_id
        self.state = state
        self._notify()
        if new_log:
            self._confirm_events()

    @callback
    def _on_command_result(self, message: mqtt.ReceiveMessage) -> None:
        try:
            answer = parse_command_result(message.payload)
        except ProtocolError as err:
            _LOGGER.warning("Ignoring invalid result of feeder %s: %s", self.id, err)
            return
        pending = self._pending.get(answer.id)
        if pending and not pending.done():
            pending.set_result(answer)
