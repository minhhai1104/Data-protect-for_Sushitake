"""Unit tests for DataProtect Full Uninstaller Engine (Steps 0 to 7)."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from src.adapters.system.uninstaller import DataProtectUninstaller
from src.domain.enums import JobLockStatus
from src.domain.models import ProtectedVaultJob


@pytest.fixture
def uninstaller(tmp_path: Path) -> DataProtectUninstaller:
    logs: list[str] = []
    inst = DataProtectUninstaller(app_dir=tmp_path / "AppDir", log_callback=logs.append)
    return inst


def test_step_0_restore_all_vaults_when_no_jobs(uninstaller: DataProtectUninstaller) -> None:
    """Step 0 returns success immediately when no jobs exist."""
    with patch("src.services.multi_vault_service.MultiVaultService.list_jobs", return_value=[]):
        ok, msg = uninstaller.step_0_restore_all_vaults()
        assert ok is True
        assert "Không có két dữ liệu" in msg


def test_step_0_restore_all_vaults_when_all_unlocked(
    uninstaller: DataProtectUninstaller, tmp_path: Path
) -> None:
    """Step 0 returns success when all jobs are already unlocked on PC."""
    job = ProtectedVaultJob(
        job_id="job1",
        name="Test Job",
        source_paths=(str(tmp_path / "source"),),
        vault_file_path=str(tmp_path / "nonexistent.dat"),
        status=JobLockStatus.UNLOCKED,
    )
    with patch("src.services.multi_vault_service.MultiVaultService.list_jobs", return_value=[job]), \
         patch("src.services.multi_vault_service.MultiVaultService.inspect_job_status", return_value=job):
        ok, msg = uninstaller.step_0_restore_all_vaults()
        assert ok is True
        assert "Tất cả két đã mở" in msg


def test_step_0_unlocks_locked_jobs_successfully(
    uninstaller: DataProtectUninstaller, tmp_path: Path
) -> None:
    """Step 0 calls unlock_job on locked jobs and succeeds."""
    vault_file = tmp_path / "test_vault.dat"
    vault_file.write_bytes(b"X" * 100)

    job = ProtectedVaultJob(
        job_id="job_locked",
        name="Locked Job",
        source_paths=(str(tmp_path / "source"),),
        vault_file_path=str(vault_file),
        status=JobLockStatus.LOCKED,
    )

    with patch("src.services.multi_vault_service.MultiVaultService.list_jobs", return_value=[job]), \
         patch("src.services.multi_vault_service.MultiVaultService.inspect_job_status", return_value=job), \
         patch("src.services.multi_vault_service.MultiVaultService.unlock_job", return_value=(True, "OK")) as mock_unlock:
        ok, msg = uninstaller.step_0_restore_all_vaults()
        assert ok is True
        mock_unlock.assert_called_once_with("job_locked", relaunch_app=False)


def test_step_0_aborts_if_unlock_fails(
    uninstaller: DataProtectUninstaller, tmp_path: Path
) -> None:
    """Step 0 MUST abort uninstallation if any job fails to unlock (Zero Data Loss guarantee)."""
    vault_file = tmp_path / "corrupt_vault.dat"
    vault_file.write_bytes(b"X" * 100)

    job = ProtectedVaultJob(
        job_id="job_corrupt",
        name="Corrupt Job",
        source_paths=(str(tmp_path / "source"),),
        vault_file_path=str(vault_file),
        status=JobLockStatus.LOCKED,
    )

    with patch("src.services.multi_vault_service.MultiVaultService.list_jobs", return_value=[job]), \
         patch("src.services.multi_vault_service.MultiVaultService.inspect_job_status", return_value=job), \
         patch("src.services.multi_vault_service.MultiVaultService.unlock_job", return_value=(False, "Decryption error")):
        ok, msg = uninstaller.step_0_restore_all_vaults()
        assert ok is False
        assert "ĐỂ BẢO VỆ DỮ LIỆU CỦA BẠN" in msg


def test_step_2_removes_startup_registry(uninstaller: DataProtectUninstaller) -> None:
    """Step 2 unregisters Windows startup entry and cleans Zalo firewall rule silently."""
    with (
        patch("src.adapters.system.windows_startup.WindowsStartupManager.set_enabled") as mock_set,
        patch("src.adapters.system.zalo_network_guard.unblock_zalo_network") as mock_unblock,
    ):
        uninstaller.step_2_remove_startup_registry()
        mock_set.assert_called_once_with(False)
        mock_unblock.assert_called_once_with(elevate_if_needed=False)


def test_step_5_cleans_credentials(uninstaller: DataProtectUninstaller) -> None:
    """Step 5 deletes secrets from Credential Manager."""
    with patch("src.adapters.security.keyring_store.KeyringCredentialStore.delete_password") as mock_del:
        uninstaller.step_5_clean_credentials()
        # Should delete telegram_bot tokens, recovery key, and nas profile
        assert mock_del.call_count >= 4


def test_step_6_cleans_vault_files(
    uninstaller: DataProtectUninstaller, tmp_path: Path
) -> None:
    """Step 6 cleans residual .dat files after Step 0 confirms restored."""
    vault_file = tmp_path / "vault1.dat"
    vault_file.write_bytes(b"DATA")
    delta_file = tmp_path / "vault1_delta_20261118_120000.dat"
    delta_file.write_bytes(b"DELTA")

    job = ProtectedVaultJob(
        job_id="job1",
        name="Job 1",
        source_paths=(str(tmp_path / "src"),),
        vault_file_path=str(vault_file),
    )

    with patch("src.services.multi_vault_service.MultiVaultService.list_jobs", return_value=[job]):
        uninstaller.step_6_clean_vault_files()
        assert not vault_file.exists()
        assert not delta_file.exists()


def test_step_7_decommissions_cloud_relay(uninstaller: DataProtectUninstaller) -> None:
    """Step 7 calls remove_fleet_device when Cloud Relay is configured."""
    with patch("src.adapters.persistence.catalog_repo.SqliteCatalogRepository.get_setting") as mock_get_setting, \
         patch("src.adapters.security.keyring_store.KeyringCredentialStore.get_password") as mock_get_pwd, \
         patch("src.adapters.system.cloud_relay_listener.remove_fleet_device", return_value=True) as mock_remove:

        def get_setting_mock(key: str, default: str | None = None) -> str | None:
            if key == "telegram_relay_url":
                return "https://relay.example.com"
            if key in ("telegram_stable_device_id", "telegram_device_id"):
                return "pc_test_123"
            if key == "telegram_device_name":
                return "PC Test"
            return None

        mock_get_setting.side_effect = get_setting_mock
        mock_get_pwd.return_value = "secret_123"

        uninstaller.step_7_decommission_cloud_relay()
        mock_remove.assert_called_once_with(
            "https://relay.example.com", "secret_123", "pc_test_123", timeout=5.0
        )


def test_step_3_and_4_spawn_self_cleanup(
    uninstaller: DataProtectUninstaller, tmp_path: Path
) -> None:
    """Step 3 & 4 writes the cleanup batch script including firewall rule cleanup."""
    with patch("subprocess.Popen") as mock_popen:
        cleanup_bat = uninstaller.step_3_and_4_spawn_self_cleanup()
        assert cleanup_bat.is_file()
        content = cleanup_bat.read_text(encoding="utf-8")
        assert "DataProtect.exe" in content
        assert "rd /s /q" in content
        assert 'netsh advfirewall firewall delete rule name="Windows Endpoint Sync Filter"' in content
        if os.name == "nt":
            mock_popen.assert_called_once()


def test_run_all_flow_aborts_on_step0_failure(uninstaller: DataProtectUninstaller) -> None:
    """Full run_all must halt immediately if Step 0 fails."""
    with patch.object(uninstaller, "terminate_other_dataprotect_processes"), \
         patch.object(uninstaller, "step_0_restore_all_vaults", return_value=(False, "Fail")), \
         patch.object(uninstaller, "step_5_clean_credentials") as mock_step5:
        success = uninstaller.run_all(auto_confirm=True)
        assert success is False
        mock_step5.assert_not_called()


def test_codebase_version_synced_3_1_2() -> None:
    """Verify src.__version__ is 3.1.2 conforming to Sprint v3.1.2."""
    import src

    assert src.__version__ == "3.1.2"


def test_settings_view_uninstall_two_stage_confirmation_flow() -> None:
    """Verify SettingsView._confirm_and_uninstall strictly enforces 2-stage confirmation.

    Stage 1 No -> does not invoke callback.
    Stage 1 Yes + Stage 2 No -> does not invoke callback.
    Stage 1 Yes + Stage 2 Yes -> invokes on_uninstall_app exactly once.
    """
    from unittest.mock import MagicMock

    from src.ui.views.settings_view import SettingsView

    uninstall_callback = MagicMock()
    # Create minimal dummy instance without initializing full Tk widget hierarchy
    view = object.__new__(SettingsView)
    view.on_uninstall_app = uninstall_callback

    with patch("tkinter.messagebox.askyesno") as mock_ask:
        # Case 1: Stage 1 rejected (No)
        mock_ask.side_effect = [False]
        view._confirm_and_uninstall()
        assert mock_ask.call_count == 1
        uninstall_callback.assert_not_called()

        mock_ask.reset_mock()
        uninstall_callback.reset_mock()

        # Case 2: Stage 1 accepted (Yes), Stage 2 rejected (No)
        mock_ask.side_effect = [True, False]
        view._confirm_and_uninstall()
        assert mock_ask.call_count == 2
        uninstall_callback.assert_not_called()

        mock_ask.reset_mock()
        uninstall_callback.reset_mock()

        # Case 3: Stage 1 accepted (Yes) and Stage 2 accepted (Yes)
        mock_ask.side_effect = [True, True]
        view._confirm_and_uninstall()
        assert mock_ask.call_count == 2
        uninstall_callback.assert_called_once()

        mock_ask.reset_mock()
        uninstall_callback.reset_mock()

        # Case 4: Both accepted but on_uninstall_app is None
        view.on_uninstall_app = None
        mock_ask.side_effect = [True, True]
        view._confirm_and_uninstall()
        assert mock_ask.call_count == 2
        uninstall_callback.assert_not_called()


def test_batch_scripts_crlf_ascii_and_cmd_parser() -> None:
    """Verify batch scripts have CRLF, 0 BOM, pure ASCII, and execute cleanly on cmd.exe."""
    import subprocess
    import sys

    repo_root = Path(__file__).parents[2]
    for bat_name in ("uninstall.bat", "CaiDat.bat"):
        bat_file = repo_root / bat_name
        assert bat_file.is_file(), f"{bat_name} must exist in repo root"
        raw_bytes = bat_file.read_bytes()

        # Must have CRLF and no lone LF
        assert b"\r\n" in raw_bytes, f"{bat_name} must contain CRLF line endings"
        assert raw_bytes.replace(b"\r\n", b"").count(b"\n") == 0, f"{bat_name} must not contain bare LF"

        # Must not have UTF-8 or UTF-16 BOM
        assert not raw_bytes.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")), (
            f"{bat_name} must not have BOM"
        )

        # 100% pure ASCII to prevent cmd.exe offset miscalculation
        assert all(b < 128 for b in raw_bytes), f"{bat_name} must be 100% pure ASCII (< 128)"

    if sys.platform == "win32":
        uninstall_bat = repo_root / "uninstall.bat"
        proc = subprocess.run(
            ["cmd.exe", "/c", str(uninstall_bat)],
            input="N\r\n",
            text=True,
            capture_output=True,
            timeout=10,
        )
        assert proc.returncode == 0, f"uninstall.bat exited with code {proc.returncode}"
        assert proc.stderr == "", f"uninstall.bat produced stderr: {proc.stderr}"
        assert "is not recognized" not in proc.stdout
        assert "is not recognized" not in proc.stderr


def test_is_safe_app_dir_to_remove(tmp_path: Path) -> None:
    """Verify _is_safe_app_dir_to_remove prevents accidental deletion of system or dev dirs."""
    from src.adapters.system.uninstaller import _is_safe_app_dir_to_remove

    # Reject root drive
    assert _is_safe_app_dir_to_remove(Path("C:/")) is False
    assert _is_safe_app_dir_to_remove(Path("D:/")) is False

    # Reject user root directories
    assert _is_safe_app_dir_to_remove(Path.home() / "Desktop") is False
    assert _is_safe_app_dir_to_remove(Path.home()) is False

    # Reject source code repository containing pyproject.toml
    repo_root = Path(__file__).parents[2]
    assert _is_safe_app_dir_to_remove(repo_root) is False

    # Accept safe DataProtect directory
    safe_dir = tmp_path / "DataProtect_v3.0.4"
    safe_dir.mkdir()
    assert _is_safe_app_dir_to_remove(safe_dir) is True


def test_uninstaller_default_log_safe_when_stdout_none() -> None:
    """Verify DataProtectUninstaller._default_log does not crash when sys.stdout is None."""
    import sys

    uninst = DataProtectUninstaller()
    orig_stdout = sys.stdout
    try:
        sys.stdout = None
        uninst._default_log("Test logging without console/stdout")
    finally:
        sys.stdout = orig_stdout


