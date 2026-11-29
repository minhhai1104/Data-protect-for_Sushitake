"""Source Cleanup Service implementing Verify-Before-Delete policy.

Strictly conforms to docs/ARCHITECTURE_CONTRACT.md section 4:
- Zero Unverified Deletion: never deletes any source file unless VerificationResult.passed is True.
- Concurrent Modification Guard: re-checks source snapshot immediately prior to unlinking.
- Supports CleanupMode.RECYCLE_BIN and CleanupMode.PERMANENT_DELETE.
- Respects keep_folder_structure flag (Skeleton Retention vs empty folder pruning).
"""

from pathlib import Path

from src.adapters.storage.local_fs import (
    clean_empty_directories,
    has_file_modified,
    safe_delete_file,
)
from src.domain.enums import CleanupMode
from src.domain.exceptions import (
    ChecksumMismatchError,
    SourceFileModifiedError,
    VerificationFailedError,
)
from src.domain.models import (
    CleanupConfig,
    SourceFileSnapshot,
    VerificationResult,
)


class SourceCleanupService:
    """Manages conditional deletion of local PC source files following 100% verification."""

    @staticmethod
    def cleanup_source_file(
        source_snapshot: SourceFileSnapshot,
        verification: VerificationResult,
        cleanup_config: CleanupConfig,
        root_dir: str | Path | None = None,
    ) -> bool:
        """Safely delete local source file on PC if verification and cleanup policy allow it.

        Args:
            source_snapshot: Snapshot of local file taken before backup.
            verification: Result from TwoLayerIntegrityGate.
            cleanup_config: Configuration specifying cleanup mode and folder retention.
            root_dir: Optional mapping root directory used when pruning empty skeleton folders.

        Returns:
            True if file was deleted; False if deletion was skipped (CleanupMode.NONE).

        Raises:
            VerificationFailedError: If cleanup requested but verification did not pass.
            SourceFileModifiedError: If file was modified concurrently on PC before deletion.
            LockedFileError: If file is in use or locked by another process.
        """
        # 1. Read-only mode: guarantee 100% source untouched
        if cleanup_config.cleanup_mode == CleanupMode.NONE:
            return False

        # 2. Strict Verification Gate: Zero Unverified Deletion invariant
        if not verification.passed:
            if not verification.sha256_matched and verification.size_matched:
                raise ChecksumMismatchError(
                    message=(
                        f"Refusing to delete source file: Checksum mismatch: "
                        f"{verification.failure_reason}"
                    ),
                    file_path=source_snapshot.source_path,
                    expected_sha256=verification.source_sha256,
                    actual_sha256=verification.remote_sha256,
                )
            if not verification.source_unmodified:
                raise SourceFileModifiedError(
                    message=(
                        f"Refusing to delete source file: Source file modified: "
                        f"{verification.failure_reason}"
                    ),
                    file_path=source_snapshot.source_path,
                )
            raise VerificationFailedError(
                message=(
                    f"Refusing to delete source file: Two-Layer verification did not pass: "
                    f"{verification.failure_reason}"
                ),
                file_path=source_snapshot.source_path,
                reason=verification.failure_reason,
            )

        # 3. Final Snapshot Guard: verify file was not modified right before deletion
        if has_file_modified(source_snapshot):
            raise SourceFileModifiedError(
                message=(
                    f"Source file was concurrently modified on PC prior to deletion; "
                    f"deletion safely aborted to prevent data loss: {source_snapshot.source_path}"
                ),
                file_path=source_snapshot.source_path,
            )

        # 4. Perform deletion
        permanent = cleanup_config.cleanup_mode == CleanupMode.PERMANENT_DELETE
        safe_delete_file(source_snapshot.source_path, permanent=permanent)

        # 5. Handle directory structure
        if not cleanup_config.keep_folder_structure and root_dir is not None:
            parent_dir = Path(source_snapshot.source_path).parent
            clean_empty_directories(parent_dir, root_dir)

        return True
