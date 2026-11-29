"""Unit tests for local filesystem adapter on Windows."""

import sys
import tempfile
import time
from pathlib import Path

import pytest

from src.adapters.storage.local_fs import (
    clean_empty_directories,
    create_file_snapshot,
    has_file_modified,
    normalize_windows_path,
    safe_delete_file,
    validate_safe_relative_path,
)
from src.domain.exceptions import PathTraversalSecurityError


def test_normalize_windows_path():
    # Standard short path
    short_path = "C:/Users/test/Documents/file.txt"
    norm = normalize_windows_path(short_path)
    if sys.platform == "win32":
        assert norm.startswith("C:\\")
        assert "/" not in norm

    # Long path > 240 chars
    long_dir = "C:\\" + ("very_long_directory_name_sample_" * 10)
    long_file = long_dir + "\\file.txt"
    assert len(long_file) > 240
    norm_long = normalize_windows_path(long_file)
    if sys.platform == "win32":
        assert norm_long.startswith("\\\\?\\C:\\")

    # UNC path > 240 chars
    unc_path = "\\\\synology_nas\\backup_share\\" + ("nested_folder_name_" * 15) + "\\file.bin"
    assert len(unc_path) > 240
    norm_unc = normalize_windows_path(unc_path)
    if sys.platform == "win32":
        assert norm_unc.startswith("\\\\?\\UNC\\synology_nas\\backup_share\\")


def test_validate_safe_relative_path():
    base = Path(tempfile.gettempdir()).resolve()

    # Valid subpaths
    safe_target = validate_safe_relative_path(base, "folder/subfolder/file.txt")
    assert str(safe_target).startswith(str(base))

    # Path traversal exploits
    with pytest.raises(PathTraversalSecurityError):
        validate_safe_relative_path(base, "../../Windows/System32/calc.exe")

    with pytest.raises(PathTraversalSecurityError):
        validate_safe_relative_path(base, "..\\..\\etc\\passwd")


def test_create_file_snapshot_and_modification_detection(tmp_path: Path):
    test_file = tmp_path / "document.txt"
    test_file.write_text("Version 1 content", encoding="utf-8")

    snapshot = create_file_snapshot(test_file, base_dir=tmp_path, compute_hash=True)
    assert snapshot.relative_path == "document.txt"
    assert snapshot.size_bytes == len("Version 1 content")
    assert snapshot.sha256_hex is not None
    assert has_file_modified(snapshot) is False

    # Simulate user modifying file after upload starts
    time.sleep(0.05)
    test_file.write_text("Version 2 modified content", encoding="utf-8")

    assert has_file_modified(snapshot) is True


def test_safe_delete_permanent(tmp_path: Path):
    test_file = tmp_path / "temp_to_delete.txt"
    test_file.write_text("Disposable", encoding="utf-8")
    assert test_file.exists()

    result = safe_delete_file(test_file, permanent=True)
    assert result is True
    assert not test_file.exists()


def test_clean_empty_directories(tmp_path: Path):
    root = tmp_path / "backup_root"
    nested = root / "level1" / "level2" / "level3"
    nested.mkdir(parents=True)

    test_file = nested / "file.txt"
    test_file.write_text("hello", encoding="utf-8")

    # Delete the file
    test_file.unlink()

    # Prune empty directories up to root
    removed = clean_empty_directories(nested, root)
    assert removed == 3
    assert root.exists()
    assert not (root / "level1").exists()
