"""Application Settings View (Tab 4: Cài Đặt) for DATA PROTECT v3.0.

Implements DESIGN.md v3.0:
- Zero-Scroll 2-Column Flat Layout with instant Auto-Save CTkSwitch controls.
- Left Column: Dynamic Time PIN info, Decoy PIN update (with Eye toggle, never
  echoing plaintext PIN in alerts), and Disaster Recovery (masked DP-XXXX key
  with Eye/Copy + modal RecoveryDecryptDialog running off UI thread).
- Right Column: 5 Auto-Save automation switches (Windows Startup, Minimize to Tray,
  Auto-Lock on Minimize, Windows Toast, Tailscale Watchdog) + Theme SegmentedButton.
- Bottom Link: Opens Modal for Advanced Zalo Paths, Browser Cache/Traces toggles,
  and asynchronous SQLite VACUUM database maintenance.
- Auto-Shutdown 60s completely removed.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable
from dataclasses import replace
from tkinter import filedialog
from typing import Any

import customtkinter as ctk

from src import __version__
from src.adapters.security.hardware_key import get_or_create_recovery_key
from src.adapters.system.ota_updater import (
    DownloadProgress,
    ReleaseInfo,
    UpdateCheckResult,
)
from src.domain.models import ZaloVaultConfig
from src.domain.protocols import CredentialStore
from src.services.zalo_vault_service import ZaloVaultService
from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_INFO_HOVER,
    COLOR_SUCCESS,
    COLOR_WARNING,
    FONT_BODY_BOLD,
    FONT_BODY_MD,
    FONT_BODY_SM,
    FONT_CAPTION,
    FONT_LOG_CONSOLE,
    FONT_TITLE_MD,
    FONT_TITLE_SM,
    RADII,
    THEME_BORDER_STRONG,
    THEME_BORDER_SUBTLE,
    THEME_INK_MUTED,
    THEME_INK_PRIMARY,
    THEME_INK_SECONDARY,
    THEME_SURFACE_CARD,
    THEME_SURFACE_ELEVATED,
    THEME_SURFACE_INSET,
)
from src.ui.workers.multi_vault_worker import RecoveryUnlockResult

_THEME_LABEL_TO_MODE = {
    "Tối": "Dark",
    "Sáng": "Light",
    "Hệ thống": "System",
}
_MODE_TO_THEME_LABEL = {
    "dark": "Tối",
    "light": "Sáng",
    "system": "Hệ thống",
}


class RecoveryDecryptDialog(ctk.CTkToplevel):
    """Modal dialog for DPV2 Slot 2 Disaster Recovery decryption."""

    def __init__(
        self,
        parent: Any,
        on_decrypt: Callable[[str, str, str], None],
    ) -> None:
        super().__init__(parent)
        self.on_decrypt = on_decrypt
        self._rk_visible = False

        self.title("Giải Mã Két Khẩn Cấp (Disaster Recovery)")
        self.geometry("540x360")
        self.resizable(False, False)
        self.configure(fg_color=THEME_SURFACE_ELEVATED)
        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        try:
            x = parent.winfo_x() + (parent.winfo_width() - 540) // 2
            y = parent.winfo_y() + (parent.winfo_height() - 360) // 2
        except Exception:
            x, y = 260, 180
        self.geometry(f"540x360+{max(30, x)}+{max(30, y)}")

        self._folder_icon = get_icon("folder", size=14, accent="default")
        self._eye_show = get_icon("eye", size=14, accent="muted")
        self._eye_hide = get_icon("eye_off", size=14, accent="muted")
        self._unlock_icon = get_icon("unlock", size=15, accent="white")

        self._build_ui()
        self.bind("<Escape>", lambda _e: self.destroy())

    def _build_ui(self) -> None:
        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=22, pady=18)

        ctk.CTkLabel(
            wrap,
            text="Giải Mã Két Khẩn Cấp Bằng Mã Khôi Phục",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        ctk.CTkLabel(
            wrap,
            text="Dùng khi cài lại Windows hoặc chuyển sang máy tính mới (DPV2 Slot 2).",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        ).pack(fill="x", pady=(0, 12))

        # 1. Vault .dat file
        ctk.CTkLabel(
            wrap, text="Tệp két mã hóa (.dat)", font=FONT_BODY_SM, text_color=THEME_INK_SECONDARY, anchor="w"
        ).pack(fill="x")
        row1 = ctk.CTkFrame(wrap, fg_color="transparent")
        row1.pack(fill="x", pady=(3, 10))

        self.vault_entry = ctk.CTkEntry(
            row1,
            placeholder_text=r"Chọn tệp *.dat...",
            font=FONT_LOG_CONSOLE,
            height=34,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.vault_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            row1,
            text="Chọn tệp...",
            image=self._folder_icon,
            compound="left",
            width=104,
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._browse_vault,
        ).pack(side="right")

        # 2. Recovery Key
        ctk.CTkLabel(
            wrap, text="Mã Khôi Phục (DP-XXXX-...)", font=FONT_BODY_SM, text_color=THEME_INK_SECONDARY, anchor="w"
        ).pack(fill="x")

        rk_shell = ctk.CTkFrame(
            wrap,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.SM,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=34,
        )
        rk_shell.pack(fill="x", pady=(3, 10))
        rk_shell.pack_propagate(False)

        self.rk_entry = ctk.CTkEntry(
            rk_shell,
            placeholder_text="DP-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX",
            show="●",
            height=30,
            border_width=0,
            fg_color="transparent",
            font=FONT_LOG_CONSOLE,
        )
        self.rk_entry.pack(side="left", fill="both", expand=True, padx=(8, 0))

        self.rk_eye_btn = ctk.CTkButton(
            rk_shell,
            text="",
            image=self._eye_show,
            width=30,
            height=28,
            fg_color="transparent",
            hover_color=THEME_SURFACE_CARD,
            command=self._toggle_rk_eye,
        )
        self.rk_eye_btn.pack(side="right", padx=3)

        # 3. Output directory
        ctk.CTkLabel(
            wrap, text="Thư mục giải nén khôi phục", font=FONT_BODY_SM, text_color=THEME_INK_SECONDARY, anchor="w"
        ).pack(fill="x")
        row3 = ctk.CTkFrame(wrap, fg_color="transparent")
        row3.pack(fill="x", pady=(3, 8))

        self.out_entry = ctk.CTkEntry(
            row3,
            placeholder_text="Chọn thư mục lưu dữ liệu khôi phục...",
            font=FONT_LOG_CONSOLE,
            height=34,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.out_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            row3,
            text="Duyệt...",
            image=self._folder_icon,
            compound="left",
            width=104,
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._browse_output,
        ).pack(side="right")

        self.status_lbl = ctk.CTkLabel(
            wrap,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            wraplength=490,
        )
        self.status_lbl.pack(fill="x", pady=(2, 8))

        btn_row = ctk.CTkFrame(wrap, fg_color="transparent")
        btn_row.pack(side="bottom", fill="x")

        self.close_btn = ctk.CTkButton(
            btn_row,
            text="Đóng",
            width=84,
            height=36,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_SECONDARY,
            command=self.destroy,
        )
        self.close_btn.pack(side="right")

        self.run_btn = ctk.CTkButton(
            btn_row,
            text="Giải mã & Khôi phục",
            image=self._unlock_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            width=184,
            height=36,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_start,
        )
        self.run_btn.pack(side="right", padx=(0, 8))

    def _toggle_rk_eye(self) -> None:
        self._rk_visible = not self._rk_visible
        self.rk_entry.configure(show="" if self._rk_visible else "●")
        self.rk_eye_btn.configure(image=self._eye_hide if self._rk_visible else self._eye_show)

    def _browse_vault(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Chọn Tệp Két Mã Hóa (.dat)",
            filetypes=[("Encrypted Vault (*.dat, *.bin)", "*.dat;*.bin"), ("All Files", "*.*")],
        )
        if chosen:
            self.vault_entry.delete(0, "end")
            self.vault_entry.insert(0, os.path.normpath(chosen))

    def _browse_output(self) -> None:
        chosen = filedialog.askdirectory(title="Chọn Thư Mục Giải Nén Dữ Liệu")
        if chosen:
            self.out_entry.delete(0, "end")
            self.out_entry.insert(0, os.path.normpath(chosen))

    def _handle_start(self) -> None:
        vpath = self.vault_entry.get().strip()
        rk = self.rk_entry.get().strip()
        out_dir = self.out_entry.get().strip()

        if not vpath:
            self.status_lbl.configure(text="Vui lòng chọn tệp két mã hóa (.dat).", text_color=COLOR_DANGER)
            return
        if not rk:
            self.status_lbl.configure(text="Vui lòng nhập Mã Khôi Phục.", text_color=COLOR_DANGER)
            return
        if not out_dir:
            self.status_lbl.configure(text="Vui lòng chọn thư mục giải nén ra.", text_color=COLOR_DANGER)
            return

        self.run_btn.configure(state="disabled")
        self.status_lbl.configure(
            text="Đang giải mã két dữ liệu ở tiến trình nền...", text_color=COLOR_INFO
        )
        self.on_decrypt(vpath, rk, out_dir)

    def show_result(self, res: RecoveryUnlockResult) -> None:
        if not self.winfo_exists():
            return
        self.run_btn.configure(state="normal")
        if res.ok:
            self.status_lbl.configure(
                text=f"✓ {res.message} (Đã khôi phục {res.restored_count:,} tệp).",
                text_color=COLOR_SUCCESS,
            )
        else:
            self.status_lbl.configure(text=f"✕ {res.message}", text_color=COLOR_DANGER)


class AdvancedMaintenanceDialog(ctk.CTkToplevel):
    """Modal dialog for advanced Zalo directory configuration & async SQLite VACUUM."""

    def __init__(
        self,
        parent: Any,
        config: ZaloVaultConfig,
        on_save_zalo_config: Callable[[ZaloVaultConfig], None] | None = None,
        on_vacuum_db: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.config_obj = config
        self.on_save_zalo_config = on_save_zalo_config
        self.on_vacuum_db = on_vacuum_db

        self.title("Cấu Hình Đường Dẫn Zalo Nâng Cao & Bảo Trì CSDL")
        self.geometry("600x430")
        self.resizable(False, False)
        self.configure(fg_color=THEME_SURFACE_ELEVATED)
        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        try:
            x = parent.winfo_x() + (parent.winfo_width() - 600) // 2
            y = parent.winfo_y() + (parent.winfo_height() - 430) // 2
        except Exception:
            x, y = 240, 160
        self.geometry(f"600x430+{max(30, x)}+{max(30, y)}")

        self._refresh_icon = get_icon("refresh", size=13, accent="default")
        self._folder_icon = get_icon("folder", size=13, accent="default")
        self._check_icon = get_icon("check", size=14, accent="white")

        self._build_ui()
        self.bind("<Escape>", lambda _e: self.destroy())

    def _build_ui(self) -> None:
        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=20, pady=16)

        hdr = ctk.CTkFrame(wrap, fg_color="transparent")
        hdr.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            hdr,
            text="Đường Dẫn 3 Phân Vùng Zalo",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
        ).pack(side="left")

        ctk.CTkButton(
            hdr,
            text="Tự nhận diện",
            image=self._refresh_icon,
            compound="left",
            font=FONT_CAPTION,
            height=28,
            width=112,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._detect_defaults,
        ).pack(side="right")

        self.data_entry = self._add_path_row(wrap, "Vùng 1 (ZaloData)", self.config_obj.zalo_data_dir)
        self.pc_entry = self._add_path_row(wrap, "Vùng 2 (ZaloPC)", self.config_obj.zalo_pc_dir)
        self.recv_entry = self._add_path_row(
            wrap, "Vùng 3 (Zalo Received Files)", self.config_obj.zalo_received_dir
        )

        self.skip_cache_chk = ctk.CTkCheckBox(
            wrap,
            text="Bỏ qua Browser Cache (tăng tốc khóa két & giảm dung lượng)",
            font=FONT_BODY_SM,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=4,
        )
        self.skip_cache_chk.pack(anchor="w", pady=(8, 4))
        if self.config_obj.skip_browser_cache:
            self.skip_cache_chk.select()

        self.wipe_traces_chk = ctk.CTkCheckBox(
            wrap,
            text="Dọn dấu vết Windows (Recent / Temp) khi khóa trắng",
            font=FONT_BODY_SM,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=4,
        )
        self.wipe_traces_chk.pack(anchor="w", pady=(0, 12))
        if self.config_obj.wipe_windows_traces:
            self.wipe_traces_chk.select()

        # Separator & DB Maintenance
        ctk.CTkFrame(wrap, height=1, fg_color=THEME_BORDER_SUBTLE).pack(fill="x", pady=(2, 10))

        db_row = ctk.CTkFrame(wrap, fg_color="transparent")
        db_row.pack(fill="x", pady=(0, 8))

        self.vacuum_btn = ctk.CTkButton(
            db_row,
            text="Tối ưu hóa CSDL (VACUUM)",
            font=FONT_BODY_SM,
            height=34,
            width=190,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_vacuum,
        )
        self.vacuum_btn.pack(side="left")

        self.status_lbl = ctk.CTkLabel(
            db_row,
            text="SQLite WAL Mode",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        )
        self.status_lbl.pack(side="left", fill="x", expand=True, padx=(12, 0))

        footer = ctk.CTkFrame(wrap, fg_color="transparent")
        footer.pack(side="bottom", fill="x", pady=(6, 0))

        ctk.CTkButton(
            footer,
            text="Đóng",
            width=84,
            height=36,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_SECONDARY,
            command=self.destroy,
        ).pack(side="right")

        ctk.CTkButton(
            footer,
            text="Lưu đường dẫn",
            image=self._check_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            width=140,
            height=36,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_save_paths,
        ).pack(side="right", padx=(0, 8))

    def _add_path_row(self, parent: ctk.CTkFrame, label: str, initial: str) -> ctk.CTkEntry:
        ctk.CTkLabel(
            parent, text=label, font=FONT_CAPTION, text_color=THEME_INK_SECONDARY, anchor="w"
        ).pack(fill="x", pady=(4, 1))
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=(0, 4))

        entry = ctk.CTkEntry(
            row,
            font=FONT_LOG_CONSOLE,
            height=30,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
        )
        entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        if initial:
            entry.insert(0, initial)

        ctk.CTkButton(
            row,
            text="Duyệt...",
            image=self._folder_icon,
            compound="left",
            width=84,
            height=30,
            font=FONT_CAPTION,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=lambda e=entry: self._browse_dir(e),
        ).pack(side="right")
        return entry

    def _browse_dir(self, entry: ctk.CTkEntry) -> None:
        chosen = filedialog.askdirectory(title="Chọn Thư Mục Zalo")
        if chosen:
            entry.delete(0, "end")
            entry.insert(0, os.path.normpath(chosen))

    def _detect_defaults(self) -> None:
        cfg = ZaloVaultService.detect_default_paths(nas_profile_id=self.config_obj.nas_profile_id)
        for entry, val in (
            (self.data_entry, cfg.zalo_data_dir),
            (self.pc_entry, cfg.zalo_pc_dir),
            (self.recv_entry, cfg.zalo_received_dir),
        ):
            entry.delete(0, "end")
            entry.insert(0, val)
        self.status_lbl.configure(text="Đã tự nhận diện 3 đường dẫn Zalo.", text_color=COLOR_INFO)

    def _handle_save_paths(self) -> None:
        updated = replace(
            self.config_obj,
            zalo_data_dir=self.data_entry.get().strip(),
            zalo_pc_dir=self.pc_entry.get().strip(),
            zalo_received_dir=self.recv_entry.get().strip(),
            skip_browser_cache=bool(self.skip_cache_chk.get()),
            wipe_windows_traces=bool(self.wipe_traces_chk.get()),
        )
        self.config_obj = updated
        if self.on_save_zalo_config:
            self.on_save_zalo_config(updated)
        self.status_lbl.configure(text="✓ Đã lưu cấu hình đường dẫn Zalo.", text_color=COLOR_SUCCESS)

    def _handle_vacuum(self) -> None:
        self.vacuum_btn.configure(state="disabled")
        self.status_lbl.configure(text="Đang tối ưu hóa cơ sở dữ liệu...", text_color=COLOR_INFO)
        if self.on_vacuum_db:
            self.on_vacuum_db()

    def show_vacuum_result(self, ok: bool, message: str) -> None:
        if not self.winfo_exists():
            return
        self.vacuum_btn.configure(state="normal")
        self.status_lbl.configure(
            text=message,
            text_color=COLOR_SUCCESS if ok else COLOR_DANGER,
        )


class SettingsView(ctk.CTkFrame):
    """Tab 4 View: Zero-Scroll 2-Column Auto-Save Settings & Disaster Recovery."""

    def __init__(
        self,
        parent: Any,
        credential_store: CredentialStore | None = None,
        on_update_decoy_pin: Callable[[str], bool] | None = None,
        on_get_recovery_key: Callable[[], str] | None = None,
        on_recovery_decrypt: Callable[[str, str, str], None] | None = None,
        on_toggle_startup: Callable[[bool], None] | None = None,
        on_toggle_minimize_tray: Callable[[bool], None] | None = None,
        on_toggle_auto_lock_minimize: Callable[[bool], None] | None = None,
        on_toggle_toast: Callable[[bool], None] | None = None,
        on_toggle_tailscale_wipe: Callable[[bool], None] | None = None,
        on_toggle_zalo_offline_block: Callable[[bool], None] | None = None,
        on_change_theme: Callable[[str], None] | None = None,
        on_save_zalo_config: Callable[[ZaloVaultConfig], None] | None = None,
        on_vacuum_db: Callable[[], None] | None = None,
        on_uninstall_app: Callable[[], None] | None = None,
        on_check_ota_update: Callable[[], None] | None = None,
        on_start_ota_install: Callable[[ReleaseInfo], None] | None = None,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color="transparent")

        self.credential_store = credential_store
        self.on_update_decoy_pin = on_update_decoy_pin
        self.on_get_recovery_key = on_get_recovery_key
        self.on_recovery_decrypt = on_recovery_decrypt
        self.on_toggle_startup = on_toggle_startup
        self.on_toggle_minimize_tray = on_toggle_minimize_tray
        self.on_toggle_auto_lock_minimize = on_toggle_auto_lock_minimize
        self.on_toggle_toast = on_toggle_toast
        self.on_toggle_tailscale_wipe = on_toggle_tailscale_wipe
        self.on_toggle_zalo_offline_block = on_toggle_zalo_offline_block
        self.on_change_theme = on_change_theme
        self.on_save_zalo_config = on_save_zalo_config
        self.on_vacuum_db = on_vacuum_db
        self.on_uninstall_app = on_uninstall_app
        self.on_check_ota_update = on_check_ota_update
        self.on_start_ota_install = on_start_ota_install
        self.on_log = on_log

        self.current_zalo_config: ZaloVaultConfig = ZaloVaultService.detect_default_paths()
        self._decoy_visible = False
        self._rk_visible = False
        self._cached_rk_text: str | None = None
        self._active_recovery_dialog: RecoveryDecryptDialog | None = None
        self._active_adv_dialog: AdvancedMaintenanceDialog | None = None
        self._pending_release: ReleaseInfo | None = None

        self._eye_show = get_icon("eye", size=15, accent="muted")
        self._eye_hide = get_icon("eye_off", size=15, accent="muted")
        self._copy_icon = get_icon("copy", size=14, accent="default")
        self._key_icon = get_icon("key", size=15, accent="default")
        self._settings_icon = get_icon("settings", size=14, accent="muted")
        self._trash_icon = get_icon("trash", size=14, accent="muted")
        self._refresh_icon = get_icon("refresh", size=14, accent="default")
        self._download_icon = get_icon("download", size=15, accent="white")

        self._build_ui()

    def _emit_log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    def _build_ui(self) -> None:
        # 1. Header (56px)
        header = ctk.CTkFrame(self, fg_color="transparent", height=56)
        header.pack(fill="x", padx=20, pady=(14, 12))
        header.pack_propagate(False)

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", fill="y")

        ctk.CTkLabel(
            title_col,
            text="Cài Đặt",
            font=FONT_TITLE_MD,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="Bảo mật xác thực, khôi phục thảm họa và tự động hóa (tự lưu tức thì)",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # 2. 2-Column Grid Body
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        grid.grid_columnconfigure(0, weight=1, uniform="set_cols")
        grid.grid_columnconfigure(1, weight=1, uniform="set_cols")
        grid.grid_rowconfigure(0, weight=1)

        # ====================================================================
        # LEFT COLUMN: Bảo Mật & Khôi Phục Két
        # ====================================================================
        left_col = ctk.CTkFrame(grid, fg_color="transparent")
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        # Card 1: Xác Thực & Ngụy Trang
        auth_card = ctk.CTkFrame(
            left_col,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        auth_card.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            auth_card,
            text="Bảo Mật & Ngụy Trang",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(14, 8))

        # Dynamic Time PIN info strip
        pin_info = ctk.CTkFrame(
            auth_card,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        pin_info.pack(fill="x", padx=18, pady=(0, 12))

        ctk.CTkLabel(
            pin_info,
            text="Mã Mở Khóa Thời Gian (DDMMHHmm)",
            font=FONT_BODY_SM,
            text_color=COLOR_SUCCESS,
            anchor="w",
        ).pack(fill="x", padx=12, pady=(8, 2))

        ctk.CTkLabel(
            pin_info,
            text="Mã thật tự động thay đổi theo Ngày/Tháng/Giờ/Phút hiện tại (sai số ±1 phút).",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            wraplength=400,
            justify="left",
        ).pack(fill="x", padx=12, pady=(0, 8))

        # Decoy PIN update row
        ctk.CTkLabel(
            auth_card,
            text="Đổi Mã Ngụy Trang (Decoy PIN)",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 4))

        decoy_row = ctk.CTkFrame(auth_card, fg_color="transparent")
        decoy_row.pack(fill="x", padx=18, pady=(0, 6))

        decoy_shell = ctk.CTkFrame(
            decoy_row,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.SM,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=34,
        )
        decoy_shell.pack(side="left", fill="x", expand=True, padx=(0, 8))
        decoy_shell.pack_propagate(False)

        self.decoy_entry = ctk.CTkEntry(
            decoy_shell,
            placeholder_text="Tối thiểu 4 ký tự",
            show="●",
            height=30,
            border_width=0,
            fg_color="transparent",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.decoy_entry.pack(side="left", fill="both", expand=True, padx=(8, 0))

        self.decoy_eye_btn = ctk.CTkButton(
            decoy_shell,
            text="",
            image=self._eye_show,
            width=30,
            height=28,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            command=self._toggle_decoy_eye,
        )
        self.decoy_eye_btn.pack(side="right", padx=3)

        self.update_decoy_btn = ctk.CTkButton(
            decoy_row,
            text="Cập nhật",
            font=FONT_BODY_SM,
            height=34,
            width=96,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_save_decoy_pin,
        )
        self.update_decoy_btn.pack(side="right")

        self.decoy_status_lbl = ctk.CTkLabel(
            auth_card,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        )
        self.decoy_status_lbl.pack(fill="x", padx=18, pady=(0, 12))

        # Card 2: Khôi Phục Khẩn Cấp (Disaster Recovery)
        rec_card = ctk.CTkFrame(
            left_col,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        rec_card.pack(fill="both", expand=True)

        ctk.CTkLabel(
            rec_card,
            text="Khôi Phục Khẩn Cấp (Disaster Recovery)",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(14, 4))

        ctk.CTkLabel(
            rec_card,
            text="Lưu giữ Mã Khôi Phục này ở nơi an toàn để giải mã két DPV2 trên máy tính mới.",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            wraplength=420,
            justify="left",
        ).pack(fill="x", padx=18, pady=(0, 10))

        rk_box = ctk.CTkFrame(
            rec_card,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.SM,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=38,
        )
        rk_box.pack(fill="x", padx=18, pady=(0, 8))
        rk_box.pack_propagate(False)

        self.rk_display_lbl = ctk.CTkLabel(
            rk_box,
            text="DP-••••-••••-••••-••••-••••-••••",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        )
        self.rk_display_lbl.pack(side="left", fill="x", expand=True, padx=(10, 4))

        self.rk_eye_btn = ctk.CTkButton(
            rk_box,
            text="",
            image=self._eye_show,
            width=30,
            height=28,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            command=self._toggle_rk_visibility,
        )
        self.rk_eye_btn.pack(side="right", padx=4)

        rk_btns = ctk.CTkFrame(rec_card, fg_color="transparent")
        rk_btns.pack(fill="x", padx=18, pady=(0, 6))

        self.copy_rk_btn = ctk.CTkButton(
            rk_btns,
            text="Sao chép Mã",
            image=self._copy_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=34,
            width=130,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_copy_recovery_key,
        )
        self.copy_rk_btn.pack(side="left", padx=(0, 8))

        self.open_decrypt_btn = ctk.CTkButton(
            rk_btns,
            text="Giải mã Két Khẩn Cấp...",
            image=self._key_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=34,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._open_recovery_decrypt_dialog,
        )
        self.open_decrypt_btn.pack(side="left", fill="x", expand=True)

        self.rk_status_lbl = ctk.CTkLabel(
            rec_card,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        )
        self.rk_status_lbl.pack(fill="x", padx=18, pady=(0, 10))

        # ====================================================================
        # RIGHT COLUMN: Tự Động Hóa & Giao Diện
        # ====================================================================
        right_col = ctk.CTkFrame(grid, fg_color="transparent")
        right_col.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        # Card 1: 6 Auto-Save Switches
        auto_card = ctk.CTkFrame(
            right_col,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        auto_card.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            auto_card,
            text="Tự Động Hóa",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(12, 6))

        self.startup_var = ctk.BooleanVar(value=False)
        self.startup_switch = ctk.CTkSwitch(
            auto_card,
            text="Khởi chạy ngầm cùng Windows",
            variable=self.startup_var,
            font=FONT_BODY_MD,
            progress_color=COLOR_INFO,
            command=self._on_startup_switched,
        )
        self.startup_switch.pack(anchor="w", padx=18, pady=3)

        self.minimize_tray_var = ctk.BooleanVar(value=True)
        self.minimize_tray_switch = ctk.CTkSwitch(
            auto_card,
            text="Thu nhỏ xuống khay hệ thống khi đóng [✕]",
            variable=self.minimize_tray_var,
            font=FONT_BODY_MD,
            progress_color=COLOR_INFO,
            command=self._on_minimize_tray_switched,
        )
        self.minimize_tray_switch.pack(anchor="w", padx=18, pady=3)

        self.auto_lock_var = ctk.BooleanVar(value=True)
        self.auto_lock_switch = ctk.CTkSwitch(
            auto_card,
            text="Tự khóa màn hình khi thu nhỏ",
            variable=self.auto_lock_var,
            font=FONT_BODY_MD,
            progress_color=COLOR_INFO,
            command=self._on_auto_lock_switched,
        )
        self.auto_lock_switch.pack(anchor="w", padx=18, pady=3)

        self.toast_var = ctk.BooleanVar(value=True)
        self.toast_switch = ctk.CTkSwitch(
            auto_card,
            text="Thông báo Windows Toast",
            variable=self.toast_var,
            font=FONT_BODY_MD,
            progress_color=COLOR_INFO,
            command=self._on_toast_switched,
        )
        self.toast_switch.pack(anchor="w", padx=18, pady=3)

        self.tailscale_wipe_var = ctk.BooleanVar(value=True)
        self.tailscale_wipe_switch = ctk.CTkSwitch(
            auto_card,
            text="Tự khóa trắng Zalo khi ngắt Tailscale VPN",
            variable=self.tailscale_wipe_var,
            font=FONT_BODY_MD,
            progress_color=COLOR_WARNING,
            command=self._on_tailscale_wipe_switched,
        )
        self.tailscale_wipe_switch.pack(anchor="w", padx=18, pady=3)

        self.zalo_offline_block_var = ctk.BooleanVar(value=False)
        self.zalo_offline_block_switch = ctk.CTkSwitch(
            auto_card,
            text="Chặn mạng Zalo khi đang Khóa",
            variable=self.zalo_offline_block_var,
            font=FONT_BODY_MD,
            progress_color=COLOR_WARNING,
            command=self._on_zalo_offline_block_switched,
        )
        self.zalo_offline_block_switch.pack(anchor="w", padx=18, pady=3)

        ctk.CTkLabel(
            auto_card,
            text="Ngăn quét QR & chặn tự tải My Documents từ Cloud khi đã khóa",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        ).pack(fill="x", padx=46, pady=(1, 6))

        # Card 2: Giao Diện
        theme_card = ctk.CTkFrame(
            right_col,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        theme_card.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            theme_card,
            text="Giao Diện",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(10, 2))

        ctk.CTkLabel(
            theme_card,
            text="Chế độ hiển thị màu sắc toàn ứng dụng",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 6))

        self.theme_seg = ctk.CTkSegmentedButton(
            theme_card,
            values=["Tối", "Sáng", "Hệ thống"],
            font=FONT_BODY_MD,
            height=32,
            corner_radius=RADII.MD,
            selected_color=COLOR_INFO,
            selected_hover_color=COLOR_INFO_HOVER,
            command=self._on_theme_selected,
        )
        self.theme_seg.set("Tối")
        self.theme_seg.pack(fill="x", padx=18, pady=(0, 10))

        # Card 3: Cập Nhật Hệ Thống (OTA Auto-Updater)
        ota_card = ctk.CTkFrame(
            right_col,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        ota_card.pack(fill="both", expand=True)

        ota_hdr = ctk.CTkFrame(ota_card, fg_color="transparent")
        ota_hdr.pack(fill="x", padx=18, pady=(12, 4))

        ctk.CTkLabel(
            ota_hdr,
            text="Cập Nhật Hệ Thống (OTA)",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(side="left")

        ctk.CTkLabel(
            ota_card,
            text="Tự động kiểm tra bản phát hành mới từ GitHub Releases qua kết nối bảo mật",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 6))

        ver_row = ctk.CTkFrame(ota_card, fg_color="transparent")
        ver_row.pack(fill="x", padx=18, pady=(0, 6))

        self.ota_version_lbl = ctk.CTkLabel(
            ver_row,
            text=f"Phiên bản hiện tại: v{__version__}",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        )
        self.ota_version_lbl.pack(side="left")

        self.check_update_btn = ctk.CTkButton(
            ver_row,
            text="Kiểm Tra Cập Nhật OTA",
            image=self._refresh_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=32,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_check_update,
        )
        self.check_update_btn.pack(side="right")

        self.ota_update_banner = ctk.CTkFrame(
            ota_card,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=COLOR_SUCCESS,
        )

        self.ota_update_title = ctk.CTkLabel(
            self.ota_update_banner,
            text="",
            font=FONT_BODY_BOLD,
            text_color=COLOR_SUCCESS,
            anchor="w",
        )
        self.ota_update_title.pack(fill="x", padx=12, pady=(6, 2))

        self.ota_update_notes = ctk.CTkLabel(
            self.ota_update_banner,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
            justify="left",
            wraplength=410,
        )
        self.ota_update_notes.pack(fill="x", padx=12, pady=(0, 6))

        banner_actions = ctk.CTkFrame(self.ota_update_banner, fg_color="transparent")
        banner_actions.pack(fill="x", padx=12, pady=(0, 6))

        self.ota_install_btn = ctk.CTkButton(
            banner_actions,
            text="Cập Nhật Ngay 1-Click",
            image=self._download_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            height=32,
            corner_radius=RADII.MD,
            fg_color=COLOR_SUCCESS,
            hover_color=COLOR_SUCCESS,
            text_color="#FFFFFF",
            command=self._handle_install_update,
        )
        self.ota_install_btn.pack(side="left")

        self.ota_progress_bar = ctk.CTkProgressBar(
            ota_card,
            height=6,
            corner_radius=3,
            fg_color=THEME_SURFACE_INSET,
            progress_color=COLOR_INFO,
        )
        self.ota_progress_bar.set(0.0)

        self.ota_status_lbl = ctk.CTkLabel(
            ota_card,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            justify="left",
            wraplength=430,
        )
        self.ota_status_lbl.pack(fill="x", padx=18, pady=(4, 8))

        # 3. Bottom Subtle Link for Advanced Zalo Paths & DB VACUUM
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=20, pady=(2, 6))

        self.adv_link_btn = ctk.CTkButton(
            footer,
            text="Cấu hình đường dẫn Zalo nâng cao & Bảo trì cơ sở dữ liệu...",
            image=self._settings_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=28,
            corner_radius=RADII.SM,
            fg_color="transparent",
            hover_color=THEME_SURFACE_CARD,
            text_color=THEME_INK_MUTED,
            anchor="w",
            command=self._open_advanced_dialog,
        )
        self.adv_link_btn.pack(side="left")

        self.uninstall_btn = ctk.CTkButton(
            footer,
            text="Gỡ Cài Đặt...",
            image=self._trash_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=28,
            corner_radius=RADII.SM,
            fg_color="transparent",
            hover_color=THEME_SURFACE_CARD,
            text_color=THEME_INK_MUTED,
            anchor="e",
            command=self._confirm_and_uninstall,
        )
        self.uninstall_btn.pack(side="right")

    def _confirm_and_uninstall(self) -> None:
        """Prompt 2-stage confirmation before executing safe uninstallation."""
        from tkinter import messagebox

        # Tầng 1: Cảnh báo phạm vi quy trình gỡ bỏ và bước khôi phục tự động
        confirm_step1 = messagebox.askyesno(
            "Xác Nhận Gỡ Cài Đặt (Tầng 1/2) — DATA PROTECT",
            "⚠️ BẠN CÓ CHẮC CHẮN MUỐN GỠ CÀI ĐẶT DATA PROTECT KHỎI MÁY NÀY?\n\n"
            "Quy trình sẽ tự động:\n"
            "1. [Bước 0] Giải mã & KHÔI PHỤC TOÀN BỘ Két Dữ Liệu về máy tính.\n"
            "2. [Bước 7] Hủy đăng ký Cloud Relay & thông báo Telegram.\n"
            "3. [Bước 5] Xóa thông tin mật khẩu bảo mật (Credential Manager).\n"
            "4. [Bước 1-4] Xóa sạch thư mục cài đặt & khởi động cùng Windows.\n\n"
            "Bạn có muốn tiếp tục bước xác nhận tiếp theo không?",
            icon="warning",
        )
        if not confirm_step1:
            return

        # Tầng 2: Xác nhận lần cuối không thể hoàn tác
        confirm_step2 = messagebox.askyesno(
            "Xác Nhận Lần Cuối (Tầng 2/2) — Gỡ Bỏ Vĩnh Viễn",
            "CẢNH BÁO LẦN CUỐI: Sau khi Bước 0 hoàn tất giải mã và khôi phục toàn bộ Két Dữ Liệu "
            "về máy tính, toàn bộ cấu hình, khóa bảo mật và ứng dụng DATA PROTECT sẽ bị gỡ bỏ vĩnh viễn.\n\n"
            "Hành động này không thể hoàn tác. Bạn có thực sự muốn tiến hành gỡ cài đặt ngay bây giờ?",
            icon="warning",
        )
        if confirm_step2 and self.on_uninstall_app:
            self.on_uninstall_app()

    # ========================================================================
    # State Loading & Auto-Save Handlers
    # ========================================================================

    def load_preferences(
        self,
        *,
        ui_theme: str = "Dark",
        windows_startup: bool = False,
        minimize_to_tray: bool = True,
        auto_lock_on_minimize: bool = True,
        windows_toast_enabled: bool = True,
        zalo_config: ZaloVaultConfig | None = None,
        zalo_offline_block_when_locked: bool = False,
        zalo_offline_block: bool = False,
    ) -> None:
        self.theme_seg.set(_MODE_TO_THEME_LABEL.get(ui_theme.lower(), "Tối"))
        self.startup_var.set(bool(windows_startup))
        self.minimize_tray_var.set(bool(minimize_to_tray))
        self.auto_lock_var.set(bool(auto_lock_on_minimize))
        self.toast_var.set(bool(windows_toast_enabled))
        self.zalo_offline_block_var.set(
            bool(zalo_offline_block_when_locked or zalo_offline_block)
        )
        if zalo_config is not None:
            self.current_zalo_config = zalo_config
            self.tailscale_wipe_var.set(bool(zalo_config.auto_wipe_on_tailscale_drop))

    def _toggle_decoy_eye(self) -> None:
        self._decoy_visible = not self._decoy_visible
        self.decoy_entry.configure(show="" if self._decoy_visible else "●")
        self.decoy_eye_btn.configure(
            image=self._eye_hide if self._decoy_visible else self._eye_show
        )

    def _handle_save_decoy_pin(self) -> None:
        val = self.decoy_entry.get().strip()
        if len(val) < 4:
            self.decoy_status_lbl.configure(
                text="Mã Ngụy Trang phải có ít nhất 4 ký tự.",
                text_color=COLOR_DANGER,
            )
            return
        ok = self.on_update_decoy_pin(val) if self.on_update_decoy_pin else False
        if ok:
            self.decoy_entry.delete(0, "end")
            self.decoy_status_lbl.configure(
                text="✓ Đã cập nhật Mã Ngụy Trang mới.",
                text_color=COLOR_SUCCESS,
            )
            self._emit_log("[Bảo Mật] Đã cập nhật Mã Ngụy Trang mới thành công.")
        else:
            self.decoy_status_lbl.configure(
                text="Không thể cập nhật Mã Ngụy Trang.",
                text_color=COLOR_DANGER,
            )

    def _resolve_recovery_key(self) -> str | None:
        if self._cached_rk_text:
            return self._cached_rk_text
        try:
            if self.on_get_recovery_key:
                key = self.on_get_recovery_key()
            else:
                key = get_or_create_recovery_key(credential_store=self.credential_store)
            self._cached_rk_text = key
            return key
        except Exception as err:
            self.rk_status_lbl.configure(text=f"Lỗi đọc Mã Khôi Phục: {err}", text_color=COLOR_DANGER)
            return None

    def _toggle_rk_visibility(self) -> None:
        if not self._rk_visible:
            key = self._resolve_recovery_key()
            if key is None:
                return
            self._rk_visible = True
            self.rk_display_lbl.configure(text=key)
            self.rk_eye_btn.configure(image=self._eye_hide)
        else:
            self._rk_visible = False
            self.rk_display_lbl.configure(text="DP-••••-••••-••••-••••-••••-••••")
            self.rk_eye_btn.configure(image=self._eye_show)

    def _handle_copy_recovery_key(self) -> None:
        key = self._resolve_recovery_key()
        if not key:
            return
        with contextlib.suppress(Exception):
            top = self.winfo_toplevel()
            top.clipboard_clear()
            top.clipboard_append(key)
            top.update()
        self.rk_status_lbl.configure(
            text="✓ Đã sao chép Mã Khôi Phục vào Clipboard.",
            text_color=COLOR_SUCCESS,
        )

    def _open_recovery_decrypt_dialog(self) -> None:
        if self._active_recovery_dialog is not None and self._active_recovery_dialog.winfo_exists():
            self._active_recovery_dialog.lift()
            return
        self._active_recovery_dialog = RecoveryDecryptDialog(
            self.winfo_toplevel(),
            on_decrypt=self._dispatch_recovery_decrypt,
        )

    def _dispatch_recovery_decrypt(self, vault_path: str, rk: str, output_dir: str) -> None:
        if self.on_recovery_decrypt:
            self.on_recovery_decrypt(vault_path, rk, output_dir)

    def show_recovery_result(self, res: RecoveryUnlockResult) -> None:
        if self._active_recovery_dialog is not None and self._active_recovery_dialog.winfo_exists():
            self._active_recovery_dialog.show_result(res)

    def _on_startup_switched(self) -> None:
        if self.on_toggle_startup:
            self.on_toggle_startup(bool(self.startup_var.get()))

    def _on_minimize_tray_switched(self) -> None:
        if self.on_toggle_minimize_tray:
            self.on_toggle_minimize_tray(bool(self.minimize_tray_var.get()))

    def _on_auto_lock_switched(self) -> None:
        if self.on_toggle_auto_lock_minimize:
            self.on_toggle_auto_lock_minimize(bool(self.auto_lock_var.get()))

    def _on_toast_switched(self) -> None:
        if self.on_toggle_toast:
            self.on_toggle_toast(bool(self.toast_var.get()))

    def _on_tailscale_wipe_switched(self) -> None:
        enabled = bool(self.tailscale_wipe_var.get())
        self.current_zalo_config = replace(
            self.current_zalo_config, auto_wipe_on_tailscale_drop=enabled
        )
        if self.on_toggle_tailscale_wipe:
            self.on_toggle_tailscale_wipe(enabled)

    def _on_zalo_offline_block_switched(self) -> None:
        if self.on_toggle_zalo_offline_block:
            self.on_toggle_zalo_offline_block(bool(self.zalo_offline_block_var.get()))

    def _on_theme_selected(self, label: str) -> None:
        mode = _THEME_LABEL_TO_MODE.get(label, "Dark")
        ctk.set_appearance_mode(mode)
        if self.on_change_theme:
            self.on_change_theme(mode)

    def _open_advanced_dialog(self) -> None:
        if self._active_adv_dialog is not None and self._active_adv_dialog.winfo_exists():
            self._active_adv_dialog.lift()
            return
        self._active_adv_dialog = AdvancedMaintenanceDialog(
            self.winfo_toplevel(),
            config=self.current_zalo_config,
            on_save_zalo_config=self._handle_adv_save_zalo,
            on_vacuum_db=self.on_vacuum_db,
        )

    def _handle_adv_save_zalo(self, cfg: ZaloVaultConfig) -> None:
        self.current_zalo_config = cfg
        if self.on_save_zalo_config:
            self.on_save_zalo_config(cfg)

    def show_vacuum_result(self, ok: bool, message: str) -> None:
        if self._active_adv_dialog is not None and self._active_adv_dialog.winfo_exists():
            self._active_adv_dialog.show_vacuum_result(ok, message)

    def _handle_check_update(self) -> None:
        self.check_update_btn.configure(state="disabled", text="Đang kiểm tra...")
        self.ota_status_lbl.configure(
            text="Đang kết nối GitHub Releases để kiểm tra phiên bản mới...",
            text_color=COLOR_INFO,
        )
        if self.on_check_ota_update:
            self.on_check_ota_update()

    def show_ota_check_result(self, result: UpdateCheckResult) -> None:
        self.check_update_btn.configure(state="normal", text="Kiểm Tra Cập Nhật OTA")
        if result.error_message:
            self.ota_status_lbl.configure(text=f"✕ {result.error_message}", text_color=COLOR_DANGER)
            self.ota_update_banner.pack_forget()
        elif result.update_available and result.release_info:
            self._pending_release = result.release_info
            tag = result.release_info.tag_name
            self.ota_status_lbl.configure(
                text=f"✓ Đã tìm thấy bản phát hành mới: {tag}",
                text_color=COLOR_SUCCESS,
            )
            self.ota_update_title.configure(text=f"Có bản cập nhật mới: {tag}")
            raw_body = result.release_info.release_notes.strip()
            summary = raw_body[:130] + "..." if len(raw_body) > 130 else raw_body
            self.ota_update_notes.configure(text=summary or "Bản cập nhật cải thiện tính ổn định và tính năng.")
            self.ota_update_banner.pack(fill="x", padx=18, pady=(4, 6), before=self.ota_status_lbl)
        else:
            self.ota_status_lbl.configure(
                text=f"✓ Bạn đang sử dụng phiên bản mới nhất (v{__version__}).",
                text_color=COLOR_SUCCESS,
            )
            self.ota_update_banner.pack_forget()

    def _handle_install_update(self) -> None:
        if not self._pending_release:
            return
        self.ota_install_btn.configure(state="disabled", text="Đang tải...")
        self.ota_progress_bar.set(0.0)
        self.ota_progress_bar.configure(progress_color=COLOR_INFO)
        self.ota_progress_bar.pack(fill="x", padx=18, pady=(2, 4), before=self.ota_status_lbl)
        self.ota_status_lbl.configure(text="Đang kết nối để tải gói cài đặt...", text_color=COLOR_INFO)
        if self.on_start_ota_install:
            self.on_start_ota_install(self._pending_release)

    def update_ota_download_progress(self, progress: DownloadProgress) -> None:
        self.ota_progress_bar.set(progress.percent / 100.0)
        speed_mb = progress.speed_bps / (1024 * 1024)
        pct = int(progress.percent)
        eta_txt = f" · Còn lại {progress.eta_seconds}s" if progress.eta_seconds is not None else ""
        self.ota_status_lbl.configure(
            text=f"Đang tải: {pct}% ({speed_mb:.1f} MB/s{eta_txt}) · {progress.status_text}",
            text_color=COLOR_INFO,
        )

    def show_ota_install_result(self, ok: bool, message: str) -> None:
        self.ota_install_btn.configure(state="normal", text="Cập Nhật Ngay 1-Click")
        if ok:
            self.ota_progress_bar.set(1.0)
            self.ota_progress_bar.configure(progress_color=COLOR_SUCCESS)
            self.ota_status_lbl.configure(text=message, text_color=COLOR_SUCCESS)
        else:
            self.ota_status_lbl.configure(text=message, text_color=COLOR_DANGER)
