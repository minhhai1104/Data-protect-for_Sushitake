"""Data Protect View (Tab 1: Két Dữ Liệu) for DATA PROTECT v3.0.

Implements DESIGN.md v3.0 ("One Glance, One Action"):
- Flat 1-layer card layout (Zero Box Soup, zero fixed progress/log/MachineGuid clutter).
- Smart header with status summary badge, destination selector (Local vs NAS),
  '+ Thêm mục', and 1 context-aware primary action button ('Khóa Tất Cả' / 'Khôi Phục Tất Cả').
- Each job row displays 1 status indicator bar, concise Consolas metadata,
  1 contextual action button ('Khóa ngay' / 'Khôi phục' / 'Khôi phục từ két'),
  and a sleek '⋯' popup menu (Sửa cấu hình, Mở thư mục, Xóa mục).
- 100% Non-Blocking UI Thread: reads snapshots pushed from MultiVaultWorkerThread.
"""

from __future__ import annotations

import contextlib
import logging
import os
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

from src.domain.enums import JobLockStatus
from src.domain.models import ProtectedVaultJob
from src.services.multi_vault_service import MultiVaultService
from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_INFO_HOVER,
    COLOR_SUCCESS,
    COLOR_WARNING,
    FONT_BODY_BOLD,
    FONT_BODY_SM,
    FONT_CAPTION,
    FONT_LOG_CONSOLE,
    FONT_TITLE_MD,
    FONT_TITLE_SM,
    RADII,
    THEME_BADGE_DANGER_BG,
    THEME_BADGE_NEUTRAL_BG,
    THEME_BADGE_SUCCESS_BG,
    THEME_BADGE_WARNING_BG,
    THEME_BORDER_STRONG,
    THEME_BORDER_SUBTLE,
    THEME_INK_MUTED,
    THEME_INK_PRIMARY,
    THEME_SURFACE_CARD,
    THEME_SURFACE_ELEVATED,
    bind_mousewheel_recursive,
)
from src.ui.viewmodels.formatters import format_bytes, truncate_path
from src.ui.views.job_editor_dialog import JobEditorDialog

logger = logging.getLogger(__name__)

_DEST_LOCAL_LABEL = "Đích: Chỉ Két Ổ D"
_DEST_NAS_LABEL = "Đích: Két Ổ D + NAS"


