"""History of the feeder."""

from typing import override

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import VoederbakEntity
from .feeder import Feeder, VoederbakConfigEntry
from .protocol import Event, EventType

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VoederbakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the history."""
    async_add_entities([Activity(entry.runtime_data)])


class Activity(VoederbakEntity, EventEntity):
    """Everything the feeder did, also while Home Assistant was off."""

    _attr_translation_key = "activity"

    def __init__(self, feeder: Feeder) -> None:
        """Create the history."""
        super().__init__(feeder, "activity")
        self._attr_event_types = list(EventType)

    @property
    @override
    def available(self) -> bool:
        """Keep the history visible while the feeder is offline."""
        return True

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the events."""
        await super().async_added_to_hass()
        self.async_on_remove(self.feeder.async_add_event_listener(self._on_event))

    @callback
    def _on_event(self, event: Event) -> None:
        # Home Assistant shows when it received the event, so add the real time.
        happened_at = (
            None
            if event.ts is None
            else dt_util.as_local(dt_util.utc_from_timestamp(event.ts)).isoformat()
        )
        self._trigger_event(
            event.type,
            {
                "happened_at": happened_at,
                "delayed": self.feeder.is_delayed(event),
                **event.details,
            },
        )
        self.async_write_ha_state()
