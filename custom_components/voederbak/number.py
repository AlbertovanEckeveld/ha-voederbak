"""Duration of a feeding."""

from typing import override

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import VoederbakSettingEntity
from .feeder import VoederbakConfigEntry
from .protocol import MAX_DURATION

# The feeder class sends one change of the settings at a time.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VoederbakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the feeding duration."""
    async_add_entities([FeedDuration(entry.runtime_data, "feed_duration")])


class FeedDuration(VoederbakSettingEntity, NumberEntity):
    """How long the flaps stay open."""

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_max_value = MAX_DURATION
    _attr_native_min_value = 1
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    @property
    @override
    def native_value(self) -> int:
        """Return the duration in minutes."""
        return self._settings.feed_duration_min

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Change the duration of all feedings."""
        await self.feeder.async_configure(feed_duration_min=round(value))
