"""Formatting utilities for UI telemetry, sizes, durations, and status badges.

Ensures clean, zero-jitter text formatting across all views and dialogs.
"""

import math
import time

from src.domain.enums import FileTransferStatus, UIState
from src.ui.theme.tokens import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_NEUTRAL,
    COLOR_SUCCESS,
    COLOR_WARNING,
)


def format_bytes(size_bytes: int) -> str:
    """Format an integer byte count into a human-readable string with units."""
    if size_bytes < 0:
        return "0 B"
    if size_bytes == 0:
        return "0 B"

    units = ("B", "KB", "MB", "GB", "TB", "PB")
    unit_idx = min(int(math.log(size_bytes, 1024)), len(units) - 1)
    scaled_val = size_bytes / (1024 ** unit_idx)

    if unit_idx == 0:
        return f"{int(scaled_val)} B"
    return f"{scaled_val:.1f} {units[unit_idx]}"


def format_speed(bytes_per_second: float) -> str:
    """Format transfer speed into a tabular-friendly MB/s or KB/s string."""
    if bytes_per_second <= 0:
        return "0.0 MB/s"

    mbps = bytes_per_second / (1024 * 1024)
    if mbps >= 0.1:
        return f"{mbps:.1f} MB/s"

    kbps = bytes_per_second / 1024
    return f"{kbps:.1f} KB/s"


def format_eta(seconds: int | None) -> str:
    """Format estimated time remaining into HH:MM:SS or MMm SSs format."""
    if seconds is None or seconds <= 0:
        return "--:--"

    if seconds >= 3600:
        hrs = seconds // 3600
        mins = (seconds % 3600) // 60
        secs = seconds % 60
        return f"{hrs:02d}h {mins:02d}m {secs:02d}s"

    mins = seconds // 60
    secs = seconds % 60
    return f"{mins:02d}m {secs:02d}s"


def format_file_counter(current: int, total: int) -> str:
    """Format processed vs total file counts with thousand separators."""
    return f"{current:,} / {total:,} tệp"


def calculate_progress_ratio(processed: int, total: int) -> float:
    """Calculate progress ratio bounded between 0.0 and 1.0 for progress bars."""
    if total <= 0:
        return 0.0
    return max(0.0, min(1.0, float(processed) / float(total)))


def format_percentage(processed: int, total: int) -> str:
    """Calculate progress percentage string (e.g. '68%')."""
    if total <= 0:
        return "0%"
    pct = int(calculate_progress_ratio(processed, total) * 100)
    return f"{pct}%"


def truncate_path(path: str, max_length: int = 55) -> str:
    """Truncate long file paths in the middle with ellipsis for compact UI display."""
    if len(path) <= max_length:
        return path
    half = (max_length - 3) // 2
    return f"{path[:half]}...{path[-half:]}"


def get_status_presentation(status: str) -> tuple[str, str]:
    """Return Vietnamese label and theme color for file/job statuses.

    Returns:
        (label_vi, hex_color)
    """
    status_upper = status.upper()

    if status_upper in (FileTransferStatus.VERIFIED_OK.value, "COMPLETED", "SUCCESS", "ONLINE"):
        return ("Thành công", COLOR_SUCCESS)
    if status_upper in (FileTransferStatus.UPLOADING.value, UIState.RUNNING.value, "RUNNING"):
        return ("Đang truyền", COLOR_INFO)
    if status_upper in (UIState.SCANNING.value, "SCANNING"):
        return ("Đang quét", COLOR_INFO)
    if status_upper in (FileTransferStatus.SKIPPED_UNCHANGED.value, "SKIPPED"):
        return ("Bỏ qua", COLOR_NEUTRAL)
    if status_upper in (FileTransferStatus.FILTERED_OUT.value, "FILTERED"):
        return ("Bị lọc", COLOR_NEUTRAL)
    if status_upper in (FileTransferStatus.SOURCE_DELETED.value, "DELETED"):
        return ("Đã dọn PC", COLOR_WARNING)
    if status_upper in (FileTransferStatus.SOURCE_KEPT_MODIFIED.value,):
        return ("Giữ lại (Đã sửa)", COLOR_WARNING)
    if status_upper in (FileTransferStatus.VERIFY_FAILED.value, FileTransferStatus.FAILED.value, UIState.ERROR.value, "ERROR"):
        return ("Lỗi", COLOR_DANGER)
    if status_upper in (UIState.IDLE.value, "IDLE", "PENDING"):
        return ("Sẵn sàng", COLOR_NEUTRAL)

    return (status, COLOR_NEUTRAL)


def format_relative_time_ms(ts_ms: int, now_ms: int | None = None) -> str:
    """Format an epoch timestamp (ms or s) as concise Vietnamese relative time."""
    if ts_ms <= 0:
        return "Chưa rõ"

    ts_norm_ms = ts_ms * 1000 if ts_ms < 10_000_000_000 else ts_ms
    ref_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    delta_sec = max(0, (ref_ms - ts_norm_ms) // 1000)

    if delta_sec < 15:
        return "Vừa xong"
    if delta_sec < 60:
        return f"{delta_sec} giây trước"
    if delta_sec < 3600:
        return f"{delta_sec // 60} phút trước"
    if delta_sec < 86400:
        return f"{delta_sec // 3600} giờ trước"
    return f"{delta_sec // 86400} ngày trước"

