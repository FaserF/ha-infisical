"""Button platform for the Infisical integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import InfisicalDataUpdateCoordinator
from .entity import InfisicalEntity

BUTTONS: tuple[ButtonEntityDescription, ...] = (
    ButtonEntityDescription(
        key="sync_now",
        translation_key="sync_now",
        icon="mdi:sync",
    ),
    ButtonEntityDescription(
        key="check_drift",
        translation_key="check_drift",
        icon="mdi:file-compare",
    ),
    ButtonEntityDescription(
        key="reload_yaml",
        translation_key="reload_yaml",
        icon="mdi:reload",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Infisical buttons from a config entry."""
    coordinator: InfisicalDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        InfisicalButtonEntity(coordinator, entry, description)
        for description in BUTTONS
    )


class InfisicalButtonEntity(InfisicalEntity, ButtonEntity):
    """Action button for Infisical operations."""

    def __init__(
        self,
        coordinator: InfisicalDataUpdateCoordinator,
        entry: ConfigEntry,
        description: ButtonEntityDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Handle button press."""
        if self.entity_description.key == "sync_now":
            await self.coordinator.async_sync_now(dry_run=False)
        elif self.entity_description.key == "check_drift":
            await self.coordinator.async_check_drift()
        elif self.entity_description.key == "reload_yaml":
            await self.coordinator.async_reload_safe_yaml()
