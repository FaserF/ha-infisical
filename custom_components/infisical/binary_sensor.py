"""Binary sensor platform for the Infisical integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import InfisicalCoordinatorData, InfisicalDataUpdateCoordinator
from .entity import InfisicalEntity


@dataclass(frozen=True, kw_only=True)
class InfisicalBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes an Infisical binary sensor entity."""

    is_on_fn: Callable[[InfisicalCoordinatorData], bool]
    attrs_fn: Callable[[InfisicalCoordinatorData], dict[str, Any]] | None = None


BINARY_SENSORS: tuple[InfisicalBinarySensorEntityDescription, ...] = (
    InfisicalBinarySensorEntityDescription(
        key="connected",
        translation_key="connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        is_on_fn=lambda data: data.connected,
    ),
    InfisicalBinarySensorEntityDescription(
        key="in_sync",
        translation_key="in_sync",
        icon="mdi:check-circle-outline",
        is_on_fn=lambda data: data.connected and not data.drifted_keys,
    ),
    InfisicalBinarySensorEntityDescription(
        key="drift_detected",
        translation_key="drift_detected",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda data: bool(data.drifted_keys),
        attrs_fn=lambda data: {"drifted_keys": list(data.drifted_keys)},
    ),
    InfisicalBinarySensorEntityDescription(
        key="restart_required",
        translation_key="restart_required",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda data: data.restart_required,
        attrs_fn=lambda data: {"keys": list(data.restart_required_keys)},
    ),
    InfisicalBinarySensorEntityDescription(
        key="webhook_active",
        translation_key="webhook_active",
        icon="mdi:webhook",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda data: data.webhook_active,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Infisical binary sensors from a config entry."""
    coordinator: InfisicalDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        InfisicalBinarySensorEntity(coordinator, entry, description)
        for description in BINARY_SENSORS
    )


class InfisicalBinarySensorEntity(InfisicalEntity, BinarySensorEntity):
    """Binary sensor representing Infisical health/sync state."""

    entity_description: InfisicalBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: InfisicalDataUpdateCoordinator,
        entry: ConfigEntry,
        description: InfisicalBinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return True if the binary sensor condition holds."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.is_on_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return safe metadata attributes."""
        if self.coordinator.data is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
