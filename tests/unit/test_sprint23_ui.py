"""Unit tests for v3.0 Security & Settings UI: AppLockView, DecoyAntivirusView, JobEditorDialog, SettingsView."""

from __future__ import annotations

import contextlib
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.app_auth_guard import AppAuthGuard, generate_time_based_pin
from src.adapters.security.hardware_key import get_or_create_recovery_key
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.system.windows_startup import WindowsStartupManager
from src.domain.enums import AppAuthMode, JobLockStatus
from src.domain.models import ProtectedVaultJob
from src.services.multi_vault_service import MultiVaultService
from src.ui.views.app_lock_view import AppLockView
from src.ui.views.decoy_antivirus_view import SIMULATED_FILES, DecoyAntivirusView
from src.ui.views.job_editor_dialog import JobEditorDialog
from src.ui.views.main_window import MainWindow
from src.ui.views.settings_view import SettingsView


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
def ctk_root():
    import gc

    import customtkinter as ctk

    root = ctk.CTk()
    root.withdraw()
    yield root
    for aid in root.tk.splitlist(root.tk.call("after", "info")):
        with contextlib.suppress(Exception):
            root.tk.call("after", "cancel", aid)
    root.destroy()
    gc.collect()


def test_app_lock_view_real_pin_decoy_pin_eye_toggle_and_lockout(
    tmp_path: Path, ctk_root
) -> None:
    cfg_file = tmp_path / "sys_state.dat"
    guard = AppAuthGuard(config_path=cfg_file)
    success_modes: list[AppAuthMode] = []

    view = AppLockView(
        parent=ctk_root,
        auth_guard=guard,
        on_success=lambda m: success_modes.append(m),
    )
    try:
        # 1. Eye toggle flips masking
        assert view.pin_entry.cget("show") == "●"
        view._toggle_pin_visibility()
        assert view.pin_entry.cget("show") == ""
        view._toggle_pin_visibility()
        assert view.pin_entry.cget("show") == "●"

        # 2. Empty candidate rejected
        view.pin_var.set("")
        view._handle_submit()
        assert success_modes == []
        assert "Vui lòng nhập" in view.error_lbl.cget("text")

        # 3. Real dynamic time PIN succeeds
        real_pin = generate_time_based_pin(datetime.now())
        view.pin_var.set(real_pin)
        view._handle_submit()
        assert success_modes == [AppAuthMode.AUTHENTICATED_REAL]
        assert view.error_lbl.cget("text") == ""

        # 4. Decoy PIN activates decoy mode
        view.pin_var.set("123456")
        view._handle_submit()
        assert success_modes == [
            AppAuthMode.AUTHENTICATED_REAL,
            AppAuthMode.DECOY_ANTIVIRUS,
        ]

        # 5. Brute-force lockout disables submit & shows countdown
        for _ in range(5):
            view.pin_var.set("wrong_pin")
            view._handle_submit()
        assert guard.get_lockout_remaining_seconds() > 0
        assert view.submit_btn.cget("state") == "disabled"
        assert "Tạm khóa" in view.error_lbl.cget("text")
    finally:
        with contextlib.suppress(Exception):
            view.destroy()


def test_decoy_antivirus_view_simulated_scan_and_zero_opsec_leak(ctk_root) -> None:
    lock_requested: list[bool] = []
    view = DecoyAntivirusView(ctk_root, on_lock_requested=lambda: lock_requested.append(True))
    try:
        assert view.progress_bar.get() == 0.0
        # Ensure simulated scan paths never expose vault/Zalo keywords
        for sim_path in SIMULATED_FILES:
            low = sim_path.lower()
            assert "zalo" not in low
            assert "driverstore" not in low
            assert "dataprotect" not in low

        view._start_simulated_scan()
        assert view._is_scanning is True

        view._step_scan(11)
        assert view._is_scanning is False
        assert view.progress_bar.get() == 1.0
        assert "sạch sẽ" in view.scan_status_lbl.cget("text")

        view._simulate_update()
        view._finish_update()
        assert "mới nhất" in view.scan_status_lbl.cget("text")
    finally:
        with contextlib.suppress(Exception):
            view.destroy()


def test_job_editor_dialog_v3_multi_folder_unique_path_and_collision(
    tmp_path: Path, ctk_root
) -> None:
    mv_service = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    existing_vault = str(tmp_path / "existing.dat")
    mv_service.save_job(
        ProtectedVaultJob(
            job_id="job_existing",
            name="Existing Job",
            source_paths=(str(tmp_path / "src0"),),
            vault_file_path=existing_vault,
        )
    )

    saved_jobs: list[ProtectedVaultJob] = []
    dialog = JobEditorDialog(
        ctk_root,
        on_save=lambda j: saved_jobs.append(j),
        multi_vault_service=mv_service,
    )
    try:
        folder_a = str(tmp_path / "docs_a")
        folder_b = str(tmp_path / "docs_b")
        dialog.name_var.set("Tài Liệu Dự Án")
        with patch("tkinter.filedialog.askdirectory", side_effect=[folder_a, folder_b]):
            dialog._browse_add_folder()
            dialog._browse_add_folder()
        assert len(dialog.source_paths_list) == 2

        # Remove second folder, then add back
        dialog._remove_source_at(1)
        assert len(dialog.source_paths_list) == 1
        dialog.source_paths_list.append(folder_b)
        dialog._refresh_sources_display()

        # Collision check blocks saving on existing.dat
        dialog.vault_path_var.set(existing_vault)
        dialog._handle_save()
        assert len(saved_jobs) == 0
        assert "đang được dùng" in dialog.error_lbl.cget("text")

        # Unique path succeeds
        unique_vault = str(tmp_path / "project_docs.dat")
        dialog.vault_path_var.set(unique_vault)
        dialog.proc_var.set("code.exe, chrome.exe")
        dialog._handle_save()

        assert len(saved_jobs) == 1
        j = saved_jobs[0]
        assert j.name == "Tài Liệu Dự Án"
        assert len(j.source_paths) == 2
        assert j.vault_file_path == unique_vault
        assert j.associated_processes == ("code.exe", "chrome.exe")
        assert j.status == JobLockStatus.UNLOCKED
    finally:
        with contextlib.suppress(Exception):
            dialog.destroy()


