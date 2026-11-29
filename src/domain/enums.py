"""Domain Enums for Backup-data-to-NAS application.

This module defines standardized enumerations used across domain models,
adapters, services, and UI layers according to docs/ARCHITECTURE_CONTRACT.md.
"""

from enum import StrEnum


class ProtocolType(StrEnum):
    """Supported network storage protocols for Synology NAS."""

    SMB = "SMB"       # SMB2/SMB3 or Windows UNC Share (\\SynologyNAS\Share)
    FTP = "FTP"       # Standard FTP (UTF-8, Passive Mode)
    FTPS = "FTPS"     # Explicit FTP over TLS/SSL
    SFTP = "SFTP"     # SSH File Transfer Protocol (default port 22)


class DestinationMode(StrEnum):
    """Storage strategy at the destination path on NAS."""

    INCREMENTAL_TREE = "INCREMENTAL_TREE"  # Preserve folder tree, transfer new/changed files only
    DATE_STAMPED = "DATE_STAMPED"          # Aggregate files into timestamped folder (YYYY-MM-DD)


class CleanupMode(StrEnum):
    """Policy for cleaning up source files on PC after backup verification."""

    NONE = "NONE"                          # Read-only source guarantee (100% untouched)
    RECYCLE_BIN = "RECYCLE_BIN"            # Move to Windows Recycle Bin after 100% verification
    PERMANENT_DELETE = "PERMANENT_DELETE"  # Permanently remove from PC after 100% verification


class ScheduleType(StrEnum):
    """Backup job execution scheduling trigger."""

    MANUAL = "MANUAL"      # Run only on explicit user request
    DAILY = "DAILY"        # Run daily at fixed time (HH:MM)
    WEEKLY = "WEEKLY"      # Run weekly on selected days of week at fixed time
    INTERVAL = "INTERVAL"  # Run periodically every N minutes/hours


class PostBackupAction(StrEnum):
    """Power/system action executed after backup completes."""

    NONE = "NONE"          # No power action
    SHUTDOWN = "SHUTDOWN"  # Shutdown PC after 60-second countdown
    HIBERNATE = "HIBERNATE"  # Hibernate PC after 60-second countdown
    SLEEP = "SLEEP"        # Sleep PC after 60-second countdown


class UIState(StrEnum):
    """State machine states for UI and background worker."""

    IDLE = "IDLE"              # Waiting / Idle / Ready
    SCANNING = "SCANNING"      # Testing NAS connection / Scanning source files
    RUNNING = "RUNNING"        # Streaming transfer / Verifying / Cleaning up
    COMPLETED = "COMPLETED"    # Completed successfully
    ERROR = "ERROR"            # Error encountered / Needs attention or retry


class FileTransferStatus(StrEnum):
    """Status lifecycle of an individual file transfer operation."""

    PENDING = "PENDING"
    SKIPPED_UNCHANGED = "SKIPPED_UNCHANGED"
    FILTERED_OUT = "FILTERED_OUT"
    SKIPPED_LOCKED = "SKIPPED_LOCKED"
    UPLOADING = "UPLOADING"
    VERIFIED_OK = "VERIFIED_OK"
    VERIFY_FAILED = "VERIFY_FAILED"
    SOURCE_DELETED = "SOURCE_DELETED"
    SOURCE_KEPT_MODIFIED = "SOURCE_KEPT_MODIFIED"
    FAILED = "FAILED"


class AntiSyncShieldStatus(StrEnum):
    """Status of the Anti-Sync Inspection Shield (QR Mobile-to-PC Block)."""

    DISABLED = "DISABLED"      # Shield is off, original Zalo sync runtime
    ENABLED = "ENABLED"        # Shield is active, QR sync & AFMC blocked
    UNAVAILABLE = "UNAVAILABLE"  # Zalo installation not found or inaccessible


class VaultLockState(StrEnum):
    """High-level privacy lifecycle state of Zalo on PC."""

    UNLOCKED = "UNLOCKED"          # Zalo full data active on PC (NAS connected)
    LOCKED_WIPED = "LOCKED_WIPED"  # Zalo 100% wiped on PC, shield active (NAS off)
    LOCKING = "LOCKING"            # Syncing to NAS / Encrypting delta / Wiping
    RESTORING = "RESTORING"        # Pulling data from NAS to PC


class AppAuthMode(StrEnum):
    """Authentication state of the application interface."""

    LOCKED = "LOCKED"                              # App is locked, awaiting PIN
    AUTHENTICATED_REAL = "AUTHENTICATED_REAL"      # Authenticated via dynamic time-based PIN (full access)
    DECOY_ANTIVIRUS = "DECOY_ANTIVIRUS"            # Authenticated via decoy PIN (Antivirus camouflage view)


class JobLockStatus(StrEnum):
    """Status lifecycle of an encrypted protected vault job."""

    UNLOCKED = "UNLOCKED"    # Data is present in plaintext in source paths
    LOCKED = "LOCKED"        # Data is encrypted in vault file; source paths are wiped clean
    PARTIAL = "PARTIAL"      # Both vault file and source files exist on disk (overwrite guard)
    LOCKING = "LOCKING"      # In process of packing, encrypting and wiping
    UNLOCKING = "UNLOCKING"  # In process of decrypting and restoring files


