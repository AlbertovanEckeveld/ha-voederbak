"""The Voederbak integration."""

from homeassistant.components import mqtt
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import DOMAIN
from .feeder import Feeder, VoederbakConfigEntry
from .protocol import UnsupportedProtocolError

PLATFORMS = [Platform.COVER, Platform.NUMBER, Platform.SWITCH, Platform.TEXT]


async def async_setup_entry(hass: HomeAssistant, entry: VoederbakConfigEntry) -> bool:
    """Set up a feeder."""
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="mqtt_unavailable"
        )
    feeder = Feeder(hass, entry)
    try:
        await feeder.async_connect()
    except TimeoutError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="not_found"
        ) from err
    except UnsupportedProtocolError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="unsupported_protocol"
        ) from err
    entry.runtime_data = feeder
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VoederbakConfigEntry) -> bool:
    """Unload a feeder."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
