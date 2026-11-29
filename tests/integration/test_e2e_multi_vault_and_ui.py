"""E2E Integration tests for DATA PROTECT v3.0 MainWindow + MultiVaultService workflow."""

from __future__ import annotations

import contextlib
import gc
import importlib
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.app_auth_guard import AppAuthGuard
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.security.multi_vault_adapter import DPV2_MAGIC
from src.adapters.system.windows_startup import WindowsStartupManager
from src.domain.enums import JobLockStatus
from src.domain.models import FilterRule, ProtectedVaultJob
from src.services.filter_engine import FilterEngine
from src.services.multi_vault_service import MultiVaultService
from src.ui.views.job_editor_dialog import JobEditorDialog
from src.ui.views.main_window import MainWindow


def _teardown_main_window(app: MainWindow) -> None:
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


def _pump_until_idle(app: MainWindow, timeout_sec: float = 12.0) -> None:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        app.update()
        worker_busy = bool(
            app.active_multi_vault_worker and app.active_multi_vault_worker.is_alive()
        )
        if not worker_busy and app.event_queue.empty():
            app.update()
            return
        time.sleep(0.02)
    raise TimeoutError("Timed out waiting for MainWindow background worker to finish")


@pytest.mark.integration
def test_e2e_multi_vault_create_lock_filter_unlock_and_no_shutdown_dialog(
    tmp_path: Path,
) -> None:
    # 1. Confirm Auto-Shutdown 60s dialog and post-backup shutdown UX are gone in v3.0
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("src.ui.views.shutdown_dialog")

    db = SqliteDatabase(tmp_path / "e2e_mv.db")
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

    # Prepare multi-folder sources + junk files to verify filtering
    folder_a = tmp_path / "tai_chinh_a"
    folder_b = tmp_path / "tai_chinh_b"
    folder_c = tmp_path / "du_an_c"
    for d in (folder_a, folder_b, folder_c):
        d.mkdir(parents=True)

    (folder_a / "báo_cáo_quý.txt").write_text("Doanh thu quý IV tăng trưởng 25%", encoding="utf-8")
    (folder_a / "nhap.tmp").write_text("temp draft excluded", encoding="utf-8")
    (folder_a / "Thumbs.db").write_bytes(b"windows thumb cache")
    sub_deep = folder_a / "sơ_đồ_cây" / "nhánh_con"
    sub_deep.mkdir(parents=True)
    (sub_deep / "hợp_đồng.txt").write_text("Điều khoản bảo mật tuyệt đối", encoding="utf-8")
    (sub_deep / "desktop.ini").write_text("[.ShellClassInfo]", encoding="utf-8")
    (folder_b / "chứng_từ.json").write_text('{"id": 2026, "hợp_lệ": true}', encoding="utf-8")
    (folder_c / "spec.md").write_text("# Kiến trúc DATA PROTECT v3.0", encoding="utf-8")

    # Verify FilterEngine smart filtering
    fe = FilterEngine()
    rule = FilterRule(exclude_patterns=("*.tmp", "Thumbs.db"))
    assert fe.should_backup_file(folder_a / "báo_cáo_quý.txt", 30, 0.0, rule)[0] is True
    assert fe.should_backup_file(folder_a / "nhap.tmp", 19, 0.0, rule)[0] is False

    vault_1 = tmp_path / "vault_tai_chinh.dat"
    vault_2 = tmp_path / "vault_du_an.dat"

    app = MainWindow(
        catalog_repo=catalog,
        credential_store=store,
        multi_vault_service=mv_service,
        auth_guard=auth_guard,
        startup_manager=startup_mgr,
    )
    app.withdraw()

    try:
        assert not hasattr(app, "shutdown_dialog")
        app.switch_tab("data_protect")
        dp_view = app.data_protect_view

        # 2. Create multi-folder Job 1 via JobEditorDialog (verify 3 options visible & skeleton=False)
        dlg = JobEditorDialog(
            app,
            on_save=dp_view._on_save_new_job,
            multi_vault_service=mv_service,
        )
        dlg.withdraw()
        assert dlg.wipe_chk.winfo_manager() == "pack"
        assert dlg.skeleton_chk.winfo_manager() == "pack"
        assert dlg.nas_chk.winfo_manager() == "pack"
        assert dlg.wipe_var.get() is True
        assert dlg.skeleton_var.get() is False
        dlg.name_var.set("Hồ Sơ Tài Chính")
        dlg.source_paths_list = [str(folder_a), str(folder_b)]
        dlg.vault_path_var.set(str(vault_1))
        dlg._handle_save()

        # Create Job 2 cleanly
        job_2 = ProtectedVaultJob(
            job_id="job_proj_c",
            name="Tài Liệu Dự Án",
            source_paths=(str(folder_c),),
            vault_file_path=str(vault_2),
            is_selected=True,
        )
        dp_view._on_save_new_job(job_2)
        dp_view.refresh_jobs_list()

        custom_jobs = [j for j in mv_service.list_jobs() if j.job_id != "job_zalo_default"]
        assert len(custom_jobs) == 2
        job_1 = next(j for j in custom_jobs if j.name == "Hồ Sơ Tài Chính")
        assert len(job_1.source_paths) == 2
        assert dp_view.smart_action_btn.cget("text") == "Khóa Tất Cả"

        # 3. Lock all Data Protect jobs via UI primary button (exclude_zalo=True)
        with patch("src.ui.views.main_window.SystemNotifier.send_windows_toast"):
            dp_view._handle_smart_primary_action()
            _pump_until_idle(app)

        assert vault_1.is_file() and vault_1.read_bytes()[:4] == DPV2_MAGIC
        assert vault_2.is_file() and vault_2.read_bytes()[:4] == DPV2_MAGIC
        # Entire folder tree AND root folders disappear completely when keep_empty_skeleton=False!
        assert not folder_a.exists()
        assert not folder_b.exists()
        assert not folder_c.exists()

        # Re-inspecting status confirms LOCKED (never false PARTIAL)
        assert mv_service.inspect_job_status(job_1.job_id).status == JobLockStatus.LOCKED
        assert mv_service.inspect_job_status("job_proj_c").status == JobLockStatus.LOCKED

        # Direct 1-click edit button on job row opens JobEditorDialog reliably
        dp_view._row_widgets[job_1.job_id]["edit_btn"].invoke()
        edit_dlg = dp_view._active_editor_dialog
        assert edit_dlg is not None and edit_dlg.winfo_exists()
        assert edit_dlg.name_var.get() == "Hồ Sơ Tài Chính"
        edit_dlg.destroy()

        # Zalo default job: even if 0-byte Chromium LOCK & desktop.ini noise exist when vault exists,
        # inspect_job_status marks LOCKED and ZaloVaultView shows 'Khôi Phục & Mở Zalo'
        z_job = mv_service.get_job("job_zalo_default")
        assert z_job is not None and z_job.status == JobLockStatus.UNLOCKED
        z_src_0 = Path(z_job.source_paths[0])
        (z_src_0 / "Session Storage").mkdir(parents=True, exist_ok=True)
        (z_src_0 / "Session Storage" / "LOCK").write_bytes(b"")
        (z_src_0 / "desktop.ini").write_text("[.ShellClassInfo]", encoding="utf-8")
        Path(z_job.vault_file_path).parent.mkdir(parents=True, exist_ok=True)
        Path(z_job.vault_file_path).write_bytes(b"V" * 128)
        z_inspected = mv_service.inspect_job_status("job_zalo_default")
        assert z_inspected.status == JobLockStatus.LOCKED
        app.zalo_vault_view.apply_snapshot(zalo_job=z_inspected, zalo_status=None, vault_size=128)
        assert app.zalo_vault_view.hero_action_btn.cget("text") == "Khôi Phục & Mở Zalo"
        Path(z_job.vault_file_path).unlink()
        mv_service.inspect_job_status("job_zalo_default")

        # Refresh snapshot so DataProtectView rows reflect LOCKED state
        app._handle_single_event(
            __import__(
                "src.ui.workers.multi_vault_worker", fromlist=["VaultSnapshotEvent"]
            ).VaultSnapshotEvent(
                jobs=mv_service.list_jobs(),
                zalo_status=None,
                disk_free_bytes=100 * 1024**3,
                vault_sizes={job_1.job_id: vault_1.stat().st_size, "job_proj_c": vault_2.stat().st_size},
            )
        )
        assert dp_view.smart_action_btn.cget("text") == "Khôi Phục Tất Cả"
        assert dp_view._row_widgets[job_1.job_id]["action_btn"].cget("text") == "Khôi phục"
        assert dp_view._row_widgets["job_proj_c"]["action_btn"].cget("text") == "Khôi phục"

        # Simulate PANIC_LOCK delta protection when new file appears while vault_2 already locked
        folder_c.mkdir(parents=True, exist_ok=True)
        (folder_c / "phat_sinh_moi.txt").write_text("Bổ sung khẩn cấp", encoding="utf-8")
        assert mv_service.inspect_job_status("job_proj_c").status == JobLockStatus.PARTIAL
        panic_rep = mv_service.panic_emergency_lock_all(sync_to_nas=False)
        assert panic_rep.job_results["job_proj_c"] is True
        assert not folder_c.exists()
        assert mv_service.inspect_job_status("job_proj_c").status == JobLockStatus.LOCKED

        # 4. Unlock all Data Protect jobs via UI primary button (restores both main + delta!)
        with patch("src.ui.views.main_window.SystemNotifier.send_windows_toast"):
            dp_view._handle_smart_primary_action()
            _pump_until_idle(app)

        assert not vault_1.exists()
        assert not vault_2.exists()
        assert (folder_a / "báo_cáo_quý.txt").read_text(encoding="utf-8") == "Doanh thu quý IV tăng trưởng 25%"
        assert (folder_a / "sơ_đồ_cây" / "nhánh_con" / "hợp_đồng.txt").read_text(encoding="utf-8") == "Điều khoản bảo mật tuyệt đối"
        assert (folder_b / "chứng_từ.json").read_text(encoding="utf-8") == '{"id": 2026, "hợp_lệ": true}'
        assert (folder_c / "spec.md").read_text(encoding="utf-8") == "# Kiến trúc DATA PROTECT v3.0"
        assert (folder_c / "phat_sinh_moi.txt").read_text(encoding="utf-8") == "Bổ sung khẩn cấp"
        # Excluded junk files (*.tmp, Thumbs.db, desktop.ini) were wiped on lock and never packed
        assert not (folder_a / "nhap.tmp").exists()
        assert not (folder_a / "Thumbs.db").exists()
        assert not (folder_a / "sơ_đồ_cây" / "nhánh_con" / "desktop.ini").exists()

        app._handle_single_event(
            __import__(
                "src.ui.workers.multi_vault_worker", fromlist=["VaultSnapshotEvent"]
            ).VaultSnapshotEvent(
                jobs=mv_service.list_jobs(),
                zalo_status=None,
                disk_free_bytes=100 * 1024**3,
            )
        )
        assert dp_view.smart_action_btn.cget("text") == "Khóa Tất Cả"
        assert dp_view._row_widgets[job_1.job_id]["action_btn"].cget("text") == "Khóa ngay"
    finally:
        _teardown_main_window(app)
