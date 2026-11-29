"""Restore Service for safe, verified file recovery from Synology NAS to local PC.

Provides 1-Click file and directory restoration strictly adhering to
docs/ARCHITECTURE_CONTRACT.md section 1, 3 & 4:
- Immune to Path Traversal vulnerabilities (via validate_safe_relative_path)
- Atomic local staging (.part.restore_<uuid>) preventing partial corrupted writes
- SHA-256 post-restore integrity gate before final replacement
- Non-blocking cancellation and throttled progress reporting
"""

import logging
import os
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from src.adapters.storage.base import DEFAULT_CHUNK_SIZE
from src.adapters.storage.local_fs import (
    normalize_windows_path,
    validate_safe_relative_path,
)
from src.domain.exceptions import (
    BackupAppError,
    ChecksumMismatchError,
    VerificationFailedError,
)
from src.domain.protocols import ProgressCallback, StorageAdapter

logger = logging.getLogger(__name__)


class RestoreCancelledError(BackupAppError):
    """Raised when file restoration is aborted by the user."""


@dataclass(frozen=True)
class RestoreItem:
    """Specification of an individual file to be restored from NAS to PC."""

    remote_path: str
    relative_path: str
    expected_size: int = 0
    expected_sha256: str | None = None


@dataclass(frozen=True)
class RestoreProgressEvent:
    """Snapshot of active restore operation progress for UI consumption."""

    current_file: str
    files_restored: int
    total_files: int
    bytes_restored: int
    total_bytes: int
    current_speed_mbps: float
    status: str  # "STARTING", "DOWNLOADING", "VERIFYING", "COMPLETED", "FAILED", "CANCELLED"


@dataclass(frozen=True)
class RestoreReport:
    """Comprehensive outcome report of a completed restore batch."""

    target_dir: str
    total_files: int
    restored_files: int
    failed_files: int
    total_bytes_restored: int
    duration_seconds: float
    errors: tuple[str, ...] = field(default_factory=tuple)


