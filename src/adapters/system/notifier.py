"""System Notification Adapter.

Dispatches backup execution status notifications via:
1. Telegram Bot API (using requests) with markdown/HTML summaries.
2. Windows Toast Notifications (win10toast with PowerShell fallback).
Conforms strictly to docs/ARCHITECTURE_CONTRACT.md section 1 & 2.
"""

import html
import logging
import subprocess
import sys
from typing import Any

import requests

from src.adapters.storage.base import format_bytes, format_speed
from src.domain.enums import PostBackupAction
from src.domain.models import BackupJob, JobRunSummary, NotificationConfig
from src.domain.protocols import CredentialStore

logger = logging.getLogger(__name__)

TELEGRAM_API_URL_TEMPLATE = "https://api.telegram.org/bot{token}/sendMessage"


class SystemNotifier:
    """Dispatches notifications across Telegram and Windows Toast channels."""

    def __init__(
        self,
        credential_store: CredentialStore | None = None,
        session: requests.Session | None = None,
    ) -> None:
        """Initialize SystemNotifier.

        Args:
            credential_store: Optional secure store to retrieve telegram bot token.
            session: Optional requests.Session for HTTP connection pooling or mocking in tests.
        """
        self.credential_store = credential_store
        self.session = session or requests.Session()

    def send_telegram(
        self,
        bot_token: str,
        chat_id: str,
        message: str,
        parse_mode: str = "HTML",
        timeout: int = 10,
    ) -> bool:
        """Send a message via Telegram Bot API.

        Args:
            bot_token: Secret Telegram Bot Token (e.g. 123456:ABC-DEF...).
            chat_id: Target user or group chat ID.
            message: Formatted text content.
            parse_mode: Telegram parse mode ('HTML' or 'MarkdownV2').
            timeout: HTTP request timeout in seconds.

        Returns:
            True if HTTP 200 OK was received with 'ok': true in payload, False otherwise.
        """
        if not bot_token or not chat_id:
            logger.warning("Telegram notification skipped: bot_token or chat_id is missing.")
            return False

        url = TELEGRAM_API_URL_TEMPLATE.format(token=bot_token)
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": message,
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        }

        try:
            resp = self.session.post(url, json=payload, timeout=timeout)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("ok"):
                    logger.info("Telegram notification sent successfully to chat_id=%s", chat_id)
                    return True
                logger.error("Telegram API error response: %s", data)
                return False
            logger.error("Telegram POST returned HTTP %d: %s", resp.status_code, resp.text)
            return False
        except requests.RequestException as exc:
            logger.error("Failed to transmit Telegram notification: %s", exc)
            return False

    def send_windows_toast(
        self,
        title: str,
        message: str,
        duration: int = 5,
    ) -> bool:
        """Display a native Windows Toast notification.

        Tries `win10toast` first. If unavailable, falls back to a PowerShell script.

        Args:
            title: Notification headline.
            message: Notification body text.
            duration: Display duration in seconds.

        Returns:
            True if the notification was dispatched, False otherwise.
        """
        # Attempt 1: win10toast
        try:
            from win10toast import ToastNotifier

            toaster = ToastNotifier()
            toaster.show_toast(title, message, duration=duration, threaded=True)
            logger.info("Windows toast displayed via win10toast: %s", title)
            return True
        except Exception as exc:
            logger.debug("win10toast unavailable or failed (%s). Attempting PowerShell fallback.", exc)

        # Attempt 2: PowerShell Windows Runtime Notification fallback
        if sys.platform == "win32":
            try:
                ps_script = f"""
                [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
                $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
                $textNodes = $template.GetElementsByTagName("text")
                $textNodes.Item(0).AppendChild($template.CreateTextNode('{title.replace("'", "''")}')) > $null
                $textNodes.Item(1).AppendChild($template.CreateTextNode('{message.replace("'", "''")}')) > $null
                $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
                [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("DataProtect").Show($toast)
                """
                res = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                    capture_output=True,
                    text=True,
                    timeout=duration + 3,
                    check=False,
                )
                if res.returncode == 0:
                    logger.info("Windows toast displayed via PowerShell fallback: %s", title)
                    return True
            except Exception as ps_exc:
                logger.warning("PowerShell toast notification fallback failed: %s", ps_exc)

        logger.info("Toast notification skipped (no GUI/Windows runtime available): %s - %s", title, message)
        return False

    def format_telegram_report(
        self,
        job_name: str,
        summary: JobRunSummary,
        post_action: PostBackupAction = PostBackupAction.NONE,
    ) -> str:
        """Construct an HTML-formatted message summarizing a backup run for Telegram.

        Args:
            job_name: Name of the executed backup job.
            summary: JobRunSummary with metrics.
            post_action: Subsequent power management action.

        Returns:
            Formatted HTML string for Telegram sendMessage API.
        """
        status_icon = "✅" if summary.status == "COMPLETED" else ("⚠️" if "ERROR" in summary.status else "❌")
        safe_job_name = html.escape(job_name)
        status_label = html.escape(summary.status)

        action_labels = {
            PostBackupAction.NONE: "Không có",
            PostBackupAction.SHUTDOWN: "Tắt máy tính (Shutdown PC)",
            PostBackupAction.HIBERNATE: "Ngủ đông (Hibernate PC)",
            PostBackupAction.SLEEP: "Chế độ ngủ (Sleep PC)",
        }
        action_text = action_labels.get(post_action, str(post_action))

        duration_sec = 0.0
        if summary.finished_at and summary.started_at:
            duration_sec = max(0.0, (summary.finished_at - summary.started_at).total_seconds())

        lines = [
            f"{status_icon} <b>BÁO CÁO SAO LƯU SYNOLOGY NAS</b>",
            "━━━━━━━━━━━━━━━━━━",
            f"📂 <b>Công việc:</b> {safe_job_name}",
            f"📊 <b>Trạng thái:</b> <code>{status_label}</code>",
            f"⏱ <b>Thời lượng:</b> {duration_sec:.1f} giây",
            f"📁 <b>Tệp tải lên:</b> {summary.uploaded_files} / {summary.total_files}",
            f"🛡 <b>Đã kiểm chứng (SHA-256):</b> {summary.verified_files}",
            f"⏭ <b>Bỏ qua:</b> {summary.skipped_files}",
            f"❌ <b>Tệp lỗi:</b> {summary.failed_files}",
            f"🚀 <b>Dữ liệu sao lưu:</b> {format_bytes(summary.total_bytes_transferred)} ({format_speed(summary.average_speed_bps)})",
            f"🧹 <b>Đã giải phóng PC:</b> {format_bytes(summary.freed_pc_bytes)}",
            f"🔌 <b>Hành động nguồn:</b> {action_text}",
        ]

        if summary.error_messages:
            lines.append("⚠️ <b>Chi tiết lỗi gần nhất:</b>")
            for err in summary.error_messages[:3]:
                lines.append(f"  • <code>{html.escape(err)}</code>")

        return "\n".join(lines)

    def format_toast_content(
        self,
        job_name: str,
        summary: JobRunSummary,
    ) -> tuple[str, str]:
        """Construct headline and body strings for native Windows Toast notification."""
        status_text = "Thành công" if summary.status == "COMPLETED" else "Có lỗi xảy ra"
        title = f"Sao lưu NAS: {job_name} ({status_text})"
        body = (
            f"Đã sao lưu: {summary.uploaded_files}/{summary.total_files} tệp | "
            f"Giải phóng PC: {format_bytes(summary.freed_pc_bytes)}"
        )
        return title, body

    def notify_job_completed(
        self,
        job: BackupJob,
        summary: JobRunSummary,
        bot_token: str | None = None,
        post_action: PostBackupAction | None = None,
    ) -> dict[str, bool]:
        """Send notifications to all enabled channels according to Job configuration.

        Args:
            job: BackupJob entity containing NotificationConfig and PostActionConfig.
            summary: Completed JobRunSummary.
            bot_token: Explicit Telegram bot token override (otherwise read from credential_store).
            post_action: PostBackupAction override (otherwise read from job.post_action_config).

        Returns:
            Dictionary indicating delivery status: {'telegram': bool, 'toast': bool}.
        """
        results = {"telegram": False, "toast": False}
        cfg: NotificationConfig = job.notification_config
        actual_post_action = post_action if post_action is not None else job.post_action_config.action

        # 1. Telegram Dispatch
        if cfg.enable_telegram and cfg.telegram_chat_id:
            token = bot_token
            if not token and cfg.telegram_bot_token_key:
                if self.credential_store:
                    token = self.credential_store.get_password("telegram_bot", cfg.telegram_bot_token_key)
                    if not token:
                        token = self.credential_store.get_password("telegram", cfg.telegram_bot_token_key)
                if not token:
                    # In case user stored raw token directly in configuration field
                    token = cfg.telegram_bot_token_key

            if token:
                msg = self.format_telegram_report(job.name, summary, actual_post_action)
                results["telegram"] = self.send_telegram(
                    bot_token=token,
                    chat_id=cfg.telegram_chat_id,
                    message=msg,
                )
            else:
                logger.warning("Telegram notification enabled but bot token could not be resolved.")

        # 2. Windows Toast Dispatch
        if cfg.enable_windows_toast:
            title, body = self.format_toast_content(job.name, summary)
            results["toast"] = self.send_windows_toast(title, body)

        return results
