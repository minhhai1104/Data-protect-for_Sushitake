"""Unit tests for Windows Startup & Auto-run Registry Manager."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.adapters.system.windows_startup import RUN_KEY_PATH, WindowsStartupManager


def test_get_launch_command_with_custom_executable():
    mgr = WindowsStartupManager(app_name="DataProtect", executable_path=r"C:\Apps\DataProtect.exe")
    cmd = mgr.get_launch_command()
    assert cmd == r'"C:\Apps\DataProtect.exe" --minimized'


def test_get_launch_command_frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"D:\Install\DataProtect.exe")
    mgr = WindowsStartupManager(app_name="DataProtect")
    cmd = mgr.get_launch_command()
    assert cmd == r'"D:\Install\DataProtect.exe" --minimized'


def test_get_launch_command_dev_fallback_points_to_main_py(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    fake_python = tmp_path / "python.exe"
    fake_python.write_text("")
    monkeypatch.setattr(sys, "executable", str(fake_python))

    mgr = WindowsStartupManager(app_name="DataProtect")
    with patch.object(Path, "is_file", return_value=False):
        cmd = mgr.get_launch_command()
    assert cmd.endswith('main.py" --minimized')
    assert "main_window.py" not in cmd


def test_is_enabled_returns_false_on_pytest_or_non_win32(monkeypatch):
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    mgr = WindowsStartupManager(app_name="DataProtect")
    assert mgr.is_enabled() is False
    assert mgr.is_registered() is False


def test_is_enabled_with_mocked_registry(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")

    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.OpenKey.return_value.__enter__.return_value = mock_key
    mock_winreg.QueryValueEx.return_value = (r'"C:\DataProtect\DataProtect.exe" --minimized', 1)

    with patch.dict("sys.modules", {"winreg": mock_winreg}):
        mgr = WindowsStartupManager(app_name="DataProtect")
        assert mgr.is_enabled() is True
        assert mgr.is_registered() is True
        assert mgr.get_registered_command() == r'"C:\DataProtect\DataProtect.exe" --minimized'
        mock_winreg.OpenKey.assert_called_with(
            mock_winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, mock_winreg.KEY_READ
        )


def test_is_enabled_handles_file_not_found(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")

    mock_winreg = MagicMock()
    mock_winreg.OpenKey.side_effect = FileNotFoundError()

    with patch.dict("sys.modules", {"winreg": mock_winreg}):
        mgr = WindowsStartupManager(app_name="DataProtect")
        assert mgr.is_enabled() is False


def test_set_enabled_true_writes_registry(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")

    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.OpenKey.return_value.__enter__.return_value = mock_key
    mock_winreg.REG_SZ = 1

    with patch.dict("sys.modules", {"winreg": mock_winreg}):
        mgr = WindowsStartupManager(app_name="DataProtect", executable_path=r"C:\App.exe")
        success = mgr.set_enabled(True)
        assert success is True
        mock_winreg.SetValueEx.assert_called_once_with(
            mock_key, "DataProtect", 0, 1, r'"C:\App.exe" --minimized'
        )


def test_set_enabled_false_deletes_registry(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")

    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.OpenKey.return_value.__enter__.return_value = mock_key

    with patch.dict("sys.modules", {"winreg": mock_winreg}):
        mgr = WindowsStartupManager(app_name="DataProtect")
        success = mgr.set_enabled(False)
        assert success is True
        mock_winreg.DeleteValue.assert_called_once_with(mock_key, "DataProtect")


def test_ensure_registered_preserves_existing_production_exe(monkeypatch, tmp_path: Path):
    prod_exe = tmp_path / "DataProtect" / "DataProtect.exe"
    prod_exe.parent.mkdir(parents=True)
    prod_exe.write_text("binary")

    # Running from dev or G:\ trial path while Registry already points to production exe
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    mgr = WindowsStartupManager(app_name="DataProtect", production_exe_path=prod_exe)
    reg_cmd = f'"{prod_exe}" --minimized'

    with (
        patch.object(mgr, "get_registered_command", return_value=reg_cmd),
        patch.object(mgr, "set_enabled", return_value=True) as mock_set,
    ):
        assert mgr.ensure_registered(force=False) is True
        mock_set.assert_not_called()

        # Also protect when running from a frozen test build on G:\
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", r"G:\TestBuild\DataProtect.exe")
        assert mgr.ensure_registered(force=False) is True
        mock_set.assert_not_called()

        assert mgr.ensure_registered(force=True) is True
        mock_set.assert_called_once_with(True)


def test_ensure_registered_updates_when_running_from_production_exe(monkeypatch, tmp_path: Path):
    prod_exe = tmp_path / "DataProtect" / "DataProtect.exe"
    prod_exe.parent.mkdir(parents=True)
    prod_exe.write_text("binary")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(prod_exe))
    mgr = WindowsStartupManager(app_name="DataProtect", production_exe_path=prod_exe)

    with (
        patch.object(mgr, "get_registered_command", return_value=r'"G:\OldPath\DataProtect.exe" --minimized'),
        patch.object(mgr, "set_enabled", return_value=True) as mock_set,
    ):
        assert mgr.ensure_registered(force=False) is True
        mock_set.assert_called_once_with(True)


def test_ensure_registered_when_empty_requires_force_or_allowed():
    mgr = WindowsStartupManager(app_name="DataProtect")

    with (
        patch.object(mgr, "get_registered_command", return_value=None),
        patch.object(mgr, "set_enabled", return_value=True) as mock_set,
    ):
        assert mgr.ensure_registered() is False
        assert mgr.ensure_registered(allowed=False) is False
        mock_set.assert_not_called()

        assert mgr.ensure_registered(allowed=True) is True
        mock_set.assert_called_once_with(True)

        mock_set.reset_mock()
        assert mgr.ensure_registered(force=True) is True
        mock_set.assert_called_once_with(True)
