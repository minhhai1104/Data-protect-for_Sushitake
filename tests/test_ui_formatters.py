"""Tests for UI formatters (MB/s, ETA, byte sizes, status badges)."""

from src.ui.viewmodels.formatters import (
    calculate_progress_ratio,
    format_bytes,
    format_eta,
    format_file_counter,
    format_percentage,
    format_speed,
    get_status_presentation,
    truncate_path,
)


def test_format_bytes() -> None:
    assert format_bytes(0) == "0 B"
    assert format_bytes(-50) == "0 B"
    assert format_bytes(512) == "512 B"
    assert format_bytes(1024) == "1.0 KB"
    assert format_bytes(1024 * 1024 * 45) == "45.0 MB"
    assert format_bytes(1024 * 1024 * 1024 * 3) == "3.0 GB"
    assert format_bytes(1024 * 1024 * 1024 * 1024 * 2) == "2.0 TB"


def test_format_speed() -> None:
    assert format_speed(0.0) == "0.0 MB/s"
    assert format_speed(-10.0) == "0.0 MB/s"
    # 50 KB/s
    assert "KB/s" in format_speed(50 * 1024)
    # 64.2 MB/s
    assert "MB/s" in format_speed(64.2 * 1024 * 1024)


def test_format_eta() -> None:
    assert format_eta(None) == "--:--"
    assert format_eta(0) == "--:--"
    assert format_eta(-5) == "--:--"
    assert format_eta(45) == "00m 45s"
    assert format_eta(84) == "01m 24s"
    assert format_eta(3665) == "01h 01m 05s"


def test_format_file_counter() -> None:
    assert format_file_counter(1420, 2050) == "1,420 / 2,050 tệp"
    assert format_file_counter(0, 0) == "0 / 0 tệp"


def test_calculate_progress_ratio_and_percentage() -> None:
    assert calculate_progress_ratio(0, 100) == 0.0
    assert calculate_progress_ratio(50, 100) == 0.5
    assert calculate_progress_ratio(100, 100) == 1.0
    assert calculate_progress_ratio(150, 100) == 1.0  # bounded
    assert calculate_progress_ratio(50, 0) == 0.0     # div by zero protection

    assert format_percentage(68, 100) == "68%"
    assert format_percentage(0, 0) == "0%"


def test_truncate_path() -> None:
    short_path = "C:/short/file.txt"
    assert truncate_path(short_path, 50) == short_path

    long_path = "C:/Users/administrator/AppData/Local/Packages/VeryLongDirectoryName/SomeSubFolder/file_document.docx"
    truncated = truncate_path(long_path, 40)
    assert len(truncated) <= 41
    assert "..." in truncated


def test_get_status_presentation() -> None:
    label, color = get_status_presentation("VERIFIED_OK")
    assert label == "Thành công"
    assert color == "#10B981"

    label, color = get_status_presentation("RUNNING")
    assert label == "Đang truyền"
    assert color == "#3B82F6"

    label, color = get_status_presentation("FAILED")
    assert label == "Lỗi"
    assert color == "#EF4444"
