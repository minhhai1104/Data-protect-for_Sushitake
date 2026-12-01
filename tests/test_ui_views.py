"""Integration tests for DATA PROTECT v3.0 UI Views, MainWindow, and SystemTrayManager."""

from __future__ import annotations

import contextlib
import importlib
from pathlib import Path
from typing import Any

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.app_auth_guard import AppAuthGuard
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.system.windows_startup import WindowsStartupManager
from src.domain.enums import AppAuthMode, JobLockStatus, UIState
from src.domain.models import ProgressEvent, ProtectedVaultJob
from src.services.multi_vault_service import MultiVaultService
from src.ui.tray.system_tray import SystemTrayManager
from src.ui.views.main_window import MainWindow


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


@pytest.fixture
def isolated_ui_deps(tmp_path: Path) -> dict[str, Any]:
    db = SqliteDatabase(tmp_path / "test_ui_v3.db")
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
    return {
        "db": db,
        "catalog": catalog,
        "store": store,
        "mv_service": mv_service,
        "auth_guard": auth_guard,
        "startup_mgr": startup_mgr,
    }


def test_system_tray_image_generation_and_stealth_vs_unlocked_menus() -> None:
    called: list[str] = []
    tray = SystemTrayManager(
        on_open_dashboard=lambda: called.append("open"),
        on_lock_all=lambda: called.append("lock_all"),
        on_panic_wipe=lambda: called.append("panic"),
        on_lock_screen=lambda: called.append("lock_screen"),
        on_exit=lambda: called.append("exit"),
        initial_auth_mode=AppAuthMode.LOCKED,
    )

    # 1. Tray icon generation across all states
    for status in ("IDLE", "RUNNING", "WARNING", "ERROR"):
        img = tray._create_tray_image(status)
        assert img.size == (64, 64)
        assert img.mode == "RGBA"

    # 2. Stealth mode (LOCKED / DECOY_ANTIVIRUS): Antivirus-camouflaged 'Chạy Protect' enabled, no vault/Zalo leaks
    for stealth_mode in (AppAuthMode.LOCKED, AppAuthMode.DECOY_ANTIVIRUS):
        tray.set_auth_mode(stealth_mode)
        stealth_menu = tray.build_menu()
        labels = [m.text for m in stealth_menu.items if m.text]
        assert any("Trình Bảo Vệ Hệ Thống" in lbl for lbl in labels)
        assert "Chạy Protect" in labels
        assert not any("Khóa Tất Cả" in lbl or "Protect Khẩn Cấp" in lbl or "Zalo" in lbl for lbl in labels)

        # Stealth tooltip suppresses vault/zalo keywords
        tray.update_status("RUNNING", tooltip="Zalo vault đang khóa")
        assert "zalo" not in tray._tooltip.lower()
        assert "vault" not in tray._tooltip.lower()

        # lock_all remains blocked in stealth mode, while 1-click 'Chạy Protect' (panic) is allowed
        tray._handle_lock_all(None, None)  # type: ignore[arg-type]
        assert called == []
        tray._handle_panic_wipe(None, None)  # type: ignore[arg-type]
        assert called == ["panic"]
        called.clear()

    # 3. Unlocked mode (AUTHENTICATED_REAL): full controls enabled
    tray.set_auth_mode(AppAuthMode.AUTHENTICATED_REAL)
    unlocked_menu = tray.build_menu()
    unlocked_labels = [m.text for m in unlocked_menu.items if m.text]
    assert any("Khóa Tất Cả Dữ Liệu" in lbl for lbl in unlocked_labels)
    assert any("Protect Khẩn Cấp" in lbl for lbl in unlocked_labels)
    assert any("Khóa Màn Hình" in lbl for lbl in unlocked_labels)

    tray._handle_open_dashboard(None, None)  # type: ignore[arg-type]
    tray._handle_lock_all(None, None)  # type: ignore[arg-type]
    tray._handle_panic_wipe(None, None)  # type: ignore[arg-type]
    tray._handle_lock_screen(None, None)  # type: ignore[arg-type]
    assert called == ["open", "lock_all", "panic", "lock_screen"]


