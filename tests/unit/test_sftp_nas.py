"""Unit tests for SftpStorageAdapter using mocked Paramiko."""

import io
from unittest.mock import MagicMock, patch

import paramiko
import pytest

from src.adapters.storage.sftp_nas import SftpStorageAdapter
from src.domain.enums import ProtocolType
from src.domain.exceptions import (
    NasAuthenticationError,
    NasConnectionError,
)
from src.domain.models import NasProfile


@pytest.fixture
def sftp_profile():
    return NasProfile(
        profile_id="prof_sftp",
        name="Synology Home SFTP",
        protocol=ProtocolType.SFTP,
        host="192.168.1.50",
        port=22,
        username="admin",
        credential_key="synology_admin",
        share_or_root="/volume1/backups",
        timeout_sec=5,
    )


@pytest.mark.unit
def test_sftp_connect_success(sftp_profile):
    """Verify clean SFTP connection and open_sftp invocation."""
    adapter = SftpStorageAdapter(sftp_profile, password="secret_password")

    with patch("paramiko.SSHClient") as mock_ssh_cls:
        mock_ssh = MagicMock()
        mock_sftp = MagicMock()
        mock_ssh_cls.return_value = mock_ssh
        mock_ssh.open_sftp.return_value = mock_sftp

        adapter.connect()
        assert adapter.is_connected() is True
        mock_ssh.connect.assert_called_once()
        mock_ssh.open_sftp.assert_called_once()

        adapter.disconnect()
        assert adapter.is_connected() is False
        mock_sftp.close.assert_called_once()
        mock_ssh.close.assert_called_once()


@pytest.mark.unit
def test_sftp_connect_auth_failure(sftp_profile):
    """Verify paramiko.AuthenticationException is converted to NasAuthenticationError."""
    adapter = SftpStorageAdapter(sftp_profile, password="wrong_password")

    with patch("paramiko.SSHClient") as mock_ssh_cls:
        mock_ssh = MagicMock()
        mock_ssh.connect.side_effect = paramiko.AuthenticationException("Auth fail")
        mock_ssh_cls.return_value = mock_ssh

        with pytest.raises(NasAuthenticationError):
            adapter.connect()


@pytest.mark.unit
def test_sftp_connect_timeout(sftp_profile):
    """Verify socket timeout is converted to NasConnectionError."""
    adapter = SftpStorageAdapter(sftp_profile, password="pass")

    with patch("paramiko.SSHClient") as mock_ssh_cls:
        mock_ssh = MagicMock()
        mock_ssh.connect.side_effect = TimeoutError("timed out")
        mock_ssh_cls.return_value = mock_ssh

        with pytest.raises(NasConnectionError):
            adapter.connect()


@pytest.mark.unit
def test_sftp_test_connection_probe(sftp_profile):
    """Verify test_connection checks root, writes and deletes probe, and queries statvfs."""
    adapter = SftpStorageAdapter(sftp_profile, password="pass")

    with patch.object(adapter, "connect"):
        mock_sftp = MagicMock()
        adapter._sftp_client = mock_sftp
        adapter._ssh_client = MagicMock()

        # Mock probe write
        mock_probe_file = MagicMock()
        mock_sftp.file.return_value.__enter__.return_value = mock_probe_file

        mock_probe_stat = MagicMock()
        mock_probe_stat.st_size = 22
        mock_sftp.stat.return_value = mock_probe_stat

        # Mock statvfs
        mock_vfs = MagicMock()
        mock_vfs.f_frsize = 4096
        mock_vfs.f_bavail = 1000000
        mock_sftp.statvfs.return_value = mock_vfs

        result = adapter.test_connection()
        assert result.ok is True
        assert result.protocol == ProtocolType.SFTP
        assert result.write_permission_ok is True
        assert result.free_space_bytes == 4096 * 1000000


@pytest.mark.unit
def test_sftp_stat_file(sftp_profile):
    """Verify stat_file returns RemoteFileStat with exists=True or False."""
    adapter = SftpStorageAdapter(sftp_profile, password="pass")
    mock_sftp = MagicMock()
    adapter._sftp_client = mock_sftp
    adapter._ssh_client = MagicMock()

    # Existing file
    st_mock = MagicMock()
    st_mock.st_size = 1234
    st_mock.st_mtime = 1700000000
    mock_sftp.stat.return_value = st_mock

    res = adapter.stat_file("/volume1/backups/doc.pdf")
    assert res.exists is True
    assert res.size_bytes == 1234
    assert res.mtime_epoch == 1700000000.0

    # Non-existent file
    mock_sftp.stat.side_effect = OSError("No such file")
    res_none = adapter.stat_file("/volume1/backups/missing.txt")
    assert res_none.exists is False
    assert res_none.size_bytes == 0


@pytest.mark.unit
def test_sftp_upload_and_download_stream(sftp_profile, tmp_path):
    """Verify upload_stream chunking, single-pass SHA-256 and download_stream."""
    import hashlib
    adapter = SftpStorageAdapter(sftp_profile, password="pass")
    mock_sftp = MagicMock()
    adapter._sftp_client = mock_sftp
    adapter._ssh_client = MagicMock()

    data = b"SFTP stream chunk test data payload 12345"
    expected_hash = hashlib.sha256(data).hexdigest()

    # Mock remote file buffer
    remote_buf = io.BytesIO()
    mock_file = MagicMock()
    mock_file.write.side_effect = remote_buf.write
    mock_sftp.file.return_value.__enter__.return_value = mock_file

    sent_chunks = []
    digest = adapter.upload_stream(
        stream=io.BytesIO(data),
        remote_staging_path="/volume1/backups/test.part.1",
        expected_size=len(data),
        chunk_size=10,
        on_chunk_sent=lambda n: sent_chunks.append(n),
    )

    assert digest == expected_hash
    assert sum(sent_chunks) == len(data)

    # Test download
    remote_buf.seek(0)
    mock_file_read = MagicMock()
    mock_file_read.read.side_effect = remote_buf.read
    mock_sftp.file.return_value.__enter__.return_value = mock_file_read

    local_out = tmp_path / "restored.txt"
    recv_chunks = []
    dl_hash = adapter.download_stream(
        remote_path="/volume1/backups/test.txt",
        local_staging_path=str(local_out),
        chunk_size=10,
        on_chunk_received=lambda n: recv_chunks.append(n),
    )

    assert dl_hash == expected_hash
    assert local_out.read_bytes() == data
    assert sum(recv_chunks) == len(data)


@pytest.mark.unit
def test_sftp_rename_atomic_and_delete(sftp_profile):
    """Verify atomic rename fallback and safe delete."""
    adapter = SftpStorageAdapter(sftp_profile, password="pass")
    mock_sftp = MagicMock()
    adapter._sftp_client = mock_sftp
    adapter._ssh_client = MagicMock()

    adapter.rename_atomic("/volume1/backups/file.part.1", "/volume1/backups/file.txt")
    assert mock_sftp.posix_rename.called or mock_sftp.rename.called

    adapter.delete_file("/volume1/backups/file.txt")
    mock_sftp.remove.assert_called_once()
