"""Base entity of the Voederbak integration."""

from typing import override

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER
from .feeder import Feeder
from .protocol import Settings


class VoederbakEntity(Entity):
    """An entity that follows a feeder."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, feeder: Feeder, key: str) -> None:
        """Link the entity to the feeder."""
        self.feeder = feeder
        self._attr_unique_id = f"{feeder.id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, feeder.id)},
            connections={(CONNECTION_NETWORK_MAC, feeder.id)},
            manufacturer=MANUFACTURER,
            model=feeder.info.model,
            name=f"Voederbak {feeder.id[-4:]}",
            hw_version=feeder.info.hw_version,
            sw_version=feeder.info.fw_version,
        )

    @property
    @override
    def available(self) -> bool:
        """Return whether the feeder is connected."""
        return self.feeder.available

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the feeder."""
        self.async_on_remove(self.feeder.async_add_listener(self.async_write_ha_state))


class VoederbakSettingEntity(VoederbakEntity):
    """An entity for a setting, showing what the feeder really uses."""

    def __init__(self, feeder: Feeder, key: str) -> None:
        """Name the entity after its setting."""
        super().__init__(feeder, key)
        self._attr_translation_key = key

    @property
    def _settings(self) -> Settings:
        assert self.feeder.settings is not None
        return self.feeder.settings

    @property
    @override
    def available(self) -> bool:
        """Return whether the feeder is connected and its settings are known."""
        return super().available and self.feeder.settings is not None
