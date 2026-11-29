"""Modal Dialog for creating and editing a Protected Vault Job (v3.0.2).

Guarantees unclipped visibility of all 3 security options across 100%-150%
Windows DPI scaling by packing bottom action buttons first and placing options
inside a clear bordered card, with keep_empty_skeleton defaulting to False.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog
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
    FONT_BODY_BOLD,
    FONT_BODY_MD,
    FONT_BODY_SM,
    FONT_CAPTION,
    FONT_LOG_CONSOLE,
    FONT_TITLE_SM,
    RADII,
    THEME_BORDER_STRONG,
    THEME_BORDER_SUBTLE,
    THEME_CANVAS,
    THEME_INK_MUTED,
    THEME_INK_PRIMARY,
    THEME_INK_SECONDARY,
    THEME_SURFACE_CARD,
    THEME_SURFACE_ELEVATED,
    THEME_SURFACE_INSET,
    bind_mousewheel_recursive,
)
from src.ui.viewmodels.formatters import format_bytes, truncate_path


def _norm_path_cmp(path_str: str) -> str:
    return os.path.normcase(os.path.abspath(path_str.strip()))


class JobEditorDialog(ctk.CTkToplevel):
    """Modal dialog for creating or updating a ProtectedVaultJob."""

    def __init__(
        self,
        parent: Any,
        job: ProtectedVaultJob | None = None,
        on_save: Callable[[ProtectedVaultJob], None] | None = None,
        multi_vault_service: MultiVaultService | None = None,
        default_sync_nas: bool = False,
    ) -> None:
        super().__init__(parent)
        self.job = job
        self.on_save = on_save
        self.multi_vault_service = multi_vault_service
        self.default_sync_nas = default_sync_nas

        is_edit = job is not None
        self.title("Chỉnh Sửa Mục Bảo Vệ" if is_edit else "Thêm Mục Bảo Vệ Mới")
        self.geometry("580x630")
        self.minsize(540, 580)
        self.resizable(True, True)
        self.configure(fg_color=THEME_CANVAS)

        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        try:
            px = parent.winfo_x()
            py = parent.winfo_y()
            pw = parent.winfo_width()
            ph = parent.winfo_height()
            x = max(30, px + (pw - 580) // 2)
            y = max(30, py + (ph - 630) // 2)
        except Exception:
            x = max(30, (self.winfo_screenwidth() - 580) // 2)
            y = max(30, (self.winfo_screenheight() - 630) // 2)
        self.geometry(f"580x630+{x}+{y}")

        self.source_paths_list: list[str] = list(job.source_paths) if job else []
        self._vault_manually_edited = is_edit
        self._suppress_vault_trace = False

        self._plus_icon = get_icon("plus", size=14, accent="default")
        self._folder_icon = get_icon("folder", size=14, accent="default")
        self._remove_icon = get_icon("close", size=12, accent="muted")

        self._build_ui()
        self.bind("<Return>", lambda _e: self._handle_save())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(20, self.name_entry.focus_set)

    def _suggest_unique_vault_path(self, name: str) -> str:
        if self.multi_vault_service is not None:
            return self.multi_vault_service.generate_unique_vault_path(name)
        base_dir = Path("D:/DriverStore") if Path("D:/").exists() else Path.cwd() / "DriverStore"
        slug = "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_") or "vcache"
        if slug == "sys32cache":
            slug = "vcache"
        return str(base_dir / f"{slug[:28]}.dat")

    def _build_ui(self) -> None:
        wrapper = ctk.CTkFrame(self, fg_color="transparent")
        wrapper.pack(fill="both", expand=True, padx=20, pady=16)

        # Pack bottom action bar FIRST so it is never clipped or overlapping options
        btn_bar = ctk.CTkFrame(wrapper, fg_color="transparent")
        btn_bar.pack(side="bottom", fill="x", pady=(8, 0))

        ctk.CTkButton(
            btn_bar,
            text="Hủy",
            font=FONT_BODY_MD,
            height=38,
            width=96,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_SECONDARY,
            command=self.destroy,
        ).pack(side="right")

        self.save_btn = ctk.CTkButton(
            btn_bar,
            text="Lưu Cấu Hình",
            font=FONT_BODY_BOLD,
            height=38,
            width=155,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_save,
        )
        self.save_btn.pack(side="right", padx=(0, 8))

        self.error_lbl = ctk.CTkLabel(
            wrapper,
            text="",
            font=FONT_CAPTION,
            text_color=COLOR_DANGER,
            anchor="w",
            justify="left",
            wraplength=530,
        )
        self.error_lbl.pack(side="bottom", fill="x", pady=(4, 0))

        # Header
        ctk.CTkLabel(
            wrapper,
            text="Chỉnh Sửa Mục Bảo Vệ" if self.job else "Thêm Mục Bảo Vệ Mới",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        # 1. Job Name
        ctk.CTkLabel(
            wrapper,
            text="Tên mục bảo vệ",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x")

        initial_name = self.job.name if self.job else "Thư mục bảo vệ mới"
        self.name_var = ctk.StringVar(value=initial_name)
        self.name_entry = ctk.CTkEntry(
            wrapper,
            textvariable=self.name_var,
            font=FONT_BODY_MD,
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.name_entry.pack(fill="x", pady=(3, 8))
        self.name_var.trace_add("write", self._on_name_changed)

        # 2. Source Directories List (with individual remove buttons)
        src_hdr = ctk.CTkFrame(wrapper, fg_color="transparent")
        src_hdr.pack(fill="x", pady=(0, 4))

        ctk.CTkLabel(
            src_hdr,
            text="Thư mục nguồn cần bảo vệ",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(side="left")

        ctk.CTkButton(
            src_hdr,
            text="Thêm thư mục",
            image=self._plus_icon,
            compound="left",
            font=FONT_CAPTION,
            height=26,
            width=116,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._browse_add_folder,
        ).pack(side="right")

        self.sources_scroll = ctk.CTkScrollableFrame(
            wrapper,
            height=90,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.sources_scroll.pack(fill="x", pady=(0, 8))
        self._refresh_sources_display()

        # 3. Vault Output Path + Free Disk Space Indicator
        ctk.CTkLabel(
            wrapper,
            text="Đường dẫn tệp két mã hóa (.dat)",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x")

        out_box = ctk.CTkFrame(wrapper, fg_color="transparent")
        out_box.pack(fill="x", pady=(3, 2))

        default_out = (
            self.job.vault_file_path
            if self.job
            else self._suggest_unique_vault_path(initial_name)
        )
        self.vault_path_var = ctk.StringVar(value=default_out)
        self.vault_entry = ctk.CTkEntry(
            out_box,
            textvariable=self.vault_path_var,
            font=FONT_LOG_CONSOLE,
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_INSET,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
        )
        self.vault_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.vault_path_var.trace_add("write", self._on_vault_path_changed)

        ctk.CTkButton(
            out_box,
            text="Duyệt...",
            image=self._folder_icon,
            compound="left",
            font=FONT_BODY_SM,
            width=84,
            height=34,
            corner_radius=RADII.SM,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_PRIMARY,
            command=self._browse_vault_path,
        ).pack(side="right")

        self.disk_space_lbl = ctk.CTkLabel(
            wrapper,
            text="",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        )
        self.disk_space_lbl.pack(fill="x", pady=(0, 8))
        self._update_disk_space_hint()

        # Hidden associated processes variable retained cleanly
        proc_str = ", ".join(self.job.associated_processes) if self.job else ""
        self.proc_var = ctk.StringVar(value=proc_str)
        self.shield_var = ctk.BooleanVar(value=False)

        # 4. 3 Clear Security Options inside dedicated bordered card (never clipped!)
        ctk.CTkLabel(
            wrapper,
            text="Tùy chọn bảo vệ",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        options_card = ctk.CTkFrame(
            wrapper,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        options_card.pack(fill="x", pady=(0, 4))

        self.wipe_var = ctk.BooleanVar(
            value=self.job.wipe_source_after_lock if self.job else True
        )
        self.wipe_chk = ctk.CTkCheckBox(
            options_card,
            text="Xóa sạch dữ liệu & cây thư mục trên PC sau khi xác thực két",
            variable=self.wipe_var,
            font=FONT_BODY_SM,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=4,
            command=self._sync_skeleton_option_state,
        )
        self.wipe_chk.pack(anchor="w", padx=12, pady=(10, 4))

        self.skeleton_var = ctk.BooleanVar(
            value=self.job.keep_empty_skeleton if self.job else False
        )
        self.skeleton_chk = ctk.CTkCheckBox(
            options_card,
            text="Giữ lại vỏ thư mục gốc cấp 1 rỗng (không giữ cây thư mục con)",
            variable=self.skeleton_var,
            font=FONT_BODY_SM,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=4,
        )
        self.skeleton_chk.pack(anchor="w", padx=12, pady=4)

        self.nas_var = ctk.BooleanVar(
            value=self.job.sync_to_nas if self.job else self.default_sync_nas
        )
        self.nas_chk = ctk.CTkCheckBox(
            options_card,
            text="Sao lưu thêm tệp két lên NAS Synology",
            variable=self.nas_var,
            font=FONT_BODY_SM,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=4,
        )
        self.nas_chk.pack(anchor="w", padx=12, pady=(4, 10))

        self._sync_skeleton_option_state()

    def _sync_skeleton_option_state(self) -> None:
        if self.wipe_var.get():
            self.skeleton_chk.configure(state="normal")
        else:
            self.skeleton_var.set(False)
            self.skeleton_chk.configure(state="disabled")

    def _on_name_changed(self, *_args: Any) -> None:
        if self.job is None and not self._vault_manually_edited:
            suggested = self._suggest_unique_vault_path(self.name_var.get().strip())
            self._suppress_vault_trace = True
            self.vault_path_var.set(suggested)
            self._suppress_vault_trace = False
            self._update_disk_space_hint()

    def _on_vault_path_changed(self, *_args: Any) -> None:
        if not self._suppress_vault_trace:
            self._vault_manually_edited = True
        self._update_disk_space_hint()

    def _update_disk_space_hint(self) -> None:
        vpath = self.vault_path_var.get().strip()
        if not vpath:
            self.disk_space_lbl.configure(text="", text_color=THEME_INK_MUTED)
            return
        free_bytes = MultiVaultService.get_disk_free_bytes(Path(vpath).parent)
        if free_bytes > 0:
            self.disk_space_lbl.configure(
                text=f"Còn trống: {format_bytes(free_bytes)}",
                text_color=COLOR_SUCCESS if free_bytes > 500 * 1024 * 1024 else COLOR_DANGER,
            )
        else:
            self.disk_space_lbl.configure(
                text="Không đọc được dung lượng trống ổ đĩa đích",
                text_color=THEME_INK_MUTED,
            )

    def _refresh_sources_display(self) -> None:
        for child in self.sources_scroll.winfo_children():
            child.destroy()

        if not self.source_paths_list:
            ctk.CTkLabel(
                self.sources_scroll,
                text="Chưa có thư mục nguồn nào. Bấm '+ Thêm thư mục' để chọn.",
                font=FONT_BODY_SM,
                text_color=THEME_INK_MUTED,
            ).pack(pady=24, padx=12)
            return

        for idx, folder_path in enumerate(self.source_paths_list):
            row = ctk.CTkFrame(
                self.sources_scroll,
                fg_color=THEME_SURFACE_CARD,
                corner_radius=RADII.SM,
                border_width=1,
                border_color=THEME_BORDER_SUBTLE,
                height=32,
            )
            row.pack(fill="x", padx=4, pady=2)
            row.pack_propagate(False)

            ctk.CTkLabel(
                row,
                text=truncate_path(folder_path, 56),
                font=FONT_LOG_CONSOLE,
                text_color=THEME_INK_PRIMARY,
                anchor="w",
            ).pack(side="left", fill="x", expand=True, padx=(10, 4))

            ctk.CTkButton(
                row,
                text="",
                image=self._remove_icon,
                width=26,
                height=24,
                corner_radius=RADII.XS,
                fg_color="transparent",
                hover_color=THEME_SURFACE_ELEVATED,
                command=lambda i=idx: self._remove_source_at(i),
            ).pack(side="right", padx=4)

        bind_mousewheel_recursive(self.sources_scroll, self.sources_scroll)

    def _remove_source_at(self, idx: int) -> None:
        if 0 <= idx < len(self.source_paths_list):
            self.source_paths_list.pop(idx)
            self._refresh_sources_display()

    def _browse_add_folder(self) -> None:
        chosen = filedialog.askdirectory(title="Chọn Thư Mục Nguồn Cần Bảo Vệ")
        if chosen:
            norm = os.path.normpath(chosen)
            if norm not in self.source_paths_list:
                self.source_paths_list.append(norm)
                self._refresh_sources_display()
                self.error_lbl.configure(text="")

    def _browse_vault_path(self) -> None:
        curr = self.vault_path_var.get().strip()
        curr_p = Path(curr) if curr else Path("D:/DriverStore/vault.dat")
        init_dir = (
            str(curr_p.parent)
            if curr_p.parent.exists()
            else ("D:/" if Path("D:/").exists() else str(Path.home()))
        )
        chosen = filedialog.asksaveasfilename(
            title="Chọn Vị Trí & Tên Tệp Két Mã Hóa",
            initialdir=init_dir,
            initialfile=curr_p.name or "vault.dat",
            defaultextension=".dat",
            filetypes=[("Encrypted Vault (*.dat, *.bin)", "*.dat;*.bin"), ("All Files", "*.*")],
        )
        if chosen:
            self._vault_manually_edited = True
            self._suppress_vault_trace = True
            self.vault_path_var.set(os.path.normpath(chosen))
            self._suppress_vault_trace = False
            self._update_disk_space_hint()
            self.error_lbl.configure(text="")

    def _check_vault_collision(self, candidate_path: str, current_job_id: str) -> str | None:
        if self.multi_vault_service is None:
            return None
        cand_cmp = _norm_path_cmp(candidate_path)
        for existing in self.multi_vault_service.list_jobs():
            if existing.job_id != current_job_id and _norm_path_cmp(existing.vault_file_path) == cand_cmp:
                return existing.name
        return None

    def _handle_save(self) -> None:
        name = self.name_var.get().strip()
        if not name:
            self.error_lbl.configure(text="Vui lòng nhập tên cho mục bảo vệ.")
            self.name_entry.focus_set()
            return

        if not self.source_paths_list:
            self.error_lbl.configure(text="Vui lòng thêm ít nhất 1 thư mục nguồn cần bảo vệ.")
            return

        vault_path = self.vault_path_var.get().strip()
        if not vault_path:
            self.error_lbl.configure(text="Vui lòng chọn đường dẫn tệp két mã hóa.")
            self.vault_entry.focus_set()
            return

        job_id = self.job.job_id if self.job else f"job_{uuid.uuid4().hex[:8]}"
        colliding_name = self._check_vault_collision(vault_path, job_id)
        if colliding_name is not None:
            self.error_lbl.configure(
                text=f"Đường dẫn két này đang được dùng bởi '{colliding_name}'. Vui lòng chọn tên tệp khác."
            )
            self.vault_entry.focus_set()
            return

        raw_procs = self.proc_var.get().strip()
        procs = tuple(p.strip() for p in raw_procs.split(",") if p.strip())
        status = self.job.status if self.job else JobLockStatus.UNLOCKED

        saved_job = ProtectedVaultJob(
            job_id=job_id,
            name=name,
            source_paths=tuple(self.source_paths_list),
            vault_file_path=vault_path,
            associated_processes=procs,
            wipe_source_after_lock=self.wipe_var.get(),
            keep_empty_skeleton=self.skeleton_var.get(),
            enable_anti_sync_shield=False,
            sync_to_nas=self.nas_var.get(),
            is_selected=self.job.is_selected if self.job else True,
            status=status,
            last_locked_at=self.job.last_locked_at if self.job else None,
            last_unlocked_at=self.job.last_unlocked_at if self.job else None,
            file_count=self.job.file_count if self.job else 0,
            total_bytes=self.job.total_bytes if self.job else 0,
            icon_type="folder",
        )

        if self.on_save:
            try:
                self.on_save(saved_job)
            except ValueError as err:
                self.error_lbl.configure(text=str(err))
                return
        self.destroy()
