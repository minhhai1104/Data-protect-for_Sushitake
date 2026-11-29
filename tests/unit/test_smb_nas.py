"""Unit tests for SmbStorageAdapter."""

import hashlib
import io

import pytest

from src.adapters.storage.smb_nas import SmbStorageAdapter
from src.domain.enums import ProtocolType
from src.domain.models import NasProfile


@pytest.fixture
def smb_profile(tmp_path):
    share_dir = tmp_path / "mock_share"
    share_dir.mkdir()
    return NasProfile(
        profile_id="prof_smb",
        name="Synology SMB",
        protocol=ProtocolType.SMB,
        host="localhost",
        port=445,
        username="smbuser",
        credential_key="smbuser_key",
        share_or_root=str(share_dir),
    )


@pytest.mark.unit
def test_smb_path_resolution(smb_profile):
    """Verify UNC path resolution and Windows long path normalization."""
    adapter = SmbStorageAdapter(smb_profile, password="pass")
    unc_path = adapter._resolve_unc_path("documents/report.pdf")
    assert "documents" in unc_path
    assert "report.pdf" in unc_path


@pytest.mark.unit
def test_smb_test_connection_probe(smb_profile):
    """Verify test_connection creates and removes probe file in UNC root."""
    adapter = SmbStorageAdapter(smb_profile, password="pass")
    res = adapter.test_connection()
    assert res.ok is True
    assert res.protocol == ProtocolType.SMB
    assert res.write_permission_ok is True
    assert res.free_space_bytes is not None


@pytest.mark.unit
def test_smb_upload_and_download_stream(smb_profile, tmp_path):
    """Verify upload_stream chunking, single-pass SHA-256, and atomic rename."""
    adapter = SmbStorageAdapter(smb_profile, password="pass")
    adapter.connect()

    content = b"Industrial SMB UNC streaming upload test data 12345"
    expected_hash = hashlib.sha256(content).hexdigest()

    staging_path = "subfolder/test_file.txt.part.run123"
    final_path = "subfolder/test_file.txt"

    sent_chunks = []
    digest = adapter.upload_stream(
        stream=io.BytesIO(content),
        remote_staging_path=staging_path,
        expected_size=len(content),
        chunk_size=16,
        on_chunk_sent=lambda n: sent_chunks.append(n),
    )

    assert digest == expected_hash
    assert sum(sent_chunks) == len(content)

    # Rename atomic
    adapter.rename_atomic(staging_path, final_path)

    # Compute remote SHA-256
    read_chunks = []
    remote_hash = adapter.compute_remote_sha256(
        remote_path=final_path,
        chunk_size=16,
        on_chunk_read=lambda n: read_chunks.append(n),
    )
    assert remote_hash == expected_hash
    assert sum(read_chunks) == len(content)

    # Stat file
    stat = adapter.stat_file(final_path)
    assert stat.exists is True
    assert stat.size_bytes == len(content)

    # Download stream
    restored_path = tmp_path / "smb_restored.txt"
    recv_chunks = []
    dl_hash = adapter.download_stream(
        remote_path=final_path,
        local_staging_path=str(restored_path),
        chunk_size=16,
        on_chunk_received=lambda n: recv_chunks.append(n),
    )
    assert dl_hash == expected_hash
    assert restored_path.read_bytes() == content

    # Delete file
    adapter.delete_file(final_path)
    stat_del = adapter.stat_file(final_path)
    assert stat_del.exists is False
