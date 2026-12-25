"""Connection with one feeder over MQTT."""

import asyncio
from collections.abc import Callable
import logging
import time
from uuid import uuid4

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .protocol import (
    AVAILABILITY,
    COMMAND,
    COMMAND_RESULT,
    INFO,
    ONLINE,
    RESULT_TIMEOUT,
    STATE,
    Action,
    CommandResult,
    Flap,
    Info,
    ProtocolError,
    UnsupportedProtocolError,
    build_command,
    parse_command_result,
    parse_info,
    parse_state,
    topic,
)

_LOGGER = logging.getLogger(__name__)

INFO_TIMEOUT = 10
REJECT_REASONS = {"busy", "emergency_stop", "expired", "fault", "invalid", "no_time"}

type VoederbakConfigEntry = ConfigEntry[Feeder]


class Feeder:
    """Follow the status of a feeder and send it commands."""

    info: Info

    def __init__(self, hass: HomeAssistant, entry: VoederbakConfigEntry) -> None:
        """Prepare the connection."""
        assert entry.unique_id is not None
        self.id = entry.unique_id
        self.flaps: dict[int, Flap] = {}
        self._hass = hass
        self._entry = entry
        self._online = False
        self._info: asyncio.Future[Info] = hass.loop.create_future()
        self._listeners: set[CALLBACK_TYPE] = set()
        self._pending: dict[str, asyncio.Future[CommandResult]] = {}

    @property
    def available(self) -> bool:
        """Return whether the feeder is connected and its status is known."""
        return self._online and bool(self.flaps)

    async def async_connect(self) -> None:
        """Subscribe and wait until the feeder has introduced itself.

        Raises TimeoutError or UnsupportedProtocolError.
        """
        for name, handler in (
            (COMMAND_RESULT, self._on_command_result),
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

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> Callable[[], None]:
        """Call the listener after each change of the status."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    async def async_command(self, action: Action, flap: int) -> None:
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
                    build_command(command_id, time.time(), action, flap),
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
        self._online = message.payload == ONLINE
        self._notify()

    @callback
    def _on_connection(self, connected: bool) -> None:
        # After reconnecting the broker sends the retained availability again.
        if not connected:
            self._online = False
            self._notify()

    @callback
    def _on_state(self, message: mqtt.ReceiveMessage) -> None:
        try:
            self.flaps = parse_state(message.payload)
        except ProtocolError as err:
            _LOGGER.warning("Ignoring invalid state of feeder %s: %s", self.id, err)
            return
        self._notify()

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