class RestoreService:
    """Orchestrates verified file restoration from Synology NAS to local PC."""

    def __init__(
        self,
        storage_adapter: StorageAdapter,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_progress: Callable[[RestoreProgressEvent], None] | None = None,
    ) -> None:
        """Initialize the Restore Service.

        Args:
            storage_adapter: Connected StorageAdapter instance (SMB, SFTP, FTP).
            chunk_size: Streaming buffer size in bytes (defaults to 4 MB).
            on_progress: Optional callback invoked with RestoreProgressEvent.
        """
        self.storage_adapter = storage_adapter
        self.chunk_size = chunk_size
        self.on_progress = on_progress

        self._cancel_requested = threading.Event()
        self._speed_window: deque[tuple[float, int]] = deque(maxlen=20)

    def cancel(self) -> None:
        """Signal the restore process to cancel immediately."""
        self._cancel_requested.set()

    def is_cancelled(self) -> bool:
        """Return True if cancellation has been requested."""
        return self._cancel_requested.is_set()

    def restore_file(
        self,
        remote_path: str,
        relative_path: str,
        target_local_dir: str | Path,
        expected_sha256: str | None = None,
        expected_size: int | None = None,
        on_chunk_downloaded: ProgressCallback | None = None,
    ) -> Path:
        """Restore a single file from NAS to target local directory.

        Steps:
        1. Validates safe relative path to prevent directory traversal exploits.
        2. Streams data from NAS into a local temporary staging file (.part.restore_<uuid>).
        3. Computes and compares SHA-256 digest against expected_sha256.
        4. Validates final file size against expected_size if provided.
        5. Atomically replaces destination path with the staging file.

        Args:
            remote_path: Path on the NAS Synology device.
            relative_path: Safe relative destination path under target_local_dir.
            target_local_dir: Local PC root directory for restored files.
            expected_sha256: Optional SHA-256 hex string to verify integrity.
            expected_size: Optional expected file size in bytes.
            on_chunk_downloaded: Optional callback invoked per chunk transferred.

        Returns:
            Resolved Path to the restored local file.

        Raises:
            PathTraversalSecurityError: If relative_path attempts to escape target_local_dir.
            RestoreCancelledError: If cancellation was requested during transfer.
            ChecksumMismatchError: If downloaded file SHA-256 does not match expected_sha256.
            VerificationFailedError: If downloaded file size does not match expected_size.
            BackupAppError: If a storage or filesystem error occurs.
        """
        if self._cancel_requested.is_set():
            raise RestoreCancelledError("Restore operation cancelled before file download.")

        # Step 1: Security path traversal validation
        final_local_path = validate_safe_relative_path(target_local_dir, relative_path)
        norm_final_str = normalize_windows_path(final_local_path)
        final_parent = final_local_path.parent
        final_parent.mkdir(parents=True, exist_ok=True)

        staging_name = f"{final_local_path.name}.part.restore_{uuid.uuid4().hex[:8]}"
        staging_local_path = final_parent / staging_name
        norm_staging_str = normalize_windows_path(staging_local_path)

        def _chunk_wrapper(n_bytes: int) -> None:
            if self._cancel_requested.is_set():
                raise RestoreCancelledError("Restore operation cancelled during chunk stream.")
            if on_chunk_downloaded:
                on_chunk_downloaded(n_bytes)

        try:
            # Step 2: Stream download to staging file
            actual_sha256 = self.storage_adapter.download_stream(
                remote_path=remote_path,
                local_staging_path=norm_staging_str,
                chunk_size=self.chunk_size,
                on_chunk_received=_chunk_wrapper,
            )

            if self._cancel_requested.is_set():
                raise RestoreCancelledError("Restore operation cancelled after stream completed.")

            # Step 3: Integrity verification (SHA-256)
            if expected_sha256:
                clean_expected = expected_sha256.strip().lower()
                clean_actual = actual_sha256.strip().lower()
                if clean_expected != clean_actual:
                    raise ChecksumMismatchError(
                        message=(
                            f"Restored file SHA-256 mismatch for '{relative_path}': "
                            f"expected {clean_expected}, got {clean_actual}"
                        ),
                        file_path=str(final_local_path),
                        expected_sha256=clean_expected,
                        actual_sha256=clean_actual,
                    )

            # Step 4: Size verification
            if expected_size is not None and expected_size >= 0:
                actual_size = os.path.getsize(norm_staging_str)
                if actual_size != expected_size:
                    raise VerificationFailedError(
                        message=(
                            f"Restored file size mismatch for '{relative_path}': "
                            f"expected {expected_size} bytes, got {actual_size} bytes"
                        ),
                        file_path=str(final_local_path),
                        reason=f"Size mismatch: expected {expected_size}, got {actual_size}",
                    )

            # Step 5: Atomic destination replacement
            os.replace(norm_staging_str, norm_final_str)
            logger.info("Successfully restored and verified file: %s", final_local_path)
            return final_local_path

        except Exception:
            # Clean staging file on failure or cancellation
            try:
                if os.path.exists(norm_staging_str):
                    os.remove(norm_staging_str)
            except OSError as del_err:
                logger.warning("Failed to clean up staging file '%s': %s", norm_staging_str, del_err)
            raise

    def restore_batch(
        self,
        items: Sequence[RestoreItem],
        target_local_dir: str | Path,
    ) -> RestoreReport:
        """Restore a batch of files from Synology NAS to local PC.

        Args:
            items: Sequence of RestoreItem specifications.
            target_local_dir: Local destination root directory.

        Returns:
            RestoreReport detailing counts, bytes, and errors.
        """
        self._cancel_requested.clear()
        self._speed_window.clear()

        start_time = time.monotonic()
        total_files = len(items)
        total_bytes = sum(max(0, it.expected_size) for it in items)
        restored_files = 0
        failed_files = 0
        restored_bytes = 0
        errors: list[str] = []

        self._emit_progress(
            current_file="",
            files_restored=0,
            total_files=total_files,
            bytes_restored=0,
            total_bytes=total_bytes,
            status="STARTING",
        )

        for item in items:
            if self._cancel_requested.is_set():
                errors.append("Restore batch cancelled by user.")
                break

            self._emit_progress(
                current_file=item.relative_path,
                files_restored=restored_files,
                total_files=total_files,
                bytes_restored=restored_bytes,
                total_bytes=total_bytes,
                status="DOWNLOADING",
            )

            file_bytes_restored = 0
            cur_item_rel = item.relative_path
            cur_restored = restored_files

            def _on_chunk(
                chunk_len: int,
                _rel: str = cur_item_rel,
                _rf: int = cur_restored,
            ) -> None:
                nonlocal file_bytes_restored, restored_bytes
                file_bytes_restored += chunk_len
                restored_bytes += chunk_len
                now = time.monotonic()
                self._speed_window.append((now, chunk_len))
                self._emit_progress(
                    current_file=_rel,
                    files_restored=_rf,
                    total_files=total_files,
                    bytes_restored=restored_bytes,
                    total_bytes=total_bytes,
                    status="DOWNLOADING",
                )

            try:
                self.restore_file(
                    remote_path=item.remote_path,
                    relative_path=item.relative_path,
                    target_local_dir=target_local_dir,
                    expected_sha256=item.expected_sha256,
                    expected_size=item.expected_size if item.expected_size > 0 else None,
                    on_chunk_downloaded=_on_chunk,
                )
                restored_files += 1
            except RestoreCancelledError:
                errors.append(f"Restoration of '{item.relative_path}' was cancelled.")
                failed_files += 1
                break
            except Exception as exc:
                err_msg = f"Failed to restore '{item.relative_path}': {exc}"
                logger.error(err_msg)
                errors.append(err_msg)
                failed_files += 1

        duration = max(0.001, time.monotonic() - start_time)
        final_status = "CANCELLED" if self._cancel_requested.is_set() else ("COMPLETED" if failed_files == 0 else "FAILED")

        self._emit_progress(
            current_file="",
            files_restored=restored_files,
            total_files=total_files,
            bytes_restored=restored_bytes,
            total_bytes=total_bytes,
            status=final_status,
        )

        return RestoreReport(
            target_dir=str(target_local_dir),
            total_files=total_files,
            restored_files=restored_files,
            failed_files=failed_files,
            total_bytes_restored=restored_bytes,
            duration_seconds=round(duration, 3),
            errors=tuple(errors),
        )

    def _calculate_speed_mbps(self) -> float:
        """Calculate recent moving average download speed in MB/s."""
        if not self._speed_window:
            return 0.0
        now = time.monotonic()
        recent = [(t, b) for t, b in self._speed_window if now - t <= 2.0]
        if not recent:
            return 0.0
        total_bytes = sum(b for _, b in recent)
        time_span = max(0.001, now - recent[0][0])
        return round((total_bytes / (1024 * 1024)) / time_span, 2)

    def _emit_progress(
        self,
        current_file: str,
        files_restored: int,
        total_files: int,
        bytes_restored: int,
        total_bytes: int,
        status: str,
    ) -> None:
        """Dispatch progress event to listener if registered."""
        if not self.on_progress:
            return
        speed = self._calculate_speed_mbps()
        evt = RestoreProgressEvent(
            current_file=current_file,
            files_restored=files_restored,
            total_files=total_files,
            bytes_restored=bytes_restored,
            total_bytes=total_bytes,
            current_speed_mbps=speed,
            status=status,
        )
        try:
            self.on_progress(evt)
        except Exception as exc:
            logger.debug("Restore on_progress callback raised: %s", exc)
