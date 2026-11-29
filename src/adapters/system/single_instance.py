"""Single instance application guard for DATA PROTECT.

Ensures strictly one instance of the application runs at any time on Windows.
If another instance attempts to launch:
1. Authenticates with the running instance via loopback IPC (`SHOW <token>`)
   to restore and bring its window to front.
2. Never blindly runs `taskkill`: if an existing PID is alive (`STILL_ACTIVE`)
   but temporarily busy (e.g. encrypting a large vault), the secondary launch
   exits cleanly without terminating the primary instance.
"""

from __future__ import annotations

import contextlib
import hmac
import json
import logging
import os
import secrets
import socket
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from src.adapters.system.app_logging import get_default_app_data_dir

logger = logging.getLogger(__name__)

MUTEX_NAME = "Local\\DataProtect_SingleInstance_App_Mutex_2026"
ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED = 5
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259


def _is_pid_alive(pid: int) -> bool:
    """Check whether a process ID is currently alive without killing it."""
    if pid <= 0:
        return False

    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            last_err = kernel32.GetLastError()
            return bool(last_err == ERROR_ACCESS_DENIED)

        try:
            exit_code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            if not ok:
                return False
            return int(exit_code.value) == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


class SingleInstanceGuard:
    """Manages cross-process single instance mutex and authenticated IPC notification."""

    def __init__(
        self,
        lock_dir: Path | None = None,
        on_show_requested: Callable[[], None] | None = None,
        mutex_name: str | None = None,
        ignore_pytest_env: bool = False,
    ) -> None:
        self.lock_dir = lock_dir or get_default_app_data_dir()
        self.lock_file = self.lock_dir / "app_instance.lock"
        self.on_show_requested = on_show_requested
        self.mutex_name = mutex_name or MUTEX_NAME
        self.ignore_pytest_env = ignore_pytest_env

        self._mutex_handle: int | None = None
        self._server_socket: socket.socket | None = None
        self._server_thread: threading.Thread | None = None
        self._ipc_token: str = ""
        self._is_running = False

    def acquire(self) -> bool:
        """Attempt to acquire single instance lock.

        Returns:
            True if this is the primary instance and execution can proceed.
            False if an active primary instance already exists (caller should exit).
        """
        if os.environ.get("PYTEST_CURRENT_TEST") and not self.ignore_pytest_env:
            return True

        self.lock_dir.mkdir(parents=True, exist_ok=True)
        is_already_running = False

        # Step 1: Windows Named Mutex Check
        if sys.platform == "win32":
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.CreateMutexW(None, False, self.mutex_name)
            last_err = kernel32.GetLastError()
            if last_err == ERROR_ALREADY_EXISTS:
                is_already_running = True
                kernel32.CloseHandle(handle)
            else:
                self._mutex_handle = handle
        else:
            if self.lock_file.exists():
                is_already_running = True

        # Step 2: Handle existing instance via authenticated IPC or liveness check
        if is_already_running:
            notified = self._notify_existing_instance()
            if notified:
                return False

            pid = self._read_lock_pid()
            if pid > 0 and _is_pid_alive(pid):
                logger.warning(
                    "Primary instance PID %d is still alive (IPC busy/timeout); "
                    "aborting secondary launch without terminating primary.",
                    pid,
                )
                return False

            # Primary PID is confirmed dead: clean up stale lockfile only
            logger.info("Stale lockfile detected (dead PID %d). Cleaning up and taking over.", pid)
            with contextlib.suppress(Exception):
                if self.lock_file.exists():
                    self.lock_file.unlink()

            if sys.platform == "win32":
                import ctypes

                kernel32 = ctypes.windll.kernel32
                self._mutex_handle = kernel32.CreateMutexW(None, False, self.mutex_name)

        # Step 3: We are the primary instance. Start authenticated IPC listener
        self._start_ipc_server()
        return True

    def _read_lock_metadata(self) -> dict[str, object]:
        if not self.lock_file.exists():
            return {}
        try:
            with open(self.lock_file, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _read_lock_pid(self) -> int:
        data = self._read_lock_metadata()
        raw_pid = data.get("pid", 0)
        try:
            return int(raw_pid) if isinstance(raw_pid, (int, str)) else 0
        except (ValueError, TypeError):
            return 0

    def _notify_existing_instance(self) -> bool:
        """Send authenticated `SHOW <token>` command to existing primary instance.

        Returns:
            True ONLY if the existing instance responded with `OK`.
            False if connection failed, timed out, or IPC rejected/errored.
        """
        data = self._read_lock_metadata()
        if not data:
            return False

        try:
            raw_port = data.get("port", 0)
            port = int(raw_port) if isinstance(raw_port, (int, str)) else 0
            token = str(data.get("token", "")).strip()
            if port <= 0 or not token:
                return False

            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
                client.settimeout(2.0)
                client.connect(("127.0.0.1", port))
                client.sendall(f"SHOW {token}\n".encode())
                resp = client.recv(128)
                if b"OK" in resp:
                    logger.info(
                        "Notified existing instance on port %d to bring window to front.",
                        port,
                    )
                    return True
                logger.warning("Existing instance on port %d rejected IPC request.", port)
                return False
        except Exception as exc:
            logger.warning("Failed to notify existing instance via IPC: %s", exc)
            return False

    def _start_ipc_server(self) -> None:
        """Start local TCP loopback listener with per-run secret IPC token."""
        try:
            self._ipc_token = secrets.token_hex(16)
            self._server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._server_socket.bind(("127.0.0.1", 0))
            self._server_socket.listen(2)
            port = self._server_socket.getsockname()[1]

            tmp_lock = self.lock_file.with_suffix(".tmp")
            with open(tmp_lock, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "pid": os.getpid(),
                        "port": port,
                        "token": self._ipc_token,
                    },
                    f,
                )
            os.replace(tmp_lock, self.lock_file)

            self._is_running = True
            self._server_thread = threading.Thread(target=self._ipc_listener_loop, daemon=True)
            self._server_thread.start()
            logger.info(
                "Single instance IPC listener started on port %d (PID %d).",
                port,
                os.getpid(),
            )
        except Exception as exc:
            logger.warning("Could not start single instance IPC server: %s", exc)

    def _ipc_listener_loop(self) -> None:
        while self._is_running and self._server_socket:
            try:
                conn, _ = self._server_socket.accept()
                with conn:
                    conn.settimeout(2.0)
                    raw_msg = conn.recv(1024)
                    text = raw_msg.decode("utf-8", errors="ignore").strip()
                    parts = text.split(None, 1)
                    if (
                        len(parts) == 2
                        and parts[0] == "SHOW"
                        and self._ipc_token
                        and hmac.compare_digest(parts[1], self._ipc_token)
                    ):
                        logger.info("Received authenticated SHOW request from secondary instance.")
                        conn.sendall(b"OK\n")
                        if self.on_show_requested:
                            self.on_show_requested()
                    else:
                        logger.warning("Rejected unauthenticated or malformed IPC command.")
                        conn.sendall(b"ERR\n")
            except OSError:
                break
            except Exception as exc:
                logger.warning("IPC listener error: %s", exc)

    def release(self) -> None:
        """Clean up IPC socket, lockfile, and mutex handle on application exit."""
        self._is_running = False
        if self._server_socket:
            with contextlib.suppress(Exception):
                self._server_socket.close()
            self._server_socket = None

        with contextlib.suppress(Exception):
            if self.lock_file.exists():
                self.lock_file.unlink()

        if self._mutex_handle and sys.platform == "win32":
            import ctypes

            with contextlib.suppress(Exception):
                ctypes.windll.kernel32.CloseHandle(self._mutex_handle)
            self._mutex_handle = None
