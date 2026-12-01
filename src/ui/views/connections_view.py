"""Connections & Remote Control View (Tab 3: Kết Nối & Từ Xa) for DATA PROTECT v3.0.

Merges NAS Synology and Telegram & Multi-Device Fleet management into 1 unified workspace:
- Header Segmented Control: [ NAS Synology ] | [ Telegram & Đa Thiết Bị ]
- Subtab 1: NasProfilesView (dropdown + 2-col form + TestConnectionDialog).
- Subtab 2: 2-column Zero-Scroll Telegram & Dynamic Fleet workspace:
  * Left: Honest Cloud Relay status badge, Check Relay + Refresh Fleet actions,
    live dynamic FleetDeviceInfo list from /api/devices, safe Copy/Paste DP-PAIR
    pairing codes (with domain confirmation preview before applying), and Test button.
  * Right: Enable switch, 100% user-defined Device Name (no hardcoded city presets),
    1-PC Direct vs Multi-PC Cloud Relay radio with clean Progressive Disclosure:
      - 1-PC Direct mode: shows Bot Token + Chat ID inline.
      - Multi-PC Cloud Relay mode: shows Cloud Relay URL + Relay Secret + compact
        optional Bot sync bar (secondary PCs only need Relay URL + Secret + Device Name).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from tkinter import messagebox
from typing import Any
from urllib.parse import urlparse

import customtkinter as ctk

from src.adapters.system.cloud_relay_listener import (
    FleetDeviceInfo,
    RelayConfigSyncResult,
    RelayHealthResult,
    decode_pairing_code,
    encode_pairing_code,
    get_default_device_name,
)
from src.domain.models import ConnectionTestResult, NasProfile
from src.domain.protocols import CredentialStore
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
    THEME_BADGE_DANGER_BG,
    THEME_BADGE_INFO_BG,
    THEME_BADGE_NEUTRAL_BG,
    THEME_BADGE_SUCCESS_BG,
    THEME_BORDER_STRONG,
    THEME_BORDER_SUBTLE,
    THEME_INK_MUTED,
    THEME_INK_PRIMARY,
    THEME_INK_SECONDARY,
    THEME_SURFACE_CARD,
    THEME_SURFACE_ELEVATED,
    THEME_SURFACE_INSET,
    bind_mousewheel_recursive,
)
from src.ui.viewmodels.formatters import format_relative_time_ms
from src.ui.views.nas_profiles_view import NasProfilesView

_SUBTAB_NAS = "NAS Synology"
_SUBTAB_TELE = "Telegram & Đa Thiết Bị"


class _QuickPairConfirmDialog(ctk.CTkToplevel):
    """1-Touch confirmation modal for instant Telegram Fleet pairing."""

    def __init__(
        self,
        parent: Any,
        on_confirm: Callable[[str, str, str], None],
        initial_code: str = "",
        initial_device_name: str = "",
    ) -> None:
        super().__init__(parent)
        self.on_confirm = on_confirm
        self.title("Ghép Nối Nhanh 1-Chạm (Telegram)")
        self.geometry("500x280")
        self.resizable(False, False)
        self.configure(fg_color=THEME_SURFACE_ELEVATED)
        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        try:
            x = parent.winfo_x() + (parent.winfo_width() - 500) // 2
            y = parent.winfo_y() + (parent.winfo_height() - 280) // 2
        except Exception:
            x, y = 300, 240
        self.geometry(f"500x280+{max(30, x)}+{max(30, y)}")

        box = ctk.CTkFrame(self, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=20, pady=16)

        ctk.CTkLabel(
            box,
            text="Ghép Nối Nhanh Vào Đội Máy Telegram",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(fill="x")

        ctk.CTkLabel(
            box,
            text="Mã ghép nối (DP-PAIR:...) từ Telegram hoặc máy chính:",
            font=FONT_CAPTION,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x", pady=(2, 4))

        self.code_entry = ctk.CTkEntry(
            box,
            placeholder_text="DP-PAIR:...",
            font=FONT_LOG_CONSOLE,
            height=34,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.code_entry.pack(fill="x", pady=(0, 6))
        if initial_code:
            self.code_entry.insert(0, initial_code)

        dev_row = ctk.CTkFrame(box, fg_color="transparent")
        dev_row.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(
            dev_row,
            text="Tên máy tính này:",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            width=130,
            anchor="w",
        ).pack(side="left")

        self.dev_name_entry = ctk.CTkEntry(
            dev_row,
            font=FONT_BODY_MD,
            height=32,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.dev_name_entry.pack(side="left", fill="x", expand=True)
        resolved_dev = (initial_device_name or "").strip() or get_default_device_name()
        self.dev_name_entry.insert(0, resolved_dev)

        self.preview_lbl = ctk.CTkLabel(
            box,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            justify="left",
            wraplength=455,
        )
        self.preview_lbl.pack(fill="x", pady=(2, 8))

        btn_row = ctk.CTkFrame(box, fg_color="transparent")
        btn_row.pack(fill="x", side="bottom")

        ctk.CTkButton(
            btn_row,
            text="Hủy",
            width=80,
            height=34,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_SECONDARY,
            command=self.destroy,
        ).pack(side="right")

        self.confirm_btn = ctk.CTkButton(
            btn_row,
            text="Ghép Nối & Kích Hoạt Ngay",
            width=210,
            height=34,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            font=FONT_BODY_BOLD,
            command=self._confirm,
        )
        self.confirm_btn.pack(side="right", padx=(0, 8))

        self.code_entry.bind("<KeyRelease>", lambda _e: self._update_preview())
        self.bind("<Return>", lambda _e: self._confirm())
        self.bind("<Escape>", lambda _e: self.destroy())
        self._update_preview()
        if not initial_code:
            self.code_entry.focus_set()
        else:
            self.confirm_btn.focus_set()

    def _update_preview(self) -> None:
        raw = self.code_entry.get().strip()
        if not raw:
            self.preview_lbl.configure(
                text="Dán mã bắt đầu bằng DP-PAIR:... nhận từ bot Telegram hoặc máy chính.",
                text_color=THEME_INK_MUTED,
            )
            self.confirm_btn.configure(state="disabled")
            return
        try:
            url, sec = decode_pairing_code(raw)
            host = urlparse(url).hostname or url
            sec_note = "đã kèm secret" if sec else "không kèm secret"
            self.preview_lbl.configure(
                text=f"✓ Sẽ kết nối tới Cloud Relay: {host} ({sec_note})",
                text_color=COLOR_SUCCESS,
            )
            self.confirm_btn.configure(state="normal")
        except ValueError as err:
            self.preview_lbl.configure(
                text=f"✕ Mã không hợp lệ: {err}",
                text_color=COLOR_DANGER,
            )
            self.confirm_btn.configure(state="disabled")

    def _confirm(self) -> None:
        raw = self.code_entry.get().strip()
        try:
            url, sec = decode_pairing_code(raw)
        except ValueError:
            self._update_preview()
            return
        dev_name = self.dev_name_entry.get().strip() or get_default_device_name()
        self.on_confirm(url, sec, dev_name)
        self.destroy()


class _PastePairingDialog(ctk.CTkToplevel):
    """Safe confirmation modal before applying a DP-PAIR code to Relay URL & Secret."""

    def __init__(
        self,
        parent: Any,
        on_apply: Callable[[str], None],
        initial_code: str = "",
    ) -> None:
        super().__init__(parent)
        self.on_apply = on_apply
        self.title("Xác Nhận Mã Ghép Nối Cloud Relay")
        self.geometry("490x225")
        self.resizable(False, False)
        self.configure(fg_color=THEME_SURFACE_ELEVATED)
        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        try:
            x = parent.winfo_x() + (parent.winfo_width() - 490) // 2
            y = parent.winfo_y() + (parent.winfo_height() - 225) // 2
        except Exception:
            x, y = 300, 240
        self.geometry(f"490x225+{max(30, x)}+{max(30, y)}")

        box = ctk.CTkFrame(self, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=20, pady=16)

        ctk.CTkLabel(
            box,
            text="Kiểm tra mã ghép nối (DP-PAIR:...) trước khi áp dụng:",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        self.entry = ctk.CTkEntry(
            box,
            placeholder_text="DP-PAIR:...",
            font=FONT_LOG_CONSOLE,
            height=36,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.entry.pack(fill="x", pady=(0, 8))
        if initial_code:
            self.entry.insert(0, initial_code)

        self.preview_lbl = ctk.CTkLabel(
            box,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            justify="left",
            wraplength=445,
        )
        self.preview_lbl.pack(fill="x", pady=(0, 12))

        btn_row = ctk.CTkFrame(box, fg_color="transparent")
        btn_row.pack(fill="x", side="bottom")

        ctk.CTkButton(
            btn_row,
            text="Hủy",
            width=84,
            height=34,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_SECONDARY,
            command=self.destroy,
        ).pack(side="right")

        self.apply_btn = ctk.CTkButton(
            btn_row,
            text="Áp dụng Relay này",
            width=145,
            height=34,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._apply,
        )
        self.apply_btn.pack(side="right", padx=(0, 8))

        self.entry.bind("<KeyRelease>", lambda _e: self._update_preview())
        self.bind("<Return>", lambda _e: self._apply())
        self.bind("<Escape>", lambda _e: self.destroy())
        self._update_preview()
        self.entry.focus_set()

    def _update_preview(self) -> None:
        raw = self.entry.get().strip()
        if not raw:
            self.preview_lbl.configure(
                text="Hãy dán mã bắt đầu bằng DP-PAIR:... được sao chép từ máy chính.",
                text_color=THEME_INK_MUTED,
            )
            return
        try:
            url, sec = decode_pairing_code(raw)
            host = urlparse(url).hostname or url
            sec_note = "đã kèm Relay Secret" if sec else "không kèm Relay Secret"
            self.preview_lbl.configure(
                text=f"✓ Sẽ kết nối tới máy chủ: {host}\n   ({url} · {sec_note})",
                text_color=COLOR_SUCCESS,
            )
        except ValueError as err:
            self.preview_lbl.configure(text=f"✕ {err}", text_color=COLOR_DANGER)

    def _apply(self) -> None:
        val = self.entry.get().strip()
        if not val:
            return
        try:
            decode_pairing_code(val)
        except ValueError as err:
            self.preview_lbl.configure(text=f"✕ {err}", text_color=COLOR_DANGER)
            return
        self.on_apply(val)
        self.destroy()


class _TelegramBotConfigDialog(ctk.CTkToplevel):
    """Optional modal in Cloud Relay mode to set or rotate Bot Token & Chat ID on Worker."""

    def __init__(
        self,
        parent: Any,
        initial_token: str,
        initial_chat_id: str,
        eye_show_icon: ctk.CTkImage,
        eye_hide_icon: ctk.CTkImage,
        on_apply: Callable[[str, str], None],
    ) -> None:
        super().__init__(parent)
        self.on_apply = on_apply
        self._eye_show = eye_show_icon
        self._eye_hide = eye_hide_icon
        self._visible = False

        self.title("Cập Nhật Bot Telegram Trên Cloud Relay")
        self.geometry("480x285")
        self.resizable(False, False)
        self.configure(fg_color=THEME_SURFACE_ELEVATED)
        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        try:
            x = parent.winfo_x() + (parent.winfo_width() - 480) // 2
            y = parent.winfo_y() + (parent.winfo_height() - 285) // 2
        except Exception:
            x, y = 310, 220
        self.geometry(f"480x285+{max(30, x)}+{max(30, y)}")

        box = ctk.CTkFrame(self, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=20, pady=16)

        ctk.CTkLabel(
            box,
            text=(
                "Chỉ cần nhập khi cài đặt lần đầu hoặc muốn đổi Bot / Chat ID trên Cloudflare.\n"
                "Các máy tính thêm sau không cần nhập lại mục này."
            ),
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            justify="left",
            wraplength=435,
        ).pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            box, text="Bot Token", font=FONT_BODY_SM, text_color=THEME_INK_SECONDARY, anchor="w"
        ).pack(fill="x")

        tok_shell = ctk.CTkFrame(
            box,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.SM,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=34,
        )
        tok_shell.pack(fill="x", pady=(3, 10))
        tok_shell.pack_propagate(False)

        self.token_entry = ctk.CTkEntry(
            tok_shell,
            placeholder_text="123456789:ABCdef...",
            show="●",
            height=30,
            border_width=0,
            fg_color="transparent",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.token_entry.pack(side="left", fill="both", expand=True, padx=(8, 0))
        if initial_token:
            self.token_entry.insert(0, initial_token)

        self.eye_btn = ctk.CTkButton(
            tok_shell,
            text="",
            image=self._eye_show,
            width=30,
            height=28,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            command=self._toggle_eye,
        )
        self.eye_btn.pack(side="right", padx=3)

        ctk.CTkLabel(
            box,
            text="Chat ID Chủ Nhân",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x")

        self.chat_entry = ctk.CTkEntry(
            box,
            placeholder_text="Ví dụ: 5123456789",
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.chat_entry.pack(fill="x", pady=(3, 14))
        if initial_chat_id:
            self.chat_entry.insert(0, initial_chat_id)

        btn_row = ctk.CTkFrame(box, fg_color="transparent")
        btn_row.pack(fill="x", side="bottom")

        ctk.CTkButton(
            btn_row,
            text="Xóa trên máy này",
            width=120,
            height=34,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_MUTED,
            command=self._clear_local,
        ).pack(side="left")

        ctk.CTkButton(
            btn_row,
            text="Hủy",
            width=76,
            height=34,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_SECONDARY,
            command=self.destroy,
        ).pack(side="right")

        ctk.CTkButton(
            btn_row,
            text="Xong",
            width=105,
            height=34,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._confirm,
        ).pack(side="right", padx=(0, 8))

        self.bind("<Return>", lambda _e: self._confirm())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.token_entry.focus_set()

    def _toggle_eye(self) -> None:
        self._visible = not self._visible
        self.token_entry.configure(show="" if self._visible else "●")
        self.eye_btn.configure(image=self._eye_hide if self._visible else self._eye_show)

    def _clear_local(self) -> None:
        self.on_apply("", "")
        self.destroy()

    def _confirm(self) -> None:
        tok = self.token_entry.get().strip()
        cid = self.chat_entry.get().strip()
        self.on_apply(tok, cid)
        self.destroy()


class ConnectionsView(ctk.CTkFrame):
    """Tab 3 View: Unified NAS Synology & Telegram / Dynamic Multi-PC Cloud Relay."""

    def __init__(
        self,
        parent: Any,
        credential_store: CredentialStore | None = None,
        on_save_profile: Callable[[NasProfile, str], None] | None = None,
        on_delete_profile: Callable[[str], None] | None = None,
        on_test_nas_result: Callable[[NasProfile, ConnectionTestResult], None] | None = None,
        on_test_telegram: Callable[[str, str, str, str, str], None] | Callable[..., None] | None = None,
        on_save_telegram: Callable[[str, str, bool, str, str, str], None] | None = None,
        on_fetch_fleet: Callable[[str, str], None] | None = None,
        on_probe_relay: Callable[[str, str, str], None] | None = None,
        on_remove_fleet_device: Callable[[str, str, str], None] | None = None,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color="transparent")

        self.credential_store = credential_store
        self.on_test_telegram = on_test_telegram
        self.on_save_telegram = on_save_telegram
        self.on_fetch_fleet = on_fetch_fleet
        self.on_probe_relay = on_probe_relay
        self.on_remove_fleet_device = on_remove_fleet_device
        self.on_log = on_log

        self._token_visible = False
        self._secret_visible = False
        self._current_device_id = ""
        self._fleet_devices: list[FleetDeviceInfo] = []
        self._active_paste_dialog: _PastePairingDialog | None = None
        self._active_bot_dialog: _TelegramBotConfigDialog | None = None
        self._active_quick_pair_dialog: _QuickPairConfirmDialog | None = None
        self._advanced_open = False

        self._refresh_icon = get_icon("refresh", size=14, accent="default")
        self._copy_icon = get_icon("copy", size=14, accent="default")
        self._paste_icon = get_icon("paste", size=14, accent="default")
        self._paste_white_icon = get_icon("paste", size=15, accent="white")
        self._chevron_right_icon = get_icon("chevron_right", size=13, accent="muted")
        self._chevron_down_icon = get_icon("chevron_down", size=13, accent="muted")
        self._trash_icon = get_icon("trash", size=14, accent=COLOR_DANGER)
        self._eye_show_icon = get_icon("eye", size=15, accent="muted")
        self._eye_hide_icon = get_icon("eye_off", size=15, accent="muted")
        self._check_icon = get_icon("check", size=14, accent="white")
        self._edit_icon = get_icon("edit", size=13, accent="default")

        self.tele_enabled_var = ctk.BooleanVar(value=False)
        self.mode_var = ctk.StringVar(value="direct")

        self._build_ui(on_save_profile, on_delete_profile, on_test_nas_result)

    def _emit_log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    def _build_ui(
        self,
        on_save_profile: Callable[[NasProfile, str], None] | None,
        on_delete_profile: Callable[[str], None] | None,
        on_test_nas_result: Callable[[NasProfile, ConnectionTestResult], None] | None,
    ) -> None:
        # 1. Header (56px) with Segmented Control
        header = ctk.CTkFrame(self, fg_color="transparent", height=56)
        header.pack(fill="x", padx=20, pady=(14, 12))
        header.pack_propagate(False)

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", fill="y")

        ctk.CTkLabel(
            title_col,
            text="Kết Nối & Từ Xa",
            font=FONT_TITLE_MD,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="Đồng bộ NAS Synology và điều khiển khóa khẩn cấp đa thiết bị",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        self.subtab_seg = ctk.CTkSegmentedButton(
            header,
            values=[_SUBTAB_NAS, _SUBTAB_TELE],
            font=FONT_BODY_SM,
            height=34,
            corner_radius=RADII.MD,
            selected_color=COLOR_INFO,
            selected_hover_color=COLOR_INFO_HOVER,
            command=self._switch_subtab,
        )
        self.subtab_seg.set(_SUBTAB_NAS)
        self.subtab_seg.pack(side="right", pady=6)

        # 2. Subtab Body Container
        self.body_host = ctk.CTkFrame(self, fg_color="transparent")
        self.body_host.pack(fill="both", expand=True, padx=20, pady=(0, 8))

        self.nas_view = NasProfilesView(
            self.body_host,
            on_save_profile=on_save_profile,
            on_delete_profile=on_delete_profile,
            credential_store=self.credential_store,
            on_test_result=on_test_nas_result,
        )
        self.tele_panel = ctk.CTkFrame(self.body_host, fg_color="transparent")
        self._build_telegram_panel(self.tele_panel)

        self.nas_view.pack(fill="both", expand=True)

    def _switch_subtab(self, value: str) -> None:
        if value == _SUBTAB_NAS:
            self.tele_panel.pack_forget()
            self.nas_view.pack(fill="both", expand=True)
        else:
            self.nas_view.pack_forget()
            self.tele_panel.pack(fill="both", expand=True)
            self._auto_refresh_fleet_if_ready()

    def _build_telegram_panel(self, parent: ctk.CTkFrame) -> None:
        grid = ctk.CTkFrame(parent, fg_color="transparent")
        grid.pack(fill="both", expand=True)
        grid.grid_columnconfigure(0, weight=1, uniform="conn_tele")
        grid.grid_columnconfigure(1, weight=1, uniform="conn_tele")
        grid.grid_rowconfigure(0, weight=1)

        # ====================================================================
        # LEFT COLUMN: Trạng Thái & Đội Máy Kết Nối
        # ====================================================================
        left_card = ctk.CTkFrame(
            grid,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        left_hdr = ctk.CTkFrame(left_card, fg_color="transparent")
        left_hdr.pack(fill="x", padx=16, pady=(14, 8))

        ctk.CTkLabel(
            left_hdr,
            text="Trạng Thái & Đội Máy Kết Nối",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(side="left")

        self.relay_badge = ctk.CTkLabel(
            left_hdr,
            text="Chưa bật",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            fg_color=THEME_BADGE_NEUTRAL_BG,
            corner_radius=RADII.PILL,
            padx=8,
            pady=2,
        )
        self.relay_badge.pack(side="right")

        # Fleet list header + Check Relay + Refresh
        fleet_hdr = ctk.CTkFrame(left_card, fg_color="transparent")
        fleet_hdr.pack(fill="x", padx=16, pady=(2, 6))

        ctk.CTkLabel(
            fleet_hdr,
            text="Thiết bị đang quản lý",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
        ).pack(side="left")

        self.refresh_fleet_btn = ctk.CTkButton(
            fleet_hdr,
            text="Làm mới",
            image=self._refresh_icon,
            compound="left",
            font=FONT_CAPTION,
            width=82,
            height=26,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_refresh_fleet,
        )
        self.refresh_fleet_btn.pack(side="right")

        self.probe_relay_btn = ctk.CTkButton(
            fleet_hdr,
            text="Kiểm tra Relay",
            font=FONT_CAPTION,
            width=96,
            height=26,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_probe_relay,
        )
        self.probe_relay_btn.pack(side="right", padx=(0, 6))

        self.fleet_scroll = ctk.CTkScrollableFrame(
            left_card,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.fleet_scroll.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        self._render_fleet_devices([])

        # Pairing Code buttons
        pair_row = ctk.CTkFrame(left_card, fg_color="transparent")
        pair_row.pack(fill="x", padx=16, pady=(0, 8))
        pair_row.grid_columnconfigure((0, 1), weight=1, uniform="pair_btns")

        self.copy_pair_btn = ctk.CTkButton(
            pair_row,
            text="Sao chép Mã Ghép Nối",
            image=self._copy_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=34,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_copy_pairing_code,
        )
        self.copy_pair_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        self.paste_pair_btn = ctk.CTkButton(
            pair_row,
            text="Dán Mã Ghép Nối",
            image=self._paste_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=34,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_quick_one_touch_pair,
        )
        self.paste_pair_btn.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        # Test message + Left status label
        self.test_tele_btn = ctk.CTkButton(
            left_card,
            text="Gửi Tin Nhắn Thử",
            font=FONT_BODY_MD,
            height=36,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_test_telegram,
        )
        self.test_tele_btn.pack(fill="x", padx=16, pady=(0, 6))

        self.left_status_lbl = ctk.CTkLabel(
            left_card,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            justify="left",
            wraplength=330,
        )
        self.left_status_lbl.pack(fill="x", padx=16, pady=(0, 12))
        left_card.bind(
            "<Configure>",
            lambda e: self.left_status_lbl.configure(wraplength=max(250, e.width - 36)),
            add="+",
        )

        # ====================================================================
        # RIGHT COLUMN: Cấu Hình Điều Khiển Từ Xa (Zero-Scroll Spacious Layout)
        # ====================================================================
        right_card = ctk.CTkFrame(
            grid,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        right_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        right_hdr = ctk.CTkFrame(right_card, fg_color="transparent")
        right_hdr.pack(fill="x", padx=16, pady=(14, 10))

        ctk.CTkLabel(
            right_hdr,
            text="Cấu Hình Điều Khiển Từ Xa",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
        ).pack(side="left")

        self.tele_switch = ctk.CTkSwitch(
            right_card,
            text="Bật khóa khẩn cấp qua Telegram",
            variable=self.tele_enabled_var,
            font=FONT_BODY_MD,
            progress_color=COLOR_INFO,
            command=self._update_relay_badge,
        )
        self.tele_switch.pack(anchor="w", padx=16, pady=(0, 12))

        # User-defined Device Name (100% free-form, zero hardcoded city chips)
        ctk.CTkLabel(
            right_card,
            text="Tên Thiết Bị (tự đặt cho máy này)",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x", padx=16)

        self.tele_device_entry = ctk.CTkEntry(
            right_card,
            placeholder_text="Ví dụ: Máy Văn Phòng, Laptop Cá Nhân...",
            height=36,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
            font=FONT_BODY_MD,
            text_color=THEME_INK_PRIMARY,
        )
        self.tele_device_entry.pack(fill="x", padx=16, pady=(3, 8))

        # 1-Touch Pairing Primary Hero Action
        self.quick_pair_btn = ctk.CTkButton(
            right_card,
            text="Ghép Nối Nhanh 1-Chạm (Dán mã từ Telegram)",
            image=self._paste_white_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            height=40,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_quick_one_touch_pair,
        )
        self.quick_pair_btn.pack(fill="x", padx=16, pady=(0, 6))

        # Secondary helper: Copy pairing code from this PC
        quick_sub_row = ctk.CTkFrame(right_card, fg_color="transparent")
        quick_sub_row.pack(fill="x", padx=16, pady=(0, 8))

        self.quick_copy_btn = ctk.CTkButton(
            quick_sub_row,
            text="Sao chép Mã Ghép Nối (chia sẻ cho máy khác)",
            image=self._copy_icon,
            compound="left",
            font=FONT_CAPTION,
            height=28,
            corner_radius=RADII.XS,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_copy_pairing_code,
        )
        self.quick_copy_btn.pack(side="left")

        # Progressive Disclosure Drawer: Advanced / Host Server Settings
        self.advanced_toggle_btn = ctk.CTkButton(
            right_card,
            text="▸ Cấu hình nâng cao / Máy chủ gốc",
            image=self._chevron_right_icon,
            compound="left",
            font=FONT_CAPTION,
            height=28,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
            command=self._toggle_advanced,
        )
        self.advanced_toggle_btn.pack(fill="x", padx=16, pady=(2, 4))

        self.advanced_body = ctk.CTkFrame(right_card, fg_color="transparent")
        # Default closed, so self.advanced_body is not packed initially

        ctk.CTkLabel(
            self.advanced_body,
            text="Chế độ hoạt động",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x")

        mode_row = ctk.CTkFrame(self.advanced_body, fg_color="transparent")
        mode_row.pack(fill="x", pady=(4, 8))

        ctk.CTkRadioButton(
            mode_row,
            text="1 Máy tính (Trực tiếp)",
            variable=self.mode_var,
            value="direct",
            font=FONT_BODY_SM,
            radiobutton_width=16,
            radiobutton_height=16,
            command=self._update_relay_disclosure,
        ).pack(side="left", padx=(0, 16))

        ctk.CTkRadioButton(
            mode_row,
            text="Đa thiết bị (Cloud Relay)",
            variable=self.mode_var,
            value="relay",
            font=FONT_BODY_SM,
            radiobutton_width=16,
            radiobutton_height=16,
            command=self._update_relay_disclosure,
        ).pack(side="left")

        # --------------------------------------------------------------------
        # Mode Frame A: 1-PC Direct Mode (Bot Token + Chat ID inline)
        # --------------------------------------------------------------------
        self.direct_bot_frame = ctk.CTkFrame(self.advanced_body, fg_color="transparent")

        ctk.CTkLabel(
            self.direct_bot_frame,
            text="Bot Token",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x")

        tok_shell = ctk.CTkFrame(
            self.direct_bot_frame,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.SM,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=34,
        )
        tok_shell.pack(fill="x", pady=(3, 10))
        tok_shell.pack_propagate(False)

        self.tele_token_entry = ctk.CTkEntry(
            tok_shell,
            placeholder_text="123456789:ABCdef...",
            show="●",
            height=30,
            border_width=0,
            fg_color="transparent",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.tele_token_entry.pack(side="left", fill="both", expand=True, padx=(8, 0))

        self.tok_eye_btn = ctk.CTkButton(
            tok_shell,
            text="",
            image=self._eye_show_icon,
            width=30,
            height=28,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            command=self._toggle_token_eye,
        )
        self.tok_eye_btn.pack(side="right", padx=3)

        ctk.CTkLabel(
            self.direct_bot_frame,
            text="Chat ID Chủ Nhân",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x")

        self.tele_chat_entry = ctk.CTkEntry(
            self.direct_bot_frame,
            placeholder_text="Ví dụ: 5123456789",
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.tele_chat_entry.pack(fill="x", pady=(3, 6))

        # --------------------------------------------------------------------
        # Mode Frame B: Multi-PC Cloud Relay Mode (URL + Secret + Optional Bot Sync)
        # --------------------------------------------------------------------
        self.relay_fields_frame = ctk.CTkFrame(self.advanced_body, fg_color="transparent")

        ctk.CTkLabel(
            self.relay_fields_frame,
            text="Cloud Relay URL",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x")

        self.tele_relay_entry = ctk.CTkEntry(
            self.relay_fields_frame,
            placeholder_text="https://your-relay.workers.dev",
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.tele_relay_entry.pack(fill="x", pady=(3, 10))

        ctk.CTkLabel(
            self.relay_fields_frame,
            text="Relay Secret",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x")

        sec_shell = ctk.CTkFrame(
            self.relay_fields_frame,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.SM,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=34,
        )
        sec_shell.pack(fill="x", pady=(3, 10))
        sec_shell.pack_propagate(False)

        self.tele_secret_entry = ctk.CTkEntry(
            sec_shell,
            placeholder_text="Mã bí mật RELAY_SECRET trên Cloudflare",
            show="●",
            height=30,
            border_width=0,
            fg_color="transparent",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.tele_secret_entry.pack(side="left", fill="both", expand=True, padx=(8, 0))

        self.sec_eye_btn = ctk.CTkButton(
            sec_shell,
            text="",
            image=self._eye_show_icon,
            width=30,
            height=28,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            command=self._toggle_secret_eye,
        )
        self.sec_eye_btn.pack(side="right", padx=3)

        # Compact Optional Bot Sync Row (secondary PCs don't need to re-enter Bot Token)
        self.relay_bot_bar = ctk.CTkFrame(
            self.relay_fields_frame,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.SM,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=42,
        )
        self.relay_bot_bar.pack(fill="x", pady=(2, 4))
        self.relay_bot_bar.pack_propagate(False)

        self.bot_summary_lbl = ctk.CTkLabel(
            self.relay_bot_bar,
            text="Bot Telegram: Dùng sẵn trên Worker",
            font=FONT_CAPTION,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        )
        self.bot_summary_lbl.pack(side="left", fill="x", expand=True, padx=(10, 6))

        self.open_bot_cfg_btn = ctk.CTkButton(
            self.relay_bot_bar,
            text="Đổi Bot / Chat ID",
            image=self._edit_icon,
            compound="left",
            font=FONT_CAPTION,
            width=128,
            height=28,
            corner_radius=RADII.XS,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._open_bot_config_dialog,
        )
        self.open_bot_cfg_btn.pack(side="right", padx=6)

        # Save Button + Sync Status pinned cleanly at bottom with breathing room
        bottom_area = ctk.CTkFrame(right_card, fg_color="transparent")
        bottom_area.pack(side="bottom", fill="x", padx=16, pady=(6, 14))

        self.save_tele_btn = ctk.CTkButton(
            bottom_area,
            text="Lưu Cấu Hình",
            image=self._check_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            height=38,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_save_telegram,
        )
        self.save_tele_btn.pack(fill="x")

        self.right_status_lbl = ctk.CTkLabel(
            bottom_area,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
            justify="left",
            wraplength=330,
        )
        self.right_status_lbl.pack(fill="x", pady=(6, 0))
        right_card.bind(
            "<Configure>",
            lambda e: self.right_status_lbl.configure(wraplength=max(250, e.width - 36)),
            add="+",
        )

        self._update_relay_disclosure()

    def _toggle_token_eye(self) -> None:
        self._token_visible = not self._token_visible
        self.tele_token_entry.configure(show="" if self._token_visible else "●")
        self.tok_eye_btn.configure(
            image=self._eye_hide_icon if self._token_visible else self._eye_show_icon
        )

    def _toggle_secret_eye(self) -> None:
        self._secret_visible = not self._secret_visible
        self.tele_secret_entry.configure(show="" if self._secret_visible else "●")
        self.sec_eye_btn.configure(
            image=self._eye_hide_icon if self._secret_visible else self._eye_show_icon
        )

    def _refresh_bot_summary_label(self) -> None:
        tok = self.tele_token_entry.get().strip()
        cid = self.tele_chat_entry.get().strip()
        if tok and cid:
            self.bot_summary_lbl.configure(
                text=f"Bot đồng bộ kèm: Chat ID {cid}",
                text_color=COLOR_INFO,
            )
        else:
            self.bot_summary_lbl.configure(
                text="Bot Telegram: Dùng sẵn trên Cloud Relay",
                text_color=THEME_INK_SECONDARY,
            )

    def _open_bot_config_dialog(self) -> None:
        if self._active_bot_dialog is not None and self._active_bot_dialog.winfo_exists():
            self._active_bot_dialog.lift()
            return

        def _apply_bot_creds(new_tok: str, new_cid: str) -> None:
            self.tele_token_entry.delete(0, "end")
            if new_tok:
                self.tele_token_entry.insert(0, new_tok)
            self.tele_chat_entry.delete(0, "end")
            if new_cid:
                self.tele_chat_entry.insert(0, new_cid)
            self._refresh_bot_summary_label()
            if new_tok and new_cid:
                self.right_status_lbl.configure(
                    text="Đã cập nhật Bot/Chat ID tạm thời. Bấm 'Lưu Cấu Hình' để đồng bộ lên Worker.",
                    text_color=COLOR_INFO,
                )
            else:
                self.right_status_lbl.configure(
                    text="Đã chuyển sang dùng cấu hình Bot có sẵn trên Cloud Relay.",
                    text_color=THEME_INK_MUTED,
                )

        self._active_bot_dialog = _TelegramBotConfigDialog(
            self.winfo_toplevel(),
            initial_token=self.tele_token_entry.get().strip(),
            initial_chat_id=self.tele_chat_entry.get().strip(),
            eye_show_icon=self._eye_show_icon,
            eye_hide_icon=self._eye_hide_icon,
            on_apply=_apply_bot_creds,
        )

    def _toggle_advanced(self) -> None:
        self._advanced_open = not self._advanced_open
        if self._advanced_open:
            self.advanced_body.pack(fill="x", padx=16, pady=(4, 6), after=self.advanced_toggle_btn)
            self.advanced_toggle_btn.configure(
                text="▾ Cấu hình nâng cao / Máy chủ gốc",
                image=self._chevron_down_icon,
            )
        else:
            self.advanced_body.pack_forget()
            self.advanced_toggle_btn.configure(
                text="▸ Cấu hình nâng cao / Máy chủ gốc",
                image=self._chevron_right_icon,
            )

    def _update_relay_disclosure(self) -> None:
        if self.mode_var.get() == "relay":
            self.direct_bot_frame.pack_forget()
            self.relay_fields_frame.pack(fill="x", pady=(0, 6))
            self._refresh_bot_summary_label()
        else:
            self.relay_fields_frame.pack_forget()
            self.direct_bot_frame.pack(fill="x", pady=(0, 6))
        self._update_relay_badge()
        self._render_fleet_devices(self._fleet_devices)

    def _update_relay_badge(self) -> None:
        enabled = bool(self.tele_enabled_var.get())
        if not enabled:
            self.relay_badge.configure(
                text="Chưa bật",
                text_color=THEME_INK_MUTED,
                fg_color=THEME_BADGE_NEUTRAL_BG,
            )
        elif self.mode_var.get() == "relay":
            url = self.tele_relay_entry.get().strip()
            sec = self.tele_secret_entry.get().strip()
            if url and sec:
                self.relay_badge.configure(
                    text="● Cloud Relay",
                    text_color=COLOR_INFO,
                    fg_color=THEME_BADGE_INFO_BG,
                )
            else:
                self.relay_badge.configure(
                    text="● Thiếu thông tin Relay",
                    text_color=COLOR_WARNING,
                    fg_color=THEME_BADGE_DANGER_BG,
                )
        else:
            self.relay_badge.configure(
                text="● 1 Máy tính (Trực tiếp)",
                text_color=COLOR_INFO,
                fg_color=THEME_BADGE_INFO_BG,
            )

    def load_telegram_settings(
        self,
        token: str,
        chat_id: str,
        enabled: bool,
        device_name: str = "",
        relay_url: str = "",
        relay_secret: str = "",
        current_device_id: str = "",
    ) -> None:
        self._current_device_id = current_device_id.strip()
        self.tele_enabled_var.set(bool(enabled))

        self.tele_token_entry.delete(0, "end")
        if token:
            self.tele_token_entry.insert(0, token)

        self.tele_chat_entry.delete(0, "end")
        if chat_id:
            self.tele_chat_entry.insert(0, chat_id)

        resolved_name = (device_name or "").strip() or get_default_device_name()
        self.tele_device_entry.delete(0, "end")
        self.tele_device_entry.insert(0, resolved_name)

        self.tele_relay_entry.delete(0, "end")
        if relay_url:
            self.tele_relay_entry.insert(0, relay_url)

        self.tele_secret_entry.delete(0, "end")
        if relay_secret:
            self.tele_secret_entry.insert(0, relay_secret)

        self.mode_var.set("relay" if relay_url.strip() else "direct")
        self._update_relay_disclosure()

    def _auto_refresh_fleet_if_ready(self) -> None:
        if self.mode_var.get() == "relay":
            url = self.tele_relay_entry.get().strip()
            sec = self.tele_secret_entry.get().strip()
            dev_name = self.tele_device_entry.get().strip() or get_default_device_name()
            if url and sec:
                if not bool(self.tele_enabled_var.get()) and self.on_fetch_fleet:
                    self.on_fetch_fleet(url, sec)
                elif self.on_probe_relay:
                    self.on_probe_relay(url, sec, dev_name)
                elif self.on_fetch_fleet:
                    self.on_fetch_fleet(url, sec)

    def _handle_probe_relay(self) -> None:
        url = self.tele_relay_entry.get().strip()
        sec = self.tele_secret_entry.get().strip()
        dev_name = self.tele_device_entry.get().strip() or get_default_device_name()
        if not url or not sec:
            self.left_status_lbl.configure(
                text="Hãy nhập Cloud Relay URL và Relay Secret trước khi kiểm tra.",
                text_color=COLOR_WARNING,
            )
            return
        self.left_status_lbl.configure(
            text="Đang kiểm tra kết nối & phiên bản Cloud Relay...",
            text_color=COLOR_INFO,
        )
        if self.on_probe_relay:
            self.on_probe_relay(url, sec, dev_name)
        elif self.on_fetch_fleet:
            self.on_fetch_fleet(url, sec)

    def _handle_refresh_fleet(self) -> None:
        url = self.tele_relay_entry.get().strip()
        sec = self.tele_secret_entry.get().strip()
        if not url or not sec:
            self.left_status_lbl.configure(
                text="Chế độ Cloud Relay cần có Cloud Relay URL và Relay Secret để tải danh sách máy.",
                text_color=COLOR_WARNING,
            )
            return
        self.left_status_lbl.configure(text="Đang tải danh sách thiết bị...", text_color=COLOR_INFO)
        if not bool(self.tele_enabled_var.get()) and self.on_fetch_fleet:
            self.on_fetch_fleet(url, sec)
        elif self.on_probe_relay:
            dev_name = self.tele_device_entry.get().strip() or get_default_device_name()
            self.on_probe_relay(url, sec, dev_name)
        elif self.on_fetch_fleet:
            self.on_fetch_fleet(url, sec)

    def mark_local_device_disconnected(
        self,
        removed_device_id: str,
        status_msg: str,
        is_warning: bool = False,
    ) -> None:
        """Disconnect local device state on UI and purge it from displayed fleet list."""
        self.tele_enabled_var.set(False)
        self._update_relay_badge()
        self._fleet_devices = [
            d for d in self._fleet_devices if d.device_id != removed_device_id
        ]
        self._render_fleet_devices(self._fleet_devices)
        color = COLOR_WARNING if is_warning else COLOR_SUCCESS
        self.left_status_lbl.configure(text=status_msg, text_color=color)
        self.right_status_lbl.configure(text=status_msg, text_color=color)

    def update_fleet_devices(self, devices: list[FleetDeviceInfo], error_msg: str = "") -> None:
        self._fleet_devices = list(devices)
        self._render_fleet_devices(self._fleet_devices)
        if error_msg:
            self.left_status_lbl.configure(text=error_msg, text_color=COLOR_DANGER)
            self.relay_badge.configure(
                text="● Lỗi Relay",
                text_color=COLOR_DANGER,
                fg_color=THEME_BADGE_DANGER_BG,
            )
        elif devices:
            online_cnt = sum(1 for d in devices if d.online)
            self.left_status_lbl.configure(
                text=f"Đang quản lý {len(devices)} thiết bị ({online_cnt} trực tuyến).",
                text_color=COLOR_SUCCESS,
            )
            if bool(self.tele_enabled_var.get()) and self.mode_var.get() == "relay":
                self.relay_badge.configure(
                    text="● Đã kết nối",
                    text_color=COLOR_SUCCESS,
                    fg_color=THEME_BADGE_SUCCESS_BG,
                )

    def show_probe_result(self, result: RelayHealthResult) -> None:
        """Update UI from `probe_relay_health` diagnostic check."""
        self._fleet_devices = list(result.devices)
        self._render_fleet_devices(self._fleet_devices)

        if result.ok:
            self.relay_badge.configure(
                text=f"● Đã kết nối v{result.version}",
                text_color=COLOR_SUCCESS,
                fg_color=THEME_BADGE_SUCCESS_BG,
            )
            self.left_status_lbl.configure(text=result.message, text_color=COLOR_SUCCESS)
            current_right = str(self.right_status_lbl.cget("text") or "")
            if not current_right or "Đang lưu" in current_right or "lỗi" in current_right.lower():
                self.right_status_lbl.configure(text=result.message, text_color=COLOR_SUCCESS)
        else:
            badge_txt = (
                f"● Worker v{result.version} cũ"
                if result.legacy_worker
                else "● Lỗi kết nối Relay"
            )
            badge_color = COLOR_WARNING if result.legacy_worker else COLOR_DANGER
            self.relay_badge.configure(
                text=badge_txt,
                text_color=badge_color,
                fg_color=THEME_BADGE_DANGER_BG,
            )
            self.left_status_lbl.configure(text=result.message, text_color=badge_color)
            self.right_status_lbl.configure(text=result.message, text_color=badge_color)

    def _render_fleet_devices(self, devices: list[FleetDeviceInfo]) -> None:
        for child in self.fleet_scroll.winfo_children():
            child.destroy()

        if not devices:
            msg = (
                "Chưa có dữ liệu đội máy.\nChọn 'Đa thiết bị (Cloud Relay)' để quản lý nhiều máy."
                if self.mode_var.get() == "direct"
                else "Chưa có thiết bị nào đăng ký trên Cloud Relay."
            )
            ctk.CTkLabel(
                self.fleet_scroll,
                text=msg,
                font=FONT_BODY_SM,
                text_color=THEME_INK_MUTED,
                justify="center",
            ).pack(pady=36, padx=12)
            return

        for dev in devices:
            row = ctk.CTkFrame(
                self.fleet_scroll,
                fg_color=THEME_SURFACE_CARD,
                corner_radius=RADII.SM,
                border_width=1,
                border_color=THEME_BORDER_SUBTLE,
                height=56,
            )
            row.pack(fill="x", padx=4, pady=3)
            row.pack_propagate(False)

            dot_color = COLOR_SUCCESS if dev.online else COLOR_DANGER
            dot = ctk.CTkFrame(row, width=8, height=8, corner_radius=4, fg_color=dot_color)
            dot.pack(side="left", padx=(10, 8))

            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="both", expand=True, pady=(5, 5))

            is_self = bool(self._current_device_id and dev.device_id == self._current_device_id)
            title_txt = f"{dev.device_name} (Máy này)" if is_self else dev.device_name
            ctk.CTkLabel(
                info,
                text=title_txt,
                font=FONT_BODY_BOLD if is_self else FONT_BODY_SM,
                text_color=THEME_INK_PRIMARY,
                anchor="w",
            ).pack(anchor="w")

            seen_txt = (
                "Đang trực tuyến"
                if dev.online
                else f"Ngoại tuyến · {format_relative_time_ms(dev.last_seen)}"
            )
            ctk.CTkLabel(
                info,
                text=f"{dev.device_id} · {seen_txt}",
                font=FONT_CAPTION,
                text_color=THEME_INK_MUTED,
                anchor="w",
            ).pack(anchor="w")

            ctk.CTkButton(
                row,
                text="",
                image=self._trash_icon,
                width=28,
                height=28,
                corner_radius=RADII.XS,
                fg_color="transparent",
                hover_color=THEME_BADGE_DANGER_BG,
                command=lambda d=dev: self._handle_remove_device(d),
            ).pack(side="right", padx=6)

        bind_mousewheel_recursive(self.fleet_scroll, self.fleet_scroll)

    def _handle_remove_device(self, dev: FleetDeviceInfo) -> None:
        if not messagebox.askyesno(
            title="Gỡ thiết bị khỏi Cloud Relay",
            message=f"Bạn muốn xóa thiết bị '{dev.device_name}' khỏi danh sách Cloud Relay?",
        ):
            return
        url = self.tele_relay_entry.get().strip()
        sec = self.tele_secret_entry.get().strip()
        if self.on_remove_fleet_device and url and sec:
            self.on_remove_fleet_device(url, sec, dev.device_id)

    def _handle_copy_pairing_code(self) -> None:
        url = self.tele_relay_entry.get().strip()
        sec = self.tele_secret_entry.get().strip()
        try:
            code = encode_pairing_code(url, sec)
        except ValueError as err:
            self.left_status_lbl.configure(text=str(err), text_color=COLOR_WARNING)
            return

        with contextlib.suppress(Exception):
            top = self.winfo_toplevel()
            top.clipboard_clear()
            top.clipboard_append(code)
            top.update()
        self.left_status_lbl.configure(
            text="✓ Đã sao chép Mã Ghép Nối (DP-PAIR:...) vào Clipboard.",
            text_color=COLOR_SUCCESS,
        )

    def _handle_paste_pairing_code(self) -> None:
        """Open confirmation modal pre-filled from Clipboard (never blindly overwrites URL)."""
        if self._active_paste_dialog is not None and self._active_paste_dialog.winfo_exists():
            self._active_paste_dialog.lift()
            return

        raw_clip = ""
        with contextlib.suppress(Exception):
            clip_txt = str(self.winfo_toplevel().clipboard_get() or "").strip()
            if clip_txt.startswith("DP-PAIR:"):
                raw_clip = clip_txt

        self._active_paste_dialog = _PastePairingDialog(
            self.winfo_toplevel(),
            on_apply=self._apply_pairing_code,
            initial_code=raw_clip,
        )

    def _apply_pairing_code(self, code: str) -> None:
        try:
            url, sec = decode_pairing_code(code)
        except ValueError as err:
            self.left_status_lbl.configure(text=str(err), text_color=COLOR_DANGER)
            return

        self.mode_var.set("relay")
        self._update_relay_disclosure()
        self.tele_relay_entry.delete(0, "end")
        self.tele_relay_entry.insert(0, url)
        self.tele_secret_entry.delete(0, "end")
        if sec:
            self.tele_secret_entry.insert(0, sec)
        self._update_relay_badge()

        host = urlparse(url).hostname or url
        self.left_status_lbl.configure(
            text=f"✓ Đã điền Relay ({host}). Đặt 'Tên Thiết Bị' rồi bấm 'Lưu Cấu Hình'.",
            text_color=COLOR_SUCCESS,
        )

    def _handle_quick_one_touch_pair(self) -> None:
        """One-touch quick fleet onboarding reading clipboard and applying in 1-click."""
        if self._active_quick_pair_dialog is not None and self._active_quick_pair_dialog.winfo_exists():
            self._active_quick_pair_dialog.lift()
            return

        raw_clip = ""
        with contextlib.suppress(Exception):
            clip_txt = str(self.winfo_toplevel().clipboard_get() or "").strip()
            if clip_txt.startswith("DP-PAIR:"):
                raw_clip = clip_txt

        current_dev = self.tele_device_entry.get().strip() or get_default_device_name()

        self._active_quick_pair_dialog = _QuickPairConfirmDialog(
            self.winfo_toplevel(),
            on_confirm=self._apply_quick_pair,
            initial_code=raw_clip,
            initial_device_name=current_dev,
        )

    def _apply_quick_pair(self, url: str, sec: str, dev_name: str) -> None:
        resolved_name = (dev_name or "").strip() or get_default_device_name()
        self.tele_device_entry.delete(0, "end")
        self.tele_device_entry.insert(0, resolved_name)

        self.mode_var.set("relay")
        self._update_relay_disclosure()
        self.tele_relay_entry.delete(0, "end")
        self.tele_relay_entry.insert(0, url)
        self.tele_secret_entry.delete(0, "end")
        if sec:
            self.tele_secret_entry.insert(0, sec)

        self.tele_enabled_var.set(True)
        self._update_relay_badge()

        tok = self.tele_token_entry.get().strip()
        cid = self.tele_chat_entry.get().strip()

        self.right_status_lbl.configure(
            text=f"✓ Đã thêm máy '{resolved_name}' vào Telegram thành công!",
            text_color=COLOR_SUCCESS,
        )
        self.left_status_lbl.configure(
            text=f"✓ Đã ghép nối Cloud Relay cho '{resolved_name}'. Đang phát tín hiệu trực tuyến...",
            text_color=COLOR_SUCCESS,
        )

        if self.on_save_telegram:
            self.on_save_telegram(tok, cid, True, resolved_name, url, sec)
        if self.on_probe_relay:
            self.on_probe_relay(url, sec, resolved_name)

    def _handle_test_telegram(self) -> None:
        token = self.tele_token_entry.get().strip()
        chat_id = self.tele_chat_entry.get().strip()
        is_relay = self.mode_var.get() == "relay"
        relay_url = self.tele_relay_entry.get().strip() if is_relay else ""
        relay_secret = self.tele_secret_entry.get().strip() if is_relay else ""
        device_name = self.tele_device_entry.get().strip() or get_default_device_name()

        if is_relay:
            if not relay_url or not relay_secret:
                self.left_status_lbl.configure(
                    text="Hãy nhập Cloud Relay URL và Relay Secret trước khi gửi thử.",
                    text_color=COLOR_WARNING,
                )
                return
        elif not token or not chat_id:
            self.left_status_lbl.configure(
                text="Chế độ 1 Máy tính cần nhập Bot Token và Chat ID trước khi gửi thử.",
                text_color=COLOR_WARNING,
            )
            return

        self.left_status_lbl.configure(text="Đang gửi tin nhắn thử nghiệm...", text_color=COLOR_INFO)
        if self.on_test_telegram:
            try:
                self.on_test_telegram(token, chat_id, relay_url, relay_secret, device_name)
            except TypeError:
                # Backward-compatible 2-arg callback support
                self.on_test_telegram(token, chat_id)  # type: ignore[call-arg]

    def _handle_save_telegram(self) -> None:
        token = self.tele_token_entry.get().strip()
        chat_id = self.tele_chat_entry.get().strip()
        enabled = bool(self.tele_enabled_var.get())
        device_name = self.tele_device_entry.get().strip()
        if not device_name:
            device_name = get_default_device_name()
            self.tele_device_entry.delete(0, "end")
            self.tele_device_entry.insert(0, device_name)

        is_relay = self.mode_var.get() == "relay"
        relay_url = self.tele_relay_entry.get().strip() if is_relay else ""
        relay_secret = self.tele_secret_entry.get().strip() if is_relay else ""

        if enabled:
            if is_relay:
                if not relay_url or not relay_secret:
                    self.right_status_lbl.configure(
                        text="Chế độ Cloud Relay cần nhập đủ Cloud Relay URL và Relay Secret.",
                        text_color=COLOR_DANGER,
                    )
                    return
            elif not token or not chat_id:
                self.right_status_lbl.configure(
                    text="Chế độ 1 Máy tính cần nhập đủ Bot Token và Chat ID.",
                    text_color=COLOR_DANGER,
                )
                return

        self._update_relay_badge()
        if not enabled:
            self.right_status_lbl.configure(
                text="✓ Đã lưu (đang tắt điều khiển từ xa qua Telegram).",
                text_color=THEME_INK_MUTED,
            )
        elif is_relay:
            self.right_status_lbl.configure(
                text=f"Đang lưu & kết nối '{device_name}' lên Cloud Relay...",
                text_color=COLOR_INFO,
            )
        else:
            self.right_status_lbl.configure(
                text=f"✓ Đã lưu chế độ 1 Máy tính cho '{device_name}'.",
                text_color=COLOR_SUCCESS,
            )

        if self.on_save_telegram:
            self.on_save_telegram(token, chat_id, enabled, device_name, relay_url, relay_secret)

    def show_sync_result(self, result: RelayConfigSyncResult) -> None:
        """Display result of background POST /api/config sync beneath Save button."""
        if result.ok:
            bot_tag = f"@{result.bot_username}" if result.bot_username else "Telegram Bot"
            self.right_status_lbl.configure(
                text=f"✓ Đã lưu & đồng bộ {bot_tag} lên Cloud Relay.",
                text_color=COLOR_SUCCESS,
            )
            self.relay_badge.configure(
                text="● Đã kết nối",
                text_color=COLOR_SUCCESS,
                fg_color=THEME_BADGE_SUCCESS_BG,
            )
        else:
            self.right_status_lbl.configure(
                text=f"✕ {result.message}",
                text_color=COLOR_DANGER,
            )
            self.relay_badge.configure(
                text="● Lỗi đồng bộ",
                text_color=COLOR_DANGER,
                fg_color=THEME_BADGE_DANGER_BG,
            )

    def show_test_result(self, ok: bool, message: str) -> None:
        self.left_status_lbl.configure(
            text=message,
            text_color=COLOR_SUCCESS if ok else COLOR_DANGER,
        )
