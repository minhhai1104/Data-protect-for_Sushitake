"""Tests for DATA PROTECT v3.0 Zalo Workspace UI, MultiVaultWorkerThread & Tailscale Watchdog."""

from __future__ import annotations

import contextlib
import hashlib
import queue
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO
from unittest.mock import patch

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.app_auth_guard import AppAuthGuard
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.system.windows_startup import WindowsStartupManager
from src.domain.enums import AntiSyncShieldStatus, JobLockStatus, ProtocolType
from src.domain.models import (
    ConnectionTestResult,
    MultiVaultJobReport,
    NasProfile,
    ProtectedVaultJob,
    RemoteFileStat,
    TailscaleStatus,
    ZaloVaultConfig,
    ZaloVaultStatus,
)
from src.domain.protocols import StorageAdapter
from src.services.multi_vault_service import MultiVaultService
from src.ui.views.main_window import MainWindow
from src.ui.views.test_connection_dialog import TestConnectionDialog as ConnectionDiagDialog
from src.ui.workers.multi_vault_worker import MultiVaultWorkerThread, VaultSnapshotEvent


class _MockStorageAdapter(StorageAdapter):
    """Deterministic in-memory StorageAdapter for UI worker and dialog tests."""

    def __init__(self, conn_result: ConnectionTestResult | None = None) -> None:
        self.files: dict[str, bytes] = {}
        self.connected = False
        self.disconnected = False
        self._conn_result = conn_result or ConnectionTestResult(
            ok=True,
            protocol=ProtocolType.SMB,
            latency_ms=2.4,
            write_permission_ok=True,
            free_space_bytes=512 * 1024 * 1024 * 1024,
            message="Mock connection OK",
        )

    @staticmethod
    def _norm(path: str) -> str:
        return "/" + path.replace("\\", "/").strip("/")

    def connect(self) -> None:
        self.connected = True

    def disconnect(self) -> None:
        self.connected = False
        self.disconnected = True

    def test_connection(self) -> ConnectionTestResult:
        return self._conn_result

    def stat_file(self, remote_path: str) -> RemoteFileStat:
        norm = self._norm(remote_path)
        if norm in self.files:
            return RemoteFileStat(
                remote_path=norm,
                exists=True,
                size_bytes=len(self.files[norm]),
                mtime_epoch=1700000000.0,
            )
        return RemoteFileStat(remote_path=norm, exists=False)

    def list_dir(self, remote_dir: str) -> list[RemoteFileStat]:
        return []

    def mkdirs(self, remote_dir: str) -> None:
        pass

    def upload_stream(
        self,
        stream: BinaryIO,
        remote_staging_path: str,
        expected_size: int,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_sent: Any = None,
    ) -> str:
        norm = self._norm(remote_staging_path)
        hasher = hashlib.sha256()
        buf = bytearray()
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            buf.extend(chunk)
            if on_chunk_sent:
                on_chunk_sent(len(chunk))
        self.files[norm] = bytes(buf)
        return hasher.hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        src = self._norm(remote_staging_path)
        dst = self._norm(remote_final_path)
        self.files[dst] = self.files.pop(src)

    def compute_remote_sha256(
        self,
        remote_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_read: Any = None,
    ) -> str:
        norm = self._norm(remote_path)
        data = self.files[norm]
        if on_chunk_read:
            on_chunk_read(len(data))
        return hashlib.sha256(data).hexdigest()

    def download_stream(
        self,
        remote_path: str,
        local_staging_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_received: Any = None,
    ) -> str:
        norm = self._norm(remote_path)
        data = self.files[norm]
        Path(local_staging_path).parent.mkdir(parents=True, exist_ok=True)
        Path(local_staging_path).write_bytes(data)
        if on_chunk_received:
            on_chunk_received(len(data))
        return hashlib.sha256(data).hexdigest()

    def delete_file(self, remote_path: str) -> None:
        self.files.pop(self._norm(remote_path), None)


def _drain_queue(q: queue.Queue[Any]) -> list[Any]:
    items: list[Any] = []
    while not q.empty():
        items.append(q.get_nowait())
    return items


def _teardown_main_window(app: MainWindow) -> None:
    import gc

    app._is_closing = True
    for attr in ("active_multi_vault_worker", "active_inspect_worker"):
        worker = getattr(app, attr, None)
        if worker is not None and worker.is_alive():
            with contextlib.suppress(Exception):
                worker.cancel()
                worker.join(timeout=2.0)
    for task in list(getattr(app, "_active_async_tasks", ())):
        if task.is_alive():
            with contextlib.suppress(Exception):
                task.join(timeout=2.0)
    with contextlib.suppress(Exception):
        app._stop_telegram_listener()
    with contextlib.suppress(Exception):
        app.system_tray.stop()
    for aid in app.tk.splitlist(app.tk.call("after", "info")):
        with contextlib.suppress(Exception):
            app.tk.call("after", "cancel", aid)
    app.destroy()
    gc.collect()


