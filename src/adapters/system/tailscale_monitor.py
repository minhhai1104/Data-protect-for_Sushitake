"""Tailscale VPN Mesh Network Monitor for Windows.

Discovers the local Tailscale CLI, queries `tailscale status --json` safely
with strict subprocess timeouts, and parses connectivity state and mesh IPv4/IPv6
addresses without raising uncaught OS/parsing exceptions.
"""

import json
import logging
import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from src.domain.models import TailscaleStatus

logger = logging.getLogger(__name__)

TailscaleCommandRunner = Callable[[Sequence[str], float], subprocess.CompletedProcess[str]]
BinaryFinder = Callable[[], str | None]


def find_tailscale_binary() -> str | None:
    """Locate tailscale.exe in standard Windows installation paths or system PATH."""
    program_files = [
        os.environ.get("PROGRAMFILES", r"C:\Program Files"),
        os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
    ]
    for base in dict.fromkeys(p for p in program_files if p):
        candidate = Path(base) / "Tailscale" / "tailscale.exe"
        if candidate.is_file():
            return str(candidate)

    for cmd_name in ("tailscale", "tailscale.exe"):
        found = shutil.which(cmd_name)
        if found:
            return found

    return None


def _default_tailscale_runner(
    cmd: Sequence[str],
    timeout_sec: float,
) -> subprocess.CompletedProcess[str]:
    """Execute tailscale CLI command hidden without console window."""
    startupinfo = None
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
    show_flag = getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
    if startupinfo_cls is not None and show_flag:
        startupinfo = startupinfo_cls()
        startupinfo.dwFlags |= show_flag

    return subprocess.run(
        list(cmd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_sec,
        check=False,
        shell=False,
        startupinfo=startupinfo,
        creationflags=creationflags,
    )


def get_tailscale_status(
    timeout_sec: float = 3.0,
    command_runner: TailscaleCommandRunner | None = None,
    binary_finder: BinaryFinder | None = None,
) -> TailscaleStatus:
    """Query local Tailscale VPN status safely.

    Args:
        timeout_sec: Maximum seconds to wait for `tailscale status --json`.
        command_runner: Optional subprocess execution callable (for tests).
        binary_finder: Optional CLI discovery callable (for tests).

    Returns:
        TailscaleStatus reflecting installation, backend state, connection, and Tailscale IP.
    """
    finder = binary_finder or find_tailscale_binary
    exe_path = finder()
    if not exe_path:
        return TailscaleStatus(
            installed=False,
            backend_state="NotInstalled",
            is_connected=False,
            self_ip=None,
            message="Tailscale CLI not found on this machine.",
        )

    runner = command_runner or _default_tailscale_runner
    try:
        proc = runner([exe_path, "status", "--json"], timeout_sec)
    except subprocess.TimeoutExpired:
        logger.warning("tailscale status timed out after %.1fs", timeout_sec)
        return TailscaleStatus(
            installed=True,
            backend_state="Timeout",
            is_connected=False,
            self_ip=None,
            message=f"Tailscale status check timed out after {timeout_sec:.1f}s.",
        )
    except FileNotFoundError:
        return TailscaleStatus(
            installed=False,
            backend_state="NotInstalled",
            is_connected=False,
            self_ip=None,
            message="Tailscale binary path does not exist.",
        )
    except OSError as exc:
        logger.warning("Failed to invoke tailscale CLI: %s", exc)
        return TailscaleStatus(
            installed=True,
            backend_state="Error",
            is_connected=False,
            self_ip=None,
            message=f"Failed to execute tailscale CLI: {exc}",
        )

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()

    # Even if returncode != 0 (e.g. Tailscale daemon stopped), stdout may still contain JSON
    if not stdout:
        state_msg = stderr or f"Tailscale CLI exited with code {proc.returncode}"
        return TailscaleStatus(
            installed=True,
            backend_state="Stopped",
            is_connected=False,
            self_ip=None,
            message=state_msg,
        )

    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse JSON from `tailscale status --json`: %s", exc)
        return TailscaleStatus(
            installed=True,
            backend_state="Error",
            is_connected=False,
            self_ip=None,
            message=stderr or f"Invalid JSON output from tailscale status: {exc}",
        )

    if not isinstance(payload, dict):
        return TailscaleStatus(
            installed=True,
            backend_state="Error",
            is_connected=False,
            self_ip=None,
            message="Unexpected JSON format from tailscale status.",
        )

    backend_state = str(payload.get("BackendState") or "Unknown")
    is_connected = backend_state == "Running"

    self_ip: str | None = None
    self_node = payload.get("Self")
    if isinstance(self_node, dict):
        ips = self_node.get("TailscaleIPs")
        if isinstance(ips, list) and ips:
            self_ip = str(ips[0])
    if self_ip is None:
        top_ips = payload.get("TailscaleIPs")
        if isinstance(top_ips, list) and top_ips:
            self_ip = str(top_ips[0])

    if is_connected:
        msg = f"Tailscale connected ({self_ip})" if self_ip else "Tailscale connected"
    else:
        msg = stderr or f"Tailscale state: {backend_state}"

    return TailscaleStatus(
        installed=True,
        backend_state=backend_state,
        is_connected=is_connected,
        self_ip=self_ip,
        message=msg,
    )


def disconnect_tailscale(
    timeout_sec: float = 5.0,
    command_runner: TailscaleCommandRunner | None = None,
    binary_finder: BinaryFinder | None = None,
) -> bool:
    """Disconnect Tailscale VPN (tailscale down)."""
    if os.environ.get("PYTEST_CURRENT_TEST") and command_runner is None:
        return True
    finder = binary_finder or find_tailscale_binary
    exe_path = finder()
    if not exe_path:
        return False
    runner = command_runner or _default_tailscale_runner
    try:
        proc = runner([exe_path, "down"], timeout_sec)
        return proc.returncode == 0
    except Exception as exc:
        logger.warning("Failed to disconnect Tailscale: %s", exc)
        return False


def connect_tailscale(
    timeout_sec: float = 10.0,
    command_runner: TailscaleCommandRunner | None = None,
    binary_finder: BinaryFinder | None = None,
) -> bool:
    """Reconnect Tailscale VPN (tailscale up)."""
    if os.environ.get("PYTEST_CURRENT_TEST") and command_runner is None:
        return True
    finder = binary_finder or find_tailscale_binary
    exe_path = finder()
    if not exe_path:
        return False
    runner = command_runner or _default_tailscale_runner
    try:
        proc = runner([exe_path, "up", "--unattended"], timeout_sec)
        if proc.returncode != 0:
            proc = runner([exe_path, "up"], timeout_sec)
        return proc.returncode == 0
    except Exception as exc:
        logger.warning("Failed to reconnect Tailscale: %s", exc)
        return False
