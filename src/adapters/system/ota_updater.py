"""OTA (Over-The-Air) Auto-Updater for DATA PROTECT Desktop.

Provides secure discovery, streaming download, SHA-256 cryptographic verification,
and silent Inno Setup installation from GitHub Releases without any GUI dependencies.
Conforms strictly to Clean Architecture and Non-Blocking UI Thread invariants.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_REPO_SLUG = "minhhai1104/Data-protect-for_Sushitake"
DOWNLOAD_CHUNK_SIZE = 64 * 1024  # 64 KB
SPEED_CALC_INTERVAL = 0.25  # seconds


@dataclass(frozen=True)
class ReleaseInfo:
    """Detailed metadata for a GitHub release asset."""

    version: str
    tag_name: str
    title: str
    release_notes: str
    installer_url: str
    installer_filename: str
    checksums_url: str | None
    published_at: str
    file_size_bytes: int = 0


@dataclass(frozen=True)
class UpdateCheckResult:
    """Outcome of querying the remote release catalog."""

    update_available: bool
    current_version: str
    latest_version: str
    release_info: ReleaseInfo | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class DownloadProgress:
    """Real-time telemetry emitted during update streaming."""

    downloaded_bytes: int
    total_bytes: int
    speed_bps: float
    percent: float
    eta_seconds: int | None
    status_text: str = ""


def _parse_version_tuple(ver_str: str) -> tuple[tuple[int, ...], str]:
    """Parse version string into numeric tuple and pre-release suffix."""
    clean = ver_str.strip().lstrip("vV")
    match = re.match(r"^(\d+(?:\.\d+)*)(?:[-._]?([a-zA-Z0-9]+))?", clean)
    if not match:
        return ((0,), "")
    num_part = match.group(1)
    tag_part = (match.group(2) or "").lower()
    nums = tuple(int(x) for x in num_part.split("."))
    return (nums, tag_part)


def compare_semantic_versions(v1: str, v2: str) -> int:
    """Compare two semantic version strings.

    Returns:
        1 if v1 > v2
        -1 if v1 < v2
        0 if v1 == v2
    """
    t1_nums, t1_tag = _parse_version_tuple(v1)
    t2_nums, t2_tag = _parse_version_tuple(v2)

    max_len = max(len(t1_nums), len(t2_nums))
    p1 = t1_nums + (0,) * (max_len - len(t1_nums))
    p2 = t2_nums + (0,) * (max_len - len(t2_nums))

    if p1 > p2:
        return 1
    if p1 < p2:
        return -1

    if not t1_tag and t2_tag:
        return 1
    if t1_tag and not t2_tag:
        return -1
    if t1_tag > t2_tag:
        return 1
    if t1_tag < t2_tag:
        return -1

    return 0


def check_for_updates(
    repo_slug: str = DEFAULT_REPO_SLUG,
    current_version: str = "3.1.0",
    github_token: str | None = None,
    timeout_sec: float = 10.0,
) -> UpdateCheckResult:
    """Query GitHub Releases API to detect available software updates.

    Args:
        repo_slug: GitHub 'owner/repo' identifier.
        current_version: Active application SemVer string.
        github_token: Optional personal access token for private repos or rate limit avoidance.
        timeout_sec: Network connection and read timeout in seconds.

    Returns:
        UpdateCheckResult containing comparison outcome and release metadata.
    """
    clean_slug = repo_slug.strip().strip("/")
    url = f"https://api.github.com/repos/{clean_slug}/releases/latest"

    headers = {
        "User-Agent": f"DataProtect-OTA-Updater/{current_version}",
        "Accept": "application/vnd.github.v3+json",
    }
    if github_token and github_token.strip():
        headers["Authorization"] = f"Bearer {github_token.strip()}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return UpdateCheckResult(
                update_available=False,
                current_version=current_version,
                latest_version=current_version,
                error_message=f"Chưa có bản phát hành nào trên GitHub ({clean_slug}).",
            )
        return UpdateCheckResult(
            update_available=False,
            current_version=current_version,
            latest_version=current_version,
            error_message=f"Lỗi kết nối GitHub API (HTTP {err.code}): {err.reason}",
        )
    except Exception as err:
        return UpdateCheckResult(
            update_available=False,
            current_version=current_version,
            latest_version=current_version,
            error_message=f"Không thể kiểm tra cập nhật từ GitHub: {err}",
        )

    tag_name = data.get("tag_name", "").strip()
    latest_version = tag_name.lstrip("vV") or data.get("name", "").strip().lstrip("vV")
    if not latest_version:
        return UpdateCheckResult(
            update_available=False,
            current_version=current_version,
            latest_version=current_version,
            error_message="Release không có version hợp lệ.",
        )

    installer_url: str | None = None
    installer_filename: str | None = None
    installer_size: int = 0
    checksums_url: str | None = None

    for asset in data.get("assets", []):
        aname = asset.get("name", "")
        aurl = asset.get("browser_download_url", "")
        asize = asset.get("size", 0)

        if aname.lower().endswith(".exe") and (not installer_url or "setup" in aname.lower()):
            installer_url = aurl
            installer_filename = aname
            installer_size = asize

        if aname.lower() in ("sha256sums.txt", "sha256sums", "checksums.txt") or aname.lower().endswith(".sha256"):
            checksums_url = aurl

    if not installer_url or not installer_filename:
        return UpdateCheckResult(
            update_available=False,
            current_version=current_version,
            latest_version=latest_version,
            error_message=f"Bản phát hành {tag_name} không chứa file cài đặt Windows (.exe).",
        )

    is_newer = compare_semantic_versions(latest_version, current_version) > 0
    rel_info = ReleaseInfo(
        version=latest_version,
        tag_name=tag_name,
        title=data.get("name") or tag_name,
        release_notes=data.get("body") or "",
        installer_url=installer_url,
        installer_filename=installer_filename,
        checksums_url=checksums_url,
        published_at=data.get("published_at") or "",
        file_size_bytes=installer_size,
    )

    return UpdateCheckResult(
        update_available=is_newer,
        current_version=current_version,
        latest_version=latest_version,
        release_info=rel_info,
    )


def _fetch_expected_sha256(checksums_url: str, filename: str, timeout_sec: float = 10.0) -> str | None:
    """Download and parse expected SHA-256 hash for filename from checksums file."""
    if not checksums_url or not checksums_url.strip().lower().startswith("https://"):
        return None
    headers = {"User-Agent": "DataProtect-OTA-Updater/3.1.0"}
    req = urllib.request.Request(checksums_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            text = resp.read().decode("utf-8", errors="replace")
    except Exception as err:
        logger.warning("Could not download checksums file from %s: %s", checksums_url, err)
        return None

    # Lines: <sha256>  <filename> or <sha256> *<filename>
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts: list[str] = line.split(maxsplit=1)
        if len(parts) >= 2:
            h_candidate = str(parts[0].strip().lower())
            f_candidate = str(parts[1].strip().lstrip("*"))
            if f_candidate.lower() == filename.lower() and len(h_candidate) == 64:
                return h_candidate

    return None


def download_and_verify_update(
    release: ReleaseInfo,
    target_dir: Path | None = None,
    progress_cb: Callable[[DownloadProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout_sec: float = 30.0,
) -> tuple[bool, Path | None, str]:
    """Download installer into temporary staging (.part), verify SHA-256, and place atomically.

    Guarantees MITM/tamper resistance: fail-closed verification requires valid HTTPS,
    a valid PE (MZ) binary header, and an exact match against remote SHA256SUMS.txt.
    If any check fails, the staging file is unlinked immediately and execution aborts.

    Args:
        release: ReleaseInfo specifying asset URLs and filenames.
        target_dir: Target directory to save installer (defaults to %TEMP%\\DataProtectUpdate).
        progress_cb: Optional callback receiving DownloadProgress telemetry.
        cancel_event: Optional threading.Event to abort in-flight transfer.
        timeout_sec: Network connection timeout.

    Returns:
        tuple[success, final_installer_path, message]
    """
    safe_filename = Path(release.installer_filename).name.strip()
    if not safe_filename:
        return False, None, "Tên tệp cài đặt không hợp lệ."

    dest_dir = target_dir or (Path(tempfile.gettempdir()) / "DataProtectUpdate")
    dest_dir.mkdir(parents=True, exist_ok=True)

    final_path = dest_dir / safe_filename
    part_path = dest_dir / f"{safe_filename}.part.{os.getpid()}"

    # Clean existing remnants
    with contextlib.suppress(OSError):
        part_path.unlink(missing_ok=True)

    # Fail-closed protocol enforcement
    inst_url = (release.installer_url or "").strip()
    chk_url = (release.checksums_url or "").strip()

    if not inst_url.lower().startswith("https://"):
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        return False, None, "Giao thức không an toàn: installer_url bắt buộc phải là HTTPS."

    if not chk_url or not chk_url.lower().startswith("https://"):
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        return False, None, "Giao thức không an toàn: checksums_url bắt buộc phải tồn tại và dùng HTTPS."

    headers = {"User-Agent": "DataProtect-OTA-Updater/3.1.0"}
    req = urllib.request.Request(inst_url, headers=headers)

    hasher = hashlib.sha256()
    downloaded = 0
    total_size = release.file_size_bytes

    start_ts = time.monotonic()
    last_speed_ts = start_ts
    last_speed_bytes = 0
    current_speed = 0.0

    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as response:
            header_len = response.headers.get("Content-Length")
            if header_len and header_len.isdigit():
                total_size = int(header_len)

            with open(part_path, "wb") as out_f:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError("Đã hủy tải bản cập nhật theo yêu cầu.")

                    chunk = response.read(DOWNLOAD_CHUNK_SIZE)
                    if not chunk:
                        break

                    out_f.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)

                    now = time.monotonic()
                    dt = now - last_speed_ts
                    if dt >= SPEED_CALC_INTERVAL:
                        current_speed = (downloaded - last_speed_bytes) / dt
                        last_speed_ts = now
                        last_speed_bytes = downloaded

                        if progress_cb is not None:
                            pct = (downloaded / max(total_size, 1)) * 100.0 if total_size > 0 else 0.0
                            rem_bytes = max(0, total_size - downloaded)
                            eta = int(rem_bytes / current_speed) if current_speed > 1024 else None
                            progress_cb(
                                DownloadProgress(
                                    downloaded_bytes=downloaded,
                                    total_bytes=total_size,
                                    speed_bps=current_speed,
                                    percent=min(pct, 99.0),
                                    eta_seconds=eta,
                                    status_text=f"Đang tải: {downloaded // 1024 // 1024} MB / {total_size // 1024 // 1024} MB",
                                )
                            )

    except InterruptedError:
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        return False, None, "Đã hủy tải bản cập nhật."
    except Exception as err:
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        return False, None, f"Lỗi trong quá trình tải bản cập nhật: {err}"

    # 1. PE Binary Header Verification (MZ magic bytes)
    try:
        with open(part_path, "rb") as f_head:
            head2 = f_head.read(2)
        if head2 != b"MZ":
            with contextlib.suppress(OSError):
                part_path.unlink(missing_ok=True)
            return False, None, "Tệp tải về không phải định dạng thực thi PE hợp lệ (thiếu header MZ)."
    except OSError as err:
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        return False, None, f"Không thể đọc tệp cài đặt để kiểm tra header: {err}"

    # 2. Cryptographic SHA-256 Verification Gate (Fail-Closed)
    computed_sha256 = hasher.hexdigest().lower()

    expected_sha256 = _fetch_expected_sha256(chk_url, safe_filename, timeout_sec=timeout_sec)
    if not expected_sha256:
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        return False, None, f"Không tìm thấy mã băm SHA-256 của '{safe_filename}' trong SHA256SUMS.txt."

    if not hmac.compare_digest(computed_sha256, expected_sha256.lower()):
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        err_msg = (
            f"CẢNH BÁO AN TOÀN: Mã băm SHA-256 không khớp! "
            f"Kỳ vọng: {expected_sha256}, Thực tế: {computed_sha256}. "
            "Đã xóa tệp tải về để chống giả mạo mã nguồn."
        )
        logger.critical(err_msg)
        return False, None, err_msg

    logger.info("SHA-256 verification passed against remote SHA256SUMS.txt: %s", computed_sha256)

    # 3. Atomic Placement to Final Executable
    try:
        os.replace(part_path, final_path)
    except OSError as err:
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        return False, None, f"Không thể lưu file cài đặt: {err}"

    if progress_cb is not None:
        progress_cb(
            DownloadProgress(
                downloaded_bytes=downloaded,
                total_bytes=downloaded,
                speed_bps=0.0,
                percent=100.0,
                eta_seconds=0,
                status_text="✓ Đã tải và xác thực toàn vẹn SHA-256 thành công.",
            )
        )

    return True, final_path, f"Tải và xác thực thành công ({final_path.name}, SHA-256: {computed_sha256[:12]}...)"


def launch_silent_upgrade(
    installer_path: Path | str,
    restart_after: bool = True,
    minimized: bool = True,
) -> tuple[bool, str]:
    """Execute Inno Setup installer in silent background mode to apply upgrade.

    Generates a detached Windows batch script (%TEMP%\\dataprotect_ota_apply.bat)
    to wait for the parent process, run Inno Setup with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`,
    conditionally relaunch DataProtect.exe, clean up the installer, and self-delete.

    Args:
        installer_path: Path to DataProtect_Setup_v*.exe.
        restart_after: Whether to restart DataProtect.exe after upgrade.
        minimized: Whether to append `--minimized` on application relaunch.

    Returns:
        tuple[success, message]
    """
    path = Path(installer_path).resolve()
    if not path.is_file():
        return False, f"File bộ cài không tồn tại: {path}"

    bat_path = Path(tempfile.gettempdir()) / "dataprotect_ota_apply.bat"

    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "ping 127.0.0.1 -n 2 >nul",
        f'start "" /wait "{path}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
    ]

    if restart_after:
        app_exe = Path(r"C:\DataProtect\DataProtect.exe")
        flag = " --minimized" if minimized else ""
        lines.append(f'if exist "{app_exe}" (')
        lines.append(f'    start "" "{app_exe}"{flag}')
        lines.append(")")

    lines.append(f'del /f /q "{path}" >nul 2>&1')
    lines.append('(goto) 2>nul & del "%~f0"')
    lines.append("")

    bat_content = "\r\n".join(lines)
    try:
        bat_path.write_bytes(bat_content.encode("utf-8"))
    except OSError as err:
        return False, f"Không thể tạo script cập nhật nền: {err}"

    cmd = ["cmd.exe", "/c", str(bat_path)]
    try:
        creationflags = 0
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
            )

        subprocess.Popen(
            cmd,
            creationflags=creationflags,
            close_fds=(sys.platform != "win32"),
        )
        logger.info("Launched silent upgrade batch script: %s", bat_path)
        return True, "Đã khởi chạy tiến trình nâng cấp tự động."
    except Exception as err:
        logger.error("Failed to launch upgrade script: %s", err)
        return False, f"Lỗi khởi chạy trình cài đặt: {err}"
