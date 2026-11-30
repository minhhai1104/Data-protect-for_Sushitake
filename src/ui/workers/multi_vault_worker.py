"""Non-blocking background worker thread for DATA PROTECT v3.0.

Implements ADR-002 (Non-Blocking UI Thread):
- Single unified worker supporting LOCK_JOB, UNLOCK_JOB, LOCK_ZALO, UNLOCK_ZALO,
  LOCK_ALL, UNLOCK_ALL, PANIC_LOCK, INSPECT_STATUS, and RECOVERY_DECRYPT.
- Passes cancel_event down to MultiVaultService and MultiFolderVaultAdapter so the
  bottom-bar Cancel button aborts running tasks within < 200ms.
- Emits throttled ProgressEvent (15 FPS) with EMA-smoothed speed and ETA.
- Provides AsyncTaskRunner for non-blocking VACUUM, Telegram test, Cloud Relay
  /api/config sync, and Fleet /api/devices queries.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.adapters.security.multi_vault_adapter import (
    MultiFolderVaultAdapter,
    _extended_walk_path,
    is_ignorable_noise_file,
)
from src.adapters.storage.local_fs import normalize_windows_path
from src.domain.enums import UIState
from src.domain.models import (
    MultiVaultJobReport,
    ProgressEvent,
    ProtectedVaultJob,
    ZaloVaultConfig,
    ZaloVaultStatus,
)
from src.domain.protocols import CatalogRepository
from src.services.multi_vault_service import (
    BASE_TEMP_EXCLUDE_PATTERNS,
    ZALO_CACHE_EXCLUDE_PATTERNS,
    MultiVaultService,
)
from src.services.zalo_vault_service import BROWSER_CACHE_DIR_NAMES, ZaloVaultService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VaultSnapshotEvent:
    """Background disk/process/Tailscale snapshot pushed safely to the UI thread."""

    jobs: list[ProtectedVaultJob]
    zalo_status: ZaloVaultStatus | None
    disk_free_bytes: int
    vault_sizes: dict[str, int] = field(default_factory=dict)
    partition_stats: dict[str, tuple[bool, int, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class RecoveryUnlockResult:
    """Outcome of a disaster-recovery DPV2 Slot 2 decryption task."""

    ok: bool
    restored_count: int
    message: str


@dataclass(frozen=True)
class AsyncTaskResult:
    """Generic result wrapper emitted by AsyncTaskRunner to the UI queue."""

    task_name: str
    ok: bool
    payload: Any = None
    message: str = ""


def _inspect_single_partition(
    path_str: str,
    skip_browser_cache: bool = True,
) -> tuple[bool, int, int]:
    """Return (exists, file_count, total_bytes) for one Zalo partition off UI thread."""
    cleaned = (path_str or "").strip()
    if not cleaned:
        return (False, 0, 0)

    exclude_pats = (
        BASE_TEMP_EXCLUDE_PATTERNS + ZALO_CACHE_EXCLUDE_PATTERNS
        if skip_browser_cache
        else BASE_TEMP_EXCLUDE_PATTERNS
    )

    norm = normalize_windows_path(cleaned)
    if os.path.isfile(norm):
        if is_ignorable_noise_file(norm, exclude_pats):
            return (True, 0, 0)
        with contextlib.suppress(OSError):
            return (True, 1, os.path.getsize(norm))
        return (True, 1, 0)

    if not os.path.isdir(norm):
        return (False, 0, 0)

    file_count = 0
    total_bytes = 0
    walk_root = _extended_walk_path(norm)
    for root, dirs, files in os.walk(walk_root):
        if skip_browser_cache:
            dirs[:] = [d for d in dirs if d.lower() not in BROWSER_CACHE_DIR_NAMES]
        for fname in files:
            fpath = normalize_windows_path(os.path.join(root, fname))
            if is_ignorable_noise_file(fpath, exclude_pats):
                continue
            try:
                total_bytes += os.path.getsize(fpath)
                file_count += 1
            except OSError:
                file_count += 1
    return (True, file_count, total_bytes)


class MultiVaultWorkerThread(threading.Thread):
    """Unified background worker executing vault crypto, inspection, and recovery."""

    def __init__(
        self,
        event_queue: queue.Queue[Any],
        service: MultiVaultService,
        action: str,
        job_id: str | None = None,
        sync_to_nas: bool = False,
        exclude_zalo: bool = False,
        relaunch_app: bool = True,
        zalo_config: ZaloVaultConfig | None = None,
        catalog_repo: CatalogRepository | None = None,
        vault_file_path: str = "",
        recovery_key: str = "",
        target_override_dir: str | None = None,
        remove_vault_after: bool = False,
        allow_elevation: bool = True,
    ) -> None:
        super().__init__(name=f"MultiVaultWorker-{action}", daemon=True)
        self.event_queue = event_queue
        self.service = service
        self.action = action
        self.job_id = job_id
        self.sync_to_nas = sync_to_nas
        self.exclude_zalo = exclude_zalo
        self.relaunch_app = relaunch_app
        self.zalo_config = zalo_config
        self.catalog_repo = catalog_repo
        self.vault_file_path = vault_file_path
        self.recovery_key = recovery_key
        self.target_override_dir = target_override_dir
        self.remove_vault_after = remove_vault_after
        self.allow_elevation = allow_elevation
        self._cancel_requested = threading.Event()
        self._last_progress_ts = 0.0
        self._last_phase = ""
        self._ema_mbps = 0.0

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_requested.is_set()

    def cancel(self) -> None:
        """Signal cooperative cancellation to active service/adapter loops."""
        self._cancel_requested.set()

    def _estimate_job_total_bytes(self) -> int:
        if self.job_id:
            j = self.service.get_job(self.job_id)
            if j and j.total_bytes > 0:
                return j.total_bytes
        if self.action in ("LOCK_ZALO", "UNLOCK_ZALO"):
            zj = self.service.get_job("job_zalo_default")
            if zj and zj.total_bytes > 0:
                return zj.total_bytes
        if self.action in ("LOCK_ALL", "UNLOCK_ALL", "PANIC_LOCK"):
            total = sum(
                max(0, j.total_bytes)
                for j in self.service.list_jobs()
                if j.is_selected or self.action == "PANIC_LOCK"
            )
            if total > 0:
                return total
        return 0

    def run(self) -> None:
        run_id = f"mv_run_{int(time.time())}"
        start_ts = time.monotonic()
        est_total_bytes = self._estimate_job_total_bytes()
        last_bytes_sample = 0
        last_sample_ts = start_ts

        if self.action != "INSPECT_STATUS":
            logger.info("MultiVaultWorker started: action=%s, job_id=%s", self.action, self.job_id)

        def progress_cb(phase: str, current: int, total: int, msg: str) -> None:
            nonlocal last_bytes_sample, last_sample_ts
            now = time.monotonic()
            phase_changed = phase != self._last_phase
            if not phase_changed and (now - self._last_progress_ts) < 0.066:
                return

            self._last_progress_ts = now
            self._last_phase = phase

            safe_total = max(1, total)
            ratio = max(0.0, min(1.0, float(current) / float(safe_total)))

            # Compute smoothed speed (MB/s) and ETA
            if total > 100:
                approx_bytes = current
                approx_total = total
            elif est_total_bytes > 0:
                approx_bytes = int(ratio * est_total_bytes)
                approx_total = est_total_bytes
            else:
                approx_bytes = 0
                approx_total = 0

            dt = now - last_sample_ts
            if dt >= 0.15 and approx_bytes >= last_bytes_sample:
                inst_mbps = ((approx_bytes - last_bytes_sample) / dt) / (1024 * 1024)
                self._ema_mbps = (
                    inst_mbps if self._ema_mbps <= 0.0 else (0.25 * inst_mbps + 0.75 * self._ema_mbps)
                )
                last_bytes_sample = approx_bytes
                last_sample_ts = now

            elapsed = max(0.001, now - start_ts)
            eta_seconds: int | None = None
            if 0.02 < ratio < 1.0 and elapsed > 0.25:
                eta_seconds = max(1, int(elapsed * (1.0 - ratio) / ratio))

            job_label = self.job_id or (
                "panic_lock"
                if self.action == "PANIC_LOCK"
                else ("job_zalo_default" if "ZALO" in self.action else "multi_vault")
            )
            self.event_queue.put(
                ProgressEvent(
                    run_id=run_id,
                    job_id=job_label,
                    ui_state=UIState.RUNNING,
                    current_file_path=msg,
                    current_phase=phase,
                    files_processed=current,
                    total_files=safe_total,
                    bytes_processed=approx_bytes if approx_total > 0 else current,
                    total_bytes=approx_total if approx_total > 0 else safe_total,
                    current_speed_mbps=round(self._ema_mbps, 2),
                    eta_seconds=eta_seconds,
                    verified_ok_count=0,
                    deleted_on_pc_count=0,
                )
            )

        try:
            if self.action == "INSPECT_STATUS":
                self._run_inspect_status()
                return

            if self.action == "RECOVERY_DECRYPT":
                self._run_recovery_decrypt(progress_cb)
                return

            if self.action == "LOCK_JOB" and self.job_id:
                ok, msg = self.service.lock_job(
                    self.job_id,
                    sync_to_nas_override=self.sync_to_nas,
                    progress_cb=progress_cb,
                    cancel_event=self._cancel_requested,
                )
                duration = time.monotonic() - start_ts
                fresh_job = self.service.get_job(self.job_id)
                report = MultiVaultJobReport(
                    operation="LOCK",
                    success=ok,
                    jobs_processed=1,
                    total_files=fresh_job.file_count if fresh_job and ok else 0,
                    total_bytes=fresh_job.total_bytes if fresh_job and ok else 0,
                    duration_seconds=duration,
                    job_results={self.job_id: ok},
                    error_message=None if ok else msg,
                )
                self.event_queue.put(report)

            elif self.action == "UNLOCK_JOB" and self.job_id:
                ok, msg = self.service.unlock_job(
                    self.job_id,
                    relaunch_app=self.relaunch_app,
                    progress_cb=progress_cb,
                    cancel_event=self._cancel_requested,
                )
                duration = time.monotonic() - start_ts
                fresh_job = self.service.get_job(self.job_id)
                report = MultiVaultJobReport(
                    operation="UNLOCK",
                    success=ok,
                    jobs_processed=1,
                    total_files=fresh_job.file_count if fresh_job and ok else 0,
                    total_bytes=fresh_job.total_bytes if fresh_job and ok else 0,
                    duration_seconds=duration,
                    job_results={self.job_id: ok},
                    error_message=None if ok else msg,
                )
                self.event_queue.put(report)

            elif self.action == "LOCK_ZALO":
                ok, msg = self.service.lock_zalo(
                    sync_to_nas_override=self.sync_to_nas,
                    progress_cb=progress_cb,
                    cancel_event=self._cancel_requested,
                )
                duration = time.monotonic() - start_ts
                fresh_job = self.service.get_job("job_zalo_default")
                report = MultiVaultJobReport(
                    operation="LOCK_ZALO",
                    success=ok,
                    jobs_processed=1,
                    total_files=fresh_job.file_count if fresh_job and ok else 0,
                    total_bytes=fresh_job.total_bytes if fresh_job and ok else 0,
                    duration_seconds=duration,
                    job_results={"job_zalo_default": ok},
                    error_message=None if ok else msg,
                )
                self.event_queue.put(report)

            elif self.action == "UNLOCK_ZALO":
                ok, msg = self.service.unlock_zalo(
                    relaunch_app=self.relaunch_app,
                    progress_cb=progress_cb,
                    cancel_event=self._cancel_requested,
                )
                duration = time.monotonic() - start_ts
                fresh_job = self.service.get_job("job_zalo_default")
                report = MultiVaultJobReport(
                    operation="UNLOCK_ZALO",
                    success=ok,
                    jobs_processed=1,
                    total_files=fresh_job.file_count if fresh_job and ok else 0,
                    total_bytes=fresh_job.total_bytes if fresh_job and ok else 0,
                    duration_seconds=duration,
                    job_results={"job_zalo_default": ok},
                    error_message=None if ok else msg,
                )
                self.event_queue.put(report)

            elif self.action == "LOCK_ALL":
                report = self.service.lock_all_selected(
                    sync_to_nas=self.sync_to_nas,
                    progress_cb=progress_cb,
                    exclude_zalo=self.exclude_zalo,
                    cancel_event=self._cancel_requested,
                )
                self.event_queue.put(report)

            elif self.action == "UNLOCK_ALL":
                report = self.service.unlock_all_selected(
                    progress_cb=progress_cb,
                    exclude_zalo=self.exclude_zalo,
                    cancel_event=self._cancel_requested,
                )
                self.event_queue.put(report)

            elif self.action == "PANIC_LOCK":
                import inspect

                sig = inspect.signature(self.service.panic_emergency_lock_all)
                panic_kwargs: dict[str, Any] = {
                    "sync_to_nas": self.sync_to_nas,
                    "progress_cb": progress_cb,
                    "cancel_event": self._cancel_requested,
                }
                if "allow_elevation" in sig.parameters:
                    panic_kwargs["allow_elevation"] = self.allow_elevation
                report = self.service.panic_emergency_lock_all(**panic_kwargs)
                self.event_queue.put(report)

            else:
                raise ValueError(f"Unsupported worker action: {self.action}")

        except Exception as err:
            logger.exception("MultiVaultWorker encountered error: %s", err)
            if self.action == "RECOVERY_DECRYPT":
                self.event_queue.put(
                    RecoveryUnlockResult(ok=False, restored_count=0, message=str(err))
                )
                return
            if self.action == "INSPECT_STATUS":
                return
            fail_report = MultiVaultJobReport(
                operation=self.action,
                success=False,
                jobs_processed=0,
                total_files=0,
                total_bytes=0,
                duration_seconds=time.monotonic() - start_ts,
                error_message=str(err),
            )
            self.event_queue.put(fail_report)

    def _run_inspect_status(self) -> None:
        """Inspect jobs, disk free space, and Zalo partitions completely off UI thread."""
        jobs_out: list[ProtectedVaultJob] = []
        vault_sizes: dict[str, int] = {}

        for job in self.service.list_jobs():
            if self._cancel_requested.is_set():
                return
            try:
                inspected = self.service.inspect_job_status(job.job_id)
            except Exception:
                inspected = job
            jobs_out.append(inspected)

            norm_v = normalize_windows_path(inspected.vault_file_path)
            v_size = 0
            if os.path.isfile(norm_v):
                with contextlib.suppress(OSError):
                    v_size = os.path.getsize(norm_v)
            vault_sizes[inspected.job_id] = v_size

        disk_probe_path: str | Path = self.service.get_default_vault_output_path("vprobe")
        for j in jobs_out:
            if j.vault_file_path:
                disk_probe_path = Path(j.vault_file_path).parent
                break
        disk_free = self.service.get_disk_free_bytes(disk_probe_path)

        zalo_status: ZaloVaultStatus | None = None
        partition_stats: dict[str, tuple[bool, int, int]] = {}
        if self.zalo_config is not None:
            zalo_svc = ZaloVaultService(catalog_repo=self.catalog_repo)
            zalo_status = zalo_svc.inspect_local_status(self.zalo_config)
            skip_cache = bool(self.zalo_config.skip_browser_cache)
            partition_stats = {
                "zalo_data": _inspect_single_partition(
                    self.zalo_config.zalo_data_dir, skip_browser_cache=skip_cache
                ),
                "zalo_pc": _inspect_single_partition(
                    self.zalo_config.zalo_pc_dir, skip_browser_cache=skip_cache
                ),
                "zalo_received": _inspect_single_partition(
                    self.zalo_config.zalo_received_dir, skip_browser_cache=skip_cache
                ),
            }

        self.event_queue.put(
            VaultSnapshotEvent(
                jobs=jobs_out,
                zalo_status=zalo_status,
                disk_free_bytes=disk_free,
                vault_sizes=vault_sizes,
                partition_stats=partition_stats,
            )
        )

    def _run_recovery_decrypt(self, progress_cb: Callable[[str, int, int, str], None]) -> None:
        """Decrypt any DPV2 vault file using Slot 2 Master Recovery Key off UI thread."""
        def _adapter_progress(done: int, total: int, label: str) -> None:
            progress_cb("RECOVERY_DECRYPT", done, max(1, total), f"Đang giải mã: {label}")

        ok, restored_count, msg = MultiFolderVaultAdapter.decrypt_with_recovery_key(
            vault_file_path=self.vault_file_path,
            recovery_key=self.recovery_key,
            target_override_dir=self.target_override_dir,
            remove_vault_after=self.remove_vault_after,
            progress_cb=_adapter_progress,
            cancel_event=self._cancel_requested,
        )
        self.event_queue.put(
            RecoveryUnlockResult(ok=ok, restored_count=restored_count, message=msg)
        )


class AsyncTaskRunner(threading.Thread):
    """Generic non-blocking background runner posting AsyncTaskResult into event_queue."""

    def __init__(
        self,
        event_queue: queue.Queue[Any],
        task_name: str,
        fn: Callable[[], Any],
    ) -> None:
        super().__init__(name=f"AsyncTask-{task_name}", daemon=True)
        self.event_queue = event_queue
        self.task_name = task_name
        self.fn = fn

    def run(self) -> None:
        try:
            res = self.fn()
            if isinstance(res, AsyncTaskResult):
                self.event_queue.put(res)
            elif isinstance(res, tuple) and len(res) == 3 and isinstance(res[0], bool):
                ok, payload, msg = res
                self.event_queue.put(
                    AsyncTaskResult(
                        task_name=self.task_name,
                        ok=ok,
                        payload=payload,
                        message=str(msg or ""),
                    )
                )
            else:
                self.event_queue.put(
                    AsyncTaskResult(task_name=self.task_name, ok=True, payload=res, message="")
                )
        except Exception as exc:
            logger.warning("AsyncTask '%s' failed: %s", self.task_name, exc)
            self.event_queue.put(
                AsyncTaskResult(task_name=self.task_name, ok=False, payload=None, message=str(exc))
            )
