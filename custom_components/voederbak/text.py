"""Times of the feedings."""

import re
from typing import override

from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .entity import VoederbakSettingEntity
from .feeder import VoederbakConfigEntry
from .protocol import MAX_FEEDINGS, ProtocolError, parse_moment

# The feeder class sends one change of the settings at a time.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VoederbakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the feeding times."""
    async_add_entities([FeedingTimes(entry.runtime_data, "feeding_times")])


class FeedingTimes(VoederbakSettingEntity, TextEntity):
    """The schedule as local times, such as "07:00, 16:30"."""

    _attr_entity_category = EntityCategory.CONFIG

    @property
    @override
    def native_value(self) -> str:
        """Return the times in order."""
        return ", ".join(self._settings.schedule)

    @override
    async def async_set_value(self, value: str) -> None:
        """Replace the schedule; order and separators are free."""
        moments = set()
        for text in filter(None, re.split(r"[\s,;]+", value)):
            try:
                moments.add(parse_moment(text))
            except ProtocolError as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_time",
                    translation_placeholders={"time": text},
                ) from err
        if not 1 <= len(moments) <= MAX_FEEDINGS:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="feeding_count",
                translation_placeholders={"max": str(MAX_FEEDINGS)},
            )
        await self.feeder.async_configure(schedule=tuple(sorted(moments)))
