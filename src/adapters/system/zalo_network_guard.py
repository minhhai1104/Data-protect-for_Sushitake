"""Zalo Network Guard Adapter for DATA PROTECT.

Manages zero-tampering network containment for Zalo PC while in LOCKED privacy mode.
Utilizes Windows Filtering Platform (Windows Firewall) outbound block rules to
prevent Zalo from loading QR codes or auto-pulling 'My Documents' / Cloud data,
without modifying Electron app.asar or altering Zalo.exe Authenticode signatures.
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .process_ctl import find_zalo_executable

logger = logging.getLogger(__name__)

RULE_NAME = "Windows Endpoint Sync Filter"


def find_all_zalo_executables() -> list[Path]:
    """Find all Zalo.exe executable paths across launcher and versioned directories.

    Returns:
        Sorted list of existing Zalo.exe absolute Paths.
    """
    found: set[Path] = set()

    single_exe = find_zalo_executable()
    if single_exe:
        p = Path(single_exe).resolve()
        if p.is_file():
            found.add(p)

    local_app_data = os.getenv("LOCALAPPDATA", "")
    if local_app_data:
        zalo_base = Path(local_app_data) / "Programs" / "Zalo"
        if zalo_base.is_dir():
            launcher = (zalo_base / "Zalo.exe").resolve()
            if launcher.is_file():
                found.add(launcher)
            for child in zalo_base.iterdir():
                if child.is_dir() and child.name.startswith("Zalo-"):
                    v_exe = (child / "Zalo.exe").resolve()
                    if v_exe.is_file():
                        found.add(v_exe)

    return sorted(found)


def is_zalo_network_blocked() -> bool:
    """Check if the Windows Endpoint Sync Filter firewall rule is currently active.

    Returns:
        True if the outbound block rule exists in Windows Firewall, False otherwise.
    """
    if sys.platform != "win32":
        return False

    try:
        res = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE_NAME}"],
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            check=False,
        )
        return res.returncode == 0
    except Exception as err:
        logger.warning("Error querying Zalo firewall status: %s", err)
        return False


def _run_elevated_bat(bat_path: Path, timeout_sec: float = 10.0) -> tuple[bool, str]:
    """Execute a batch script with elevated privileges (UAC prompt).

    Args:
        bat_path: Path to batch script.
        timeout_sec: Timeout waiting for script completion.

    Returns:
        tuple[success, message]
    """
    if sys.platform != "win32":
        return False, "Chỉ hỗ trợ trên Windows."

    try:
        import ctypes
        from ctypes import wintypes

        class SHELLEXECUTEINFOW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("fMask", wintypes.ULONG),
                ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR),
                ("lpFile", wintypes.LPCWSTR),
                ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR),
                ("nShow", ctypes.c_int),
                ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", wintypes.LPVOID),
                ("lpClass", wintypes.LPCWSTR),
                ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD),
                ("hIconOrMonitor", wintypes.HANDLE),
                ("hProcess", wintypes.HANDLE),
            ]

        see_mask_nocloseprocess = 0x00000040
        sw_hide = 0

        info = SHELLEXECUTEINFOW()
        info.cbSize = ctypes.sizeof(SHELLEXECUTEINFOW)
        info.fMask = see_mask_nocloseprocess
        info.hwnd = None
        info.lpVerb = "runas"
        info.lpFile = "cmd.exe"
        info.lpParameters = f'/c "{bat_path.resolve()}"'
        info.lpDirectory = str(bat_path.parent.resolve())
        info.nShow = sw_hide

        shell32 = ctypes.windll.shell32
        ret = shell32.ShellExecuteExW(ctypes.byref(info))
        if not ret:
            err = ctypes.GetLastError()
            if err == 1223:  # ERROR_CANCELLED
                return False, "Người dùng đã từ chối yêu cầu cấp quyền UAC."
            return False, f"Lỗi gọi ShellExecuteExW (Mã lỗi: {err})."

        h_process = info.hProcess
        if h_process:
            kernel32 = ctypes.windll.kernel32
            kernel32.WaitForSingleObject(h_process, int(timeout_sec * 1000))
            kernel32.CloseHandle(h_process)

        return True, "Thực thi kịch bản nâng quyền thành công."
    except Exception as err:
        logger.error("Exception during elevated batch execution: %s", err)
        return False, f"Lỗi khởi chạy tiến trình nâng quyền: {err}"


def block_zalo_network(
    elevate_if_needed: bool = True,
    timeout_sec: float = 10.0,
) -> tuple[bool, str]:
    """Block all outbound network connections for Zalo.exe via Windows Firewall.

    Args:
        elevate_if_needed: If True and non-admin, prompts for UAC once to apply rule.
                           If False, fails gracefully without popping UAC (stealth/silent mode).
        timeout_sec: Maximum wait time for rule application.

    Returns:
        tuple[success, message]
    """
    if sys.platform != "win32":
        return False, "Chặn mạng tường lửa chỉ hỗ trợ trên hệ điều hành Windows."

    if is_zalo_network_blocked():
        return True, "Mạng Zalo đã ở trạng thái chặn từ trước."

    executables = find_all_zalo_executables()
    if not executables:
        return False, "Không tìm thấy tệp thực thi Zalo.exe nào trên hệ thống."

    # 1. Try non-elevated direct execution first (succeeds if running as Administrator)
    direct_ok = True
    for exe in executables:
        cmd = [
            "netsh",
            "advfirewall",
            "firewall",
            "add",
            "rule",
            f"name={RULE_NAME}",
            "dir=out",
            "action=block",
            f"program={exe}",
            "enable=yes",
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                check=False,
            )
            if res.returncode != 0:
                direct_ok = False
                break
        except Exception:
            direct_ok = False
            break

    if direct_ok and is_zalo_network_blocked():
        logger.info("Directly applied Zalo network block rule via Windows Firewall.")
        return True, "Đã chặn mạng Zalo thành công."

    # 2. If direct execution failed due to permissions
    if not elevate_if_needed:
        logger.warning("Cannot block Zalo network: requires elevation and elevate_if_needed=False.")
        return False, "Không thể chặn mạng Zalo (yêu cầu quyền Administrator nhưng đang ở chế độ im lặng)."

    # 3. Fallback to elevated script via ShellExecuteExW
    bat_path = Path(tempfile.gettempdir()) / f"dp_fw_block_{os.getpid()}.bat"
    lines = ["@echo off", "chcp 65001 >nul"]
    for exe in executables:
        lines.append(
            f'netsh advfirewall firewall add rule name="{RULE_NAME}" dir=out action=block program="{exe}" enable=yes >nul 2>&1'
        )
    lines.append('(goto) 2>nul & del "%~f0"')
    lines.append("")

    try:
        bat_path.write_bytes("\r\n".join(lines).encode("utf-8"))
    except OSError as err:
        return False, f"Không thể tạo tập lệnh tạm để nâng quyền: {err}"

    ok, msg = _run_elevated_bat(bat_path, timeout_sec=timeout_sec)
    if not ok:
        with contextlib.suppress(OSError):
            bat_path.unlink(missing_ok=True)
        return False, msg

    if is_zalo_network_blocked():
        logger.info("Successfully applied Zalo network block rule with elevation.")
        return True, "Đã chặn mạng Zalo thành công."

    return False, "Đã chạy nâng quyền nhưng quy tắc tường lửa chưa được áp dụng."


def unblock_zalo_network(
    elevate_if_needed: bool = True,
    timeout_sec: float = 10.0,
) -> tuple[bool, str]:
    """Remove Windows Endpoint Sync Filter rule, restoring full network access for Zalo.

    Args:
        elevate_if_needed: If True and non-admin, prompts for UAC once to remove rule.
                           If False, attempts unblock without popping UAC.
        timeout_sec: Maximum wait time for rule deletion.

    Returns:
        tuple[success, message]
    """
    if sys.platform != "win32":
        return True, "Không phải Windows, bỏ qua gỡ tường lửa."

    if not is_zalo_network_blocked():
        return True, "Mạng Zalo đang mở bình thường (không có quy tắc chặn)."

    # 1. Try direct execution
    cmd = ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={RULE_NAME}"]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            check=False,
        )
        if res.returncode == 0 or not is_zalo_network_blocked():
            logger.info("Directly removed Zalo network block rule via Windows Firewall.")
            return True, "Đã khôi phục mạng Zalo thành công."
    except Exception as err:
        logger.debug("Direct firewall delete failed: %s", err)

    if not elevate_if_needed:
        return False, "Không thể gỡ chặn mạng Zalo (yêu cầu quyền Administrator nhưng đang ở chế độ im lặng)."

    # 2. Fallback to elevated script
    bat_path = Path(tempfile.gettempdir()) / f"dp_fw_unblock_{os.getpid()}.bat"
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        f'netsh advfirewall firewall delete rule name="{RULE_NAME}" >nul 2>&1',
        '(goto) 2>nul & del "%~f0"',
        "",
    ]
    try:
        bat_path.write_bytes("\r\n".join(lines).encode("utf-8"))
    except OSError as err:
        return False, f"Không thể tạo tập lệnh tạm để nâng quyền: {err}"

    ok, msg = _run_elevated_bat(bat_path, timeout_sec=timeout_sec)
    if not ok:
        with contextlib.suppress(OSError):
            bat_path.unlink(missing_ok=True)
        return False, msg

    if not is_zalo_network_blocked():
        logger.info("Successfully removed Zalo network block rule with elevation.")
        return True, "Đã khôi phục mạng Zalo thành công."

    return False, "Đã chạy nâng quyền nhưng quy tắc tường lửa vẫn còn tồn tại."
