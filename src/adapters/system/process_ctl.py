"""Windows Process Controller for Zalo Desktop lifecycle management.

Provides safe discovery, inspection, graceful-to-forced termination (allowing
SQLite WAL checkpoint flush before force-kill), and detached relaunch of Zalo
Desktop processes without any GUI dependencies.
"""

import csv
import io
import logging
import os
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ZALO_PROCESS_NAMES: tuple[str, ...] = ("Zalo.exe", "ZaloCall.exe", "ZaloCap.exe")
_ZALO_PROCESS_LOOKUP: dict[str, str] = {name.lower(): name for name in ZALO_PROCESS_NAMES}

DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)

CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]
Sleeper = Callable[[float], None]
PopenRunner = Callable[..., Any]


def _default_command_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run an OS command without spawning a visible console window on Windows."""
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
        check=False,
        shell=False,
        startupinfo=startupinfo,
        creationflags=creationflags,
    )


def _version_sort_key(exe_path: Path) -> tuple[tuple[int, ...], float]:
    """Build a sort key prioritizing semantic version digits in parent folder, then mtime."""
    parent_name = exe_path.parent.name
    version_nums = tuple(int(part) for part in re.findall(r"\d+", parent_name))
    try:
        mtime = exe_path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return (version_nums, mtime)


def find_zalo_executable(
    local_appdata: str | None = None,
    program_files_dirs: Sequence[str] | None = None,
) -> str | None:
    """Locate the newest installed Zalo.exe on Windows.

    Search order:
    1. %LOCALAPPDATA%\\Programs\\Zalo\\Zalo-*\\Zalo.exe (newest version first)
    2. %LOCALAPPDATA%\\Programs\\Zalo\\Zalo.exe
    3. Program Files directories (Zalo\\Zalo-*\\Zalo.exe or Zalo\\Zalo.exe)

    Args:
        local_appdata: Optional override for LOCALAPPDATA path (for testing).
        program_files_dirs: Optional override list of Program Files directories.

    Returns:
        Absolute path string to Zalo.exe if found, otherwise None.
    """
    resolved_local_appdata = (
        local_appdata if local_appdata is not None else os.environ.get("LOCALAPPDATA", "")
    )

    candidate_roots: list[Path] = []
    if resolved_local_appdata:
        candidate_roots.append(Path(resolved_local_appdata) / "Programs" / "Zalo")

    if program_files_dirs is not None:
        pf_list = [p for p in program_files_dirs if p]
    else:
        pf_candidates = [
            os.environ.get("PROGRAMFILES", ""),
            os.environ.get("PROGRAMFILES(X86)", ""),
            r"C:\Program Files",
            r"C:\Program Files (x86)",
        ]
        # Deduplicate while preserving search order
        pf_list = list(dict.fromkeys(p for p in pf_candidates if p))

    for pf in pf_list:
        candidate_roots.append(Path(pf) / "Zalo")

    for root in candidate_roots:
        if not root.exists():
            continue

        # 1. Check versioned subdirectories: Zalo-*\Zalo.exe
        versioned_exes: list[Path] = []
        try:
            for child in root.iterdir():
                if child.is_dir() and child.name.lower().startswith("zalo-"):
                    exe = child / "Zalo.exe"
                    if exe.is_file():
                        versioned_exes.append(exe)
        except OSError as exc:
            logger.debug("Error scanning Zalo directory '%s': %s", root, exc)

        if versioned_exes:
            versioned_exes.sort(key=_version_sort_key, reverse=True)
            return str(versioned_exes[0])

        # 2. Check direct executable under root
        direct_exe = root / "Zalo.exe"
        if direct_exe.is_file():
            return str(direct_exe)

    return None


def list_running_zalo_processes(
    command_runner: CommandRunner | None = None,
) -> list[str]:
    """List currently active Zalo processes via Windows tasklist CSV output.

    Args:
        command_runner: Optional callable running CLI commands (injectable for tests).

    Returns:
        Deduplicated list of active matching process names (e.g. ['Zalo.exe']).
    """
    runner = command_runner or _default_command_runner
    try:
        res = runner(["tasklist", "/FO", "CSV", "/NH"])
    except OSError as exc:
        logger.warning("Failed to execute tasklist: %s", exc)
        return []

    if res.returncode != 0:
        logger.warning("tasklist exited with code %d: %s", res.returncode, res.stderr.strip())
        return []

    stdout = res.stdout or ""
    if not stdout.strip():
        return []

    found: list[str] = []
    seen_lower: set[str] = set()
    reader = csv.reader(io.StringIO(stdout))
    for row in reader:
        if not row:
            continue
        proc_name = row[0].strip()
        proc_lower = proc_name.lower()
        canonical = _ZALO_PROCESS_LOOKUP.get(proc_lower)
        if canonical and proc_lower not in seen_lower:
            seen_lower.add(proc_lower)
            found.append(canonical)

    return found


def terminate_zalo_processes(
    timeout_sec: float = 6.0,
    command_runner: CommandRunner | None = None,
    sleeper: Sleeper | None = None,
) -> bool:
    """Safely terminate all running Zalo processes.

    Sequence:
    1. If Zalo.exe is running, send gentle `taskkill /IM Zalo.exe` (without /F)
       and wait up to 2.0 seconds so SQLite WAL checkpoints flush cleanly.
    2. For any remaining processes in ZALO_PROCESS_NAMES, issue `taskkill /F /IM <name> /T`.
    3. Poll until all Zalo processes have exited or timeout_sec expires.

    Args:
        timeout_sec: Maximum total waiting budget in seconds.
        command_runner: Optional subprocess runner for testing.
        sleeper: Optional sleep callable for testing.

    Returns:
        True if no Zalo processes remain running, False otherwise.
    """
    runner = command_runner or _default_command_runner
    sleep_fn = sleeper or time.sleep
    effective_timeout = max(0.5, timeout_sec)
    deadline = time.monotonic() + effective_timeout
    total_elapsed = 0.0

    running = list_running_zalo_processes(command_runner=runner)
    if not running:
        return True

    # Step 1: Gentle termination for main Zalo.exe to allow SQLite WAL flush
    if any(p.lower() == "zalo.exe" for p in running):
        logger.info("Sending gentle termination signal to Zalo.exe for WAL flush...")
        try:
            runner(["taskkill", "/IM", "Zalo.exe"])
        except OSError as exc:
            logger.warning("Gentle taskkill failed: %s", exc)

        grace_limit = min(2.0, effective_timeout)
        grace_elapsed = 0.0
        step = 0.5
        while True:
            sleep_fn(step)
            grace_elapsed += step
            total_elapsed += step
            running = list_running_zalo_processes(command_runner=runner)
            if not running:
                logger.info("All Zalo processes exited cleanly.")
                return True
            if grace_elapsed >= grace_limit or time.monotonic() >= deadline:
                break

    # Step 2: Force kill any stubborn/background Zalo processes and child trees
    for proc_name in running:
        logger.info("Force-terminating remaining Zalo process tree: %s", proc_name)
        try:
            runner(["taskkill", "/F", "/IM", proc_name, "/T"])
        except OSError as exc:
            logger.warning("Force taskkill failed for %s: %s", proc_name, exc)

    # Step 3: Confirmation polling until timeout
    poll_step = 0.25
    while True:
        running = list_running_zalo_processes(command_runner=runner)
        if not running:
            logger.info("Confirmed all Zalo processes terminated.")
            return True
        if total_elapsed >= effective_timeout or time.monotonic() >= deadline:
            logger.error("Timed out waiting for Zalo processes to terminate: %s", running)
            return False
        sleep_fn(poll_step)
        total_elapsed += poll_step


def launch_zalo_app(
    exe_path: str | None = None,
    popen_runner: PopenRunner | None = None,
) -> bool:
    """Launch Zalo Desktop detached from the backup application process tree.

    Args:
        exe_path: Explicit path to Zalo.exe. Auto-discovered when None.
        popen_runner: Optional Popen callable override for unit testing.

    Returns:
        True if Zalo process was spawned successfully, False otherwise.
    """
    target_path = exe_path or find_zalo_executable()
    if not target_path:
        logger.error("Cannot launch Zalo: Zalo.exe executable could not be found.")
        return False

    exe_file = Path(target_path)
    if not exe_file.is_file():
        logger.error("Cannot launch Zalo: path does not exist or is not a file: %s", target_path)
        return False

    spawn_fn = popen_runner or subprocess.Popen
    creation_flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP

    try:
        spawn_fn(
            [str(exe_file)],
            cwd=str(exe_file.parent),
            creationflags=creation_flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        logger.info("Zalo Desktop launched in detached mode: %s", exe_file)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        logger.error("Failed to launch Zalo Desktop '%s': %s", exe_file, exc)
        return False


def is_zalo_running(
    command_runner: CommandRunner | None = None,
) -> bool:
    """Return True if any Zalo or related child process is currently active."""
    return bool(list_running_zalo_processes(command_runner=command_runner))