def test_main_window_v3_four_workspaces_and_no_legacy_shutdown_dialog(
    tmp_path: Path, isolated_ui_deps: dict[str, Any]
) -> None:
    # Verify ShutdownCountdownDialog module is permanently removed in v3.0
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("src.ui.views.shutdown_dialog")

    app = MainWindow(
        catalog_repo=isolated_ui_deps["catalog"],
        credential_store=isolated_ui_deps["store"],
        multi_vault_service=isolated_ui_deps["mv_service"],
        auth_guard=isolated_ui_deps["auth_guard"],
        startup_manager=isolated_ui_deps["startup_mgr"],
    )
    app.withdraw()

    try:
        # 1. Verify v3.0 4 primary workspaces + no legacy v1 tabs
        for tab_id in ("data_protect", "zalo_vault", "connections", "settings"):
            assert tab_id in app.tab_views
            assert tab_id in app.nav_buttons
        for removed_tab in ("dashboard", "editor", "dry_run", "nas_profiles"):
            assert removed_tab not in app.tab_views

        # 2. Switch across all 4 workspaces cleanly
        for tab_id in ("data_protect", "zalo_vault", "connections", "settings"):
            app.switch_tab(tab_id)
            assert app.tab_views[tab_id].winfo_manager() == "pack"
            assert app.nav_buttons[tab_id]._is_active is True

        # 3. DataProtectView empty & populated contextual states (UNLOCKED, PARTIAL, LOCKED)
        app.switch_tab("data_protect")
        app.data_protect_view.refresh_jobs_list(jobs=[], vault_sizes={})
        assert app.data_protect_view.summary_badge.cget("text") == "Chưa có mục"
        assert app.data_protect_view.smart_action_btn.cget("state") == "disabled"

        j_unlocked = ProtectedVaultJob(
            job_id="j1",
            name="Hồ Sơ Thuế",
            source_paths=(str(tmp_path / "tax"),),
            vault_file_path=str(tmp_path / "tax.dat"),
            status=JobLockStatus.UNLOCKED,
            file_count=3,
            total_bytes=4096,
        )
        j_partial = ProtectedVaultJob(
            job_id="j2",
            name="Hợp Đồng",
            source_paths=(str(tmp_path / "contracts"),),
            vault_file_path=str(tmp_path / "contracts.dat"),
            status=JobLockStatus.PARTIAL,
            file_count=1,
            total_bytes=1024,
        )
        j_locked = ProtectedVaultJob(
            job_id="j3",
            name="Mã Nguồn",
            source_paths=(str(tmp_path / "src"),),
            vault_file_path=str(tmp_path / "src.dat"),
            status=JobLockStatus.LOCKED,
            file_count=10,
            total_bytes=8192,
        )

        app.data_protect_view.refresh_jobs_list(
            jobs=[j_unlocked, j_partial, j_locked],
            vault_sizes={"j3": 5000},
        )
        assert (
            app.data_protect_view._row_widgets["j1"]["action_btn"].cget("text")
            == "Khóa ngay"
        )
        assert (
            app.data_protect_view._row_widgets["j2"]["action_btn"].cget("text")
            == "Khôi phục từ két"
        )
        assert (
            app.data_protect_view._row_widgets["j3"]["action_btn"].cget("text")
            == "Khôi phục"
        )
        assert app.data_protect_view.smart_action_btn.cget("text") == "Khóa Tất Cả"

        # When all custom jobs are LOCKED, primary header button switches to 'Khôi Phục Tất Cả'
        j1_locked = ProtectedVaultJob(
            job_id="j1",
            name="Hồ Sơ Thuế",
            source_paths=(str(tmp_path / "tax"),),
            vault_file_path=str(tmp_path / "tax.dat"),
            status=JobLockStatus.LOCKED,
            file_count=3,
            total_bytes=2048,
        )
        app.data_protect_view.refresh_jobs_list(jobs=[j1_locked], vault_sizes={"j1": 2048})
        assert app.data_protect_view.smart_action_btn.cget("text") == "Khôi Phục Tất Cả"

        # 4. Collapsible 36px bottom log drawer & ProgressEvent strip
        assert app._drawer_open is False
        app.append_log("Kiểm thử nhật ký hệ thống v3.0")
        assert "Nhật ký (1)" in app.log_toggle_btn.cget("text")
        app._toggle_log_drawer()
        assert app._drawer_open is True
        assert app.log_drawer.winfo_manager() == "pack"
        app.clear_logs()
        assert "Thu gọn (0)" in app.log_toggle_btn.cget("text")
        app._toggle_log_drawer()
        assert app._drawer_open is False

        app._handle_single_event(
            ProgressEvent(
                run_id="r1",
                job_id="j1",
                ui_state=UIState.RUNNING,
                current_file_path="packing/report.pdf",
                current_phase="ENCRYPTING",
                files_processed=1,
                total_files=2,
                bytes_processed=50,
                total_bytes=100,
                current_speed_mbps=12.5,
                eta_seconds=4,
                verified_ok_count=0,
                deleted_on_pc_count=0,
            )
        )
        assert app.running_strip.winfo_manager() == "pack"
        assert "50%" in app.bottom_progress_lbl.cget("text")

        # 5. Dynamic version display (Single Source of Truth: no hardcoded 'v3.0')
        import os
        from unittest.mock import MagicMock, patch

        import src

        assert src.__version__ == "3.2.0"
        assert app.title() == f"DATA PROTECT v{src.__version__}"
        assert app.sidebar_version_lbl.cget("text") == f"v{src.__version__} Security"
        assert "3.0" not in app.sidebar_version_lbl.cget("text")

        # 6. Direct verification of _prepare_and_launch_upgrade (0 AttributeError on system_tray)
        fake_guard = MagicMock()
        app.single_instance_guard = fake_guard
        fake_installer = tmp_path / "DataProtect_Setup_v3.2.0.exe"

        with (
            patch.object(app.system_tray, "stop") as mock_tray_stop,
            patch(
                "src.ui.views.main_window.launch_silent_upgrade",
                autospec=True,
                return_value=(True, "Đã khởi chạy tiến trình nâng cấp tự động."),
            ) as mock_launch,
            patch("logging.shutdown"),
            patch("os._exit") as mock_os_exit,
        ):
            app._prepare_and_launch_upgrade(fake_installer, restart_minimized=False)
            mock_tray_stop.assert_called_once()
            fake_guard.release.assert_called_once()
            mock_launch.assert_called_once_with(
                fake_installer,
                restart_after=True,
                minimized=False,
                wait_pid=os.getpid(),
            )
            mock_os_exit.assert_not_called()
    finally:
        _teardown_main_window(app)
