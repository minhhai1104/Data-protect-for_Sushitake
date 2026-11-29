"""Services layer for Backup-data-to-NAS.

Provides:
- FilterEngine: smart exclusion, whitelist extension, and age threshold evaluation.
- TwoLayerIntegrityGate / VerificationService: size, SHA-256, and snapshot verification.
- SourceCleanupService: Verify-Before-Delete and skeleton folder retention.
- BackupEngine: full backup orchestration with dry-run, controls, and throttled events.
- RestoreService: verified 1-click restoration from NAS to local PC.
- BackupScheduler: zero-touch scheduler with wake-on-lan, missed-run catch-up, and retries.
"""

from .backup_engine import BackupCancelledError, BackupEngine
from .cleanup_service import SourceCleanupService
from .filter_engine import FilterEngine
from .restore_service import (
    RestoreCancelledError,
    RestoreItem,
    RestoreProgressEvent,
    RestoreReport,
    RestoreService,
)
from .scheduler import BackupScheduler
from .verification import TwoLayerIntegrityGate, VerificationService
from .zalo_vault_service import ZaloVaultService

__all__ = [
    "FilterEngine",
    "TwoLayerIntegrityGate",
    "VerificationService",
    "SourceCleanupService",
    "BackupEngine",
    "BackupCancelledError",
    "RestoreService",
    "RestoreItem",
    "RestoreReport",
    "RestoreProgressEvent",
    "RestoreCancelledError",
    "BackupScheduler",
    "ZaloVaultService",
]
