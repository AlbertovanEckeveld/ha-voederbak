"""Start the feedings at the times that the feeder reports."""

from collections.abc import Callable
import logging
import time

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .feeder import Feeder, VoederbakConfigEntry
from .protocol import Action

_LOGGER = logging.getLogger(__name__)

# The clocks may differ a little, so the feeder can move on to the next feeding
# just before this one is due here.
CLOCK_MARGIN = 10


class FeedingScheduler:
    """Order each feeding.

    The feeder calculates the times, so both always agree about them. It feeds
    by itself when no order arrives.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: VoederbakConfigEntry,
        feeder: Feeder,
        on_due: Callable[[int], None],
    ) -> None:
        """Prepare the schedule."""
        self._hass = hass
        self._entry = entry
        self._feeder = feeder
        self._on_due = on_due
        self._feeding: int | None = None
        self._ordered: int | None = None
        self._cancel_timer: CALLBACK_TYPE | None = None

    @callback
    def async_start(self) -> None:
        """Follow the feeder."""
        self._entry.async_on_unload(self._feeder.async_add_listener(self._update))
        self._entry.async_on_unload(self._cancel)
        self._update()

    @callback
    def _cancel(self) -> None:
        if self._cancel_timer:
            self._cancel_timer()
        self._cancel_timer = self._feeding = None

    @callback
    def _update(self) -> None:
        feeding = self._feeder.state.next_feeding if self._feeder.state else None
        if feeding == self._feeding:
            return
        if self._feeding and self._feeding - time.time() <= CLOCK_MARGIN:
            self._order()
        self._cancel()
        if feeding is None or feeding <= time.time():
            return
        self._feeding = feeding
        self._cancel_timer = async_track_point_in_utc_time(
            self._hass, self._timer_done, dt_util.utc_from_timestamp(feeding)
        )

    @callback
    def _timer_done(self, _now: object) -> None:
        self._cancel_timer = None
        self._order()

    @callback
    def _order(self) -> None:
        feeding = self._feeding
        if feeding is None or feeding == self._ordered:
            return
        self._ordered = feeding
        self._on_due(feeding)
        if self._feeder.available:
            self._entry.async_create_task(self._hass, self._async_order(feeding))

    async def _async_order(self, feeding: int) -> None:
        try:
            await self._feeder.async_command(Action.FEED, feeding=feeding)
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Feeder %s did not take the order to feed and decides by itself: %s",
                self._feeder.id,
                err,
            )
