"""Windows Startup & Auto-run Registry Adapter.

Manages automatic startup on Windows login via HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run.
Protects an existing production `C:\\DataProtect\\DataProtect.exe` startup entry from being
accidentally overwritten by development (`python main.py`) or test runs from another drive.
"""

from __future__ import annotations

import logging
import os
import shlex
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
DEFAULT_APP_NAME = "DataProtect"
PRODUCTION_EXE_PATH = Path(r"C:\DataProtect\DataProtect.exe")


def _normalize_win_path(path_value: str | Path) -> str:
    """Normalize a Windows path string for case-insensitive comparison."""
    return os.path.normcase(os.path.normpath(str(path_value).strip()))


def _extract_exe_from_command(command: str | None) -> str:
    """Extract the executable path from a Windows Run command string."""
    raw = (command or "").strip()
    if not raw:
        return ""
    if raw.startswith('"'):
        end_quote = raw.find('"', 1)
        if end_quote > 1:
            return raw[1:end_quote].strip()
    try:
        parts = shlex.split(raw, posix=False)
        return parts[0].strip('"') if parts else ""
    except ValueError:
        return raw.split()[0].strip('"')


class WindowsStartupManager:
    """Manages Windows Startup auto-run registry entry."""

    def __init__(
        self,
        app_name: str = DEFAULT_APP_NAME,
        executable_path: str | Path | None = None,
        production_exe_path: str | Path | None = None,
    ) -> None:
        self.app_name = app_name
        self.custom_executable = str(executable_path) if executable_path else None
        self.production_exe_path = (
            Path(production_exe_path) if production_exe_path else PRODUCTION_EXE_PATH
        )

    def get_launch_command(self) -> str:
        """Construct command line to start application minimized in the system tray."""
        if self.custom_executable:
            return f'"{self.custom_executable}" --minimized'

        # Case 1: Running as PyInstaller/Nuitka standalone executable
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}" --minimized'

        # Case 2: Development mode - check if packaged DataProtect.exe exists
        project_root = Path(__file__).resolve().parent.parent.parent.parent
        dist_exe = project_root / "dist" / "DataProtect" / "DataProtect.exe"
        if dist_exe.is_file():
            return f'"{dist_exe.resolve()}" --minimized'

        # Case 3: Python development fallback using pythonw if available (entry: project_root/main.py)
        python_exe = sys.executable
        pythonw = Path(python_exe).with_name("pythonw.exe")
        exec_bin = str(pythonw) if pythonw.exists() else python_exe
        entry_script = project_root / "main.py"
        return f'"{exec_bin}" "{entry_script.resolve()}" --minimized'

    def _is_running_production_exe(self) -> bool:
        """Return True if the current process (or custom_executable) is the production exe."""
        prod_norm = _normalize_win_path(self.production_exe_path)
        if self.custom_executable:
            return _normalize_win_path(self.custom_executable) == prod_norm
        if getattr(sys, "frozen", False):
            return _normalize_win_path(sys.executable) == prod_norm
        return False

    def get_registered_command(self) -> str | None:
        """Read the raw command currently stored in Windows Startup Registry."""
        if sys.platform != "win32" or os.environ.get("PYTEST_CURRENT_TEST"):
            return None

        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ
            ) as key:
                val, _ = winreg.QueryValueEx(key, self.app_name)
                text = str(val).strip()
                return text or None
        except (FileNotFoundError, OSError):
            return None

    def is_registered(self) -> bool:
        """Check if application has a non-empty entry in Windows Startup Registry."""
        return bool(self.get_registered_command())

    def is_enabled(self) -> bool:
        """Check if application is registered to start on Windows login."""
        return self.is_registered()

    def set_enabled(self, enabled: bool) -> bool:
        """Register or unregister application from Windows Startup."""
        if sys.platform != "win32" or os.environ.get("PYTEST_CURRENT_TEST"):
            return True

        import winreg

        try:
            if enabled:
                cmd = self.get_launch_command()
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_WRITE
                ) as key:
                    winreg.SetValueEx(key, self.app_name, 0, winreg.REG_SZ, cmd)
                logger.info("Windows Startup registered for '%s': %s", self.app_name, cmd)
            else:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_WRITE
                ) as key:
                    try:
                        winreg.DeleteValue(key, self.app_name)
                        logger.info("Windows Startup unregistered for '%s'", self.app_name)
                    except FileNotFoundError:
                        pass
            return True
        except Exception as exc:
            logger.error("Failed modifying Windows Startup registry key: %s", exc)
            return False

    def ensure_registered(
        self,
        force: bool = False,
        allowed: bool | None = None,
    ) -> bool:
        """Safely ensure Windows Startup entry without clobbering production C:\\DataProtect.

        Args:
            force: If True, register/overwrite regardless of existing entry or source path.
            allowed: Optional SQLite setting state (`windows_startup_enabled`).
                If False, respects user preference and skips registration.
                If True and no entry exists yet, registers the entry.
        """
        if allowed is False and not force:
            return False

        current_cmd = self.get_registered_command()
        if current_cmd:
            registered_exe = _extract_exe_from_command(current_cmd)
            points_to_prod = (
                bool(registered_exe)
                and _normalize_win_path(registered_exe)
                == _normalize_win_path(self.production_exe_path)
            )
            prod_exists = self.production_exe_path.is_file()

            # P0 Guard: Never overwrite valid C:\DataProtect\DataProtect.exe from dev or G:\ runs
            if points_to_prod and prod_exists and not force and not self._is_running_production_exe():
                logger.info(
                    "Preserving existing production startup entry '%s'; skipping overwrite.",
                    current_cmd,
                )
                return True

            if force:
                return self.set_enabled(True)

            # Update stale path only when running from the production executable itself
            if self._is_running_production_exe() and current_cmd != self.get_launch_command():
                return self.set_enabled(True)

            return True

        # No entry exists yet: only create one when explicitly forced or permitted by settings
        if force or allowed is True:
            return self.set_enabled(True)

        return False
