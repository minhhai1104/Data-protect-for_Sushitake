"""Diagnostic Modal Dialog for Testing Synology NAS Connectivity (v3.0).

Non-blocking execution via background thread + queue.Queue polling.
Zero colorful emojis — uses clean v3.0 monochrome vector icons and typography.
"""

from __future__ import annotations

import contextlib
import queue
import threading
from collections.abc import Callable
from typing import Any

import customtkinter as ctk

from src.adapters.storage.factory import create_storage_adapter
from src.domain.models import ConnectionTestResult, NasProfile
from src.domain.protocols import CredentialStore, StorageAdapter
from src.ui.theme.icons import get_icon
from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_INFO_HOVER,
    COLOR_SUCCESS,
    FONT_BODY_BOLD,
    FONT_BODY_MD,
    FONT_LOG_CONSOLE,
    FONT_TITLE_MD,
    FONT_TITLE_SM,
    RADII,
    THEME_BORDER_STRONG,
    THEME_BORDER_SUBTLE,
    THEME_INK_MUTED,
    THEME_INK_PRIMARY,
    THEME_SURFACE_CARD,
    THEME_SURFACE_ELEVATED,
    THEME_SURFACE_INSET,
)
from src.ui.viewmodels.formatters import format_bytes


class TestConnectionDialog(ctk.CTkToplevel):
    """Modal dialog running comprehensive 5-step NAS connectivity diagnostics."""

    def __init__(
        self,
        parent: Any,
        profile: NasProfile,
        password: str | None = None,
        credential_store: CredentialStore | None = None,
        on_result: Callable[[ConnectionTestResult], None] | None = None,
        storage_adapter_factory: Callable[..., StorageAdapter] | None = None,
    ) -> None:
        super().__init__(parent)
        self.profile = profile
        self.password = password or ""
        self.credential_store = credential_store
        self.on_result = on_result
        self.storage_adapter_factory = storage_adapter_factory

        self._is_closing = False
        self._poll_after_id: str | None = None
        self._probe_queue: queue.Queue[tuple[Any, ...]] = queue.Queue()

        self._refresh_icon = get_icon("refresh", size=14, accent="default")

        self.title("Kiểm Tra Kết Nối Tới NAS Synology")
        self.geometry("620x560")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.configure(fg_color=THEME_SURFACE_ELEVATED)

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _e: self.destroy())
        self._center_window(parent)
        self._build_ui()
        self._start_diagnostics()

    def destroy(self) -> None:
        self._is_closing = True
        if self._poll_after_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._poll_after_id)
            self._poll_after_id = None
        super().destroy()

    def _center_window(self, parent: Any) -> None:
        self.update_idletasks()
        try:
            p_x = parent.winfo_x()
            p_y = parent.winfo_y()
            p_w = parent.winfo_width()
            p_h = parent.winfo_height()
            x = max(50, p_x + (p_w - 620) // 2)
            y = max(50, p_y + (p_h - 560) // 2)
            self.geometry(f"620x560+{x}+{y}")
        except Exception:
            self.geometry("620x560+380+200")

    def _build_ui(self) -> None:
        header = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        header.pack(fill="x", padx=20, pady=(20, 10))

        ctk.CTkLabel(
            header,
            text=f"Kiểm tra mục tiêu: {self.profile.name}",
            font=FONT_TITLE_MD,
            text_color=THEME_INK_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(12, 4))

        ctk.CTkLabel(
            header,
            text=f"Host: {self.profile.host}:{self.profile.port}  ·  Giao thức: {self.profile.protocol.value}  ·  Thư mục: {self.profile.share_or_root}",
            font=FONT_LOG_CONSOLE,
            text_color=THEME_INK_MUTED,
        ).pack(anchor="w", padx=16, pady=(0, 12))

        self.steps_frame = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_CARD,
            corner_radius=RADII.LG,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.steps_frame.pack(fill="both", expand=True, padx=20, pady=8)

        ctk.CTkLabel(
            self.steps_frame,
            text="Tiến trình chẩn đoán hệ thống",
            font=FONT_TITLE_SM,
            text_color=THEME_INK_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(12, 8))

        self.step_widgets: list[dict[str, Any]] = []
        step_names = (
            "1. Kiểm tra thông tuyến mạng (TCP Socket)",
            "2. Xác thực tài khoản người dùng",
            "3. Kiểm tra thư mục chia sẻ trên NAS",
            "4. Thử nghiệm quyền Ghi & Xóa",
            "5. Truy vấn dung lượng trống trên NAS",
        )

        for name in step_names:
            step_box = ctk.CTkFrame(self.steps_frame, fg_color="transparent")
            step_box.pack(fill="x", padx=16, pady=4)

            lbl_title = ctk.CTkLabel(
                step_box,
                text=f"[Đang chờ] {name}",
                font=FONT_BODY_MD,
                text_color=THEME_INK_MUTED,
                anchor="w",
            )
            lbl_title.pack(fill="x")

            lbl_detail = ctk.CTkLabel(
                step_box,
                text="",
                font=FONT_LOG_CONSOLE,
                text_color=THEME_INK_MUTED,
                anchor="w",
                wraplength=540,
                justify="left",
            )
            lbl_detail.pack(fill="x", padx=(18, 0))

            self.step_widgets.append({"title": lbl_title, "detail": lbl_detail, "raw_name": name})

        self.summary_box = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE_INSET,
            corner_radius=RADII.MD,
            border_width=1,
            border_color=THEME_BORDER_SUBTLE,
        )
        self.summary_box.pack(fill="x", padx=20, pady=8)

        self.summary_lbl = ctk.CTkLabel(
            self.summary_box,
            text="Đang thực hiện kiểm tra kết nối tới NAS...",
            font=FONT_BODY_MD,
            text_color=COLOR_INFO,
            wraplength=540,
        )
        self.summary_lbl.pack(padx=16, pady=10)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=20, pady=(4, 18))

        self.retry_btn = ctk.CTkButton(
            footer,
            text="Thử Lại",
            image=self._refresh_icon,
            compound="left",
            font=FONT_BODY_MD,
            width=116,
            height=36,
            corner_radius=RADII.MD,
            fg_color=THEME_SURFACE_CARD,
            hover_color=THEME_SURFACE_ELEVATED,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_INK_PRIMARY,
            command=self._start_diagnostics,
        )
        self.retry_btn.pack(side="left")

        self.close_btn = ctk.CTkButton(
            footer,
            text="Đóng",
            font=FONT_BODY_BOLD,
            width=120,
            height=36,
            corner_radius=RADII.MD,
            fg_color=COLOR_INFO,
            hover_color=COLOR_INFO_HOVER,
            text_color="#FFFFFF",
            command=self.destroy,
        )
        self.close_btn.pack(side="right")

    def _start_diagnostics(self) -> None:
        while not self._probe_queue.empty():
            with contextlib.suppress(queue.Empty):
                self._probe_queue.get_nowait()

        self.retry_btn.configure(state="disabled")
        self.summary_lbl.configure(text="Đang kiểm tra kết nối tới NAS...", text_color=COLOR_INFO)

        for w in self.step_widgets:
            w["title"].configure(text=f"[Đang chờ] {w['raw_name']}", text_color=THEME_INK_MUTED)
            w["detail"].configure(text="")

        threading.Thread(target=self._run_probe_thread, daemon=True).start()
        self._schedule_probe_poll()

    def _schedule_probe_poll(self) -> None:
        if not self._is_closing:
            self._poll_after_id = self.after(50, self._poll_probe_queue)

    def _poll_probe_queue(self) -> None:
        if self._is_closing:
            return
        finished = False
        while not self._probe_queue.empty():
            try:
                item = self._probe_queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "step":
                _, step_idx, status, detail_text = item
                self._apply_step(step_idx, status, detail_text)
            elif kind == "done":
                _, success, message, result = item
                self._apply_finish(success, message, result)
                finished = True

        if not finished and not self._is_closing:
            self._schedule_probe_poll()

    def _run_probe_thread(self) -> None:
        self._update_step(
            0,
            "IN_PROGRESS",
            f"Đang kết nối {self.profile.protocol.value} tới {self.profile.host}:{self.profile.port}...",
        )

        adapter: StorageAdapter | None = None
        try:
            factory = self.storage_adapter_factory or create_storage_adapter
            adapter = factory(
                self.profile,
                self.credential_store,
                self.password or None,
            )
            result = adapter.test_connection()
        except Exception as exc:
            result = ConnectionTestResult(
                ok=False,
                protocol=self.profile.protocol,
                latency_ms=0.0,
                write_permission_ok=False,
                free_space_bytes=None,
                message=str(exc),
            )
        finally:
            if adapter is not None:
                with contextlib.suppress(Exception):
                    adapter.disconnect()

        if result.ok:
            self._update_step(
                0,
                "SUCCESS",
                f"Phản hồi: {result.latency_ms:.1f} ms ({result.protocol.value} - Thông tuyến)",
            )
            self._update_step(
                1,
                "SUCCESS",
                f"Xác thực hợp lệ cho tài khoản '{self.profile.username or 'mặc định'}'",
            )
            self._update_step(
                2,
                "SUCCESS",
                f"Tìm thấy thư mục chia sẻ: {self.profile.share_or_root}",
            )
            if result.write_permission_ok:
                self._update_step(
                    3,
                    "SUCCESS",
                    "Đã tạo và xóa tệp kiểm tra .nas_probe_*.tmp an toàn. Quyền ghi: Đạt",
                )
            else:
                self._update_step(
                    3,
                    "FAILED",
                    "Không có quyền ghi/xóa trên thư mục chia sẻ Synology.",
                )

            if result.free_space_bytes is not None:
                free_str = format_bytes(result.free_space_bytes)
                self._update_step(
                    4,
                    "SUCCESS",
                    f"Dung lượng trống khả dụng trên NAS: {free_str}",
                )
            else:
                self._update_step(
                    4,
                    "SUCCESS",
                    "Giao thức không báo cáo dung lượng trống (Kết nối hoạt động bình thường)",
                )

            self._finish_diagnosis(
                True,
                f"Kết nối khả dụng & an toàn ({result.latency_ms:.1f} ms)",
                result,
            )
            return

        msg_lower = (result.message or "").lower()
        if any(kw in msg_lower for kw in ("auth", "login", "password", "credential", "530", "logon")):
            self._update_step(0, "SUCCESS", f"Đã kết nối TCP ({result.latency_ms:.1f} ms)")
            self._update_step(
                1,
                "FAILED",
                f"{result.message} — Kiểm tra lại Tài khoản / Mật khẩu trong Hồ sơ NAS.",
            )
            self._finish_diagnosis(False, "Xác thực tài khoản NAS thất bại.", result)
        elif any(kw in msg_lower for kw in ("root", "share", "not exist", "550", "no such file", "path")):
            self._update_step(0, "SUCCESS", f"Đã kết nối TCP ({result.latency_ms:.1f} ms)")
            self._update_step(1, "SUCCESS", f"Tài khoản '{self.profile.username}' đã xác thực")
            self._update_step(
                2,
                "FAILED",
                f"{result.message} — Kiểm tra tên thư mục chia sẻ trên Synology DSM.",
            )
            self._finish_diagnosis(False, "Không tìm thấy thư mục chia sẻ trên NAS.", result)
        elif any(kw in msg_lower for kw in ("write", "permission", "denied", "read-only")):
            self._update_step(0, "SUCCESS", f"Đã kết nối TCP ({result.latency_ms:.1f} ms)")
            self._update_step(1, "SUCCESS", f"Tài khoản '{self.profile.username}' đã xác thực")
            self._update_step(2, "SUCCESS", f"Thư mục '{self.profile.share_or_root}' tồn tại")
            self._update_step(
                3,
                "FAILED",
                f"{result.message} — Tài khoản chưa được cấp quyền Read/Write trên Synology DSM.",
            )
            self._finish_diagnosis(False, "Tài khoản không có quyền Ghi (Write Permission).", result)
        else:
            self._update_step(
                0,
                "FAILED",
                f"{result.message or 'Không thể kết nối tới NAS'} — Kiểm tra IP, Tailscale VPN hoặc cổng {self.profile.port}.",
            )
            self._finish_diagnosis(False, result.message or "Không thể kết nối tới máy chủ NAS Synology.", result)

    def _update_step(self, step_idx: int, status: str, detail_text: str) -> None:
        self._probe_queue.put(("step", step_idx, status, detail_text))

    def _finish_diagnosis(
        self,
        success: bool,
        message: str,
        result: ConnectionTestResult,
    ) -> None:
        self._probe_queue.put(("done", success, message, result))

    def _apply_step(self, step_idx: int, status: str, detail_text: str) -> None:
        if self._is_closing or not self.winfo_exists():
            return
        w = self.step_widgets[step_idx]
        raw_name = w["raw_name"]
        if status == "IN_PROGRESS":
            w["title"].configure(text=f"[Đang kiểm tra] {raw_name}", text_color=COLOR_INFO)
        elif status == "SUCCESS":
            w["title"].configure(text=f"[✓] {raw_name}", text_color=COLOR_SUCCESS)
        elif status == "FAILED":
            w["title"].configure(text=f"[✕] {raw_name}", text_color=COLOR_DANGER)
        w["detail"].configure(text=f"  {detail_text}")

    def _apply_finish(
        self,
        success: bool,
        message: str,
        result: ConnectionTestResult,
    ) -> None:
        if not self._is_closing and self.winfo_exists():
            self.retry_btn.configure(state="normal")
            if success:
                self.summary_lbl.configure(text=f"✓ {message}", text_color=COLOR_SUCCESS)
            else:
                self.summary_lbl.configure(text=f"✕ {message}", text_color=COLOR_DANGER)
        if self.on_result:
            self.on_result(result)
