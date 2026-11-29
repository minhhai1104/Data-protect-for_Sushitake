"""Domain entities and value objects for Backup-data-to-NAS.

All models in this file are immutable (frozen dataclasses) to prevent
accidental state mutations across threads, workers, and services.
Strictly conforms to docs/ARCHITECTURE_CONTRACT.md section 2.2 and section 5.1.
"""

from dataclasses import dataclass, field
from datetime import datetime

from .enums import (
    AntiSyncShieldStatus,
    CleanupMode,
    DestinationMode,
    FileTransferStatus,
    JobLockStatus,
    PostBackupAction,
    ProtocolType,
    ScheduleType,
    UIState,
    VaultLockState,
)


@dataclass(frozen=True)
class NasProfile:
    """Connection profile and credentials reference for a Synology NAS target."""

    profile_id: str
    name: str
    protocol: ProtocolType
    host: str                          # IP or Hostname of Synology NAS
    port: int                          # Default: SMB=445, FTP/FTPS=21, SFTP=22
    username: str
    credential_key: str                # Reference key stored in Windows Credential Manager
    share_or_root: str                 # Shared folder or root path (e.g. "BackupShare" or "/volume1/backup")
    mac_address: str | None = None  # For Wake-on-LAN (e.g. "00:11:32:XX:XX:XX")
    timeout_sec: int = 30
    passive_mode: bool = True          # Used for FTP/FTPS


@dataclass(frozen=True)
class FolderMapping:
    """Mapping between a local source directory and a subpath on NAS."""

    mapping_id: str
    source_dir: str                    # Absolute path to local source directory on PC
    destination_subpath: str           # Relative subpath under NAS shared folder
    enabled: bool = True


@dataclass(frozen=True)
class FilterRule:
    """Rules to include/exclude files during scanning."""

    exclude_patterns: tuple[str, ...] = (
        "*.tmp",
        "~$*",
        "Thumbs.db",
        "desktop.ini",
        "__pycache__",
        "node_modules",
        ".git",
        "*.part.*",
    )
    include_extensions: tuple[str, ...] = ()  # Empty tuple = accept all extensions (except excluded)
    older_than_days: int | None = None     # If > 0: only process files with mtime older than N days
    min_size_bytes: int | None = None
    max_size_bytes: int | None = None


@dataclass(frozen=True)
class CleanupConfig:
    """Configuration for cleaning up verified files from PC."""

    cleanup_mode: CleanupMode = CleanupMode.NONE
    keep_folder_structure: bool = True        # Keep empty skeleton folders on PC
    require_sha256_verification: bool = True  # Mandatory True when cleanup_mode != NONE


@dataclass(frozen=True)
class ScheduleConfig:
    """Automation schedule parameters for a backup job."""

    schedule_type: ScheduleType = ScheduleType.MANUAL
    time_of_day: str = "22:00"                # 24-hour "HH:MM" format
    days_of_week: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)  # 0=Monday ... 6=Sunday
    interval_minutes: int = 60
    missed_run_catchup: bool = True           # Catch up missed runs upon PC startup
    wake_on_lan_before_run: bool = False      # Send WOL packet to NAS prior to running
    max_retries: int = 3
    retry_backoff_sec: int = 15
    register_windows_task: bool = False       # Synchronize with Windows Task Scheduler


@dataclass(frozen=True)
class PostActionConfig:
    """Actions performed upon backup completion."""

    action: PostBackupAction = PostBackupAction.NONE
    countdown_seconds: int = 60               # Countdown dialog duration allowing user abort
    only_on_success: bool = True              # Only trigger power action if run finished cleanly


@dataclass(frozen=True)
class NotificationConfig:
    """Notification channels configuration."""

    enable_windows_toast: bool = True
    enable_telegram: bool = False
    telegram_bot_token_key: str | None = None  # Key stored in keyring
    telegram_chat_id: str | None = None


@dataclass(frozen=True)
class BackupJob:
    """Primary domain entity defining a complete backup workflow configuration."""

    job_id: str
    name: str
    nas_profile_id: str
    folder_mappings: tuple[FolderMapping, ...]
    destination_mode: DestinationMode = DestinationMode.INCREMENTAL_TREE
    filter_rule: FilterRule = field(default_factory=FilterRule)
    cleanup_config: CleanupConfig = field(default_factory=CleanupConfig)
    schedule_config: ScheduleConfig = field(default_factory=ScheduleConfig)
    post_action_config: PostActionConfig = field(default_factory=PostActionConfig)
    notification_config: NotificationConfig = field(default_factory=NotificationConfig)
    chunk_size_bytes: int = 4 * 1024 * 1024   # Default 4 MB streaming chunk
    enabled: bool = True
    last_run_at: datetime | None = None


