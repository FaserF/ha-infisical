<!-- readme:header-start -->
<!-- ha-marketplace:exclude-start -->
<p align="center">
  <img src="https://opengraph.githubassets.com/1/FaserF/ha-infisical" alt="Infisical Banner" width="100%">
</p>
<!-- ha-marketplace:exclude-end -->

# Infisical

<!-- ha-marketplace:exclude-start -->
[![CI](https://img.shields.io/github/actions/workflow/status/FaserF/ha-infisical/ci.yml?label=CI&style=flat-square)](https://github.com/FaserF/ha-infisical/actions/workflows/ci.yml)
[![Downloads](https://img.shields.io/github/downloads/FaserF/ha-infisical/latest/infisical.zip?label=Downloads&style=flat-square)](https://github.com/FaserF/ha-infisical/releases)
[![GitHub Release](https://img.shields.io/github/v/release/FaserF/ha-infisical?style=flat-square)](https://github.com/FaserF/ha-infisical/releases)
[![License](https://img.shields.io/github/license/FaserF/ha-infisical?style=flat-square)](LICENSE)
[![Home Assistant Marketplace](https://img.shields.io/badge/HA-Marketplace-blue?style=flat-square)](https://my.home-assistant.io/redirect/marketplace_repository/?repository=FaserF/ha-infisical&category=integration)
[![Add to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=infisical)
[![Documentation](https://img.shields.io/badge/docs-Documentation-blue?style=flat-square)](https://faserf.github.io/ha-infisical/)
<!-- ha-marketplace:exclude-end -->

Single Source of Truth secret sync and runtime access for Home Assistant via Infisical.

## 🧭 Quick Links

[📖 Docs](https://faserf.github.io/ha-infisical/) · [✨ Features](#-features) · [📦 Installation](#-installation) · [🐛 Issues](https://github.com/FaserF/ha-infisical/issues) · [🏠 All HA Projects](https://faserf.github.io/hassio-addons/store/) · [🤝 Contributing](#-contributing) · [❤️ Support](#-support-this-project) · [📄 License](#-license)
<!-- readme:header-end -->

<!-- readme:docs-start -->
## 📖 Website, Live Demo & Documentation

> Explore the documentation at **[https://faserf.github.io/ha-infisical/](https://faserf.github.io/ha-infisical/)** — configuration guides, usage examples, and troubleshooting.

[🛡️ Security](https://faserf.github.io/ha-infisical/security/)
<!-- readme:docs-end -->

<!-- readme:custom-start -->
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
<!-- readme:custom-end -->

<!-- readme:install-start -->
<!-- ha-marketplace:exclude-start -->
## 📦 Installation

### Home Assistant Marketplace (fka HACS) (Recommended)

1. Open **Home Assistant Marketplace** (or **HACS**) in Home Assistant.
2. Search for **ha-infisical** (or add `https://github.com/FaserF/ha-infisical` as a custom repository).
3. Download the integration and restart Home Assistant.
4. Add the integration via **Settings → Devices & Services → Add Integration** (`infisical`).

> 💡 **Browse all FaserF Home Assistant integrations & add-ons:** [https://faserf.github.io/hassio-addons/store/](https://faserf.github.io/hassio-addons/store/)

<!-- ha-marketplace:exclude-end -->
<!-- readme:install-end -->

<!-- readme:ecosystem-start -->
## 🌐 FaserF Ecosystem

This integration works together with these FaserF Home Assistant companions (browse all in the **[Unified HA Store](https://faserf.github.io/hassio-addons/store/)**):

| Companion | Type | Links |
| :--- | :--- | :--- |
| **ha-oraclecloud** — Oracle Cloud integration | HA Integration | [Docs](https://faserf.github.io/ha-oraclecloud/) · [Store](https://faserf.github.io/hassio-addons/store/ha-oraclecloud/) |

[Store Listing](https://faserf.github.io/hassio-addons/store/ha-infisical/) · [Browse All HA Apps & Integrations](https://faserf.github.io/hassio-addons/store/) · [Optional: HA Sentinel Docs](https://faserf.github.io/ha-sentinel/)
<!-- readme:ecosystem-end -->

<!-- readme:support-start -->
## ❤️ Support This Project

> I maintain this project in my **free time** — bug hunting, new features, and testing on real hardware. Every donation helps keep open-source projects independent and 100% free.

<div align="center">

[![GitHub Sponsors](https://img.shields.io/badge/Sponsor%20on-GitHub-%23EA4AAA?style=for-the-badge&logo=github-sponsors&logoColor=white)](https://github.com/sponsors/FaserF)&nbsp;&nbsp;
[![PayPal](https://img.shields.io/badge/Donate%20via-PayPal-%2300457C?style=for-the-badge&logo=paypal&logoColor=white)](https://paypal.me/FaserF)

</div>

More sponsorship options: [https://github.com/sponsors/FaserF](https://github.com/sponsors/FaserF)
<!-- readme:support-end -->

<!-- readme:footer-start -->
## 🤝 Contributing

Contributions, issues, and feature requests are welcome via the [issues page](https://github.com/FaserF/ha-infisical/issues).

## 📄 License

Distributed under the [MIT License](LICENSE).
<!-- readme:footer-end -->
