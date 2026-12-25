"""Flaps of the feeder."""

from typing import Any, override

from homeassistant.components.cover import CoverEntity, CoverEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import VoederbakEntity
from .feeder import Feeder, VoederbakConfigEntry
from .protocol import Action, Flap, FlapState

# Each flap has its own motor, and a stop must never wait for another command.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VoederbakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a cover for each flap."""
    feeder = entry.runtime_data
    async_add_entities(FlapCover(feeder, flap_id) for flap_id in feeder.info.flaps)


class FlapCover(VoederbakEntity, CoverEntity):
    """A flap of the feeder."""

    _attr_supported_features = (
        CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
    )
    _attr_translation_key = "flap"

    def __init__(self, feeder: Feeder, flap_id: int) -> None:
        """Create the cover for a flap."""
        super().__init__(feeder, f"flap_{flap_id}")
        self._flap_id = flap_id
        self._attr_translation_placeholders = {"number": str(flap_id)}

    @property
    def _flap(self) -> Flap | None:
        return self.feeder.flaps.get(self._flap_id)

    @property
    @override
    def available(self) -> bool:
        """Return whether the feeder is connected and reports this flap."""
        return super().available and self._flap is not None

    @property
    @override
    def is_opening(self) -> bool:
        """Return whether the flap is opening."""
        return self._flap is not None and self._flap.state is FlapState.OPENING

    @property
    @override
    def is_closing(self) -> bool:
        """Return whether the flap is closing."""
        return self._flap is not None and self._flap.state is FlapState.CLOSING

    @property
    @override
    def is_closed(self) -> bool | None:
        """Return whether the flap is closed; halfway counts as open."""
        if self._flap is None or self._flap.state is FlapState.UNKNOWN:
            return None
        return self._flap.state is FlapState.CLOSED

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return how certain the position is and what is wrong."""
        if self._flap is None:
            return None
        return {
            "position_source": self._flap.position_source,
            "fault": self._flap.fault,
        }

    @override
    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the flap; the feeder closes it after the feeding time."""
        await self.feeder.async_command(Action.OPEN, self._flap_id)

    @override
    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close the flap until the next feeding."""
        await self.feeder.async_command(Action.CLOSE, self._flap_id)

    @override
    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop the motor."""
        await self.feeder.async_command(Action.STOP, self._flap_id)