def test_zalo_worker_sync_paths_skip_browser_cache_and_nas_roundtrip(tmp_path: Path) -> None:
    z_data = tmp_path / "ZaloData"
    z_pc = tmp_path / "ZaloPC"
    z_recv = tmp_path / "ZaloReceived"
    for d in (z_data, z_pc, z_recv):
        d.mkdir()
    (z_data / "chat.db").write_bytes(b"encrypted_zalo_chat_records")
    (z_recv / "contract.pdf").write_bytes(b"%PDF-1.4 sample")
    (z_pc / "Cache").mkdir()
    (z_pc / "Cache" / "junk_cache.bin").write_bytes(b"CACHE_SKIP_ME" * 50)
    (z_pc / "GPUCache").mkdir()
    (z_pc / "GPUCache" / "shader.bin").write_bytes(b"GPU_SKIP_ME" * 50)

    vault_file = tmp_path / "zalo_sys32cache.dat"
    adapter = _MockStorageAdapter()
    profile = NasProfile(
        profile_id="prof_zalo",
        name="Synology Tailscale",
        protocol=ProtocolType.SMB,
        host="100.84.12.9",
        port=445,
        username="zalo_user",
        credential_key="cred_z",
        share_or_root="BackupShare",
    )
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )

    svc = MultiVaultService(
        config_path=tmp_path / "sys_jobs.dat",
        storage_adapter=adapter,
        nas_profile=profile,
        credential_store=store,
        device_id="pc_viet_tri",
    )

    # Sync custom Zalo paths + skip_browser_cache=True into job_zalo_default
    z_cfg = ZaloVaultConfig(
        nas_profile_id="prof_zalo",
        zalo_data_dir=str(z_data),
        zalo_pc_dir=str(z_pc),
        zalo_received_dir=str(z_recv),
        skip_browser_cache=True,
        anti_sync_shield_enabled=True,
    )
    updated_z = svc.sync_zalo_paths_from_config(z_cfg)
    svc.save_job(
        ProtectedVaultJob(
            job_id=updated_z.job_id,
            name=updated_z.name,
            source_paths=updated_z.source_paths,
            vault_file_path=str(vault_file),
            associated_processes=updated_z.associated_processes,
            wipe_source_after_lock=True,
            keep_empty_skeleton=True,
            enable_anti_sync_shield=True,
            sync_to_nas=True,
            icon_type="zalo",
        )
    )

    with (
        patch("src.services.multi_vault_service.terminate_zalo_processes"),
        patch("src.services.multi_vault_service.launch_zalo_app") as mock_launch,
        patch("src.services.multi_vault_service.enable_anti_sync_shield") as mock_arm,
        patch("src.services.multi_vault_service.disable_anti_sync_shield") as mock_disarm,
    ):
        # 1. LOCK_ZALO via MultiVaultWorkerThread with NAS sync
        q1: queue.Queue[Any] = queue.Queue()
        w1 = MultiVaultWorkerThread(
            event_queue=q1,
            service=svc,
            action="LOCK_ZALO",
            sync_to_nas=True,
        )
        w1.start()
        w1.join(timeout=15.0)
        rep1 = [e for e in _drain_queue(q1) if isinstance(e, MultiVaultJobReport)][0]
        assert rep1.operation == "LOCK_ZALO"
        assert rep1.success is True
        assert rep1.total_files == 2  # Cache & GPUCache skipped!
        assert vault_file.is_file()
        assert "/EncryptedVaults/pc_viet_tri/zalo_sys32cache.dat" in adapter.files
        assert not (z_data / "chat.db").exists()
        assert not (z_pc / "Cache" / "junk_cache.bin").exists()
        mock_arm.assert_not_called()
        mock_disarm.assert_called_once()

        # 2. Delete local vault and UNLOCK_ZALO -> auto-pulls from NAS, restores only essential files
        vault_file.unlink()
        q2: queue.Queue[Any] = queue.Queue()
        w2 = MultiVaultWorkerThread(
            event_queue=q2,
            service=svc,
            action="UNLOCK_ZALO",
            relaunch_app=True,
        )
        w2.start()
        w2.join(timeout=15.0)
        rep2 = [e for e in _drain_queue(q2) if isinstance(e, MultiVaultJobReport)][0]
        assert rep2.operation == "UNLOCK_ZALO"
        assert rep2.success is True
        assert (z_data / "chat.db").read_bytes() == b"encrypted_zalo_chat_records"
        assert (z_recv / "contract.pdf").read_bytes() == b"%PDF-1.4 sample"
        # Ignored caches were NOT packed/restored
        assert not (z_pc / "Cache" / "junk_cache.bin").exists()
        assert mock_disarm.call_count >= 2
        mock_launch.assert_called_once()

    # 3. Verify skip_browser_cache=False packs cache files when toggled off
    z_cfg_no_skip = ZaloVaultConfig(
        nas_profile_id="prof_zalo",
        zalo_data_dir=str(z_data),
        zalo_pc_dir=str(z_pc),
        zalo_received_dir=str(z_recv),
        skip_browser_cache=False,
        anti_sync_shield_enabled=False,
    )
    (z_pc / "Cache").mkdir(exist_ok=True)
    (z_pc / "Cache" / "keep_me.bin").write_bytes(b"KEEP_CACHE")
    svc.sync_zalo_paths_from_config(z_cfg_no_skip)
    with patch("src.services.multi_vault_service.terminate_zalo_processes"):
        ok_no_skip, _ = svc.lock_zalo(sync_to_nas_override=False)
        assert ok_no_skip is True
        assert svc.get_job("job_zalo_default").file_count == 3  # type: ignore[union-attr]


