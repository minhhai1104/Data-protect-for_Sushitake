"""Unit tests for FilterEngine service."""

from datetime import UTC, datetime, timedelta

import pytest

from src.domain.models import FilterRule
from src.services.filter_engine import FilterEngine


@pytest.mark.unit
def test_filter_engine_default_exclusions():
    """Verify default exclusion patterns for Windows/Office temp files and dev dirs."""
    rule = FilterRule()

    # Windows & Office temporary files
    assert not FilterEngine.should_backup_file("report.tmp", 100, 1000.0, rule)[0]
    assert not FilterEngine.should_backup_file("~$Doc.docx", 200, 1000.0, rule)[0]
    assert not FilterEngine.should_backup_file("Thumbs.db", 500, 1000.0, rule)[0]
    assert not FilterEngine.should_backup_file("desktop.ini", 300, 1000.0, rule)[0]
    assert not FilterEngine.should_backup_file("backup.part.run123", 400, 1000.0, rule)[0]

    # Subdirectory exclusions
    assert not FilterEngine.should_backup_file("project/.git/config", 50, 1000.0, rule)[0]
    assert not FilterEngine.should_backup_file("app/node_modules/express/index.js", 50, 1000.0, rule)[0]
    assert not FilterEngine.should_backup_file("src/__pycache__/core.cpython-313.pyc", 50, 1000.0, rule)[0]

    # Valid files
    assert FilterEngine.should_backup_file("financial_report.xlsx", 5000, 1000.0, rule)[0]
    assert FilterEngine.should_backup_file("document.pdf", 12000, 1000.0, rule)[0]


@pytest.mark.unit
def test_filter_engine_directory_pruning():
    """Verify directory pruning to skip unnecessary directory tree traversals."""
    rule = FilterRule()

    assert FilterEngine.is_directory_excluded(".git", rule)
    assert FilterEngine.is_directory_excluded("node_modules", rule)
    assert FilterEngine.is_directory_excluded("__pycache__", rule)
    assert not FilterEngine.is_directory_excluded("documents", rule)
    assert not FilterEngine.is_directory_excluded("my_photos", rule)


@pytest.mark.unit
def test_filter_engine_extension_whitelist():
    """Verify include_extensions filtering logic."""
    rule = FilterRule(include_extensions=(".pdf", "docx", ".XLSX"))

    ok1, _ = FilterEngine.should_backup_file("doc.pdf", 100, 1000.0, rule)
    ok2, _ = FilterEngine.should_backup_file("contract.DOCX", 100, 1000.0, rule)
    ok3, _ = FilterEngine.should_backup_file("sheet.xlsx", 100, 1000.0, rule)
    ok4, reason4 = FilterEngine.should_backup_file("photo.jpg", 100, 1000.0, rule)

    assert ok1 is True
    assert ok2 is True
    assert ok3 is True
    assert ok4 is False
    assert "not in allowed extensions" in reason4


@pytest.mark.unit
def test_filter_engine_older_than_days():
    """Verify older_than_days threshold filtering."""
    now_utc = datetime.now(UTC)
    ten_days_ago = (now_utc - timedelta(days=10)).timestamp()
    two_days_ago = (now_utc - timedelta(days=2)).timestamp()

    rule = FilterRule(older_than_days=7)

    # 10 days old should be backed up (older than 7 days)
    ok_old, _ = FilterEngine.should_backup_file("archive.zip", 100, ten_days_ago, rule, reference_time=now_utc)
    assert ok_old is True

    # 2 days old should be filtered out (too new)
    ok_new, reason_new = FilterEngine.should_backup_file("recent.zip", 100, two_days_ago, rule, reference_time=now_utc)
    assert ok_new is False
    assert "newer than 7 days" in reason_new


@pytest.mark.unit
def test_filter_engine_size_bounds():
    """Verify min_size_bytes and max_size_bytes bounds."""
    rule = FilterRule(min_size_bytes=1000, max_size_bytes=5000)

    # Below min
    ok_small, reason_small = FilterEngine.should_backup_file("tiny.txt", 500, 1000.0, rule)
    assert ok_small is False
    assert "below min_size_bytes" in reason_small

    # Above max
    ok_large, reason_large = FilterEngine.should_backup_file("huge.iso", 10000, 1000.0, rule)
    assert ok_large is False
    assert "exceeds max_size_bytes" in reason_large

    # Within bounds
    ok_valid, _ = FilterEngine.should_backup_file("normal.pdf", 3000, 1000.0, rule)
    assert ok_valid is True
