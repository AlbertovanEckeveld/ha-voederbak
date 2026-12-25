"""Switch for the feeding schedule."""

from typing import Any, override

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import VoederbakSettingEntity
from .feeder import VoederbakConfigEntry

# The feeder class sends one change of the settings at a time.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VoederbakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the schedule switch."""
    async_add_entities([ScheduleSwitch(entry.runtime_data, "schedule_enabled")])


class ScheduleSwitch(VoederbakSettingEntity, SwitchEntity):
    """Whether the feeder follows its schedule."""

    @property
    @override
    def is_on(self) -> bool:
        """Return whether the schedule is active."""
        return self._settings.enabled

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Follow the schedule."""
        await self.feeder.async_configure(enabled=True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the schedule; the feeder also closes open flaps."""
        await self.feeder.async_configure(enabled=False)
