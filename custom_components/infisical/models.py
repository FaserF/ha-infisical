"""Shared data models and mapping parsers for the Infisical integration."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .const import STATUS_OK


def parse_file_mappings(raw: Any) -> dict[str, str]:
    """Parse JSON file mappings ({secret_key: relative_path})."""
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    if not raw or not str(raw).strip():
        return {}
    parsed = json.loads(str(raw))
    if not isinstance(parsed, dict):
        raise ValueError("file_mappings must be a JSON object")
    return {str(k): str(v) for k, v in parsed.items()}


def parse_entry_mappings(raw: Any) -> list[dict[str, str]]:
    """Parse JSON config entry mappings (list of dicts)."""
    if isinstance(raw, list):
        return [dict(item) for item in raw if isinstance(item, dict)]
    if not raw or not str(raw).strip():
        return []
    parsed = json.loads(str(raw))
    if not isinstance(parsed, list):
        raise ValueError("config_entry_mappings must be a JSON list")
    return [dict(item) for item in parsed if isinstance(item, dict)]


@dataclass(slots=True)
class InfisicalCoordinatorData:
    """Safe metadata snapshot exposed to entities and diagnostics (no secret values)."""

    connected: bool = False
    secrets_count: int = 0
    synced_keys_count: int = 0
    drifted_keys: list[str] = field(default_factory=list)
    unmanaged_keys: list[str] = field(default_factory=list)
    managed_files_count: int = 0
    managed_entries_count: int = 0
    folders_count: int = 0
    last_sync: datetime | None = None
    last_sync_status: str = STATUS_OK
    restart_required: bool = False
    restart_required_keys: list[str] = field(default_factory=list)
    api_latency_ms: float | None = None
    webhook_events_count: int = 0
    webhook_active: bool = False
    auto_sync_enabled: bool = True
    last_error: str | None = None

    def as_diagnostics_dict(self) -> dict[str, Any]:
        """Return a redacted-safe summary for diagnostics."""
        return {
            "connected": self.connected,
            "secrets_count": self.secrets_count,
            "synced_keys_count": self.synced_keys_count,
            "drifted_keys_count": len(self.drifted_keys),
            "drifted_keys": list(self.drifted_keys),
            "unmanaged_keys_count": len(self.unmanaged_keys),
            "managed_files_count": self.managed_files_count,
            "managed_entries_count": self.managed_entries_count,
            "folders_count": self.folders_count,
            "last_sync": self.last_sync.isoformat() if self.last_sync else None,
            "last_sync_status": self.last_sync_status,
            "restart_required": self.restart_required,
            "restart_required_keys": list(self.restart_required_keys),
            "api_latency_ms": self.api_latency_ms,
            "webhook_events_count": self.webhook_events_count,
            "webhook_active": self.webhook_active,
            "auto_sync_enabled": self.auto_sync_enabled,
            "last_error": self.last_error,
        }
