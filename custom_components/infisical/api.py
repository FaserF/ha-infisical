"""Async wrapper around the official infisicalsdk Python SDK."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, TypeVar

from homeassistant.core import HomeAssistant
from infisical_sdk import APIError, InfisicalSDKClient
from infisical_sdk import InfisicalError as SdkInfisicalError
from requests import exceptions as requests_exceptions

from .const import AUTH_METHOD_UNIVERSAL
from .exceptions import (
    CannotConnect,
    InfisicalError,
    InvalidAuth,
    SecretNotFoundError,
)
from .sync_engine import SecretItem

_LOGGER = logging.getLogger(__name__)
_T = TypeVar("_T")


def _status_code_from_error(err: Exception) -> int | None:
    """Extract HTTP status code from an Infisical SDK exception if available."""
    code = getattr(err, "status_code", None)
    if isinstance(code, int):
        return code
    response = getattr(err, "response", None)
    if isinstance(response, dict) and isinstance(response.get("statusCode"), int):
        return int(response["statusCode"])
    return None


def _map_sdk_error(err: Exception) -> InfisicalError:
    """Map infisicalsdk and requests errors into typed HA exceptions."""
    if isinstance(
        err,
        (
            requests_exceptions.ConnectionError,
            requests_exceptions.Timeout,
            requests_exceptions.SSLError,
        ),
    ):
        return CannotConnect(f"Cannot reach Infisical server: {err}")

    status = _status_code_from_error(err)
    if status in (401, 403):
        return InvalidAuth(f"Infisical authentication failed (HTTP {status})")
    if status == 404:
        return SecretNotFoundError(f"Infisical resource not found (HTTP {status})")
    if isinstance(err, (APIError, SdkInfisicalError)):
        msg = str(getattr(err, "message", err))
        lower = msg.lower()
        if (
            "unauthorized" in lower
            or "invalid credentials" in lower
            or "forbidden" in lower
        ):
            return InvalidAuth(f"Infisical authentication failed: {msg}")
        if "not found" in lower:
            return SecretNotFoundError(f"Infisical resource not found: {msg}")
        return InfisicalError(f"Infisical API error: {msg}")
    return InfisicalError(f"Unexpected Infisical error: {err}")


def _to_secret_item(raw: Any, default_path: str, default_env: str) -> SecretItem:
    """Convert an infisicalsdk BaseSecret into a SecretItem dataclass."""
    return SecretItem(
        key=str(getattr(raw, "secretKey", "")),
        value=str(getattr(raw, "secretValue", "") or ""),
        path=str(getattr(raw, "secretPath", None) or default_path),
        environment=str(getattr(raw, "environment", None) or default_env),
        version=getattr(raw, "version", None),
        updated_at=getattr(raw, "updatedAt", None),
        comment=getattr(raw, "secretComment", None),
    )


class InfisicalApiClient:
    """Non-blocking wrapper around InfisicalSDKClient using Home Assistant's executor."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        host: str,
        project_id: str,
        auth_method: str,
        client_id: str | None = None,
        client_secret: str | None = None,
        access_token: str | None = None,
        client_factory: Callable[..., Any] = InfisicalSDKClient,
    ) -> None:
        """Initialize the Infisical API wrapper."""
        self.hass = hass
        self.host = host.rstrip("/")
        self.project_id = project_id
        self.auth_method = auth_method
        self._client_id = client_id or ""
        self._client_secret = client_secret or ""
        self._access_token = access_token or ""
        self._client_factory = client_factory
        self._client: Any | None = None
        self._auth_lock = asyncio.Lock()
        self._authenticated = False
        self.last_latency_ms: float | None = None

    def _build_client(self) -> Any:
        """Construct the underlying SDK client."""
        if self.auth_method == AUTH_METHOD_UNIVERSAL:
            return self._client_factory(host=self.host, cache_ttl=0)
        return self._client_factory(
            host=self.host, token=self._access_token, cache_ttl=0
        )

    def _scrub_secrets(self, text: str) -> str:
        """Redact configured credentials if reflected inside SDK error strings."""
        cleaned = text
        for secret in (self._client_secret, self._access_token, self._client_id):
            if secret and len(secret) >= 4:
                cleaned = cleaned.replace(secret, "**REDACTED**")
        return cleaned

    def _map_error(self, err: Exception) -> InfisicalError:
        """Map SDK errors and scrub any reflected credentials from message."""
        mapped = _map_sdk_error(err)
        msg = self._scrub_secrets(str(mapped))
        if msg != str(mapped):
            return type(mapped)(msg)
        return mapped

    async def _ensure_client(self) -> Any:
        """Return an initialized client instance."""
        if self._client is None:
            self._client = await self.hass.async_add_executor_job(self._build_client)
        return self._client

    async def async_authenticate(self, *, force: bool = False) -> None:
        """Authenticate using Universal Auth or verify token configuration."""
        async with self._auth_lock:
            if self._authenticated and not force:
                return
            client = await self._ensure_client()
            if self.auth_method == AUTH_METHOD_UNIVERSAL:
                if not (self._client_id and self._client_secret):
                    raise InvalidAuth(
                        "Universal Auth client_id and client_secret required"
                    )
                try:
                    await self.hass.async_add_executor_job(
                        lambda: client.auth.universal_auth.login(
                            client_id=self._client_id,
                            client_secret=self._client_secret,
                        )
                    )
                except Exception as err:
                    self._authenticated = False
                    raise self._map_error(err) from err
            elif not self._access_token:
                raise InvalidAuth("Access token is required")
            self._authenticated = True

    async def _call(self, fn: Callable[[Any], _T], *, retry_auth: bool = True) -> _T:
        """Execute a synchronous SDK call in the executor with latency tracking and re-auth."""
        await self.async_authenticate()
        client = await self._ensure_client()
        start = time.monotonic()
        try:
            result = await self.hass.async_add_executor_job(fn, client)
            self.last_latency_ms = round((time.monotonic() - start) * 1000.0, 1)
            return result
        except Exception as err:
            self.last_latency_ms = round((time.monotonic() - start) * 1000.0, 1)
            mapped = self._map_error(err)
            if (
                retry_auth
                and isinstance(mapped, InvalidAuth)
                and self.auth_method == AUTH_METHOD_UNIVERSAL
            ):
                _LOGGER.debug("Infisical token expired; attempting re-authentication")
                await self.async_authenticate(force=True)
                return await self._call(fn, retry_auth=False)
            raise mapped from err

    async def async_list_secrets(
        self,
        secret_path: str,
        environment: str,
        *,
        expand_references: bool = False,
        include_imports: bool = False,
    ) -> list[SecretItem]:
        """List secrets at the given path and environment."""
        response = await self._call(
            lambda c: c.secrets.list_secrets(
                environment_slug=environment,
                secret_path=secret_path,
                project_id=self.project_id,
                expand_secret_references=expand_references,
                view_secret_value=True,
                recursive=False,
                include_imports=include_imports,
            )
        )
        raw_secrets = getattr(response, "secrets", None) or []
        return [_to_secret_item(item, secret_path, environment) for item in raw_secrets]

    async def async_get_secret(
        self,
        key: str,
        secret_path: str,
        environment: str,
        *,
        expand_references: bool = True,
    ) -> SecretItem:
        """Fetch a single secret by name."""
        raw = await self._call(
            lambda c: c.secrets.get_secret_by_name(
                secret_name=key,
                environment_slug=environment,
                secret_path=secret_path,
                project_id=self.project_id,
                expand_secret_references=expand_references,
                view_secret_value=True,
            )
        )
        return _to_secret_item(raw, secret_path, environment)

    async def async_create_secret(
        self,
        key: str,
        value: str,
        secret_path: str,
        environment: str,
        *,
        comment: str | None = None,
    ) -> SecretItem:
        """Create a new secret in Infisical."""
        raw = await self._call(
            lambda c: c.secrets.create_secret_by_name(
                secret_name=key,
                secret_path=secret_path,
                environment_slug=environment,
                project_id=self.project_id,
                secret_value=value,
                secret_comment=comment,
            )
        )
        return _to_secret_item(raw, secret_path, environment)

    async def async_update_secret(
        self,
        key: str,
        value: str,
        secret_path: str,
        environment: str,
        *,
        comment: str | None = None,
    ) -> SecretItem:
        """Update an existing secret in Infisical."""
        raw = await self._call(
            lambda c: c.secrets.update_secret_by_name(
                current_secret_name=key,
                secret_path=secret_path,
                environment_slug=environment,
                project_id=self.project_id,
                secret_value=value,
                secret_comment=comment,
            )
        )
        return _to_secret_item(raw, secret_path, environment)

    async def async_upsert_secret(
        self,
        key: str,
        value: str,
        secret_path: str,
        environment: str,
        *,
        comment: str | None = None,
    ) -> tuple[SecretItem, str]:
        """Create or update a secret, returning (item, 'created'|'updated')."""
        try:
            item = await self.async_get_secret(key, secret_path, environment)
        except SecretNotFoundError:
            created = await self.async_create_secret(
                key, value, secret_path, environment, comment=comment
            )
            return created, "created"
        if item.value == value and comment is None:
            return item, "unchanged"
        updated = await self.async_update_secret(
            key, value, secret_path, environment, comment=comment
        )
        return updated, "updated"

    async def async_delete_secret(
        self,
        key: str,
        secret_path: str,
        environment: str,
    ) -> None:
        """Delete a secret by name."""
        await self._call(
            lambda c: c.secrets.delete_secret_by_name(
                secret_name=key,
                secret_path=secret_path,
                environment_slug=environment,
                project_id=self.project_id,
            )
        )

    async def async_list_folders(self, path: str, environment: str) -> list[str]:
        """List child folder names under the given path."""
        response = await self._call(
            lambda c: c.folders.list_folders(
                project_id=self.project_id,
                environment_slug=environment,
                path=path,
                recursive=False,
            )
        )
        folders = getattr(response, "folders", None) or []
        return [str(getattr(f, "name", "")) for f in folders if getattr(f, "name", "")]

    async def async_ensure_folder(self, full_path: str, environment: str) -> None:
        """Ensure every segment of a folder path exists."""
        parent = "/"
        for segment in [p for p in full_path.strip("/").split("/") if p]:
            try:
                await self._call(
                    lambda c, seg=segment, par=parent: c.folders.create_folder(
                        name=seg,
                        environment_slug=environment,
                        project_id=self.project_id,
                        path=par,
                    )
                )
            except InfisicalError as err:
                if "already exist" not in str(err).lower() and "400" not in str(err):
                    raise
            parent = f"{parent.rstrip('/')}/{segment}"
