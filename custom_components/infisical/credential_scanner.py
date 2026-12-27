"""Value-free unmanaged credential scanner for Home Assistant + Infisical."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from homeassistant.core import HomeAssistant

from .const import (
    CONF_AUTO_DETECT_UNMANAGED_SECRETS,
    CONF_CONFIG_ENTRY_MAPPINGS,
    CONF_IGNORED_UNMANAGED_CREDENTIALS,
    CONF_UNMANAGED_SNOOZED_UNTIL,
    DOMAIN,
    SECRETS_FILENAME,
)
from .services_audit import _scan_yaml_refs_and_suspects

_LOGGER = logging.getLogger(__name__)
_SAFE_KEY_RE = re.compile(r"[^A-Za-z0-9]+")

CREDENTIAL_FIELDS: frozenset[str] = frozenset(
    {
        "api_key",
        "token",
        "access_token",
        "refresh_token",
        "password",
        "client_secret",
        "private_key",
        "webhook_secret",
        "bot_token",
        "pat",
        "secret",
        "app_secret",
        "encryption_password",
        "github_token",
    }
)


@dataclass(slots=True)
class UnmanagedCredentialItem:
    """Strictly value-free descriptor of an unmanaged credential."""

    item_id: str
    source: str  # secrets_yaml | config_entry
    label: str
    secret_key: str
    field: str = ""
    entry_id: str = ""
    entry_domain: str = ""
    entry_section: str = "data"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(slots=True)
class UnmanagedCredentialReport:
    """Aggregated value-free scan report."""

    secrets_yaml_items: list[UnmanagedCredentialItem] = field(default_factory=list)
    config_entry_items: list[UnmanagedCredentialItem] = field(default_factory=list)
    hardcoded_yaml_suspects: list[str] = field(default_factory=list)

    @property
    def all_items(self) -> list[UnmanagedCredentialItem]:
        return [*self.secrets_yaml_items, *self.config_entry_items]

    @property
    def has_unmanaged(self) -> bool:
        return bool(self.secrets_yaml_items or self.config_entry_items)


def suggest_secret_key(
    *, source: str, key: str, domain: str = "", field_name: str = ""
) -> str:
    """Derive a deterministic Infisical key name."""
    if source == "secrets_yaml":
        return _SAFE_KEY_RE.sub("_", key.strip()).strip("_").upper() or "HA_SECRET"
    dom_norm = _SAFE_KEY_RE.sub("_", domain.strip()).strip("_").upper() or "INTEGRATION"
    fld_norm = _SAFE_KEY_RE.sub("_", field_name.strip()).strip("_").upper() or "SECRET"
    return f"HA_ENTRY_{dom_norm}_{fld_norm}"


def _parse_entry_mappings(raw: Any) -> set[tuple[str, str]]:
    mapped: set[tuple[str, str]] = set()
    items: Any = raw
    if isinstance(raw, str) and raw.strip():
        try:
            items = json.loads(raw)
        except ValueError:
            return mapped
    if not isinstance(items, list):
        return mapped
    for item in items:
        if isinstance(item, dict):
            eid = str(item.get("entry_id") or "").strip()
            fld = str(item.get("field") or "").strip()
            if eid and fld:
                mapped.add((eid, fld))
    return mapped


def _read_secrets_yaml_keys(config_dir: Path) -> list[str]:
    secrets_path = config_dir / SECRETS_FILENAME
    if not secrets_path.is_file():
        return []
    try:
        parsed = yaml.safe_load(secrets_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as err:
        _LOGGER.debug("Could not parse %s for audit: %s", secrets_path, err)
        return []
    return sorted(str(k) for k in parsed) if isinstance(parsed, dict) else []


def should_run_auto_detect(options: dict[str, Any], *, now_utc: datetime | None = None) -> bool:
    """Return True if auto-detection is enabled and not currently snoozed."""
    if not bool(options.get(CONF_AUTO_DETECT_UNMANAGED_SECRETS, True)):
        return False
    snoozed_raw = str(options.get(CONF_UNMANAGED_SNOOZED_UNTIL) or "").strip()
    if snoozed_raw:
        try:
            snoozed_dt = datetime.fromisoformat(snoozed_raw.replace("Z", "+00:00"))
            if snoozed_dt.tzinfo is None:
                snoozed_dt = snoozed_dt.replace(tzinfo=UTC)
            if (now_utc or datetime.now(UTC)) < snoozed_dt:
                return False
        except ValueError:
            pass
    return True


def _build_ignored_set(options: dict[str, Any]) -> set[str]:
    raw = options.get(CONF_IGNORED_UNMANAGED_CREDENTIALS) or []
    return {str(x).strip() for x in raw if str(x).strip()} if isinstance(raw, list) else set()


async def async_scan_unmanaged_credentials(
    hass: HomeAssistant,
    *,
    infisical_entry: Any,
    remote_keys: set[str],
) -> UnmanagedCredentialReport:
    """Scan secrets.yaml, other config entries, and HA YAML files (zero plaintext exposed)."""
    options = dict(getattr(infisical_entry, "options", None) or {})
    ignored = _build_ignored_set(options)
    mapped_pairs = _parse_entry_mappings(options.get(CONF_CONFIG_ENTRY_MAPPINGS))
    config_dir = Path(str(hass.config.config_dir))

    local_keys = await hass.async_add_executor_job(_read_secrets_yaml_keys, config_dir)
    _refs, suspects = await hass.async_add_executor_job(_scan_yaml_refs_and_suspects, config_dir)

    report = UnmanagedCredentialReport(hardcoded_yaml_suspects=suspects[:50])
    for key in local_keys:
        item_id = f"secret:{key}"
        if key in remote_keys or item_id in ignored:
            continue
        report.secrets_yaml_items.append(
            UnmanagedCredentialItem(
                item_id=item_id,
                source="secrets_yaml",
                label=f"secrets.yaml: {key}",
                secret_key=suggest_secret_key(source="secrets_yaml", key=key),
                field=key,
            )
        )

    for entry in hass.config_entries.async_entries():
        if entry.domain == DOMAIN or entry.entry_id == infisical_entry.entry_id:
            continue
        for section in ("data", "options"):
            mapping = getattr(entry, section, None) or {}
            if not isinstance(mapping, Mapping):
                continue
            for fld, val in mapping.items():
                if str(fld).lower() not in CREDENTIAL_FIELDS:
                    continue
                if not isinstance(val, str) or not val.strip():
                    continue
                if (entry.entry_id, str(fld)) in mapped_pairs:
                    continue
                item_id = f"entry:{entry.entry_id}:{fld}"
                if item_id in ignored:
                    continue
                report.config_entry_items.append(
                    UnmanagedCredentialItem(
                        item_id=item_id,
                        source="config_entry",
                        label=f"{entry.domain} ({entry.title}): {fld}",
                        secret_key=suggest_secret_key(
                            source="config_entry",
                            key=str(fld),
                            domain=entry.domain,
                            field_name=str(fld),
                        ),
                        field=str(fld),
                        entry_id=entry.entry_id,
                        entry_domain=entry.domain,
                        entry_section=section,
                    )
                )

    return report


def resolve_credential_value(hass: HomeAssistant, item: UnmanagedCredentialItem) -> str | None:
    """Read credential value strictly in-memory during explicit user-approved sync."""
    if item.source == "secrets_yaml":
        secrets_path = Path(str(hass.config.config_dir)) / SECRETS_FILENAME
        if not secrets_path.is_file():
            return None
        parsed = yaml.safe_load(secrets_path.read_text(encoding="utf-8")) or {}
        if isinstance(parsed, dict) and item.field in parsed and parsed[item.field] is not None:
            return str(parsed[item.field])
        return None
    if item.source == "config_entry":
        entry = hass.config_entries.async_get_entry(item.entry_id)
        if entry is None:
            return None
        src = getattr(entry, item.entry_section, None) or {}
        raw = src.get(item.field) if isinstance(src, Mapping) else None
        return str(raw) if isinstance(raw, str) and raw.strip() else None
    return None
