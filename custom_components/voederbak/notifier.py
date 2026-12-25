"""Tell the user about problems."""

from collections.abc import Callable
from datetime import datetime
import logging

from homeassistant.components import persistent_notification
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .const import CONF_NOTIFY, DOMAIN
from .feeder import Feeder, VoederbakConfigEntry
from .protocol import Event, EventType

_LOGGER = logging.getLogger(__name__)

# A restart of the feeder or the broker is not worth a message.
OFFLINE_DELAY = 60
CLOCK_DELAY = 120
# Three attempts for both flaps fit in this time.
FEEDING_DELAY = 5 * 60
# Collect the events that arrive after reconnecting.
SUMMARY_DELAY = 10

MOVES = {
    EventType.OPEN_CONFIRMED,
    EventType.CLOSE_CONFIRMED,
    EventType.CLOSE_ASSUMED,
}
UNEXPECTED_RESTARTS = {"watchdog", "brownout"}


def _format(timestamp: float | None, never: str) -> str:
    if timestamp is None:
        return never
    return dt_util.as_local(dt_util.utc_from_timestamp(timestamp)).strftime(
        "%d-%m %H:%M"
    )


class Notifier:
    """Show problems in Home Assistant and send them to the chosen devices."""

    def __init__(
        self, hass: HomeAssistant, entry: VoederbakConfigEntry, feeder: Feeder
    ) -> None:
        """Prepare the messages."""
        self._hass = hass
        self._entry = entry
        self._feeder = feeder
        self._texts: dict[str, str] = {}
        # Problems that were reported or wait for their delay.
        self._reported: set[str] = set()
        self._timers: dict[str, CALLBACK_TYPE] = {}

    async def async_start(self) -> None:
        """Follow the feeder."""
        self._texts = await async_get_translations(
            self._hass, self._hass.config.language, "common", {DOMAIN}
        )
        self._entry.async_on_unload(self._cancel_timers)
        self._entry.async_on_unload(self._feeder.async_add_listener(self._update))
        self._entry.async_on_unload(
            self._feeder.async_add_event_listener(self._on_event)
        )
        self._update()

    @callback
    def _cancel_timers(self) -> None:
        for cancel in self._timers.values():
            cancel()
        self._timers.clear()

    @callback
    def _later(self, key: str, delay: float, action: Callable[[], None]) -> None:
        """Run the action after the delay, replacing an earlier one."""

        @callback
        def done(_now: datetime) -> None:
            del self._timers[key]
            action()

        if cancel := self._timers.pop(key, None):
            cancel()
        self._timers[key] = async_call_later(
            self._hass, delay, HassJob(done, cancel_on_shutdown=True)
        )

    def _text(self, key: str) -> str:
        return self._texts.get(f"component.{DOMAIN}.common.{key}", key)

    @callback
    def _send(self, key: str, text: str, **placeholders: str) -> None:
        """Send a message; key identifies it, so a newer one replaces it."""
        name = self._entry.title
        title = f"{name}: {self._text(f'{text}_title')}"
        message = self._text(f"{text}_message").format(**placeholders)
        persistent_notification.async_create(
            self._hass, message, title, self._notification_id(key)
        )
        if targets := self._entry.options.get(CONF_NOTIFY):
            self._hass.async_create_task(self._async_push(targets, title, message))

    async def _async_push(self, targets: list[str], title: str, message: str) -> None:
        for target in targets:
            try:
                await self._hass.services.async_call(
                    "notify",
                    "send_message",
                    {"entity_id": target, "title": title, "message": message},
                    blocking=True,
                )
            except HomeAssistantError as err:
                _LOGGER.warning("Could not send a message to %s: %s", target, err)

    def _notification_id(self, key: str) -> str:
        return f"{DOMAIN}_{self._feeder.id}_{key}"

    @callback
    def _problem(
        self, key: str, active: bool, delay: float, text: str, **placeholders: str
    ) -> None:
        """Report a problem once, and withdraw it when it is solved."""
        if not active:
            if cancel := self._timers.pop(key, None):
                cancel()
            self._reported.discard(key)
            persistent_notification.async_dismiss(
                self._hass, self._notification_id(key)
            )
            return
        if key in self._reported:
            return
        self._reported.add(key)
        if delay:
            self._later(key, delay, lambda: self._send(key, text, **placeholders))
        else:
            self._send(key, text, **placeholders)

    @callback
    def _update(self) -> None:
        available = self._feeder.available
        if available and "offline" in self._reported and "offline" not in self._timers:
            self._later("summary", SUMMARY_DELAY, self._send_summary)
        self._problem("offline", not available, OFFLINE_DELAY, "offline")
        state = self._feeder.state
        if not available or state is None:
            return
        self._problem("emergency_stop", state.emergency_stop, 0, "emergency_stop")
        self._problem("clock", not state.time_synced, CLOCK_DELAY, "clock")
        for flap_id, flap in state.flaps.items():
            self._problem(
                f"fault_{flap_id}",
                flap.fault is not None,
                0,
                f"fault_{flap.fault or 'unknown'}",
                flap=str(flap_id),
            )

    @callback
    def _on_event(self, event: Event) -> None:
        if self._feeder.is_older_than_entry(event):
            return
        if event.type is EventType.FEEDING_MISSED:
            reason = event.details.get("reason")
            self._send(
                "feeding",
                "missed",
                reason=self._texts.get(
                    f"component.{DOMAIN}.common.reason_{reason}", str(reason)
                ),
            )
        elif (
            event.type is EventType.BOOT
            and event.details.get("reason") in UNEXPECTED_RESTARTS
        ):
            self._send("restart", f"restart_{event.details['reason']}")
        elif event.type in MOVES and self._feeder.is_delayed(event):
            self._later("summary", SUMMARY_DELAY, self._send_summary)

    @callback
    def _send_summary(self) -> None:
        """Tell what happened without a connection."""
        if not self._feeder.moved_while_away:
            self._send("summary", "back")
            return
        never = self._text("never")
        self._send(
            "summary",
            "back_moved",
            opened=_format(self._feeder.first_opened, never),
            closed=_format(self._feeder.first_closed, never),
        )

    @callback
    def async_feeding_due(self, feeding: int) -> None:
        """Check later whether the feeding really started."""

        @callback
        def check() -> None:
            state, settings = self._feeder.state, self._feeder.settings
            # Without a connection that is what the user hears about.
            if not self._feeder.available or state is None:
                return
            if settings is None or not settings.enabled:
                return
            if state.last_feeding is None or state.last_feeding < feeding:
                self._send("feeding", "late", time=_format(feeding, ""))

        self._later("feeding", FEEDING_DELAY, check)
