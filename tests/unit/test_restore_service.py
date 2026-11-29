"""Unit tests for RestoreService with Path Traversal guards and SHA-256 verification."""

import hashlib
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.domain.exceptions import (
    ChecksumMismatchError,
    PathTraversalSecurityError,
    VerificationFailedError,
)
from src.domain.protocols import StorageAdapter
from src.services.restore_service import (
    RestoreCancelledError,
    RestoreItem,
    RestoreProgressEvent,
    RestoreService,
)


@pytest.fixture
def mock_storage():
    """Fixture providing a mock StorageAdapter."""
    adapter = MagicMock(spec=StorageAdapter)
    return adapter


@pytest.mark.unit
def test_restore_file_success(tmp_path, mock_storage):
    """Test restoring a single file successfully with matching SHA-256 and size."""
    target_dir = tmp_path / "restored_pc"
    target_dir.mkdir()

    content = b"Restored file content for 1-Click Restore verification 123456"
    expected_hash = hashlib.sha256(content).hexdigest()
    expected_size = len(content)

    def fake_download(remote_path, local_staging_path, chunk_size, on_chunk_received=None):
        # Simulate writing staging file
        Path(local_staging_path).write_bytes(content)
        if on_chunk_received:
            on_chunk_received(len(content))
        return expected_hash

    mock_storage.download_stream.side_effect = fake_download

    service = RestoreService(storage_adapter=mock_storage)
    restored_path = service.restore_file(
        remote_path="/volume1/share/docs/file.txt",
        relative_path="docs/file.txt",
        target_local_dir=target_dir,
        expected_sha256=expected_hash,
        expected_size=expected_size,
    )

    assert restored_path.exists()
    assert restored_path.read_bytes() == content
    assert restored_path == target_dir / "docs" / "file.txt"
    # Ensure no leftover staging files exist
    staging_files = list((target_dir / "docs").glob("*.part.restore*"))
    assert len(staging_files) == 0


@pytest.mark.unit
def test_restore_file_path_traversal_blocked(tmp_path, mock_storage):
    """Test that Path Traversal relative paths raise PathTraversalSecurityError and abort."""
    target_dir = tmp_path / "safe_dir"
    target_dir.mkdir()

    service = RestoreService(storage_adapter=mock_storage)

    # Attempt directory traversal out of safe_dir
    with pytest.raises(PathTraversalSecurityError):
        service.restore_file(
            remote_path="/volume1/share/secret.txt",
            relative_path="../../windows/system32/cmd.exe",
            target_local_dir=target_dir,
        )

    # Confirm download_stream was never called
    mock_storage.download_stream.assert_not_called()


@pytest.mark.unit
def test_restore_file_sha256_mismatch_cleans_staging(tmp_path, mock_storage):
    """Test that checksum mismatch raises ChecksumMismatchError and deletes staging file."""
    target_dir = tmp_path / "restored"
    target_dir.mkdir()

    actual_content = b"Corrupted content from network glitch"
    actual_hash = hashlib.sha256(actual_content).hexdigest()
    expected_hash = "0000000000000000000000000000000000000000000000000000000000000000"

    def fake_download(remote_path, local_staging_path, chunk_size, on_chunk_received=None):
        Path(local_staging_path).write_bytes(actual_content)
        return actual_hash

    mock_storage.download_stream.side_effect = fake_download

    service = RestoreService(storage_adapter=mock_storage)

    with pytest.raises(ChecksumMismatchError) as exc_info:
        service.restore_file(
            remote_path="/volume1/share/photo.jpg",
            relative_path="photo.jpg",
            target_local_dir=target_dir,
            expected_sha256=expected_hash,
        )

    assert "SHA-256 mismatch" in str(exc_info.value)
    # Target file should not have been finalized
    assert not (target_dir / "photo.jpg").exists()
    # Staging file must have been cleaned up
    assert len(list(target_dir.glob("*.part.restore*"))) == 0


