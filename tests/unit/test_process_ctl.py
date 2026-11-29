"""Unit tests for Windows Zalo Desktop process controller."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.adapters.system.process_ctl import (
    CREATE_NEW_PROCESS_GROUP,
    DETACHED_PROCESS,
    ZALO_PROCESS_NAMES,
    find_zalo_executable,
    launch_zalo_app,
    list_running_zalo_processes,
    terminate_zalo_processes,
)


@pytest.mark.unit
def test_zalo_process_names_constant():
    """Verify monitored Zalo process tuple matches specification."""
    assert ZALO_PROCESS_NAMES == ("Zalo.exe", "ZaloCall.exe", "ZaloCap.exe")


@pytest.mark.unit
def test_find_zalo_executable_picks_newest_version(tmp_path: Path):
    """Ensure semantic version sorting chooses Zalo-24.10.2 over Zalo-24.2.1."""
    local_app = tmp_path / "LocalAppData"
    zalo_root = local_app / "Programs" / "Zalo"
    old_exe = zalo_root / "Zalo-24.2.1" / "Zalo.exe"
    new_exe = zalo_root / "Zalo-24.10.2" / "Zalo.exe"
    direct_exe = zalo_root / "Zalo.exe"

    old_exe.parent.mkdir(parents=True)
    new_exe.parent.mkdir(parents=True)
    old_exe.write_bytes(b"old")
    new_exe.write_bytes(b"new")
    direct_exe.write_bytes(b"direct")

    found = find_zalo_executable(local_appdata=str(local_app), program_files_dirs=[])
    assert found == str(new_exe)


@pytest.mark.unit
def test_find_zalo_executable_fallbacks_to_direct_and_program_files(tmp_path: Path):
    """Test fallback to direct Programs\\Zalo\\Zalo.exe and Program Files."""
    local_app = tmp_path / "LocalAppData"
    pf_dir = tmp_path / "ProgramFiles"
    pf_exe = pf_dir / "Zalo" / "Zalo.exe"
    pf_exe.parent.mkdir(parents=True)
    pf_exe.write_bytes(b"pf")

    # Found in Program Files when LOCALAPPDATA has nothing
    assert (
        find_zalo_executable(local_appdata=str(local_app), program_files_dirs=[str(pf_dir)])
        == str(pf_exe)
    )

    # Direct LOCALAPPDATA path takes precedence over Program Files
    direct_exe = local_app / "Programs" / "Zalo" / "Zalo.exe"
    direct_exe.parent.mkdir(parents=True)
    direct_exe.write_bytes(b"local")
    assert (
        find_zalo_executable(local_appdata=str(local_app), program_files_dirs=[str(pf_dir)])
        == str(direct_exe)
    )


@pytest.mark.unit
def test_find_zalo_executable_returns_none_when_missing(tmp_path: Path):
    """Return None cleanly when Zalo is not installed anywhere."""
    assert (
        find_zalo_executable(
            local_appdata=str(tmp_path / "EmptyLocal"),
            program_files_dirs=[str(tmp_path / "EmptyPF")],
        )
        is None
    )


@pytest.mark.unit
def test_list_running_zalo_processes_parses_csv():
    """Parse tasklist CSV output and deduplicate matching Zalo processes."""
    csv_output = (
        '"System Idle Process","0","Services","0","8 K"\n'
        '"zalo.exe","1234","Console","1","250,000 K"\n'
        '"Zalo.exe","1235","Console","1","45,000 K"\n'
        '"chrome.exe","4500","Console","1","100,000 K"\n'
        '"ZaloCall.exe","5510","Console","1","80,000 K"\n'
        '"ZaloCap.exe","5511","Console","1","20,000 K"\n'
    )
    mock_runner = MagicMock(
        return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout=csv_output, stderr="")
    )

    procs = list_running_zalo_processes(command_runner=mock_runner)

    mock_runner.assert_called_once_with(["tasklist", "/FO", "CSV", "/NH"])
    assert procs == ["Zalo.exe", "ZaloCall.exe", "ZaloCap.exe"]


@pytest.mark.unit
def test_list_running_zalo_processes_handles_errors():
    """Return empty list when tasklist fails or raises OSError."""
    fail_runner = MagicMock(
        return_value=subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="Denied")
    )
    assert list_running_zalo_processes(command_runner=fail_runner) == []

    err_runner = MagicMock(side_effect=OSError("tasklist missing"))
    assert list_running_zalo_processes(command_runner=err_runner) == []


@pytest.mark.unit
def test_terminate_zalo_processes_noop_when_not_running():
    """Return True immediately without calling taskkill when no Zalo process is active."""
    mock_runner = MagicMock(
        return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    )
    mock_sleep = MagicMock()

    assert terminate_zalo_processes(command_runner=mock_runner, sleeper=mock_sleep) is True
    mock_runner.assert_called_once_with(["tasklist", "/FO", "CSV", "/NH"])
    mock_sleep.assert_not_called()


@pytest.mark.unit
def test_terminate_zalo_processes_gentle_exit():
    """Verify gentle taskkill /IM Zalo.exe avoids force-kill when Zalo exits cleanly."""
    calls: list[list[str]] = []
    tasklist_outputs = [
        '"Zalo.exe","100","Console","1","100 K"\n',  # initial check
        "",  # exited cleanly after first wait!
    ]

    def fake_runner(cmd):
        calls.append(list(cmd))
        if cmd[0] == "tasklist":
            out = tasklist_outputs.pop(0) if tasklist_outputs else ""
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=out, stderr="")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    mock_sleep = MagicMock()
    ok = terminate_zalo_processes(timeout_sec=6.0, command_runner=fake_runner, sleeper=mock_sleep)

    assert ok is True
    assert ["taskkill", "/IM", "Zalo.exe"] in calls
    assert not any("/F" in c for c in calls)


@pytest.mark.unit
def test_terminate_zalo_processes_escalates_to_force_kill():
    """Verify escalation to taskkill /F /IM <name> /T when gentle kill leaves processes alive."""
    calls: list[list[str]] = []
    force_issued = False

    def fake_runner(cmd):
        nonlocal force_issued
        calls.append(list(cmd))
        if cmd[0] == "tasklist":
            if force_issued:
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")
            out = (
                '"Zalo.exe","100","Console","1","100 K"\n'
                '"ZaloCall.exe","101","Console","1","50 K"\n'
            )
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=out, stderr="")
        if "/F" in cmd:
            force_issued = True
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    mock_sleep = MagicMock()
    ok = terminate_zalo_processes(timeout_sec=6.0, command_runner=fake_runner, sleeper=mock_sleep)

    assert ok is True
    assert ["taskkill", "/IM", "Zalo.exe"] in calls
    assert ["taskkill", "/F", "/IM", "Zalo.exe", "/T"] in calls
    assert ["taskkill", "/F", "/IM", "ZaloCall.exe", "/T"] in calls


@pytest.mark.unit
def test_terminate_zalo_processes_timeout_returns_false():
    """Return False when stubborn processes refuse to exit before timeout."""
    def stuck_runner(cmd):
        if cmd[0] == "tasklist":
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout='"ZaloCap.exe","200","Console","1","10 K"\n', stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="Access Denied")

    mock_sleep = MagicMock()
    ok = terminate_zalo_processes(timeout_sec=1.0, command_runner=stuck_runner, sleeper=mock_sleep)
    assert ok is False


@pytest.mark.unit
def test_launch_zalo_app_detached(tmp_path: Path):
    """Test launching Zalo.exe detached with proper Win32 creationflags."""
    exe = tmp_path / "Zalo.exe"
    exe.write_bytes(b"MZ")
    mock_popen = MagicMock()

    ok = launch_zalo_app(exe_path=str(exe), popen_runner=mock_popen)

    assert ok is True
    mock_popen.assert_called_once()
    args, kwargs = mock_popen.call_args
    assert args[0] == [str(exe)]
    assert kwargs["cwd"] == str(tmp_path)
    assert kwargs["creationflags"] == (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
    assert kwargs["close_fds"] is True


@pytest.mark.unit
def test_launch_zalo_app_missing_or_error(tmp_path: Path):
    """Test launch_zalo_app returns False cleanly for nonexistent path or OSError."""
    assert launch_zalo_app(exe_path=str(tmp_path / "missing.exe")) is False

    exe = tmp_path / "Zalo.exe"
    exe.write_bytes(b"MZ")
    failing_popen = MagicMock(side_effect=OSError("Permission denied"))
    assert launch_zalo_app(exe_path=str(exe), popen_runner=failing_popen) is False
