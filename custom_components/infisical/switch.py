"""Switch platform for the Infisical integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_AUTO_SYNC, DOMAIN
from .coordinator import InfisicalDataUpdateCoordinator
from .entity import InfisicalEntity

AUTO_SYNC_SWITCH = SwitchEntityDescription(
    key="auto_sync_enabled",
    translation_key="auto_sync_enabled",
    icon="mdi:sync-circle",
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Infisical switches from a config entry."""
    coordinator: InfisicalDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([InfisicalAutoSyncSwitch(coordinator, entry)])


class InfisicalAutoSyncSwitch(InfisicalEntity, SwitchEntity):
    """Switch to pause or resume automatic Infisical secret syncing."""

    entity_description = AUTO_SYNC_SWITCH

    def __init__(
        self,
        coordinator: InfisicalDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the auto-sync switch."""
        super().__init__(coordinator, entry, AUTO_SYNC_SWITCH.key)

    @property
    def is_on(self) -> bool:
        """Return True when automatic syncing is enabled."""
        return bool(self._entry.options.get(CONF_AUTO_SYNC, True))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable automatic syncing."""
        await self._set_auto_sync(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable automatic syncing."""
        await self._set_auto_sync(False)

    async def _set_auto_sync(self, enabled: bool) -> None:
        new_options = {**self._entry.options, CONF_AUTO_SYNC: enabled}
        self.hass.config_entries.async_update_entry(self._entry, options=new_options)
        self.coordinator.set_auto_sync(enabled)
        self.async_write_ha_state()
