"""Unit tests for system adapters: Wake-on-LAN, Windows power control, and notifications."""

import socket
import subprocess
from datetime import UTC
from unittest.mock import MagicMock

import pytest

from src.adapters.system.notifier import SystemNotifier
from src.adapters.system.power_ctl import WindowsPowerController
from src.adapters.system.single_instance import SingleInstanceGuard
from src.adapters.system.wol import (
    create_magic_packet,
    normalize_mac_address,
    send_wake_on_lan,
)
from src.domain.enums import PostBackupAction
from src.domain.models import BackupJob, JobRunSummary, NotificationConfig, PostActionConfig
from src.domain.protocols import CredentialStore

# ============================================================================
# 1. Wake-on-LAN (WoL) Tests
# ============================================================================

@pytest.mark.unit
def test_normalize_mac_address_valid_formats():
    """Test normalizing various valid MAC address formats."""
    expected = bytes.fromhex("001132AABBCC")

    # Colon-delimited
    assert normalize_mac_address("00:11:32:AA:BB:CC") == expected
    assert normalize_mac_address("00:11:32:aa:bb:cc") == expected

    # Hyphen-delimited
    assert normalize_mac_address("00-11-32-AA-BB-CC") == expected

    # Dot-delimited
    assert normalize_mac_address("0011.32aa.bbcc") == expected

    # Plain 12-char hex
    assert normalize_mac_address("001132AABBCC") == expected


@pytest.mark.unit
def test_normalize_mac_address_invalid_formats():
    """Test rejection of malformed MAC addresses."""
    with pytest.raises(ValueError, match="expected non-empty string"):
        normalize_mac_address("")

    with pytest.raises(ValueError, match="expected 12 hexadecimal characters"):
        normalize_mac_address("00:11:22")

    with pytest.raises(ValueError, match="non-hexadecimal"):
        normalize_mac_address("00:11:32:GG:HH:II")


@pytest.mark.unit
def test_create_magic_packet_structure():
    """Test that magic packet is 102 bytes with 6 0xFF bytes followed by 16 MAC repetitions."""
    mac = "00:11:32:1A:2B:3C"
    packet = create_magic_packet(mac)

    assert len(packet) == 102
    assert packet[:6] == b"\xff\xff\xff\xff\xff\xff"

    mac_bytes = bytes.fromhex("0011321A2B3C")
    for i in range(16):
        start = 6 + i * 6
        end = start + 6
        assert packet[start:end] == mac_bytes


@pytest.mark.unit
def test_send_wake_on_lan_with_custom_socket():
    """Test sending WoL via injected custom socket."""
    mock_sock = MagicMock(spec=socket.socket)
    mac = "00:11:32:44:55:66"

    result = send_wake_on_lan(mac, broadcast_ip="192.168.1.255", port=9, custom_socket=mock_sock)

    assert result is True
    mock_sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    mock_sock.sendto.assert_called_once()
    sent_packet, addr = mock_sock.sendto.call_args[0]
    assert len(sent_packet) == 102
    assert addr == ("192.168.1.255", 9)


@pytest.mark.unit
def test_send_wake_on_lan_socket_os_error():
    """Test graceful handling when socket fails with OSError."""
    mock_sock = MagicMock(spec=socket.socket)
    mock_sock.sendto.side_effect = OSError("Network unreachable")

    result = send_wake_on_lan("00:11:32:44:55:66", custom_socket=mock_sock)
    assert result is False


# ============================================================================
# 2. Windows Power Controller Tests
# ============================================================================

@pytest.mark.unit
def test_power_controller_action_none():
    """Test PostBackupAction.NONE does nothing and returns True."""
    mock_runner = MagicMock()
    ctl = WindowsPowerController(command_runner=mock_runner)

    assert ctl.execute_action(PostBackupAction.NONE) is True
    mock_runner.assert_not_called()


@pytest.mark.unit
def test_power_controller_shutdown():
    """Test PostBackupAction.SHUTDOWN executes shutdown.exe with correct flags."""
    mock_runner = MagicMock(return_value=subprocess.CompletedProcess(args=[], returncode=0))
    ctl = WindowsPowerController(command_runner=mock_runner)

    assert ctl.execute_action(PostBackupAction.SHUTDOWN, timeout_seconds=0) is True
    mock_runner.assert_called_once_with(["shutdown.exe", "/s", "/t", "0"])


