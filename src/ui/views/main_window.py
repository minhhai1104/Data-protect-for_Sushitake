"""Main Application Window for DATA PROTECT v3.0.

Strictly adheres to DESIGN.md v3.0 and docs/ARCHITECTURE_CONTRACT.md v3.0:
- Zero-Scroll Shell (1040x680, min 940x620) with sleek 212px Sidebar and
  shared 36px Bottom Status & Collapsible Log Drawer (170px).
- 4 Focused Workspaces: Két Dữ Liệu, Không Gian Zalo, Kết Nối & Từ Xa, Cài Đặt.
- 100% Non-Blocking UI Thread: All disk scans, crypto, VACUUM, Telegram &
  Cloud Relay calls execute via MultiVaultWorkerThread / AsyncTaskRunner.
- Stealth Guard: System Tray & remote /khoa honor AppAuthMode stealth rules.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import customtkinter as ctk

import src.adapters.system.cloud_relay_listener as _relay_mod
from src import __version__
from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.app_auth_guard import AppAuthGuard
from src.adapters.security.app_paths import get_app_data_dir, migrate_legacy_appdata_once
from src.adapters.security.hardware_key import get_or_create_recovery_key
from src.adapters.security.keyring_store import DEFAULT_SERVICE_NAME, KeyringCredentialStore
from src.adapters.system.app_logging import setup_app_logging
from src.adapters.system.cloud_relay_listener import (
    CloudRelayListener,
    RelayConfigSyncResult,
    RelayHealthResult,
    fetch_fleet_devices,
    generate_stable_device_id,
    get_default_device_name,
    probe_relay_health,
    remove_fleet_device,
    send_relay_report_once,
    sync_config_to_worker,
)
from src.adapters.system.notifier import SystemNotifier
from src.adapters.system.ota_updater import (
    DownloadProgress,
    ReleaseInfo,
    check_for_updates,
    download_and_verify_update,
    launch_silent_upgrade,
)
from src.adapters.system.single_instance import SingleInstanceGuard
from src.adapters.system.telegram_bot_listener import TelegramBotListener
from src.adapters.system.windows_startup import WindowsStartupManager
from src.adapters.system.zalo_sync_guard import (
    arm_zalo_sync_guard,
    ensure_zalo_sync_guard_running_if_armed,
    stop_in_process_zalo_sync_guard,
    terminate_all_zalo_sync_guards,
)
from src.domain.enums import AppAuthMode, JobLockStatus
from src.domain.models import (
    AppSecurityConfig,
    ConnectionTestResult,
    MultiVaultJobReport,
    NasProfile,
    ProgressEvent,
    ZaloVaultConfig,
    ZaloVaultStatus,
)
from src.services.multi_vault_service import MultiVaultService
from src.services.zalo_vault_service import ZaloVaultService
from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_SUCCESS,
    COLOR_WARNING,
    FONT_BODY_BOLD,
    FONT_BODY_SM,
    FONT_CAPTION,
    FONT_LOG_CONSOLE,
    FONT_TITLE_SM,
    RADII,
    THEME_BORDER_SUBTLE,
    THEME_CANVAS,
    THEME_INK_MUTED,
    THEME_INK_PRIMARY,
    THEME_INK_SECONDARY,
    THEME_NAV_ACTIVE_BG,
    THEME_NAV_ACTIVE_FG,
    THEME_PANIC_IDLE_BG,
    THEME_SIDEBAR,
    THEME_SURFACE_BASE,
    THEME_SURFACE_CARD,
    THEME_SURFACE_ELEVATED,
    THEME_SURFACE_INSET,
)
from src.ui.tray.system_tray import SystemTrayManager, TrayContextFlyout
from src.ui.viewmodels.formatters import format_bytes, format_eta, format_speed
from src.ui.views.app_lock_view import AppLockView
from src.ui.views.connections_view import ConnectionsView
from src.ui.views.data_protect_view import DataProtectView
from src.ui.views.decoy_antivirus_view import DecoyAntivirusView
from src.ui.views.settings_view import SettingsView
from src.ui.views.zalo_vault_view import ZaloVaultView
from src.ui.workers.multi_vault_worker import (
    AsyncTaskResult,
    AsyncTaskRunner,
    MultiVaultWorkerThread,
    RecoveryUnlockResult,
    VaultSnapshotEvent,
)

logger = logging.getLogger(__name__)


class SidebarNavButton(ctk.CTkFrame):
    """Sleek monochrome vector navigation item for the v3.0 212px Sidebar."""

    def __init__(
        self,
        parent: Any,
        icon_name: str,
        text: str,
        command: Callable[[], None] | None = None,
        height: int = 38,
        corner_radius: int = RADII.MD,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            parent,
            height=height,
            corner_radius=corner_radius,
            fg_color="transparent",
            cursor="hand2",
            **kwargs,
        )
        self.pack_propagate(False)
        self.command = command
        self._is_active = False

        self._icon_idle = get_icon(icon_name, size=17, accent="muted")
        self._icon_active = get_icon(icon_name, size=17, accent=THEME_NAV_ACTIVE_FG)

        self.inner = ctk.CTkFrame(self, fg_color="transparent", cursor="hand2")
        self.inner.pack(fill="both", expand=True, padx=10)

        self.icon_lbl = ctk.CTkLabel(
            self.inner,
            text="",
            image=self._icon_idle,
            width=22,
            anchor="center",
            cursor="hand2",
        )
        self.icon_lbl.pack(side="left", padx=(0, 8))

        self.text_lbl = ctk.CTkLabel(
            self.inner,
            text=text,
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
            cursor="hand2",
        )
        self.text_lbl.pack(side="left", fill="x", expand=True)

        for w in (self, self.inner, self.icon_lbl, self.text_lbl):
            w.bind("<Button-1>", self._on_click)
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)

    def _on_click(self, _event: Any = None) -> None:
        if self.command:
            self.command()

    def _on_enter(self, _event: Any = None) -> None:
        if not self._is_active:
            super().configure(fg_color=THEME_SURFACE_CARD)

    def _on_leave(self, _event: Any = None) -> None:
        if not self._is_active:
            super().configure(fg_color="transparent")

    def set_active(self, active: bool) -> None:
        self._is_active = active
        if active:
            super().configure(fg_color=THEME_NAV_ACTIVE_BG)
            self.text_lbl.configure(text_color=THEME_NAV_ACTIVE_FG, font=FONT_BODY_BOLD)
            self.icon_lbl.configure(image=self._icon_active)
        else:
            super().configure(fg_color="transparent")
            self.text_lbl.configure(text_color=THEME_INK_SECONDARY, font=FONT_BODY_SM)
            self.icon_lbl.configure(image=self._icon_idle)

    def cget(self, key: str) -> Any:
        if key == "text":
            return self.text_lbl.cget("text")
        return super().cget(key)

    def invoke(self) -> None:
        if self.command:
            self.command()


class MainWindow(ctk.CTk):
    """Main Desktop Application Window for DATA PROTECT v3.0."""

    def __init__(
        self,
        db_path: str | None = None,
        catalog_repo: SqliteCatalogRepository | None = None,
        credential_store: KeyringCredentialStore | None = None,
        single_instance_guard: SingleInstanceGuard | None = None,
        multi_vault_service: MultiVaultService | None = None,
        auth_guard: AppAuthGuard | None = None,
        startup_manager: WindowsStartupManager | None = None,
    ) -> None:
        super().__init__()

        self.single_instance_guard = single_instance_guard
        self._is_closing = False
        self._queue_after_id: str | None = None
        self._watchdog_after_id: str | None = None
        self._active_tab = "data_protect"
        self._was_zoomed = False
        self._panic_silent = False
        self._panic_disguise_toast = False
        self._panic_source = "local_app"
        self._active_tray_flyout: TrayContextFlyout | None = None
        self._log_count = 0
        self._drawer_open = False
        self._ota_startup_checked = False
        self._active_async_tasks: set[AsyncTaskRunner] = set()

        # Database & Security Services Initialization (Dependency-Injectable for tests)
        if catalog_repo is not None:
            self.catalog_repo = catalog_repo
            self.db = catalog_repo.db
        else:
            if db_path is None:
                db_path = str(get_app_data_dir() / "backup_catalog.db")
            self.db = SqliteDatabase(db_path)
            self.catalog_repo = SqliteCatalogRepository(self.db)

        self.credential_store = credential_store or KeyringCredentialStore()
        self.auth_guard = auth_guard or AppAuthGuard()
        self.multi_vault_service = multi_vault_service or MultiVaultService()
        self.startup_manager = startup_manager or WindowsStartupManager()

        # Restore persisted settings immediately on startup
        self._restore_saved_preferences()

        # Appearance & Window Geometry (Zero-Scroll Shell 1040x680)
        ctk.set_default_color_theme("blue")
        self.title(f"DATA PROTECT v{__version__}")
        self.geometry("1040x680")
        self.minsize(940, 620)
        self.configure(fg_color=THEME_CANVAS)
        self._configure_window_icon()

        # Communication Queue & Workers
        self.event_queue: queue.Queue[Any] = queue.Queue()
        self.active_multi_vault_worker: MultiVaultWorkerThread | None = None
        self.active_inspect_worker: MultiVaultWorkerThread | None = None
        self.telegram_listener: TelegramBotListener | CloudRelayListener | None = None

        # Tailscale Watchdog tracking
        self._prev_tailscale_connected = False
        self._prev_tailscale_state: str | None = None

        # Load Zalo Vault config (without seeding fake NAS IP)
        self.zalo_config = self._load_or_init_zalo_config()
        self._sync_multi_vault_nas_context()

        # Build UI Architecture
        self._build_sidebar()
        self._build_content_area()
        self._build_lock_view()

        # System Tray (Stealth aware)
        self._init_system_tray()

        # Window lifecycle events
        self.protocol("WM_DELETE_WINDOW", self._on_window_close)
        self.bind("<Unmap>", self._on_window_unmap, add="+")

        # Populate Views & Apply Preferences
        self._reload_all_data()
        self._init_telegram_remote_control()
        self._ensure_zalo_sync_guard_on_startup()

        # Start Non-Blocking UI Queue Loop & Watchdog
        self._schedule_queue_processing()
        self._schedule_watchdog_tick()

        # Startup Authentication Gate
        if (
            self.auth_guard.config.require_auth_on_startup
            and not os.environ.get("PYTEST_CURRENT_TEST")
        ):
            self.show_lock_screen()
        else:
            self.sidebar.pack(side="left", fill="y")
            self.content_container.pack(side="right", fill="both", expand=True)
            self.switch_tab("data_protect")
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                self._request_status_inspect()
                if not self._ota_startup_checked:
                    self._ota_startup_checked = True
                    self.after(1500, self._auto_check_ota_on_unlock)

        # Minimized launch support
        is_startup_minimized = any(
            arg in sys.argv for arg in ("--minimized", "--tray", "-m", "/minimized")
        )
        if is_startup_minimized and not os.environ.get("PYTEST_CURRENT_TEST"):
            self.withdraw()
            if hasattr(self, "system_tray") and self.system_tray:
                tray_tip = (
                    "DATA PROTECT: Đang chạy ngầm"
                    if self.auth_guard.current_mode == AppAuthMode.AUTHENTICATED_REAL
                    else "DATA PROTECT: Trình Bảo Vệ Hệ Thống"
                )
                self.system_tray.update_status("IDLE", tooltip=tray_tip)

    def _restore_saved_preferences(self) -> None:
        saved_theme = self.catalog_repo.get_setting("ui_theme", "Dark") or "Dark"
        if saved_theme not in ("Dark", "Light", "System"):
            saved_theme = "Dark"
        ctk.set_appearance_mode(saved_theme)
        self._saved_theme = saved_theme

        self._minimize_to_tray = self.catalog_repo.get_setting("minimize_to_tray", "1") == "1"
        self._toast_enabled = self.catalog_repo.get_setting("windows_toast_enabled", "1") == "1"
        self._storage_mode_pref = self.catalog_repo.get_setting("storage_mode_pref", "local") or "local"
        self._zalo_offline_block = (
            self.catalog_repo.get_setting("zalo_offline_block_when_locked", "0") == "1"
        )

        auto_lock_pref = self.catalog_repo.get_setting("auto_lock_on_minimize")
        if auto_lock_pref is not None:
            want_auto_lock = auto_lock_pref == "1"
            if self.auth_guard.config.auto_lock_on_minimize != want_auto_lock:
                self.auth_guard._save_config(
                    AppSecurityConfig(
                        require_auth_on_startup=self.auth_guard.config.require_auth_on_startup,
                        auto_lock_on_minimize=want_auto_lock,
                        decoy_pin_hash=self.auth_guard.config.decoy_pin_hash,
                        decoy_salt_hex=self.auth_guard.config.decoy_salt_hex,
                        time_skew_minutes=self.auth_guard.config.time_skew_minutes,
                    )
                )

        startup_pref = self.catalog_repo.get_setting("windows_startup_enabled")
        if startup_pref is None:
            self._startup_enabled = True
            self.catalog_repo.set_setting("windows_startup_enabled", "1")
        else:
            self._startup_enabled = startup_pref == "1"
        if self._startup_enabled and not os.environ.get("PYTEST_CURRENT_TEST"):
            self.startup_manager.ensure_registered(allowed=True)

    def destroy(self) -> None:
        self._is_closing = True
        if self._active_tray_flyout is not None:
            with contextlib.suppress(Exception):
                self._active_tray_flyout.destroy()
            self._active_tray_flyout = None
        for attr in ("_queue_after_id", "_watchdog_after_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                with contextlib.suppress(Exception):
                    self.after_cancel(aid)
                setattr(self, attr, None)
        super().destroy()

    # ========================================================================
    # Layout Construction (Sidebar + Content + 36px Bottom Bar + Log Drawer)
    # ========================================================================

    def _resolve_asset_path(self, filename: str) -> Path | None:
        candidates = [
            Path(__file__).parent.parent.parent.parent / "assets" / filename,
            Path("assets") / filename,
        ]
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.insert(0, Path(sys._MEIPASS) / "assets" / filename)
        for cand in candidates:
            if cand.is_file():
                return cand
        return None

    def _configure_window_icon(self) -> None:
        if sys.platform == "win32" and not os.environ.get("PYTEST_CURRENT_TEST"):
            with contextlib.suppress(Exception):
                import ctypes

                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    "SushiTake.DataProtect.App.3"
                )

        ico = self._resolve_asset_path("icon.ico")
        if ico is not None:
            ico_str = str(ico)
            with contextlib.suppress(Exception):
                self.iconbitmap(ico_str)
                self.after(200, lambda p=ico_str: self._safe_set_icon(p))

    def _safe_set_icon(self, ico_str: str) -> None:
        if not self._is_closing:
            with contextlib.suppress(Exception):
                self.iconbitmap(ico_str)

    def _build_sidebar(self) -> None:
        self.sidebar = ctk.CTkFrame(
            self,
            fg_color=THEME_SIDEBAR,
            width=212,
            corner_radius=0,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.sidebar.pack_propagate(False)

        # 1. Brand Header (Original Logo if available, else Vector Shield)
        brand_box = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand_box.pack(fill="x", padx=14, pady=(16, 14))

        logo_file = self._resolve_asset_path("logo.png")
        brand_img: ctk.CTkImage | None = None
        if logo_file is not None:
            with contextlib.suppress(Exception):
                from PIL import Image

                pil_logo = Image.open(logo_file).convert("RGBA")
                brand_img = ctk.CTkImage(light_image=pil_logo, dark_image=pil_logo, size=(28, 28))

        self._brand_shield_icon = brand_img or get_icon("shield", size=26, accent=COLOR_INFO)
        ctk.CTkLabel(brand_box, text="", image=self._brand_shield_icon).pack(side="left", padx=(0, 8))

        title_stack = ctk.CTkFrame(brand_box, fg_color="transparent")
        title_stack.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            title_stack, text="DATA PROTECT", font=FONT_TITLE_SM, text_color=THEME_INK_PRIMARY
        ).pack(anchor="w")
        self.sidebar_version_lbl = ctk.CTkLabel(
            title_stack,
            text=f"v{__version__} Security",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
        )
        self.sidebar_version_lbl.pack(anchor="w")

        ctk.CTkFrame(self.sidebar, height=1, fg_color=THEME_BORDER_SUBTLE).pack(
            fill="x", padx=12, pady=(0, 14)
        )

        # 2. Navigation Groups
        self.nav_buttons: dict[str, SidebarNavButton] = {}

        def _add_group(header_text: str, items: list[tuple[str, str, str]], top_pad: int = 0) -> None:
            ctk.CTkLabel(
                self.sidebar,
                text=header_text,
                font=FONT_CAPTION,
                text_color=THEME_INK_MUTED,
                anchor="w",
            ).pack(fill="x", padx=16, pady=(top_pad, 6))

            def _make_cmd(target: str) -> Callable[[], None]:
                return lambda: self.switch_tab(target)

            for tab_id, icon_name, label in items:
                btn = SidebarNavButton(
                    self.sidebar,
                    icon_name=icon_name,
                    text=label,
                    command=_make_cmd(tab_id),
                )
                btn.pack(fill="x", padx=10, pady=2)
                self.nav_buttons[tab_id] = btn

        _add_group(
            "BẢO VỆ",
            [
                ("data_protect", "vault", "Két Dữ Liệu"),
                ("zalo_vault", "chat_shield", "Không Gian Zalo"),
            ],
            top_pad=0,
        )

        _add_group(
            "HỆ THỐNG",
            [
                ("connections", "network", "Kết Nối & Từ Xa"),
                ("settings", "settings", "Cài Đặt"),
            ],
            top_pad=16,
        )

        # 3. Bottom Lock & Panic Controls
        bottom_stack = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        bottom_stack.pack(side="bottom", fill="x", padx=10, pady=14)

        self._lock_btn_icon = get_icon("lock", size=15, accent="default")
        self.lock_screen_btn = ctk.CTkButton(
            bottom_stack,
            text="Khóa Màn Hình",
            image=self._lock_btn_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=36,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self.show_lock_screen,
        )
        self.lock_screen_btn.pack(fill="x", pady=(0, 8))

        self._panic_icon_idle = get_icon("alert", size=15, accent=COLOR_DANGER)
        self._panic_icon_hover = get_icon("alert", size=15, accent="white")
        self.panic_btn = ctk.CTkButton(
            bottom_stack,
            text="Protect Khẩn Cấp",
            image=self._panic_icon_idle,
            compound="left",
            font=FONT_BODY_BOLD,
            height=40,
            corner_radius=RADII.MD,
            fg_color=THEME_PANIC_IDLE_BG,
            hover_color=COLOR_DANGER,
            border_width=1,
            border_color=COLOR_DANGER,
            text_color=COLOR_DANGER,
            command=self.execute_emergency_panic_protect,
        )
        self.panic_btn.pack(fill="x")
        self.panic_btn.bind("<Enter>", self._on_panic_hover_enter, add="+")
        self.panic_btn.bind("<Leave>", self._on_panic_hover_leave, add="+")

    def _on_panic_hover_enter(self, _event: Any = None) -> None:
        self.panic_btn.configure(text_color="#FFFFFF", image=self._panic_icon_hover)

    def _on_panic_hover_leave(self, _event: Any = None) -> None:
        self.panic_btn.configure(text_color=COLOR_DANGER, image=self._panic_icon_idle)

    def _build_content_area(self) -> None:
        self.content_container = ctk.CTkFrame(self, fg_color="transparent")

        # Bottom Bar (36px) + Collapsible Log Drawer (170px) packed bottom-first
        self._build_bottom_drawer_and_bar()

        # Active Workspace Host above bottom bar
        self.workspace_host = ctk.CTkFrame(self.content_container, fg_color="transparent")
        self.workspace_host.pack(side="top", fill="both", expand=True)

        self.data_protect_view = DataProtectView(
            self.workspace_host,
            multi_vault_service=self.multi_vault_service,
            on_lock_all_jobs=lambda sync_nas: self.start_multi_vault_operation(
                "LOCK_ALL", sync_to_nas=sync_nas, exclude_zalo=True
            ),
            on_unlock_all_jobs=lambda: self.start_multi_vault_operation(
                "UNLOCK_ALL", exclude_zalo=True
            ),
            on_lock_single_job=lambda jid, sync_nas: self.start_multi_vault_operation(
                "LOCK_JOB", job_id=jid, sync_to_nas=sync_nas
            ),
            on_unlock_single_job=lambda jid: self.start_multi_vault_operation(
                "UNLOCK_JOB", job_id=jid
            ),
            on_storage_mode_changed=self._on_storage_mode_pref_changed,
            on_request_inspect=self._request_status_inspect,
            on_log=self.append_log,
        )

        self.zalo_vault_view = ZaloVaultView(
            self.workspace_host,
            multi_vault_service=self.multi_vault_service,
            on_lock_zalo=lambda sync_nas: self.start_multi_vault_operation(
                "LOCK_ZALO", sync_to_nas=sync_nas
            ),
            on_unlock_zalo=lambda: self.start_multi_vault_operation("UNLOCK_ZALO"),
            on_refresh_status=lambda _cfg: self._request_status_inspect(),
            on_log=self.append_log,
        )

        self.connections_view = ConnectionsView(
            self.workspace_host,
            credential_store=self.credential_store,
            on_save_profile=self._handle_save_nas_profile,
            on_delete_profile=self._handle_delete_nas_profile,
            on_test_nas_result=self._on_nas_test_result,
            on_test_telegram=self._handle_test_telegram,
            on_save_telegram=self._handle_save_telegram,
            on_fetch_fleet=self._handle_fetch_fleet,
            on_probe_relay=self._handle_probe_relay,
            on_remove_fleet_device=self._handle_remove_fleet_device,
            on_log=self.append_log,
        )

        self.settings_view = SettingsView(
            self.workspace_host,
            credential_store=self.credential_store,
            on_update_decoy_pin=self._handle_update_decoy_pin,
            on_get_recovery_key=lambda: get_or_create_recovery_key(
                credential_store=self.credential_store
            ),
            on_recovery_decrypt=self._handle_recovery_decrypt,
            on_toggle_startup=self._handle_toggle_startup,
            on_toggle_minimize_tray=self._handle_toggle_minimize_tray,
            on_toggle_auto_lock_minimize=self._handle_toggle_auto_lock_minimize,
            on_toggle_toast=self._handle_toggle_toast,
            on_toggle_tailscale_wipe=self._handle_toggle_tailscale_wipe,
            on_toggle_zalo_offline_block=self._handle_toggle_zalo_offline_block,
            on_change_theme=self._handle_change_theme,
            on_save_zalo_config=self._handle_save_zalo_config,
            on_vacuum_db=self._handle_vacuum_async,
            on_uninstall_app=self._handle_uninstall_app,
            on_check_ota_update=self._handle_check_ota_update,
            on_start_ota_install=self._handle_start_ota_install,
            on_log=self.append_log,
        )

        self.decoy_view = DecoyAntivirusView(
            self.workspace_host,
            on_lock_requested=self.show_lock_screen,
        )

        self.tab_views: dict[str, ctk.CTkFrame] = {
            "data_protect": self.data_protect_view,
            "zalo_vault": self.zalo_vault_view,
            "connections": self.connections_view,
            "settings": self.settings_view,
            "decoy_antivirus": self.decoy_view,
        }

    def _build_bottom_drawer_and_bar(self) -> None:
        self._chev_up = get_icon("chevron_up", size=13, accent="muted")
        self._chev_down = get_icon("chevron_down", size=13, accent="muted")

        # Bottom 36px Bar
        self.bottom_bar = ctk.CTkFrame(
            self.content_container,
            height=36,
            corner_radius=0,
            fg_color=THEME_SURFACE_BASE,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.bottom_bar.pack(side="bottom", fill="x")
        self.bottom_bar.pack_propagate(False)

        # Collapsible 170px Log Drawer (sits directly above bottom_bar when open)
        self.log_drawer = ctk.CTkFrame(
            self.content_container,
            height=170,
            corner_radius=0,
            fg_color=THEME_SURFACE_CARD,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.log_drawer.pack_propagate(False)

        drawer_hdr = ctk.CTkFrame(self.log_drawer, fg_color="transparent", height=28)
        drawer_hdr.pack(fill="x", padx=14, pady=(6, 2))
        drawer_hdr.pack_propagate(False)

        ctk.CTkLabel(
            drawer_hdr,
            text="NHẬT KÝ HỆ THỐNG",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
        ).pack(side="left")

        ctk.CTkButton(
            drawer_hdr,
            text="Thu gọn",
            image=self._chev_down,
            compound="right",
            font=FONT_CAPTION,
            width=76,
            height=22,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            text_color=THEME_INK_MUTED,
            command=self._toggle_log_drawer,
        ).pack(side="right")

        ctk.CTkButton(
            drawer_hdr,
            text="Xóa",
            font=FONT_CAPTION,
            width=48,
            height=22,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            text_color=THEME_INK_MUTED,
            command=self.clear_logs,
        ).pack(side="right", padx=(0, 6))

        self.global_log_txt = ctk.CTkTextbox(
            self.log_drawer,
            font=FONT_LOG_CONSOLE,
            fg_color=THEME_SURFACE_INSET,
            text_color=THEME_INK_SECONDARY,
            corner_radius=RADII.SM,
            wrap="word",
        )
        self.global_log_txt.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        self.global_log_txt.configure(state="disabled")

        # Bottom bar contents
        bar_inner = ctk.CTkFrame(self.bottom_bar, fg_color="transparent")
        bar_inner.pack(fill="both", expand=True, padx=16)

        self.status_dot = ctk.CTkFrame(
            bar_inner, width=8, height=8, corner_radius=4, fg_color=COLOR_SUCCESS
        )
        self.status_dot.pack(side="left", padx=(0, 8))

        self.status_summary_lbl = ctk.CTkLabel(
            bar_inner,
            text="Hệ thống sẵn sàng",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        )
        self.status_summary_lbl.pack(side="left", fill="x", expand=True)

        # Progress widgets (packed dynamically only when running)
        self.running_strip = ctk.CTkFrame(bar_inner, fg_color="transparent")
        self.bottom_progress_bar = ctk.CTkProgressBar(
            self.running_strip,
            width=150,
            height=6,
            corner_radius=3,
            progress_color=COLOR_INFO,
            fg_color=THEME_SURFACE_INSET,
        )
        self.bottom_progress_bar.pack(side="left", padx=(0, 8))
        self.bottom_progress_bar.set(0.0)

        self.bottom_progress_lbl = ctk.CTkLabel(
            self.running_strip,
            text="0% · 0.0 MB/s",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.bottom_progress_lbl.pack(side="left", padx=(0, 8))

        self.cancel_op_btn = ctk.CTkButton(
            self.running_strip,
            text="Hủy",
            font=FONT_CAPTION,
            width=52,
            height=24,
            corner_radius=RADII.XS,
            fg_color=THEME_PANIC_IDLE_BG,
            hover_color=COLOR_DANGER,
            border_width=1,
            border_color=COLOR_DANGER,
            text_color=COLOR_DANGER,
            command=self._cancel_active_operation,
        )
        self.cancel_op_btn.pack(side="left")

        # Right side of bottom bar: Disk Free + Log Toggle
        self.log_toggle_btn = ctk.CTkButton(
            bar_inner,
            text="Nhật ký (0)",
            image=self._chev_up,
            compound="right",
            font=FONT_CAPTION,
            height=24,
            width=108,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_CARD,
            text_color=THEME_INK_MUTED,
            command=self._toggle_log_drawer,
        )
        self.log_toggle_btn.pack(side="right", padx=(8, 0))

        self.disk_free_lbl = ctk.CTkLabel(
            bar_inner,
            text="Đang kiểm tra dung lượng...",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_MUTED,
        )
        self.disk_free_lbl.pack(side="right", padx=(8, 4))

    def _toggle_log_drawer(self) -> None:
        self._drawer_open = not self._drawer_open
        if self._drawer_open:
            self.log_drawer.pack(side="bottom", fill="x")
            self.log_toggle_btn.configure(
                text=f"Thu gọn ({self._log_count})",
                image=self._chev_down,
            )
        else:
            self.log_drawer.pack_forget()
            self.log_toggle_btn.configure(
                text=f"Nhật ký ({self._log_count})",
                image=self._chev_up,
            )

    def append_log(self, text: str) -> None:
        """Append a timestamped line to the shared log drawer and update bottom bar."""
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {text}"
        self._log_count += 1
        with contextlib.suppress(Exception):
            self.global_log_txt.configure(state="normal")
            self.global_log_txt.insert("end", line + "\n")
            self.global_log_txt.see("end")
            self.global_log_txt.configure(state="disabled")
            self.status_summary_lbl.configure(text=text[:78])
            if self._drawer_open:
                self.log_toggle_btn.configure(text=f"Thu gọn ({self._log_count})")
            else:
                self.log_toggle_btn.configure(text=f"Nhật ký ({self._log_count})")

    def clear_logs(self) -> None:
        self._log_count = 0
        with contextlib.suppress(Exception):
            self.global_log_txt.configure(state="normal")
            self.global_log_txt.delete("1.0", "end")
            self.global_log_txt.configure(state="disabled")
            self.log_toggle_btn.configure(
                text="Thu gọn (0)" if self._drawer_open else "Nhật ký (0)"
            )

    def _set_running_bar(self, active: bool, progress_ratio: float = 0.0, text: str = "") -> None:
        if active:
            self.disk_free_lbl.pack_forget()
            self.running_strip.pack(side="right", padx=(8, 4))
            self.status_dot.configure(fg_color=COLOR_INFO)
            self.bottom_progress_bar.set(max(0.0, min(1.0, progress_ratio)))
            if text:
                self.bottom_progress_lbl.configure(text=text)
        else:
            self.running_strip.pack_forget()
            self.disk_free_lbl.pack(side="right", padx=(8, 4))

    def _build_lock_view(self) -> None:
        self.lock_view = AppLockView(
            self,
            auth_guard=self.auth_guard,
            on_success=self._on_auth_success,
            on_cancel=self._on_auth_cancel,
        )

    # ========================================================================
    # Navigation
    # ========================================================================

    def switch_tab(self, tab_id: str) -> None:
        self._active_tab = tab_id
        for tid, view in self.tab_views.items():
            if tid == tab_id:
                view.pack(fill="both", expand=True)
                if tid in self.nav_buttons:
                    self.nav_buttons[tid].set_active(True)
            else:
                view.pack_forget()
                if tid in self.nav_buttons:
                    self.nav_buttons[tid].set_active(False)

        if tab_id in ("data_protect", "zalo_vault") and not os.environ.get("PYTEST_CURRENT_TEST"):
            self._request_status_inspect()

    # ========================================================================
    # Non-Blocking Event Queue Loop & Watchdog
    # ========================================================================

    def _has_active_background_work(self) -> bool:
        if self.active_multi_vault_worker and self.active_multi_vault_worker.is_alive():
            return True
        if self.active_inspect_worker and self.active_inspect_worker.is_alive():
            return True
        return any(t.is_alive() for t in list(self._active_async_tasks))

    def _schedule_queue_processing(self) -> None:
        if not self._is_closing:
            interval_ms = 66 if self._has_active_background_work() else 250
            self._queue_after_id = self.after(interval_ms, self._process_events)

    def _process_events(self) -> None:
        if self._is_closing:
            return
        try:
            # Prune completed async tasks
            for t in list(self._active_async_tasks):
                if not t.is_alive():
                    self._active_async_tasks.discard(t)

            count = 0
            while not self.event_queue.empty() and count < 50:
                count += 1
                event = self.event_queue.get_nowait()
                self._handle_single_event(event)
        except Exception:
            pass
        finally:
            self._schedule_queue_processing()

    def _schedule_watchdog_tick(self) -> None:
        if not self._is_closing:
            self._watchdog_after_id = self.after(10_000, self._on_watchdog_tick)

    def _on_watchdog_tick(self) -> None:
        if self._is_closing:
            return
        try:
            should_probe = (
                self.zalo_config.auto_wipe_on_tailscale_drop
                or self._active_tab in ("data_protect", "zalo_vault")
            )
            if (
                should_probe
                and not (self.active_multi_vault_worker and self.active_multi_vault_worker.is_alive())
                and not os.environ.get("PYTEST_CURRENT_TEST")
            ):
                self._request_status_inspect()
        finally:
            self._schedule_watchdog_tick()

    def _handle_single_event(self, event: Any) -> None:
        if isinstance(event, ProgressEvent):
            ratio = (event.bytes_processed / max(1, event.total_bytes)) if event.total_bytes else 0.0
            pct = int(ratio * 100)
            speed_txt = format_speed(event.current_speed_mbps * 1024 * 1024)
            eta_txt = format_eta(event.eta_seconds)
            metrics = (
                f"{pct}% · {speed_txt} · {eta_txt}"
                if event.current_speed_mbps > 0
                else f"{pct}% · {event.current_phase}"
            )
            self._set_running_bar(True, progress_ratio=ratio, text=metrics)
            self.status_summary_lbl.configure(text=event.current_file_path[:78])

        elif isinstance(event, VaultSnapshotEvent):
            self.active_inspect_worker = None
            self.data_protect_view.refresh_jobs_list(
                jobs=event.jobs,
                vault_sizes=event.vault_sizes,
            )
            zalo_job = next((j for j in event.jobs if j.job_id == "job_zalo_default"), None)
            z_size = event.vault_sizes.get("job_zalo_default", 0)
            self.zalo_vault_view.apply_snapshot(
                zalo_job=zalo_job,
                zalo_status=event.zalo_status,
                vault_size=z_size,
                partition_stats=event.partition_stats,
            )
            if event.disk_free_bytes > 0:
                drive_label = self._get_vault_drive_label(zalo_job.vault_file_path if zalo_job else "")
                self.disk_free_lbl.configure(
                    text=f"{drive_label}: trống {format_bytes(event.disk_free_bytes)}"
                )
            if event.zalo_status is not None:
                self._evaluate_tailscale_watchdog(event.zalo_status)

        elif isinstance(event, RecoveryUnlockResult):
            self.active_multi_vault_worker = None
            self._set_running_bar(False)
            self.settings_view.show_recovery_result(event)
            if event.ok:
                self.status_dot.configure(fg_color=COLOR_SUCCESS)
                self.append_log(f"[Khôi Phục Khẩn Cấp] ✓ {event.message}")
            else:
                self.status_dot.configure(fg_color=COLOR_DANGER)
                self.append_log(f"[Khôi Phục Khẩn Cấp] ✕ {event.message}")

        elif isinstance(event, AsyncTaskResult):
            self._handle_async_task_result(event)

        elif isinstance(event, MultiVaultJobReport):
            self._handle_multi_vault_report(event)

    def _get_vault_drive_label(self, vault_path: str) -> str:
        if vault_path and len(vault_path) >= 2 and vault_path[1] == ":":
            return f"Ổ {vault_path[0].upper()}"
        return "Ổ D" if Path("D:/").exists() else "Ổ C"

    def _handle_async_task_result(self, res: AsyncTaskResult) -> None:
        if res.task_name == "vacuum_db":
            self.status_dot.configure(fg_color=COLOR_SUCCESS if res.ok else COLOR_DANGER)
            self.settings_view.show_vacuum_result(res.ok, res.message)
            self.append_log(f"[Cơ Sở Dữ Liệu] {res.message}")
        elif res.task_name == "test_telegram":
            self.status_dot.configure(fg_color=COLOR_SUCCESS if res.ok else COLOR_DANGER)
            self.connections_view.show_test_result(res.ok, res.message)
            self.append_log(f"[Telegram] {res.message}")
        elif res.task_name == "sync_relay_config":
            self.status_dot.configure(fg_color=COLOR_SUCCESS if res.ok else COLOR_DANGER)
            if isinstance(res.payload, RelayConfigSyncResult):
                self.connections_view.show_sync_result(res.payload)
                self.append_log(f"[Cloud Relay] {res.payload.message}")
            else:
                self.append_log(f"[Cloud Relay] {res.message}")
        elif res.task_name == "probe_relay":
            self.status_dot.configure(fg_color=COLOR_SUCCESS if res.ok else COLOR_DANGER)
            if isinstance(res.payload, RelayHealthResult):
                self.connections_view.show_probe_result(res.payload)
                self.append_log(f"[Cloud Relay] {res.payload.message}")
                if res.payload.ok:
                    self.catalog_repo.set_setting("telegram_legacy_cleanup_ids", "")
            else:
                self.append_log(f"[Cloud Relay] {res.message}")
        elif res.task_name == "fetch_fleet":
            self.status_dot.configure(fg_color=COLOR_SUCCESS if res.ok else COLOR_DANGER)
            devices = res.payload if isinstance(res.payload, list) else []
            self.connections_view.update_fleet_devices(
                devices,
                error_msg="" if res.ok else res.message,
            )
        elif res.task_name == "remove_fleet":
            relay_url = ""
            relay_secret = ""
            device_id = ""
            is_self = False
            if isinstance(res.payload, tuple):
                if len(res.payload) >= 2:
                    relay_url = str(res.payload[0])
                    relay_secret = str(res.payload[1])
                if len(res.payload) >= 3:
                    device_id = str(res.payload[2])
                if len(res.payload) >= 4:
                    is_self = bool(res.payload[3])

            if is_self:
                if res.ok:
                    disconnect_msg = (
                        f"✓ Đã gỡ '{device_id}' (Máy này) và ngắt kết nối Cloud Relay."
                    )
                    self.connections_view.mark_local_device_disconnected(
                        device_id,
                        disconnect_msg,
                        is_warning=False,
                    )
                    self.status_dot.configure(fg_color=COLOR_SUCCESS)
                    self.append_log(f"[Cloud Relay] {disconnect_msg}")
                    if relay_url and relay_secret:
                        self._handle_fetch_fleet(relay_url, relay_secret)
                else:
                    disconnect_msg = (
                        f"⚠️ Đã ngắt kết nối máy này khỏi App. ({res.message})"
                    )
                    self.connections_view.mark_local_device_disconnected(
                        device_id,
                        disconnect_msg,
                        is_warning=True,
                    )
                    self.status_dot.configure(fg_color=COLOR_WARNING)
                    self.append_log(f"[Cloud Relay] {disconnect_msg}")
            else:
                if res.ok:
                    self.status_dot.configure(fg_color=COLOR_SUCCESS)
                    self.connections_view.left_status_lbl.configure(
                        text=f"✓ {res.message}",
                        text_color=COLOR_SUCCESS,
                    )
                    self.append_log(f"[Cloud Relay] {res.message}")
                    if relay_url and relay_secret:
                        self._handle_fetch_fleet(relay_url, relay_secret)
                else:
                    self.status_dot.configure(fg_color=COLOR_DANGER)
                    self.connections_view.left_status_lbl.configure(
                        text=f"✕ {res.message}",
                        text_color=COLOR_DANGER,
                    )
                    self.append_log(f"[Cloud Relay] {res.message}")
        elif res.task_name == "toggle_zalo_offline_block" and res.message:
            self.append_log(f"[Cài Đặt] {res.message}")

    def _handle_multi_vault_report(self, event: MultiVaultJobReport) -> None:
        self.active_multi_vault_worker = None
        self._set_running_bar(False)
        self.data_protect_view.set_busy(False)
        self.zalo_vault_view.set_busy(False)

        if not os.environ.get("PYTEST_CURRENT_TEST"):
            self._request_status_inspect()
        else:
            self.data_protect_view.refresh_jobs_list()

        if event.success:
            self.status_dot.configure(fg_color=COLOR_SUCCESS)
            if event.operation == "PANIC_LOCK":
                msg = f"Hoàn tất Khóa Khẩn Cấp ({event.jobs_processed} mục) trong {event.duration_seconds:.1f}s."
                self.append_log(f"[Khẩn Cấp] ✓ {msg}")
                if not self._panic_silent:
                    done_toast = (
                        "Đã quét & bảo vệ hệ thống an toàn (0 mối đe dọa)."
                        if self._panic_disguise_toast
                        else "Hoàn thành bảo vệ toàn bộ Dữ liệu và Zalo."
                    )
                    self._send_toast_async("DATA PROTECT", done_toast)
                self._dispatch_panic_telegram_report(
                    success=True,
                    jobs_processed=event.jobs_processed,
                    duration=event.duration_seconds,
                    error_msg=None,
                )
                if hasattr(self, "system_tray") and self.system_tray:
                    done_tip = (
                        "DATA PROTECT: Hệ thống an toàn"
                        if (self._panic_silent or self._panic_disguise_toast)
                        else "DATA PROTECT: Hoàn thành bảo vệ"
                    )
                    self.system_tray.update_status("IDLE", tooltip=done_tip)
                self._panic_silent = False
                self._panic_disguise_toast = False
                if not os.environ.get("PYTEST_CURRENT_TEST"):
                    self.after(1500, self._exit_application)
            elif event.operation in ("LOCK_ZALO", "UNLOCK_ZALO"):
                op_name = "Khóa Zalo" if event.operation == "LOCK_ZALO" else "Mở Khóa Zalo"
                self.append_log(f"[Không Gian Zalo] ✓ Hoàn tất {op_name} ({event.duration_seconds:.1f}s).")
                self._send_toast_async("DATA PROTECT", f"Đã hoàn thành {op_name}")
                if hasattr(self, "system_tray") and self.system_tray:
                    self.system_tray.update_status("IDLE", tooltip=f"DATA PROTECT: {op_name} xong")
            else:
                op_name = "Khóa" if event.operation == "LOCK" else "Khôi phục"
                self.append_log(
                    f"[Két Dữ Liệu] ✓ Hoàn tất {op_name} {event.jobs_processed} mục ({event.duration_seconds:.1f}s)."
                )
                self._send_toast_async("DATA PROTECT", f"Đã hoàn thành {op_name} dữ liệu")
                if hasattr(self, "system_tray") and self.system_tray:
                    self.system_tray.update_status("IDLE", tooltip="DATA PROTECT: Sẵn sàng")
        else:
            self.status_dot.configure(fg_color=COLOR_DANGER)
            err = event.error_message or "Thao tác không hoàn tất."
            if event.operation == "PANIC_LOCK":
                self.append_log(f"[Khẩn Cấp] ✕ {err}")
                if not self._panic_silent:
                    fail_toast = (
                        "Không thể hoàn tất tác vụ kiểm tra hệ thống."
                        if self._panic_disguise_toast
                        else f"Bảo vệ dữ liệu gặp sự cố: {err}"
                    )
                    self._send_toast_async("DATA PROTECT", fail_toast)
                self._dispatch_panic_telegram_report(
                    success=False,
                    jobs_processed=event.jobs_processed,
                    duration=event.duration_seconds,
                    error_msg=err,
                )
                if hasattr(self, "system_tray") and self.system_tray:
                    fail_tip = (
                        "DATA PROTECT: Trình Bảo Vệ Hệ Thống"
                        if (self._panic_silent or self._panic_disguise_toast)
                        else "DATA PROTECT: Khóa khẩn cấp gặp lỗi"
                    )
                    self.system_tray.update_status("ERROR", tooltip=fail_tip)
                if not self._panic_silent and not self._panic_disguise_toast:
                    with contextlib.suppress(Exception):
                        self.deiconify()
                        self.lift()
                self._panic_silent = False
                self._panic_disguise_toast = False
            elif event.operation in ("LOCK_ZALO", "UNLOCK_ZALO"):
                self.append_log(f"[Không Gian Zalo] ✕ {err}")
                self._send_toast_async("DATA PROTECT", f"Lỗi: {err}")
                if hasattr(self, "system_tray") and self.system_tray:
                    self.system_tray.update_status("ERROR", tooltip="DATA PROTECT: Gặp lỗi")
            else:
                self.append_log(f"[Két Dữ Liệu] ✕ {err}")
                self._send_toast_async("DATA PROTECT", f"Lỗi: {err}")
                if hasattr(self, "system_tray") and self.system_tray:
                    self.system_tray.update_status("ERROR", tooltip="DATA PROTECT: Gặp lỗi")

    def _dispatch_panic_telegram_report(
        self,
        success: bool,
        jobs_processed: int,
        duration: float,
        error_msg: str | None,
    ) -> None:
        listener = self.telegram_listener
        if not listener:
            return
        bot_token = getattr(listener, "bot_token", "")
        chat_id = getattr(listener, "allowed_chat_id", "")
        dev_name = getattr(listener, "device_name", "PC")
        if not bot_token and not isinstance(listener, CloudRelayListener):
            return

        is_remote = self._panic_source == "remote_telegram"
        is_stealth_tray = self._panic_source == "local_tray_stealth"
        if is_remote:
            src_line = "● Nguồn lệnh: Điều khiển từ xa qua Telegram\n"
        elif is_stealth_tray:
            src_line = "● Nguồn lệnh: Nút Chạy Protect khẩn cấp ở khay Taskbar (chế độ Khóa)\n"
        else:
            src_line = "● Nguồn lệnh: Thao tác trực tiếp trên ứng dụng\n"
        if success:
            hdr_title = (
                "DATA PROTECT - HOÀN TẤT KHÓA KHẨN CẤP TỪ XA"
                if is_remote
                else "DATA PROTECT - HOÀN TẤT KHÓA KHẨN CẤP TRÊN APP"
            )
            msg = (
                f"✅ <b>{hdr_title}</b>\n\n"
                f"● Thiết bị: <b>[{dev_name}]</b>\n"
                f"{src_line}"
                f"● Đã khóa an toàn {jobs_processed} mục ({duration:.1f}s).\n"
                "● Dữ liệu trên PC đã làm trắng hoàn toàn.\n"
                "● Ứng dụng đã tự động đóng an toàn."
            )
        else:
            hdr_fail = (
                "DATA PROTECT - KHÓA KHẨN CẤP TỪ XA THẤT BẠI"
                if is_remote
                else "DATA PROTECT - KHÓA KHẨN CẤP TRÊN APP THẤT BẠI"
            )
            msg = (
                f"❌ <b>{hdr_fail}</b>\n\n"
                f"● Thiết bị: <b>[{dev_name}]</b>\n"
                f"{src_line}"
                f"● Lỗi: {error_msg}\n"
                "● Dữ liệu gốc trên PC được giữ nguyên an toàn."
            )

        def _send() -> None:
            with contextlib.suppress(Exception):
                if isinstance(listener, CloudRelayListener):
                    listener.send_report_via_relay(msg)
                elif bot_token and chat_id:
                    notifier = SystemNotifier(credential_store=self.credential_store)
                    notifier.send_telegram(bot_token=bot_token, chat_id=chat_id, message=msg)

        if os.environ.get("PYTEST_CURRENT_TEST"):
            _send()
        else:
            threading.Thread(target=_send, daemon=True).start()

    # ========================================================================
    # Background Operations (MultiVaultWorkerThread & AsyncTaskRunner)
    # ========================================================================

    def _run_async_task(self, task_name: str, fn: Callable[[], Any]) -> None:
        runner = AsyncTaskRunner(event_queue=self.event_queue, task_name=task_name, fn=fn)
        self._active_async_tasks.add(runner)
        runner.start()

    def _request_status_inspect(self) -> None:
        if self.active_inspect_worker and self.active_inspect_worker.is_alive():
            return
        if self.active_multi_vault_worker and self.active_multi_vault_worker.is_alive():
            return
        self.active_inspect_worker = MultiVaultWorkerThread(
            event_queue=self.event_queue,
            service=self.multi_vault_service,
            action="INSPECT_STATUS",
            zalo_config=self.zalo_config,
            catalog_repo=self.catalog_repo,
        )
        self.active_inspect_worker.start()

    def start_multi_vault_operation(
        self,
        action: str,
        job_id: str | None = None,
        sync_to_nas: bool = False,
        exclude_zalo: bool = False,
        vault_file_path: str = "",
        recovery_key: str = "",
        target_override_dir: str | None = None,
        allow_elevation: bool = True,
    ) -> None:
        if self.active_multi_vault_worker and self.active_multi_vault_worker.is_alive():
            self.append_log("[Cảnh báo] Đang có tác vụ bảo vệ khác chạy, vui lòng đợi hoặc bấm Hủy.")
            return

        self.data_protect_view.set_busy(True)
        self.zalo_vault_view.set_busy(True)
        self._set_running_bar(True, progress_ratio=0.05, text=f"Đang xử lý ({action})...")
        if hasattr(self, "system_tray") and self.system_tray and action != "PANIC_LOCK":
            self.system_tray.update_status("RUNNING", tooltip="DATA PROTECT: Đang xử lý dữ liệu...")

        self.active_multi_vault_worker = MultiVaultWorkerThread(
            event_queue=self.event_queue,
            service=self.multi_vault_service,
            action=action,
            job_id=job_id,
            sync_to_nas=sync_to_nas,
            exclude_zalo=exclude_zalo,
            zalo_config=self.zalo_config,
            catalog_repo=self.catalog_repo,
            vault_file_path=vault_file_path,
            recovery_key=recovery_key,
            target_override_dir=target_override_dir,
            allow_elevation=allow_elevation,
        )
        self.active_multi_vault_worker.start()

    def _cancel_active_operation(self) -> None:
        if self.active_multi_vault_worker and self.active_multi_vault_worker.is_alive():
            self.active_multi_vault_worker.cancel()
            self.append_log("[Điều khiển] Đã gửi yêu cầu hủy tác vụ ngay lập tức...")
            self.status_summary_lbl.configure(text="Đang hủy thao tác an toàn...")

    def _send_toast_async(self, title: str, message: str) -> None:
        if not self._toast_enabled:
            return

        def _do() -> None:
            notifier = SystemNotifier(credential_store=self.credential_store)
            notifier.send_windows_toast(title, message)

        threading.Thread(target=_do, daemon=True).start()

    def execute_emergency_panic_protect(
        self,
        silent: bool = False,
        source: str = "local_app",
        disguise_toast: bool = False,
    ) -> None:
        """1-Click Emergency Panic Protect: locks all data & Zalo, wipes PC, and exits."""
        self._panic_silent = silent
        self._panic_source = source
        self._panic_disguise_toast = disguise_toast
        self.append_log("[Khẩn Cấp] Kích hoạt Protect Khẩn Cấp: Đang khóa toàn bộ dữ liệu...")

        with contextlib.suppress(Exception):
            self._was_zoomed = self.state() == "zoomed"
        with contextlib.suppress(Exception):
            self.withdraw()

        if hasattr(self, "system_tray") and self.system_tray:
            tooltip = (
                "DATA PROTECT: Đang quét & bảo vệ hệ thống..."
                if (silent or disguise_toast)
                else "DATA PROTECT: Đang bảo vệ toàn bộ Dữ liệu và Zalo..."
            )
            self.system_tray.update_status("RUNNING", tooltip=tooltip)

        if not silent:
            start_toast = (
                "Đang chạy quét & bảo vệ toàn diện hệ thống..."
                if disguise_toast
                else "Bắt đầu chạy Bảo vệ toàn bộ Dữ liệu và Zalo"
            )
            self._send_toast_async("DATA PROTECT", start_toast)

        allow_elevation = not (
            silent
            or disguise_toast
            or source == "remote_telegram"
            or self.auth_guard.current_mode != AppAuthMode.AUTHENTICATED_REAL
        )
        self.start_multi_vault_operation(action="PANIC_LOCK", allow_elevation=allow_elevation)

    # ========================================================================
    # Auth Gate, Stealth Mode & Minimize Handling
    # ========================================================================

    def show_lock_screen(self) -> None:
        self.auth_guard.lock()
        if hasattr(self, "system_tray") and self.system_tray:
            self.system_tray.set_auth_mode(AppAuthMode.LOCKED)
        if hasattr(self, "sidebar"):
            self.sidebar.pack_forget()
        if hasattr(self, "content_container"):
            self.content_container.pack_forget()
        for v in getattr(self, "tab_views", {}).values():
            v.pack_forget()
        self.title("DATA PROTECT")
        if hasattr(self, "lock_view"):
            self.lock_view.reset()
            self.lock_view.pack(fill="both", expand=True)
            self.lock_view.focus_entry()

    def _on_auth_success(self, mode: AppAuthMode) -> None:
        if hasattr(self, "lock_view"):
            self.lock_view.pack_forget()
        if hasattr(self, "system_tray") and self.system_tray:
            self.system_tray.set_auth_mode(mode)

        if mode == AppAuthMode.AUTHENTICATED_REAL:
            self.title(f"DATA PROTECT v{__version__}")
            self.decoy_view.pack_forget()
            self.workspace_host.pack_forget()
            self.bottom_bar.pack(side="bottom", fill="x")
            if self._drawer_open:
                self.log_drawer.pack(side="bottom", fill="x")
            self.workspace_host.pack(side="top", fill="both", expand=True)
            self.sidebar.pack(side="left", fill="y")
            self.content_container.pack(side="right", fill="both", expand=True)
            self.switch_tab("data_protect")
            self.deiconify()
            self.lift()
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                self._request_status_inspect()
                if not self._ota_startup_checked:
                    self._ota_startup_checked = True
                    self.after(1500, self._auto_check_ota_on_unlock)
        elif mode == AppAuthMode.DECOY_ANTIVIRUS:
            self.title("DATA PROTECT - Endpoint Anti-Ransomware & Real-Time Shield")
            self.sidebar.pack_forget()
            self.content_container.pack(side="right", fill="both", expand=True)
            self.bottom_bar.pack_forget()
            self.log_drawer.pack_forget()
            for v in self.tab_views.values():
                v.pack_forget()
            self.decoy_view.pack(fill="both", expand=True)
            self.deiconify()
            self.lift()

    def _on_auth_cancel(self) -> None:
        self._exit_application()

    def _on_window_unmap(self, event: Any = None) -> None:
        if event is not None and getattr(event, "widget", None) is not self:
            return
        if self._is_closing or os.environ.get("PYTEST_CURRENT_TEST"):
            return
        with contextlib.suppress(Exception):
            if (
                self.state() == "iconic"
                and self.auth_guard.config.auto_lock_on_minimize
                and self.auth_guard.current_mode != AppAuthMode.LOCKED
            ):
                self.show_lock_screen()

    # ========================================================================
    # Zalo & Tailscale Watchdog
    # ========================================================================

    def _load_or_init_zalo_config(self) -> ZaloVaultConfig:
        existing = self.catalog_repo.get_zalo_vault_config()
        if existing is not None:
            return existing
        profiles = self.catalog_repo.list_profiles()
        default_prof_id = profiles[0].profile_id if profiles else ""
        detected = ZaloVaultService.detect_default_paths(nas_profile_id=default_prof_id)
        self.catalog_repo.save_zalo_vault_config(detected)
        return detected

    def _evaluate_tailscale_watchdog(self, status: ZaloVaultStatus) -> None:
        ts = status.tailscale
        prev_was_running = self._prev_tailscale_connected or (self._prev_tailscale_state == "Running")
        now_dropped = (not ts.is_connected) and (
            ts.backend_state in ("Stopped", "Disconnected", "NeedsLogin", "NoState")
        )

        if (
            self.zalo_config.auto_wipe_on_tailscale_drop
            and prev_was_running
            and now_dropped
            and not status.is_local_clean
            and not (self.active_multi_vault_worker and self.active_multi_vault_worker.is_alive())
        ):
            self.append_log(
                "[Watchdog] Phát hiện Tailscale ngắt kết nối! Tự động khóa & làm trắng Zalo cục bộ..."
            )
            self.start_multi_vault_operation("LOCK_ZALO", sync_to_nas=False)

        self._prev_tailscale_connected = ts.is_connected
        self._prev_tailscale_state = ts.backend_state

    # ========================================================================
    # NAS, Connections, Settings & Persistence Callbacks
    # ========================================================================

    def _get_or_init_stable_device_id(self) -> str:
        """Return persistent per-machine `device_id` so renaming never duplicates Fleet/NAS."""
        stable_id = (self.catalog_repo.get_setting("telegram_stable_device_id", "") or "").strip()
        if stable_id:
            return stable_id

        legacy_id = (self.catalog_repo.get_setting("telegram_device_id", "") or "").strip()
        stable_id = generate_stable_device_id()
        self.catalog_repo.set_setting("telegram_stable_device_id", stable_id)
        self.catalog_repo.set_setting("telegram_device_id", stable_id)

        if legacy_id and legacy_id != stable_id:
            cleanup_list = [legacy_id]
            if legacy_id == "pc_viet_tri":
                cleanup_list.append("pc_viettri")
            self.catalog_repo.set_setting("telegram_legacy_cleanup_ids", ",".join(cleanup_list))
        return stable_id

    def _get_legacy_cleanup_ids(self) -> tuple[str, ...]:
        raw = (self.catalog_repo.get_setting("telegram_legacy_cleanup_ids", "") or "").strip()
        if not raw:
            return ()
        return tuple(part.strip() for part in raw.split(",") if part.strip())

    def _sync_multi_vault_nas_context(self) -> None:
        profiles = self.catalog_repo.list_profiles()
        active_prof: NasProfile | None = None
        if self.zalo_config.nas_profile_id:
            active_prof = next(
                (p for p in profiles if p.profile_id == self.zalo_config.nas_profile_id),
                None,
            )
        if active_prof is None and profiles:
            active_prof = profiles[0]

        dev_id = self._get_or_init_stable_device_id()
        self.multi_vault_service.set_nas_context(
            nas_profile=active_prof,
            credential_store=self.credential_store,
            device_id=dev_id,
        )
        self.multi_vault_service.set_zalo_skip_browser_cache(self.zalo_config.skip_browser_cache)
        if hasattr(self.multi_vault_service, "set_zalo_offline_block_when_locked"):
            self.multi_vault_service.set_zalo_offline_block_when_locked(
                self._zalo_offline_block, apply_immediately=False
            )

    def _on_storage_mode_pref_changed(self, sync_nas: bool) -> None:
        self._storage_mode_pref = "nas" if sync_nas else "local"
        self.catalog_repo.set_setting("storage_mode_pref", self._storage_mode_pref)

    def _on_nas_test_result(self, profile: NasProfile, result: ConnectionTestResult) -> None:
        if result.ok:
            cap = (
                f" · Dung lượng trống: {format_bytes(result.free_space_bytes)}"
                if result.free_space_bytes is not None
                else ""
            )
            self.append_log(
                f"[NAS] Kết nối {profile.name} ({profile.protocol.value}) thành công: {result.latency_ms:.1f} ms{cap}."
            )
        else:
            self.append_log(f"[NAS] Lỗi kết nối {profile.name}: {result.message}")

    def _handle_save_nas_profile(self, profile: NasProfile, password: str) -> None:
        self.catalog_repo.save_profile(profile)
        if password:
            self.credential_store.save_password(DEFAULT_SERVICE_NAME, profile.credential_key, password)

        updated_zalo_cfg = replace(self.zalo_config, nas_profile_id=profile.profile_id)
        self.zalo_config = updated_zalo_cfg
        self.catalog_repo.save_zalo_vault_config(updated_zalo_cfg)
        self._sync_multi_vault_nas_context()
        self._reload_all_data(selected_profile_id=profile.profile_id)
        self.append_log(f"[NAS] Đã lưu hồ sơ '{profile.name}' ({profile.host}).")

    def _handle_delete_nas_profile(self, profile_id: str) -> None:
        success = self.catalog_repo.delete_profile(profile_id)
        if success:
            self.append_log(f"[NAS] Đã xóa hồ sơ NAS '{profile_id}'.")
            self._sync_multi_vault_nas_context()
            self._reload_all_data()
        else:
            self.append_log("[NAS] Không thể xóa hồ sơ vì đang được tham chiếu.")

    def _handle_test_telegram(
        self,
        token: str,
        chat_id: str,
        relay_url: str = "",
        relay_secret: str = "",
        device_name: str = "",
    ) -> None:
        resolved_name = (device_name or "").strip() or (
            self.catalog_repo.get_setting("telegram_device_name", "") or get_default_device_name()
        )
        dev_id = self._get_or_init_stable_device_id()

        def _do() -> tuple[bool, None, str]:
            test_text = (
                f"🛡️ <b>DATA PROTECT v{__version__}</b>\n"
                f"Thiết bị: <b>[{resolved_name}]</b>\n"
                "Kết nối điều khiển từ xa hoạt động bình thường!"
            )
            if relay_url and relay_secret and not (token and chat_id):
                ok_rel, rel_msg = send_relay_report_once(
                    relay_url=relay_url,
                    relay_secret=relay_secret,
                    device_id=dev_id,
                    device_name=resolved_name,
                    message=test_text,
                )
                return ok_rel, None, rel_msg

            notifier = SystemNotifier(credential_store=self.credential_store)
            ok = notifier.send_telegram(
                bot_token=token,
                chat_id=chat_id,
                message=test_text,
            )
            msg = (
                "✓ Đã gửi tin nhắn thử nghiệm thành công."
                if ok
                else "✕ Không thể gửi tin nhắn. Kiểm tra Bot Token và Chat ID."
            )
            return ok, None, msg

        self._run_async_task("test_telegram", _do)

    def _init_telegram_remote_control(self) -> None:
        tele_enabled = self.catalog_repo.get_setting("telegram_remote_enabled", "0") == "1"
        tele_chat_id = self.catalog_repo.get_setting("telegram_chat_id", "") or ""
        default_name = get_default_device_name()
        tele_device_name = (
            self.catalog_repo.get_setting("telegram_device_name", "") or ""
        ).strip() or default_name
        tele_relay_url = self.catalog_repo.get_setting("telegram_relay_url", "") or ""
        tele_token = self.credential_store.get_password("telegram_bot", "bot_token") or ""
        tele_relay_secret = self.credential_store.get_password("telegram_bot", "relay_secret") or ""
        stable_dev_id = self._get_or_init_stable_device_id()

        self.connections_view.load_telegram_settings(
            tele_token,
            tele_chat_id,
            tele_enabled,
            device_name=tele_device_name,
            relay_url=tele_relay_url,
            relay_secret=tele_relay_secret,
            current_device_id=stable_dev_id,
        )
        has_relay = bool(tele_relay_url and tele_relay_secret)
        has_direct = bool(tele_token and tele_chat_id)
        if tele_enabled and (has_relay or has_direct):
            self._start_telegram_listener(
                token=tele_token,
                chat_id=tele_chat_id,
                device_name=tele_device_name,
                relay_url=tele_relay_url,
                relay_secret=tele_relay_secret,
            )

    def _handle_save_telegram(
        self,
        token: str,
        chat_id: str,
        enabled: bool,
        device_name: str = "",
        relay_url: str = "",
        relay_secret: str = "",
    ) -> None:
        resolved_name = (device_name or "").strip() or get_default_device_name()
        dev_id = self._get_or_init_stable_device_id()
        self.connections_view._current_device_id = dev_id

        if token:
            self.credential_store.save_password("telegram_bot", "bot_token", token)
        else:
            with contextlib.suppress(Exception):
                self.credential_store.delete_password("telegram_bot", "bot_token")

        if relay_secret:
            self.credential_store.save_password("telegram_bot", "relay_secret", relay_secret)

        self.catalog_repo.set_setting("telegram_chat_id", chat_id)
        self.catalog_repo.set_setting("telegram_remote_enabled", "1" if enabled else "0")
        self.catalog_repo.set_setting("telegram_device_name", resolved_name)
        self.catalog_repo.set_setting("telegram_device_id", dev_id)
        self.catalog_repo.set_setting("telegram_relay_url", relay_url)

        self._sync_multi_vault_nas_context()

        has_relay = bool(relay_url and relay_secret)
        has_direct = bool(token and chat_id)
        if enabled and (has_relay or has_direct):
            self._start_telegram_listener(
                token=token,
                chat_id=chat_id,
                device_name=resolved_name,
                relay_url=relay_url,
                relay_secret=relay_secret,
                rejoin_on_start=True,
            )
            mode_str = f"Cloud Relay ({relay_url})" if relay_url else "1 Máy tính (Trực tiếp)"
            self.append_log(
                f"[Telegram] Đã lưu & bật điều khiển từ xa ({mode_str}) cho '{resolved_name}'."
            )

            if has_relay:
                if token and chat_id:
                    def _sync_worker() -> tuple[bool, RelayConfigSyncResult, str]:
                        res = sync_config_to_worker(
                            relay_url=relay_url,
                            relay_secret=relay_secret,
                            bot_token=token,
                            chat_id=chat_id,
                            device_name=resolved_name,
                        )
                        return res.ok, res, res.message

                    self._run_async_task("sync_relay_config", _sync_worker)

                self._handle_probe_relay(relay_url, relay_secret, resolved_name, rejoin=True)
        else:
            self._stop_telegram_listener()
            self.append_log("[Telegram] Đã tắt điều khiển từ xa qua Telegram.")

    def _handle_probe_relay(
        self,
        relay_url: str,
        relay_secret: str,
        device_name: str = "",
        rejoin: bool = False,
    ) -> None:
        resolved_name = (device_name or "").strip() or (
            self.catalog_repo.get_setting("telegram_device_name", "") or get_default_device_name()
        )
        dev_id = self._get_or_init_stable_device_id()
        cleanup_ids = self._get_legacy_cleanup_ids()

        def _do() -> tuple[bool, RelayHealthResult, str]:
            import inspect

            probe_fn: Any = probe_relay_health
            sig = inspect.signature(probe_fn)
            probe_kwargs: dict[str, Any] = {
                "relay_url": relay_url,
                "relay_secret": relay_secret,
                "register_device_id": dev_id,
                "register_device_name": resolved_name,
                "cleanup_device_ids": cleanup_ids,
            }
            if "rejoin" in sig.parameters:
                probe_kwargs["rejoin"] = rejoin
            res: RelayHealthResult = probe_fn(**probe_kwargs)
            return res.ok, res, res.message

        self._run_async_task("probe_relay", _do)

    def _handle_fetch_fleet(self, relay_url: str, relay_secret: str) -> None:
        def _do() -> tuple[bool, list[Any], str]:
            devices = fetch_fleet_devices(relay_url=relay_url, relay_secret=relay_secret)
            return True, devices, ""

        self._run_async_task("fetch_fleet", _do)

    def _handle_remove_fleet_device(self, relay_url: str, relay_secret: str, device_id: str) -> None:
        is_self = device_id == self._get_or_init_stable_device_id()
        if is_self:
            self._stop_telegram_listener()
            self.catalog_repo.set_setting("telegram_remote_enabled", "0")

        def _do() -> tuple[bool, tuple[str, str, str, bool], str]:
            detailed_fn = getattr(_relay_mod, "remove_fleet_device_detailed", None)
            if callable(detailed_fn):
                res = detailed_fn(
                    relay_url=relay_url,
                    relay_secret=relay_secret,
                    device_id=device_id,
                )
                ok = bool(getattr(res, "ok", False))
                msg = str(
                    getattr(res, "message", "")
                    or (
                        f"Đã xóa thiết bị '{device_id}' khỏi Cloud Relay."
                        if ok
                        else f"Không thể xóa thiết bị '{device_id}'."
                    )
                )
            else:
                ok = remove_fleet_device(
                    relay_url=relay_url, relay_secret=relay_secret, device_id=device_id
                )
                msg = (
                    f"Đã xóa thiết bị '{device_id}' khỏi Cloud Relay."
                    if ok
                    else f"Không thể xóa thiết bị '{device_id}'."
                )
            return ok, (relay_url, relay_secret, device_id, is_self), msg

        self._run_async_task("remove_fleet", _do)

    def _handle_remote_device_revoked(self) -> None:
        """Handle remote device revocation signal from Cloud Relay (/may removal)."""
        if self._is_closing:
            return
        dev_id = self._get_or_init_stable_device_id()
        self._stop_telegram_listener()
        self.catalog_repo.set_setting("telegram_remote_enabled", "0")
        msg = "⚠️ Thiết bị đã được gỡ từ xa qua Telegram; đã tự động ngắt kết nối Cloud Relay."
        self.connections_view.mark_local_device_disconnected(
            dev_id,
            msg,
            is_warning=True,
        )
        self.status_dot.configure(fg_color=COLOR_WARNING)
        self.append_log(
            "[Cloud Relay] Thiết bị đã được gỡ từ xa qua Telegram; đã ngắt kết nối tự động."
        )

    def _start_telegram_listener(
        self,
        token: str,
        chat_id: str,
        device_name: str = "",
        relay_url: str = "",
        relay_secret: str = "",
        rejoin_on_start: bool = False,
    ) -> None:
        self._stop_telegram_listener()
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return

        def on_remote_panic() -> None:
            def _trigger() -> None:
                is_stealth = self.auth_guard.current_mode != AppAuthMode.AUTHENTICATED_REAL
                self.execute_emergency_panic_protect(silent=is_stealth, source="remote_telegram")

            self.after(0, _trigger)

        def on_remote_ota_update() -> None:
            self._handle_remote_ota_update()

        def on_remote_revoked() -> None:
            self.after(0, self._handle_remote_device_revoked)

        resolved_name = (device_name or "").strip() or get_default_device_name()
        dev_id = self._get_or_init_stable_device_id()

        if relay_url:
            import inspect

            cls_fn: Any = CloudRelayListener
            sig = inspect.signature(cls_fn)
            listener_kwargs: dict[str, Any] = {
                "relay_url": relay_url,
                "device_id": dev_id,
                "device_name": resolved_name,
                "relay_secret": relay_secret,
                "bot_token": token,
                "allowed_chat_id": chat_id,
                "on_panic_lock": on_remote_panic,
                "on_ota_update": on_remote_ota_update,
                "notifier": SystemNotifier(credential_store=self.credential_store),
                "silent_remote_notify": (
                    self.auth_guard.current_mode != AppAuthMode.AUTHENTICATED_REAL
                ),
            }
            if "on_device_revoked" in sig.parameters:
                listener_kwargs["on_device_revoked"] = on_remote_revoked
            if "rejoin_on_start" in sig.parameters:
                listener_kwargs["rejoin_on_start"] = rejoin_on_start
            self.telegram_listener = cls_fn(**listener_kwargs)
        else:
            self.telegram_listener = TelegramBotListener(
                bot_token=token,
                allowed_chat_id=chat_id,
                on_panic_lock=on_remote_panic,
                on_ota_update=on_remote_ota_update,
                notifier=SystemNotifier(credential_store=self.credential_store),
                device_name=resolved_name,
            )
        self.telegram_listener.start()

    def _stop_telegram_listener(self) -> None:
        if self.telegram_listener:
            with contextlib.suppress(Exception):
                self.telegram_listener.stop()
            self.telegram_listener = None

    # ========================================================================
    # Settings Callbacks
    # ========================================================================

    def _handle_update_decoy_pin(self, new_pin: str) -> bool:
        ok = self.auth_guard.set_decoy_pin(new_pin)
        return ok

    def _handle_recovery_decrypt(self, vault_path: str, recovery_key: str, output_dir: str) -> None:
        self.start_multi_vault_operation(
            "RECOVERY_DECRYPT",
            vault_file_path=vault_path,
            recovery_key=recovery_key,
            target_override_dir=output_dir,
        )

    def _handle_toggle_startup(self, enabled: bool) -> None:
        self._startup_enabled = enabled
        self.catalog_repo.set_setting("windows_startup_enabled", "1" if enabled else "0")
        self.startup_manager.set_enabled(enabled)
        self.append_log(f"[Cài Đặt] Đã {'BẬT' if enabled else 'TẮT'} khởi chạy cùng Windows.")

    def _handle_toggle_minimize_tray(self, enabled: bool) -> None:
        self._minimize_to_tray = enabled
        self.catalog_repo.set_setting("minimize_to_tray", "1" if enabled else "0")
        self.append_log(f"[Cài Đặt] Thu nhỏ xuống khay hệ thống khi đóng: {'BẬT' if enabled else 'TẮT'}.")

    def _handle_toggle_auto_lock_minimize(self, enabled: bool) -> None:
        self.catalog_repo.set_setting("auto_lock_on_minimize", "1" if enabled else "0")
        self.auth_guard._save_config(
            AppSecurityConfig(
                require_auth_on_startup=self.auth_guard.config.require_auth_on_startup,
                auto_lock_on_minimize=enabled,
                decoy_pin_hash=self.auth_guard.config.decoy_pin_hash,
                decoy_salt_hex=self.auth_guard.config.decoy_salt_hex,
                time_skew_minutes=self.auth_guard.config.time_skew_minutes,
            )
        )
        self.append_log(f"[Cài Đặt] Tự khóa màn hình khi thu nhỏ: {'BẬT' if enabled else 'TẮT'}.")

    def _handle_toggle_toast(self, enabled: bool) -> None:
        self._toast_enabled = enabled
        self.catalog_repo.set_setting("windows_toast_enabled", "1" if enabled else "0")
        self.append_log(f"[Cài Đặt] Thông báo Windows Toast: {'BẬT' if enabled else 'TẮT'}.")

    def _handle_toggle_tailscale_wipe(self, enabled: bool) -> None:
        self.zalo_config = replace(self.zalo_config, auto_wipe_on_tailscale_drop=enabled)
        self.catalog_repo.save_zalo_vault_config(self.zalo_config)
        self.append_log(
            f"[Cài Đặt] Tự khóa trắng Zalo khi ngắt Tailscale: {'BẬT' if enabled else 'TẮT'}."
        )

    def _handle_toggle_zalo_offline_block(self, enabled: bool) -> None:
        self._zalo_offline_block = enabled
        self.catalog_repo.set_setting("zalo_offline_block_when_locked", "1" if enabled else "0")
        state_str = "BẬT" if enabled else "TẮT"
        self.append_log(f"[Cài Đặt] Chặn mạng Zalo khi đang Khóa: {state_str}.")

        def _do_toggle() -> tuple[bool, None, str]:
            if hasattr(self.multi_vault_service, "set_zalo_offline_block_when_locked"):
                ok, msg = self.multi_vault_service.set_zalo_offline_block_when_locked(
                    enabled, apply_immediately=True, elevate_if_needed=True
                )
                return ok, None, msg
            return True, None, ""

        self._run_async_task("toggle_zalo_offline_block", _do_toggle)

    def _handle_change_theme(self, mode: str) -> None:
        self._saved_theme = mode
        self.catalog_repo.set_setting("ui_theme", mode)
        ctk.set_appearance_mode(mode)
        self.append_log(f"[Giao Diện] Đã chuyển sang chế độ: {mode}.")

    def _handle_save_zalo_config(self, config: ZaloVaultConfig) -> None:
        self.zalo_config = config
        self.catalog_repo.save_zalo_vault_config(config)
        self.multi_vault_service.sync_zalo_paths_from_config(config)
        self._sync_multi_vault_nas_context()
        self.zalo_vault_view.load_config(config)
        self.append_log("[Cài Đặt] Đã lưu cấu hình đường dẫn Zalo nâng cao.")
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            self._request_status_inspect()

    def _handle_vacuum_async(self) -> None:
        def _do() -> tuple[bool, None, str]:
            self.db.vacuum()
            return True, None, "✓ Đã tối ưu hóa cơ sở dữ liệu (VACUUM) thành công."

        self._run_async_task("vacuum_db", _do)

    # ========================================================================
    # OTA Auto-Updater & Remote Update Callbacks
    # ========================================================================

    def _auto_check_ota_on_unlock(self) -> None:
        """Silently check GitHub Releases once after real authentication."""
        if self._is_closing or os.environ.get("PYTEST_CURRENT_TEST"):
            return

        def _worker() -> None:
            res = check_for_updates(current_version=__version__)
            if not res.update_available or not res.release_info:
                return

            def _apply_auto() -> None:
                if self._is_closing:
                    return
                self.settings_view.show_ota_check_result(res)
                if res.release_info:
                    tag = res.release_info.tag_name
                    self.status_summary_lbl.configure(
                        text=f"🔄 Đã có bản mới {tag} — Vào tab Cài Đặt để nâng cấp 1-Click!"
                    )
                    self.append_log(
                        f"[OTA] Đã có bản cập nhật mới {tag} — Vào mục Cài Đặt -> Cập Nhật Ngay 1-Click."
                    )

            with contextlib.suppress(Exception):
                self.after(0, _apply_auto)

        threading.Thread(target=_worker, daemon=True, name="OTAAutoStartupThread").start()

    def _handle_check_ota_update(self) -> None:
        """Non-blocking query to GitHub Releases for latest version."""
        self.append_log("[OTA] Đang kiểm tra bản cập nhật mới từ GitHub Releases...")

        def _worker() -> None:
            res = check_for_updates(current_version=__version__)

            def _apply() -> None:
                self.settings_view.show_ota_check_result(res)
                if res.error_message:
                    self.append_log(f"[OTA] Kiểm tra thất bại: {res.error_message}")
                elif res.update_available and res.release_info:
                    self.append_log(
                        f"[OTA] Tìm thấy bản cập nhật mới: {res.release_info.tag_name} "
                        f"({res.release_info.installer_filename})"
                    )
                else:
                    self.append_log(f"[OTA] Ứng dụng đang ở phiên bản mới nhất (v{__version__}).")

            self.after(0, _apply)

        thread = threading.Thread(target=_worker, daemon=True, name="OTACheckThread")
        thread.start()

    def _handle_start_ota_install(self, release: ReleaseInfo) -> None:
        """Non-blocking download, SHA-256 validation, and silent Inno Setup upgrade."""
        self.append_log(
            f"[OTA] Bắt đầu tải bản cập nhật {release.tag_name} ({release.installer_filename})..."
        )

        def _worker() -> None:
            def _progress_cb(p: DownloadProgress) -> None:
                self.after(0, lambda p=p: self.settings_view.update_ota_download_progress(p))

            ok, path, msg = download_and_verify_update(
                release=release,
                progress_cb=_progress_cb,
            )

            def _done() -> None:
                self.settings_view.show_ota_install_result(ok, msg)
                if ok and path:
                    self.append_log(f"[OTA] {msg}")
                    self.append_log("[OTA] Đang chuẩn bị thoát ứng dụng và khởi chạy nâng cấp tự động...")
                    self._prepare_and_launch_upgrade(path, restart_minimized=False)
                else:
                    self.append_log(f"[OTA] Thất bại khi tải/xác thực cập nhật: {msg}")

            self.after(0, _done)

        thread = threading.Thread(target=_worker, daemon=True, name="OTADownloadThread")
        thread.start()

    def _handle_remote_ota_update(self) -> None:
        """Triggered when remote Telegram command /update or Cloud Relay 'UPDATE' is received."""
        self.append_log("[OTA] Nhận lệnh nâng cấp từ xa từ Telegram. Bắt đầu kiểm tra và tải ngầm...")
        dev_name = (
            self.catalog_repo.get_setting("telegram_device_name", "") or get_default_device_name()
        )

        def _notify(text: str) -> None:
            self._notify_remote_update_status(text)

        def _worker() -> None:
            res = check_for_updates(current_version=__version__)
            if not res.update_available or not res.release_info:
                msg = f"ℹ️ <b>[{dev_name}]</b> Thiết bị đã ở phiên bản mới nhất ({res.current_version}) hoặc không có bản cập nhật."
                self.after(0, lambda: _notify(msg))
                self.append_log(f"[OTA] Từ xa: Thiết bị đã ở phiên bản mới nhất ({res.current_version}).")
                return

            _notify(
                f"⬇️ <b>[{dev_name}]</b> Tìm thấy {res.release_info.tag_name}. "
                f"Đang tải {res.release_info.installer_filename} và xác thực SHA-256..."
            )
            self.append_log(f"[OTA] Từ xa: Bắt đầu tải {res.release_info.tag_name}...")

            ok, path, msg = download_and_verify_update(release=res.release_info)
            if not ok or not path:
                _notify(f"✕ <b>[{dev_name}]</b> Nâng cấp thất bại: {msg}")
                self.append_log(f"[OTA] Từ xa: Nâng cấp thất bại: {msg}")
                return

            _notify(
                f"✓ <b>[{dev_name}]</b> Xác thực SHA-256 thành công 100%! "
                "Đang khởi chạy Inno Setup nâng cấp im lặng và khởi động lại..."
            )
            self.append_log(f"[OTA] Từ xa: {msg}. Đang khởi chạy Inno Setup...")
            self.after(1000, lambda: self._prepare_and_launch_upgrade(path, restart_minimized=True))

        thread = threading.Thread(target=_worker, daemon=True, name="RemoteOTAThread")
        thread.start()

    def _notify_remote_update_status(self, text: str) -> None:
        """Send OTA status telemetry to Telegram via active listener or notifier."""
        if isinstance(self.telegram_listener, CloudRelayListener):
            with contextlib.suppress(Exception):
                self.telegram_listener.send_report_via_relay(text)
                return

        bot_tok = self.credential_store.get_password("telegram_bot", "bot_token")
        chat_id = self.catalog_repo.get_setting("telegram_chat_id", "")
        if bot_tok and chat_id:
            with contextlib.suppress(Exception):
                notifier = SystemNotifier(credential_store=self.credential_store)
                notifier.send_telegram(bot_token=bot_tok, chat_id=chat_id, message=text)

    def _ensure_zalo_sync_guard_on_startup(self) -> None:
        """Ensure 3-layer ZaloSyncGuard is active on startup when Zalo is Locked."""
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return

        def _worker() -> None:
            with contextlib.suppress(Exception):
                z_job = self.multi_vault_service.inspect_job_status("job_zalo_default")
                zalo_data_dir = self.zalo_config.zalo_data_dir
                if z_job is not None and z_job.status in (
                    JobLockStatus.LOCKED,
                    JobLockStatus.PARTIAL,
                ):
                    started = ensure_zalo_sync_guard_running_if_armed(
                        zalo_data_dir=zalo_data_dir,
                        block_all_network=self._zalo_offline_block,
                    )
                    if not started:
                        arm_zalo_sync_guard(
                            zalo_data_dir=zalo_data_dir,
                            block_all_network=self._zalo_offline_block,
                            start_in_process=True,
                        )
                else:
                    ensure_zalo_sync_guard_running_if_armed(
                        zalo_data_dir=zalo_data_dir,
                        block_all_network=self._zalo_offline_block,
                    )

        threading.Thread(
            target=_worker,
            daemon=True,
            name="ZaloSyncGuardBootThread",
        ).start()

    def _prepare_and_launch_upgrade(
        self,
        installer_path: Path,
        restart_minimized: bool = False,
    ) -> None:
        """Safely release SingleInstanceGuard and System Tray before spawning installer."""
        self._is_closing = True
        self._stop_telegram_listener()

        with contextlib.suppress(Exception):
            terminate_all_zalo_sync_guards()

        tray = getattr(self, "system_tray", None)
        if tray is not None:
            with contextlib.suppress(Exception):
                tray.stop()

        guard = getattr(self, "single_instance_guard", None)
        if guard is not None:
            with contextlib.suppress(Exception):
                guard.release()

        import inspect

        launch_fn: Any = launch_silent_upgrade
        sig = inspect.signature(launch_fn)
        upgrade_kwargs: dict[str, Any] = {
            "restart_after": True,
            "minimized": restart_minimized,
        }
        if "wait_pid" in sig.parameters:
            upgrade_kwargs["wait_pid"] = os.getpid()

        ok, msg = launch_fn(installer_path, **upgrade_kwargs)
        if ok:
            self.append_log(f"[OTA] {msg}")
            logging.shutdown()
            self.after(250, lambda: os._exit(0))
        else:
            self._is_closing = False
            self.append_log(f"[OTA] Không thể khởi chạy bộ cài đặt: {msg}")

    def _reload_all_data(self, selected_profile_id: str | None = None) -> None:
        profiles = self.catalog_repo.list_profiles()
        self.connections_view.nas_view.refresh_profiles(profiles, selected_id=selected_profile_id)
        self.zalo_vault_view.load_config(self.zalo_config)
        self.data_protect_view.set_storage_mode_pref(self._storage_mode_pref == "nas")
        self.settings_view.load_preferences(
            ui_theme=self._saved_theme,
            windows_startup=self._startup_enabled,
            minimize_to_tray=self._minimize_to_tray,
            auto_lock_on_minimize=self.auth_guard.config.auto_lock_on_minimize,
            windows_toast_enabled=self._toast_enabled,
            zalo_config=self.zalo_config,
            zalo_offline_block_when_locked=self._zalo_offline_block,
        )

    # ========================================================================
    # System Tray Integration & Lifecycle
    # ========================================================================

    def _init_system_tray(self) -> None:
        self.system_tray = SystemTrayManager(
            app_title="DATA PROTECT",
            on_open_dashboard=self._restore_from_tray,
            on_lock_all=self._tray_lock_all,
            on_panic_wipe=self._tray_panic_wipe,
            on_lock_screen=lambda: self.after(0, self.show_lock_screen),
            on_exit=self._exit_application,
            on_right_click=self._on_tray_right_click,
            initial_auth_mode=self.auth_guard.current_mode,
        )
        self.system_tray.start()

    def _on_tray_right_click(self, screen_x: int, screen_y: int) -> None:
        if self._is_closing:
            return
        with contextlib.suppress(Exception):
            self.after(0, lambda x=screen_x, y=screen_y: self._open_tray_flyout(x, y))

    def _open_tray_flyout(self, screen_x: int, screen_y: int) -> None:
        if self._is_closing:
            return
        if self._active_tray_flyout is not None:
            with contextlib.suppress(Exception):
                if self._active_tray_flyout.winfo_exists():
                    self._active_tray_flyout.destroy()
            self._active_tray_flyout = None

        self._active_tray_flyout = TrayContextFlyout(
            parent=self,
            auth_mode=self.auth_guard.current_mode,
            screen_x=screen_x,
            screen_y=screen_y,
            on_open_dashboard=self._restore_from_tray,
            on_lock_all=self._tray_lock_all,
            on_panic_wipe=self._tray_panic_wipe,
            on_lock_screen=self.show_lock_screen,
            on_exit=self._exit_application,
        )

    def _tray_lock_all(self) -> None:
        if self.auth_guard.current_mode != AppAuthMode.AUTHENTICATED_REAL or self._is_closing:
            return
        sync_nas = self.data_protect_view.sync_to_nas_var.get()
        self.after(
            0,
            lambda: self.start_multi_vault_operation(
                "LOCK_ALL", sync_to_nas=sync_nas, exclude_zalo=False
            ),
        )

    def _tray_panic_wipe(self) -> None:
        if self._is_closing:
            return
        is_stealth = self.auth_guard.current_mode != AppAuthMode.AUTHENTICATED_REAL
        source = "local_tray_stealth" if is_stealth else "local_app"
        self.after(
            0,
            lambda s=source, d=is_stealth: self.execute_emergency_panic_protect(
                silent=False,
                source=s,
                disguise_toast=d,
            ),
        )

    def _restore_from_tray(self) -> None:
        if not self._is_closing:
            with contextlib.suppress(Exception):
                self.after(0, self._show_window)

    def _show_window(self) -> None:
        if (
            self.auth_guard.config.auto_lock_on_minimize
            and self.auth_guard.current_mode == AppAuthMode.LOCKED
            and not os.environ.get("PYTEST_CURRENT_TEST")
        ):
            self.show_lock_screen()
        self.deiconify()
        with contextlib.suppress(Exception):
            self.state("zoomed" if self._was_zoomed else "normal")
        self.lift()
        self.focus_force()

    def bring_to_front(self) -> None:
        """Restore window from minimized or tray state, preserving zoomed state."""
        def _do_bring() -> None:
            try:
                if (
                    self.auth_guard.config.auto_lock_on_minimize
                    and self.auth_guard.current_mode == AppAuthMode.LOCKED
                    and not os.environ.get("PYTEST_CURRENT_TEST")
                ):
                    self.show_lock_screen()
                self.deiconify()
                self.state("zoomed" if self._was_zoomed else "normal")
                self.lift()
                self.focus_force()
                self.attributes("-topmost", True)
                self.after(250, lambda: self.attributes("-topmost", False))
            except Exception as exc:
                logger.debug("Failed bringing window to front: %s", exc)

        if not self._is_closing:
            with contextlib.suppress(Exception):
                self.after(0, _do_bring)

    def _on_window_close(self) -> None:
        with contextlib.suppress(Exception):
            self._was_zoomed = self.state() == "zoomed"
        if (
            self.auth_guard.config.auto_lock_on_minimize
            and not os.environ.get("PYTEST_CURRENT_TEST")
        ):
            self.show_lock_screen()
        if self._minimize_to_tray:
            self.withdraw()
            self.system_tray.update_status("IDLE", tooltip="DATA PROTECT: Đang chạy ngầm")
        else:
            self._exit_application()

    def _handle_uninstall_app(self) -> None:
        """Execute uninstallation sequence from GUI."""
        from src.adapters.system.uninstaller import DataProtectUninstaller

        self.withdraw()
        with contextlib.suppress(Exception):
            terminate_all_zalo_sync_guards()
        if hasattr(self, "system_tray") and self.system_tray:
            with contextlib.suppress(Exception):
                self.system_tray.stop()
        if self.single_instance_guard is not None:
            with contextlib.suppress(Exception):
                self.single_instance_guard.release()

        app_dir = (
            Path(sys.executable).resolve().parent
            if getattr(sys, "frozen", False)
            else Path(r"C:\DataProtect")
        )

        def _run_uninstall_worker() -> None:
            uninstaller = DataProtectUninstaller(app_dir=app_dir)
            ok = uninstaller.run_all(auto_confirm=True)
            if not ok:
                # Bước 0 dừng khẩn cấp do lỗi giải mã két: TUYỆT ĐỐI KHÔNG gọi os._exit(0)
                err_msg = (
                    "Quy trình gỡ cài đặt đã DỪNG KHẨN CẤP tại Bước 0 để bảo vệ an toàn dữ liệu.\n\n"
                    "Lý do: Không thể giải mã hoặc khôi phục hoàn tất một hoặc nhiều Két Dữ Liệu về máy tính.\n"
                    "Toàn bộ dữ liệu gốc và tệp két mã hóa đã được giữ nguyên 100% trên máy.\n\n"
                    "Vui lòng kiểm tra lại trạng thái Két trước khi thực hiện gỡ cài đặt."
                )
                if sys.platform == "win32":
                    with contextlib.suppress(Exception):
                        import ctypes

                        ctypes.windll.user32.MessageBoxW(
                            0,
                            err_msg,
                            "Gỡ Cài Đặt Dừng Khẩn Cấp — DATA PROTECT",
                            0x00000010 | 0x00040000,  # MB_ICONERROR | MB_TOPMOST
                        )

                def _restore_ui() -> None:
                    with contextlib.suppress(Exception):
                        self.deiconify()
                        self.lift()
                        self.append_log("[Gỡ Cài Đặt] ✕ Dừng khẩn cấp: Không thể giải mã khôi phục két an toàn.")
                        if hasattr(self, "system_tray") and self.system_tray:
                            self.system_tray.start()

                with contextlib.suppress(Exception):
                    self.after(0, _restore_ui)
                return

            # Chỉ khi ok là True: gọi logging.shutdown(), chờ 1.0s rồi mới os._exit(0)
            logging.shutdown()
            time.sleep(1.0)
            os._exit(0)

        threading.Thread(target=_run_uninstall_worker, daemon=True).start()

    def _exit_application(self) -> None:
        def _do_exit() -> None:
            self._is_closing = True
            for worker in (
                getattr(self, "active_multi_vault_worker", None),
                getattr(self, "active_inspect_worker", None),
            ):
                if worker and worker.is_alive():
                    with contextlib.suppress(Exception):
                        worker.cancel()

            self._stop_telegram_listener()

            with contextlib.suppress(Exception):
                stop_in_process_zalo_sync_guard(
                    spawn_background_if_armed=not os.environ.get("PYTEST_CURRENT_TEST")
                )

            if hasattr(self, "system_tray") and self.system_tray:
                with contextlib.suppress(Exception):
                    self.system_tray.stop()

            if self.single_instance_guard is not None:
                with contextlib.suppress(Exception):
                    self.single_instance_guard.release()

            with contextlib.suppress(Exception):
                self.quit()
            with contextlib.suppress(Exception):
                self.destroy()

            os._exit(0)

        try:
            self.after(0, _do_exit)
            threading.Timer(0.75, lambda: os._exit(0)).start()
        except Exception:
            _do_exit()


def main() -> None:
    """Entry point for launching DATA PROTECT v3.0 Desktop GUI."""
    setup_app_logging()
    migrate_legacy_appdata_once()

    guard = SingleInstanceGuard()
    if not guard.acquire():
        os._exit(0)

    try:
        app = MainWindow(single_instance_guard=guard)
        guard.on_show_requested = app.bring_to_front
        app.mainloop()
    finally:
        guard.release()


if __name__ == "__main__":
    main()
