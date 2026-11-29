"""App Lock Full-Screen View for DATA PROTECT v3.0.

Implements ADR-008 & DESIGN.md v3.0:
- Covers 100% of the main window while locked (sidebar completely hidden).
- Subtle live date/time clock in the top-right corner (`Thứ Tư, 18/11 · 08:42`)
  refreshed every 15s for effortless DDMMHHmm mental calculation.
- Centered login card with monochrome Cobalt shield vector icon, masked PIN
  input with Eye show/hide toggle, and persistent brute-force lockout countdown.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

import customtkinter as ctk

from src.adapters.security.app_auth_guard import AppAuthGuard
from src.domain.enums import AppAuthMode
from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_INFO_HOVER,
    COLOR_WARNING,
    FONT_BODY_BOLD,
    FONT_BODY_MD,
    FONT_BODY_SM,
    FONT_CAPTION,
    FONT_TITLE_MD,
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
)

logger = logging.getLogger(__name__)

_WEEKDAYS_VI: tuple[str, ...] = (
    "Thứ Hai",
    "Thứ Ba",
    "Thứ Tư",
    "Thứ Năm",
    "Thứ Sáu",
    "Thứ Bảy",
    "Chủ Nhật",
)


def _format_vietnamese_clock(now: datetime | None = None) -> str:
    dt = now or datetime.now()
    weekday = _WEEKDAYS_VI[dt.weekday()]
    return f"{weekday}, {dt.strftime('%d/%m')} · {dt.strftime('%H:%M')}"


class AppLockView(ctk.CTkFrame):
    """Full-window lock screen covering 100% of the application interface while locked."""

    def __init__(
        self,
        parent: Any,
        auth_guard: AppAuthGuard,
        on_success: Callable[[AppAuthMode], None],
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, fg_color=THEME_CANVAS)
        self.auth_guard = auth_guard
        self.on_success = on_success
        self.on_cancel = on_cancel

        self._is_closing = False
        self._pin_visible = False
        self._clock_after_id: str | None = None
        self._lockout_after_id: str | None = None
        self._focus_after_id: str | None = None
        self._bound_toplevel: Any = None

        self._eye_show_icon = get_icon("eye", size=16, accent="muted")
        self._eye_hide_icon = get_icon("eye_off", size=16, accent="muted")
        self._shield_icon = get_icon("shield", size=46, accent=COLOR_INFO)
        self._lock_icon = get_icon("unlock", size=16, accent="white")

        self._build_ui()
        self._bind_active_shortcuts()
        self._update_clock_loop()
        self._refresh_lockout_state()

    def _build_ui(self) -> None:
        # Subtle top-right date/time indicator (helps read DDMMHHmm naturally)
        top_bar = ctk.CTkFrame(self, fg_color="transparent")
        top_bar.pack(fill="x", padx=24, pady=(18, 0))

        self.clock_lbl = ctk.CTkLabel(
            top_bar,
            text=_format_vietnamese_clock(),
            font=FONT_BODY_SM,
            text_color=THEME_INK_MUTED,
            anchor="e",
        )
        self.clock_lbl.pack(side="right")

        # Centered Authentication Card
        self.card = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.XL,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            width=420,
        )
        self.card.place(relx=0.5, rely=0.5, anchor="center")

        inner = ctk.CTkFrame(self.card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=36, pady=32)

        # 1. Monochrome Cobalt Shield Icon
        ctk.CTkLabel(
            inner,
            text="",
            image=self._shield_icon,
        ).pack(pady=(4, 10))

        # 2. Application Title & Subtitle
        ctk.CTkLabel(
            inner,
            text="DATA PROTECT",
            font=FONT_TITLE_MD,
            text_color=THEME_INK_PRIMARY,
        ).pack()

        ctk.CTkLabel(
            inner,
            text="Nhập mã xác thực để mở khóa không gian làm việc",
            font=FONT_CAPTION,
            text_color=THEME_INK_MUTED,
        ).pack(pady=(4, 22))

        # 3. Centered Masked PIN Entry + Eye Toggle
        entry_shell = ctk.CTkFrame(
            inner,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            height=48,
            width=300,
        )
        entry_shell.pack(pady=(0, 8))
        entry_shell.pack_propagate(False)

        self.pin_var = ctk.StringVar()
        self.pin_entry = ctk.CTkEntry(
            entry_shell,
            textvariable=self.pin_var,
            font=("Consolas", 20, "bold"),
            justify="center",
            show="●",
            height=42,
            border_width=0,
            fg_color="transparent",
            text_color=THEME_INK_PRIMARY,
        )
        self.pin_entry.pack(side="left", fill="both", expand=True, padx=(38, 0), pady=2)
        self.pin_entry.bind("<Return>", lambda _event: self._handle_submit())
        self.pin_entry.bind("<Escape>", lambda _event: self._on_cancel())

        self.toggle_eye_btn = ctk.CTkButton(
            entry_shell,
            text="",
            image=self._eye_show_icon,
            width=34,
            height=34,
            corner_radius=RADII.SM,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            command=self._toggle_pin_visibility,
        )
        self.toggle_eye_btn.pack(side="right", padx=(0, 6))

        # 4. Error / Lockout Countdown Label
        self.error_lbl = ctk.CTkLabel(
            inner,
            text="",
            font=FONT_BODY_SM,
            text_color=COLOR_DANGER,
            height=22,
            wraplength=340,
        )
        self.error_lbl.pack(pady=(2, 16))

        # 5. Action Buttons (Unlock & Exit)
        btn_row = ctk.CTkFrame(inner, fg_color="transparent")
        btn_row.pack(fill="x", pady=(0, 4))

        self.submit_btn = ctk.CTkButton(
            btn_row,
            text="Mở Khóa",
            image=self._lock_icon,
            compound="left",
            font=FONT_BODY_BOLD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            height=42,
            corner_radius=RADII.MD,
            command=self._handle_submit,
        )
        self.submit_btn.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.cancel_btn = ctk.CTkButton(
            btn_row,
            text="Thoát",
            font=FONT_BODY_MD,
            fg_color=THEME_SURFACE_ELEVATED,
            hover_color=THEME_BORDER_STRONG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
            text_color=THEME_INK_SECONDARY,
            height=42,
            width=88,
            corner_radius=RADII.MD,
            command=self._on_cancel,
        )
        self.cancel_btn.pack(side="right")

    def _bind_active_shortcuts(self) -> None:
        self.bind("<Return>", lambda _e: self._handle_submit(), add="+")
        self.bind("<Escape>", lambda _e: self._on_cancel(), add="+")
        with contextlib.suppress(Exception):
            top = self.winfo_toplevel()
            self._bound_toplevel = top
            top.bind("<Return>", self._on_toplevel_return, add="+")
            top.bind("<Escape>", self._on_toplevel_escape, add="+")

    def _on_toplevel_return(self, _event: Any = None) -> None:
        if not self._is_closing and self.winfo_ismapped():
            self._handle_submit()

    def _on_toplevel_escape(self, _event: Any = None) -> None:
        if not self._is_closing and self.winfo_ismapped():
            self._on_cancel()

    def _toggle_pin_visibility(self) -> None:
        self._pin_visible = not self._pin_visible
        self.pin_entry.configure(show="" if self._pin_visible else "●")
        self.toggle_eye_btn.configure(
            image=self._eye_hide_icon if self._pin_visible else self._eye_show_icon
        )
        self.pin_entry.focus_set()

    def _update_clock_loop(self) -> None:
        if self._is_closing:
            return
        with contextlib.suppress(Exception):
            self.clock_lbl.configure(text=_format_vietnamese_clock())
        self._clock_after_id = self.after(15_000, self._update_clock_loop)

    def _refresh_lockout_state(self) -> None:
        if self._is_closing:
            return
        remaining = self.auth_guard.get_lockout_remaining_seconds()
        if remaining > 0:
            self.submit_btn.configure(state="disabled")
            self.pin_entry.configure(state="disabled")
            self.error_lbl.configure(
                text=f"Tạm khóa do nhập sai nhiều lần. Thử lại sau {remaining}s.",
                text_color=COLOR_WARNING,
            )
            if self._lockout_after_id is not None:
                with contextlib.suppress(Exception):
                    self.after_cancel(self._lockout_after_id)
            self._lockout_after_id = self.after(1000, self._refresh_lockout_state)
        else:
            self._lockout_after_id = None
            self.submit_btn.configure(state="normal")
            self.pin_entry.configure(state="normal")
            current_err = self.error_lbl.cget("text")
            if "Tạm khóa" in current_err:
                self.error_lbl.configure(text="", text_color=COLOR_DANGER)

    def focus_entry(self) -> None:
        """Set keyboard focus to PIN entry field and check lockout state."""
        self._refresh_lockout_state()
        if self._focus_after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._focus_after_id)
        self._focus_after_id = self.after(60, self._safe_focus_entry)

    def _safe_focus_entry(self) -> None:
        self._focus_after_id = None
        if not self._is_closing:
            with contextlib.suppress(Exception):
                self.pin_entry.focus_set()

    def reset(self) -> None:
        """Clear PIN input and refresh error/lockout state."""
        self.pin_var.set("")
        self._pin_visible = False
        self.pin_entry.configure(show="●")
        self.toggle_eye_btn.configure(image=self._eye_show_icon)
        self.error_lbl.configure(text="", text_color=COLOR_DANGER)
        self._refresh_lockout_state()

    def _handle_submit(self) -> None:
        if self.auth_guard.get_lockout_remaining_seconds() > 0:
            self._refresh_lockout_state()
            return

        candidate = self.pin_var.get().strip()
        if not candidate:
            self.error_lbl.configure(text="Vui lòng nhập mã xác thực.", text_color=COLOR_DANGER)
            self.pin_entry.focus_set()
            return

        mode = self.auth_guard.verify_candidate(candidate)
        if mode != AppAuthMode.LOCKED:
            self.error_lbl.configure(text="")
            self.pin_var.set("")
            self.on_success(mode)
        else:
            self.pin_var.set("")
            if self.auth_guard.get_lockout_remaining_seconds() > 0:
                self._refresh_lockout_state()
            else:
                self.error_lbl.configure(
                    text="Mã xác thực không hợp lệ. Vui lòng thử lại.",
                    text_color=COLOR_DANGER,
                )
                self.pin_entry.focus_set()

    def _on_cancel(self) -> None:
        if self.on_cancel:
            self.on_cancel()

    def destroy(self) -> None:
        self._is_closing = True
        for attr in ("_clock_after_id", "_lockout_after_id", "_focus_after_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                with contextlib.suppress(Exception):
                    self.after_cancel(aid)
                setattr(self, attr, None)
        super().destroy()