class DataProtectView(ctk.CTkFrame):
    """Flat v3.0 workspace for managing Multi-Folder Encrypted Vault jobs."""

    def __init__(
        self,
        parent: Any,
        multi_vault_service: MultiVaultService | None = None,
        on_lock_all_jobs: Callable[[bool], None] | None = None,
        on_unlock_all_jobs: Callable[[], None] | None = None,
        on_lock_single_job: Callable[[str, bool], None] | None = None,
        on_unlock_single_job: Callable[[str], None] | None = None,
        on_storage_mode_changed: Callable[[bool], None] | None = None,
        on_request_inspect: Callable[[], None] | None = None,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color="transparent")

        self.multi_vault_service = multi_vault_service or MultiVaultService()
        self.on_lock_all_jobs = on_lock_all_jobs
        self.on_unlock_all_jobs = on_unlock_all_jobs
        self.on_lock_single_job = on_lock_single_job
        self.on_unlock_single_job = on_unlock_single_job
        self.on_storage_mode_changed = on_storage_mode_changed
        self.on_request_inspect = on_request_inspect
        self.on_log = on_log

        self._is_busy = False
        self._all_locked_mode = False
        self._cached_jobs: list[ProtectedVaultJob] = []
        self._cached_vault_sizes: dict[str, int] = {}
        self._row_widgets: dict[str, dict[str, Any]] = {}
        self._rendered_job_ids: list[str] = []
        self._using_scrollable = False
        self._active_menu_popup: ctk.CTkToplevel | None = None
        self._outside_click_bind_id: str | None = None
        self._menu_bind_after_id: str | None = None
        self._active_editor_dialog: JobEditorDialog | None = None

        self.sync_to_nas_var = ctk.BooleanVar(value=False)

        # Icons
        self._plus_icon = get_icon("plus", size=14, accent="default")
        self._lock_white_icon = get_icon("lock", size=15, accent="white")
        self._unlock_emerald_icon = get_icon("unlock", size=15, accent=COLOR_SUCCESS)
        self._unlock_white_icon = get_icon("unlock", size=15, accent="white")
        self._alert_icon = get_icon("alert", size=15, accent=COLOR_WARNING)
        self._folder_icon = get_icon("folder", size=18, accent="muted")
        self._more_icon = get_icon("more", size=16, accent="muted")
        self._vault_empty_icon = get_icon("vault", size=44, accent="muted")
        self._edit_icon = get_icon("edit", size=14, accent="default")
        self._trash_icon = get_icon("trash", size=14, accent=COLOR_DANGER)

        self._build_ui()
        self.refresh_jobs_list()

    def _emit_log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    def _build_ui(self) -> None:
        # 1. Header (56px)
        header = ctk.CTkFrame(self, fg_color="transparent", height=56)
        header.pack(fill="x", padx=20, pady=(14, 12))
        header.pack_propagate(False)

        left_hdr = ctk.CTkFrame(header, fg_color="transparent")
        left_hdr.pack(side="left", fill="y")

        title_row = ctk.CTkFrame(left_hdr, fg_color="transparent")
        title_row.pack(anchor="w", expand=True)

        self.title_lbl = ctk.CTkLabel(
            title_row,
            text="Két Dữ Liệu",
            font=FONT_TITLE_MD,
            text_color=THEME_INK_PRIMARY,
        )
        self.title_lbl.pack(side="left")

        self.summary_badge = ctk.CTkLabel(
            title_row,
            text="Chưa có mục",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            fg_color=THEME_BADGE_NEUTRAL_BG,
            corner_radius=RADII.PILL,
            padx=10,
            pady=3,
        )
        self.summary_badge.pack(side="left", padx=(10, 0))

        right_hdr = ctk.CTkFrame(header, fg_color="transparent")
        right_hdr.pack(side="right", pady=8)

        self.dest_menu = ctk.CTkOptionMenu(
            right_hdr,
            values=[_DEST_LOCAL_LABEL, _DEST_NAS_LABEL],
            font=FONT_BODY_SM,
            height=34,
            width=164,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            button_color=THEME_SURFACE_ELEVATED,
            button_hover_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_dest_changed,
        )
        self.dest_menu.set(_DEST_LOCAL_LABEL)
        self.dest_menu.pack(side="left", padx=(0, 8))

        self.add_job_btn = ctk.CTkButton(
            right_hdr,
            text="Thêm mục",
            image=self._plus_icon,
            compound="left",
            font=FONT_BODY_SM,
            height=34,
            width=106,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_add_job,
        )
        self.add_job_btn.pack(side="left", padx=(0, 8))

        self.smart_action_btn = ctk.CTkButton(
            right_hdr,
            text="Khóa Tất Cả",
            image=self._lock_white_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            height=34,
            width=138,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_smart_primary_action,
        )
        self.smart_action_btn.pack(side="left")

        # 2. List Host Area (Flat CTkFrame for <=5 jobs, CTkScrollableFrame for >5 jobs)
        self.list_outer = ctk.CTkFrame(self, fg_color="transparent")
        self.list_outer.pack(fill="both", expand=True, padx=20, pady=(0, 8))

        self.flat_list_frame = ctk.CTkFrame(self.list_outer, fg_color="transparent")
        self.scroll_list_frame = ctk.CTkScrollableFrame(self.list_outer, fg_color="transparent")
        self.flat_list_frame.pack(fill="both", expand=True)
        self._active_list_container: Any = self.flat_list_frame

    def set_storage_mode_pref(self, sync_to_nas: bool) -> None:
        """Restore persisted storage destination preference without triggering save loop."""
        self.sync_to_nas_var.set(bool(sync_to_nas))
        self.dest_menu.set(_DEST_NAS_LABEL if sync_to_nas else _DEST_LOCAL_LABEL)

    def _handle_dest_changed(self, value: str) -> None:
        is_nas = value == _DEST_NAS_LABEL
        self.sync_to_nas_var.set(is_nas)

        # Persist sync_to_nas on all custom non-Zalo jobs
        for job in self.multi_vault_service.list_jobs():
            if job.job_id == "job_zalo_default":
                continue
            if job.sync_to_nas != is_nas:
                with contextlib.suppress(Exception):
                    self.multi_vault_service.save_job(replace(job, sync_to_nas=is_nas))

        if self.on_storage_mode_changed:
            self.on_storage_mode_changed(is_nas)
        self._emit_log(f"[Két Dữ Liệu] Chuyển nơi lưu mặc định sang: {value}")

    def _ensure_container_mode(self, need_scroll: bool) -> None:
        if need_scroll == self._using_scrollable:
            return
        self._clear_list_rows()
        if need_scroll:
            self.flat_list_frame.pack_forget()
            self.scroll_list_frame.pack(fill="both", expand=True)
            self._active_list_container = self.scroll_list_frame
        else:
            self.scroll_list_frame.pack_forget()
            self.flat_list_frame.pack(fill="both", expand=True)
            self._active_list_container = self.flat_list_frame
        self._using_scrollable = need_scroll

    def _clear_list_rows(self) -> None:
        self._row_widgets.clear()
        self._rendered_job_ids.clear()
        for child in self.flat_list_frame.winfo_children():
            child.destroy()
        for child in self.scroll_list_frame.winfo_children():
            child.destroy()

    def refresh_jobs_list(
        self,
        jobs: list[ProtectedVaultJob] | None = None,
        vault_sizes: dict[str, int] | None = None,
    ) -> None:
        """Render or update custom protected jobs from memory/snapshot (zero UI disk I/O)."""
        if jobs is not None:
            self._cached_jobs = list(jobs)
        else:
            self._cached_jobs = self.multi_vault_service.list_jobs()

        if vault_sizes is not None:
            self._cached_vault_sizes = dict(vault_sizes)

        # Only exclude job_zalo_default (never hide user jobs whose name contains "zalo")
        custom_jobs = [j for j in self._cached_jobs if j.job_id != "job_zalo_default"]

        if not custom_jobs:
            self._ensure_container_mode(False)
            if self._rendered_job_ids != ["__EMPTY__"]:
                self._clear_list_rows()
                self._rendered_job_ids = ["__EMPTY__"]
                self._render_empty_state(self._active_list_container)
            self._update_header_summary([])
            return

        need_scroll = len(custom_jobs) > 5
        self._ensure_container_mode(need_scroll)

        new_ids = [j.job_id for j in custom_jobs]
        if new_ids != self._rendered_job_ids:
            self._clear_list_rows()
            self._rendered_job_ids = new_ids
            for job in custom_jobs:
                self._create_job_row(self._active_list_container, job)
            if need_scroll:
                bind_mousewheel_recursive(self.scroll_list_frame, self.scroll_list_frame)
        else:
            for job in custom_jobs:
                self._update_job_row(job)

        self._update_header_summary(custom_jobs)
        self._apply_busy_to_rows()

    def _render_empty_state(self, container: ctk.CTkFrame) -> None:
        empty_box = ctk.CTkFrame(
            container,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        empty_box.pack(fill="both", expand=True, pady=(8, 4))

        center = ctk.CTkFrame(empty_box, fg_color="transparent")
        center.place(relx=0.5, rely=0.5, anchor="center")

        ctk.CTkLabel(center, text="", image=self._vault_empty_icon).pack(pady=(0, 10))
        ctk.CTkLabel(
            center,
            text="Chưa có mục dữ liệu nào được bảo vệ",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
        ).pack()
        ctk.CTkLabel(
            center,
            text="Thêm thư mục tài liệu, mã nguồn hoặc dữ liệu cá nhân để khóa két an toàn.",
            font=FONT_BODY_SM,
            text_color=THEME_INK_MUTED,
        ).pack(pady=(4, 16))
        self._empty_add_btn = ctk.CTkButton(
            center,
            text="Thêm mục đầu tiên",
            image=self._plus_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            height=36,
            width=170,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_add_job,
        )
        self._empty_add_btn.pack()

    def _update_header_summary(self, custom_jobs: list[ProtectedVaultJob]) -> None:
        if not custom_jobs:
            self.summary_badge.configure(
                text="Chưa có mục",
                text_color=THEME_INK_MUTED,
                fg_color=THEME_BADGE_NEUTRAL_BG,
            )
            self._all_locked_mode = False
            self.smart_action_btn.configure(
                text="Khóa Tất Cả",
                image=self._lock_white_icon,
                fg_color=COLOR_INFO,
                hover_color=COLOR_INFO_HOVER,
                border_width=0,
                text_color="#FFFFFF",
                state="disabled",
            )
            return

        locked_count = sum(1 for j in custom_jobs if j.status == JobLockStatus.LOCKED)
        partial_count = sum(1 for j in custom_jobs if j.status == JobLockStatus.PARTIAL)
        unlocked_count = len(custom_jobs) - locked_count - partial_count

        if partial_count > 0:
            self.summary_badge.configure(
                text=f"! {partial_count} mục cần kiểm tra",
                text_color=COLOR_DANGER,
                fg_color=THEME_BADGE_DANGER_BG,
            )
        elif unlocked_count == 0:
            self.summary_badge.configure(
                text=f"✓ Đã khóa {locked_count}/{len(custom_jobs)}",
                text_color=COLOR_SUCCESS,
                fg_color=THEME_BADGE_SUCCESS_BG,
            )
        else:
            self.summary_badge.configure(
                text=f"● {unlocked_count} mục đang mở",
                text_color=COLOR_WARNING,
                fg_color=THEME_BADGE_WARNING_BG,
            )

        self._all_locked_mode = (unlocked_count == 0 and partial_count == 0)
        if self._all_locked_mode:
            self.smart_action_btn.configure(
                text="Khôi Phục Tất Cả",
                image=self._unlock_emerald_icon,
                fg_color="transparent",
                hover_color=THEME_BADGE_SUCCESS_BG,
                border_width=1,
                border_color=COLOR_SUCCESS,
                text_color=COLOR_SUCCESS,
                state="disabled" if self._is_busy else "normal",
            )
        else:
            self.smart_action_btn.configure(
                text="Khóa Tất Cả",
                image=self._lock_white_icon,
                fg_color=COLOR_INFO,
                hover_color=COLOR_INFO_HOVER,
                border_width=0,
                text_color="#FFFFFF",
                state="disabled" if self._is_busy else "normal",
            )

    def _create_job_row(self, container: Any, job: ProtectedVaultJob) -> None:
        card = ctk.CTkFrame(
            container,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=74,
        )
        card.pack(fill="x", pady=(0, 8))
        card.pack_propagate(False)

        accent_bar = ctk.CTkFrame(card, width=4, corner_radius=2, fg_color=COLOR_WARNING)
        accent_bar.pack(side="left", fill="y", padx=(4, 0), pady=8)

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(side="left", fill="both", expand=True, padx=(10, 12), pady=10)

        chk_var = ctk.BooleanVar(value=job.is_selected)
        chk = ctk.CTkCheckBox(
            inner,
            text="",
            width=22,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=4,
            variable=chk_var,
            command=lambda jid=job.job_id, v=chk_var: self._on_toggle_job(jid, v.get()),
        )
        chk.pack(side="left", padx=(0, 8))

        icon_lbl = ctk.CTkLabel(inner, text="", image=self._folder_icon)
        icon_lbl.pack(side="left", padx=(0, 10))

        # Middle info column
        info_col = ctk.CTkFrame(inner, fg_color="transparent")
        info_col.pack(side="left", fill="both", expand=True)

        top_line = ctk.CTkFrame(info_col, fg_color="transparent")
        top_line.pack(fill="x", pady=(2, 1))

        name_lbl = ctk.CTkLabel(
            top_line,
            text=job.name,
            font=FONT_BODY_BOLD,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        )
        name_lbl.pack(side="left")

        status_badge = ctk.CTkLabel(
            top_line,
            text="",
            font=FONT_CAPTION,
            corner_radius=RADII.PILL,
            padx=8,
            pady=1,
        )
        status_badge.pack(side="left", padx=(8, 0))

        sub_lbl = ctk.CTkLabel(
            info_col,
            text="",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_MUTED,
            anchor="w",
        )
        sub_lbl.pack(fill="x", anchor="w")

        # Right action area (1 contextual action + direct Edit button + '...' menu button)
        right_box = ctk.CTkFrame(inner, fg_color="transparent")
        right_box.pack(side="right", padx=(10, 0))

        action_btn = ctk.CTkButton(
            right_box,
            text="Khóa ngay",
            font=FONT_BODY_SM,
            height=32,
            width=124,
            corner_radius=RADII.MD,
            command=lambda jid=job.job_id: self._handle_contextual_action(jid),
        )
        action_btn.pack(side="left", padx=(0, 6))

        edit_btn = ctk.CTkButton(
            right_box,
            text="",
            image=self._edit_icon,
            width=32,
            height=32,
            corner_radius=RADII.MD,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            command=lambda jid=job.job_id: self._handle_edit_by_id(jid),
        )
        edit_btn.pack(side="left", padx=(0, 6))

        more_btn = ctk.CTkButton(
            right_box,
            text="",
            image=self._more_icon,
            width=32,
            height=32,
            corner_radius=RADII.MD,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            command=lambda jid=job.job_id: self._open_row_menu(jid),
        )
        more_btn.pack(side="left")

        self._row_widgets[job.job_id] = {
            "job": job,
            "card": card,
            "accent_bar": accent_bar,
            "chk_var": chk_var,
            "chk": chk,
            "name_lbl": name_lbl,
            "status_badge": status_badge,
            "sub_lbl": sub_lbl,
            "action_btn": action_btn,
            "edit_btn": edit_btn,
            "more_btn": more_btn,
        }
        self._update_job_row(job)

    def _update_job_row(self, job: ProtectedVaultJob) -> None:
        w = self._row_widgets.get(job.job_id)
        if not w:
            return
        w["job"] = job
        w["chk_var"].set(job.is_selected)
        w["name_lbl"].configure(text=job.name)

        vault_size = self._cached_vault_sizes.get(job.job_id, job.total_bytes)

        if job.status == JobLockStatus.LOCKED:
            w["accent_bar"].configure(fg_color=COLOR_SUCCESS)
            w["status_badge"].configure(
                text="Đã khóa",
                text_color=COLOR_SUCCESS,
                fg_color=THEME_BADGE_SUCCESS_BG,
            )
            w["sub_lbl"].configure(
                text=f"{format_bytes(vault_size)} · {truncate_path(job.vault_file_path, 48)}"
            )
            w["action_btn"].configure(
                text="Khôi phục",
                image=self._unlock_emerald_icon,
                compound="left",
                fg_color="transparent",
                hover_color=THEME_BADGE_SUCCESS_BG,
                border_width=1,
                border_color=COLOR_SUCCESS,
                text_color=COLOR_SUCCESS,
            )
        elif job.status == JobLockStatus.PARTIAL:
            w["accent_bar"].configure(fg_color=COLOR_DANGER)
            w["status_badge"].configure(
                text="Cần kiểm tra",
                text_color=COLOR_DANGER,
                fg_color=THEME_BADGE_DANGER_BG,
            )
            w["sub_lbl"].configure(
                text=f"{job.file_count:,} tệp PC & két cùng tồn tại · {truncate_path(job.vault_file_path, 34)}"
            )
            w["action_btn"].configure(
                text="Khôi phục từ két",
                image=self._alert_icon,
                compound="left",
                fg_color=THEME_BADGE_WARNING_BG,
                hover_color=THEME_BADGE_DANGER_BG,
                border_width=1,
                border_color=COLOR_WARNING,
                text_color=COLOR_WARNING,
            )
        else:
            w["accent_bar"].configure(fg_color=COLOR_WARNING)
            w["status_badge"].configure(
                text="Đang mở trên PC",
                text_color=COLOR_WARNING,
                fg_color=THEME_BADGE_WARNING_BG,
            )
            w["sub_lbl"].configure(
                text=f"{job.file_count:,} tệp · {format_bytes(job.total_bytes)} trên PC · {len(job.source_paths)} thư mục"
            )
            w["action_btn"].configure(
                text="Khóa ngay",
                image=self._lock_white_icon,
                compound="left",
                fg_color=COLOR_INFO,
                hover_color=COLOR_INFO_HOVER,
                border_width=0,
                text_color="#FFFFFF",
            )

    def _handle_contextual_action(self, job_id: str) -> None:
        w = self._row_widgets.get(job_id)
        if not w or self._is_busy:
            return
        job: ProtectedVaultJob = w["job"]
        if job.status in (JobLockStatus.LOCKED, JobLockStatus.PARTIAL):
            if self.on_unlock_single_job:
                self.on_unlock_single_job(job_id)
        elif self.on_lock_single_job:
            self.on_lock_single_job(job_id, self.sync_to_nas_var.get())

    def _handle_smart_primary_action(self) -> None:
        if self._is_busy:
            return
        if self._all_locked_mode:
            if self.on_unlock_all_jobs:
                self.on_unlock_all_jobs()
        elif self.on_lock_all_jobs:
            self.on_lock_all_jobs(self.sync_to_nas_var.get())

    def _open_row_menu(self, job_id: str) -> None:
        if self._is_busy:
            return
        w = self._row_widgets.get(job_id)
        if not w:
            return
        job: ProtectedVaultJob = w["job"]
        anchor: ctk.CTkButton = w["more_btn"]

        self._dismiss_row_menu()

        popup = ctk.CTkToplevel(self.winfo_toplevel())
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(fg_color=THEME_SURFACE_ELEVATED)

        menu_box = ctk.CTkFrame(
            popup,
            fg_color=THEME_SURFACE_ELEVATED,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
        )
        menu_box.pack(fill="both", expand=True)

        def _exec(fn: Callable[[], None]) -> None:
            self._dismiss_row_menu()
            self.after(15, fn)

        ctk.CTkButton(
            menu_box,
            text="Sửa cấu hình",
            image=self._edit_icon,
            compound="left",
            anchor="w",
            font=FONT_BODY_SM,
            height=30,
            width=190,
            corner_radius=RADII.SM,
            fg_color="transparent",
            hover_color=THEME_SURFACE_CARD,
            text_color=THEME_INK_PRIMARY,
            command=lambda j=job: _exec(lambda: self._open_edit_job_dialog(j)),
        ).pack(fill="x", padx=6, pady=(6, 2))

        ctk.CTkButton(
            menu_box,
            text="Mở thư mục trong Explorer",
            image=self._folder_icon,
            compound="left",
            anchor="w",
            font=FONT_BODY_SM,
            height=30,
            width=190,
            corner_radius=RADII.SM,
            fg_color="transparent",
            hover_color=THEME_SURFACE_CARD,
            text_color=THEME_INK_PRIMARY,
            command=lambda j=job: _exec(lambda: self._open_job_in_explorer(j)),
        ).pack(fill="x", padx=6, pady=2)

        ctk.CTkFrame(menu_box, height=1, fg_color=THEME_BORDER_SUBTLE).pack(fill="x", padx=8, pady=3)

        ctk.CTkButton(
            menu_box,
            text="Xóa mục",
            image=self._trash_icon,
            compound="left",
            anchor="w",
            font=FONT_BODY_SM,
            height=30,
            width=190,
            corner_radius=RADII.SM,
            fg_color="transparent",
            hover_color=THEME_BADGE_DANGER_BG,
            text_color=COLOR_DANGER,
            command=lambda j=job: _exec(lambda: self._handle_delete_job(j)),
        ).pack(fill="x", padx=6, pady=(2, 6))

        popup.update_idletasks()
        bx = anchor.winfo_rootx() + anchor.winfo_width() - popup.winfo_reqwidth()
        by = anchor.winfo_rooty() + anchor.winfo_height() + 4
        popup.geometry(f"+{max(10, bx)}+{max(10, by)}")
        popup.lift()
        popup.bind("<Escape>", lambda _e: self._dismiss_row_menu())
        self._active_menu_popup = popup

        top = self.winfo_toplevel()

        def _on_global_click(event: Any) -> None:
            p = self._active_menu_popup
            if p is None or not p.winfo_exists():
                return
            try:
                px, py = p.winfo_rootx(), p.winfo_rooty()
                pw, ph = p.winfo_width(), p.winfo_height()
                if not (px <= event.x_root <= px + pw and py <= event.y_root <= py + ph):
                    self._dismiss_row_menu()
            except Exception:
                self._dismiss_row_menu()

        def _bind_outside() -> None:
            self._menu_bind_after_id = None
            if not self.winfo_exists() or self._active_menu_popup is None:
                return
            with contextlib.suppress(Exception):
                self._outside_click_bind_id = top.bind("<Button-1>", _on_global_click, add="+")

        if self._menu_bind_after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._menu_bind_after_id)
        self._menu_bind_after_id = self.after(30, _bind_outside)

    def _dismiss_row_menu(self) -> None:
        if self._menu_bind_after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._menu_bind_after_id)
            self._menu_bind_after_id = None
        if self._outside_click_bind_id is not None:
            with contextlib.suppress(Exception):
                self.winfo_toplevel().unbind("<Button-1>", self._outside_click_bind_id)
            self._outside_click_bind_id = None
        if self._active_menu_popup is not None:
            with contextlib.suppress(Exception):
                self._active_menu_popup.destroy()
            self._active_menu_popup = None

    def _open_job_in_explorer(self, job: ProtectedVaultJob) -> None:
        candidates = [Path(p) for p in job.source_paths if p]
        candidates.append(Path(job.vault_file_path).parent)
        for cand in candidates:
            if cand.exists():
                with contextlib.suppress(Exception):
                    if hasattr(os, "startfile"):
                        os.startfile(str(cand))
                    return
        self._emit_log(f"[Két Dữ Liệu] Không tìm thấy thư mục tồn tại cho '{job.name}'.")

    def _on_toggle_job(self, job_id: str, is_selected: bool) -> None:
        self.multi_vault_service.select_job(job_id, is_selected)
        if job_id in self._row_widgets:
            self._row_widgets[job_id]["job"] = replace(
                self._row_widgets[job_id]["job"], is_selected=is_selected
            )

    def _handle_add_job(self) -> None:
        if self._active_editor_dialog is not None and self._active_editor_dialog.winfo_exists():
            self._active_editor_dialog.lift()
            self._active_editor_dialog.focus_force()
            return
        dialog = JobEditorDialog(
            self.winfo_toplevel(),
            on_save=self._on_save_new_job,
            multi_vault_service=self.multi_vault_service,
            default_sync_nas=bool(self.sync_to_nas_var.get()),
        )
        self._active_editor_dialog = dialog
        dialog.lift()
        dialog.focus_force()

    def _on_save_new_job(self, job: ProtectedVaultJob) -> None:
        self.multi_vault_service.save_job(job)
        self._emit_log(f"[Két Dữ Liệu] Đã thêm mục mới '{job.name}' -> {job.vault_file_path}")
        if self.on_request_inspect:
            self.on_request_inspect()
        else:
            self.refresh_jobs_list()

    def _handle_edit_by_id(self, job_id: str) -> None:
        if self._is_busy:
            return
        fresh = self.multi_vault_service.get_job(job_id)
        if fresh is None and job_id in self._row_widgets:
            fresh = self._row_widgets[job_id]["job"]
        if fresh is not None:
            self._open_edit_job_dialog(fresh)

    def _open_edit_job_dialog(self, job: ProtectedVaultJob) -> None:
        if self._active_editor_dialog is not None and self._active_editor_dialog.winfo_exists():
            self._active_editor_dialog.destroy()
        fresh = self.multi_vault_service.get_job(job.job_id) or job
        dialog = JobEditorDialog(
            self.winfo_toplevel(),
            job=fresh,
            on_save=self._on_update_job,
            multi_vault_service=self.multi_vault_service,
            default_sync_nas=bool(self.sync_to_nas_var.get()),
        )
        self._active_editor_dialog = dialog
        dialog.lift()
        dialog.focus_force()

    def _on_update_job(self, job: ProtectedVaultJob) -> None:
        self.multi_vault_service.save_job(job)
        self._emit_log(f"[Két Dữ Liệu] Đã cập nhật cấu hình '{job.name}'.")
        if self.on_request_inspect:
            self.on_request_inspect()
        else:
            self.refresh_jobs_list()

    def _handle_delete_job(self, job: ProtectedVaultJob) -> None:
        if job.status in (JobLockStatus.LOCKED, JobLockStatus.PARTIAL):
            state_txt = "ĐÃ KHÓA" if job.status == JobLockStatus.LOCKED else "CẦN KIỂM TRA (PARTIAL)"
            confirm = messagebox.askyesno(
                title="Cảnh Báo Xóa Mục Đang Có Két Mã Hóa",
                message=(
                    f"Mục '{job.name}' hiện đang ở trạng thái {state_txt}!\n\n"
                    f"Tệp két mã hóa: {job.vault_file_path}\n\n"
                    "Xóa mục này khỏi danh sách sẽ KHÔNG tự động giải mã dữ liệu và có thể khiến bạn "
                    "quên vị trí tệp két. Bạn nên bấm 'Khôi phục' trước khi xóa.\n\n"
                    "Bạn có chắc chắn vẫn muốn xóa mục này khỏi danh sách?"
                ),
                icon="warning",
            )
        else:
            confirm = messagebox.askyesno(
                title="Xác nhận xóa mục",
                message=f"Bạn có chắc muốn xóa mục '{job.name}' khỏi danh sách bảo vệ?",
            )

        if confirm:
            self.multi_vault_service.delete_job(job.job_id)
            self._emit_log(f"[Két Dữ Liệu] Đã xóa mục '{job.name}'.")
            if self.on_request_inspect:
                self.on_request_inspect()
            else:
                self.refresh_jobs_list()

    def _apply_busy_to_rows(self) -> None:
        state = "disabled" if self._is_busy else "normal"
        for w in self._row_widgets.values():
            w["chk"].configure(state=state)
            w["action_btn"].configure(state=state)
            w["edit_btn"].configure(state=state)
            w["more_btn"].configure(state=state)

    def set_busy(self, busy: bool) -> None:
        """Disable/enable header and all child card controls during background work."""
        self._is_busy = busy
        state = "disabled" if busy else "normal"
        self.add_job_btn.configure(state=state)
        self.dest_menu.configure(state=state)
        if not self._cached_jobs or not [j for j in self._cached_jobs if j.job_id != "job_zalo_default"]:
            self.smart_action_btn.configure(state="disabled")
        else:
            self.smart_action_btn.configure(state=state)
        if hasattr(self, "_empty_add_btn") and self._empty_add_btn.winfo_exists():
            self._empty_add_btn.configure(state=state)
        self._apply_busy_to_rows()

    def destroy(self) -> None:
        self._dismiss_row_menu()
        if self._active_editor_dialog is not None:
            with contextlib.suppress(Exception):
                self._active_editor_dialog.destroy()
            self._active_editor_dialog = None
        super().destroy()
