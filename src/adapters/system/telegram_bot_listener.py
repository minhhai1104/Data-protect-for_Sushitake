"""Telegram Bot Inbound Command Listener for Remote Panic Lock.

Allows the user to trigger 1-Click Panic Lock remotely via Telegram (/lock, /khoa).
Implements ADR-003 and ADR-005 security guidelines:
- Strictly verifies incoming chat_id against the authorized telegram_chat_id.
- Unauthorized messages are dropped immediately.
- Detects HTTP 409 Conflict when Webhook (Cloud Relay) or another poller is active.
- Dispatches Panic Lock non-blockingly to the main application thread.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable
from typing import Any

import requests

from src.adapters.system.notifier import SystemNotifier

logger = logging.getLogger(__name__)

CONFLICT_GUIDANCE_MSG = (
    "HTTP 409 Conflict từ Telegram getUpdates: Bot Token này đang bật Webhook "
    "(Cloud Relay) hoặc đang chạy trực tiếp trên một máy tính khác. "
    "Vui lòng bật Cloud Relay (Kết Nối & Từ Xa) để điều khiển nhiều máy cùng lúc không bị xung đột."
)


class TelegramBotListener(threading.Thread):
    """Background daemon thread listening for inbound Telegram commands."""

    def __init__(
        self,
        bot_token: str,
        allowed_chat_id: str,
        on_panic_lock: Callable[[], None],
        on_ota_update: Callable[[], None] | None = None,
        notifier: SystemNotifier | None = None,
        poll_timeout: int = 15,
        device_name: str = "PC",
        on_conflict: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(name="TelegramBotListener", daemon=True)
        self.bot_token = bot_token.strip()
        self.allowed_chat_id = str(allowed_chat_id).strip()
        self.device_name = device_name.strip() or "PC"
        self.on_panic_lock = on_panic_lock
        self.on_ota_update = on_ota_update
        self.notifier = notifier or SystemNotifier()
        self.poll_timeout = poll_timeout
        self.on_conflict = on_conflict
        self._stop_event = threading.Event()
        self.last_update_id = 0
        self.conflict_detected = False
        self.conflict_message = ""
        self._session = requests.Session()

    def stop(self) -> None:
        """Signal the polling loop to stop."""
        self._stop_event.set()
        with contextlib.suppress(Exception):
            self._session.close()

    def _handle_conflict(self) -> None:
        """Record HTTP 409 Conflict state, log guidance, and notify UI callback once."""
        first_trigger = not self.conflict_detected
        self.conflict_detected = True
        self.conflict_message = CONFLICT_GUIDANCE_MSG
        logger.warning(CONFLICT_GUIDANCE_MSG)
        if first_trigger and self.on_conflict:
            with contextlib.suppress(Exception):
                self.on_conflict(CONFLICT_GUIDANCE_MSG)

    def run(self) -> None:
        """Main polling loop with offset synchronization and 409 Conflict detection."""
        if not self.bot_token or not self.allowed_chat_id:
            logger.warning("TelegramBotListener not starting: missing token or chat_id.")
            return

        logger.info(
            "TelegramBotListener started for allowed_chat_id=%s",
            self.allowed_chat_id,
        )

        # 1. Discard stale messages sent before this session began
        try:
            init_url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
            resp = self._session.get(init_url, params={"offset": -1, "timeout": 3}, timeout=6)
            if resp.status_code == 409:
                self._handle_conflict()
            elif resp.status_code == 200:
                init_data: dict[str, Any] = resp.json()
                if init_data.get("ok") and init_data.get("result"):
                    self.last_update_id = init_data["result"][-1]["update_id"] + 1
                    logger.debug("Telegram offset synchronized to %d", self.last_update_id)
        except Exception as err:
            logger.debug("Error during initial Telegram offset sync: %s", err)

        # 2. Polling loop
        while not self._stop_event.is_set():
            try:
                poll_url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
                resp = self._session.get(
                    poll_url,
                    params={"offset": self.last_update_id, "timeout": self.poll_timeout},
                    timeout=self.poll_timeout + 10,
                )
                if resp.status_code == 409:
                    self._handle_conflict()
                    self._stop_event.wait(5.0)
                    continue
                if resp.status_code != 200:
                    self._stop_event.wait(3.0)
                    continue

                data: dict[str, Any] = resp.json()
                if not data.get("ok"):
                    self._stop_event.wait(3.0)
                    continue

                self.conflict_detected = False
                self.conflict_message = ""
                updates = data.get("result", [])
                for upd in updates:
                    update_id = upd.get("update_id", 0)
                    self.last_update_id = max(self.last_update_id, update_id + 1)

                    message = upd.get("message") or upd.get("edited_message")
                    if not message:
                        continue

                    chat = message.get("chat", {})
                    incoming_chat_id = str(chat.get("id", "")).strip()
                    text = message.get("text", "").strip()

                    # Strict Security Gate: chat_id MUST match allowed_chat_id
                    if incoming_chat_id != self.allowed_chat_id:
                        logger.warning(
                            "Unauthorized Telegram message from chat_id '%s' (allowed: '%s') rejected.",
                            incoming_chat_id,
                            self.allowed_chat_id,
                        )
                        continue

                    if not text:
                        continue

                    raw_cmd = text.split()[0].lower()
                    cmd = raw_cmd.split("@")[0]
                    if cmd in ("/lock", "/panic", "/khoa"):
                        logger.warning(
                            "Received verified remote panic command '%s' from chat_id %s",
                            cmd,
                            incoming_chat_id,
                        )
                        self.notifier.send_telegram(
                            bot_token=self.bot_token,
                            chat_id=self.allowed_chat_id,
                            message=(
                                "🚨 <b>DATA PROTECT - ĐÃ NHẬN LỆNH KHÓA KHẨN CẤP TỪ XA</b>\n\n"
                                f"⚡ Thiết bị: <b>[{self.device_name}]</b>\n"
                                "Đang tiến hành cưỡng chế đóng Zalo, mã hóa toàn bộ dữ liệu an toàn "
                                "vào Két và làm trắng máy tính..."
                            ),
                        )
                        try:
                            self.on_panic_lock()
                        except Exception as exc:
                            logger.exception("Error executing on_panic_lock callback: %s", exc)

                    elif cmd in ("/update", "/capnhat"):
                        logger.info(
                            "Received verified remote update command '%s' from chat_id %s",
                            cmd,
                            incoming_chat_id,
                        )
                        self.notifier.send_telegram(
                            bot_token=self.bot_token,
                            chat_id=self.allowed_chat_id,
                            message=(
                                "🔄 <b>DATA PROTECT - ĐÃ NHẬN LỆNH CẬP NHẬT TỪ XA</b>\n\n"
                                f"⚡ Thiết bị: <b>[{self.device_name}]</b>\n"
                                "Đang kiểm tra bản phát hành mới trên GitHub Releases, "
                                "tải và nâng cấp im lặng..."
                            ),
                        )
                        if self.on_ota_update:
                            try:
                                self.on_ota_update()
                            except Exception as exc:
                                logger.exception("Error executing on_ota_update callback: %s", exc)

                    elif cmd in ("/start", "/help"):
                        self.notifier.send_telegram(
                            bot_token=self.bot_token,
                            chat_id=self.allowed_chat_id,
                            message=(
                                "🛡️ <b>DATA PROTECT - HỆ THỐNG ĐIỀU KHIỂN TỪ XA</b>\n\n"
                                "Các lệnh khả dụng:\n"
                                "● <code>/lock</code> : Kích hoạt Khóa Khẩn Cấp toàn bộ dữ liệu ngay lập tức\n"
                                "● <code>/update</code> : Cập nhật OTA phiên bản mới nhất từ xa\n"
                                "● <code>/status</code> : Kiểm tra trạng thái máy tính\n"
                                "● <code>/help</code> : Xem hướng dẫn sử dụng"
                            ),
                        )

                    elif cmd in ("/status", "/check"):
                        self.notifier.send_telegram(
                            bot_token=self.bot_token,
                            chat_id=self.allowed_chat_id,
                            message=(
                                "🛡️ <b>DATA PROTECT - TRẠNG THÁI MÁY TÍNH</b>\n\n"
                                "● Ứng dụng: Đang chạy bảo vệ ngầm (System Standby)\n"
                                "● Trạng thái kết nối: Sẵn sàng nhận lệnh <code>/lock</code> từ xa."
                            ),
                        )

            except requests.RequestException:
                if self._stop_event.is_set():
                    break
                self._stop_event.wait(3.0)
            except Exception as err:
                if self._stop_event.is_set():
                    break
                logger.debug("Unexpected error in Telegram polling loop: %s", err)
                self._stop_event.wait(3.0)

        logger.info("TelegramBotListener stopped.")
