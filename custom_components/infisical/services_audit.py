"""Audit, migration preview, and bulk config-entry mapping helpers for ha-infisical."""

from __future__ import annotations

import re
import stat
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CONF_ALLOWED_ENTRY_DOMAINS,
    CONF_ALLOWED_ENTRY_FIELDS,
    CONF_ALLOWED_FILE_PATHS,
    CONF_ALLOWED_SECRET_KEYS,
    CONF_CONFIG_ENTRY_MAPPINGS,
    CONF_FILE_MAPPINGS,
    SECRETS_FILENAME,
)
from .security import (
    validate_entry_mapping_allowed,
    validate_file_path_allowed,
    validate_secret_key_allowed,
)

_SECRET_REF_RE = re.compile(r"!secret\s+([A-Za-z0-9_.-]+)")
_SUSPECT_LITERAL_RE = re.compile(
    r"(?i)^\s*(?:api[_-]?key|access[_-]?token|client[_-]?secret|password|bearer_token)\s*:\s*['\"]?(?!\s*!secret)([A-Za-z0-9_\-.+/=]{12,})"
)


def _scan_yaml_refs_and_suspects(config_dir: Path) -> tuple[set[str], list[str]]:
    refs: set[str] = set()
    suspects: list[str] = []
    for path in sorted(config_dir.glob("*.yaml")):
        if path.name in (SECRETS_FILENAME, "secrets.fake.yaml"):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            refs.update(_SECRET_REF_RE.findall(line))
            if _SUSPECT_LITERAL_RE.match(line):
                suspects.append(f"{path.name}:{lineno}")
    return refs, suspects


def _check_file_perms(config_dir: Path, file_mappings: Any) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if not isinstance(file_mappings, list):
        return issues
    for item in file_mappings:
        if not isinstance(item, dict):
            continue
        rel = str(item.get("path") or item.get("target_path") or "").strip()
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            continue
        fpath = config_dir / rel
        if not fpath.is_file():
            issues.append({"path": rel, "issue": "missing"})
            continue
        mode = stat.S_IMODE(fpath.stat().st_mode)
        if mode & 0o077:
            issues.append({"path": rel, "issue": "permissive_mode", "mode": oct(mode)})
    return issues


async def async_audit_secrets(hass: HomeAssistant, coord: Any) -> dict[str, Any]:
    """Return value-free security & drift audit for HA secrets and mappings."""
    config_dir = Path(hass.config.config_dir)
    refs, suspects = await hass.async_add_executor_job(
        _scan_yaml_refs_and_suspects, config_dir
    )
    opts = coord.config_entry.options or {}
    file_issues = await hass.async_add_executor_job(
        _check_file_perms, config_dir, opts.get(CONF_FILE_MAPPINGS)
    )
    known_keys = set(getattr(coord, "known_keys", None) or getattr(coord.data, "remote_keys", set()) or ())
    unmanaged_refs = sorted(k for k in refs if known_keys and k not in known_keys)
    drifted = list(getattr(coord.data, "drifted_keys", []) or [])
    return {
        "secret_refs_count": len(refs),
        "unmanaged_refs": unmanaged_refs,
        "drifted_keys": drifted,
        "hardcoded_suspects": suspects[:50],
        "file_permission_issues": file_issues,
        "values_exposed": False,
    }


async def async_preview_migration(hass: HomeAssistant, coord: Any) -> dict[str, Any]:
    """Dry-run summary showing what import, file sync, and entry mappings would touch."""
    config_dir = Path(hass.config.config_dir)
    opts = coord.config_entry.options or {}
    secrets_path = config_dir / SECRETS_FILENAME
    local_keys: list[str] = []
    if secrets_path.is_file():
        def _read_keys() -> list[str]:
            import yaml

            parsed = yaml.safe_load(secrets_path.read_text(encoding="utf-8")) or {}
            return sorted(str(k) for k in parsed) if isinstance(parsed, dict) else []

        local_keys = await hass.async_add_executor_job(_read_keys)
    known_keys = set(getattr(coord.data, "remote_keys", set()) or ())
    to_import = [k for k in local_keys if k not in known_keys]
    entry_maps = opts.get(CONF_CONFIG_ENTRY_MAPPINGS) or []
    file_maps = opts.get(CONF_FILE_MAPPINGS) or []
    return {
        "dry_run": True,
        "local_secrets_count": len(local_keys),
        "keys_missing_in_infisical": to_import,
        "configured_file_mappings_count": len(file_maps) if isinstance(file_maps, list) else 0,
        "configured_entry_mappings_count": len(entry_maps) if isinstance(entry_maps, list) else 0,
    }


async def async_bulk_map_config_entries(
    hass: HomeAssistant,
    coord: Any,
    mappings: list[dict[str, Any]],
    *,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Apply multiple allowlist-checked Infisical->ConfigEntry mappings via official HA API."""
    opts = coord.config_entry.options or {}
    applied: list[str] = []
    skipped: list[dict[str, str]] = []
    for item in mappings:
        secret_key = str(item.get("secret_key") or item.get("key") or "").strip()
        domain = str(item.get("domain") or "").strip()
        entry_id = str(item.get("entry_id") or "").strip()
        field = str(item.get("field") or "").strip()
        target = str(item.get("target") or "data").strip()
        if not secret_key or not domain or not field:
            skipped.append({"reason": "missing_required_fields", "item": f"{domain}.{field}"})
            continue
        validate_secret_key_allowed(secret_key, opts.get(CONF_ALLOWED_SECRET_KEYS))
        validate_entry_mapping_allowed(
            domain,
            field,
            opts.get(CONF_ALLOWED_ENTRY_DOMAINS),
            opts.get(CONF_ALLOWED_ENTRY_FIELDS),
        )
        entries = [
            e
            for e in hass.config_entries.async_entries(domain)
            if not entry_id or e.entry_id == entry_id
        ]
        if not entries:
            skipped.append({"reason": "entry_not_found", "item": f"{domain}:{entry_id}"})
            continue
        if dry_run:
            applied.extend(f"{domain}:{e.entry_id}:{target}.{field}<-{secret_key}" for e in entries)
            continue
        secret = await coord.async_get_cached_secret(
            secret_key, coord.secret_path, coord.environment
        )
        for entry in entries:
            if target == "options":
                new_opts = {**(entry.options or {}), field: secret.value}
                hass.config_entries.async_update_entry(entry, options=new_opts)
            else:
                new_data = {**(entry.data or {}), field: secret.value}
                hass.config_entries.async_update_entry(entry, data=new_data)
            applied.append(f"{domain}:{entry.entry_id}:{target}.{field}<-{secret_key}")
    if not dry_run and applied:
        for file_path in opts.get(CONF_ALLOWED_FILE_PATHS) or []:
            validate_file_path_allowed(str(file_path), opts.get(CONF_ALLOWED_FILE_PATHS))
    return {"dry_run": dry_run, "applied": applied, "skipped": skipped}