@pytest.mark.unit
def test_power_controller_shutdown_with_timeout():
    """Test shutdown with non-zero timeout."""
    mock_runner = MagicMock(return_value=subprocess.CompletedProcess(args=[], returncode=0))
    ctl = WindowsPowerController(command_runner=mock_runner)

    assert ctl.execute_action(PostBackupAction.SHUTDOWN, timeout_seconds=60) is True
    mock_runner.assert_called_once_with(["shutdown.exe", "/s", "/t", "60"])


@pytest.mark.unit
def test_power_controller_hibernate():
    """Test PostBackupAction.HIBERNATE executes shutdown.exe /h."""
    mock_runner = MagicMock(return_value=subprocess.CompletedProcess(args=[], returncode=0))
    ctl = WindowsPowerController(command_runner=mock_runner)

    assert ctl.execute_action(PostBackupAction.HIBERNATE) is True
    mock_runner.assert_called_once_with(["shutdown.exe", "/h"])


@pytest.mark.unit
def test_power_controller_sleep():
    """Test PostBackupAction.SLEEP invokes sleep caller."""
    mock_sleep = MagicMock(return_value=True)
    ctl = WindowsPowerController(sleep_caller=mock_sleep)

    assert ctl.execute_action(PostBackupAction.SLEEP) is True
    mock_sleep.assert_called_once()


@pytest.mark.unit
def test_power_controller_cancel_shutdown():
    """Test cancel_shutdown executes shutdown.exe /a and handles 0 or 1116."""
    # Case 1: returncode 0
    mock_runner_ok = MagicMock(return_value=subprocess.CompletedProcess(args=[], returncode=0))
    ctl_ok = WindowsPowerController(command_runner=mock_runner_ok)
    assert ctl_ok.cancel_shutdown() is True
    mock_runner_ok.assert_called_once_with(["shutdown.exe", "/a"])

    # Case 2: returncode 1116 (no shutdown pending)
    mock_runner_1116 = MagicMock(return_value=subprocess.CompletedProcess(args=[], returncode=1116))
    ctl_1116 = WindowsPowerController(command_runner=mock_runner_1116)
    assert ctl_1116.cancel_shutdown() is True

    # Case 3: returncode 1 (other error)
    mock_runner_err = MagicMock(return_value=subprocess.CompletedProcess(args=[], returncode=1, stderr="Access denied"))
    ctl_err = WindowsPowerController(command_runner=mock_runner_err)
    assert ctl_err.cancel_shutdown() is False


@pytest.mark.unit
def test_power_controller_invalid_action():
    """Test invalid action string returns False without crashing."""
    ctl = WindowsPowerController()
    assert ctl.execute_action("INVALID_POWER_STATE") is False


# ============================================================================
# 3. System Notifier Tests
# ============================================================================

@pytest.fixture
def sample_summary():
    """Sample JobRunSummary fixture."""
    from datetime import datetime
    return JobRunSummary(
        run_id="run_test_123",
        job_id="job_sync_photos",
        started_at=datetime(2026, 11, 10, 8, 0, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 10, 8, 2, 30, tzinfo=UTC),
        is_dry_run=False,
        status="COMPLETED",
        total_files=10,
        uploaded_files=8,
        verified_files=8,
        deleted_source_files=0,
        skipped_files=2,
        failed_files=0,
        total_bytes_transferred=1024 * 1024 * 50,  # 50 MB
        freed_pc_bytes=1024 * 1024 * 20,          # 20 MB
        average_speed_bps=1024 * 1024 * 2,        # 2 MB/s
        error_messages=(),
    )


@pytest.mark.unit
def test_telegram_send_success(sample_summary):
    """Test successful Telegram notification dispatch."""
    mock_session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True, "result": {"message_id": 999}}
    mock_session.post.return_value = mock_resp

    notifier = SystemNotifier(session=mock_session)
    result = notifier.send_telegram(
        bot_token="123456:FAKE_TOKEN",
        chat_id="-100999888",
        message="<b>Test notification</b>",
    )

    assert result is True
    mock_session.post.assert_called_once()
    called_url, kwargs = mock_session.post.call_args
    assert "123456:FAKE_TOKEN" in called_url[0]
    assert kwargs["json"]["chat_id"] == "-100999888"


