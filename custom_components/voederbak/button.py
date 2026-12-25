"""Buttons to recover the feeder."""

from typing import override

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import VoederbakEntity
from .feeder import Feeder, VoederbakConfigEntry
from .protocol import Action

PARALLEL_UPDATES = 0

BUTTONS = {
    Action.REBOOT: ButtonEntityDescription(
        key="reboot",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
    ),
    # Flaps can move at once after a reset, so the user has to enable this.
    Action.RESET_FAULT: ButtonEntityDescription(
        key="reset_fault",
        translation_key="reset_fault",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VoederbakConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons."""
    async_add_entities(
        CommandButton(entry.runtime_data, action, description)
        for action, description in BUTTONS.items()
    )


class CommandButton(VoederbakEntity, ButtonEntity):
    """A button that sends a command for the whole feeder."""

    def __init__(
        self, feeder: Feeder, action: Action, description: ButtonEntityDescription
    ) -> None:
        """Create the button."""
        super().__init__(feeder, description.key)
        self.entity_description = description
        self._action = action

    @override
    async def async_press(self) -> None:
        """Send the command."""
        await self.feeder.async_command(self._action)
