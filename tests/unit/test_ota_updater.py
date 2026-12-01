"""Unit tests for OTA (Over-The-Air) Auto-Updater (tests/unit/test_ota_updater.py).

Covers:
1. Semantic version parsing & comparison rules (SemVer, prefixes, pre-releases).
2. Remote GitHub Releases API check_for_updates (update available, up-to-date, HTTP 404).
3. Streaming download, SHA-256 cryptographic verification & fail-closed security gates.
4. Cancellation handling and temporary staging (.part) cleanup.
5. Inno Setup silent upgrade launcher script generation.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import threading
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import src
from src.adapters.system.ota_updater import (
    ReleaseInfo,
    check_for_updates,
    compare_semantic_versions,
    download_and_verify_update,
    launch_silent_upgrade,
)

# ============================================================================
# 1. Semantic Version Comparison Tests
# ============================================================================


def test_compare_semantic_versions() -> None:
    """Verify SemVer comparison with various version formatting patterns."""
    # Basic comparisons
    assert compare_semantic_versions("3.1.0", "3.0.4") == 1
    assert compare_semantic_versions("3.0.4", "3.1.0") == -1
    assert compare_semantic_versions("3.1.0", "3.1.0") == 0

    # Prefix handling (v / V)
    assert compare_semantic_versions("v3.1.0", "3.1.0") == 0
    assert compare_semantic_versions("V3.2.0", "v3.1.9") == 1

    # Multi-component & zero padding
    assert compare_semantic_versions("3.1.0.0", "3.1.0") == 0
    assert compare_semantic_versions("3.1.0.1", "3.1.0") == 1
    assert compare_semantic_versions("3.10.0", "3.2.0") == 1

    # Pre-release tag rules: formal release > pre-release
    assert compare_semantic_versions("3.1.0", "3.1.0-rc1") == 1
    assert compare_semantic_versions("3.1.0-rc1", "3.1.0") == -1
    assert compare_semantic_versions("3.1.0-rc2", "3.1.0-rc1") == 1


# ============================================================================
# 2. Check For Updates Remote Query Tests
# ============================================================================


def test_check_for_updates_available() -> None:
    """Verify check_for_updates detects available newer version with setup exe."""
    fake_release_payload = {
        "tag_name": "v3.2.0",
        "name": "DATA PROTECT v3.2.0 - Spring Update",
        "body": "Nang cap he thong OTA",
        "published_at": "2026-11-29T12:00:00Z",
        "assets": [
            {
                "name": "DataProtect_Setup_v3.2.0.exe",
                "browser_download_url": "https://github.com/test/DataProtect_Setup_v3.2.0.exe",
                "size": 15000000,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://github.com/test/SHA256SUMS.txt",
                "size": 128,
            },
        ],
    }

    mock_resp = io.BytesIO(json.dumps(fake_release_payload).encode("utf-8"))
    with patch("urllib.request.urlopen", return_value=mock_resp):
        res = check_for_updates(current_version="3.1.0")
        assert res.update_available is True
        assert res.current_version == "3.1.0"
        assert res.latest_version == "3.2.0"
        assert res.release_info is not None
        assert res.release_info.installer_filename == "DataProtect_Setup_v3.2.0.exe"
        assert res.release_info.checksums_url == "https://github.com/test/SHA256SUMS.txt"


def test_check_for_updates_already_latest() -> None:
    """Verify check_for_updates identifies system as already up-to-date."""
    fake_payload = {
        "tag_name": "v3.1.0",
        "name": "DATA PROTECT v3.1.0",
        "body": "Current release",
        "assets": [
            {
                "name": "DataProtect_Setup_v3.1.0.exe",
                "browser_download_url": "https://github.com/test/setup.exe",
                "size": 15000000,
            }
        ],
    }

    mock_resp = io.BytesIO(json.dumps(fake_payload).encode("utf-8"))
    with patch("urllib.request.urlopen", return_value=mock_resp):
        res = check_for_updates(current_version="3.1.0")
        assert res.update_available is False
        assert res.latest_version == "3.1.0"


def test_check_for_updates_http_404_clean_message() -> None:
    """Verify check_for_updates handles HTTP 404 (repo has no releases yet)."""
    http_err = urllib.error.HTTPError(
        url="https://api.github.com/test",
        code=404,
        msg="Not Found",
        hdrs=MagicMock(),
        fp=None,
    )

    with patch("urllib.request.urlopen", side_effect=http_err):
        res = check_for_updates(current_version="3.1.0")
        assert res.update_available is False
        assert res.error_message is not None
        assert "Chưa có bản phát hành nào" in res.error_message


def test_check_for_updates_no_exe_asset() -> None:
    """Verify check_for_updates returns error when release contains no .exe installer."""
    fake_payload = {
        "tag_name": "v3.2.0",
        "name": "DATA PROTECT v3.2.0",
        "assets": [
            {
                "name": "DataProtect_v3.2.0.zip",
                "browser_download_url": "https://github.com/test/archive.zip",
                "size": 12000000,
            }
        ],
    }

    mock_resp = io.BytesIO(json.dumps(fake_payload).encode("utf-8"))
    with patch("urllib.request.urlopen", return_value=mock_resp):
        res = check_for_updates(current_version="3.1.0")
        assert res.update_available is False
        assert res.error_message is not None
        assert "không chứa file cài đặt Windows (.exe)" in res.error_message


# ============================================================================
# 3. Download, Verification & Fail-Closed Gate Tests
# ============================================================================


def test_download_and_verify_update_happy_path(tmp_path: Path) -> None:
    """Happy Path: valid PE installer (starts with MZ) + matching SHA256SUMS.txt."""
    payload = b"MZ" + b"\x90\x00\x03\x00\x00\x00" + b"TEST_INSTALLER_PAYLOAD" * 200
    expected_hash = hashlib.sha256(payload).hexdigest().lower()
    filename = "DataProtect_Setup_v3.2.0.exe"

    release = ReleaseInfo(
        version="3.2.0",
        tag_name="v3.2.0",
        title="v3.2.0",
        release_notes="Release notes",
        installer_url="https://github.com/test/installer.exe",
        installer_filename=filename,
        checksums_url="https://github.com/test/SHA256SUMS.txt",
        published_at="2026-11-29T12:00:00Z",
        file_size_bytes=len(payload),
    )

    checksums_content = f"{expected_hash}  {filename}\n".encode()

    def _fake_urlopen(req: urllib.request.Request | str, **_kw: object) -> object:
        url_str = req.full_url if isinstance(req, urllib.request.Request) else str(req)
        if "SHA256SUMS.txt" in url_str:
            return io.BytesIO(checksums_content)
        resp = io.BytesIO(payload)
        resp.headers = {"Content-Length": str(len(payload))}  # type: ignore[attr-defined]
        return resp

    progress_events = []
    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        ok, final_path, msg = download_and_verify_update(
            release,
            target_dir=tmp_path,
            progress_cb=progress_events.append,
        )

    assert ok is True
    assert final_path is not None
    assert final_path.is_file()
    assert final_path.name == filename
    assert final_path.read_bytes() == payload
    assert len(progress_events) >= 1
    # Ensure no lingering .part files
    assert list(tmp_path.glob("*.part*")) == []


def test_download_and_verify_update_sha256_mismatch_fails_closed(tmp_path: Path) -> None:
    """Chaos/Security: Corrupted or tampered installer triggers fail-closed abort."""
    payload = b"MZ" + b"REAL_INSTALLER_CONTENT"
    tampered_hash = "0000000000000000000000000000000000000000000000000000000000000000"
    filename = "DataProtect_Setup_v3.2.0.exe"

    release = ReleaseInfo(
        version="3.2.0",
        tag_name="v3.2.0",
        title="v3.2.0",
        release_notes="Release notes",
        installer_url="https://github.com/test/installer.exe",
        installer_filename=filename,
        checksums_url="https://github.com/test/SHA256SUMS.txt",
        published_at="2026-11-29T12:00:00Z",
        file_size_bytes=len(payload),
    )

    checksums_content = f"{tampered_hash}  {filename}\n".encode()

    def _fake_urlopen(req: urllib.request.Request | str, **_kw: object) -> object:
        url_str = req.full_url if isinstance(req, urllib.request.Request) else str(req)
        if "SHA256SUMS.txt" in url_str:
            return io.BytesIO(checksums_content)
        resp = io.BytesIO(payload)
        resp.headers = {"Content-Length": str(len(payload))}  # type: ignore[attr-defined]
        return resp

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        ok, final_path, msg = download_and_verify_update(release, target_dir=tmp_path)

    assert ok is False
    assert final_path is None
    assert "không khớp" in msg or "CẢNH BÁO AN TOÀN" in msg
    # Staging part file MUST be deleted immediately
    assert list(tmp_path.glob("*.part*")) == []
    # Final executable MUST NOT exist
    assert not (tmp_path / filename).exists()


def test_download_and_verify_update_missing_checksums_fails_closed(tmp_path: Path) -> None:
    """Fail-Closed: Missing checksums_url or missing entry in SHA256SUMS.txt refuses install."""
    payload = b"MZ" + b"PAYLOAD_WITHOUT_CHECKSUM"
    filename = "DataProtect_Setup_v3.2.0.exe"

    # Case A: checksums_url is None
    release_no_chk = ReleaseInfo(
        version="3.2.0",
        tag_name="v3.2.0",
        title="v3.2.0",
        release_notes="Notes",
        installer_url="https://github.com/test/installer.exe",
        installer_filename=filename,
        checksums_url=None,
        published_at="2026-11-29T12:00:00Z",
        file_size_bytes=len(payload),
    )

    resp = io.BytesIO(payload)
    resp.headers = {"Content-Length": str(len(payload))}  # type: ignore[attr-defined]
    with patch("urllib.request.urlopen", return_value=resp):
        ok, final_path, msg = download_and_verify_update(release_no_chk, target_dir=tmp_path)

    assert ok is False
    assert final_path is None
    assert list(tmp_path.glob("*.part*")) == []


def test_download_and_verify_update_insecure_http_rejected(tmp_path: Path) -> None:
    """Fail-Closed: Refuse downloads over plaintext HTTP to prevent MITM tampering."""
    release_http = ReleaseInfo(
        version="3.2.0",
        tag_name="v3.2.0",
        title="v3.2.0",
        release_notes="Notes",
        installer_url="http://insecure.example.com/installer.exe",
        installer_filename="DataProtect_Setup.exe",
        checksums_url="https://github.com/test/SHA256SUMS.txt",
        published_at="2026-11-29T12:00:00Z",
    )

    ok, final_path, msg = download_and_verify_update(release_http, target_dir=tmp_path)
    assert ok is False
    assert final_path is None
    assert "https" in msg.lower() or "không an toàn" in msg.lower()


def test_download_and_verify_update_invalid_pe_header(tmp_path: Path) -> None:
    """Fail-Closed: Reject downloaded files lacking the MZ executable header."""
    payload = b"ELF" + b"NOT_A_WINDOWS_PE_EXECUTABLE"
    expected_hash = hashlib.sha256(payload).hexdigest().lower()
    filename = "DataProtect_Setup_v3.2.0.exe"

    release = ReleaseInfo(
        version="3.2.0",
        tag_name="v3.2.0",
        title="v3.2.0",
        release_notes="Notes",
        installer_url="https://github.com/test/installer.exe",
        installer_filename=filename,
        checksums_url="https://github.com/test/SHA256SUMS.txt",
        published_at="2026-11-29T12:00:00Z",
        file_size_bytes=len(payload),
    )

    checksums_content = f"{expected_hash}  {filename}\n".encode()

    def _fake_urlopen(req: urllib.request.Request | str, **_kw: object) -> object:
        url_str = req.full_url if isinstance(req, urllib.request.Request) else str(req)
        if "SHA256SUMS.txt" in url_str:
            return io.BytesIO(checksums_content)
        resp = io.BytesIO(payload)
        resp.headers = {"Content-Length": str(len(payload))}  # type: ignore[attr-defined]
        return resp

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        ok, final_path, msg = download_and_verify_update(release, target_dir=tmp_path)

    assert ok is False
    assert final_path is None
    assert "mz" in msg.lower() or "định dạng" in msg.lower()
    assert list(tmp_path.glob("*.part*")) == []



def test_download_and_verify_update_cancelled(tmp_path: Path) -> None:
    """Verify cancellation cleans up temporary staging file immediately."""
    release = ReleaseInfo(
        version="3.2.0",
        tag_name="v3.2.0",
        title="v3.2.0",
        release_notes="Notes",
        installer_url="https://github.com/test/installer.exe",
        installer_filename="DataProtect_Setup_v3.2.0.exe",
        checksums_url="https://github.com/test/SHA256SUMS.txt",
        published_at="2026-11-29T12:00:00Z",
        file_size_bytes=1000000,
    )

    cancel_event = threading.Event()
    cancel_event.set()

    resp = io.BytesIO(b"MZ" + b"CHUNK" * 100)
    resp.headers = {"Content-Length": "500"}  # type: ignore[attr-defined]

    with patch("urllib.request.urlopen", return_value=resp):
        ok, final_path, msg = download_and_verify_update(
            release,
            target_dir=tmp_path,
            cancel_event=cancel_event,
        )

    assert ok is False
    assert final_path is None
    assert "hủy" in msg.lower()
    assert list(tmp_path.glob("*.part*")) == []


# ============================================================================
# 4. Silent Upgrade Launcher Tests
# ============================================================================


def test_launch_silent_upgrade_direct_exe_invocation_and_flags(tmp_path: Path) -> None:
    """Verify launch_silent_upgrade invokes installer .exe directly without intermediate .bat."""
    assert src.__version__ == "3.1.3"

    installer_file = tmp_path / "DataProtect_Setup_v3.1.3.exe"
    installer_file.write_bytes(b"MZ_DUMMY_EXE")
    target_dir = tmp_path / "custom_install_dir"

    # 1. Interactive UI upgrade (minimized=False -> /OPENUI=1)
    with patch("subprocess.Popen") as mock_popen:
        ok, _msg = launch_silent_upgrade(
            installer_path=installer_file,
            restart_after=True,
            minimized=False,
            wait_pid=4242,
        )
        assert ok is True
        mock_popen.assert_called_once()
        cmd = mock_popen.call_args[0][0]
        assert cmd[0] == str(installer_file.resolve())
        assert "/VERYSILENT" in cmd
        assert "/SUPPRESSMSGBOXES" in cmd
        assert "/NORESTART" in cmd
        assert "/WAITPID=4242" in cmd
        assert "/OPENUI=1" in cmd
        assert "/NOAUTORESTART=1" not in cmd

    # 2. Portable E2E test mode (restart_after=False, target_install_dir, portable_test=True)
    with patch("subprocess.Popen") as mock_popen:
        ok2, _msg2 = launch_silent_upgrade(
            installer_path=installer_file,
            restart_after=False,
            minimized=True,
            target_install_dir=target_dir,
            portable_test=True,
        )
        assert ok2 is True
        mock_popen.assert_called_once()
        cmd2 = mock_popen.call_args[0][0]
        assert f"/WAITPID={os.getpid()}" in cmd2
        assert f"/DIR={target_dir.resolve()}" in cmd2
        assert "/PORTABLETEST=1" in cmd2
        assert "/NOAUTORESTART=1" in cmd2
        assert "/OPENUI=1" not in cmd2

    # 3. Missing installer file returns False cleanly
    ok_missing, msg_missing = launch_silent_upgrade(tmp_path / "nonexistent_setup.exe")
    assert ok_missing is False
    assert "không tồn tại" in msg_missing

    # 4. Default check_for_updates uses dynamic src.__version__ ("3.1.2")
    fake_payload = {
        "tag_name": f"v{src.__version__}",
        "name": f"DATA PROTECT v{src.__version__}",
        "assets": [
            {
                "name": f"DataProtect_Setup_v{src.__version__}.exe",
                "browser_download_url": "https://github.com/test/setup.exe",
                "size": 15000000,
            }
        ],
    }
    mock_resp = io.BytesIO(json.dumps(fake_payload).encode("utf-8"))
    with patch("urllib.request.urlopen", return_value=mock_resp):
        res_default = check_for_updates()
        assert res_default.current_version == "3.1.3"
        assert res_default.update_available is False
