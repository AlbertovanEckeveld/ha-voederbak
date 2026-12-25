"""Problems of the feeder."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import VoederbakEntity
from .feeder import Feeder, VoederbakConfigEntry
from .protocol import State

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class VoederbakBinarySensorDescription(BinarySensorEntityDescription):
    """A binary sensor with its value in the status."""

    value: Callable[[State], bool | None]


SENSORS = (
    VoederbakBinarySensorDescription(
        key="emergency_stop",
        translation_key="emergency_stop",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda state: state.emergency_stop,
    ),
    VoederbakBinarySensorDescription(
        key="clock",
        translation_key="clock",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda state: not state.time_synced,
    ),
)


def _fault(state: State, flap_id: int) -> bool | None:
    flap = state.flaps.get(flap_id)
    return None if flap is None else flap.fault is not None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VoederbakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensors."""
    feeder = entry.runtime_data
    faults = [
        VoederbakBinarySensorDescription(
            key=f"fault_{flap_id}",
            translation_key="fault",
            translation_placeholders={"number": str(flap_id)},
            device_class=BinarySensorDeviceClass.PROBLEM,
            value=lambda state, flap_id=flap_id: _fault(state, flap_id),
        )
        for flap_id in feeder.info.flaps
    ]
    async_add_entities(
        [
            Connection(feeder, "connection"),
            *(ProblemSensor(feeder, sensor) for sensor in (*SENSORS, *faults)),
        ]
    )


class Connection(VoederbakEntity, BinarySensorEntity):
    """Whether the feeder is connected."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    @override
    def available(self) -> bool:
        """Show the lost connection instead of becoming unavailable."""
        return True

    @property
    @override
    def is_on(self) -> bool:
        """Return whether the feeder is connected."""
        return self.feeder.available


class ProblemSensor(VoederbakEntity, BinarySensorEntity):
    """A problem that the feeder reports."""

    entity_description: VoederbakBinarySensorDescription

    def __init__(
        self, feeder: Feeder, description: VoederbakBinarySensorDescription
    ) -> None:
        """Create the sensor."""
        super().__init__(feeder, description.key)
        self.entity_description = description

    @property
    @override
    def is_on(self) -> bool | None:
        """Return whether there is a problem."""
        state = self.feeder.state
        return None if state is None else self.entity_description.value(state)
