"""Unit tests for SourceCleanupService."""

import os
import time

import pytest

from src.domain.enums import CleanupMode
from src.domain.exceptions import (
    SourceFileModifiedError,
    VerificationFailedError,
)
from src.domain.models import (
    CleanupConfig,
    SourceFileSnapshot,
    VerificationResult,
)
from src.services.cleanup_service import SourceCleanupService


@pytest.fixture
def sample_snapshot(tmp_path):
    f = tmp_path / "data.txt"
    f.write_text("sample content for cleanup", encoding="utf-8")
    st = f.stat()
    return SourceFileSnapshot(
        source_path=str(f),
        relative_path="data.txt",
        size_bytes=st.st_size,
        mtime_ns=st.st_mtime_ns,
        sha256_hex="hash123",
    )


@pytest.fixture
def passed_verification():
    return VerificationResult(
        passed=True,
        size_matched=True,
        sha256_matched=True,
        source_unmodified=True,
        source_sha256="hash123",
        remote_sha256="hash123",
    )


@pytest.fixture
def failed_verification():
    return VerificationResult(
        passed=False,
        size_matched=False,
        sha256_matched=False,
        source_unmodified=True,
        source_sha256="hash123",
        remote_sha256="hash999",
        failure_reason="SHA mismatch",
    )


@pytest.mark.unit
def test_cleanup_mode_none_does_nothing(sample_snapshot, passed_verification):
    """When cleanup_mode == NONE, source file must be 100% untouched."""
    cfg = CleanupConfig(cleanup_mode=CleanupMode.NONE)
    deleted = SourceCleanupService.cleanup_source_file(
        source_snapshot=sample_snapshot,
        verification=passed_verification,
        cleanup_config=cfg,
    )
    assert deleted is False
    assert os.path.exists(sample_snapshot.source_path)


@pytest.mark.unit
def test_cleanup_refuses_when_verification_failed(sample_snapshot, failed_verification):
    """Zero Unverified Deletion invariant: raises VerificationFailedError if verification failed."""
    cfg = CleanupConfig(cleanup_mode=CleanupMode.PERMANENT_DELETE)
    with pytest.raises(VerificationFailedError):
        SourceCleanupService.cleanup_source_file(
            source_snapshot=sample_snapshot,
            verification=failed_verification,
            cleanup_config=cfg,
        )


@pytest.mark.unit
def test_cleanup_refuses_when_source_modified(sample_snapshot, passed_verification):
    """Raises SourceFileModifiedError if source file changed immediately before deletion."""
    cfg = CleanupConfig(cleanup_mode=CleanupMode.PERMANENT_DELETE)

    # Modify file after snapshot
    time.sleep(0.01)
    with open(sample_snapshot.source_path, "a", encoding="utf-8") as f:
        f.write("modified concurrently")

    with pytest.raises(SourceFileModifiedError):
        SourceCleanupService.cleanup_source_file(
            source_snapshot=sample_snapshot,
            verification=passed_verification,
            cleanup_config=cfg,
        )


@pytest.mark.unit
def test_cleanup_permanent_delete_success(sample_snapshot, passed_verification):
    """Permanently deletes verified source file from disk."""
    cfg = CleanupConfig(cleanup_mode=CleanupMode.PERMANENT_DELETE)
    deleted = SourceCleanupService.cleanup_source_file(
        source_snapshot=sample_snapshot,
        verification=passed_verification,
        cleanup_config=cfg,
    )
    assert deleted is True
    import os
    assert not os.path.exists(sample_snapshot.source_path)


@pytest.mark.unit
def test_cleanup_skeleton_retention_vs_pruning(tmp_path, passed_verification):
    """Verify keep_folder_structure True preserves empty skeleton, False prunes it."""
    root = tmp_path / "source_root"
    sub = root / "sub1" / "sub2"
    sub.mkdir(parents=True)
    f = sub / "test.txt"
    f.write_text("data", encoding="utf-8")
    st = f.stat()

    snap = SourceFileSnapshot(
        source_path=str(f),
        relative_path="sub1/sub2/test.txt",
        size_bytes=st.st_size,
        mtime_ns=st.st_mtime_ns,
    )

    # Keep skeleton
    cfg_keep = CleanupConfig(cleanup_mode=CleanupMode.PERMANENT_DELETE, keep_folder_structure=True)
    SourceCleanupService.cleanup_source_file(snap, passed_verification, cfg_keep, root_dir=root)
    assert sub.exists()

    # Re-create file and test prune skeleton
    f.write_text("data2", encoding="utf-8")
    st2 = f.stat()
    snap2 = SourceFileSnapshot(
        source_path=str(f),
        relative_path="sub1/sub2/test.txt",
        size_bytes=st2.st_size,
        mtime_ns=st2.st_mtime_ns,
    )

    cfg_prune = CleanupConfig(cleanup_mode=CleanupMode.PERMANENT_DELETE, keep_folder_structure=False)
    SourceCleanupService.cleanup_source_file(snap2, passed_verification, cfg_prune, root_dir=root)
    # Empty subdirectories should be pruned, root preserved
    assert root.exists()
    assert not sub.exists()
