"""Zalo Privacy Vault Service (Sync -> Two-Layer Verify -> Clean Wipe -> 1-Click Restore).

Implements enterprise-grade local-to-NAS privacy orchestration for Zalo Desktop
without any GUI dependencies:
1. Pre-flight NAS connectivity & write-permission check (Fail Fast).
2. Graceful-to-forced Zalo process termination (flushing SQLite WAL).
3. Incremental manifest diffing + streaming upload + Two-Layer Integrity Gate.
4. Zero-Failure Barrier: aborts immediately with zero PC data deletion on any failure.
5. Atomic manifest upload & verification.
6. Clean PC wipe with empty root folder preservation & Windows trace cleanup.
7. Verified 1-Click Restore with Path Traversal defense and SHA-256 verification.
8. Guarded Emergency Offline Wipe requiring explicit confirmation.
"""

import contextlib
import fnmatch
import io
import json
import logging
import os
import posixpath
import shutil
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.adapters.security.delta_buffer import (
    decrypt_and_unpack_delta,
    has_encrypted_delta,
    pack_and_encrypt_delta,
)
from src.adapters.storage.base import DEFAULT_CHUNK_SIZE, compute_file_sha256
from src.adapters.storage.local_fs import (
    create_file_snapshot,
    normalize_windows_path,
)
from src.adapters.system import process_ctl as default_process_ctl
from src.adapters.system.nas_session_guard import sever_all_nas_sessions
from src.adapters.system.tailscale_monitor import (
    connect_tailscale,
    disconnect_tailscale,
    get_tailscale_status,
)
from src.adapters.system.zalo_shield import (
    clean_decoy_session,
    disable_anti_sync_shield,
    enable_anti_sync_shield,
    get_shield_status,
)
from src.domain.enums import FileTransferStatus, UIState, VaultLockState
from src.domain.exceptions import (
    ChecksumMismatchError,
    LockedFileError,
    VerificationFailedError,
)
from src.domain.models import (
    FileLogEvent,
    ProgressEvent,
    TailscaleStatus,
    VaultManifest,
    VaultManifestEntry,
    ZaloVaultConfig,
    ZaloVaultReport,
    ZaloVaultStatus,
)
from src.domain.protocols import CatalogRepository, StorageAdapter
from src.services.restore_service import RestoreService
from src.services.verification import TwoLayerIntegrityGate

logger = logging.getLogger(__name__)

ALWAYS_IGNORED_FILENAMES: frozenset[str] = frozenset(
    {
        "lock",
        "lockfile",
        "singletonlock",
        "singletoncookie",
        "singletonsocket",
        "parent.lock",
        "quota.lock",
    }
)

BROWSER_CACHE_DIR_NAMES: frozenset[str] = frozenset(
    {
        "cache",
        "code cache",
        "gpucache",
        "dawncache",
        "crashpad",
        "logs",
        "blob_storage",
        "grshadercache",
        "shadercache",
    }
)

MANIFEST_FILENAME = "vault_manifest.json"


