"""Unit tests for Tailscale VPN Mesh Monitor."""

import json
import subprocess
from unittest.mock import MagicMock

import pytest

from src.adapters.system.tailscale_monitor import get_tailscale_status


@pytest.mark.unit
def test_tailscale_not_installed():
    """Return NotInstalled cleanly when tailscale.exe is missing."""
    status = get_tailscale_status(binary_finder=lambda: None)

    assert status.installed is False
    assert status.backend_state == "NotInstalled"
    assert status.is_connected is False
    assert status.self_ip is None


@pytest.mark.unit
def test_tailscale_connected_running():
    """Parse Running state and first TailscaleIP correctly."""
    payload = {
        "BackendState": "Running",
        "Self": {
            "HostName": "WORKSTATION-PC",
            "TailscaleIPs": ["100.88.12.34", "fd7a:115c:a1e0::1"],
        },
    }
    mock_runner = MagicMock(
        return_value=subprocess.CompletedProcess(
            args=[], returncode=0, stdout=json.dumps(payload), stderr=""
        )
    )

    status = get_tailscale_status(
        timeout_sec=3.0,
        command_runner=mock_runner,
        binary_finder=lambda: r"C:\Program Files\Tailscale\tailscale.exe",
    )

    mock_runner.assert_called_once_with(
        [r"C:\Program Files\Tailscale\tailscale.exe", "status", "--json"],
        3.0,
    )
    assert status.installed is True
    assert status.backend_state == "Running"
    assert status.is_connected is True
    assert status.self_ip == "100.88.12.34"
    assert "100.88.12.34" in status.message


@pytest.mark.unit
@pytest.mark.parametrize("state", ["Stopped", "NeedsLogin", "Starting"])
def test_tailscale_disconnected_states(state: str):
    """Report is_connected=False when BackendState is not Running."""
    payload = {
        "BackendState": state,
        "Self": {"TailscaleIPs": ["100.88.12.34"]},
    }
    mock_runner = MagicMock(
        return_value=subprocess.CompletedProcess(
            args=[], returncode=1, stdout=json.dumps(payload), stderr=""
        )
    )

    status = get_tailscale_status(
        command_runner=mock_runner,
        binary_finder=lambda: "tailscale.exe",
    )

    assert status.installed is True
    assert status.backend_state == state
    assert status.is_connected is False
    assert status.self_ip == "100.88.12.34"


@pytest.mark.unit
def test_tailscale_timeout_handled():
    """Return Timeout state cleanly without raising TimeoutExpired."""
    mock_runner = MagicMock(side_effect=subprocess.TimeoutExpired(cmd="tailscale", timeout=3.0))

    status = get_tailscale_status(
        timeout_sec=3.0,
        command_runner=mock_runner,
        binary_finder=lambda: "tailscale.exe",
    )

    assert status.installed is True
    assert status.backend_state == "Timeout"
    assert status.is_connected is False
    assert status.self_ip is None


@pytest.mark.unit
def test_tailscale_invalid_json_or_daemon_down():
    """Handle invalid JSON or empty output without crashing."""
    bad_json_runner = MagicMock(
        return_value=subprocess.CompletedProcess(
            args=[], returncode=0, stdout="{not valid json", stderr=""
        )
    )
    s1 = get_tailscale_status(
        command_runner=bad_json_runner,
        binary_finder=lambda: "tailscale.exe",
    )
    assert s1.installed is True
    assert s1.backend_state == "Error"
    assert s1.is_connected is False

    empty_runner = MagicMock(
        return_value=subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="failed to connect to local tailscaled"
        )
    )
    s2 = get_tailscale_status(
        command_runner=empty_runner,
        binary_finder=lambda: "tailscale.exe",
    )
    assert s2.installed is True
    assert s2.backend_state == "Stopped"
    assert s2.is_connected is False
    assert "tailscaled" in s2.message
