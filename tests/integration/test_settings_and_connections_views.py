"""Integration E2E tests for SettingsView & ConnectionsView inside MainWindow v3.0."""

from __future__ import annotations

import contextlib
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.app_auth_guard import AppAuthGuard, generate_time_based_pin
from src.adapters.security.app_paths import get_app_data_dir
from src.adapters.security.hardware_key import get_or_create_recovery_key
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.system.cloud_relay_listener import (
    FleetDeviceInfo,
    RelayConfigSyncResult,
    RelayHealthResult,
    decode_pairing_code,
    get_default_device_name,
)
from src.adapters.system.windows_startup import WindowsStartupManager
from src.domain.enums import AppAuthMode
from src.domain.models import ProtectedVaultJob
from src.services.multi_vault_service import MultiVaultService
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


@pytest.mark.integration
def test_e2e_settings_autosave_decoy_pin_bruteforce_persistence_and_recovery_modal(
    tmp_path: Path,
) -> None:
    db = SqliteDatabase(tmp_path / "e2e_settings.db")
    catalog = SqliteCatalogRepository(db)
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    mv_service = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    state_file = tmp_path / "sys_state.dat"
    auth_guard = AppAuthGuard(config_path=state_file)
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
        app.switch_tab("settings")
        sv = app.settings_view

        # 1. Auto-Save switches immediately persist to SQLite, AuthGuard, & ZaloConfig
        sv.startup_var.set(True)
        sv._on_startup_switched()
        assert catalog.get_setting("windows_startup_enabled") == "1"

        sv.minimize_tray_var.set(False)
        sv._on_minimize_tray_switched()
        assert catalog.get_setting("minimize_to_tray") == "0"

        sv.auto_lock_var.set(False)
        sv._on_auto_lock_switched()
        assert catalog.get_setting("auto_lock_on_minimize") == "0"
        assert auth_guard.config.auto_lock_on_minimize is False

        sv.toast_var.set(False)
        sv._on_toast_switched()
        assert catalog.get_setting("windows_toast_enabled") == "0"

        sv.tailscale_wipe_var.set(False)
        sv._on_tailscale_wipe_switched()
        loaded_z = catalog.get_zalo_vault_config()
        assert loaded_z is not None and loaded_z.auto_wipe_on_tailscale_drop is False

        assert sv.zalo_offline_block_var.get() is False
        sv.zalo_offline_block_var.set(True)
        sv._on_zalo_offline_block_switched()
        assert catalog.get_setting("zalo_offline_block_when_locked") == "1"
        deadline_zb = time.monotonic() + 5.0
        while time.monotonic() < deadline_zb:
            app.update()
            if mv_service.is_zalo_offline_block_when_locked() is True:
                break
            time.sleep(0.02)
        assert mv_service.is_zalo_offline_block_when_locked() is True

        sv.zalo_offline_block_var.set(False)
        sv._on_zalo_offline_block_switched()
        assert catalog.get_setting("zalo_offline_block_when_locked") == "0"
        deadline_zb2 = time.monotonic() + 5.0
        while time.monotonic() < deadline_zb2:
            app.update()
            if mv_service.is_zalo_offline_block_when_locked() is False:
                break
            time.sleep(0.02)
        assert mv_service.is_zalo_offline_block_when_locked() is False

        sv._on_theme_selected("Sáng")
        assert catalog.get_setting("ui_theme") == "Light"

        # 2. Updating Decoy PIN takes immediate effect in AppAuthGuard
        sv.decoy_entry.insert(0, "741852")
        sv.update_decoy_btn.invoke()
        assert "Đã cập nhật" in sv.decoy_status_lbl.cget("text")

        app.show_lock_screen()
        assert auth_guard.verify_candidate("123456") == AppAuthMode.LOCKED
        assert auth_guard.verify_candidate("741852") == AppAuthMode.DECOY_ANTIVIRUS

        # Reset failure count before brute-force persistence test
        real_now_pin = generate_time_based_pin()
        assert auth_guard.verify_candidate(real_now_pin) == AppAuthMode.AUTHENTICATED_REAL
        app._on_auth_success(AppAuthMode.AUTHENTICATED_REAL)

        # 3. Persistent Anti-Brute-Force lockout across AppAuthGuard restarts
        t_base = datetime.now(UTC)
        for idx in range(5):
            assert (
                auth_guard.verify_candidate(
                    "00000000",
                    lockout_now=t_base + timedelta(seconds=idx),
                )
                == AppAuthMode.LOCKED
            )
        assert auth_guard.get_lockout_remaining_seconds(now=t_base + timedelta(seconds=4)) == 30

        reloaded_guard = AppAuthGuard(config_path=state_file)
        assert reloaded_guard.failed_attempts == 5
        assert reloaded_guard.get_lockout_remaining_seconds(now=t_base + timedelta(seconds=10)) == 24
        # Even valid real dynamic PIN is blocked while lockout active
        assert (
            reloaded_guard.verify_candidate(
                real_now_pin,
                lockout_now=t_base + timedelta(seconds=10),
            )
            == AppAuthMode.LOCKED
        )

        # Verify AppLockView reflects lockout immediately when shown
        app.auth_guard = reloaded_guard
        app.lock_view.auth_guard = reloaded_guard
        app.show_lock_screen()
        assert app.lock_view.submit_btn.cget("state") == "disabled"
        assert "Tạm khóa" in app.lock_view.error_lbl.cget("text")

        # 4. Recovery Key Eye/Copy & RecoveryDecryptDialog async Slot 2 unlock
        rk = get_or_create_recovery_key(credential_store=store)
        src_dir = tmp_path / "rec_e2e_src"
        src_dir.mkdir()
        (src_dir / "tài_liệu.txt").write_text("Nội dung cứu hộ DPV2 Slot 2", encoding="utf-8")
        vault_path = tmp_path / "rec_e2e.dat"
        mv_service.save_job(
            ProtectedVaultJob(
                job_id="job_rec_e2e",
                name="Rec E2E",
                source_paths=(str(src_dir),),
                vault_file_path=str(vault_path),
            )
        )
        assert mv_service.lock_job("job_rec_e2e")[0] is True

        # Wipe hw_master.bin to prove Slot 1 is gone
        hw_bin = get_app_data_dir() / "hw_master.bin"
        if hw_bin.is_file():
            hw_bin.unlink()

        app.switch_tab("settings")
        sv._toggle_rk_visibility()
        assert sv.rk_display_lbl.cget("text") == rk
        sv._handle_copy_recovery_key()
        assert "Đã sao chép" in sv.rk_status_lbl.cget("text")

        out_dir = tmp_path / "rec_e2e_out"
        sv._open_recovery_decrypt_dialog()
        dlg = sv._active_recovery_dialog
        assert dlg is not None and dlg.winfo_exists()
        dlg.withdraw()
        dlg.vault_entry.insert(0, str(vault_path))
        dlg.rk_entry.insert(0, rk)
        dlg.out_entry.insert(0, str(out_dir))
        dlg.run_btn.invoke()

        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            app.update()
            if "✓" in dlg.status_lbl.cget("text"):
                break
            time.sleep(0.02)

        assert "✓" in dlg.status_lbl.cget("text")
        assert (out_dir / "tài_liệu.txt").read_text(encoding="utf-8") == "Nội dung cứu hộ DPV2 Slot 2"
        dlg.destroy()
    finally:
        _teardown_main_window(app)