@dataclass(frozen=True)
class SourceFileSnapshot:
    """Point-in-time metadata snapshot of a source file on PC."""

    source_path: str
    relative_path: str
    size_bytes: int
    mtime_ns: int
    sha256_hex: str | None = None


@dataclass(frozen=True)
class RemoteFileStat:
    """Metadata of an existing file on Synology NAS."""

    remote_path: str
    exists: bool
    size_bytes: int = 0
    mtime_epoch: float = 0.0
    sha256_hex: str | None = None


@dataclass(frozen=True)
class ConnectionTestResult:
    """Outcome of a real-world connection and permission probe to Synology NAS."""

    ok: bool
    protocol: ProtocolType
    latency_ms: float
    write_permission_ok: bool
    free_space_bytes: int | None = None
    message: str = ""


@dataclass(frozen=True)
class VerificationResult:
    """Two-Layer Integrity Gate evaluation outcome."""

    passed: bool
    size_matched: bool
    sha256_matched: bool
    source_unmodified: bool
    source_sha256: str
    remote_sha256: str
    failure_reason: str | None = None


@dataclass(frozen=True)
class DryRunItem:
    """Single item plan previewed in Dry-Run simulation."""

    source_path: str
    remote_path: str
    size_bytes: int
    planned_action: FileTransferStatus  # UPLOADING, SKIPPED_UNCHANGED, FILTERED_OUT
    will_delete_source: bool
    reason: str = ""


@dataclass(frozen=True)
class DryRunReport:
    """Aggregated report of a Dry-Run simulation."""

    job_id: str
    generated_at: datetime
    items: tuple[DryRunItem, ...]
    total_files_scanned: int
    files_to_upload: int
    files_to_skip: int
    files_filtered_out: int
    files_to_delete_on_pc: int
    total_upload_bytes: int
    estimated_freed_pc_bytes: int


@dataclass(frozen=True)
class JobRunSummary:
    """Execution summary of a completed or failed backup job run."""

    run_id: str
    job_id: str
    started_at: datetime
    finished_at: datetime | None
    is_dry_run: bool
    status: str  # RUNNING, COMPLETED, COMPLETED_WITH_ERRORS, FAILED, CANCELLED
    total_files: int
    uploaded_files: int
    verified_files: int
    deleted_source_files: int
    skipped_files: int
    failed_files: int
    total_bytes_transferred: int
    freed_pc_bytes: int
    average_speed_bps: float
    error_messages: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProgressEvent:
    """Throttled progress update emitted from worker thread to UI."""

    run_id: str
    job_id: str
    ui_state: UIState
    current_file_path: str
    current_phase: str              # "SCANNING" | "UPLOADING" | "VERIFYING_SHA256" | "CLEANING_PC"
    files_processed: int
    total_files: int
    bytes_processed: int
    total_bytes: int
    current_speed_mbps: float       # Real-time speed in MB/s
    eta_seconds: int | None      # Estimated time remaining in seconds
    verified_ok_count: int
    deleted_on_pc_count: int


@dataclass(frozen=True)
class FileLogEvent:
    """Individual file event record emitted to UI file table and database log."""

    run_id: str
    timestamp_iso: str
    relative_path: str
    status: FileTransferStatus
    size_bytes: int
    sha256_short: str               # First 8 characters of SHA-256 for compact UI display
    message: str


@dataclass(frozen=True)
class ShutdownCountdownEvent:
    """Countdown tick for post-backup power management dialog."""

    run_id: str
    action: str                     # "SHUTDOWN" | "HIBERNATE" | "SLEEP"
    remaining_seconds: int          # Countdown from 60 to 0


# ============================================================================
# Sprint v1.1.0 Models: Tailscale Monitor & Zalo Privacy Vault
# ============================================================================


@dataclass(frozen=True)
class TailscaleStatus:
    """Current status of the local Tailscale VPN mesh daemon."""

    installed: bool
    backend_state: str
    is_connected: bool
    self_ip: str | None = None
    message: str = ""


