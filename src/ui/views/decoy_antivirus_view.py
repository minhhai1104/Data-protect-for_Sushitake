"""Decoy Antivirus Camouflage View (Activated upon entering Decoy PIN).

Implements ADR-008 & Stealth OPSEC v3.0:
- Camouflages the application as an Endpoint Anti-Ransomware & Real-Time Shield.
- Uses crisp monochrome vector icons (zero emojis) and neutral Windows system paths
  only (zero OPSEC leaks of real vault paths).
- Cancels all scheduled after() callbacks cleanly on destroy or restart.
"""

from __future__ import annotations

import contextlib
import logging
import random
import time
from collections.abc import Callable
from typing import Any

import customtkinter as ctk

from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_INFO,
    COLOR_NEUTRAL,
    COLOR_SUCCESS,
    COLOR_SUCCESS_HOVER,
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

logger = logging.getLogger(__name__)

# Neutral Windows OS paths only (never expose any real vault path!)
SIMULATED_FILES: tuple[str, ...] = (
    r"C:\Windows\System32\ntoskrnl.exe",
    r"C:\Windows\System32\kernel32.dll",
    r"C:\Windows\System32\user32.dll",
    r"C:\Windows\System32\drivers\etc\hosts",
    r"C:\Windows\System32\drivers\tcpip.sys",
    r"C:\Windows\System32\svchost.exe",
    r"C:\Program Files\Common Files\System\ado\msado15.dll",
    r"C:\Program Files\Windows Defender\MpCmdRun.exe",
    r"C:\Windows\SysWOW64\ntdll.dll",
    r"C:\Windows\explorer.exe",
)


