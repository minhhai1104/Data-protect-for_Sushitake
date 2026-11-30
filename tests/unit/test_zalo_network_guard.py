"""Unit and service tests for ZaloNetworkGuard (Windows Endpoint Sync Filter).

Covers:
1. Default toggle OFF -> lock_zalo / lock_job does not block network.
2. Toggle ON -> lock_zalo / PANIC_LOCK triggers block_zalo_network; unlock_zalo
   calls unblock_zalo_network before launching Zalo.
3. Immediate application when toggling ON while Zalo is LOCKED, and immediate
   unblock when toggling OFF.
4. Stealth / silent remote lock (allow_elevation=False / elevate_if_needed=False)
   never invokes UAC elevation and never breaks vault locking.
5. Adapter edge cases: executable discovery, idempotent checks, direct vs elevated fallback.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from src.adapters.system import zalo_network_guard
from src.adapters.system.zalo_network_guard import (
    RULE_NAME,
    block_zalo_network,
    find_all_zalo_executables,
    is_zalo_network_blocked,
    unblock_zalo_network,
)
from src.domain.enums import JobLockStatus
from src.services.multi_vault_service import MultiVaultService


def _create_fake_zalo_install(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Path]:
    """Create isolated fake Zalo launcher and versioned executables under LOCALAPPDATA."""
    local_dir = tmp_path / "local_appdata"
    zalo_root = local_dir / "Programs" / "Zalo"
    v_dir = zalo_root / "Zalo-26.11.20"
    v_dir.mkdir(parents=True, exist_ok=True)

    launcher_exe = zalo_root / "Zalo.exe"
    version_exe = v_dir / "Zalo.exe"
    launcher_exe.write_bytes(b"MZ_FAKE_LAUNCHER")
    version_exe.write_bytes(b"MZ_FAKE_VERSION")

    monkeypatch.setenv("LOCALAPPDATA", str(local_dir))
    monkeypatch.setattr(
        "src.adapters.system.zalo_network_guard.find_zalo_executable",
        lambda: str(version_exe),
    )
    return [launcher_exe.resolve(), version_exe.resolve()]


def test_find_all_zalo_executables_discovers_launcher_and_versioned(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _create_fake_zalo_install(monkeypatch, tmp_path)
    found = find_all_zalo_executables()
    assert found == sorted(expected)
    assert len(found) == 2


def test_block_and_unblock_direct_admin_flow(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When netsh succeeds directly, no UAC batch elevation is triggered."""
    _create_fake_zalo_install(monkeypatch, tmp_path)
    elevated_calls: list[Path] = []

    def _spy_elevated(bat_path: Path, timeout_sec: float = 10.0) -> tuple[bool, str]:  # noqa: ARG001
        elevated_calls.append(bat_path)
        return True, "elevated"

    monkeypatch.setattr(zalo_network_guard, "_run_elevated_bat", _spy_elevated)

    assert is_zalo_network_blocked() is False

    ok, msg = block_zalo_network(elevate_if_needed=True)
    assert ok is True
    assert "thành công" in msg
    assert is_zalo_network_blocked() is True
    assert len(elevated_calls) == 0

    # Idempotent second call when already blocked
    ok2, msg2 = block_zalo_network(elevate_if_needed=True)
    assert ok2 is True
    assert "từ trước" in msg2

    # Unblock restores network
    u_ok, u_msg = unblock_zalo_network(elevate_if_needed=True)
    assert u_ok is True
    assert "thành công" in u_msg
    assert is_zalo_network_blocked() is False
    assert len(elevated_calls) == 0

    # Idempotent unblock when not blocked (0 UAC, returns True immediately)
    u_ok2, u_msg2 = unblock_zalo_network(elevate_if_needed=True)
    assert u_ok2 is True
    assert "bình thường" in u_msg2


