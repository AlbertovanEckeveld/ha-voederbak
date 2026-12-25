"""Config flow for the Voederbak integration."""

from typing import Any, override

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo

from .const import DOMAIN
from .protocol import ProtocolError, UnsupportedProtocolError, parse_info


class VoederbakConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a feeder that was discovered over MQTT."""

    VERSION = 1

    _name: str
    _model: str

    @override
    async def async_step_mqtt(
        self, discovery_info: MqttServiceInfo
    ) -> ConfigFlowResult:
        """Handle the info message of a feeder."""
        try:
            info = parse_info(discovery_info.topic, discovery_info.payload)
        except UnsupportedProtocolError:
            return self.async_abort(reason="unsupported_protocol")
        except ProtocolError:
            return self.async_abort(reason="invalid_discovery_info")
        await self.async_set_unique_id(info.id)
        self._abort_if_unique_id_configured()
        self._name = f"Voederbak {info.id[-4:]}"
        self._model = info.model
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user to confirm."""
        if user_input is not None:
            return self.async_create_entry(title=self._name, data={})
        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": self._name, "model": self._model},
        )

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Explain that feeders are found automatically."""
        return self.async_abort(reason="discovery_only")
