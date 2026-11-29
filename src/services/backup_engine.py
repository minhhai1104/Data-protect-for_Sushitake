"""Backup Engine Service orchestrating the industrial-grade backup workflow.

Coordinates:
- Smart filtering (FilterEngine)
- Multi-folder mapping scanning and snapshotting
- Incremental vs Date-stamped destination modes
- Streaming chunked upload to .part.<run_id> staging targets
- Atomic remote rename
- Two-Layer Integrity Gate verification
- Verify-Before-Delete conditional cleanup
- Non-blocking controls: Pause, Resume, Cancel
- Throttled UI Progress and File Log event dispatching (10-15 FPS)
- Dry-Run preview simulation mode
Conforms strictly to docs/ARCHITECTURE_CONTRACT.md section 4 & 5.
"""

import contextlib
import os
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from src.adapters.storage.base import DEFAULT_CHUNK_SIZE, calculate_eta
from src.adapters.storage.local_fs import (
    create_file_snapshot,
    normalize_windows_path,
)
from src.domain.enums import (
    CleanupMode,
    DestinationMode,
    FileTransferStatus,
    UIState,
)
from src.domain.exceptions import (
    BackupAppError,
    LockedFileError,
)
from src.domain.models import (
    BackupJob,
    DryRunItem,
    DryRunReport,
    FileLogEvent,
    FolderMapping,
    JobRunSummary,
    ProgressEvent,
    VerificationResult,
)
from src.domain.protocols import CatalogRepository, StorageAdapter
from src.services.cleanup_service import SourceCleanupService
from src.services.filter_engine import FilterEngine
from src.services.verification import TwoLayerIntegrityGate

PROGRESS_THROTTLE_INTERVAL_SEC = 0.08  # ~12.5 FPS


class BackupCancelledError(BackupAppError):
    """Raised internally when backup cancellation is requested by user."""