class DecoyAntivirusView(ctk.CTkFrame):
    """Camouflaged Antivirus interface displayed under inspection duress."""

    def __init__(
        self,
        parent: Any,
        on_lock_requested: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.on_lock_requested = on_lock_requested
        self._is_scanning = False
        self._is_closing = False
        self._scan_after_id: str | None = None
        self._update_after_id: str | None = None

        self._shield_lg_icon = get_icon("shield", size=40, accent=COLOR_SUCCESS)
        self._lock_icon = get_icon("lock", size=14, accent="default")
        self._scan_icon = get_icon("check", size=15, accent="white")
        self._refresh_icon = get_icon("refresh", size=15, accent="default")

        self._build_ui()

    def _build_ui(self) -> None:
        # 1. Header
        header = ctk.CTkFrame(self, fg_color="transparent", height=56)
        header.pack(fill="x", padx=20, pady=(14, 10))
        header.pack_propagate(False)

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left")

        ctk.CTkLabel(
            title_col,
            text="DATA PROTECT",
            font=FONT_TITLE_MD,
            text_color=COLOR_SUCCESS,
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="Endpoint Anti-Ransomware & Real-Time Antivirus Shield",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
        ).pack(anchor="w")

        if self.on_lock_requested:
            ctk.CTkButton(
                header,
                text="Khóa Màn Hình",
                image=self._lock_icon,
                compound="left",
                font=FONT_BODY_SM,
                width=124,
                height=32,
                corner_radius=RADII.MD,
                fg_color=THEME_SURFACE_CARD,
                hover_color=THEME_SURFACE_ELEVATED,
                border_width=1,
                border_color=THEME_BORDER_SUBTLE,
                text_color=THEME_INK_PRIMARY,
                command=self.on_lock_requested,
            ).pack(side="right")

        # 2. Main Hero Status Card (Flat 1-Layer)
        hero = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        hero.pack(fill="x", padx=20, pady=(0, 12))

        hero_inner = ctk.CTkFrame(hero, fg_color="transparent")
        hero_inner.pack(fill="x", padx=20, pady=16)

        ctk.CTkLabel(
            hero_inner,
            text="",
            image=self._shield_lg_icon,
        ).pack(side="left", padx=(0, 16))

        status_text_col = ctk.CTkFrame(hero_inner, fg_color="transparent")
        status_text_col.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            status_text_col,
            text="Hệ Thống Được Bảo Vệ An Toàn",
            font=FONT_TITLE_SM,
            text_color=COLOR_SUCCESS,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            status_text_col,
            text="● Bảo vệ thời gian thực đang bật · Tường lửa chống mã độc ổ đĩa C:, D: đang hoạt động",
            font=FONT_BODY_SM,
            text_color=THEME_INK_SECONDARY,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # 3. 3 KPI Tiles
        kpi_row = ctk.CTkFrame(self, fg_color="transparent")
        kpi_row.pack(fill="x", padx=16, pady=(0, 12))
        kpi_row.grid_columnconfigure((0, 1, 2), weight=1, uniform="decoy_kpi")

        kpis = [
            ("TÌNH TRẠNG MÁY TÍNH", "An Toàn 100%", "0 mối đe dọa phát hiện", COLOR_SUCCESS),
            ("LẦN QUÉT GẦN NHẤT", "Hôm nay, 08:30", "Đã kiểm tra 48,210 tệp tin", COLOR_INFO),
            ("CƠ SỞ MẪU VIRUS", "v2026.11.18", "Phiên bản định nghĩa mới nhất", THEME_INK_PRIMARY),
        ]

        for idx, (title, val, sub, col) in enumerate(kpis):
            card = ctk.CTkFrame(
                kpi_row,
                fg_color=THEME_SURFACE_CARD,
                corner_radius=RADII.LG,
                border_width=1,
                border_color=THEME_BORDER_SUBTLE,
            )
            card.grid(row=0, column=idx, sticky="nsew", padx=4)

            card_inner = ctk.CTkFrame(card, fg_color="transparent")
            card_inner.pack(fill="both", expand=True, padx=14, pady=12)

            ctk.CTkLabel(card_inner, text=title, font=FONT_CAPTION, text_color=THEME_INK_MUTED).pack(anchor="w")
            ctk.CTkLabel(card_inner, text=val, font=FONT_TITLE_SM, text_color=col).pack(anchor="w", pady=(3, 1))
            ctk.CTkLabel(card_inner, text=sub, font=FONT_CAPTION, text_color=THEME_INK_MUTED).pack(anchor="w")

        # 4. Action Strip
        action_strip = ctk.CTkFrame(self, fg_color="transparent")
        action_strip.pack(fill="x", padx=20, pady=(0, 10))

        self.scan_btn = ctk.CTkButton(
            action_strip,
            text="Quét Nhanh Hệ Thống",
            image=self._scan_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            height=38,
            corner_radius=RADII.MD,
            fg_color=COLOR_SUCCESS,
            hover_color=COLOR_SUCCESS_HOVER,
            text_color="#FFFFFF",
            command=self._start_simulated_scan,
        )
        self.scan_btn.pack(side="left", padx=(0, 10))

        self.update_btn = ctk.CTkButton(
            action_strip,
            text="Kiểm Tra Cập Nhật",
            image=self._refresh_icon,
            compound="left",
            font=FONT_BODY_MD,
            height=38,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._simulate_update,
        )
        self.update_btn.pack(side="left")

        # 5. Scan Progress Bar
        self.progress_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.progress_frame.pack(fill="x", padx=20, pady=(0, 8))

        self.scan_status_lbl = ctk.CTkLabel(
            self.progress_frame,
            text="Trạng thái: Sẵn sàng bảo vệ.",
            font=FONT_BODY_SM,
            text_color=THEME_INK_MUTED,
            anchor="w",
        )
        self.scan_status_lbl.pack(fill="x")

        self.progress_bar = ctk.CTkProgressBar(
            self.progress_frame,
            height=6,
            corner_radius=3,
            progress_color=COLOR_SUCCESS,
            fg_color=THEME_SURFACE_INSET,
        )
        self.progress_bar.pack(fill="x", pady=(4, 0))
        self.progress_bar.set(0.0)

        # 6. Monospace Log Console
        log_box = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        log_box.pack(fill="both", expand=True, padx=20, pady=(4, 16))

        ctk.CTkLabel(
            log_box,
            text="NHẬT KÝ GIÁM SÁT AN NINH THỜI GIAN THỰC",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
            anchor="w",
        ).pack(fill="x", padx=12, pady=(8, 4))

        self.log_txt = ctk.CTkTextbox(
            log_box,
            font=FONT_LOG_CONSOLE,
            fg_color="transparent",
            text_color=COLOR_NEUTRAL,
            wrap="word",
        )
        self.log_txt.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        initial_logs = (
            f"[{time.strftime('%H:%M:%S')}] Antivirus Engine initialized (v2026.11.18).\n"
            f"[{time.strftime('%H:%M:%S')}] Real-time File System Watchdog active on Drive C:, D:.\n"
            f"[{time.strftime('%H:%M:%S')}] Ransomware Anti-Tamper Filter active.\n"
            f"[{time.strftime('%H:%M:%S')}] System state: Protected and Clean. 0 threats detected.\n"
        )
        self.log_txt.insert("1.0", initial_logs)
        self.log_txt.configure(state="disabled")

    def _append_log(self, msg: str) -> None:
        if self._is_closing:
            return
        self.log_txt.configure(state="normal")
        self.log_txt.insert("end", f"[{time.strftime('%H:%M:%S')}] {msg}\n")
        self.log_txt.see("end")
        self.log_txt.configure(state="disabled")

    def _start_simulated_scan(self) -> None:
        if self._is_scanning or self._is_closing:
            return
        if self._scan_after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._scan_after_id)
            self._scan_after_id = None

        self._is_scanning = True
        self.scan_btn.configure(state="disabled", text="Đang Quét...")
        self.progress_bar.set(0.0)
        self._append_log("Khởi động quét nhanh các phân vùng hệ thống...")
        self._step_scan(0)

    def _step_scan(self, step: int) -> None:
        if self._is_closing:
            return
        if step <= 10:
            pct = step / 10.0
            self.progress_bar.set(pct)
            sample_file = random.choice(SIMULATED_FILES)
            self.scan_status_lbl.configure(text=f"Đang quét ({int(pct * 100)}%): {sample_file}")
            self._scan_after_id = self.after(280, lambda s=step + 1: self._step_scan(s))
        else:
            self._scan_after_id = None
            self._is_scanning = False
            self.progress_bar.set(1.0)
            self.scan_status_lbl.configure(
                text="Quét hoàn tất: Hệ thống hoàn toàn sạch sẽ, không có virus hay mã độc."
            )
            self._append_log("Hoàn tất quét nhanh: Đã quét 2,410 tệp tin hệ thống. 0 mối đe dọa.")
            self.scan_btn.configure(state="normal", text="Quét Nhanh Hệ Thống")

    def _simulate_update(self) -> None:
        if self._is_closing:
            return
        if self._update_after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._update_after_id)
            self._update_after_id = None

        self.update_btn.configure(state="disabled", text="Đang kiểm tra...")
        self._append_log("Đang kiểm tra cơ sở dữ liệu mẫu mã độc từ máy chủ...")
        self._update_after_id = self.after(1400, self._finish_update)

    def _finish_update(self) -> None:
        self._update_after_id = None
        if self._is_closing:
            return
        self.update_btn.configure(state="normal", text="Kiểm Tra Cập Nhật")
        self.scan_status_lbl.configure(text="Cơ sở dữ liệu mẫu virus đã ở phiên bản mới nhất.")
        self._append_log("Cơ sở dữ liệu mẫu virus đã được đồng bộ phiên bản mới nhất (v2026.11.18).")

    def destroy(self) -> None:
        self._is_closing = True
        for attr in ("_scan_after_id", "_update_after_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                with contextlib.suppress(Exception):
                    self.after_cancel(aid)
                setattr(self, attr, None)
        super().destroy()
