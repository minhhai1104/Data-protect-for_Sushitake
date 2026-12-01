"""Zalo Space View (Tab 2: Không Gian Zalo) for DATA PROTECT v3.0.

Implements DESIGN.md v3.0 ("Centered Security Shield"):
- Clean, distraction-free Zero-Scroll frame with fixed title 'Không Gian Zalo'.
- Centered Hero Shield Card (56px monochrome vector shield, status headline,
  concise Consolas subtitle, and 1 large primary button).
- Flat 3-column telemetry strip directly below Hero Card:
  TIẾN TRÌNH ZALO | KHIÊN CHỐNG ĐỒNG BỘ | NƠI LƯU KÉT (with 'Thay đổi' + 'Đồng bộ thêm lên NAS').
- 1 Collapsible Drawer ('▸ Xem chi tiết 3 phân vùng dữ liệu Zalo', collapsed by default)
  displaying ZaloData, ZaloPC, Zalo Received Files purely from background VaultSnapshotEvent
  (zero os.walk / .stat() on the UI thread).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog
from typing import Any

import customtkinter as ctk

from src.domain.enums import AntiSyncShieldStatus, JobLockStatus
from src.domain.models import ProtectedVaultJob, ZaloVaultConfig, ZaloVaultStatus
from src.services.multi_vault_service import MultiVaultService
from src.services.zalo_vault_service import ZaloVaultService
from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_INFO,
    COLOR_INFO_HOVER,
    COLOR_SUCCESS,
    COLOR_SUCCESS_HOVER,
    COLOR_WARNING,
    FONT_BODY_BOLD,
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
from src.ui.viewmodels.formatters import format_bytes, truncate_path


class ZaloVaultView(ctk.CTkFrame):
    """Tab 2 View: Centered Security Shield for Zalo Desktop privacy protection."""

    def __init__(
        self,
        parent: Any,
        multi_vault_service: MultiVaultService | None = None,
        on_lock_zalo: Callable[[bool], None] | None = None,
        on_unlock_zalo: Callable[[], None] | None = None,
        on_refresh_status: Callable[[ZaloVaultConfig], None] | None = None,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color="transparent")

        self.multi_vault_service = multi_vault_service or MultiVaultService()
        self.on_lock_zalo = on_lock_zalo
        self.on_unlock_zalo = on_unlock_zalo
        self.on_refresh_status = on_refresh_status
        self.on_log = on_log

        self.current_config: ZaloVaultConfig = ZaloVaultService.detect_default_paths()
        self.current_status: ZaloVaultStatus | None = None
        self._current_zalo_job: ProtectedVaultJob | None = self.multi_vault_service.get_job("job_zalo_default")
        self._current_vault_size: int = 0
        self._partition_stats: dict[str, tuple[bool, int, int]] = {}
        self._is_busy = False
        self._drawer_expanded = False
        self._is_locked_state = False

        self.sync_to_nas_var = ctk.BooleanVar(
            value=bool(self._current_zalo_job.sync_to_nas) if self._current_zalo_job else False
        )
        self.zalo_vault_path_var = ctk.StringVar(
            value=(
                self._current_zalo_job.vault_file_path
                if self._current_zalo_job and self._current_zalo_job.vault_file_path
                else self.multi_vault_service.get_default_vault_output_path("sys32cache")
            )
        )

        # Crisp monochrome vector icons
        self._shield_emerald = get_icon("shield", size=56, accent=COLOR_SUCCESS)
        self._shield_amber = get_icon("shield", size=56, accent=COLOR_WARNING)
        self._refresh_icon = get_icon("refresh", size=14, accent="default")
        self._lock_white_icon = get_icon("lock", size=16, accent="white")
        self._unlock_white_icon = get_icon("unlock", size=16, accent="white")
        self._edit_icon = get_icon("edit", size=12, accent=COLOR_INFO)
        self._chev_right = get_icon("chevron_right", size=14, accent="muted")
        self._chev_down = get_icon("chevron_down", size=14, accent="muted")
        self._folder_icon = get_icon("folder", size=15, accent="muted")

        self._build_ui()
        self._render_state()

    def _emit_log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    def _build_ui(self) -> None:
        # 1. Header (56px) — Title permanently fixed to 'Không Gian Zalo'
        header = ctk.CTkFrame(self, fg_color="transparent", height=56)
        header.pack(fill="x", padx=20, pady=(14, 12))
        header.pack_propagate(False)

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", fill="y")

        self.title_lbl = ctk.CTkLabel(
            title_col,
            text="Không Gian Zalo",
            font=FONT_TITLE_MD,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        )
        self.title_lbl.pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="Bảo vệ dữ liệu Zalo Desktop & Khiên chống đồng bộ QR",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        self.refresh_btn = ctk.CTkButton(
            header,
            text="Làm mới",
            image=self._refresh_icon,
            compound="left",
            font=FONT_BODY_SM,
            width=102,
            height=34,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._handle_refresh,
        )
        self.refresh_btn.pack(side="right", pady=6)

        # 2. Centered Security Shield Hero Card
        self.hero_card = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.XL,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.hero_card.pack(fill="x", padx=20, pady=(0, 12))

        hero_stack = ctk.CTkFrame(self.hero_card, fg_color="transparent")
        hero_stack.pack(fill="x", padx=28, pady=24)

        self.hero_shield_lbl = ctk.CTkLabel(
            hero_stack,
            text="",
            image=self._shield_amber,
        )
        self.hero_shield_lbl.pack(pady=(0, 12))

        self.hero_title_lbl = ctk.CTkLabel(
            hero_stack,
            text="Zalo Đang Hoạt Động Trên PC",
            font=FONT_TITLE_MD,
            text_color=THEME_INK_PRIMARY,
        )
        self.hero_title_lbl.pack()

        self.hero_sub_lbl = ctk.CTkLabel(
            hero_stack,
            text="Đang kiểm tra trạng thái dữ liệu Zalo...",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_MUTED,
        )
        self.hero_sub_lbl.pack(pady=(6, 18))

        self.hero_btn_row = ctk.CTkFrame(hero_stack, fg_color="transparent")
        self.hero_btn_row.pack()

        self.hero_action_btn = ctk.CTkButton(
            self.hero_btn_row,
            text="Khóa & Làm Trắng Zalo",
            image=self._lock_white_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            height=44,
            width=245,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self._handle_primary_action,
        )
        self.hero_action_btn.pack(side="left")

        self.hero_clean_qr_btn = ctk.CTkButton(
            self.hero_btn_row,
            text="Dọn lại màn hình QR",
            font=FONT_BODY_SM,
            height=44,
            width=165,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=COLOR_WARNING,
            text_color=COLOR_WARNING,
            command=self._handle_clean_qr_only,
        )

        # 3. Flat 3-Metric Strip directly below Hero Card
        self.metrics_strip = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.metrics_strip.pack(fill="x", padx=20, pady=(0, 12))

        strip_grid = ctk.CTkFrame(self.metrics_strip, fg_color="transparent")
        strip_grid.pack(fill="x", padx=12, pady=14)
        strip_grid.grid_columnconfigure(0, weight=1, uniform="z_col")
        strip_grid.grid_columnconfigure(1, weight=0)
        strip_grid.grid_columnconfigure(2, weight=1, uniform="z_col")
        strip_grid.grid_columnconfigure(3, weight=0)
        strip_grid.grid_columnconfigure(4, weight=1, uniform="z_col")

        # Col 1: TIẾN TRÌNH ZALO
        col1 = ctk.CTkFrame(strip_grid, fg_color="transparent")
        col1.grid(row=0, column=0, sticky="nsew", padx=10)
        ctk.CTkLabel(
            col1, text="TIẾN TRÌNH ZALO", font=FONT_CAPTION, text_color=THEME_INK_MUTED, anchor="w"
        ).pack(anchor="w")
        self.proc_val_lbl = ctk.CTkLabel(
            col1, text="Đang kiểm tra...", font=FONT_TITLE_SM, text_color=THEME_INK_PRIMARY, anchor="w"
        )
        self.proc_val_lbl.pack(anchor="w", pady=(4, 2))
        self.proc_sub_lbl = ctk.CTkLabel(
            col1, text="Zalo.exe · ZaloCall.exe", font=FONT_CAPTION, text_color=THEME_INK_MUTED, anchor="w"
        )
        self.proc_sub_lbl.pack(anchor="w")

        ctk.CTkFrame(strip_grid, width=1, fg_color=THEME_BORDER_SUBTLE).grid(row=0, column=1, sticky="ns", pady=2)

        # Col 2: KHIÊN CHỐNG ĐỒNG BỘ
        col2 = ctk.CTkFrame(strip_grid, fg_color="transparent")
        col2.grid(row=0, column=2, sticky="nsew", padx=10)
        ctk.CTkLabel(
            col2, text="KHIÊN CHỐNG ĐỒNG BỘ", font=FONT_CAPTION, text_color=THEME_INK_MUTED, anchor="w"
        ).pack(anchor="w")
        self.shield_val_lbl = ctk.CTkLabel(
            col2, text="Chưa kiểm tra", font=FONT_TITLE_SM, text_color=THEME_INK_PRIMARY, anchor="w"
        )
        self.shield_val_lbl.pack(anchor="w", pady=(4, 2))
        self.shield_sub_lbl = ctk.CTkLabel(
            col2, text="Ngăn đồng bộ tin nhắn qua QR", font=FONT_CAPTION, text_color=THEME_INK_MUTED, anchor="w"
        )
        self.shield_sub_lbl.pack(anchor="w")

        ctk.CTkFrame(strip_grid, width=1, fg_color=THEME_BORDER_SUBTLE).grid(row=0, column=3, sticky="ns", pady=2)

        # Col 3: NƠI LƯU KÉT
        col3 = ctk.CTkFrame(strip_grid, fg_color="transparent")
        col3.grid(row=0, column=4, sticky="nsew", padx=10)
        ctk.CTkLabel(
            col3, text="NƠI LƯU KÉT", font=FONT_CAPTION, text_color=THEME_INK_MUTED, anchor="w"
        ).pack(anchor="w")

        path_row = ctk.CTkFrame(col3, fg_color="transparent")
        path_row.pack(fill="x", pady=(4, 4))

        self.vault_path_lbl = ctk.CTkLabel(
            path_row,
            text=truncate_path(self.zalo_vault_path_var.get(), 28),
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        )
        self.vault_path_lbl.pack(side="left", fill="x", expand=True)

        self.change_vault_path_btn = ctk.CTkButton(
            path_row,
            text="Thay đổi",
            image=self._edit_icon,
            compound="left",
            font=FONT_CAPTION,
            width=76,
            height=22,
            corner_radius=RADII.XS,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            text_color=COLOR_INFO,
            command=self._browse_zalo_vault_path,
        )
        self.change_vault_path_btn.pack(side="right")

        self.sync_nas_chk = ctk.CTkCheckBox(
            col3,
            text="Đồng bộ thêm lên NAS",
            variable=self.sync_to_nas_var,
            font=FONT_BODY_SM,
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            command=self._on_nas_sync_toggled,
        )
        self.sync_nas_chk.pack(anchor="w")

        # 4. Collapsible Drawer for 3 Zalo Partitions (Collapsed by default)
        self.drawer_card = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.drawer_card.pack(fill="x", padx=20, pady=(0, 8))

        self.drawer_toggle_btn = ctk.CTkButton(
            self.drawer_card,
            text="Xem chi tiết 3 phân vùng dữ liệu Zalo",
            image=self._chev_right,
            compound="left",
            font=FONT_BODY_SM,
            height=38,
            corner_radius=RADII.LG,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
            command=self._toggle_drawer,
        )
        self.drawer_toggle_btn.pack(fill="x", padx=8, pady=2)

        self.drawer_body = ctk.CTkFrame(self.drawer_card, fg_color="transparent")
        self._partition_rows: dict[str, dict[str, ctk.CTkLabel]] = {}

        zones = (
            ("zalo_data", "ZaloData (Lịch sử chat & cấu hình)"),
            ("zalo_pc", "ZaloPC (Phiên đăng nhập & bộ nhớ đệm)"),
            ("zalo_received", "Zalo Received Files (Tệp & ảnh nhận về)"),
        )
        for key, label in zones:
            row = ctk.CTkFrame(
                self.drawer_body,
                fg_color=THEME_SURFACE_INSET,
                corner_radius=RADII.SM,
                height=36,
            )
            row.pack(fill="x", padx=12, pady=(0, 6))
            row.pack_propagate(False)

            ctk.CTkLabel(row, text="", image=self._folder_icon).pack(side="left", padx=(10, 8))
            ctk.CTkLabel(
                row, text=label, font=FONT_BODY_SM, text_color=THEME_INK_PRIMARY, width=250, anchor="w"
            ).pack(side="left")

            p_lbl = ctk.CTkLabel(
                row, text="--", font=FONT_LOG_CONSOLE, text_color=THEME_INK_MUTED, anchor="w"
            )
            p_lbl.pack(side="left", fill="x", expand=True, padx=(4, 8))

            s_lbl = ctk.CTkLabel(
                row, text="Đang chờ", font=FONT_CAPTION, text_color=THEME_INK_MUTED, anchor="e"
            )
            s_lbl.pack(side="right", padx=(0, 10))
            self._partition_rows[key] = {"path": p_lbl, "status": s_lbl}

    def _toggle_drawer(self) -> None:
        self._drawer_expanded = not self._drawer_expanded
        if self._drawer_expanded:
            self.drawer_toggle_btn.configure(
                text="Thu gọn chi tiết 3 phân vùng dữ liệu Zalo",
                image=self._chev_down,
            )
            self.drawer_body.pack(fill="x", pady=(2, 8))
        else:
            self.drawer_toggle_btn.configure(
                text="Xem chi tiết 3 phân vùng dữ liệu Zalo",
                image=self._chev_right,
            )
            self.drawer_body.pack_forget()

    def load_config(self, config: ZaloVaultConfig) -> None:
        """Bind ZaloVaultConfig paths without touching filesystem on UI thread."""
        self.current_config = config
        self._render_partitions()

    def apply_snapshot(
        self,
        zalo_job: ProtectedVaultJob | None,
        zalo_status: ZaloVaultStatus | None,
        vault_size: int = 0,
        partition_stats: dict[str, tuple[bool, int, int]] | None = None,
    ) -> None:
        """Update Hero, 3-metric strip, and collapsible drawer from background snapshot."""
        if zalo_job is not None:
            self._current_zalo_job = zalo_job
            self.zalo_vault_path_var.set(zalo_job.vault_file_path)
            self.vault_path_lbl.configure(text=truncate_path(zalo_job.vault_file_path, 28))
            self.sync_to_nas_var.set(bool(zalo_job.sync_to_nas))
        if zalo_status is not None:
            self.current_status = zalo_status
        self._current_vault_size = max(0, vault_size)
        if partition_stats is not None:
            self._partition_stats = dict(partition_stats)
        self._render_state()
        self._render_partitions()

    def _render_state(self) -> None:
        job = self._current_zalo_job
        st = self.current_status
        vault_path = self.zalo_vault_path_var.get().strip()

        # Hero state
        if job is not None and job.status == JobLockStatus.PARTIAL:
            self._is_locked_state = True
            self.hero_shield_lbl.configure(image=self._shield_amber)
            self.hero_title_lbl.configure(
                text="Zalo Đã Khóa Két (Có Phiên QR Tạm Trên PC)",
                text_color=COLOR_WARNING,
            )
            size_txt = format_bytes(self._current_vault_size or job.total_bytes)
            self.hero_sub_lbl.configure(
                text=f"Két chính an toàn ({size_txt}) · Có {job.file_count:,} tệp phiên QR tạm trên PC"
            )
            self.hero_action_btn.configure(
                text="Khôi Phục & Mở Zalo",
                image=self._unlock_white_icon,
                fg_color=COLOR_SUCCESS,
                hover_color=COLOR_SUCCESS_HOVER,
            )
            if self.hero_clean_qr_btn.winfo_manager() != "pack":
                self.hero_clean_qr_btn.pack(side="left", padx=(10, 0))
        elif job is not None and job.status == JobLockStatus.LOCKED:
            self._is_locked_state = True
            self.hero_clean_qr_btn.pack_forget()
            self.hero_shield_lbl.configure(image=self._shield_emerald)
            self.hero_title_lbl.configure(
                text="Zalo Đã Khóa Két & Làm Trắng 100%",
                text_color=COLOR_SUCCESS,
            )
            size_txt = format_bytes(self._current_vault_size or job.total_bytes)
            self.hero_sub_lbl.configure(
                text=(
                    f"Lá chắn chống đồng bộ & ZCloud đang bật · Két {size_txt} · "
                    f"{truncate_path(vault_path, 30)}"
                )
            )
            self.hero_action_btn.configure(
                text="Khôi Phục & Mở Zalo",
                image=self._unlock_white_icon,
                fg_color=COLOR_SUCCESS,
                hover_color=COLOR_SUCCESS_HOVER,
            )
        else:
            self._is_locked_state = False
            self.hero_clean_qr_btn.pack_forget()
            self.hero_shield_lbl.configure(image=self._shield_amber)
            self.hero_title_lbl.configure(
                text="Zalo Đang Hoạt Động Trên PC",
                text_color=THEME_INK_PRIMARY,
            )
            cnt = st.local_file_count if st else (job.file_count if job else 0)
            tot = st.local_total_bytes if st else (job.total_bytes if job else 0)
            self.hero_sub_lbl.configure(
                text=f"{cnt:,} tệp ({format_bytes(tot)}) đang hiện diện trên PC · Sẵn sàng khóa két"
            )
            self.hero_action_btn.configure(
                text="Khóa & Làm Trắng Zalo",
                image=self._lock_white_icon,
                fg_color=COLOR_INFO,
                hover_color=COLOR_INFO_HOVER,
            )

        # Metric 1: Process
        if st is not None:
            if st.zalo_running:
                self.proc_val_lbl.configure(text="Đang mở", text_color=COLOR_WARNING)
                self.proc_sub_lbl.configure(text="Zalo.exe đang hoạt động")
            else:
                self.proc_val_lbl.configure(text="Đã đóng an toàn", text_color=COLOR_SUCCESS)
                self.proc_sub_lbl.configure(text="Không có tiến trình Zalo chạy")

            # Metric 2: Anti-Sync Shield (3-layer ZaloSyncGuard active while Locked/Partial)
            is_guard_active = (
                st.shield_status == AntiSyncShieldStatus.ENABLED
                or (
                    job is not None
                    and job.status in (JobLockStatus.LOCKED, JobLockStatus.PARTIAL)
                )
            )
            if is_guard_active:
                self.shield_val_lbl.configure(text="Đang bật", text_color=COLOR_SUCCESS)
                self.shield_sub_lbl.configure(text="Chặn thông báo đồng bộ & ZCloud")
            elif st.shield_status == AntiSyncShieldStatus.DISABLED:
                self.shield_val_lbl.configure(text="Đang tắt", text_color=THEME_INK_MUTED)
                self.shield_sub_lbl.configure(text="Cho phép đồng bộ Zalo gốc")
            else:
                self.shield_val_lbl.configure(text="Chưa phát hiện", text_color=THEME_INK_MUTED)
                self.shield_sub_lbl.configure(text="Không tìm thấy Zalo app.asar")

    def _render_partitions(self) -> None:
        mapping = {
            "zalo_data": self.current_config.zalo_data_dir,
            "zalo_pc": self.current_config.zalo_pc_dir,
            "zalo_received": self.current_config.zalo_received_dir,
        }
        for key, path_str in mapping.items():
            row = self._partition_rows.get(key)
            if not row:
                continue
            row["path"].configure(text=truncate_path(path_str, 40) if path_str else "Chưa thiết lập")
            stat = self._partition_stats.get(key)
            if stat is None:
                row["status"].configure(text="Chưa quét", text_color=THEME_INK_MUTED)
            else:
                exists, cnt, b_total = stat
                if not exists or cnt == 0:
                    row["status"].configure(text="Trắng sạch", text_color=COLOR_SUCCESS)
                else:
                    row["status"].configure(
                        text=f"{cnt:,} tệp ({format_bytes(b_total)})",
                        text_color=COLOR_WARNING,
                    )

    def _on_nas_sync_toggled(self) -> None:
        sync_nas = bool(self.sync_to_nas_var.get())
        z_job = self.multi_vault_service.get_job("job_zalo_default")
        if z_job is not None:
            with contextlib.suppress(Exception):
                updated = replace(z_job, sync_to_nas=sync_nas)
                self.multi_vault_service.save_job(updated)
                self._current_zalo_job = updated
        mode_txt = "BẬT" if sync_nas else "TẮT"
        self._emit_log(f"[Không Gian Zalo] Đã {mode_txt} đồng bộ thêm lên NAS Synology.")

    def _browse_zalo_vault_path(self) -> None:
        curr = self.zalo_vault_path_var.get().strip()
        curr_path = Path(curr) if curr else Path("D:/DriverStore/sys32cache.dat")
        init_dir = str(curr_path.parent) if curr_path.parent.exists() else (
            "D:/" if Path("D:/").exists() else str(Path.home())
        )
        chosen = filedialog.asksaveasfilename(
            title="Chọn Vị Trí Lưu Két Zalo",
            initialdir=init_dir,
            initialfile=curr_path.name or "sys32cache.dat",
            defaultextension=".dat",
            filetypes=[("Encrypted Vault (*.dat, *.bin)", "*.dat;*.bin"), ("All Files", "*.*")],
        )
        if chosen:
            clean = str(Path(chosen))
            z_job = self.multi_vault_service.get_job("job_zalo_default")
            if z_job is not None:
                try:
                    updated = replace(z_job, vault_file_path=clean)
                    self.multi_vault_service.save_job(updated)
                    self._current_zalo_job = updated
                except ValueError as err:
                    self._emit_log(f"[Lỗi] {err}")
                    return
            self.zalo_vault_path_var.set(clean)
            self.vault_path_lbl.configure(text=truncate_path(clean, 28))
            self._emit_log(f"[Không Gian Zalo] Đã đổi nơi lưu két sang: {clean}")

    def _handle_clean_qr_only(self) -> None:
        if self._is_busy:
            return
        if self.on_lock_zalo:
            self.on_lock_zalo(bool(self.sync_to_nas_var.get()))

    def _handle_primary_action(self) -> None:
        if self._is_busy:
            return
        if self._is_locked_state:
            if self.on_unlock_zalo:
                self.on_unlock_zalo()
        elif self.on_lock_zalo:
            self.on_lock_zalo(bool(self.sync_to_nas_var.get()))

    def _handle_refresh(self) -> None:
        if self._is_busy:
            return
        if self.on_refresh_status:
            self.on_refresh_status(self.current_config)

    def set_busy(self, busy: bool) -> None:
        self._is_busy = busy
        state = "disabled" if busy else "normal"
        self.hero_action_btn.configure(state=state)
        self.hero_clean_qr_btn.configure(state=state)
        self.refresh_btn.configure(state=state)
        self.change_vault_path_btn.configure(state=state)
        self.sync_nas_chk.configure(state=state)