def test_settings_view_v3_autosave_decoy_pin_and_recovery_key(
    tmp_path: Path, ctk_root
) -> None:
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    expected_rk = get_or_create_recovery_key(credential_store=store, storage_dir=tmp_path)
    events: list[tuple[str, object]] = []
    guard = AppAuthGuard(config_path=tmp_path / "sys_state.dat")

    view = SettingsView(
        ctk_root,
        credential_store=store,
        on_update_decoy_pin=lambda p: guard.set_decoy_pin(p),
        on_get_recovery_key=lambda: expected_rk,
        on_toggle_startup=lambda v: events.append(("startup", v)),
        on_toggle_minimize_tray=lambda v: events.append(("tray", v)),
        on_toggle_auto_lock_minimize=lambda v: events.append(("autolock", v)),
        on_toggle_toast=lambda v: events.append(("toast", v)),
        on_toggle_tailscale_wipe=lambda v: events.append(("tailscale", v)),
        on_change_theme=lambda m: events.append(("theme", m)),
        on_log=lambda m: events.append(("log", m)),
    )
    try:
        # 1. Auto-Save switches fire callbacks immediately
        view.startup_var.set(True)
        view._on_startup_switched()
        view.minimize_tray_var.set(False)
        view._on_minimize_tray_switched()
        view.auto_lock_var.set(False)
        view._on_auto_lock_switched()
        view.toast_var.set(False)
        view._on_toast_switched()
        view.tailscale_wipe_var.set(False)
        view._on_tailscale_wipe_switched()
        view._on_theme_selected("Sáng")

        assert ("startup", True) in events
        assert ("tray", False) in events
        assert ("autolock", False) in events
        assert ("toast", False) in events
        assert ("tailscale", False) in events
        assert ("theme", "Light") in events

        # 2. Decoy PIN validation (<4 rejected) & valid update never leaks plaintext PIN
        view.decoy_entry.insert(0, "12")
        view._handle_save_decoy_pin()
        assert "ít nhất 4" in view.decoy_status_lbl.cget("text")

        view.decoy_entry.delete(0, "end")
        view.decoy_entry.insert(0, "998877")
        view._handle_save_decoy_pin()
        assert "Đã cập nhật" in view.decoy_status_lbl.cget("text")
        assert "998877" not in view.decoy_status_lbl.cget("text")
        assert guard.verify_candidate("998877") == AppAuthMode.DECOY_ANTIVIRUS

        # 3. Recovery Key masked by default, revealed on eye toggle
        assert "••••" in view.rk_display_lbl.cget("text")
        view._toggle_rk_visibility()
        assert view.rk_display_lbl.cget("text") == expected_rk
        view._toggle_rk_visibility()
        assert "••••" in view.rk_display_lbl.cget("text")
    finally:
        ctk_root.after(0, lambda: None)
        with contextlib.suppress(Exception):
            view.destroy()


def test_main_window_stealth_lock_screen_workflow(tmp_path: Path) -> None:
    db = SqliteDatabase(tmp_path / "test_stealth.db")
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
    app = MainWindow(
        catalog_repo=catalog,
        credential_store=store,
        multi_vault_service=mv_service,
        auth_guard=auth_guard,
        startup_manager=startup_mgr,
    )
    app.withdraw()

    try:
        app.show_lock_screen()
        assert app.sidebar.winfo_manager() == ""
        assert app.content_container.winfo_manager() == ""
        assert app.lock_view.winfo_manager() == "pack"
        assert app.system_tray._auth_mode == AppAuthMode.LOCKED

        # Decoy PIN reveals only Antivirus view and keeps sidebar & tray stealth
        app._on_auth_success(AppAuthMode.DECOY_ANTIVIRUS)
        assert app.lock_view.winfo_manager() == ""
        assert app.sidebar.winfo_manager() == ""
        assert app.decoy_view.winfo_manager() == "pack"
        assert "Anti-Ransomware" in app.title()
        assert app.system_tray._auth_mode == AppAuthMode.DECOY_ANTIVIRUS

        # Relock -> Real PIN reveals sidebar, 4 workspaces & unlocked tray
        app.show_lock_screen()
        assert app.lock_view.winfo_manager() == "pack"
        assert app.sidebar.winfo_manager() == ""

        app._on_auth_success(AppAuthMode.AUTHENTICATED_REAL)
        assert app.lock_view.winfo_manager() == ""
        assert app.sidebar.winfo_manager() == "pack"
        assert app.content_container.winfo_manager() == "pack"
        assert app.data_protect_view.winfo_manager() == "pack"
        assert app.system_tray._auth_mode == AppAuthMode.AUTHENTICATED_REAL
    finally:
        _teardown_main_window(app)