def test_block_and_unblock_non_admin_fallback_and_silent_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify non-admin fallback uses _run_elevated_bat only when elevate_if_needed=True."""
    _create_fake_zalo_install(monkeypatch, tmp_path)
    fw_active = [False]
    elevated_calls: list[str] = []

    def _non_admin_netsh(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:  # noqa: ARG001
        joined = " ".join(cmd).lower()
        if "show" in joined:
            return subprocess.CompletedProcess(cmd, 0 if fw_active[0] else 1, stdout="", stderr="")
        # Direct add/delete fails with access denied (returncode=1)
        return subprocess.CompletedProcess(cmd, 1, stdout="Access is denied.", stderr="")

    def _fake_elevated(bat_path: Path, timeout_sec: float = 10.0) -> tuple[bool, str]:  # noqa: ARG001
        content = bat_path.read_text(encoding="utf-8")
        elevated_calls.append(content)
        if f'add rule name="{RULE_NAME}"' in content:
            fw_active[0] = True
        elif f'delete rule name="{RULE_NAME}"' in content:
            fw_active[0] = False
        bat_path.unlink(missing_ok=True)
        return True, "OK"

    monkeypatch.setattr(zalo_network_guard.subprocess, "run", _non_admin_netsh)
    monkeypatch.setattr(zalo_network_guard, "_run_elevated_bat", _fake_elevated)

    # 1. Silent/Stealth mode (elevate_if_needed=False) MUST NOT call _run_elevated_bat
    ok_silent, msg_silent = block_zalo_network(elevate_if_needed=False)
    assert ok_silent is False
    assert "chế độ im lặng" in msg_silent
    assert len(elevated_calls) == 0
    assert is_zalo_network_blocked() is False

    # 2. Interactive mode (elevate_if_needed=True) falls back to single elevated batch script
    ok_elev, _ = block_zalo_network(elevate_if_needed=True)
    assert ok_elev is True
    assert len(elevated_calls) == 1
    assert is_zalo_network_blocked() is True

    # 3. Silent unblock when non-admin does not pop UAC
    u_silent, _ = unblock_zalo_network(elevate_if_needed=False)
    assert u_silent is False
    assert len(elevated_calls) == 1
    assert is_zalo_network_blocked() is True

    # 4. Interactive unblock removes rule via elevated batch
    u_elev, _ = unblock_zalo_network(elevate_if_needed=True)
    assert u_elev is True
    assert len(elevated_calls) == 2
    assert is_zalo_network_blocked() is False


def test_multi_vault_service_zalo_network_guard_lifecycle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify MultiVaultService integration across lock, unlock, toggle, and silent panic lock."""
    zalo_data = Path(os.environ.get("APPDATA", str(tmp_path))) / "ZaloData"
    zalo_data.mkdir(parents=True, exist_ok=True)
    (zalo_data / "chat.db").write_text("secret message data", encoding="utf-8")

    service = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    call_order: list[str] = []

    def _mock_block(elevate_if_needed: bool = True, timeout_sec: float = 10.0) -> tuple[bool, str]:  # noqa: ARG001
        call_order.append(f"block:elevate={elevate_if_needed}")
        return True, "Blocked"

    def _mock_unblock(elevate_if_needed: bool = True, timeout_sec: float = 10.0) -> tuple[bool, str]:  # noqa: ARG001
        call_order.append(f"unblock:elevate={elevate_if_needed}")
        return True, "Unblocked"

    def _mock_launch_zalo() -> bool:
        call_order.append("launch_zalo")
        return True

    monkeypatch.setattr("src.services.multi_vault_service.block_zalo_network", _mock_block)
    monkeypatch.setattr("src.services.multi_vault_service.unblock_zalo_network", _mock_unblock)
    monkeypatch.setattr("src.services.multi_vault_service.launch_zalo_app", _mock_launch_zalo)
    monkeypatch.setattr("src.services.multi_vault_service.terminate_zalo_processes", lambda **_kw: True)

    # 1. Default setting is OFF -> locking Zalo does NOT call block_zalo_network
    assert service.is_zalo_offline_block_when_locked() is False
    ok_lock1, _ = service.lock_zalo()
    assert ok_lock1 is True
    assert not any(c.startswith("block:") for c in call_order)

    # 2. Turning toggle ON while Zalo is already LOCKED (apply_immediately=True) blocks immediately
    ok_set_on, _ = service.set_zalo_offline_block_when_locked(
        True, apply_immediately=True, elevate_if_needed=True
    )
    assert ok_set_on is True
    assert service.is_zalo_offline_block_when_locked() is True
    assert "block:elevate=True" in call_order
    call_order.clear()

    # 3. Unlocking Zalo MUST call unblock_zalo_network BEFORE launch_zalo_app
    ok_unlock, _ = service.unlock_zalo(relaunch_app=True)
    assert ok_unlock is True
    assert call_order == ["unblock:elevate=True", "launch_zalo"]
    call_order.clear()

    # 4. With toggle ON, locking Zalo calls block_zalo_network
    (zalo_data / "chat2.db").write_text("new message", encoding="utf-8")
    ok_lock2, _ = service.lock_zalo()
    assert ok_lock2 is True
    assert "block:elevate=True" in call_order
    call_order.clear()

    # 5. Turning toggle OFF (apply_immediately=True) unblocks immediately
    ok_set_off, _ = service.set_zalo_offline_block_when_locked(
        False, apply_immediately=True, elevate_if_needed=True
    )
    assert ok_set_off is True
    assert service.is_zalo_offline_block_when_locked() is False
    assert call_order == ["unblock:elevate=True"]
    call_order.clear()

    # 6. Silent Panic Lock (allow_elevation=False) with toggle ON passes elevate=False
    service.unlock_zalo(relaunch_app=False)
    call_order.clear()
    (zalo_data / "panic.db").write_text("panic data", encoding="utf-8")
    service.set_zalo_offline_block_when_locked(True, apply_immediately=False)

    with patch("src.adapters.system.nas_session_guard.sever_all_nas_sessions"):
        report = service.panic_emergency_lock_all(sync_to_nas=False, allow_elevation=False)
    assert report.success is True
    assert "block:elevate=False" in call_order
    assert service.inspect_job_status("job_zalo_default").status == JobLockStatus.LOCKED