@dataclass(frozen=True)
class ZaloVaultConfig:
    """Configuration for the Zalo Privacy Vault sync and wipe workflow."""

    vault_id: str = "zalo_vault_default"
    nas_profile_id: str = ""
    remote_vault_root: str = "ZaloPrivacyVault/Default"
    zalo_data_dir: str = ""       # Default resolution: %APPDATA%\ZaloData
    zalo_pc_dir: str = ""         # Default resolution: %LOCALAPPDATA%\ZaloPC
    zalo_received_dir: str = ""   # Default resolution: %USERPROFILE%\Documents\Zalo Received Files
    extra_dirs: tuple[str, ...] = ()
    skip_browser_cache: bool = True
    wipe_windows_traces: bool = True
    auto_sync_interval_minutes: int = 0
    auto_wipe_on_tailscale_drop: bool = True
    auto_restore_on_nas_reconnect: bool = False
    require_confirmation_to_restore: bool = False
    anti_sync_shield_enabled: bool = True
    encrypt_unpushed_delta: bool = True
    last_verified_backup_at: datetime | None = None


@dataclass(frozen=True)
class ZaloVaultStatus:
    """Live operational and security snapshot of the Zalo Privacy Vault."""

    zalo_running: bool
    zalo_exe_path: str | None
    local_file_count: int
    local_total_bytes: int
    is_local_clean: bool
    tailscale: TailscaleStatus
    last_verified_backup_at: datetime | None
    shield_status: AntiSyncShieldStatus = AntiSyncShieldStatus.DISABLED
    lock_state: VaultLockState = VaultLockState.UNLOCKED
    has_encrypted_delta: bool = False



@dataclass(frozen=True)
class VaultManifestEntry:
    """Single file entry tracked in a Zalo Privacy Vault manifest."""

    bucket: str
    relative_path: str
    remote_path: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class VaultManifest:
    """Complete verified snapshot manifest stored with a Zalo Privacy Vault backup."""

    vault_id: str
    created_at: str
    buckets: dict[str, str]
    entries: tuple[VaultManifestEntry, ...]


@dataclass(frozen=True)
class ZaloVaultReport:
    """Outcome summary of a Zalo Vault sync, wipe, or restore operation."""

    operation: str
    success: bool
    files_synced: int
    files_skipped: int
    files_wiped: int
    files_restored: int
    total_bytes: int
    duration_seconds: float
    is_local_clean_after: bool
    error_message: str | None = None


# ============================================================================
# Sprint v2.3 Models: Multi-Folder Protected Vault & App Dual-Auth
# ============================================================================


@dataclass(frozen=True)
class ProtectedVaultJob:
    """Configuration and state for an encrypted local multi-folder vault job."""

    job_id: str
    name: str
    source_paths: tuple[str, ...]
    vault_file_path: str
    associated_processes: tuple[str, ...] = ()
    wipe_source_after_lock: bool = True
    keep_empty_skeleton: bool = False
    enable_anti_sync_shield: bool = False
    sync_to_nas: bool = False
    is_selected: bool = True
    status: JobLockStatus = JobLockStatus.UNLOCKED
    last_locked_at: datetime | None = None
    last_unlocked_at: datetime | None = None
    file_count: int = 0
    total_bytes: int = 0
    icon_type: str = "folder"  # "zalo" | "finance" | "code" | "folder"


@dataclass(frozen=True)
class AppSecurityConfig:
    """Security and authentication configuration for the application."""

    require_auth_on_startup: bool = True
    auto_lock_on_minimize: bool = True
    decoy_pin_hash: str = ""       # PBKDF2 hash of decoy PIN
    decoy_salt_hex: str = ""
    time_skew_minutes: int = 1


@dataclass(frozen=True)
class MultiVaultJobReport:
    """Execution summary for a multi-job batch lock or unlock operation."""

    operation: str  # "LOCK" | "UNLOCK"
    success: bool
    jobs_processed: int
    total_files: int
    total_bytes: int
    duration_seconds: float
    job_results: dict[str, bool] = field(default_factory=dict)
    error_message: str | None = None


@dataclass(frozen=True)
class FleetDeviceInfo:
    """Online/offline status entry for a device registered in the Cloud Relay fleet."""

    device_id: str
    device_name: str
    online: bool = False
    last_seen_ms: int = 0


@dataclass(frozen=True)
class RelayConfigSyncResult:
    """Outcome of syncing Telegram bot configuration with the Cloud Relay Worker."""

    ok: bool
    bot_username: str = ""
    message: str = ""
