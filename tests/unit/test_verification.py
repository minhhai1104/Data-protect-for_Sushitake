"""Unit tests for TwoLayerIntegrityGate verification service."""

import hashlib
import time
from unittest.mock import MagicMock

import pytest

from src.domain.models import RemoteFileStat, SourceFileSnapshot
from src.domain.protocols import StorageAdapter
from src.services.verification import TwoLayerIntegrityGate


@pytest.fixture
def mock_storage():
    """Fixture providing a mock StorageAdapter."""
    adapter = MagicMock(spec=StorageAdapter)
    return adapter


@pytest.mark.unit
def test_verification_gate_success(tmp_path, mock_storage):
    """Verify 100% pass when size and SHA-256 match and source is unmodified."""
    test_file = tmp_path / "valid.txt"
    content = b"TwoLayerIntegrityGate testing content 12345"
    test_file.write_bytes(content)
    expected_sha256 = hashlib.sha256(content).hexdigest()

    stat_info = test_file.stat()
    snapshot = SourceFileSnapshot(
        source_path=str(test_file),
        relative_path="valid.txt",
        size_bytes=len(content),
        mtime_ns=stat_info.st_mtime_ns,
        sha256_hex=expected_sha256,
    )

    mock_storage.stat_file.return_value = RemoteFileStat(
        remote_path="/volume1/backup/valid.txt",
        exists=True,
        size_bytes=len(content),
        mtime_epoch=float(stat_info.st_mtime),
    )
    mock_storage.compute_remote_sha256.return_value = expected_sha256

    gate = TwoLayerIntegrityGate(mock_storage)
    result = gate.verify_file(
        source_snapshot=snapshot,
        source_sha256=expected_sha256,
        remote_path="/volume1/backup/valid.txt",
    )

    assert result.passed is True
    assert result.size_matched is True
    assert result.sha256_matched is True
    assert result.source_unmodified is True
    assert result.failure_reason is None


@pytest.mark.unit
def test_verification_layer1_size_mismatch(tmp_path, mock_storage):
    """Verify Layer 1 fails when remote file size differs from source snapshot."""
    test_file = tmp_path / "truncated.txt"
    content = b"original source data"
    test_file.write_bytes(content)
    stat_info = test_file.stat()
    snapshot = SourceFileSnapshot(
        source_path=str(test_file),
        relative_path="truncated.txt",
        size_bytes=len(content),
        mtime_ns=stat_info.st_mtime_ns,
    )

    # Remote file has smaller size (truncated during network drop)
    mock_storage.stat_file.return_value = RemoteFileStat(
        remote_path="/volume1/backup/truncated.txt",
        exists=True,
        size_bytes=len(content) - 5,
    )

    gate = TwoLayerIntegrityGate(mock_storage)
    result = gate.verify_file(
        source_snapshot=snapshot,
        source_sha256="abc123",
        remote_path="/volume1/backup/truncated.txt",
    )

    assert result.passed is False
    assert result.size_matched is False
    assert "Layer 1 size mismatch" in (result.failure_reason or "")
    # Remote SHA-256 should not even be called if Layer 1 fails
    mock_storage.compute_remote_sha256.assert_not_called()


@pytest.mark.unit
def test_verification_layer2_hash_mismatch(tmp_path, mock_storage):
    """Verify Layer 2 fails when remote SHA-256 differs from source hash (bit rot / corruption)."""
    test_file = tmp_path / "corrupted.txt"
    content = b"clean uncorrupted data"
    test_file.write_bytes(content)
    stat_info = test_file.stat()
    snapshot = SourceFileSnapshot(
        source_path=str(test_file),
        relative_path="corrupted.txt",
        size_bytes=len(content),
        mtime_ns=stat_info.st_mtime_ns,
    )

    mock_storage.stat_file.return_value = RemoteFileStat(
        remote_path="/volume1/backup/corrupted.txt",
        exists=True,
        size_bytes=len(content),
    )
    # Remote file has same length but different hash
    mock_storage.compute_remote_sha256.return_value = "0000000000000000000000000000000000000000000000000000000000000000"

    gate = TwoLayerIntegrityGate(mock_storage)
    result = gate.verify_file(
        source_snapshot=snapshot,
        source_sha256="1111111111111111111111111111111111111111111111111111111111111111",
        remote_path="/volume1/backup/corrupted.txt",
    )

    assert result.passed is False
    assert result.size_matched is True
    assert result.sha256_matched is False
    assert "Layer 2 SHA-256 mismatch" in (result.failure_reason or "")


@pytest.mark.unit
def test_verification_layer3_concurrent_modification(tmp_path, mock_storage):
    """Verify Layer 3 fails if local source file was modified concurrently during backup."""
    test_file = tmp_path / "concurrent.txt"
    test_file.write_bytes(b"initial data")
    stat_old = test_file.stat()

    snapshot = SourceFileSnapshot(
        source_path=str(test_file),
        relative_path="concurrent.txt",
        size_bytes=stat_old.st_size,
        mtime_ns=stat_old.st_mtime_ns,
    )

    dummy_hash = "abcdef0123456789" * 4
    mock_storage.stat_file.return_value = RemoteFileStat(
        remote_path="/volume1/backup/concurrent.txt",
        exists=True,
        size_bytes=stat_old.st_size,
    )
    mock_storage.compute_remote_sha256.return_value = dummy_hash

    # Concurrently append to source file on PC
    time.sleep(0.01)
    test_file.write_bytes(b"initial data modified with extra bytes")

    gate = TwoLayerIntegrityGate(mock_storage)
    result = gate.verify_file(
        source_snapshot=snapshot,
        source_sha256=dummy_hash,
        remote_path="/volume1/backup/concurrent.txt",
    )

    assert result.passed is False
    assert result.source_unmodified is False
    assert "snapshot guard" in (result.failure_reason or "")
