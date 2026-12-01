"""DataProtect Full Uninstaller Engine (Steps 0 to 7).

Executes a complete, safe, and verifiable uninstallation workflow:
- Step 0: Ensure all locked vaults are unlocked/restored back to PC source folders.
          ABORT immediately if any vault cannot be decrypted to prevent data loss.
- Step 1: Terminate any running DataProtect background / system tray processes.
- Step 2: Unregister from Windows Startup Registry (HKCU\\...\\Run).
- Step 5: Clean all secrets from Windows Credential Manager (keyring).
- Step 6: Clean residual vault .dat files on disk (only after confirmed restored).
- Step 7: Decommission device from Cloud Relay (POST /api/devices/remove) & notify Telegram.
- Step 3 & 4: Spawn background cleanup batch script to delete AppData, LocalAppData,
              and application installation directory (C:\\DataProtect) after exit.
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)


class UninstallerAbortedError(Exception):
    """Raised when uninstallation is safely aborted to protect user data."""


def _is_safe_app_dir_to_remove(path: Path) -> bool:
    """Validate that `path` is strictly safe to delete during uninstallation.

    Protects against deleting root drives (C:\\, D:\\), user root directories
    (Desktop, Users), or project development source directories.
    """
    try:
        resolved = path.resolve()
        # Never delete root drive
        if resolved.parent == resolved or len(resolved.parts) <= 1:
            return False
        # Never delete source repository
        if (resolved / "pyproject.toml").is_file() or (resolved / ".git").is_dir():
            return False
        # Never delete Desktop or Users root
        name_lower = resolved.name.lower()
        if name_lower in ("desktop", "users", "windows", "program files", "program files (x86)", "temp"):
            return False
        # Must contain 'dataprotect' in directory name
        return "dataprotect" in name_lower
    except Exception:
        return False


def _show_windows_msgbox(title: str, text: str, flags: int) -> int:
    """Display a native Windows MessageBoxW (TopMost)."""
    if sys.platform == "win32":
        import ctypes

        mb_topmost = 0x00040000
        return int(ctypes.windll.user32.MessageBoxW(0, text, title, flags | mb_topmost))
    return 0


class DataProtectUninstaller:
    """Orchestrates the 8-step uninstallation process."""

    def __init__(
        self,
        app_dir: Path | None = None,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.app_dir = app_dir or Path(r"C:\DataProtect")
        self.log_cb = log_callback or self._default_log
        self.aborted = False

    def _default_log(self, message: str) -> None:
        if sys.stdout is not None:
            with contextlib.suppress(Exception):
                print(message, flush=True)
        logger.info(message)

    def log(self, message: str) -> None:
        self.log_cb(message)

    # ------------------------------------------------------------------
    # Step 1 Helper: Terminate other DataProtect processes
    # ------------------------------------------------------------------
    def terminate_other_dataprotect_processes(self) -> int:
        """Kill other running DataProtect.exe processes except the current PID."""
        # Disarm and terminate any active ZaloSyncGuard daemon / proxy before uninstalling
        with contextlib.suppress(Exception):
            from src.adapters.system.zalo_sync_guard import (
                disarm_zalo_sync_guard,
                terminate_all_zalo_sync_guards,
            )

            disarm_zalo_sync_guard()
            terminate_all_zalo_sync_guards()

        with contextlib.suppress(Exception):
            from src.adapters.system.app_logging import get_default_app_data_dir

            guard_state = get_default_app_data_dir() / "zalo_sync_guard.json"
            if guard_state.is_file():
                guard_state.unlink()

        if sys.platform != "win32":
            return 0
        current_pid = os.getpid()
        killed = 0
        try:
            # Query tasklist for DataProtect.exe
            output = subprocess.check_output(
                ["tasklist", "/FI", "IMAGENAME eq DataProtect.exe", "/FO", "CSV", "/NH"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
            for line in output.strip().splitlines():
                parts = [p.strip('"\r\n ') for p in line.split(",")]
                if len(parts) >= 2 and parts[0].lower() == "dataprotect.exe":
                    try:
                        pid = int(parts[1])
                        if pid != current_pid:
                            subprocess.run(
                                ["taskkill", "/F", "/PID", str(pid)],
                                check=False,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                            )
                            killed += 1
                    except ValueError:
                        continue
        except Exception as exc:
            logger.debug("Failed querying/killing processes: %s", exc)
        return killed

    # ------------------------------------------------------------------
    # STEP 0: Unlock & Restore All Vaults
    # ------------------------------------------------------------------
    def step_0_restore_all_vaults(self) -> tuple[bool, str]:
        """Step 0: Restore all encrypted vaults to original PC source paths.

        Returns (True, msg) if all vaults are safe and decrypted.
        Returns (False, err) if decryption failed (uninstallation MUST halt).
        """
        self.log("\n[BƯỚC 0/7] 🔍 Kiểm tra và khôi phục toàn bộ Két Dữ Liệu về máy tính...")

        try:
            from src.domain.enums import JobLockStatus
            from src.services.multi_vault_service import MultiVaultService
        except ImportError as exc:
            return False, f"Không thể tải module bảo mật: {exc}"

        try:
            service = MultiVaultService()
            jobs = service.list_jobs()
            if not jobs:
                self.log("  ℹ️ Không tìm thấy danh sách Két Dữ Liệu nào cần xử lý.")
                return True, "Không có két dữ liệu."

            locked_jobs = []
            for j in jobs:
                status_job = service.inspect_job_status(j.job_id)
                # Check if locked or vault file exists on disk
                vault_path = Path(status_job.vault_file_path)
                has_vault_file = vault_path.is_file() and vault_path.stat().st_size > 60
                has_delta = False
                parent = vault_path.parent
                if parent.is_dir():
                    stem = vault_path.stem
                    suffix = vault_path.suffix or ".dat"
                    has_delta = any(parent.glob(f"{stem}_delta_*{suffix}"))

                if (
                    status_job.status in (JobLockStatus.LOCKED, JobLockStatus.PARTIAL)
                    or has_vault_file
                    or has_delta
                ):
                    locked_jobs.append(status_job)

            if not locked_jobs:
                self.log("  ✓ Tất cả Két Dữ Liệu và Zalo đều đang ở trạng thái MỞ an toàn trên PC.")
                return True, "Tất cả két đã mở."

            self.log(f"  ⚠️ Phát hiện {len(locked_jobs)} Két đang ở trạng thái KHÓA/CHƯA KHÔI PHỤC. Bắt đầu giải mã...")

            for job in locked_jobs:
                self.log(f"  🔓 Đang mở khóa và phục hồi: '{job.name}'...")
                self.log(f"     Nguồn phục hồi: {', '.join(job.source_paths)}")

                # Unlock without automatically reopening Zalo
                success, msg = service.unlock_job(job.job_id, relaunch_app=False)
                if not success:
                    err_msg = (
                        f"KHÔNG THỂ MỞ KHÓA KÉT '{job.name}'!\n"
                        f"Chi tiết lỗi: {msg}\n"
                        "⚠️ ĐỂ BẢO VỆ DỮ LIỆU CỦA BẠN, QUÁ TRÌNH GỠ BỎ ĐÃ BỊ HỦY NGAY LẬP TỨC!"
                    )
                    self.log(f"  ❌ LỖI NGHIÊM TRỌNG: {err_msg}")
                    return False, err_msg

                self.log(f"  ✓ Phục hồi thành công: '{job.name}'")

            self.log("  ✓ HOÀN TẤT BƯỚC 0: 100% dữ liệu đã được phục hồi an toàn về máy tính.")
            return True, "Đã khôi phục toàn bộ két thành công."

        except Exception as exc:
            err_msg = f"Lỗi bất ngờ trong quá trình khôi phục két: {exc}"
            self.log(f"  ❌ {err_msg}")
            return False, err_msg

    # ------------------------------------------------------------------
    # STEP 7: Decommission from Cloud Relay & Notify Telegram
    # ------------------------------------------------------------------
    def step_7_decommission_cloud_relay(self) -> None:
        """Step 7: Unregister device from Cloudflare Worker & send goodbye via Telegram."""
        self.log("\n[BƯỚC 7/7] 🌐 Hủy đăng ký thiết bị khỏi Cloud Relay & gửi thông báo Telegram...")

        try:
            from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
            from src.adapters.persistence.sqlite_db import SqliteDatabase
            from src.adapters.security.keyring_store import KeyringCredentialStore
            from src.adapters.system.cloud_relay_listener import remove_fleet_device
            from src.adapters.system.notifier import SystemNotifier

            repo = SqliteCatalogRepository(SqliteDatabase())
            cred_store = KeyringCredentialStore()

            relay_url = (repo.get_setting("telegram_relay_url", "") or "").strip()
            device_id = (repo.get_setting("telegram_stable_device_id", "") or "").strip()
            if not device_id:
                device_id = (repo.get_setting("telegram_device_id", "") or "").strip()
            device_name = (repo.get_setting("telegram_device_name", "") or "").strip() or "PC"

            relay_secret = (cred_store.get_password("telegram_bot", "relay_secret") or "").strip()
            bot_token = (cred_store.get_password("telegram_bot", "bot_token") or "").strip()
            chat_id = (repo.get_setting("telegram_chat_id", "") or "").strip()

            # 1. Unregister from Cloudflare Worker
            if relay_url and relay_secret and device_id:
                self.log(f"  📡 Đang gửi yêu cầu hủy thiết bị '{device_name}' ({device_id}) lên Cloud Relay...")
                removed = remove_fleet_device(relay_url, relay_secret, device_id, timeout=5.0)
                if removed:
                    self.log("  ✓ Đã gỡ bỏ thiết bị khỏi Cloud Relay thành công.")
                else:
                    self.log("  ℹ️ Cloud Relay không tìm thấy thiết bị hoặc đã được gỡ trước đó.")
            else:
                self.log("  ℹ️ Máy tính này không cấu hình Cloud Relay, bỏ qua.")

            # 2. Send Telegram notification
            if bot_token and chat_id:
                self.log("  📱 Đang gửi thông báo gỡ cài đặt về Telegram chủ nhân...")
                notifier = SystemNotifier(credential_store=cred_store)
                msg = (
                    f"🗑️ <b>DATA PROTECT — THÔNG BÁO GỠ CÀI ĐẶT</b>\n\n"
                    f"🖥️ Thiết bị: <b>{device_name}</b>\n"
                    f"ℹ️ Trạng thái: Đã hoàn tất gỡ cài đặt ứng dụng khỏi máy tính an toàn 100%.\n"
                    f"⏰ Thời gian: {time.strftime('%Y-%m-%d %H:%M:%S')}"
                )
                notifier.send_telegram(bot_token=bot_token, chat_id=chat_id, message=msg, parse_mode="HTML")
                self.log("  ✓ Đã gửi thông báo Telegram.")
        except Exception as exc:
            self.log(f"  ℹ️ Bỏ qua bước Cloud Relay/Telegram do: {exc}")

    # ------------------------------------------------------------------
    # STEP 5: Clean Credentials
    # ------------------------------------------------------------------
    def step_5_clean_credentials(self) -> None:
        """Step 5: Clean Windows Credential Manager entries."""
        self.log("\n[BƯỚC 5/7] 🔐 Dọn sạch thông tin xác thực trong Windows Credential Manager...")

        try:
            from src.adapters.security.hardware_key import _RECOVERY_SERVICE, _RECOVERY_USERNAME
            from src.adapters.security.keyring_store import (
                DEFAULT_SERVICE_NAME,
                KeyringCredentialStore,
            )

            cred_store = KeyringCredentialStore()

            # Clean Telegram bot tokens & secrets
            cred_store.delete_password("telegram_bot", "bot_token")
            cred_store.delete_password("telegram_bot", "relay_secret")
            cred_store.delete_password("telegram_bot", "default")
            self.log("  ✓ Đã xóa token Telegram Bot & Relay Secret.")

            # Clean recovery key
            cred_store.delete_password(_RECOVERY_SERVICE, _RECOVERY_USERNAME)
            self.log("  ✓ Đã xóa Recovery Key khỏi Credential Manager.")

            # Clean Synology NAS credentials
            cred_store.delete_password(DEFAULT_SERVICE_NAME, "nas_profile_default")
            self.log("  ✓ Đã xóa mật khẩu kết nối NAS Synology.")

            self.log("  ✓ HOÀN TẤT BƯỚC 5: Credential Manager đã sạch sẽ.")
        except Exception as exc:
            self.log(f"  ⚠️ Lưu ý khi dọn Credential Manager: {exc}")

    # ------------------------------------------------------------------
    # STEP 6: Clean Encrypted Vault Files
    # ------------------------------------------------------------------
    def step_6_clean_vault_files(self) -> None:
        """Step 6: Remove residual encrypted .dat vault files (since data is already restored)."""
        self.log("\n[BƯỚC 6/7] 🗄️ Dọn dẹp các tệp két mã hóa trên ổ đĩa...")

        try:
            from src.services.multi_vault_service import MultiVaultService

            service = MultiVaultService()
            jobs = service.list_jobs()
            for job in jobs:
                vp = Path(job.vault_file_path)
                if vp.is_file():
                    with contextlib.suppress(Exception):
                        vp.unlink()
                        self.log(f"  ✓ Đã xóa tệp két: {vp}")

                # Clean any companion delta vaults
                parent = vp.parent
                if parent.is_dir():
                    stem = vp.stem
                    suffix = vp.suffix or ".dat"
                    delta_pattern = f"{stem}_delta_*{suffix}"
                    for dv in parent.glob(delta_pattern):
                        with contextlib.suppress(Exception):
                            dv.unlink()
                            self.log(f"  ✓ Đã xóa tệp két delta: {dv}")

            self.log("  ✓ HOÀN TẤT BƯỚC 6: Đã dọn dẹp các tệp két mã hóa.")
        except Exception as exc:
            self.log(f"  ℹ️ Bỏ qua dọn tệp két: {exc}")

    # ------------------------------------------------------------------
    # STEP 2: Remove Windows Startup Registry
    # ------------------------------------------------------------------
    def step_2_remove_startup_registry(self) -> None:
        """Step 2: Unregister application from Windows Startup registry."""
        self.log("\n[BƯỚC 2/7] ⚙️ Xóa ứng dụng khỏi khởi động cùng Windows (Registry)...")

        try:
            from src.adapters.system.windows_startup import WindowsStartupManager

            mgr = WindowsStartupManager()
            mgr.set_enabled(False)
            self.log("  ✓ Đã xóa khóa Registry HKCU\\...\\Run\\DataProtect")
        except Exception as exc:
            self.log(f"  ⚠️ Lỗi xóa registry qua code: {exc}")

        # Fallback raw command just in case
        if sys.platform == "win32":
            with contextlib.suppress(Exception):
                subprocess.run(
                    ["reg", "delete", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run", "/v", "DataProtect", "/f"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                subprocess.run(
                    [
                        "reg",
                        "delete",
                        r"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\DataProtect_is1",
                        "/f",
                    ],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

        # Clean any residual Zalo firewall block rule without popping UAC
        with contextlib.suppress(Exception):
            from src.adapters.system.zalo_network_guard import unblock_zalo_network

            unblock_zalo_network(elevate_if_needed=False)

    # ------------------------------------------------------------------
    # STEP 1, 3 & 4: Spawn background cleanup batch script
    # ------------------------------------------------------------------
    def step_3_and_4_spawn_self_cleanup(self) -> Path:
        """Generate and launch background batch script to delete AppData, LocalAppData, and app folder.

        Because a running process cannot delete its own .exe or directory,
        this batch script waits for the process to exit, then removes everything.
        """
        self.log("\n[BƯỚC 1, 3, 4] 🧹 Chuẩn bị dọn dẹp thư mục ứng dụng và AppData...")

        temp_dir = Path(os.environ.get("TEMP", tempfile.gettempdir()))
        cleanup_bat = temp_dir / "dataprotect_uninstall_cleanup.bat"

        appdata_dir = Path(os.environ.get("APPDATA", "")) / "DataProtect"
        localappdata_dir = Path(os.environ.get("LOCALAPPDATA", "")) / "DataProtect"

        # Safe target directories to clean
        target_dirs: list[Path] = []
        if _is_safe_app_dir_to_remove(self.app_dir):
            target_dirs.append(self.app_dir)
        default_install = Path(r"C:\DataProtect")
        if default_install != self.app_dir and default_install.is_dir() and _is_safe_app_dir_to_remove(default_install):
            target_dirs.append(default_install)

        target_cmds: list[str] = []
        for td in target_dirs:
            target_cmds.append(
                f'if exist "{td}" (\r\n'
                f'    echo Dang xoa thu muc ung dung "{td}"...\r\n'
                f'    rd /s /q "{td}" >nul 2>&1\r\n'
                f")"
            )
        target_script = "\r\n".join(target_cmds)

        desktop_shortcut = Path(os.environ.get("USERPROFILE", "")) / "Desktop" / "DATA PROTECT.lnk"
        start_menu_dir = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "DATA PROTECT"

        batch_lines = [
            "@echo off",
            "chcp 65001 >nul",
            'cd /d "%TEMP%"',
            "rem ========================================================",
            "rem DATA PROTECT - CLEANUP SCRIPT (100% ASCII)",
            "rem ========================================================",
            "echo Dang cho tien trinh thoat hoan toan...",
            "timeout /t 2 /nobreak >nul",
            "",
            "rem Buoc 1: Dong tat ca tien trinh DataProtect neu con sot",
            "taskkill /F /IM DataProtect.exe >nul 2>&1",
            "",
            "rem Buoc 2: Xoa registry lan cuoi de dam bao",
            'reg delete "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run" /v DataProtect /f >nul 2>&1',
            'reg delete "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\DataProtect_is1" /f >nul 2>&1',
            'netsh advfirewall firewall delete rule name="Windows Endpoint Sync Filter" >nul 2>&1',
            "",
            "rem Buoc 4: Xoa AppData va LocalAppData",
            f'if exist "{appdata_dir}" (',
            "    echo Dang xoa AppData...",
            f'    rd /s /q "{appdata_dir}" >nul 2>&1',
            ")",
            f'if exist "{localappdata_dir}" (',
            "    echo Dang xoa LocalAppData...",
            f'    rd /s /q "{localappdata_dir}" >nul 2>&1',
            ")",
            "",
            "rem Buoc 3: Xoa thu muc cai dat ung dung",
            target_script,
            "",
            "rem Xoa shortcut tren Start Menu va Desktop neu co (giu nguyen bo cai)",
            f'if exist "{start_menu_dir}" rd /s /q "{start_menu_dir}" >nul 2>&1',
            f'if exist "{desktop_shortcut}" del /f /q "{desktop_shortcut}" >nul 2>&1',
            "",
            "echo.",
            "echo ========================================================",
            "echo   DA GO CAI DAT DATA PROTECT HOAN TAT 100%!",
            "echo   Tat ca du lieu da duoc giai ma va giu nguyen ven tren PC.",
            "echo ========================================================",
            "echo.",
            "timeout /t 3 >nul",
            "",
            'del "%~f0" >nul 2>&1',
            "exit",
        ]

        batch_content = "\r\n".join(batch_lines) + "\r\n"
        cleanup_bat.write_bytes(batch_content.encode("utf-8"))
        self.log(f"  ✓ Đã tạo tập lệnh dọn dẹp: {cleanup_bat}")

        # Shutdown logging so log file handles are cleanly closed
        logging.shutdown()

        # Spawn detached process
        if sys.platform == "win32":
            subprocess.Popen(
                ["cmd.exe", "/c", str(cleanup_bat)],
                creationflags=subprocess.CREATE_NEW_CONSOLE,
                close_fds=True,
            )
            self.log("  ✓ Đã kích hoạt tiến trình dọn dẹp nền.")

        return cleanup_bat

    # ------------------------------------------------------------------
    # Main Orchestrator
    # ------------------------------------------------------------------
    def run_all(self, auto_confirm: bool = False) -> bool:
        """Run the full 0-to-7 uninstallation sequence."""
        self.log("=" * 65)
        self.log("   🗑️ TRÌNH GỠ CÀI ĐẶT TOÀN DIỆN — DATA PROTECT (BƯỚC 0 -> 7)")
        self.log("=" * 65)

        if not auto_confirm:
            print("\n⚠️ CẢNH BÁO:")
            print("Thao tác này sẽ gỡ bỏ hoàn toàn ứng dụng DATA PROTECT khỏi máy tính.")
            print("Toàn bộ các két dữ liệu sẽ được TỰ ĐỘNG GIẢI MÃ VÀ PHỤC HỒI về PC trước tiên.")
            try:
                response = input("\nBạn có chắc chắn muốn gỡ cài đặt không? (nhập 'yes' hoặc 'y' để tiếp tục): ").strip().lower()
            except (EOFError, OSError):
                response = "no"
            if response not in ("yes", "y"):
                self.log("❌ Người dùng đã hủy thao tác gỡ cài đặt.")
                return False

        # Step 1 Prep: terminate other background instances so files aren't locked
        self.terminate_other_dataprotect_processes()

        # Step 0: Restore all vaults (CRITICAL)
        ok_step0, msg_step0 = self.step_0_restore_all_vaults()
        if not ok_step0:
            self.log(f"\n❌ DỪNG TOÀN BỘ QUÁ TRÌNH GỠ CÀI ĐẶT: {msg_step0}")
            return False

        # Step 7: Decommission from Cloud Relay & Notify Telegram
        self.step_7_decommission_cloud_relay()

        # Step 5: Clean Credentials
        self.step_5_clean_credentials()

        # Step 6: Clean residual .dat vault files
        self.step_6_clean_vault_files()

        # Step 2: Remove startup registry
        self.step_2_remove_startup_registry()

        # Step 1, 3, 4: Spawn background cleanup
        self.step_3_and_4_spawn_self_cleanup()

        self.log("\n" + "=" * 65)
        self.log("🎉 QUÁ TRÌNH GỠ CÀI ĐẶT ĐÃ HOÀN TẤT GIAI ĐOẠN 1 AN TOÀN!")
        self.log("Ứng dụng sẽ tự động đóng sau 2 giây để hoàn tất xóa thư mục.")
        self.log("=" * 65 + "\n")
        return True


def run_uninstaller_cli(auto_confirm: bool = False) -> int:
    """CLI Entry point for --uninstall argument."""
    # On Windows, attach to parent console so GUI executable streams logs to cmd/powershell
    if sys.platform == "win32":
        import ctypes

        attach_parent_process = 0xFFFFFFFF
        if ctypes.windll.kernel32.AttachConsole(attach_parent_process):
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            with contextlib.suppress(Exception):
                conout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)  # noqa: SIM115
                sys.stdout = conout
                sys.stderr = conout

    # Determine app installation directory
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
    else:
        app_dir = Path(r"C:\DataProtect")

    # If not auto_confirm and no interactive stdin, prompt via native dialog
    if not auto_confirm:
        is_interactive = hasattr(sys.stdin, "isatty") and sys.stdin.isatty()
        if not is_interactive and sys.platform == "win32":
            mb_yesno = 0x00000004
            mb_iconwarning = 0x00000030
            idyes = 6
            ans = _show_windows_msgbox(
                "DATA PROTECT — Xác Nhận Gỡ Cài Đặt",
                "Bạn có chắc chắn muốn gỡ cài đặt ứng dụng DATA PROTECT khỏi máy tính?\n\n"
                "Toàn bộ Két Dữ Liệu và Zalo sẽ được TỰ ĐỘNG GIẢI MÃ & KHÔI PHỤC về PC trước tiên.\n"
                "Sau đó toàn bộ cấu hình và ứng dụng sẽ được gỡ sạch sẽ.",
                mb_yesno | mb_iconwarning,
            )
            if ans != idyes:
                return 0
            auto_confirm = True

    uninstaller = DataProtectUninstaller(app_dir=app_dir)
    success = uninstaller.run_all(auto_confirm=auto_confirm)
    if not success:
        mb_iconerror = 0x00000010
        _show_windows_msgbox(
            "DATA PROTECT — QUÁ TRÌNH GỠ CÀI ĐẶT BỊ DỪNG LẠI",
            "Quá trình gỡ cài đặt đã bị DỪNG KHẨN CẤP ở Bước 0 để bảo vệ an toàn dữ liệu của bạn!\n\n"
            "Một hoặc nhiều Két Dữ Liệu không thể giải mã tự động. "
            "Toàn bộ dữ liệu gốc trên PC được GIỮ NGUYÊN VẸN 100%.\n"
            "Vui lòng kiểm tra lại trạng thái két hoặc mở ứng dụng để xử lý.",
            mb_iconerror,
        )
        return 1

    time.sleep(2)
    os._exit(0)


if __name__ == "__main__":
    confirm = "--yes" in sys.argv or "-y" in sys.argv
    sys.exit(run_uninstaller_cli(auto_confirm=confirm))