@pytest.mark.unit
def test_telegram_send_failure(sample_summary):
    """Test Telegram notification failure handling."""
    mock_session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 400
    mock_resp.text = "Bad Request: chat not found"
    mock_session.post.return_value = mock_resp

    notifier = SystemNotifier(session=mock_session)
    result = notifier.send_telegram(
        bot_token="123456:FAKE_TOKEN",
        chat_id="invalid_chat",
        message="Test",
    )
    assert result is False


@pytest.mark.unit
def test_format_telegram_report(sample_summary):
    """Test HTML formatting of job run summary for Telegram."""
    notifier = SystemNotifier()
    msg = notifier.format_telegram_report(
        job_name="My Documents Backup",
        summary=sample_summary,
        post_action=PostBackupAction.SHUTDOWN,
    )

    assert "BÁO CÁO SAO LƯU SYNOLOGY NAS" in msg
    assert "My Documents Backup" in msg
    assert "COMPLETED" in msg
    assert "8 / 10" in msg
    assert "Tắt máy tính (Shutdown PC)" in msg


@pytest.mark.unit
def test_notify_job_completed_orchestration(sample_summary):
    """Test notify_job_completed dispatches across enabled channels."""
    mock_session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"ok": True}
    mock_session.post.return_value = mock_resp

    mock_store = MagicMock(spec=CredentialStore)
    mock_store.get_password.return_value = "secret_bot_token"

    notifier = SystemNotifier(credential_store=mock_store, session=mock_session)

    job = BackupJob(
        job_id="job_01",
        name="Test Job",
        nas_profile_id="nas_prof_01",
        folder_mappings=(),
        notification_config=NotificationConfig(
            enable_telegram=True,
            enable_windows_toast=False,
            telegram_bot_token_key="tg_token_key",
            telegram_chat_id="12345678",
        ),
        post_action_config=PostActionConfig(action=PostBackupAction.NONE),
    )

    res = notifier.notify_job_completed(job=job, summary=sample_summary)

    assert res["telegram"] is True
    assert res["toast"] is False
    mock_store.get_password.assert_called_with("telegram_bot", "tg_token_key")


# ============================================================================
# 4. Single Instance Application Guard Tests
# ============================================================================

@pytest.mark.unit
def test_single_instance_guard_pytest_bypass(tmp_path):
    """Test that default pytest environment bypasses mutex to protect test runners."""
    guard = SingleInstanceGuard(lock_dir=tmp_path)
    assert guard.acquire() is True
    guard.release()


@pytest.mark.unit
def test_single_instance_guard_acquire_and_release(tmp_path):
    """Test acquiring and releasing single instance guard in test mode."""
    mutex_name = f"Local\\TestMutex_{tmp_path.name}"
    guard = SingleInstanceGuard(
        lock_dir=tmp_path,
        mutex_name=mutex_name,
        ignore_pytest_env=True,
    )
    try:
        acquired = guard.acquire()
        assert acquired is True
        assert guard.lock_file.exists()
    finally:
        guard.release()

    assert not guard.lock_file.exists()


@pytest.mark.unit
def test_single_instance_guard_secondary_instance_blocked(tmp_path):
    """Test that second instance is blocked and notifies the primary instance."""
    import time
    mutex_name = f"Local\\TestMutex_Sec_{tmp_path.name}"
    show_called = []

    def on_show():
        show_called.append(True)

    primary = SingleInstanceGuard(
        lock_dir=tmp_path,
        mutex_name=mutex_name,
        ignore_pytest_env=True,
        on_show_requested=on_show,
    )
    secondary = SingleInstanceGuard(
        lock_dir=tmp_path,
        mutex_name=mutex_name,
        ignore_pytest_env=True,
    )

    try:
        assert primary.acquire() is True

        # Secondary instance must fail to acquire and notify primary
        assert secondary.acquire() is False

        # Wait briefly for loopback IPC delivery
        time.sleep(0.3)
        assert len(show_called) >= 1
    finally:
        secondary.release()
        primary.release()


@pytest.mark.unit
def test_single_instance_default_lock_dir_is_dataprotect():
    guard = SingleInstanceGuard()
    assert guard.lock_dir.name == "DataProtect"


