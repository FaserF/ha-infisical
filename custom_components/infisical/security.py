"""Security hardening helpers for ha-infisical (allowlists, replay guard, leak check)."""

from __future__ import annotations

import hashlib
import hmac
import time
from collections import OrderedDict
from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Any

from homeassistant.exceptions import ServiceValidationError

DEFAULT_WEBHOOK_MAX_SKEW_SECONDS = 300
MAX_REPLAY_NONCES = 1024


def _parse_allowlist(raw: Any) -> frozenset[str]:
    if not raw:
        return frozenset()
    if isinstance(raw, str):
        items = [p.strip() for p in raw.replace("\n", ",").split(",")]
    elif isinstance(raw, Iterable):
        items = [str(p).strip() for p in raw]
    else:
        return frozenset()
    return frozenset(i for i in items if i)


def validate_secret_key_allowed(key: str, allowed_raw: Any) -> None:
    """Enforce optional secret-key allowlist (empty allowlist permits all keys)."""
    allow = _parse_allowlist(allowed_raw)
    if allow and key not in allow:
        raise ServiceValidationError(
            f"Secret key '{key}' is not in allowed_secret_keys allowlist"
        )


def validate_entry_mapping_allowed(
    domain: str,
    field: str,
    allowed_domains_raw: Any,
    allowed_fields_raw: Any,
) -> None:
    """Enforce least-privilege domain/field allowlists for config-entry mappings."""
    domains = _parse_allowlist(allowed_domains_raw)
    if domains and domain not in domains:
        raise ServiceValidationError(
            f"Config entry domain '{domain}' is not in allowed_entry_domains"
        )
    fields = _parse_allowlist(allowed_fields_raw)
    if fields and field not in fields and f"{domain}.{field}" not in fields:
        raise ServiceValidationError(
            f"Config entry field '{domain}.{field}' is not in allowed_entry_fields"
        )


def validate_file_path_allowed(target_path: str, allowed_paths_raw: Any) -> str:
    """Validate relative target path (anti-traversal) and optional allowlist."""
    raw = (target_path or "").strip().replace("\\", "/")
    if not raw or raw.startswith("/"):
        raise ServiceValidationError("Secret file path must be relative to /config/")
    rel = PurePosixPath(raw)
    if ".." in rel.parts or rel.parts[0] in ("", "."):
        raise ServiceValidationError(f"Unsafe secret file path rejected: {target_path}")
    normalized = rel.as_posix()
    allow = _parse_allowlist(allowed_paths_raw)
    if allow and normalized not in allow:
        raise ServiceValidationError(
            f"Secret file path '{normalized}' is not in allowed_file_paths"
        )
    return normalized


class WebhookReplayGuard:
    """Bounded timestamp + nonce replay protector for HMAC-signed webhooks."""

    def __init__(self, max_skew_seconds: int = DEFAULT_WEBHOOK_MAX_SKEW_SECONDS) -> None:
        self._max_skew = max_skew_seconds
        self._seen: OrderedDict[str, float] = OrderedDict()

    def verify_timestamp_and_nonce(
        self,
        timestamp_header: str | None,
        nonce_header: str | None,
        *,
        now: float | None = None,
    ) -> bool:
        """Return False if timestamp is missing/skewed or nonce was already seen."""
        if not timestamp_header:
            return False
        try:
            ts = float(timestamp_header.strip())
        except ValueError:
            return False
        current = time.time() if now is None else now
        if abs(current - ts) > self._max_skew:
            return False
        if nonce_header:
            nonce = nonce_header.strip()
            if not nonce or nonce in self._seen:
                return False
            self._seen[nonce] = current
            while len(self._seen) > MAX_REPLAY_NONCES:
                self._seen.popitem(last=False)
        return True


def verify_signed_webhook_payload(
    body: bytes,
    signature: str | None,
    secret: str,
    *,
    timestamp: str | None = None,
    nonce: str | None = None,
    replay_guard: WebhookReplayGuard | None = None,
    require_timestamp: bool = False,
) -> bool:
    """Fail-closed HMAC-SHA256 verification with optional replay protection."""
    if not secret or not signature:
        return False
    provided = signature.strip()
    if provided.startswith("sha256="):
        provided = provided.split("=", 1)[1]
    signed_bytes = (
        f"{timestamp.strip()}.".encode() + body if timestamp else body
    )
    expected = hmac.new(secret.encode("utf-8"), signed_bytes, hashlib.sha256).hexdigest()
    legacy_expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    if not (
        hmac.compare_digest(expected, provided)
        or (not require_timestamp and hmac.compare_digest(legacy_expected, provided))
    ):
        return False
    if require_timestamp and replay_guard is not None:
        return replay_guard.verify_timestamp_and_nonce(timestamp, nonce)
    return True


def contains_known_secret_value(text: str, secret_values: Iterable[str]) -> bool:
    """Return True if any non-trivial secret value appears verbatim in text."""
    if not text:
        return False
    for val in secret_values:
        if val and len(val) >= 6 and val in text:
            return True
    return False
