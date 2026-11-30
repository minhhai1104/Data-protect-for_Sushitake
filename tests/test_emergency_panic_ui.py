"""Unit and integration tests for Emergency Panic Protect UI flow.

Covers:
1. Window withdrawal and background Tray state when panic protect is triggered.
2. Initial Windows Toast dispatch ("Bắt đầu chạy Bảo vệ toàn bộ Dữ liệu và Zalo").
3. Successful completion handling: completion toast, Telegram dispatch, and clean state.
4. Failure handling: error toast, Telegram alert, and UI window deiconification.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.app_auth_guard import AppAuthGuard
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.system.windows_startup import WindowsStartupManager
from src.domain.enums import AppAuthMode, JobLockStatus
from src.domain.models import MultiVaultJobReport, ProtectedVaultJob
from src.services.multi_vault_service import MultiVaultService
from src.ui.theme.tokens import COLOR_DANGER
from src.ui.tray import system_tray as tray_mod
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
def mock_repos(tmp_path: Path):
    db_file = tmp_path / "test_panic_ui.db"
    db = SqliteDatabase(db_file)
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
    return db, catalog, store, mv_service, auth_guard, startup_mgr


def test_emergency_panic_protect_full_lifecycle(mock_repos) -> None:
    """Verify panic protect trigger, completion handling, and failure recovery within single app lifecycle."""
    _db, catalog, store, mv_service, auth_guard, startup_mgr = mock_repos
    app = MainWindow(
        catalog_repo=catalog,
        credential_store=store,
        multi_vault_service=mv_service,
        auth_guard=auth_guard,
        startup_manager=startup_mgr,
    )
    app.withdraw()

    try:
        # Phase 1: Test execute_emergency_panic_protect triggers window hide, tray update, and toast
        with (
            patch.object(app, "withdraw") as mock_withdraw,
            patch.object(app, "_send_toast_async") as mock_toast,
            patch.object(app, "start_multi_vault_operation") as mock_start_mv,
            patch.object(app.system_tray, "update_status") as mock_tray_status,
        ):
            app.execute_emergency_panic_protect()

            mock_withdraw.assert_called_once()
            mock_tray_status.assert_called_once_with(
                "RUNNING",
                tooltip="DATA PROTECT: Đang bảo vệ toàn bộ Dữ liệu và Zalo...",
            )
            mock_toast.assert_called_once_with(
                "DATA PROTECT",
                "Bắt đầu chạy Bảo vệ toàn bộ Dữ liệu và Zalo",
            )
            mock_start_mv.assert_called_once_with(
                action="PANIC_LOCK",
                allow_elevation=False,
            )

        # Phase 2: Test successful PANIC_LOCK completion event
        mock_tele = MagicMock()
        mock_tele.bot_token = "123456:FAKE_TOKEN"
        mock_tele.allowed_chat_id = "998877"
        app.telegram_listener = mock_tele

        success_event = MultiVaultJobReport(
            operation="PANIC_LOCK",
            success=True,
            jobs_processed=3,
            total_files=15,
            total_bytes=10240,
            duration_seconds=1.2,
            error_message=None,
        )

        with (
            patch.object(app, "_send_toast_async") as mock_toast,
            patch.object(app.system_tray, "update_status") as mock_tray_status,
            patch("src.adapters.system.notifier.SystemNotifier.send_telegram") as mock_send_telegram,
        ):
            app._handle_single_event(success_event)

            mock_toast.assert_called_once_with(
                "DATA PROTECT",
                "Hoàn thành bảo vệ toàn bộ Dữ liệu và Zalo.",
            )
            mock_tray_status.assert_called_once_with(
                "IDLE",
                tooltip="DATA PROTECT: Hoàn thành bảo vệ",
            )
            mock_send_telegram.assert_called_once()
            _, kwargs = mock_send_telegram.call_args
            assert kwargs["bot_token"] == "123456:FAKE_TOKEN"
            assert kwargs["chat_id"] == "998877"
            assert "HOÀN TẤT KHÓA KHẨN CẤP TRÊN APP" in kwargs["message"]
            assert "Thao tác trực tiếp trên ứng dụng" in kwargs["message"]

        # Phase 2b: Remote Telegram trigger reports 'TỪ XA'
        app.execute_emergency_panic_protect(silent=True, source="remote_telegram")
        with patch("src.adapters.system.notifier.SystemNotifier.send_telegram") as mock_send_remote:
            app._handle_single_event(success_event)
            mock_send_remote.assert_called_once()
            _, rem_kw = mock_send_remote.call_args
            assert "HOÀN TẤT KHÓA KHẨN CẤP TỪ XA" in rem_kw["message"]
            assert "Điều khiển từ xa qua Telegram" in rem_kw["message"]

        # Phase 3: Test failed PANIC_LOCK completion restores window and reports error
        fail_event = MultiVaultJobReport(
            operation="PANIC_LOCK",
            success=False,
            jobs_processed=0,
            total_files=0,
            total_bytes=0,
            duration_seconds=0.5,
            error_message="NAS network timeout during sync",
        )

        with (
            patch.object(app, "_send_toast_async") as mock_toast,
            patch.object(app.system_tray, "update_status") as mock_tray_status,
            patch.object(app, "deiconify") as mock_deiconify,
            patch.object(app, "lift") as mock_lift,
        ):
            app._handle_single_event(fail_event)

            mock_toast.assert_any_call(
                "DATA PROTECT",
                "Bảo vệ dữ liệu gặp sự cố: NAS network timeout during sync",
            )
            mock_tray_status.assert_called_once_with(
                "ERROR",
                tooltip="DATA PROTECT: Khóa khẩn cấp gặp lỗi",
            )
            mock_deiconify.assert_called_once()
            mock_lift.assert_called_once()

    finally:
        _teardown_main_window(app)


def test_stealth_tray_menu_and_flyout_expose_red_chay_protect_when_locked_and_decoy(
    mock_repos,
) -> None:
    """Right-click tray menu & flyout in LOCKED/DECOY mode must expose red 'Chạy Protect' button."""
    _db, catalog, store, mv_service, auth_guard, startup_mgr = mock_repos
    app = MainWindow(
        catalog_repo=catalog,
        credential_store=store,
        multi_vault_service=mv_service,
        auth_guard=auth_guard,
        startup_manager=startup_mgr,
    )
    app.withdraw()

    try:
        # 0. Fresh database defaults Windows Startup enabled to True
        assert app._startup_enabled is True
        assert catalog.get_setting("windows_startup_enabled") == "1"

        for mode in (AppAuthMode.LOCKED, AppAuthMode.DECOY_ANTIVIRUS):
            app.system_tray.set_auth_mode(mode)
            menu_items = [it.text for it in app.system_tray.build_menu() if getattr(it, "text", "")]
            assert "Chạy Protect" in menu_items
            joined_menu = " ".join(menu_items).lower()
            assert "zalo" not in joined_menu
            assert "két" not in joined_menu
            assert "vault" not in joined_menu

            # Native menu callback must fire even while LOCKED / DECOY
            panic_called: list[str] = []
            orig_cb = app.system_tray.on_panic_wipe
            app.system_tray.on_panic_wipe = lambda pc=panic_called, m=mode: pc.append(m.value)
            try:
                app.system_tray._handle_panic_wipe(MagicMock(), MagicMock())
            finally:
                app.system_tray.on_panic_wipe = orig_cb
            assert panic_called == [mode.value]

            # Custom Antivirus Tray Flyout must have real red 'Chạy Protect' button
            flyout_cls = getattr(tray_mod, "TrayContextFlyout", None)
            assert flyout_cls is not None, "TrayContextFlyout must be implemented"

            clicked: list[bool] = []
            flyout = flyout_cls(
                parent=app,
                auth_mode=mode,
                screen_x=400,
                screen_y=400,
                on_open_dashboard=lambda: None,
                on_lock_all=lambda: None,
                on_panic_wipe=lambda clk=clicked: clk.append(True),
                on_lock_screen=lambda: None,
                on_exit=lambda: None,
            )
            app.update_idletasks()
            assert flyout.protect_btn.cget("text") == "Chạy Protect"
            assert flyout.protect_btn.cget("fg_color") == COLOR_DANGER
            flyout.protect_btn.invoke()
            app.update()
            assert clicked == [True]
            assert not flyout.winfo_exists()
    finally:
        _teardown_main_window(app)


def test_locked_tray_chay_protect_executes_full_panic_lock_with_antivirus_camouflaged_toasts_without_pin(
    tmp_path: Path,
    mock_repos,
) -> None:
    """Clicking 'Chạy Protect' from LOCKED tray runs full panic wipe without PIN and uses AV-disguised toasts."""
    import time

    _db, catalog, store, mv_service, auth_guard, startup_mgr = mock_repos
    src_dir = tmp_path / "HoSoMat"
    sub_dir = src_dir / "HopDong2026"
    sub_dir.mkdir(parents=True)
    secret_file = sub_dir / "bang_luong.xlsx"
    secret_file.write_bytes(b"TOP-SECRET-PAYROLL-DATA-2026" * 50)
    vault_path = tmp_path / "vault_hoso.dat"

    mv_service.save_job(
        ProtectedVaultJob(
            job_id="job_hoso",
            name="Hồ Sơ Mật",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
            wipe_source_after_lock=True,
            keep_empty_skeleton=False,
        )
    )

    app = MainWindow(
        catalog_repo=catalog,
        credential_store=store,
        multi_vault_service=mv_service,
        auth_guard=auth_guard,
        startup_manager=startup_mgr,
    )
    app.withdraw()
    app.show_lock_screen()
    assert auth_guard.current_mode == AppAuthMode.LOCKED

    mock_tele = MagicMock()
    mock_tele.bot_token = "123456:FAKE_TOKEN"
    mock_tele.allowed_chat_id = "998877"
    mock_tele.device_name = "PC-VANPHONG"
    app.telegram_listener = mock_tele

    toast_calls: list[tuple[str, str]] = []

    try:
        with (
            patch("src.services.multi_vault_service.terminate_zalo_processes"),
            patch("src.services.zalo_vault_service.ZaloVaultService._wipe_windows_traces"),
            patch("src.adapters.system.nas_session_guard.sever_all_nas_sessions"),
            patch.object(
                app,
                "_send_toast_async",
                side_effect=lambda t, m: toast_calls.append((t, m)),
            ),
            patch("src.adapters.system.notifier.SystemNotifier.send_telegram") as mock_send_tele,
            patch.object(app, "deiconify") as mock_deiconify,
        ):
            # Trigger straight from System Tray while LOCKED (zero PIN entry!)
            app._tray_panic_wipe()

            deadline = time.monotonic() + 10.0
            done = False
            while time.monotonic() < deadline:
                app.update()
                job = mv_service.get_job("job_hoso")
                if (
                    job is not None
                    and job.status == JobLockStatus.LOCKED
                    and app.active_multi_vault_worker is None
                ):
                    done = True
                    break
                time.sleep(0.02)

            assert done is True
            # 1. Vault created & entire source folder tree removed from PC
            assert vault_path.is_file() and vault_path.stat().st_size > 60
            assert not secret_file.exists()
            assert not src_dir.exists()

            # 2. Never opened window or requested PIN
            mock_deiconify.assert_not_called()
            assert auth_guard.current_mode == AppAuthMode.LOCKED

            # 3. Windows Toasts are 100% Antivirus-camouflaged (zero 'Zalo' or 'Dữ liệu' leak!)
            assert len(toast_calls) == 2
            for _title, body in toast_calls:
                low_body = body.lower()
                assert "zalo" not in low_body
                assert "dữ liệu" not in low_body
                assert "két" not in low_body
            assert "quét & bảo vệ" in toast_calls[0][1].lower()
            assert "0 mối đe dọa" in toast_calls[1][1].lower()

            # 4. Tray tooltip never leaked 'Zalo' or 'Vault'
            assert "zalo" not in app.system_tray._tooltip.lower()
            assert "vault" not in app.system_tray._tooltip.lower()

            # 5. Owner still receives accurate Telegram panic report
            mock_send_tele.assert_called_once()
            _, tele_kw = mock_send_tele.call_args
            assert "HOÀN TẤT KHÓA KHẨN CẤP TRÊN APP" in tele_kw["message"]
            assert "Chạy Protect" in tele_kw["message"]
    finally:
        app.telegram_listener = None
        _teardown_main_window(app)