@pytest.mark.unit
def test_single_instance_ipc_rejects_invalid_token(tmp_path):
    import json
    import time

    mutex_name = f"Local\\TestMutex_Tok_{tmp_path.name}"
    show_called = []
    primary = SingleInstanceGuard(
        lock_dir=tmp_path,
        mutex_name=mutex_name,
        ignore_pytest_env=True,
        on_show_requested=lambda: show_called.append(True),
    )

    try:
        assert primary.acquire() is True
        meta = json.loads(primary.lock_file.read_text(encoding="utf-8"))
        assert len(meta["token"]) == 32
        port = meta["port"]

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(2.0)
            s.connect(("127.0.0.1", port))
            s.sendall(b"SHOW wrong_token_value\n")
            resp = s.recv(64)
            assert b"ERR" in resp

        time.sleep(0.1)
        assert show_called == []

        # _notify_existing_instance must return False when token is wrong (fix line 122 bug)
        tampered = tmp_path / "app_instance.lock"
        tampered.write_text(json.dumps({"pid": meta["pid"], "port": port, "token": "wrong"}))
        secondary = SingleInstanceGuard(
            lock_dir=tmp_path,
            mutex_name=mutex_name,
            ignore_pytest_env=True,
        )
        assert secondary._notify_existing_instance() is False
    finally:
        primary.release()


@pytest.mark.unit
def test_single_instance_never_kills_alive_busy_process(tmp_path, monkeypatch):
    import json
    import sys
    from unittest.mock import patch

    monkeypatch.setattr(sys, "platform", "linux")  # Force lockfile existence branch
    lock_file = tmp_path / "app_instance.lock"
    lock_file.write_text(json.dumps({"pid": 42424, "port": 1, "token": "abc"}))

    guard = SingleInstanceGuard(lock_dir=tmp_path, ignore_pytest_env=True)
    with (
        patch("src.adapters.system.single_instance._is_pid_alive", return_value=True),
        patch("subprocess.run") as mock_subproc,
    ):
        assert guard.acquire() is False
        mock_subproc.assert_not_called()
        assert lock_file.exists()


@pytest.mark.unit
def test_single_instance_cleans_stale_lockfile_when_pid_dead(tmp_path, monkeypatch):
    import json
    import sys
    from unittest.mock import patch

    monkeypatch.setattr(sys, "platform", "linux")
    lock_file = tmp_path / "app_instance.lock"
    lock_file.write_text(json.dumps({"pid": 999999, "port": 1, "token": "abc"}))

    guard = SingleInstanceGuard(lock_dir=tmp_path, ignore_pytest_env=True)
    try:
        with (
            patch("src.adapters.system.single_instance._is_pid_alive", return_value=False),
            patch("subprocess.run") as mock_subproc,
        ):
            assert guard.acquire() is True
            mock_subproc.assert_not_called()
    finally:
        guard.release()


# ============================================================================
# 5. App Diagnostic Logging & Secret Sanitization Tests
# ============================================================================

@pytest.mark.unit
def test_app_logging_setup_and_secret_sanitization(tmp_path):
    import logging

    from src.adapters.system.app_logging import setup_app_logging

    root = logging.getLogger()
    prev_handlers = list(root.handlers)
    try:
        log_path = setup_app_logging(log_dir=tmp_path)
        assert log_path == (tmp_path / "app_diag.log").resolve()

        test_logger = logging.getLogger("test.secret.audit")
        test_logger.info(
            "Syncing https://api.telegram.org/bot123456:ABCdefSECRET/getMe "
            "with X-Relay-Secret=my_relay_pass bot_token=123456:ABCdefSECRET "
            "secret=top_secret DP-PAIR:eyJ1IjoiaHR0cHM6Ly9hIn0"
        )
        for h in root.handlers:
            h.flush()

        content = log_path.read_text(encoding="utf-8")
        assert "123456:ABCdefSECRET" not in content
        assert "my_relay_pass" not in content
        assert "top_secret" not in content
        assert "eyJ1IjoiaHR0cHM6Ly9hIn0" not in content
        assert "***REDACTED***" in content
    finally:
        for h in list(root.handlers):
            if h not in prev_handlers:
                root.removeHandler(h)
                h.close()