@pytest.mark.integration
def test_e2e_connections_view_progressive_disclosure_pairing_and_cloud_sync(
    tmp_path: Path,
) -> None:
    db = SqliteDatabase(tmp_path / "e2e_conn.db")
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
        app.switch_tab("connections")
        cv = app.connections_view
        cv.subtab_seg.set("Telegram & Đa Thiết Bị")
        cv._switch_subtab("Telegram & Đa Thiết Bị")
        assert cv.tele_panel.winfo_manager() == "pack"

        # 1. Zero hardcoded device presets; defaults to OS COMPUTERNAME
        assert not hasattr(cv, "_set_device_preset")
        assert cv.tele_device_entry.get() == get_default_device_name()

        # 2. Progressive Disclosure: 'direct' shows Bot fields & hides Relay; 'relay' swaps cleanly
        cv.mode_var.set("direct")
        cv._update_relay_disclosure()
        assert cv.direct_bot_frame.winfo_manager() == "pack"
        assert cv.relay_fields_frame.winfo_manager() == ""

        cv.mode_var.set("relay")
        cv._update_relay_disclosure()
        assert cv.direct_bot_frame.winfo_manager() == ""
        assert cv.relay_fields_frame.winfo_manager() == "pack"

        # 3. Copy & Safe Confirmation Paste of DP-PAIR pairing code (isolated clipboard)
        cv.tele_relay_entry.insert(0, "https://dataprotect.example.workers.dev/")
        cv.tele_secret_entry.insert(0, "super_relay_sec_2026")
        cv._handle_copy_pairing_code()
        assert "DP-PAIR:" in cv.left_status_lbl.cget("text")
        copied = app.clipboard_get().strip()
        assert copied.startswith("DP-PAIR:")
        dec_url, dec_sec = decode_pairing_code(copied)
        assert dec_url == "https://dataprotect.example.workers.dev"
        assert dec_sec == "super_relay_sec_2026"

        # Clear fields: clicking Paste opens confirmation dialog first (never blindly overwrites!)
        cv.mode_var.set("direct")
        cv._update_relay_disclosure()
        cv.tele_relay_entry.delete(0, "end")
        cv.tele_secret_entry.delete(0, "end")
        cv._handle_paste_pairing_code()
        paste_dlg = cv._active_paste_dialog
        assert paste_dlg is not None and paste_dlg.winfo_exists()
        paste_dlg.withdraw()
        assert "dataprotect.example.workers.dev" in paste_dlg.preview_lbl.cget("text")
        assert cv.tele_relay_entry.get() == ""  # Not overwritten before confirmation!
        paste_dlg.apply_btn.invoke()
        assert cv.mode_var.get() == "relay"
        assert cv.tele_relay_entry.get() == "https://dataprotect.example.workers.dev"
        assert cv.tele_secret_entry.get() == "super_relay_sec_2026"

        # 4. Secondary PC Save WITHOUT Bot Token / Chat ID + Free-Form Custom Name
        cv.tele_device_entry.delete(0, "end")
        cv.tele_device_entry.insert(0, "Máy Trạm Thiết Kế 01")
        cv.tele_enabled_var.set(True)
        cv.tele_token_entry.delete(0, "end")
        cv.tele_chat_entry.delete(0, "end")

        stable_dev_id = app._get_or_init_stable_device_id()
        fleet_initial = (
            FleetDeviceInfo(
                device_id=stable_dev_id,
                device_name="Máy Trạm Thiết Kế 01",
                online=True,
                last_seen=int(time.time() * 1000),
            ),
        )

        with patch(
            "src.ui.views.main_window.probe_relay_health",
            return_value=RelayHealthResult(
                ok=True,
                version="3.0.0",
                auth_ok=True,
                telegram_configured=True,
                devices=fleet_initial,
                message="✓ Đã kết nối Cloud Relay v3.0.0 (1 thiết bị).",
            ),
        ) as mock_probe_1:
            cv.save_tele_btn.invoke()
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                app.update()
                if len(cv._fleet_devices) == 1:
                    break
                time.sleep(0.02)

        mock_probe_1.assert_called_once()
        assert catalog.get_setting("telegram_device_name") == "Máy Trạm Thiết Kế 01"
        assert catalog.get_setting("telegram_device_id") == stable_dev_id

        # 5. Renaming Device on SAME PC preserves stable_dev_id (zero duplicate ghost PC!)
        #    and optional Bot modal syncs Bot Token / Chat ID to Worker
        cv.tele_device_entry.delete(0, "end")
        cv.tele_device_entry.insert(0, "PC Phòng Giám Đốc")
        cv._open_bot_config_dialog()
        bot_dlg = cv._active_bot_dialog
        assert bot_dlg is not None and bot_dlg.winfo_exists()
        bot_dlg.withdraw()
        bot_dlg.token_entry.insert(0, "123456:FAKE_TOKEN")
        bot_dlg.chat_entry.insert(0, "99887766")
        bot_dlg._confirm()

        fleet_renamed = (
            FleetDeviceInfo(
                device_id=stable_dev_id,
                device_name="PC Phòng Giám Đốc",
                online=True,
                last_seen=int(time.time() * 1000),
            ),
            FleetDeviceInfo(
                device_id="pc_other999",
                device_name="Laptop Kho Tổng",
                online=False,
                last_seen=int(time.time() * 1000) - 300_000,
            ),
        )

        with (
            patch(
                "src.ui.views.main_window.sync_config_to_worker",
                return_value=RelayConfigSyncResult(
                    ok=True,
                    bot_username="dp_e2e_bot",
                    webhook_set=True,
                    commands_set=True,
                    message="Đã đồng bộ Bot @dp_e2e_bot lên Cloud Relay thành công.",
                ),
            ) as mock_sync,
            patch(
                "src.ui.views.main_window.probe_relay_health",
                return_value=RelayHealthResult(
                    ok=True,
                    version="3.0.0",
                    auth_ok=True,
                    telegram_configured=True,
                    devices=fleet_renamed,
                    message="✓ Đã kết nối Cloud Relay v3.0.0 (2 thiết bị).",
                ),
            ) as mock_probe_2,
        ):
            cv.save_tele_btn.invoke()
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                app.update()
                if (
                    "@dp_e2e_bot" in cv.right_status_lbl.cget("text")
                    and len(cv._fleet_devices) == 2
                ):
                    break
                time.sleep(0.02)

        mock_sync.assert_called_once()
        mock_probe_2.assert_called_once()
        assert catalog.get_setting("telegram_device_name") == "PC Phòng Giám Đốc"
        assert catalog.get_setting("telegram_device_id") == stable_dev_id
        assert catalog.get_setting("telegram_stable_device_id") == stable_dev_id
        assert store.get_password("telegram_bot", "relay_secret") == "super_relay_sec_2026"

        # 6. Legacy v2.8.3 Worker detection surfaces clear Vietnamese upgrade banner
        cv.show_probe_result(
            RelayHealthResult(
                ok=False,
                version="2.8.3",
                legacy_worker=True,
                message="Worker trên Cloudflare đang chạy bản cũ (v2.8.3).",
            )
        )
        assert "v2.8.3" in cv.relay_badge.cget("text")
        assert "v2.8.3" in cv.right_status_lbl.cget("text")

        # 7. Sprint v3.1.3: Left Column paste_pair_btn invokes 1-Touch Quick Pair modal,
        #    fleet row height is 56px (no descender clipping), and self-removal disconnects
        #    locally even when Worker returns HTTP 500 (KV daily quota exhausted)
        cv.paste_pair_btn.invoke()
        qp_dlg = cv._active_quick_pair_dialog
        assert qp_dlg is not None and qp_dlg.winfo_exists()
        qp_dlg.destroy()

        cv.update_fleet_devices(list(fleet_renamed))
        fleet_rows = [
            w for w in cv.fleet_scroll.winfo_children() if int(w.cget("height")) == 56
        ]
        assert len(fleet_rows) == 2

        from src.adapters.system.cloud_relay_listener import FleetRemoveResult
        from src.ui.theme.tokens import COLOR_WARNING

        with patch(
            "src.ui.views.main_window._relay_mod.remove_fleet_device_detailed",
            return_value=FleetRemoveResult(
                ok=False,
                status_code=500,
                kv_quota_exceeded=True,
                message="Cloudflare Worker đang chạm giới hạn 1.000 lượt ghi KV/ngày (HTTP 500).",
            ),
        ):
            app._handle_remove_fleet_device(
                "https://dataprotect.example.workers.dev",
                "super_relay_sec_2026",
                stable_dev_id,
            )
            deadline_rem = time.monotonic() + 8.0
            while time.monotonic() < deadline_rem:
                app.update()
                if len(cv._fleet_devices) == 1:
                    break
                time.sleep(0.02)

        assert catalog.get_setting("telegram_remote_enabled") == "0"
        assert cv.tele_enabled_var.get() is False
        assert all(d.device_id != stable_dev_id for d in cv._fleet_devices)
        assert app.status_dot.cget("fg_color") == COLOR_WARNING

        # When tele_enabled_var is False, clicking Refresh only fetches read-only (never probes/re-registers)
        with (
            patch.object(cv, "on_probe_relay") as mock_probe_refresh,
            patch.object(cv, "on_fetch_fleet") as mock_fetch_refresh,
        ):
            cv._handle_refresh_fleet()
            mock_probe_refresh.assert_not_called()
            mock_fetch_refresh.assert_called_once()
    finally:
        _teardown_main_window(app)