@pytest.mark.unit
def test_restore_file_size_mismatch_cleans_staging(tmp_path, mock_storage):
    """Test that size mismatch raises VerificationFailedError and removes staging file."""
    target_dir = tmp_path / "restored"
    target_dir.mkdir()

    content = b"Truncated content"
    expected_hash = hashlib.sha256(content).hexdigest()

    def fake_download(remote_path, local_staging_path, chunk_size, on_chunk_received=None):
        Path(local_staging_path).write_bytes(content)
        return expected_hash

    mock_storage.download_stream.side_effect = fake_download

    service = RestoreService(storage_adapter=mock_storage)

    with pytest.raises(VerificationFailedError) as exc_info:
        service.restore_file(
            remote_path="/volume1/share/archive.zip",
            relative_path="archive.zip",
            target_local_dir=target_dir,
            expected_sha256=expected_hash,
            expected_size=len(content) + 500,  # Expected larger
        )

    assert "size mismatch" in str(exc_info.value).lower()
    assert not (target_dir / "archive.zip").exists()
    assert len(list(target_dir.glob("*.part.restore*"))) == 0


@pytest.mark.unit
def test_restore_file_cancellation(tmp_path, mock_storage):
    """Test cancelling restore operation before/during download."""
    target_dir = tmp_path / "restored"
    target_dir.mkdir()

    service = RestoreService(storage_adapter=mock_storage)
    service.cancel()

    with pytest.raises(RestoreCancelledError):
        service.restore_file(
            remote_path="/volume1/share/bigfile.bin",
            relative_path="bigfile.bin",
            target_local_dir=target_dir,
        )


@pytest.mark.unit
def test_restore_batch_success(tmp_path, mock_storage):
    """Test restoring a batch of items with progress reporting."""
    target_dir = tmp_path / "restore_batch"
    target_dir.mkdir()

    items = [
        RestoreItem(remote_path="/share/file1.txt", relative_path="sub/file1.txt", expected_size=10),
        RestoreItem(remote_path="/share/file2.txt", relative_path="sub/file2.txt", expected_size=20),
    ]

    def fake_download(remote_path, local_staging_path, chunk_size, on_chunk_received=None):
        size = 10 if "file1" in remote_path else 20
        data = b"X" * size
        Path(local_staging_path).write_bytes(data)
        if on_chunk_received:
            on_chunk_received(len(data))
        return hashlib.sha256(data).hexdigest()

    mock_storage.download_stream.side_effect = fake_download

    progress_events: list[RestoreProgressEvent] = []
    service = RestoreService(
        storage_adapter=mock_storage,
        on_progress=lambda evt: progress_events.append(evt),
    )

    report = service.restore_batch(items, target_local_dir=target_dir)

    assert report.total_files == 2
    assert report.restored_files == 2
    assert report.failed_files == 0
    assert len(report.errors) == 0
    assert (target_dir / "sub" / "file1.txt").exists()
    assert (target_dir / "sub" / "file2.txt").exists()
    assert len(progress_events) > 0
    assert progress_events[-1].status == "COMPLETED"


@pytest.mark.unit
def test_restore_batch_partial_failure(tmp_path, mock_storage):
    """Test batch restore when one file fails, remaining files still proceed."""
    target_dir = tmp_path / "partial"
    target_dir.mkdir()

    items = [
        RestoreItem(remote_path="/share/good.txt", relative_path="good.txt", expected_size=5),
        RestoreItem(remote_path="/share/bad.txt", relative_path="bad.txt", expected_size=5),
    ]

    def fake_download(remote_path, local_staging_path, chunk_size, on_chunk_received=None):
        if "bad.txt" in remote_path:
            raise OSError("NAS disk read error")
        data = b"HELLO"
        Path(local_staging_path).write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    mock_storage.download_stream.side_effect = fake_download

    service = RestoreService(storage_adapter=mock_storage)
    report = service.restore_batch(items, target_local_dir=target_dir)

    assert report.total_files == 2
    assert report.restored_files == 1
    assert report.failed_files == 1
    assert len(report.errors) == 1
    assert (target_dir / "good.txt").exists()
    assert not (target_dir / "bad.txt").exists()
