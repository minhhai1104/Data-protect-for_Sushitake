"""Synology NAS Profiles Configuration Subview (DATA PROTECT v3.0).

Clean v3.0 redesign:
- Eliminates the empty 280px left list pane in favor of a compact top profile
  selector bar (Dropdown + '+ Thêm' + 'Xóa' + live Online/Offline/Latency/Free badge).
- Balanced 2-column form inside a single flat card with Password Eye toggle.
- Clear inline validation & save confirmation (never fails silently, never jumps tabs).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

from src.domain.enums import ProtocolType
from src.domain.models import ConnectionTestResult, NasProfile
from src.domain.protocols import CredentialStore
from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_INFO_HOVER,
    COLOR_SUCCESS,
    FONT_BODY_BOLD,
    FONT_BODY_MD,
    FONT_BODY_SM,
    FONT_CAPTION,
    FONT_LOG_CONSOLE,
    RADII,
    THEME_BADGE_DANGER_BG,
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
)
from src.ui.viewmodels.formatters import format_bytes
from src.ui.views.test_connection_dialog import TestConnectionDialog


class NasProfilesView(ctk.CTkFrame):
    """Flat 2-column form for configuring, testing, and managing Synology NAS profiles."""

    def __init__(
        self,
        parent: Any,
        on_save_profile: Callable[[NasProfile, str], None] | None = None,
        on_delete_profile: Callable[[str], None] | None = None,
        credential_store: CredentialStore | None = None,
        on_test_result: Callable[[NasProfile, ConnectionTestResult], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color="transparent")

        self.on_save_profile = on_save_profile
        self.on_delete_profile = on_delete_profile
        self.credential_store = credential_store
        self.on_test_result = on_test_result

        self.profiles: list[NasProfile] = []
        self._label_to_profile: dict[str, NasProfile] = {}
        self.current_profile: NasProfile | None = None
        self._pass_visible = False

        self._plus_icon = get_icon("plus", size=14, accent="default")
        self._trash_icon = get_icon("trash", size=14, accent=COLOR_DANGER)
        self._eye_show_icon = get_icon("eye", size=15, accent="muted")
        self._eye_hide_icon = get_icon("eye_off", size=15, accent="muted")
        self._probe_icon = get_icon("refresh", size=14, accent="default")
        self._check_icon = get_icon("check", size=14, accent="white")

        self._build_ui()

    def _build_ui(self) -> None:
        # 1. Top Selector Bar
        top_bar = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        top_bar.pack(fill="x", pady=(0, 12))

        top_inner = ctk.CTkFrame(top_bar, fg_color="transparent")
        top_inner.pack(fill="x", padx=16, pady=10)

        ctk.CTkLabel(
            top_inner,
            text="Hồ sơ NAS:",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
        ).pack(side="left", padx=(0, 8))

        self.profile_dropdown = ctk.CTkOptionMenu(
            top_inner,
            values=["Chưa có hồ sơ NAS"],
            font=FONT_BODY_SM,
            height=34,
            width=260,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_INSET,
            button_color=THEME_SURFACE_ELEVATED,
            button_hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._on_dropdown_selected,
        )
        self.profile_dropdown.pack(side="left", padx=(0, 8))

        self.new_btn = ctk.CTkButton(
            top_inner,
            text="Thêm",
            image=self._plus_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=34,
            width=82,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_new_profile,
        )
        self.new_btn.pack(side="left", padx=(0, 6))

        self.del_btn = ctk.CTkButton(
            top_inner,
            text="Xóa",
            image=self._trash_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=34,
            width=76,
            corner_radius=RADII.MD,
            fg_color="transparent",
            hover_color=THEME_BADGE_DANGER_BG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=COLOR_DANGER,
            command=self._handle_delete_profile,
        )
        self.del_btn.pack(side="left")

        self.status_badge = ctk.CTkLabel(
            top_inner,
            text="● Chưa kiểm tra",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            fg_color=THEME_BADGE_NEUTRAL_BG,
            corner_radius=RADII.PILL,
            padx=10,
            pady=4,
        )
        self.status_badge.pack(side="right")

        # 2. Balanced 2-Column Profile Form Card
        form_card = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        form_card.pack(fill="both", expand=True)

        grid = ctk.CTkFrame(form_card, fg_color="transparent")
        grid.pack(fill="x", padx=20, pady=(18, 8))
        grid.grid_columnconfigure(0, weight=1, uniform="nas_col")
        grid.grid_columnconfigure(1, weight=1, uniform="nas_col")

        # Row 0: Tên NAS | MAC Wake-on-LAN
        self.name_entry = self._add_field(
            grid, 0, 0, "Tên đại diện NAS", "Ví dụ: Synology DS920+"
        )
        self.mac_entry = self._add_field(
            grid, 0, 1, "Địa chỉ MAC Wake-on-LAN (tùy chọn)", "00:11:32:XX:XX:XX", mono=True
        )

        # Row 1: Giao thức | Cổng
        proto_cell = ctk.CTkFrame(grid, fg_color="transparent")
        proto_cell.grid(row=1, column=0, sticky="ew", padx=(0, 10), pady=6)
        ctk.CTkLabel(
            proto_cell, text="Giao thức mạng", font=FONT_BODY_SM, text_color=THEME_INK_SECONDARY, anchor="w"
        ).pack(fill="x", pady=(0, 3))
        self.protocol_menu = ctk.CTkOptionMenu(
            proto_cell,
            values=[
                ProtocolType.SMB.value,
                ProtocolType.SFTP.value,
                ProtocolType.FTP.value,
                ProtocolType.FTPS.value,
            ],
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_INSET,
            button_color=THEME_SURFACE_ELEVATED,
            button_hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._on_protocol_changed,
        )
        self.protocol_menu.pack(fill="x")

        self.port_entry = self._add_field(grid, 1, 1, "Cổng kết nối (Port)", "445", mono=True)
        self.port_entry.insert(0, "445")

        # Row 2: IP / Hostname | Thư mục chia sẻ
        self.host_entry = self._add_field(
            grid, 2, 0, "Địa chỉ IP hoặc Hostname", "100.84.12.9 hoặc synology.local", mono=True
        )
        self.share_entry = self._add_field(
            grid, 2, 1, "Thư mục chia sẻ (Shared Folder)", "BackupShare hoặc /volume1/backup", mono=True
        )

        # Row 3: Tài khoản | Mật khẩu (with Eye toggle)
        self.user_entry = self._add_field(grid, 3, 0, "Tài khoản (Username)", "backup_admin")

        pass_cell = ctk.CTkFrame(grid, fg_color="transparent")
        pass_cell.grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=6)
        ctk.CTkLabel(
            pass_cell, text="Mật khẩu", font=FONT_BODY_SM, text_color=THEME_INK_SECONDARY, anchor="w"
        ).pack(fill="x", pady=(0, 3))

        pass_shell = ctk.CTkFrame(
            pass_cell,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.SM,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=34,
        )
        pass_shell.pack(fill="x")
        pass_shell.pack_propagate(False)

        self.pass_entry = ctk.CTkEntry(
            pass_shell,
            placeholder_text="Để trống nếu giữ nguyên mật khẩu cũ",
            show="●",
            height=30,
            border_width=0,
            fg_color="transparent",
            text_color=THEME_INK_PRIMARY,
            font=FONT_BODY_MD,
        )
        self.pass_entry.pack(side="left", fill="both", expand=True, padx=(8, 0))

        self.pass_eye_btn = ctk.CTkButton(
            pass_shell,
            text="",
            image=self._eye_show_icon,
            width=30,
            height=28,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            command=self._toggle_password_visibility,
        )
        self.pass_eye_btn.pack(side="right", padx=3)

        # Inline Validation / Result Banner
        self.feedback_lbl = ctk.CTkLabel(
            form_card,
            text="",
            font=FONT_BODY_SM,
            text_color=THEME_INK_MUTED,
            anchor="w",
        )
        self.feedback_lbl.pack(fill="x", padx=20, pady=(4, 6))

        # Action Row
        btn_row = ctk.CTkFrame(form_card, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(4, 18))

        self.test_btn = ctk.CTkButton(
            btn_row,
            text="Kiểm tra kết nối",
            image=self._probe_icon,
            compound="left",
            font=FONT_BODY_MD,
            height=38,
            width=156,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_test_connection,
        )
        self.test_btn.pack(side="left")

        self.save_btn = ctk.CTkButton(
            btn_row,
            text="Lưu Hồ sơ",
            image=self._check_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            height=38,
            width=144,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_save_profile,
        )
        self.save_btn.pack(side="right")

    def _add_field(
        self,
        grid: ctk.CTkFrame,
        row: int,
        col: int,
        label: str,
        placeholder: str,
        mono: bool = False,
    ) -> ctk.CTkEntry:
        cell = ctk.CTkFrame(grid, fg_color="transparent")
        padx = (0, 10) if col == 0 else (10, 0)
        cell.grid(row=row, column=col, sticky="ew", padx=padx, pady=6)

        ctk.CTkLabel(
            cell, text=label, font=FONT_BODY_SM, text_color=THEME_INK_SECONDARY, anchor="w"
        ).pack(fill="x", pady=(0, 3))

        entry = ctk.CTkEntry(
            cell,
            placeholder_text=placeholder,
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            font=FONT_LOG_CONSOLE if mono else FONT_BODY_MD,
        )
        entry.pack(fill="x")
        return entry

    def _toggle_password_visibility(self) -> None:
        self._pass_visible = not self._pass_visible
        self.pass_entry.configure(show="" if self._pass_visible else "●")
        self.pass_eye_btn.configure(
            image=self._eye_hide_icon if self._pass_visible else self._eye_show_icon
        )

    def _on_protocol_changed(self, protocol_str: str) -> None:
        self.port_entry.delete(0, "end")
        if protocol_str == ProtocolType.SMB.value:
            self.port_entry.insert(0, "445")
        elif protocol_str == ProtocolType.SFTP.value:
            self.port_entry.insert(0, "22")
        else:
            self.port_entry.insert(0, "21")

    def refresh_profiles(self, profiles: list[NasProfile], selected_id: str | None = None) -> None:
        self.profiles = list(profiles)
        self._label_to_profile.clear()

        if not self.profiles:
            self.profile_dropdown.configure(values=["Chưa có hồ sơ NAS"])
            self.profile_dropdown.set("Chưa có hồ sơ NAS")
            self._handle_new_profile()
            return

        labels: list[str] = []
        target_label: str | None = None
        for p in self.profiles:
            lbl = f"{p.name} ({p.protocol.value} · {p.host})"
            if lbl in self._label_to_profile:
                lbl = f"{lbl} [{p.profile_id[:4]}]"
            self._label_to_profile[lbl] = p
            labels.append(lbl)
            if selected_id and p.profile_id == selected_id:
                target_label = lbl

        self.profile_dropdown.configure(values=labels)
        chosen_lbl = target_label or labels[0]
        self.profile_dropdown.set(chosen_lbl)
        self.select_profile(self._label_to_profile[chosen_lbl])

    def _on_dropdown_selected(self, label: str) -> None:
        prof = self._label_to_profile.get(label)
        if prof is not None:
            self.select_profile(prof)

    def select_profile(self, profile: NasProfile) -> None:
        self.current_profile = profile
        self.name_entry.delete(0, "end")
        self.name_entry.insert(0, profile.name)

        self.protocol_menu.set(profile.protocol.value)
        self.port_entry.delete(0, "end")
        self.port_entry.insert(0, str(profile.port))

        self.host_entry.delete(0, "end")
        self.host_entry.insert(0, profile.host)

        self.user_entry.delete(0, "end")
        self.user_entry.insert(0, profile.username)

        self.pass_entry.delete(0, "end")

        self.share_entry.delete(0, "end")
        self.share_entry.insert(0, profile.share_or_root)

        self.mac_entry.delete(0, "end")
        if profile.mac_address:
            self.mac_entry.insert(0, profile.mac_address)

        self.del_btn.configure(state="normal")
        self.feedback_lbl.configure(text="", text_color=THEME_INK_MUTED)

    def _handle_new_profile(self) -> None:
        self.current_profile = None
        self.name_entry.delete(0, "end")
        self.name_entry.insert(0, "Synology NAS")
        self.protocol_menu.set(ProtocolType.SMB.value)
        self.port_entry.delete(0, "end")
        self.port_entry.insert(0, "445")
        self.host_entry.delete(0, "end")
        self.user_entry.delete(0, "end")
        self.pass_entry.delete(0, "end")
        self.share_entry.delete(0, "end")
        self.share_entry.insert(0, "BackupShare")
        self.mac_entry.delete(0, "end")
        self.del_btn.configure(state="disabled")
        self.status_badge.configure(
            text="● Hồ sơ mới",
            text_color=THEME_INK_MUTED,
            fg_color=THEME_BADGE_NEUTRAL_BG,
        )
        self.feedback_lbl.configure(text="", text_color=THEME_INK_MUTED)

    def _validate_and_build_profile(self) -> tuple[NasProfile | None, str]:
        name = self.name_entry.get().strip()
        host = self.host_entry.get().strip()
        user = self.user_entry.get().strip()
        share = self.share_entry.get().strip()

        if not name:
            return None, "Vui lòng nhập Tên đại diện NAS."
        if not host:
            return None, "Vui lòng nhập Địa chỉ IP hoặc Hostname của NAS."

        try:
            port = int(self.port_entry.get().strip())
            if port <= 0 or port > 65535:
                return None, "Cổng kết nối (Port) phải nằm trong khoảng 1–65535."
        except ValueError:
            return None, "Cổng kết nối (Port) phải là số nguyên hợp lệ."

        profile_id = (
            self.current_profile.profile_id
            if self.current_profile
            else f"prof_{uuid.uuid4().hex[:8]}"
        )
        cred_key = f"nas_cred_{profile_id}"

        prof = NasProfile(
            profile_id=profile_id,
            name=name,
            protocol=ProtocolType(self.protocol_menu.get()),
            host=host,
            port=port,
            username=user,
            credential_key=cred_key,
            share_or_root=share,
            mac_address=self.mac_entry.get().strip() or None,
            timeout_sec=30,
            passive_mode=True,
        )
        return prof, ""

    def _handle_save_profile(self) -> None:
        prof, err = self._validate_and_build_profile()
        if prof is None:
            self.feedback_lbl.configure(text=err, text_color=COLOR_DANGER)
            return

        password = self.pass_entry.get().strip()
        if self.on_save_profile:
            self.on_save_profile(prof, password)
        self.current_profile = prof
        self.feedback_lbl.configure(
            text=f"✓ Đã lưu hồ sơ '{prof.name}' thành công.",
            text_color=COLOR_SUCCESS,
        )

    def _handle_delete_profile(self) -> None:
        if not self.current_profile:
            return
        if not messagebox.askyesno(
            title="Xác nhận xóa hồ sơ NAS",
            message=f"Bạn có chắc chắn muốn xóa hồ sơ '{self.current_profile.name}'?",
        ):
            return
        if self.on_delete_profile:
            self.on_delete_profile(self.current_profile.profile_id)

    def _handle_test_connection(self) -> None:
        prof, err = self._validate_and_build_profile()
        if prof is None:
            self.feedback_lbl.configure(text=err, text_color=COLOR_DANGER)
            return

        self.feedback_lbl.configure(text="", text_color=THEME_INK_MUTED)
        password = self.pass_entry.get().strip()

        def _on_res(res: ConnectionTestResult) -> None:
            self.update_probe_status(res)
            if self.on_test_result:
                self.on_test_result(prof, res)

        TestConnectionDialog(
            self.winfo_toplevel(),
            profile=prof,
            password=password,
            credential_store=self.credential_store,
            on_result=_on_res,
        )

    def update_probe_status(self, result: ConnectionTestResult) -> None:
        """Update the live NAS connection status pill badge after TestConnectionDialog."""
        if result.ok:
            cap = f" · Trống {format_bytes(result.free_space_bytes)}" if result.free_space_bytes is not None else ""
            self.status_badge.configure(
                text=f"● Online · {result.latency_ms:.1f} ms{cap}",
                text_color=COLOR_SUCCESS,
                fg_color=THEME_BADGE_SUCCESS_BG,
            )
            self.feedback_lbl.configure(
                text=f"✓ Kết nối NAS ổn định ({result.latency_ms:.1f} ms{cap}).",
                text_color=COLOR_SUCCESS,
            )
        else:
            self.status_badge.configure(
                text="✕ Offline / Lỗi",
                text_color=COLOR_DANGER,
                fg_color=THEME_BADGE_DANGER_BG,
            )
            self.feedback_lbl.configure(
                text=f"✕ {result.message}",
                text_color=COLOR_DANGER,
            )
