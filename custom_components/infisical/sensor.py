"""Sensor platform for the Infisical integration (metadata only)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SYNC_STATUS_OPTIONS
from .coordinator import InfisicalCoordinatorData, InfisicalDataUpdateCoordinator
from .entity import InfisicalEntity


@dataclass(frozen=True, kw_only=True)
class InfisicalSensorEntityDescription(SensorEntityDescription):
    """Describes an Infisical sensor entity."""

    value_fn: Callable[[InfisicalCoordinatorData], Any]
    attrs_fn: Callable[[InfisicalCoordinatorData], dict[str, Any]] | None = None


SENSORS: tuple[InfisicalSensorEntityDescription, ...] = (
    InfisicalSensorEntityDescription(
        key="secrets_count",
        translation_key="secrets_count",
        icon="mdi:key-chain",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.secrets_count,
    ),
    InfisicalSensorEntityDescription(
        key="synced_keys_count",
        translation_key="synced_keys_count",
        icon="mdi:sync",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.synced_keys_count,
    ),
    InfisicalSensorEntityDescription(
        key="drifted_keys_count",
        translation_key="drifted_keys_count",
        icon="mdi:file-compare",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: len(data.drifted_keys),
        attrs_fn=lambda data: {"drifted_keys": list(data.drifted_keys)},
    ),
    InfisicalSensorEntityDescription(
        key="managed_files_count",
        translation_key="managed_files_count",
        icon="mdi:file-key-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.managed_files_count,
    ),
    InfisicalSensorEntityDescription(
        key="managed_entries_count",
        translation_key="managed_entries_count",
        icon="mdi:cog-sync-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.managed_entries_count,
    ),
    InfisicalSensorEntityDescription(
        key="folders_count",
        translation_key="folders_count",
        icon="mdi:folder-key-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.folders_count,
    ),
    InfisicalSensorEntityDescription(
        key="last_sync",
        translation_key="last_sync",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.last_sync,
    ),
    InfisicalSensorEntityDescription(
        key="last_sync_status",
        translation_key="last_sync_status",
        device_class=SensorDeviceClass.ENUM,
        options=SYNC_STATUS_OPTIONS,
        icon="mdi:shield-sync-outline",
        value_fn=lambda data: data.last_sync_status,
        attrs_fn=lambda data: {
            "last_error": data.last_error,
            "unmanaged_keys_count": len(data.unmanaged_keys),
            "unmanaged_keys": list(data.unmanaged_keys),
        },
    ),
    InfisicalSensorEntityDescription(
        key="api_latency",
        translation_key="api_latency",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.api_latency_ms,
    ),
    InfisicalSensorEntityDescription(
        key="webhook_events_count",
        translation_key="webhook_events_count",
        icon="mdi:webhook",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.webhook_events_count,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Infisical sensors from a config entry."""
    coordinator: InfisicalDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        InfisicalSensorEntity(coordinator, entry, description)
        for description in SENSORS
    )


class InfisicalSensorEntity(InfisicalEntity, SensorEntity):
    """Metadata-only sensor for an Infisical instance."""

    entity_description: InfisicalSensorEntityDescription

    def __init__(
        self,
        coordinator: InfisicalDataUpdateCoordinator,
        entry: ConfigEntry,
        description: InfisicalSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int | float | str | datetime | None:
        """Return the sensor value."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return safe metadata attributes (never secret values)."""
        if self.coordinator.data is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
