"""System Tray integration & Antivirus-Camouflaged Flyout for DATA PROTECT v3.0.3.

Strictly follows DESIGN.md v3.0 and Stealth OPSEC:
- Branded with original `SUSHI TAKE` (`assets/logo.png`) + `DATA PROTECT`.
- Right-clicking the Taskbar tray icon on Windows opens `TrayContextFlyout`:
  * LOCKED / DECOY_ANTIVIRUS: Antivirus-styled popup featuring a prominent RED
    "Chạy Protect" button (executes full Emergency Panic Protect in 1 click
    without opening the app or entering any password, while appearing to an
    inspector as a routine antivirus protection scan).
  * AUTHENTICATED_REAL: Full protection controls ("Protect Khẩn Cấp",
    "Khóa Tất Cả Dữ Liệu", "Khóa Màn Hình", "Mở DATA PROTECT", "Thoát").
- Native `pystray.Menu` mirrors the same auth-mode items as a resilient fallback.
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw
from pystray import MenuItem as item

from src.domain.enums import AppAuthMode
from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_DANGER_HOVER,
    COLOR_INFO,
    COLOR_SUCCESS,
    COLOR_WARNING,
    DARK_SURFACE_CARD,
    FONT_BODY_BOLD,
    FONT_BODY_SM,
    FONT_CAPTION,
    RADII,
    THEME_BORDER_STRONG,
    THEME_BORDER_SUBTLE,
    THEME_INK_MUTED,
    THEME_INK_PRIMARY,
    THEME_INK_SECONDARY,
    THEME_SURFACE_CARD,
    THEME_SURFACE_ELEVATED,
)

_WM_RBUTTONUP = 0x0205


def _resolve_logo_path() -> Path | None:
    candidates = [
        Path(__file__).parent.parent.parent.parent / "assets" / "logo.png",
        Path("assets/logo.png"),
    ]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.insert(0, Path(sys._MEIPASS) / "assets" / "logo.png")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


class TrayContextFlyout(ctk.CTkToplevel):
    """Frameless Antivirus-styled popup card anchored above the Windows System Tray.

    Deliberately avoids `transient(parent)` so it displays cleanly even when
    `MainWindow` is withdrawn (`--minimized`) in background stealth mode.
    """

    def __init__(
        self,
        parent: Any,
        auth_mode: AppAuthMode,
        screen_x: int,
        screen_y: int,
        on_open_dashboard: Callable[[], None] | None = None,
        on_lock_all: Callable[[], None] | None = None,
        on_panic_wipe: Callable[[], None] | None = None,
        on_lock_screen: Callable[[], None] | None = None,
        on_exit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._parent = parent
        self.auth_mode = auth_mode
        self.on_open_dashboard = on_open_dashboard
        self.on_lock_all = on_lock_all
        self.on_panic_wipe = on_panic_wipe
        self.on_lock_screen = on_lock_screen
        self.on_exit = on_exit

        self._is_closing = False
        self._watch_after_id: str | None = None
        self._opened_monotonic = time.monotonic()

        self.overrideredirect(True)
        with contextlib.suppress(Exception):
            self.attributes("-topmost", True)
        self.configure(fg_color=THEME_SURFACE_CARD)

        is_real = auth_mode == AppAuthMode.AUTHENTICATED_REAL
        self._width = 256
        self._height = 266 if is_real else 198

        self._shield_white = get_icon("shield", size=16, accent="white")
        self._open_icon = get_icon("shield", size=14, accent="default")
        self._lock_icon = get_icon("lock", size=14, accent="default")
        self._close_icon = get_icon("close", size=13, accent="muted")

        self._logo_ctk: ctk.CTkImage | None = None
        logo_file = _resolve_logo_path()
        if logo_file is not None:
            with contextlib.suppress(Exception):
                pil_logo = Image.open(logo_file).convert("RGBA")
                self._logo_ctk = ctk.CTkImage(
                    light_image=pil_logo,
                    dark_image=pil_logo,
                    size=(24, 24),
                )

        self._build_ui(is_real=is_real)
        self._position_near_tray(screen_x, screen_y)
        self.bind("<Escape>", lambda _e: self.destroy())

        if not os.environ.get("PYTEST_CURRENT_TEST"):
            self._activate_foreground()
            self._watch_after_id = self.after(90, self._watch_outside_dismiss)

    def _build_ui(self, is_real: bool) -> None:
        shell = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=0,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
        )
        shell.pack(fill="both", expand=True)

        # 1. Antivirus-style Header
        hdr = ctk.CTkFrame(shell, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(12, 8))

        hdr_icon = self._logo_ctk or get_icon("shield", size=22, accent=COLOR_SUCCESS)
        ctk.CTkLabel(hdr, text="", image=hdr_icon).pack(side="left", padx=(0, 8))

        title_col = ctk.CTkFrame(hdr, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            title_col,
            text="DATA PROTECT",
            font=FONT_BODY_BOLD,
            text_color=THEME_INK_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        status_txt = (
            "● Đã xác thực · Đang bảo vệ"
            if is_real
            else "● Bảo vệ thời gian thực đang bật"
        )
        ctk.CTkLabel(
            title_col,
            text=status_txt,
            font=FONT_CAPTION,
            text_color=COLOR_SUCCESS,
            anchor="w",
        ).pack(anchor="w")

        # 2. Prominent RED Action Button ("Chạy Protect" when locked/decoy!)
        protect_label = "Protect Khẩn Cấp" if is_real else "Chạy Protect"
        self.protect_btn = ctk.CTkButton(
            shell,
            text=protect_label,
            image=self._shield_white,
            compound="left",
            font=FONT_BODY_BOLD,
            height=38,
            corner_radius=RADII.MD,
            fg_color=COLOR_DANGER,
            hover_color=COLOR_DANGER_HOVER,
            text_color="#FFFFFF",
            command=lambda: self._invoke_and_close(self.on_panic_wipe),
        )
        self.protect_btn.pack(fill="x", padx=12, pady=(2, 10))

        ctk.CTkFrame(shell, height=1, fg_color=THEME_BORDER_SUBTLE).pack(
            fill="x", padx=10, pady=(0, 4)
        )

        # 3. Secondary Menu Actions
        self._add_menu_row(
            shell,
            text="Mở DATA PROTECT",
            icon=self._open_icon,
            text_color=THEME_INK_PRIMARY,
            callback=self.on_open_dashboard,
        )

        if is_real:
            self._add_menu_row(
                shell,
                text="Khóa Tất Cả Dữ Liệu",
                icon=self._lock_icon,
                text_color=THEME_INK_SECONDARY,
                callback=self.on_lock_all,
            )
            self._add_menu_row(
                shell,
                text="Khóa Màn Hình",
                icon=self._lock_icon,
                text_color=THEME_INK_SECONDARY,
                callback=self.on_lock_screen,
            )

        self._add_menu_row(
            shell,
            text="Thoát",
            icon=self._close_icon,
            text_color=THEME_INK_MUTED,
            callback=self.on_exit,
        )

    def _add_menu_row(
        self,
        parent: Any,
        text: str,
        icon: Any,
        text_color: Any,
        callback: Callable[[], None] | None,
    ) -> ctk.CTkButton:
        btn = ctk.CTkButton(
            parent,
            text=text,
            image=icon,
            compound="left",
            anchor="w",
            font=FONT_BODY_SM,
            height=32,
            corner_radius=RADII.SM,
            fg_color="transparent",
            hover_color=THEME_SURFACE_ELEVATED,
            text_color=text_color,
            command=lambda cb=callback: self._invoke_and_close(cb),
        )
        btn.pack(fill="x", padx=8, pady=1)
        return btn

    def _position_near_tray(self, screen_x: int, screen_y: int) -> None:
        self.update_idletasks()
        px, py = screen_x, screen_y
        with contextlib.suppress(Exception):
            tk_x, tk_y = self._parent.winfo_pointerxy()
            if tk_x >= 0 and tk_y >= 0:
                px, py = tk_x, tk_y

        sw = max(640, self.winfo_screenwidth())
        sh = max(480, self.winfo_screenheight())
        x = max(8, min(px - self._width + 24, sw - self._width - 8))
        y = max(8, min(py - self._height - 10, sh - self._height - 48))
        self._bounds = (x, y, x + self._width, y + self._height)
        self.geometry(f"{self._width}x{self._height}+{x}+{y}")

    def _activate_foreground(self) -> None:
        with contextlib.suppress(Exception):
            if sys.platform == "win32":
                import ctypes

                ctypes.windll.user32.SetForegroundWindow(self.winfo_id())
            self.lift()
            self.focus_force()

    def _pointer_inside(self) -> bool:
        try:
            raw_x, raw_y = self.winfo_pointerxy()
            mx, my = int(raw_x), int(raw_y)
            x1, y1, x2, y2 = self._bounds
            return bool(x1 <= mx <= x2 and y1 <= my <= y2)
        except Exception:
            return False

    def _watch_outside_dismiss(self) -> None:
        self._watch_after_id = None
        if self._is_closing or not self.winfo_exists():
            return

        elapsed = time.monotonic() - self._opened_monotonic
        if elapsed >= 0.28 and not self._pointer_inside():
            mouse_down_outside = False
            if sys.platform == "win32":
                with contextlib.suppress(Exception):
                    import ctypes

                    lmb = ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000
                    rmb = ctypes.windll.user32.GetAsyncKeyState(0x02) & 0x8000
                    mouse_down_outside = bool(lmb or rmb)
            lost_focus = False
            with contextlib.suppress(Exception):
                lost_focus = self.focus_displayof() is None

            if mouse_down_outside or (elapsed >= 0.45 and lost_focus):
                self.destroy()
                return

        self._watch_after_id = self.after(90, self._watch_outside_dismiss)

    def _invoke_and_close(self, callback: Callable[[], None] | None) -> None:
        self.destroy()
        if callback is not None:
            callback()

    def destroy(self) -> None:
        if self._is_closing:
            return
        self._is_closing = True
        if self._watch_after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._watch_after_id)
            self._watch_after_id = None
        with contextlib.suppress(Exception):
            super().destroy()


class SystemTrayManager:
    """Manages system tray icon lifecycle and auth-aware context menu."""

    def __init__(
        self,
        app_title: str = "DATA PROTECT",
        on_open_dashboard: Callable[[], None] | None = None,
        on_lock_all: Callable[[], None] | None = None,
        on_panic_wipe: Callable[[], None] | None = None,
        on_lock_screen: Callable[[], None] | None = None,
        on_exit: Callable[[], None] | None = None,
        on_right_click: Callable[[int, int], None] | None = None,
        initial_auth_mode: AppAuthMode = AppAuthMode.LOCKED,
    ) -> None:
        self.app_title = app_title
        self.on_open_dashboard = on_open_dashboard
        self.on_lock_all = on_lock_all
        self.on_panic_wipe = on_panic_wipe
        self.on_lock_screen = on_lock_screen
        self.on_exit = on_exit
        self.on_right_click = on_right_click

        self._auth_mode: AppAuthMode = initial_auth_mode
        self._icon: pystray.Icon | None = None
        self._current_state = "IDLE"
        self._tooltip = (
            f"{self.app_title}: Sẵn sàng"
            if initial_auth_mode == AppAuthMode.AUTHENTICATED_REAL
            else f"{self.app_title}: Trình Bảo Vệ Hệ Thống"
        )

    # ========================================================================
    # Icon Generation via Pillow
    # ========================================================================

    def _create_tray_image(self, status: str = "IDLE") -> Image.Image:
        """Load app logo (`SUSHI TAKE`) if available, with crisp status LED."""
        width = 64
        height = 64

        image: Image.Image | None = None
        logo_cand = _resolve_logo_path()
        if logo_cand is not None:
            with contextlib.suppress(Exception):
                loaded = Image.open(logo_cand).convert("RGBA")
                image = loaded.resize((width, height), Image.Resampling.LANCZOS)

        if image is None:
            image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            shield_poly = [
                (32, 6),
                (54, 15),
                (54, 30),
                (51, 41),
                (43, 50),
                (32, 58),
                (21, 50),
                (13, 41),
                (10, 30),
                (10, 15),
            ]
            draw.polygon(shield_poly, fill=DARK_SURFACE_CARD, outline="#3B82F6", width=3)
            draw.line([(23, 33), (29, 39), (42, 25)], fill="#F8FAFC", width=4, joint="curve")
        else:
            draw = ImageDraw.Draw(image)

        led_color = COLOR_SUCCESS
        status_up = status.upper()
        if status_up == "RUNNING":
            led_color = COLOR_INFO
        elif status_up == "WARNING":
            led_color = COLOR_WARNING
        elif status_up in ("ERROR", "DANGER"):
            led_color = COLOR_DANGER

        draw.ellipse([45, 45, 61, 61], fill=led_color, outline="#FFFFFF", width=2)
        return image

    # ========================================================================
    # Auth-Aware Menu & Lifecycle
    # ========================================================================

    def build_menu(self) -> pystray.Menu:
        """Build right-click context menu according to current authentication mode."""
        if self._auth_mode == AppAuthMode.AUTHENTICATED_REAL:
            return pystray.Menu(
                item(f"{self.app_title} (Đang bảo vệ)", None, enabled=False),
                pystray.Menu.SEPARATOR,
                item("Mở DATA PROTECT", self._handle_open_dashboard, default=True),
                pystray.Menu.SEPARATOR,
                item("Khóa Tất Cả Dữ Liệu", self._handle_lock_all),
                item("Protect Khẩn Cấp", self._handle_panic_wipe),
                item("Khóa Màn Hình", self._handle_lock_screen),
                pystray.Menu.SEPARATOR,
                item("Thoát", self._handle_exit),
            )

        # Stealth / Antivirus-camouflaged menu for LOCKED or DECOY_ANTIVIRUS
        return pystray.Menu(
            item(f"{self.app_title} — Trình Bảo Vệ Hệ Thống", None, enabled=False),
            pystray.Menu.SEPARATOR,
            item("Chạy Protect", self._handle_panic_wipe),
            item("Mở DATA PROTECT", self._handle_open_dashboard, default=True),
            pystray.Menu.SEPARATOR,
            item("Thoát", self._handle_exit),
        )

    def set_auth_mode(self, mode: AppAuthMode) -> None:
        """Update menu items immediately when authentication state transitions."""
        self._auth_mode = mode
        if self._auth_mode == AppAuthMode.AUTHENTICATED_REAL:
            self._tooltip = f"{self.app_title}: Sẵn sàng"
        else:
            self._tooltip = f"{self.app_title}: Trình Bảo Vệ Hệ Thống"

        if self._icon is not None:
            with contextlib.suppress(Exception):
                self._icon.menu = self.build_menu()
                self._icon.title = self._tooltip
                self._icon.update_menu()

    def start(self) -> None:
        """Initialize and start the detached system tray icon."""
        if self._icon is not None:
            return

        menu = self.build_menu()
        initial_img = self._create_tray_image(self._current_state)
        icon_obj = pystray.Icon(
            name="DataProtectTray",
            icon=initial_img,
            title=self._tooltip,
            menu=menu,
        )

        # Hook Win32 right-click to display our styled Antivirus TrayContextFlyout
        # with a true crimson-red "Chạy Protect" button right above the Taskbar.
        if (
            sys.platform == "win32"
            and self.on_right_click is not None
            and hasattr(icon_obj, "_on_notify")
        ):
            orig_on_notify = icon_obj._on_notify

            def _hooked_on_notify(wparam: Any, lparam: Any) -> None:
                if lparam == _WM_RBUTTONUP and self.on_right_click is not None:
                    try:
                        import ctypes
                        from ctypes import wintypes

                        pt = wintypes.POINT()
                        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                        self.on_right_click(int(pt.x), int(pt.y))
                        return
                    except Exception:
                        pass
                orig_on_notify(wparam, lparam)

            icon_obj._on_notify = _hooked_on_notify

        self._icon = icon_obj
        self._icon.run_detached()

    def update_status(self, status: str, tooltip: str | None = None) -> None:
        """Update the icon's LED color and hover tooltip text."""
        self._current_state = status
        if tooltip:
            low_tip = tooltip.lower()
            if self._auth_mode != AppAuthMode.AUTHENTICATED_REAL and (
                "zalo" in low_tip or "vault" in low_tip or "két" in low_tip
            ):
                self._tooltip = f"{self.app_title}: Trình Bảo Vệ Hệ Thống"
            else:
                self._tooltip = tooltip

        if self._icon is not None:
            with contextlib.suppress(Exception):
                self._icon.icon = self._create_tray_image(status)
                self._icon.title = self._tooltip

    def stop(self) -> None:
        """Safely stop and remove the tray icon."""
        if self._icon is not None:
            icon_to_stop = self._icon
            self._icon = None
            with contextlib.suppress(Exception):
                icon_to_stop.visible = False
            with contextlib.suppress(Exception):
                icon_to_stop.stop()

    # ========================================================================
    # Action Handlers
    # ========================================================================

    def _handle_open_dashboard(self, icon: pystray.Icon, menu_item: pystray.MenuItem) -> None:
        if self.on_open_dashboard:
            self.on_open_dashboard()

    def _handle_lock_all(self, icon: pystray.Icon, menu_item: pystray.MenuItem) -> None:
        if self._auth_mode == AppAuthMode.AUTHENTICATED_REAL and self.on_lock_all:
            self.on_lock_all()

    def _handle_panic_wipe(self, icon: pystray.Icon, menu_item: pystray.MenuItem) -> None:
        # Allowed in ALL auth modes (including LOCKED & DECOY_ANTIVIRUS) so the
        # owner can trigger 1-click "Chạy Protect" straight from the Taskbar!
        if self.on_panic_wipe:
            self.on_panic_wipe()

    def _handle_lock_screen(self, icon: pystray.Icon, menu_item: pystray.MenuItem) -> None:
        if self.on_lock_screen:
            self.on_lock_screen()

    def _handle_exit(self, icon: pystray.Icon, menu_item: pystray.MenuItem) -> None:
        self.stop()
        if self.on_exit:
            self.on_exit()
