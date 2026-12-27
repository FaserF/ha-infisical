"""Constants for the Infisical Home Assistant integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "infisical"
MANUFACTURER = "Infisical"
MODEL = "Secrets Manager"

# Defaults
DEFAULT_HOST = "https://app.infisical.com"
DEFAULT_ENVIRONMENT = "prod"
DEFAULT_SECRET_PATH = "/"
DEFAULT_FILES_SECRET_PATH = "/files"
DEFAULT_SCAN_INTERVAL = 300
DEFAULT_BACKUP_RETENTION = 10
MIN_SCAN_INTERVAL = 30
MAX_SCAN_INTERVAL = 86400

# Authentication methods
AUTH_METHOD_UNIVERSAL = "universal_auth"
AUTH_METHOD_TOKEN = "access_token"
AUTH_METHODS = [AUTH_METHOD_UNIVERSAL, AUTH_METHOD_TOKEN]

# Config entry data keys
CONF_HOST = "host"
CONF_AUTH_METHOD = "auth_method"
CONF_CLIENT_ID = "client_id"
CONF_CLIENT_SECRET = "client_secret"
CONF_ACCESS_TOKEN = "access_token"
CONF_PROJECT_ID = "project_id"
CONF_ENVIRONMENT = "environment"
CONF_SECRET_PATH = "secret_path"

# Option keys
CONF_SCAN_INTERVAL = "scan_interval"
CONF_AUTO_SYNC = "auto_sync"
CONF_SYNC_SECRETS_YAML = "sync_secrets_yaml"
CONF_PRESERVE_UNMANAGED = "preserve_unmanaged"
CONF_FILES_SECRET_PATH = "files_secret_path"
CONF_FILE_MAPPINGS = "file_mappings"
CONF_CONFIG_ENTRY_MAPPINGS = "config_entry_mappings"
CONF_AUTO_RELOAD_YAML = "auto_reload_yaml"
CONF_AUTO_RESTART_CORE = "auto_restart_core"
CONF_WEBHOOK_ENABLED = "webhook_enabled"
CONF_WEBHOOK_ID = "webhook_id"
CONF_WEBHOOK_SECRET = "webhook_secret"
CONF_WEBHOOK_MAPPINGS = "webhook_mappings"
CONF_BACKUP_RETENTION = "backup_retention"
CONF_ALLOWED_SECRET_KEYS = "allowed_secret_keys"
CONF_ALLOWED_ENTRY_DOMAINS = "allowed_entry_domains"
CONF_ALLOWED_ENTRY_FIELDS = "allowed_entry_fields"
CONF_ALLOWED_FILE_PATHS = "allowed_file_paths"
CONF_WEBHOOK_REQUIRE_TIMESTAMP = "webhook_require_timestamp"

# Unmanaged credential auto-detection
CONF_AUTO_DETECT_UNMANAGED_SECRETS = "auto_detect_unmanaged_secrets"
CONF_IGNORED_UNMANAGED_CREDENTIALS = "ignored_unmanaged_credentials"
CONF_UNMANAGED_SNOOZED_UNTIL = "unmanaged_snoozed_until"
ISSUE_UNMANAGED_CREDENTIALS_PREFIX = "unmanaged_credentials_detected_"
ISSUE_HARDCODED_YAML_PREFIX = "hardcoded_yaml_credentials_"

# Files & backups
SECRETS_FILENAME = "secrets.yaml"
BACKUP_DIR_NAME = ".infisical_backups"

# Keys that typically require a Home Assistant Core restart when changed
RESTART_REQUIRED_KEYS: tuple[str, ...] = (
    "recorder_db_url",
    "db_url",
    "http_",
    "ssl_",
    "google_assistant_",
)

# Safe YAML reload targets
SAFE_RELOAD_SERVICES: tuple[tuple[str, str], ...] = (
    ("script", "reload"),
    ("automation", "reload"),
    ("template", "reload"),
    ("group", "reload"),
    ("scene", "reload"),
)

# Platforms
PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SWITCH,
    Platform.UPDATE,
]

# Events
EVENT_SECRETS_SYNCED = "infisical_secrets_synced"
EVENT_DRIFT_DETECTED = "infisical_drift_detected"
EVENT_WEBHOOK_RECEIVED = "infisical_webhook_received"

# Repair issue IDs
ISSUE_RESTART_REQUIRED = "restart_required"
ISSUE_DRIFT_DETECTED = "drift_detected"
ISSUE_SYNC_ERROR = "sync_error"

# Sync status enum values
STATUS_OK = "ok"
STATUS_DRIFT = "drift"
STATUS_ERROR = "error"
STATUS_RESTART_REQUIRED = "restart_required"
SYNC_STATUS_OPTIONS = [STATUS_OK, STATUS_DRIFT, STATUS_ERROR, STATUS_RESTART_REQUIRED]

# Service names
SERVICE_GET_SECRET = "get_secret"
SERVICE_GET_SECRETS = "get_secrets"
SERVICE_LIST_KEYS = "list_keys"
SERVICE_SET_SECRET = "set_secret"
SERVICE_DELETE_SECRET = "delete_secret"
SERVICE_SYNC_NOW = "sync_now"
SERVICE_IMPORT_SECRETS_YAML = "import_secrets_yaml"
SERVICE_SYNC_FILE = "sync_file"
SERVICE_SYNC_FAKE_SECRETS = "sync_fake_secrets"
SERVICE_AUDIT_SECRETS = "audit_secrets"
SERVICE_PREVIEW_MIGRATION = "preview_migration"
SERVICE_BULK_MAP_CONFIG_ENTRIES = "bulk_map_config_entries"

# Webhook headers
WEBHOOK_SIGNATURE_HEADER = "x-infisical-signature"
WEBHOOK_TIMESTAMP_HEADER = "x-infisical-timestamp"
WEBHOOK_NONCE_HEADER = "x-infisical-nonce"
