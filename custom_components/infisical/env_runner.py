"""Atomic 0600 runtime secret store & deterministic secrets.fake.yaml generator."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from homeassistant.core import HomeAssistant

RUNTIME_SECRETS_REL = ".storage/infisical_runtime_secrets.json"
_SECRET_TAG_RE = re.compile(r"!secret\s+([a-zA-Z0-9_]+)")


def _atomic_write_0600(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    fd_open = True
    try:
        with os.fdopen(fd, "wb") as handle:
            fd_open = False
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except Exception:
        if fd_open:
            os.close(fd)
        Path(tmp_name).unlink(missing_ok=True)
        raise


def write_runtime_secrets_sync(config_dir: Path, secrets: dict[str, str]) -> Path:
    """Atomically write {key: value} JSON store with 0600 perms for local scripts."""
    target = config_dir / RUNTIME_SECRETS_REL
    payload = json.dumps(dict(sorted(secrets.items())), ensure_ascii=False, indent=2) + "\n"
    _atomic_write_0600(target, payload.encode("utf-8"))
    return target


async def async_write_runtime_secrets(
    hass: HomeAssistant, secrets: dict[str, str]
) -> str:
    """Persist runtime secrets atomically off the event loop."""
    path = await hass.async_add_executor_job(
        write_runtime_secrets_sync, Path(hass.config.config_dir), secrets
    )
    return str(path)


def _dummy_value_for_key(key: str) -> str:
    low = key.lower()
    if "db_url" in low or "database" in low:
        return "mysql://user:password@127.0.0.1/homeassistant?charset=utf8mb4"
    if "url" in low:
        return "https://example.invalid"
    if "chat_id" in low or low.startswith("telegram_chat") or low.endswith("_id"):
        return "123456789"
    if "port" in low:
        return "8123"
    if "lat" in low:
        return "48.1351"
    if "lon" in low or "lng" in low:
        return "11.5820"
    if "email" in low or "mail" in low:
        return "user@example.invalid"
    if "token" in low or "key" in low or "secret" in low or "password" in low:
        return f"dummy_{low}"
    return f"dummy_{low}"


def sync_fake_secrets_sync(config_dir: Path, *, filename: str = "secrets.fake.yaml") -> list[str]:
    """Scan !secret tags across config YAMLs and write deterministic secrets.fake.yaml."""
    keys: set[str] = set()
    for yp in sorted(config_dir.rglob("*.yaml")):
        rel_parts = yp.relative_to(config_dir).parts
        if any(p.startswith(".") or p in ("custom_components", "node_modules") for p in rel_parts):
            continue
        if yp.name in ("secrets.yaml", filename):
            continue
        try:
            text = yp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in _SECRET_TAG_RE.finditer(text):
            keys.add(match.group(1))
    ordered = sorted(keys)
    lines = ["# Auto-generated deterministic placeholder secrets for CI validation"]
    for key in ordered:
        val = _dummy_value_for_key(key)
        lines.append(f'{key}: "{val}"')
    target = config_dir / filename
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ordered


async def async_sync_fake_secrets(
    hass: HomeAssistant, *, filename: str = "secrets.fake.yaml"
) -> list[str]:
    """Async wrapper generating deterministic secrets.fake.yaml."""
    return await hass.async_add_executor_job(
        sync_fake_secrets_sync, Path(hass.config.config_dir), filename=filename
    )
