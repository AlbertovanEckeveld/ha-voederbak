"""Previous and next feeding."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import VoederbakEntity
from .feeder import Feeder, VoederbakConfigEntry
from .protocol import FeedingResult, State

PARALLEL_UPDATES = 0


def _time(timestamp: int | None) -> datetime | None:
    return None if timestamp is None else dt_util.utc_from_timestamp(timestamp)


@dataclass(frozen=True, kw_only=True)
class VoederbakSensorDescription(SensorEntityDescription):
    """A sensor with its value in the status."""

    value: Callable[[Feeder, State], datetime | str | None]


SENSORS = (
    VoederbakSensorDescription(
        key="next_feeding",
        translation_key="next_feeding",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda _, state: _time(state.next_feeding),
    ),
    VoederbakSensorDescription(
        key="last_feeding",
        translation_key="last_feeding",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda _, state: _time(state.last_feeding),
    ),
    VoederbakSensorDescription(
        key="last_result",
        translation_key="last_result",
        device_class=SensorDeviceClass.ENUM,
        options=list(FeedingResult),
        value=lambda _, state: state.last_result,
    ),
    VoederbakSensorDescription(
        key="first_opened_offline",
        translation_key="first_opened_offline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda feeder, _: _time(feeder.first_opened),
    ),
    VoederbakSensorDescription(
        key="first_closed_offline",
        translation_key="first_closed_offline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda feeder, _: _time(feeder.first_closed),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VoederbakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    async_add_entities(
        VoederbakSensor(entry.runtime_data, description) for description in SENSORS
    )


class VoederbakSensor(VoederbakEntity, SensorEntity):
    """A value from the status of the feeder."""

    entity_description: VoederbakSensorDescription

    def __init__(self, feeder: Feeder, description: VoederbakSensorDescription) -> None:
        """Create the sensor."""
        super().__init__(feeder, description.key)
        self.entity_description = description

    @property
    @override
    def native_value(self) -> datetime | str | None:
        """Return the value, or None if there is none."""
        state = self.feeder.state
        if state is None:
            return None
        return self.entity_description.value(self.feeder, state)