class BackupEngine:
    """Core backup workflow orchestration engine."""

    def __init__(
        self,
        job: BackupJob,
        storage_adapter: StorageAdapter,
        catalog_repo: CatalogRepository | None = None,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_file_log: Callable[[FileLogEvent], None] | None = None,
    ) -> None:
        """Initialize the Backup Engine.

        Args:
            job: BackupJob configuration entity.
            storage_adapter: Connected StorageAdapter (SMB, SFTP, FTP, etc.).
            catalog_repo: Optional database repository to record run summaries and file logs.
            on_progress: Optional callback invoked with throttled ProgressEvent.
            on_file_log: Optional callback invoked with FileLogEvent for each file status change.
        """
        self.job = job
        self.storage_adapter = storage_adapter
        self.catalog_repo = catalog_repo
        self.on_progress = on_progress
        self.on_file_log = on_file_log

        # Control flags
        self._cancel_requested = threading.Event()
        self._pause_requested = threading.Event()
        self._is_paused = False

        # Metrics & Throttling
        self._last_progress_time = 0.0
        self._speed_window: deque[tuple[float, int]] = deque(maxlen=20)  # (timestamp, byte_count)

    def pause(self) -> None:
        """Request backup execution to pause after the active streaming chunk."""
        self._pause_requested.set()
        self._is_paused = True

    def resume(self) -> None:
        """Resume paused backup execution."""
        self._pause_requested.clear()
        self._is_paused = False

    def cancel(self) -> None:
        """Request immediate cancellation of backup execution."""
        self._cancel_requested.set()
        # If paused, unpause so worker thread can detect cancellation immediately
        self._pause_requested.clear()

    @property
    def is_paused(self) -> bool:
        """Whether backup engine is currently paused."""
        return self._is_paused

    @property
    def is_cancelled(self) -> bool:
        """Whether cancellation has been requested."""
        return self._cancel_requested.is_set()

    def _check_control_state(self) -> None:
        """Check pause and cancel events between chunks and file transitions."""
        if self._cancel_requested.is_set():
            raise BackupCancelledError("Backup was cancelled by user")

        while self._pause_requested.is_set():
            if self._cancel_requested.is_set():
                raise BackupCancelledError("Backup was cancelled by user while paused")
            time.sleep(0.1)

    def _calculate_speed_and_eta(self, remaining_bytes: int) -> tuple[float, int | None]:
        """Calculate real-time speed in MB/s and estimated seconds remaining."""
        now = time.monotonic()
        # Purge samples older than 3 seconds
        while self._speed_window and (now - self._speed_window[0][0]) > 3.0:
            self._speed_window.popleft()

        if len(self._speed_window) < 2:
            return 0.0, None

        dt = self._speed_window[-1][0] - self._speed_window[0][0]
        if dt <= 0.001:
            return 0.0, None

        total_bytes = sum(b for _, b in self._speed_window)
        speed_bps = total_bytes / dt
        speed_mbps = speed_bps / (1024.0 * 1024.0)
        eta_sec = calculate_eta(remaining_bytes, speed_bps)
        return round(speed_mbps, 2), eta_sec

    def _emit_progress(
        self,
        run_id: str,
        ui_state: UIState,
        current_file_path: str,
        current_phase: str,
        files_processed: int,
        total_files: int,
        bytes_processed: int,
        total_bytes: int,
        verified_ok_count: int,
        deleted_on_pc_count: int,
        force: bool = False,
    ) -> None:
        """Emit throttled ProgressEvent to registered UI callback."""
        if self.on_progress is None:
            return

        now = time.monotonic()
        if not force and (now - self._last_progress_time) < PROGRESS_THROTTLE_INTERVAL_SEC:
            return

        self._last_progress_time = now
        remaining_bytes = max(0, total_bytes - bytes_processed)
        speed_mbps, eta_sec = self._calculate_speed_and_eta(remaining_bytes)

        event = ProgressEvent(
            run_id=run_id,
            job_id=self.job.job_id,
            ui_state=ui_state,
            current_file_path=current_file_path,
            current_phase=current_phase,
            files_processed=files_processed,
            total_files=total_files,
            bytes_processed=bytes_processed,
            total_bytes=total_bytes,
            current_speed_mbps=speed_mbps,
            eta_seconds=eta_sec,
            verified_ok_count=verified_ok_count,
            deleted_on_pc_count=deleted_on_pc_count,
        )
        self.on_progress(event)

    def _emit_file_log(
        self,
        run_id: str,
        relative_path: str,
        status: FileTransferStatus,
        size_bytes: int,
        sha256_hex: str | None,
        message: str,
    ) -> None:
        """Emit FileLogEvent and persist to database audit log."""
        timestamp_iso = datetime.now(UTC).isoformat()
        sha_short = (sha256_hex or "")[:8]

        event = FileLogEvent(
            run_id=run_id,
            timestamp_iso=timestamp_iso,
            relative_path=relative_path,
            status=status,
            size_bytes=size_bytes,
            sha256_short=sha_short,
            message=message,
        )

        if self.on_file_log is not None:
            self.on_file_log(event)

    def _resolve_remote_path(
        self,
        mapping: FolderMapping,
        rel_path: str,
        date_folder: str | None = None,
    ) -> str:
        """Construct abstract destination path on NAS for a given source relative path."""
        clean_rel = rel_path.replace("\\", "/").lstrip("/")
        clean_sub = mapping.destination_subpath.replace("\\", "/").strip("/")

        if self.job.destination_mode == DestinationMode.DATE_STAMPED and date_folder:
            if clean_sub:
                return f"{clean_sub}/{date_folder}/{clean_rel}"
            return f"{date_folder}/{clean_rel}"

        if clean_sub:
            return f"{clean_sub}/{clean_rel}"
        return clean_rel

    def _scan_source_files(
        self,
    ) -> list[tuple[FolderMapping, str, str]]:
        """Walk all enabled folder mappings and return list of (mapping, abs_path, rel_path)."""
        scanned: list[tuple[FolderMapping, str, str]] = []

        for mapping in self.job.folder_mappings:
            if not mapping.enabled:
                continue

            source_root = Path(normalize_windows_path(mapping.source_dir))
            if not source_root.exists() or not source_root.is_dir():
                continue

            for root_dir, dir_names, file_names in os.walk(str(source_root)):
                self._check_control_state()

                # Prune excluded directories
                dir_names[:] = [
                    d
                    for d in dir_names
                    if not FilterEngine.is_directory_excluded(d, self.job.filter_rule)
                ]

                for fname in file_names:
                    abs_path = os.path.join(root_dir, fname)
                    try:
                        rel_path = os.path.relpath(abs_path, str(source_root)).replace("\\", "/")
                        scanned.append((mapping, abs_path, rel_path))
                    except Exception:
                        continue

        return scanned

    def dry_run(self) -> DryRunReport:
        """Simulate the backup workflow without transferring or deleting any files.

        Returns:
            DryRunReport summarizing scanned, upload, skip, filter, and delete projections.
        """
        self._check_control_state()
        generated_at = datetime.now(UTC)
        items: list[DryRunItem] = []

        scanned = self._scan_source_files()
        total_scanned = len(scanned)
        files_to_upload = 0
        files_to_skip = 0
        files_filtered = 0
        files_to_delete = 0
        total_upload_bytes = 0
        freed_pc_bytes = 0

        date_stamp = generated_at.strftime("%Y-%m-%d")

        for mapping, abs_path, rel_path in scanned:
            self._check_control_state()
            try:
                st = os.stat(abs_path)
                size_bytes = st.st_size
                mtime_epoch = st.st_mtime
            except OSError as exc:
                items.append(
                    DryRunItem(
                        source_path=abs_path,
                        remote_path="",
                        size_bytes=0,
                        planned_action=FileTransferStatus.FAILED,
                        will_delete_source=False,
                        reason=f"Cannot inspect file: {exc}",
                    )
                )
                continue

            # Evaluate Filter
            include, filter_reason = FilterEngine.should_backup_file(
                file_path=abs_path,
                size_bytes=size_bytes,
                mtime_epoch=mtime_epoch,
                rule=self.job.filter_rule,
                reference_time=generated_at,
            )

            remote_dest = self._resolve_remote_path(mapping, rel_path, date_stamp)

            if not include:
                files_filtered += 1
                items.append(
                    DryRunItem(
                        source_path=abs_path,
                        remote_path=remote_dest,
                        size_bytes=size_bytes,
                        planned_action=FileTransferStatus.FILTERED_OUT,
                        will_delete_source=False,
                        reason=filter_reason,
                    )
                )
                continue

            # Check incremental status on NAS
            will_upload = True
            skip_reason = ""
            if self.job.destination_mode == DestinationMode.INCREMENTAL_TREE:
                try:
                    rem_stat = self.storage_adapter.stat_file(remote_dest)
                    if (
                        rem_stat.exists
                        and rem_stat.size_bytes == size_bytes
                        and (abs(rem_stat.mtime_epoch - mtime_epoch) < 2.0 or rem_stat.mtime_epoch >= mtime_epoch)
                    ):
                        will_upload = False
                        skip_reason = "Unchanged on NAS (size and timestamp match)"
                except Exception:
                    will_upload = True

            will_del = (
                self.job.cleanup_config.cleanup_mode != CleanupMode.NONE
                and will_upload
            )

            if will_upload:
                files_to_upload += 1
                total_upload_bytes += size_bytes
                if will_del:
                    files_to_delete += 1
                    freed_pc_bytes += size_bytes
                items.append(
                    DryRunItem(
                        source_path=abs_path,
                        remote_path=remote_dest,
                        size_bytes=size_bytes,
                        planned_action=FileTransferStatus.UPLOADING,
                        will_delete_source=will_del,
                        reason="New or modified file",
                    )
                )
            else:
                files_to_skip += 1
                items.append(
                    DryRunItem(
                        source_path=abs_path,
                        remote_path=remote_dest,
                        size_bytes=size_bytes,
                        planned_action=FileTransferStatus.SKIPPED_UNCHANGED,
                        will_delete_source=False,
                        reason=skip_reason,
                    )
                )

        return DryRunReport(
            job_id=self.job.job_id,
            generated_at=generated_at,
            items=tuple(items),
            total_files_scanned=total_scanned,
            files_to_upload=files_to_upload,
            files_to_skip=files_to_skip,
            files_filtered_out=files_filtered,
            files_to_delete_on_pc=files_to_delete,
            total_upload_bytes=total_upload_bytes,
            estimated_freed_pc_bytes=freed_pc_bytes,
        )

    def run(self) -> JobRunSummary:
        """Execute the real-world backup process with full streaming, verification, and cleanup."""
        run_id = f"run_{uuid.uuid4().hex[:12]}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        started_at = datetime.now(UTC)
        chunk_size = self.job.chunk_size_bytes or DEFAULT_CHUNK_SIZE
        date_stamp = started_at.strftime("%Y-%m-%d")

        # Initial summary
        summary = JobRunSummary(
            run_id=run_id,
            job_id=self.job.job_id,
            started_at=started_at,
            finished_at=None,
            is_dry_run=False,
            status="RUNNING",
            total_files=0,
            uploaded_files=0,
            verified_files=0,
            deleted_source_files=0,
            skipped_files=0,
            failed_files=0,
            total_bytes_transferred=0,
            freed_pc_bytes=0,
            average_speed_bps=0.0,
            error_messages=(),
        )

        if self.catalog_repo is not None:
            self.catalog_repo.create_job_run(summary)

        # Notify SCANNING
        self._emit_progress(
            run_id=run_id,
            ui_state=UIState.SCANNING,
            current_file_path="",
            current_phase="SCANNING",
            files_processed=0,
            total_files=0,
            bytes_processed=0,
            total_bytes=0,
            verified_ok_count=0,
            deleted_on_pc_count=0,
            force=True,
        )

        staging_path_in_progress: str | None = None
        integrity_gate = TwoLayerIntegrityGate(self.storage_adapter)
        errors: list[str] = []

        total_files = 0
        uploaded_files = 0
        verified_files = 0
        deleted_source_files = 0
        skipped_files = 0
        failed_files = 0
        total_bytes_transferred = 0
        freed_pc_bytes = 0

        t_start_transfers = time.monotonic()

        try:
            # Ensure storage connection
            self.storage_adapter.connect()

            # Scan files
            scanned_files = self._scan_source_files()
            total_files = len(scanned_files)

            # Compute preliminary total bytes
            preliminary_total_bytes = 0
            file_meta_list: list[tuple[FolderMapping, str, str, int, float]] = []
            for mapping, abs_path, rel_path in scanned_files:
                try:
                    st = os.stat(abs_path)
                    preliminary_total_bytes += st.st_size
                    file_meta_list.append((mapping, abs_path, rel_path, st.st_size, st.st_mtime))
                except OSError:
                    continue

            # Switch state to RUNNING
            self._emit_progress(
                run_id=run_id,
                ui_state=UIState.RUNNING,
                current_file_path="",
                current_phase="PREPARING",
                files_processed=0,
                total_files=total_files,
                bytes_processed=0,
                total_bytes=preliminary_total_bytes,
                verified_ok_count=0,
                deleted_on_pc_count=0,
                force=True,
            )

            # Main file transfer loop
            for idx, (mapping, abs_path, rel_path, size_bytes, mtime_epoch) in enumerate(file_meta_list, start=1):
                self._check_control_state()

                # Filter check
                include, filter_reason = FilterEngine.should_backup_file(
                    file_path=abs_path,
                    size_bytes=size_bytes,
                    mtime_epoch=mtime_epoch,
                    rule=self.job.filter_rule,
                    reference_time=started_at,
                )

                remote_dest = self._resolve_remote_path(mapping, rel_path, date_stamp)

                if not include:
                    skipped_files += 1
                    self._emit_file_log(
                        run_id=run_id,
                        relative_path=rel_path,
                        status=FileTransferStatus.FILTERED_OUT,
                        size_bytes=size_bytes,
                        sha256_hex=None,
                        message=filter_reason,
                    )
                    if self.catalog_repo is not None:
                        self.catalog_repo.record_file_log(
                            run_id=run_id,
                            source_path=abs_path,
                            remote_path=remote_dest,
                            size_bytes=size_bytes,
                            source_sha256=None,
                            remote_sha256=None,
                            status=FileTransferStatus.FILTERED_OUT,
                            source_deleted=False,
                            timestamp=datetime.now(UTC).isoformat(),
                            error_message=None,
                        )
                    continue

                # Incremental tree unchanged check
                if self.job.destination_mode == DestinationMode.INCREMENTAL_TREE:
                    try:
                        rem_stat = self.storage_adapter.stat_file(remote_dest)
                        if (
                            rem_stat.exists
                            and rem_stat.size_bytes == size_bytes
                            and (abs(rem_stat.mtime_epoch - mtime_epoch) < 2.0 or rem_stat.mtime_epoch >= mtime_epoch)
                        ):
                            skipped_files += 1
                            self._emit_file_log(
                                run_id=run_id,
                                relative_path=rel_path,
                                status=FileTransferStatus.SKIPPED_UNCHANGED,
                                size_bytes=size_bytes,
                                sha256_hex=rem_stat.sha256_hex,
                                message="Skipped: identical file exists on NAS",
                            )
                            if self.catalog_repo is not None:
                                self.catalog_repo.record_file_log(
                                    run_id=run_id,
                                    source_path=abs_path,
                                    remote_path=remote_dest,
                                    size_bytes=size_bytes,
                                    source_sha256=None,
                                    remote_sha256=None,
                                    status=FileTransferStatus.SKIPPED_UNCHANGED,
                                    source_deleted=False,
                                    timestamp=datetime.now(UTC).isoformat(),
                                )
                            continue
                    except Exception:
                        pass

                # Step 1: Capture point-in-time source snapshot
                try:
                    snapshot = create_file_snapshot(
                        file_path=abs_path,
                        base_dir=mapping.source_dir,
                        compute_hash=False,
                    )
                except LockedFileError as exc:
                    failed_files += 1
                    err_msg = f"Locked file skipped: {exc}"
                    errors.append(err_msg)
                    self._emit_file_log(
                        run_id=run_id,
                        relative_path=rel_path,
                        status=FileTransferStatus.FAILED,
                        size_bytes=size_bytes,
                        sha256_hex=None,
                        message=err_msg,
                    )
                    continue

                # Step 2: Upload to staging path .part.<run_id>
                staging_path = f"{remote_dest}.part.{run_id}"
                staging_path_in_progress = staging_path

                cur_rel = rel_path
                cur_idx = idx
                cur_v_files = verified_files
                cur_d_files = deleted_source_files

                def _on_chunk_sent(
                    chunk_len: int,
                    _r: str = cur_rel,
                    _i: int = cur_idx,
                    _vf: int = cur_v_files,
                    _df: int = cur_d_files,
                ) -> None:
                    nonlocal total_bytes_transferred
                    self._check_control_state()
                    total_bytes_transferred += chunk_len
                    now_ts = time.monotonic()
                    self._speed_window.append((now_ts, chunk_len))

                    self._emit_progress(
                        run_id=run_id,
                        ui_state=UIState.RUNNING,
                        current_file_path=_r,
                        current_phase="UPLOADING",
                        files_processed=_i,
                        total_files=total_files,
                        bytes_processed=total_bytes_transferred,
                        total_bytes=preliminary_total_bytes,
                        verified_ok_count=_vf,
                        deleted_on_pc_count=_df,
                    )

                source_sha256 = ""
                try:
                    with open(abs_path, "rb") as f_src:
                        source_sha256 = self.storage_adapter.upload_stream(
                            stream=f_src,
                            remote_staging_path=staging_path,
                            expected_size=snapshot.size_bytes,
                            chunk_size=chunk_size,
                            on_chunk_sent=_on_chunk_sent,
                        )
                except Exception as exc:
                    failed_files += 1
                    err_msg = f"Upload failed: {exc}"
                    errors.append(err_msg)
                    # Clean up failed staging file
                    with contextlib.suppress(Exception):
                        self.storage_adapter.delete_file(staging_path)
                    staging_path_in_progress = None
                    self._emit_file_log(
                        run_id=run_id,
                        relative_path=rel_path,
                        status=FileTransferStatus.FAILED,
                        size_bytes=size_bytes,
                        sha256_hex=None,
                        message=err_msg,
                    )
                    if self.catalog_repo is not None:
                        self.catalog_repo.record_file_log(
                            run_id=run_id,
                            source_path=abs_path,
                            remote_path=remote_dest,
                            size_bytes=size_bytes,
                            source_sha256=None,
                            remote_sha256=None,
                            status=FileTransferStatus.FAILED,
                            source_deleted=False,
                            timestamp=datetime.now(UTC).isoformat(),
                            error_message=err_msg,
                        )
                    continue

                # Step 3: Atomic rename on NAS
                try:
                    self.storage_adapter.rename_atomic(staging_path, remote_dest)
                    staging_path_in_progress = None
                    uploaded_files += 1
                except Exception as exc:
                    failed_files += 1
                    err_msg = f"Atomic rename failed on NAS: {exc}"
                    errors.append(err_msg)
                    with contextlib.suppress(Exception):
                        self.storage_adapter.delete_file(staging_path)
                    staging_path_in_progress = None
                    self._emit_file_log(
                        run_id=run_id,
                        relative_path=rel_path,
                        status=FileTransferStatus.FAILED,
                        size_bytes=size_bytes,
                        sha256_hex=None,
                        message=err_msg,
                    )
                    if self.catalog_repo is not None:
                        self.catalog_repo.record_file_log(
                            run_id=run_id,
                            source_path=abs_path,
                            remote_path=remote_dest,
                            size_bytes=size_bytes,
                            source_sha256=None,
                            remote_sha256=None,
                            status=FileTransferStatus.FAILED,
                            source_deleted=False,
                            timestamp=datetime.now(UTC).isoformat(),
                            error_message=err_msg,
                        )
                    continue

                # Step 4: Two-Layer Integrity Gate verification
                self._emit_progress(
                    run_id=run_id,
                    ui_state=UIState.RUNNING,
                    current_file_path=rel_path,
                    current_phase="VERIFYING_SHA256",
                    files_processed=idx,
                    total_files=total_files,
                    bytes_processed=total_bytes_transferred,
                    total_bytes=preliminary_total_bytes,
                    verified_ok_count=verified_files,
                    deleted_on_pc_count=deleted_source_files,
                )

                verification: VerificationResult = integrity_gate.verify_file(
                    source_snapshot=snapshot,
                    source_sha256=source_sha256,
                    remote_path=remote_dest,
                    chunk_size=chunk_size,
                )

                if not verification.passed:
                    failed_files += 1
                    err_msg = f"Verification failed: {verification.failure_reason}"
                    errors.append(err_msg)
                    verification_fail_status = (
                        FileTransferStatus.SOURCE_KEPT_MODIFIED
                        if not verification.source_unmodified
                        else FileTransferStatus.VERIFY_FAILED
                    )
                    self._emit_file_log(
                        run_id=run_id,
                        relative_path=rel_path,
                        status=verification_fail_status,
                        size_bytes=size_bytes,
                        sha256_hex=source_sha256,
                        message=err_msg,
                    )
                    if self.catalog_repo is not None:
                        self.catalog_repo.record_file_log(
                            run_id=run_id,
                            source_path=abs_path,
                            remote_path=remote_dest,
                            size_bytes=size_bytes,
                            source_sha256=source_sha256,
                            remote_sha256=verification.remote_sha256,
                            status=verification_fail_status,
                            source_deleted=False,
                            timestamp=datetime.now(UTC).isoformat(),
                            error_message=verification.failure_reason,
                        )
                    continue

                verified_files += 1

                # Step 5: Conditional Verify-Before-Delete
                source_deleted = False
                final_status = FileTransferStatus.VERIFIED_OK
                log_message = "Uploaded and verified 100% SHA-256 match"

                if self.job.cleanup_config.cleanup_mode != CleanupMode.NONE:
                    self._emit_progress(
                        run_id=run_id,
                        ui_state=UIState.RUNNING,
                        current_file_path=rel_path,
                        current_phase="CLEANING_PC",
                        files_processed=idx,
                        total_files=total_files,
                        bytes_processed=total_bytes_transferred,
                        total_bytes=preliminary_total_bytes,
                        verified_ok_count=verified_files,
                        deleted_on_pc_count=deleted_source_files,
                    )
                    try:
                        source_deleted = SourceCleanupService.cleanup_source_file(
                            source_snapshot=snapshot,
                            verification=verification,
                            cleanup_config=self.job.cleanup_config,
                            root_dir=mapping.source_dir,
                        )
                        if source_deleted:
                            deleted_source_files += 1
                            freed_pc_bytes += snapshot.size_bytes
                            final_status = FileTransferStatus.SOURCE_DELETED
                            log_message = f"Verified and cleaned up ({self.job.cleanup_config.cleanup_mode})"
                    except Exception as exc:
                        # Log warning, file remains safely on PC
                        err_msg = f"Cleanup skipped safely: {exc}"
                        errors.append(err_msg)
                        final_status = FileTransferStatus.SOURCE_KEPT_MODIFIED
                        log_message = err_msg

                self._emit_file_log(
                    run_id=run_id,
                    relative_path=rel_path,
                    status=final_status,
                    size_bytes=size_bytes,
                    sha256_hex=source_sha256,
                    message=log_message,
                )

                if self.catalog_repo is not None:
                    self.catalog_repo.record_file_log(
                        run_id=run_id,
                        source_path=abs_path,
                        remote_path=remote_dest,
                        size_bytes=size_bytes,
                        source_sha256=source_sha256,
                        remote_sha256=verification.remote_sha256,
                        status=final_status,
                        source_deleted=source_deleted,
                        timestamp=datetime.now(UTC).isoformat(),
                    )

            # Execution ended cleanly
            final_status_str = "COMPLETED" if not errors else "COMPLETED_WITH_ERRORS"
            ui_final_state = UIState.COMPLETED

        except BackupCancelledError:
            final_status_str = "CANCELLED"
            ui_final_state = UIState.IDLE
            if staging_path_in_progress:
                with contextlib.suppress(Exception):
                    self.storage_adapter.delete_file(staging_path_in_progress)
        except Exception as exc:
            final_status_str = "FAILED"
            ui_final_state = UIState.ERROR
            errors.append(f"Fatal engine error: {exc}")
            if staging_path_in_progress:
                with contextlib.suppress(Exception):
                    self.storage_adapter.delete_file(staging_path_in_progress)
        finally:
            finished_at = datetime.now(UTC)
            duration_sec = max(0.001, time.monotonic() - t_start_transfers)
            avg_speed_bps = total_bytes_transferred / duration_sec

            summary = JobRunSummary(
                run_id=run_id,
                job_id=self.job.job_id,
                started_at=started_at,
                finished_at=finished_at,
                is_dry_run=False,
                status=final_status_str,
                total_files=total_files,
                uploaded_files=uploaded_files,
                verified_files=verified_files,
                deleted_source_files=deleted_source_files,
                skipped_files=skipped_files,
                failed_files=failed_files,
                total_bytes_transferred=total_bytes_transferred,
                freed_pc_bytes=freed_pc_bytes,
                average_speed_bps=round(avg_speed_bps, 2),
                error_messages=tuple(errors),
            )

            if self.catalog_repo is not None:
                self.catalog_repo.update_job_run(summary)

            self._emit_progress(
                run_id=run_id,
                ui_state=ui_final_state,
                current_file_path="",
                current_phase="FINISHED",
                files_processed=total_files,
                total_files=total_files,
                bytes_processed=total_bytes_transferred,
                total_bytes=total_bytes_transferred,
                verified_ok_count=verified_files,
                deleted_on_pc_count=deleted_source_files,
                force=True,
            )

        return summary
