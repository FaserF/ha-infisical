# Infisical for Home Assistant

<!-- ha-marketplace:exclude-start -->
[![HACS](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![CI](https://github.com/FaserF/ha-infisical/actions/workflows/ci.yml/badge.svg)](https://github.com/FaserF/ha-infisical/actions/workflows/ci.yml)
[![Linter](https://github.com/FaserF/ha-infisical/actions/workflows/linter.yml/badge.svg)](https://github.com/FaserF/ha-infisical/actions/workflows/linter.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
<!-- ha-marketplace:exclude-end -->

Make **Infisical** (Cloud or Self-Hosted) the **Single Source of Truth (SSoT)** for your Home Assistant secrets — powered by the official `infisicalsdk` Python SDK.

## ✨ Features

- **Strict Pull SSoT Sync to `secrets.yaml`**: Atomic writes (`tempfile` + `chmod 0600` + `os.replace`), SHA-256 value-free diffing, timestamped backups with retention pruning, and optional preservation of unmanaged local keys.
- **Secret File Sync**: Map Infisical secrets (e.g., `SERVICE_ACCOUNT.json`, certificates, keys) directly to validated relative paths inside `/config/` with anti-traversal protection and `0600` permissions.
- **Config Entry Field Mapping**: Optionally sync secret values into other integrations' config entries exclusively via official HA APIs (`async_update_entry` + `async_reload`) — never touching `.storage/core.config_entries` on disk.
- **Runtime Secret Access & CRUD Services**: Retrieve secrets safely at runtime via `infisical.get_secret` (`SupportsResponse.ONLY`), list key metadata via `infisical.list_keys`, manage secrets (`set_secret`, `delete_secret`), bootstrap existing `secrets.yaml` (`import_secrets_yaml`), and trigger immediate syncs (`sync_now`, `sync_file`).
- **Real-Time & Scheduled Updates**: Configurable polling (default 300s), manual buttons, plus an optional HA webhook endpoint (`/api/webhook/<id>`) with HMAC-SHA256 signature verification.
- **Safe Reload & Restart Governance**: Automatically triggers safe YAML reloads (`script`, `automation`, `template`, `group`, `scene`) after changes, raises HA Repair Issues for restart-required keys (e.g. `recorder_db_url`), and offers an opt-in auto-restart toggle (disabled by default).
- **Zero Plaintext Leakage**: Entity states, attributes, logs, events, and diagnostics **never** contain plaintext secret values — only key names, counts, timestamps, latency, and status enums.
- **Full HA 2026.12+ Standards**: Typed entities, EN/DE translations, re-authentication flow, repair issues, redacted diagnostics (`ISSUE_KEYS_TO_REDACT`), and `UpdateFailedUnreachable`.

<!-- ha-marketplace:exclude-start -->
## Installation

### Via HACS (Custom Repository)

1. Open **HACS** → **Integrations** → **⋮** → **Custom repositories**.
2. Add `https://github.com/FaserF/ha-infisical` with category **Integration**.
3. Search for **Infisical**, install it, and restart Home Assistant.

### Manual

1. Copy `custom_components/infisical/` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## ⚙️ Setup

### 1. Create an Infisical Machine Identity (Recommended)

1. In your Infisical project, create a folder such as `/homeassistant` (and optionally `/homeassistant/files` for file secrets).
2. Create a **Machine Identity** using **Universal Auth** with least-privilege access to that project/environment/path.
3. Copy the **Client ID**, **Client Secret**, **Project ID**, and **Environment slug** (e.g., `prod`).

### 2. Add the Integration in Home Assistant

1. Go to **Settings** → **Devices & Services** → **Add Integration** → **Infisical**.
2. Enter your Infisical URL (`https://app.infisical.com` or your self-hosted URL), authentication method (`universal_auth` or `access_token`), credentials, project ID, environment, and secret folder path.
3. To bootstrap existing `secrets.yaml` entries into Infisical, call `infisical.import_secrets_yaml` (defaults to `overwrite: false`).

## 📊 Entities (Metadata Only)

| Platform | Entity | Description |
|---|---|---|
| Sensor | `secrets_count` | Number of secrets in the configured Infisical path |
| Sensor | `synced_keys_count` | Number of secrets matching local `secrets.yaml` |
| Sensor | `drifted_keys_count` | Number of differing keys (`drifted_keys` names in attributes) |
| Sensor | `managed_files_count` | Number of configured file mappings |
| Sensor | `managed_entries_count` | Number of configured config entry mappings |
| Sensor | `folders_count` | Number of child folders in Infisical path |
| Sensor | `last_sync` | Timestamp of last sync check |
| Sensor | `last_sync_status` | Enum: `ok`, `drift`, `error`, `restart_required` |
| Sensor | `api_latency` | Last Infisical API round-trip latency (ms, diagnostic) |
| Sensor | `webhook_events_count` | Webhook triggers received (diagnostic) |
| Binary Sensor | `connected` | Connectivity to Infisical API |
| Binary Sensor | `in_sync` | Connected with zero drifted keys |
| Binary Sensor | `drift_detected` | Problem sensor when drift is detected |
| Binary Sensor | `restart_required` | Problem sensor when restart-required keys changed |
| Binary Sensor | `webhook_active` | Whether the webhook listener is registered (diagnostic) |
| Button | `sync_now` | Trigger immediate synchronization |
| Button | `check_drift` | Refresh drift check without writing files |
| Button | `reload_yaml` | Trigger safe YAML reloads |
| Switch | `auto_sync_enabled` | Pause or resume automatic synchronization |

## 🛠️ Services

| Service | Response | Description |
|---|---|---|
| `infisical.get_secret` | `ONLY` | Fetch a secret value at runtime (O(1) cached, never stored in Recorder) |
| `infisical.get_secrets` | `ONLY` | Batch-resolve multiple secrets from memory cache with defaults (zero Recorder storage) |
| `infisical.list_keys` | `ONLY` | List secret metadata (keys, versions, timestamps — never values) |
| `infisical.set_secret` | None | Create or update a secret in Infisical |
| `infisical.delete_secret` | None | Delete a secret in Infisical |
| `infisical.sync_now` | Optional | Run immediate sync (supports `dry_run: true`) |
| `infisical.import_secrets_yaml` | Optional | Bootstrap keys from local `secrets.yaml` to Infisical |
| `infisical.sync_file` | None | Sync one secret to a validated relative file in `/config/` |
| `infisical.sync_fake_secrets` | Optional | Scan `!secret` tags and write deterministic `secrets.fake.yaml` |

## 🔗 Dynamic Secret Webhook Forwarder & Subprocess Store

- Configure `webhook_mappings` (`{alias: infisical_secret_key}`) in entry options to dynamically register secret HA webhooks and fire `infisical_webhook_received` events (`alias`, `method`, `json`, `data`, `query`) with zero tokens in `automations.yaml`.
- Each sync atomically writes `/config/.storage/infisical_runtime_secrets.json` (`0600`) for zero-leak subprocess secret injection.

## 🔒 Security Model

- Plaintext secrets are **never** written to entity states, entity attributes, Home Assistant events, logs, or diagnostics.
- Runtime retrieval uses `SupportsResponse.ONLY` so values stay out of the Recorder database.
- Backups and synced files are written atomically with `0600` POSIX permissions.
- File sync targets are strictly validated against `hass.config.config_dir` to block path traversal.
- Optional webhooks validate HMAC-SHA256 signatures via `hmac.compare_digest`.

## 🔧 Troubleshooting

- **Auth errors / Re-authentication prompt**: Rotate your Universal Auth client secret or access token in Infisical and complete the re-authentication flow in **Settings** → **Devices & Services**.
- **Restart required repair issue**: Keys matching `recorder_db_url`, `db_url`, `http_*`, `ssl_*`, or `google_assistant_*` are parsed only at boot. Restart Home Assistant Core to apply them.

## 🗑️ Removal

1. Go to **Settings** → **Devices & Services** → **Infisical** → **⋮** → **Delete**.
2. Optionally remove `custom_components/infisical/` and restart Home Assistant. Your existing `secrets.yaml` and backups in `.infisical_backups/` remain untouched.