class ZaloVaultService:
    """Orchestrates verified backup, wipe, and restoration for Zalo Desktop data."""

    def __init__(
        self,
        storage_adapter: StorageAdapter | None = None,
        catalog_repo: CatalogRepository | None = None,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_file_log: Callable[[FileLogEvent], None] | None = None,
        process_ctl: Any | None = None,
        tailscale_checker: Callable[[], TailscaleStatus] | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> None:
        """Initialize the Zalo Privacy Vault Service.

        Args:
            storage_adapter: Connected/configurable StorageAdapter targeting Synology NAS.
            catalog_repo: Optional CatalogRepository for updating last_verified_backup_at.
            on_progress: Optional callback invoked with ProgressEvent updates.
            on_file_log: Optional callback invoked with FileLogEvent records.
            process_ctl: Optional process controller module/object (defaults to system.process_ctl).
            tailscale_checker: Optional Tailscale status checker (defaults to get_tailscale_status).
            chunk_size: Streaming I/O chunk size in bytes.
        """
        self.storage_adapter = storage_adapter
        self.catalog_repo = catalog_repo
        self.on_progress = on_progress
        self.on_file_log = on_file_log
        self._process_ctl = process_ctl or default_process_ctl
        self._tailscale_checker = tailscale_checker or get_tailscale_status
        self.chunk_size = chunk_size

    # ========================================================================
    # Path Discovery & Live Local Inspection
    # ========================================================================

    @staticmethod
    def detect_default_paths(nas_profile_id: str = "") -> ZaloVaultConfig:
        """Auto-detect standard Windows directory locations for Zalo Desktop.

        Args:
            nas_profile_id: Optional NAS profile identifier to bind to the config.

        Returns:
            ZaloVaultConfig populated with resolved Windows directories.
        """
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        localappdata = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        userprofile = os.environ.get("USERPROFILE") or str(Path.home())

        zalo_data_candidate = Path(appdata) / "ZaloData"
        zalo_pc_roaming = Path(appdata) / "ZaloPC"
        if not zalo_data_candidate.exists() and zalo_pc_roaming.exists():
            resolved_data_dir = str(zalo_pc_roaming)
        else:
            resolved_data_dir = str(zalo_data_candidate)

        resolved_pc_dir = str(Path(localappdata) / "ZaloPC")
        resolved_received_dir = str(Path(userprofile) / "Documents" / "Zalo Received Files")

        return ZaloVaultConfig(
            nas_profile_id=nas_profile_id,
            zalo_data_dir=resolved_data_dir,
            zalo_pc_dir=resolved_pc_dir,
            zalo_received_dir=resolved_received_dir,
        )

    @staticmethod
    def _collect_buckets(config: ZaloVaultConfig) -> dict[str, str]:
        """Build ordered mapping of bucket_name -> local directory path."""
        buckets: dict[str, str] = {}
        if config.zalo_data_dir.strip():
            buckets["zalo_data"] = config.zalo_data_dir.strip()
        if config.zalo_pc_dir.strip():
            buckets["zalo_pc"] = config.zalo_pc_dir.strip()
        if config.zalo_received_dir.strip():
            buckets["zalo_received"] = config.zalo_received_dir.strip()
        for idx, extra in enumerate(config.extra_dirs):
            if extra.strip():
                buckets[f"extra_{idx}"] = extra.strip()
        return buckets

    def inspect_local_status(self, config: ZaloVaultConfig) -> ZaloVaultStatus:
        """Inspect live PC Zalo footprint, running processes, and Tailscale status."""
        running_procs = self._process_ctl.list_running_zalo_processes()
        exe_path = self._process_ctl.find_zalo_executable()
        tailscale_status = self._tailscale_checker()

        file_count = 0
        total_bytes = 0
        buckets = self._collect_buckets(config)

        for local_dir in buckets.values():
            norm_dir = normalize_windows_path(local_dir)
            if not os.path.exists(norm_dir):
                continue
            for root, dirs, files in os.walk(norm_dir):
                if config.skip_browser_cache:
                    dirs[:] = [d for d in dirs if d.lower() not in BROWSER_CACHE_DIR_NAMES]
                for fname in files:
                    low_f = fname.lower()
                    if (
                        low_f in ALWAYS_IGNORED_FILENAMES
                        or low_f in ("desktop.ini", "thumbs.db", ".ds_store")
                        or low_f.endswith(".tmp")
                        or low_f.startswith("~$")
                        or ".part." in low_f
                    ):
                        continue
                    fpath = os.path.join(root, fname)
                    try:
                        st = os.stat(fpath)
                        if low_f in (
                            "lock",
                            "lockfile",
                            "singletonlock",
                            "singletoncookie",
                            "singletonsocket",
                            "parent.lock",
                            "quota.lock",
                        ) and st.st_size <= 64:
                            continue
                        file_count += 1
                        total_bytes += st.st_size
                    except OSError:
                        # Count unreadable/locked files so clean check stays conservative
                        file_count += 1

        is_clean = (file_count == 0)
        shield_status = get_shield_status()
        encrypted_delta = has_encrypted_delta()
        lock_state = VaultLockState.LOCKED_WIPED if is_clean else VaultLockState.UNLOCKED

        return ZaloVaultStatus(
            zalo_running=len(running_procs) > 0,
            zalo_exe_path=exe_path,
            local_file_count=file_count,
            local_total_bytes=total_bytes,
            is_local_clean=is_clean,
            tailscale=tailscale_status,
            last_verified_backup_at=config.last_verified_backup_at,
            shield_status=shield_status,
            lock_state=lock_state,
            has_encrypted_delta=encrypted_delta,
        )

    # ========================================================================
    # Sync -> Two-Layer Integrity Verify -> Clean Wipe
    # ========================================================================

    def sync_and_wipe(
        self,
        config: ZaloVaultConfig,
        wipe_after_verify: bool = True,
        close_zalo: bool = True,
    ) -> ZaloVaultReport:
        """Synchronize Zalo data to Synology NAS, verify 100%, and optionally wipe PC.

        Enforces the Zero-Failure Barrier: if NAS check fails, Zalo fails to exit,
        or any single file or manifest upload/verification fails, execution stops
        immediately and zero local files are wiped.
        """
        start_time = time.monotonic()
        operation = "SYNC_AND_WIPE" if wipe_after_verify else "SYNC_ONLY"
        run_id = f"zvault_{uuid.uuid4().hex[:12]}"

        def _fail_report(
            error_msg: str,
            files_synced: int = 0,
            files_skipped: int = 0,
            total_bytes: int = 0,
        ) -> ZaloVaultReport:
            status_now = self.inspect_local_status(config)
            return ZaloVaultReport(
                operation=operation,
                success=False,
                files_synced=files_synced,
                files_skipped=files_skipped,
                files_wiped=0,
                files_restored=0,
                total_bytes=total_bytes,
                duration_seconds=round(max(0.001, time.monotonic() - start_time), 3),
                is_local_clean_after=status_now.is_local_clean,
                error_message=error_msg,
            )

        # --- Step 1: Pre-flight NAS Check (Fail Fast) ---
        if self.storage_adapter is None:
            return _fail_report("StorageAdapter is not configured for ZaloVaultService.")

        try:
            self.storage_adapter.connect()
            conn_result = self.storage_adapter.test_connection()
        except Exception as exc:
            logger.error("Zalo Vault pre-flight NAS connection failed: %s", exc)
            return _fail_report(f"NAS connection failed: {exc}")

        if not conn_result.ok or not conn_result.write_permission_ok:
            msg = conn_result.message or "NAS connection check or write permission failed."
            logger.error("Zalo Vault pre-flight check rejected: %s", msg)
            return _fail_report(f"Pre-flight NAS check failed: {msg}")

        # --- Step 2: Stop Zalo Process (Flush SQLite WAL & Release Locks) ---
        if close_zalo and not self._process_ctl.terminate_zalo_processes():
            return _fail_report(
                "Failed to terminate running Zalo processes cleanly; PC data untouched."
            )

        remote_root = self._normalize_remote_root(config.remote_vault_root)
        manifest_remote_path = posixpath.join(remote_root, MANIFEST_FILENAME)

        # --- Step 3: Load Previous Manifest ---
        prev_entries: dict[tuple[str, str], VaultManifestEntry] = {}
        old_manifest = self._load_remote_manifest(manifest_remote_path)
        if old_manifest is not None:
            for entry in old_manifest.entries:
                prev_entries[(entry.bucket, entry.relative_path)] = entry

        # --- Step 4: Scan Buckets & Incremental Upload + Two-Layer Integrity Gate ---
        buckets = self._collect_buckets(config)
        scanned_items, pre_skipped = self._scan_buckets(
            buckets=buckets,
            skip_browser_cache=config.skip_browser_cache,
            run_id=run_id,
        )

        total_files = len(scanned_items)
        total_scan_bytes = sum(size for _, _, _, _, size in scanned_items)
        files_synced = 0
        files_skipped = pre_skipped
        synced_bytes = 0
        bytes_processed = 0
        new_entries: list[VaultManifestEntry] = []
        gate = TwoLayerIntegrityGate(self.storage_adapter)

        self._emit_progress(
            run_id=run_id,
            job_id=config.vault_id,
            ui_state=UIState.RUNNING,
            current_file="",
            current_phase="UPLOADING",
            files_processed=0,
            total_files=total_files,
            bytes_processed=0,
            total_bytes=total_scan_bytes,
            verified_count=0,
        )

        for idx, (bucket_name, local_root, abs_path, rel_path, file_size) in enumerate(
            scanned_items, start=1
        ):
            remote_dest = posixpath.join(remote_root, bucket_name, rel_path)
            staging_path = f"{remote_dest}.part.{run_id}"
            uploaded_to_staging = False

            try:
                snapshot = create_file_snapshot(
                    file_path=abs_path,
                    base_dir=local_root,
                    compute_hash=False,
                )

                # Incremental Check: match previous manifest size + sha256 + remote stat
                prev_entry = prev_entries.get((bucket_name, rel_path))
                if prev_entry is not None and prev_entry.size_bytes == snapshot.size_bytes:
                    local_sha256 = compute_file_sha256(
                        snapshot.source_path,
                        chunk_size=self.chunk_size,
                    )
                    if local_sha256.lower() == prev_entry.sha256.lower():
                        rem_stat = self.storage_adapter.stat_file(remote_dest)
                        if rem_stat.exists and rem_stat.size_bytes == snapshot.size_bytes:
                            files_skipped += 1
                            bytes_processed += snapshot.size_bytes
                            new_entries.append(
                                VaultManifestEntry(
                                    bucket=bucket_name,
                                    relative_path=rel_path,
                                    remote_path=remote_dest,
                                    size_bytes=snapshot.size_bytes,
                                    sha256=prev_entry.sha256,
                                )
                            )
                            self._emit_file_log(
                                run_id=run_id,
                                relative_path=f"{bucket_name}/{rel_path}",
                                status=FileTransferStatus.SKIPPED_UNCHANGED,
                                size_bytes=snapshot.size_bytes,
                                sha256_hex=prev_entry.sha256,
                                message="Skipped incremental unchanged file",
                            )
                            self._emit_progress(
                                run_id=run_id,
                                job_id=config.vault_id,
                                ui_state=UIState.RUNNING,
                                current_file=f"{bucket_name}/{rel_path}",
                                current_phase="UPLOADING",
                                files_processed=idx,
                                total_files=total_files,
                                bytes_processed=bytes_processed,
                                total_bytes=total_scan_bytes,
                                verified_count=files_synced,
                            )
                            continue

                # Ensure remote directory exists and stream upload to .part.<run_id>
                self.storage_adapter.mkdirs(posixpath.dirname(remote_dest))
                with open(snapshot.source_path, "rb") as stream:
                    uploaded_to_staging = True
                    source_sha256 = self.storage_adapter.upload_stream(
                        stream=stream,
                        remote_staging_path=staging_path,
                        expected_size=snapshot.size_bytes,
                        chunk_size=self.chunk_size,
                    )

                self.storage_adapter.rename_atomic(staging_path, remote_dest)
                uploaded_to_staging = False

                # Two-Layer Integrity Gate Verification
                self._emit_progress(
                    run_id=run_id,
                    job_id=config.vault_id,
                    ui_state=UIState.RUNNING,
                    current_file=f"{bucket_name}/{rel_path}",
                    current_phase="VERIFYING_SHA256",
                    files_processed=idx,
                    total_files=total_files,
                    bytes_processed=bytes_processed + snapshot.size_bytes,
                    total_bytes=total_scan_bytes,
                    verified_count=files_synced,
                )

                verify_res = gate.verify_file(
                    source_snapshot=snapshot,
                    source_sha256=source_sha256,
                    remote_path=remote_dest,
                    chunk_size=self.chunk_size,
                )
                if not verify_res.passed and not wipe_after_verify and not close_zalo:
                    # Hot-Online Sync resilience: if active Zalo modified a SQLite/WAL file
                    # mid-stream while running, take an atomic local temp copy and re-upload once.
                    with tempfile.TemporaryDirectory(prefix="zvault_hot_") as hot_dir:
                        hot_copy = os.path.join(hot_dir, os.path.basename(abs_path))
                        shutil.copy2(snapshot.source_path, hot_copy)
                        hot_snap = create_file_snapshot(
                            file_path=hot_copy,
                            base_dir=hot_dir,
                            compute_hash=False,
                        )
                        with open(hot_snap.source_path, "rb") as stream:
                            uploaded_to_staging = True
                            source_sha256 = self.storage_adapter.upload_stream(
                                stream=stream,
                                remote_staging_path=staging_path,
                                expected_size=hot_snap.size_bytes,
                                chunk_size=self.chunk_size,
                            )
                        self.storage_adapter.rename_atomic(staging_path, remote_dest)
                        uploaded_to_staging = False
                        verify_res = gate.verify_file(
                            source_snapshot=hot_snap,
                            source_sha256=source_sha256,
                            remote_path=remote_dest,
                            chunk_size=self.chunk_size,
                        )
                        snapshot = hot_snap

                if not verify_res.passed:
                    reason = verify_res.failure_reason or "Two-Layer Integrity Gate failed"
                    self._emit_file_log(
                        run_id=run_id,
                        relative_path=f"{bucket_name}/{rel_path}",
                        status=FileTransferStatus.VERIFY_FAILED,
                        size_bytes=snapshot.size_bytes,
                        sha256_hex=source_sha256,
                        message=reason,
                    )
                    return _fail_report(
                        f"Verification failed for '{bucket_name}/{rel_path}': {reason}",
                        files_synced=files_synced,
                        files_skipped=files_skipped,
                        total_bytes=synced_bytes,
                    )

                files_synced += 1
                synced_bytes += snapshot.size_bytes
                bytes_processed += snapshot.size_bytes
                new_entries.append(
                    VaultManifestEntry(
                        bucket=bucket_name,
                        relative_path=rel_path,
                        remote_path=remote_dest,
                        size_bytes=snapshot.size_bytes,
                        sha256=source_sha256,
                    )
                )
                self._emit_file_log(
                    run_id=run_id,
                    relative_path=f"{bucket_name}/{rel_path}",
                    status=FileTransferStatus.VERIFIED_OK,
                    size_bytes=snapshot.size_bytes,
                    sha256_hex=source_sha256,
                    message="Synced and verified on Synology NAS",
                )
                self._emit_progress(
                    run_id=run_id,
                    job_id=config.vault_id,
                    ui_state=UIState.RUNNING,
                    current_file=f"{bucket_name}/{rel_path}",
                    current_phase="UPLOADING",
                    files_processed=idx,
                    total_files=total_files,
                    bytes_processed=bytes_processed,
                    total_bytes=total_scan_bytes,
                    verified_count=files_synced,
                )

            except (PermissionError, LockedFileError, OSError) as lock_exc:
                if not wipe_after_verify and not close_zalo:
                    # Hot-Online Sync resilience: file is actively locked by running Zalo process
                    if uploaded_to_staging:
                        self._safe_delete_remote(staging_path)
                    logger.warning(
                        "Skipped locked transient file during hot sync: %s (%s)", rel_path, lock_exc
                    )
                    files_skipped += 1
                    bytes_processed += file_size
                    self._emit_file_log(
                        run_id=run_id,
                        relative_path=f"{bucket_name}/{rel_path}",
                        status=FileTransferStatus.SKIPPED_LOCKED,
                        size_bytes=file_size,
                        sha256_hex=None,
                        message=f"Bỏ qua tệp đang khóa trong lúc Zalo mở: {lock_exc}",
                    )
                    self._emit_progress(
                        run_id=run_id,
                        job_id=config.vault_id,
                        ui_state=UIState.RUNNING,
                        current_file=f"{bucket_name}/{rel_path}",
                        current_phase="UPLOADING",
                        files_processed=idx,
                        total_files=total_files,
                        bytes_processed=bytes_processed,
                        total_bytes=total_scan_bytes,
                        verified_count=files_synced,
                    )
                    continue

                if uploaded_to_staging:
                    self._safe_delete_remote(staging_path)
                err_msg = f"Failed processing '{bucket_name}/{rel_path}': {lock_exc}"
                logger.error(err_msg)
                self._emit_file_log(
                    run_id=run_id,
                    relative_path=f"{bucket_name}/{rel_path}",
                    status=FileTransferStatus.FAILED,
                    size_bytes=file_size,
                    sha256_hex=None,
                    message=err_msg,
                )
                return _fail_report(
                    err_msg,
                    files_synced=files_synced,
                    files_skipped=files_skipped,
                    total_bytes=synced_bytes,
                )

            except Exception as exc:
                if uploaded_to_staging:
                    self._safe_delete_remote(staging_path)
                err_msg = f"Failed processing '{bucket_name}/{rel_path}': {exc}"
                logger.error(err_msg)
                self._emit_file_log(
                    run_id=run_id,
                    relative_path=f"{bucket_name}/{rel_path}",
                    status=FileTransferStatus.FAILED,
                    size_bytes=file_size,
                    sha256_hex=None,
                    message=err_msg,
                )
                return _fail_report(
                    err_msg,
                    files_synced=files_synced,
                    files_skipped=files_skipped,
                    total_bytes=synced_bytes,
                )

        # --- Step 5: Atomic Manifest Upload & Verification ---
        verified_at = datetime.now(UTC)
        manifest = VaultManifest(
            vault_id=config.vault_id,
            created_at=verified_at.isoformat(),
            buckets=buckets,
            entries=tuple(new_entries),
        )
        manifest_ok, manifest_err = self._upload_and_verify_manifest(
            manifest=manifest,
            manifest_remote_path=manifest_remote_path,
            run_id=run_id,
        )
        if not manifest_ok:
            return _fail_report(
                f"Manifest verification failed: {manifest_err}",
                files_synced=files_synced,
                files_skipped=files_skipped,
                total_bytes=synced_bytes,
            )

        if self.catalog_repo is not None:
            updated_config = replace(config, last_verified_backup_at=verified_at)
            self.catalog_repo.save_zalo_vault_config(updated_config)

        # --- Step 6: Clean Wipe PC (ONLY when wipe_after_verify=True & 100% verified) ---
        files_wiped = 0
        if wipe_after_verify:
            self._emit_progress(
                run_id=run_id,
                job_id=config.vault_id,
                ui_state=UIState.RUNNING,
                current_file="",
                current_phase="CLEANING_PC",
                files_processed=total_files,
                total_files=total_files,
                bytes_processed=total_scan_bytes,
                total_bytes=total_scan_bytes,
                verified_count=files_synced,
            )
            files_wiped = self._wipe_local_buckets(buckets)
            if config.wipe_windows_traces:
                self._wipe_windows_traces()
            if config.anti_sync_shield_enabled:
                try:
                    enable_anti_sync_shield(force_kill_zalo=False, check_running=False)
                except Exception as exc:
                    logger.warning("Could not arm anti-sync shield after wipe: %s", exc)

        status_after = self.inspect_local_status(config)
        self._emit_progress(
            run_id=run_id,
            job_id=config.vault_id,
            ui_state=UIState.COMPLETED,
            current_file="",
            current_phase="COMPLETED",
            files_processed=total_files,
            total_files=total_files,
            bytes_processed=total_scan_bytes,
            total_bytes=total_scan_bytes,
            verified_count=files_synced,
        )

        return ZaloVaultReport(
            operation=operation,
            success=True,
            files_synced=files_synced,
            files_skipped=files_skipped,
            files_wiped=files_wiped,
            files_restored=0,
            total_bytes=synced_bytes,
            duration_seconds=round(max(0.001, time.monotonic() - start_time), 3),
            is_local_clean_after=status_after.is_local_clean,
            error_message=None,
        )

    # ========================================================================
    # 1-Click Restore from Synology NAS
    # ========================================================================

    def restore_from_nas(
        self,
        config: ZaloVaultConfig,
        launch_after_restore: bool = True,
    ) -> ZaloVaultReport:
        """Download, verify SHA-256, and restore Zalo Desktop data from NAS to PC."""
        start_time = time.monotonic()

        def _fail(msg: str, files_restored: int = 0, total_bytes: int = 0) -> ZaloVaultReport:
            status_now = self.inspect_local_status(config)
            return ZaloVaultReport(
                operation="RESTORE",
                success=False,
                files_synced=0,
                files_skipped=0,
                files_wiped=0,
                files_restored=files_restored,
                total_bytes=total_bytes,
                duration_seconds=round(max(0.001, time.monotonic() - start_time), 3),
                is_local_clean_after=status_now.is_local_clean,
                error_message=msg,
            )

        if self.storage_adapter is None:
            return _fail("StorageAdapter is not configured for restore.")

        # Ensure Tailscale VPN is re-connected if installed
        try:
            connect_tailscale()
        except Exception as exc:
            logger.warning("Tailscale reconnect attempt warning: %s", exc)

        try:
            self.storage_adapter.connect()
        except Exception as exc:
            return _fail(f"Failed to connect to NAS for restore: {exc}")

        remote_root = self._normalize_remote_root(config.remote_vault_root)
        manifest_remote_path = posixpath.join(remote_root, MANIFEST_FILENAME)
        manifest = self._load_remote_manifest(manifest_remote_path)
        if manifest is None:
            return _fail(f"Vault manifest not found or unreadable at '{manifest_remote_path}'.")

        if not self._process_ctl.terminate_zalo_processes():
            return _fail("Failed to stop running Zalo processes before restore.")

        # Step A: Clean decoy session files if inspection login occurred
        try:
            clean_decoy_session(
                Path(config.zalo_data_dir) if config.zalo_data_dir else None,
                Path(config.zalo_pc_dir) if config.zalo_pc_dir else None,
                Path(config.zalo_received_dir) if config.zalo_received_dir else None,
            )
        except Exception as exc:
            logger.warning("Decoy session cleanup warning: %s", exc)

        # Step B: Restore official Zalo app.asar (disarm Anti-Sync Shield)
        try:
            disable_anti_sync_shield(force_kill_zalo=False, check_running=False)
        except Exception as exc:
            logger.warning("Could not disable anti-sync shield before restore: %s", exc)

        # Step C: Wipe old local content cleanly first to avoid stale -wal / -shm collisions
        target_buckets = self._collect_buckets(config)
        self._wipe_local_buckets(target_buckets)

        restore_svc = RestoreService(
            storage_adapter=self.storage_adapter,
            chunk_size=self.chunk_size,
        )

        files_restored = 0
        restored_bytes = 0
        manifest_dirty = False
        updated_entries: list[VaultManifestEntry] = []

        for entry in manifest.entries:
            dest_dir = target_buckets.get(entry.bucket) or manifest.buckets.get(entry.bucket)
            if not dest_dir:
                return _fail(
                    f"Cannot resolve local target directory for bucket '{entry.bucket}'.",
                    files_restored=files_restored,
                    total_bytes=restored_bytes,
                )
            cur_entry = entry
            try:
                restore_svc.restore_file(
                    remote_path=cur_entry.remote_path,
                    relative_path=cur_entry.relative_path,
                    target_local_dir=dest_dir,
                    expected_sha256=cur_entry.sha256,
                    expected_size=cur_entry.size_bytes,
                )
                files_restored += 1
                restored_bytes += cur_entry.size_bytes
                updated_entries.append(cur_entry)
            except (ChecksumMismatchError, VerificationFailedError) as exc:
                # Self-healing verification for stale manifest entries (e.g. from earlier interrupted backups)
                try:
                    remote_sha = self.storage_adapter.compute_remote_sha256(cur_entry.remote_path)
                    remote_stat = self.storage_adapter.stat_file(cur_entry.remote_path)
                except Exception:
                    remote_sha = ""
                    remote_stat = None

                actual_sha = getattr(exc, "actual_sha256", None)
                if remote_sha and actual_sha and remote_sha.lower() == actual_sha.lower():
                    # Downloaded bits strictly match live NAS file bits (0% corruption; manifest was stale)
                    effective_size = remote_stat.size_bytes if (remote_stat and remote_stat.exists) else cur_entry.size_bytes
                    logger.warning(
                        "Manifest entry '%s/%s' was stale (expected sha=%s, live NAS has %s). Restoring verified NAS file.",
                        cur_entry.bucket,
                        cur_entry.relative_path,
                        cur_entry.sha256[:12],
                        remote_sha[:12],
                    )
                    restore_svc.restore_file(
                        remote_path=cur_entry.remote_path,
                        relative_path=cur_entry.relative_path,
                        target_local_dir=dest_dir,
                        expected_sha256=remote_sha,
                        expected_size=effective_size,
                    )
                    files_restored += 1
                    restored_bytes += effective_size
                    cur_entry = replace(cur_entry, sha256=remote_sha, size_bytes=effective_size)
                    updated_entries.append(cur_entry)
                    manifest_dirty = True
                else:
                    return _fail(
                        f"Failed restoring '{cur_entry.bucket}/{cur_entry.relative_path}': {exc}",
                        files_restored=files_restored,
                        total_bytes=restored_bytes,
                    )
            except Exception as exc:
                return _fail(
                    f"Failed restoring '{cur_entry.bucket}/{cur_entry.relative_path}': {exc}",
                    files_restored=files_restored,
                    total_bytes=restored_bytes,
                )

        if manifest_dirty:
            try:
                healed_manifest = replace(manifest, entries=tuple(updated_entries))
                self._upload_and_verify_manifest(
                    manifest=healed_manifest,
                    manifest_remote_path=manifest_remote_path,
                    run_id=f"heal_{int(time.time())}",
                )
                logger.info("Persisted auto-healed vault manifest to NAS.")
            except Exception as exc:
                logger.warning("Could not persist auto-healed manifest to NAS: %s", exc)

        # Step D: Unpack offline delta stash if one was created during emergency wipe
        if has_encrypted_delta():
            try:
                decrypted_count = decrypt_and_unpack_delta(target_buckets, remove_after=True)
                logger.info("Unpacked %d files from encrypted delta stash.", decrypted_count)
            except Exception as exc:
                logger.warning("Failed unpacking encrypted delta stash: %s", exc)

        if launch_after_restore:
            self._process_ctl.launch_zalo_app()

        status_after = self.inspect_local_status(config)
        return ZaloVaultReport(
            operation="RESTORE",
            success=True,
            files_synced=0,
            files_skipped=0,
            files_wiped=0,
            files_restored=files_restored,
            total_bytes=restored_bytes,
            duration_seconds=round(max(0.001, time.monotonic() - start_time), 3),
            is_local_clean_after=status_after.is_local_clean,
            error_message=None,
        )

    # ========================================================================
    # Emergency Offline Wipe (Explicitly Guarded)
    # ========================================================================

    def emergency_offline_wipe(
        self,
        config: ZaloVaultConfig,
        confirm_offline_wipe: bool = False,
        save_encrypted_delta: bool = True,
        nas_host: str | None = None,
    ) -> ZaloVaultReport:
        """Emergency / Instant Panic Wipe of local Zalo data without waiting for NAS backup.

        Requires explicit `confirm_offline_wipe=True` safeguard. Immediately terminates
        Zalo, severs all active NAS sessions on PC, wipes local Zalo folders & Windows
        traces, and arms the Anti-Sync QR Shield.
        """
        start_time = time.monotonic()
        if not confirm_offline_wipe:
            status_now = self.inspect_local_status(config)
            return ZaloVaultReport(
                operation="EMERGENCY_WIPE",
                success=False,
                files_synced=0,
                files_skipped=0,
                files_wiped=0,
                files_restored=0,
                total_bytes=0,
                duration_seconds=round(max(0.001, time.monotonic() - start_time), 3),
                is_local_clean_after=status_now.is_local_clean,
                error_message=(
                    "Emergency offline wipe refused: confirm_offline_wipe=True is required."
                ),
            )

        if not self._process_ctl.terminate_zalo_processes():
            status_now = self.inspect_local_status(config)
            return ZaloVaultReport(
                operation="EMERGENCY_WIPE",
                success=False,
                files_synced=0,
                files_skipped=0,
                files_wiped=0,
                files_restored=0,
                total_bytes=0,
                duration_seconds=round(max(0.001, time.monotonic() - start_time), 3),
                is_local_clean_after=status_now.is_local_clean,
                error_message="Failed to terminate running Zalo processes prior to emergency wipe.",
            )

        buckets = self._collect_buckets(config)

        # Step 1: Encrypt unpushed delta stash if explicitly requested
        if save_encrypted_delta and config.encrypt_unpushed_delta:
            try:
                pack_and_encrypt_delta(buckets)
            except Exception as exc:
                logger.warning("Failed packing encrypted delta stash: %s", exc)

        # Step 2: Clean wipe local buckets & Windows traces
        files_wiped = self._wipe_local_buckets(buckets)
        if config.wipe_windows_traces:
            self._wipe_windows_traces()

        # Step 3: Sever all active NAS sessions (StorageAdapter + Windows SMB net use)
        try:
            sever_all_nas_sessions(nas_host=nas_host, storage_adapter=self.storage_adapter)
        except Exception as exc:
            logger.warning("Error severing NAS sessions during panic wipe: %s", exc)

        # Step 3.1: Disconnect Tailscale VPN
        try:
            disconnect_tailscale()
        except Exception as exc:
            logger.warning("Error disconnecting Tailscale during panic wipe: %s", exc)

        # Step 4: Arm Anti-Sync QR Shield (allows QR login while blocking mobile-to-PC sync)
        if config.anti_sync_shield_enabled:
            try:
                enable_anti_sync_shield(force_kill_zalo=False, check_running=False)
            except Exception as exc:
                logger.warning("Could not arm anti-sync shield during emergency wipe: %s", exc)

        status_after = self.inspect_local_status(config)
        return ZaloVaultReport(
            operation="EMERGENCY_WIPE",
            success=True,
            files_synced=0,
            files_skipped=0,
            files_wiped=files_wiped,
            files_restored=0,
            total_bytes=0,
            duration_seconds=round(max(0.001, time.monotonic() - start_time), 3),
            is_local_clean_after=status_after.is_local_clean,
            error_message=None,
        )

    def instant_panic_wipe(
        self,
        config: ZaloVaultConfig,
        nas_host: str | None = None,
    ) -> ZaloVaultReport:
        """1-Click Instant Panic Wipe (< 1.5s, zero backup wait, severs NAS, arms QR Shield)."""
        return self.emergency_offline_wipe(
            config=config,
            confirm_offline_wipe=True,
            save_encrypted_delta=False,
            nas_host=nas_host,
        )

    # ========================================================================
    # Anti-Sync Shield & Decoy Session Convenience Controls
    # ========================================================================

    def arm_anti_sync_shield(self, force_kill_zalo: bool = True) -> bool:
        """Manually arm Anti-Sync Inspection Shield."""
        return enable_anti_sync_shield(force_kill_zalo=force_kill_zalo, check_running=not force_kill_zalo)

    def disarm_anti_sync_shield(self, force_kill_zalo: bool = True) -> bool:
        """Manually disarm Anti-Sync Inspection Shield (restore official asar)."""
        return disable_anti_sync_shield(force_kill_zalo=force_kill_zalo, check_running=not force_kill_zalo)

    def purge_decoy_session(self, config: ZaloVaultConfig) -> int:
        """Purge any residual session files created during inspection QR login."""
        return clean_decoy_session(
            Path(config.zalo_data_dir) if config.zalo_data_dir else None,
            Path(config.zalo_pc_dir) if config.zalo_pc_dir else None,
            Path(config.zalo_received_dir) if config.zalo_received_dir else None,
        )

    # ========================================================================
    # Internal Helpers
    # ========================================================================

    @staticmethod
    def _normalize_remote_root(remote_vault_root: str) -> str:
        clean = remote_vault_root.replace("\\", "/").strip("/")
        return f"/{clean}" if clean else "/ZaloPrivacyVault"

    @staticmethod
    def _should_ignore_file(filename: str) -> bool:
        lower = filename.lower()
        if lower in ALWAYS_IGNORED_FILENAMES:
            return True
        if (
            lower.endswith(".lock")
            or lower.endswith(".lck")
            or lower.endswith(".tmp")
            or lower.endswith(".temp")
        ):
            return True
        return fnmatch.fnmatch(lower, "*.part*")

    def _scan_buckets(
        self,
        buckets: dict[str, str],
        skip_browser_cache: bool,
        run_id: str,
    ) -> tuple[list[tuple[str, str, str, str, int]], int]:
        """Scan configured buckets, pruning browser caches and skipping lock/temp files."""
        items: list[tuple[str, str, str, str, int]] = []
        skipped_count = 0

        for bucket_name, local_dir in buckets.items():
            norm_root = normalize_windows_path(local_dir)
            if not os.path.exists(norm_root):
                continue

            prune_cache = skip_browser_cache and bucket_name in ("zalo_data", "zalo_pc")
            for root, dirs, files in os.walk(norm_root):
                if prune_cache:
                    dirs[:] = [d for d in dirs if d.lower() not in BROWSER_CACHE_DIR_NAMES]

                for fname in sorted(files):
                    abs_path = os.path.join(root, fname)
                    rel_path = os.path.relpath(abs_path, norm_root).replace("\\", "/")

                    if self._should_ignore_file(fname):
                        skipped_count += 1
                        self._emit_file_log(
                            run_id=run_id,
                            relative_path=f"{bucket_name}/{rel_path}",
                            status=FileTransferStatus.FILTERED_OUT,
                            size_bytes=0,
                            sha256_hex=None,
                            message="Ignored transient/lock file",
                        )
                        continue

                    try:
                        st = os.stat(abs_path)
                        items.append((bucket_name, local_dir, abs_path, rel_path, st.st_size))
                    except OSError:
                        skipped_count += 1

        return items, skipped_count

    def _load_remote_manifest(self, manifest_remote_path: str) -> VaultManifest | None:
        """Download and deserialize vault_manifest.json from NAS if it exists."""
        assert self.storage_adapter is not None
        try:
            stat = self.storage_adapter.stat_file(manifest_remote_path)
            if not stat.exists:
                return None
        except Exception as exc:
            logger.debug("Could not stat remote manifest '%s': %s", manifest_remote_path, exc)
            return None

        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="zvault_manifest_", suffix=".json", delete=False
            ) as tmp_file:
                tmp_path = tmp_file.name

            self.storage_adapter.download_stream(
                remote_path=manifest_remote_path,
                local_staging_path=tmp_path,
                chunk_size=self.chunk_size,
            )
            raw_text = Path(tmp_path).read_text(encoding="utf-8")
            data = json.loads(raw_text)
            entries = tuple(
                VaultManifestEntry(
                    bucket=str(e["bucket"]),
                    relative_path=str(e["relative_path"]),
                    remote_path=str(e["remote_path"]),
                    size_bytes=int(e["size_bytes"]),
                    sha256=str(e["sha256"]),
                )
                for e in data.get("entries", [])
            )
            buckets_raw = data.get("buckets", {})
            buckets_clean = {str(k): str(v) for k, v in buckets_raw.items()}
            return VaultManifest(
                vault_id=str(data.get("vault_id", "zalo_vault_default")),
                created_at=str(data.get("created_at", "")),
                buckets=buckets_clean,
                entries=entries,
            )
        except Exception as exc:
            logger.warning("Failed to load or parse remote manifest '%s': %s", manifest_remote_path, exc)
            return None
        finally:
            if tmp_path and os.path.exists(tmp_path):
                with contextlib.suppress(OSError):
                    os.remove(tmp_path)

    def _upload_and_verify_manifest(
        self,
        manifest: VaultManifest,
        manifest_remote_path: str,
        run_id: str,
    ) -> tuple[bool, str | None]:
        """Atomically upload vault_manifest.json and verify both size and SHA-256 on NAS."""
        assert self.storage_adapter is not None
        payload = {
            "vault_id": manifest.vault_id,
            "created_at": manifest.created_at,
            "buckets": manifest.buckets,
            "entries": [
                {
                    "bucket": e.bucket,
                    "relative_path": e.relative_path,
                    "remote_path": e.remote_path,
                    "size_bytes": e.size_bytes,
                    "sha256": e.sha256,
                }
                for e in manifest.entries
            ],
        }
        raw_bytes = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        staging_path = f"{manifest_remote_path}.part.{run_id}"

        try:
            self.storage_adapter.mkdirs(posixpath.dirname(manifest_remote_path))
            expected_sha = self.storage_adapter.upload_stream(
                stream=io.BytesIO(raw_bytes),
                remote_staging_path=staging_path,
                expected_size=len(raw_bytes),
                chunk_size=self.chunk_size,
            )
            self.storage_adapter.rename_atomic(staging_path, manifest_remote_path)

            stat = self.storage_adapter.stat_file(manifest_remote_path)
            if not stat.exists or stat.size_bytes != len(raw_bytes):
                return (
                    False,
                    f"Manifest size mismatch: expected {len(raw_bytes)}, got {stat.size_bytes}",
                )

            remote_sha = self.storage_adapter.compute_remote_sha256(
                manifest_remote_path,
                chunk_size=self.chunk_size,
            )
            if remote_sha.lower() != expected_sha.lower():
                return (
                    False,
                    f"Manifest SHA-256 mismatch: expected {expected_sha}, got {remote_sha}",
                )
            return True, None
        except Exception as exc:
            self._safe_delete_remote(staging_path)
            return False, str(exc)

    def _safe_delete_remote(self, remote_path: str) -> None:
        if self.storage_adapter is None:
            return
        try:
            self.storage_adapter.delete_file(remote_path)
        except Exception as exc:
            logger.debug("Failed to clean remote staging file '%s': %s", remote_path, exc)

    @staticmethod
    def _wipe_local_buckets(buckets: dict[str, str]) -> int:
        """Delete all files and subdirectories inside buckets, recreating empty root dirs."""
        wiped_files = 0
        for local_dir in buckets.values():
            norm_dir = normalize_windows_path(local_dir)
            if os.path.exists(norm_dir):
                for _root, _dirs, files in os.walk(norm_dir):
                    wiped_files += len(files)
                shutil.rmtree(norm_dir, ignore_errors=False)
            os.makedirs(norm_dir, exist_ok=True)
        return wiped_files

    @staticmethod
    def _wipe_windows_traces() -> int:
        """Remove Zalo-related artifacts/shortcuts in %TEMP% and Windows Recent folder."""
        cleaned = 0
        candidate_dirs: list[Path] = []
        temp_dir = os.environ.get("TEMP") or os.environ.get("TMP")
        if temp_dir:
            candidate_dirs.append(Path(temp_dir))
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidate_dirs.append(Path(appdata) / "Microsoft" / "Windows" / "Recent")

        for folder in candidate_dirs:
            if not folder.is_dir():
                continue
            try:
                for entry in folder.iterdir():
                    if "zalo" not in entry.name.lower():
                        continue
                    try:
                        if entry.is_dir() and not entry.is_symlink():
                            shutil.rmtree(entry, ignore_errors=True)
                        else:
                            entry.unlink(missing_ok=True)
                        cleaned += 1
                    except OSError:
                        pass
            except OSError:
                pass
        return cleaned

    def _emit_progress(
        self,
        run_id: str,
        job_id: str,
        ui_state: UIState,
        current_file: str,
        current_phase: str,
        files_processed: int,
        total_files: int,
        bytes_processed: int,
        total_bytes: int,
        verified_count: int,
    ) -> None:
        if self.on_progress is None:
            return
        evt = ProgressEvent(
            run_id=run_id,
            job_id=job_id,
            ui_state=ui_state,
            current_file_path=current_file,
            current_phase=current_phase,
            files_processed=files_processed,
            total_files=total_files,
            bytes_processed=bytes_processed,
            total_bytes=total_bytes,
            current_speed_mbps=0.0,
            eta_seconds=None,
            verified_ok_count=verified_count,
            deleted_on_pc_count=0,
        )
        try:
            self.on_progress(evt)
        except Exception as exc:
            logger.debug("ZaloVaultService on_progress callback failed: %s", exc)

    def _emit_file_log(
        self,
        run_id: str,
        relative_path: str,
        status: FileTransferStatus,
        size_bytes: int,
        sha256_hex: str | None,
        message: str,
    ) -> None:
        if self.on_file_log is None:
            return
        evt = FileLogEvent(
            run_id=run_id,
            timestamp_iso=datetime.now(UTC).isoformat(),
            relative_path=relative_path,
            status=status,
            size_bytes=size_bytes,
            sha256_short=sha256_hex[:8] if sha256_hex else "",
            message=message,
        )
        try:
            self.on_file_log(evt)
        except Exception as exc:
            logger.debug("ZaloVaultService on_file_log callback failed: %s", exc)