def test_main_window_zalo_vault_view_v3_watchdog_and_test_connection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = SqliteDatabase(tmp_path / "ui_v3_zalo.db")
    catalog = SqliteCatalogRepository(db)
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    mv_service = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    auth_guard = AppAuthGuard(config_path=tmp_path / "sys_state.dat")
    startup_mgr = WindowsStartupManager(
        app_name="DataProtectTest",
        production_exe_path=tmp_path / "DataProtect.exe",
    )

    z_data = tmp_path / "ZaloData"
    z_pc = tmp_path / "ZaloPC"
    z_recv = tmp_path / "ZaloReceived"
    for d in (z_data, z_pc, z_recv):
        d.mkdir()
    z_cfg = ZaloVaultConfig(
        nas_profile_id="prof_test",
        zalo_data_dir=str(z_data),
        zalo_pc_dir=str(z_pc),
        zalo_received_dir=str(z_recv),
        auto_wipe_on_tailscale_drop=True,
    )
    catalog.save_zalo_vault_config(z_cfg)
    prof = NasProfile(
        profile_id="prof_test",
        name="Synology Home",
        protocol=ProtocolType.SMB,
        host="100.84.12.9",
        port=445,
        username="admin",
        credential_key="cred_test",
        share_or_root="BackupShare",
    )
    catalog.save_profile(prof)

    app = MainWindow(
        catalog_repo=catalog,
        credential_store=store,
        multi_vault_service=mv_service,
        auth_guard=auth_guard,
        startup_manager=startup_mgr,
    )
    app.withdraw()

    try:
        app.switch_tab("zalo_vault")
        zv = app.zalo_vault_view
        assert zv.title_lbl.cget("text") == "Không Gian Zalo"

        # 1. Apply VaultSnapshotEvent (Unlocked with local data + Running Tailscale)
        z_job = mv_service.get_job("job_zalo_default")
        assert z_job is not None
        status_active = ZaloVaultStatus(
            zalo_running=True,
            zalo_exe_path=r"C:\Zalo\Zalo.exe",
            local_file_count=120,
            local_total_bytes=12 * 1024 * 1024,
            is_local_clean=False,
            tailscale=TailscaleStatus(
                installed=True,
                backend_state="Running",
                is_connected=True,
                self_ip="100.84.12.9",
                message="Connected",
            ),
            last_verified_backup_at=datetime(2026, 11, 18, 8, 30, tzinfo=UTC),
            shield_status=AntiSyncShieldStatus.ENABLED,
        )
        unlocked_job = ProtectedVaultJob(
            job_id=z_job.job_id,
            name=z_job.name,
            source_paths=z_job.source_paths,
            vault_file_path=str(tmp_path / "sys32cache.dat"),
            status=JobLockStatus.UNLOCKED,
            file_count=120,
            total_bytes=12 * 1024 * 1024,
            icon_type="zalo",
        )
        app._handle_single_event(
            VaultSnapshotEvent(
                jobs=[unlocked_job],
                zalo_status=status_active,
                disk_free_bytes=250 * 1024 * 1024 * 1024,
                vault_sizes={"job_zalo_default": 0},
                partition_stats={
                    "zalo_data": (True, 80, 8 * 1024 * 1024),
                    "zalo_pc": (True, 10, 1024 * 1024),
                    "zalo_received": (True, 30, 3 * 1024 * 1024),
                },
            )
        )
        assert zv.proc_val_lbl.cget("text") == "Đang mở"
        assert zv.shield_val_lbl.cget("text") == "Đang bật"
        assert zv.hero_action_btn.cget("text") == "Khóa & Làm Trắng Zalo"

        # Collapsible 3-partition drawer opens & shows partition counts
        assert zv._drawer_expanded is False
        zv._toggle_drawer()
        assert zv._drawer_expanded is True
        assert zv.drawer_body.winfo_manager() == "pack"
        assert "80 tệp" in zv._partition_rows["zalo_data"]["status"].cget("text")

        # 2. Apply LOCKED state snapshot
        locked_job = ProtectedVaultJob(
            job_id=z_job.job_id,
            name=z_job.name,
            source_paths=z_job.source_paths,
            vault_file_path=str(tmp_path / "sys32cache.dat"),
            status=JobLockStatus.LOCKED,
            file_count=120,
            total_bytes=6 * 1024 * 1024,
            icon_type="zalo",
        )
        zv.apply_snapshot(
            zalo_job=locked_job,
            zalo_status=ZaloVaultStatus(
                zalo_running=False,
                zalo_exe_path=None,
                local_file_count=0,
                local_total_bytes=0,
                is_local_clean=True,
                tailscale=status_active.tailscale,
                last_verified_backup_at=None,
                shield_status=AntiSyncShieldStatus.ENABLED,
            ),
            vault_size=6 * 1024 * 1024,
        )
        assert zv.hero_title_lbl.cget("text") == "Zalo Đã Khóa Két & Làm Trắng 100%"
        assert zv.hero_action_btn.cget("text") == "Khôi Phục & Mở Zalo"
        assert zv.proc_val_lbl.cget("text") == "Đã đóng an toàn"

        # 3. Custom vault path change & NAS sync checkbox persist in MultiVaultService
        custom_target = str(tmp_path / "custom_zalo_vault.dat")
        with patch("tkinter.filedialog.asksaveasfilename", return_value=custom_target):
            zv._browse_zalo_vault_path()
        assert zv.zalo_vault_path_var.get() == custom_target
        assert mv_service.get_job("job_zalo_default").vault_file_path == custom_target  # type: ignore[union-attr]

        zv.sync_to_nas_var.set(True)
        zv._on_nas_sync_toggled()
        assert mv_service.get_job("job_zalo_default").sync_to_nas is True  # type: ignore[union-attr]

        # 4. Tailscale Watchdog: Running -> Stopped while local Zalo NOT clean triggers LOCK_ZALO
        watchdog_calls: list[tuple[str, bool]] = []
        monkeypatch.setattr(
            app,
            "start_multi_vault_operation",
            lambda action, *args, **kwargs: watchdog_calls.append(
                (action, bool(kwargs.get("sync_to_nas", False)))
            ),
        )
        app._evaluate_tailscale_watchdog(status_active)
        assert watchdog_calls == []

        status_dropped = ZaloVaultStatus(
            zalo_running=True,
            zalo_exe_path=None,
            local_file_count=45,
            local_total_bytes=20480,
            is_local_clean=False,
            tailscale=TailscaleStatus(
                installed=True,
                backend_state="Stopped",
                is_connected=False,
                self_ip=None,
                message="Disconnected",
            ),
            last_verified_backup_at=None,
        )
        app._evaluate_tailscale_watchdog(status_dropped)
        assert watchdog_calls == [("LOCK_ZALO", False)]

        # 5. TestConnectionDialog updates NasProfilesView & logs via mock StorageAdapter
        mock_adapter = _MockStorageAdapter(
            ConnectionTestResult(
                ok=True,
                protocol=ProtocolType.SMB,
                latency_ms=3.2,
                write_permission_ok=True,
                free_space_bytes=2 * 1024 * 1024 * 1024 * 1024,
                message="Connected",
            )
        )
        captured: list[ConnectionTestResult] = []
        dlg = ConnectionDiagDialog(
            parent=app,
            profile=prof,
            credential_store=store,
            on_result=lambda res: (
                captured.append(res),
                app.connections_view.nas_view.update_probe_status(res),
                app._on_nas_test_result(prof, res),
            ),
            storage_adapter_factory=lambda *args: mock_adapter,
        )
        dlg.withdraw()
        for _ in range(40):
            app.update()
            if captured:
                break
            time.sleep(0.02)
        dlg.destroy()

        assert len(captured) == 1 and captured[0].ok is True
        badge_text = app.connections_view.nas_view.status_badge.cget("text")
        assert "Online" in badge_text and "3.2 ms" in badge_text
    finally:
        _teardown_main_window(app)
