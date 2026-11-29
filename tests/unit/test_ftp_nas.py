"""Unit tests for FtpStorageAdapter."""

import ftplib
import io
from unittest.mock import MagicMock, patch

import pytest

from src.adapters.storage.ftp_nas import FtpStorageAdapter
from src.domain.enums import ProtocolType
from src.domain.exceptions import (
    NasAuthenticationError,
)
from src.domain.models import NasProfile


@pytest.fixture
def ftp_profile():
    return NasProfile(
        profile_id="prof_ftp",
        name="Synology FTP",
        protocol=ProtocolType.FTP,
        host="192.168.1.50",
        port=21,
        username="ftpuser",
        credential_key="ftpuser_key",
        share_or_root="/volume1/backups",
        timeout_sec=5,
        passive_mode=True,
    )


@pytest.fixture
def ftps_profile():
    return NasProfile(
        profile_id="prof_ftps",
        name="Synology FTPS",
        protocol=ProtocolType.FTPS,
        host="192.168.1.50",
        port=21,
        username="ftpsuser",
        credential_key="ftpsuser_key",
        share_or_root="/volume1/backups",
        timeout_sec=5,
        passive_mode=True,
    )


@pytest.mark.unit
def test_ftp_connect_success(ftp_profile):
    """Verify FTP connection, login, utf-8 and passive mode activation."""
    adapter = FtpStorageAdapter(ftp_profile, password="ftp_pass")

    with patch("ftplib.FTP") as mock_ftp_cls:
        mock_ftp = MagicMock()
        mock_ftp_cls.return_value = mock_ftp

        adapter.connect()
        assert adapter._ftp is not None
        mock_ftp.connect.assert_called_with(host="192.168.1.50", port=21, timeout=5.0)
        mock_ftp.login.assert_called_with(user="ftpuser", passwd="ftp_pass")
        mock_ftp.set_pasv.assert_called_with(True)
        assert mock_ftp.encoding == "utf-8"

        adapter.disconnect()
        mock_ftp.quit.assert_called_once()


@pytest.mark.unit
def test_ftps_explicit_tls(ftps_profile):
    """Verify FTPS uses FTP_TLS and calls prot_p() for secure data channel."""
    adapter = FtpStorageAdapter(ftps_profile, password="ftps_pass")

    with patch("ftplib.FTP_TLS") as mock_tls_cls:
        mock_tls = MagicMock()
        mock_tls_cls.return_value = mock_tls

        adapter.connect()
        mock_tls.prot_p.assert_called_once()
        adapter.disconnect()


@pytest.mark.unit
def test_ftp_auth_failure(ftp_profile):
    """Verify 530 error_perm is converted to NasAuthenticationError."""
    adapter = FtpStorageAdapter(ftp_profile, password="wrong")

    with patch("ftplib.FTP") as mock_ftp_cls:
        mock_ftp = MagicMock()
        mock_ftp.login.side_effect = ftplib.error_perm("530 Login incorrect.")
        mock_ftp_cls.return_value = mock_ftp

        with pytest.raises(NasAuthenticationError):
            adapter.connect()


@pytest.mark.unit
def test_ftp_stat_file(ftp_profile):
    """Verify stat_file queries size and MDTM."""
    adapter = FtpStorageAdapter(ftp_profile, password="pass")
    mock_ftp = MagicMock()
    adapter._ftp = mock_ftp

    mock_ftp.size.return_value = 8192
    mock_ftp.sendcmd.return_value = "213 20261110090000"

    stat = adapter.stat_file("/volume1/backups/data.csv")
    assert stat.exists is True
    assert stat.size_bytes == 8192
    assert stat.mtime_epoch > 0

    # Non existent
    mock_ftp.size.side_effect = ftplib.error_perm("550 File not found")
    stat_none = adapter.stat_file("/volume1/backups/missing.csv")
    assert stat_none.exists is False


@pytest.mark.unit
def test_ftp_upload_and_download_stream(ftp_profile, tmp_path):
    """Verify upload_stream via storbinary and download_stream via retrbinary."""
    import hashlib
    adapter = FtpStorageAdapter(ftp_profile, password="pass")
    mock_ftp = MagicMock()
    adapter._ftp = mock_ftp

    data = b"Testing FTP chunked upload with single-pass SHA-256"
    expected_hash = hashlib.sha256(data).hexdigest()

    # Simulate storbinary reading from reader
    stored_data = bytearray()
    def mock_storbinary(cmd, fp, blocksize):
        while True:
            chunk = fp.read(blocksize)
            if not chunk:
                break
            stored_data.extend(chunk)

    mock_ftp.storbinary.side_effect = mock_storbinary

    sent_chunks = []
    digest = adapter.upload_stream(
        stream=io.BytesIO(data),
        remote_staging_path="/volume1/backups/file.part.1",
        expected_size=len(data),
        chunk_size=16,
        on_chunk_sent=lambda n: sent_chunks.append(n),
    )

    assert digest == expected_hash
    assert bytes(stored_data) == data
    assert sum(sent_chunks) == len(data)

    # Test download via retrbinary
    def mock_retrbinary(cmd, callback, blocksize):
        for i in range(0, len(data), blocksize):
            callback(data[i : i + blocksize])

    mock_ftp.retrbinary.side_effect = mock_retrbinary

    local_out = tmp_path / "ftp_restored.txt"
    recv_chunks = []
    dl_hash = adapter.download_stream(
        remote_path="/volume1/backups/file.txt",
        local_staging_path=str(local_out),
        chunk_size=16,
        on_chunk_received=lambda n: recv_chunks.append(n),
    )

    assert dl_hash == expected_hash
    assert local_out.read_bytes() == data
    assert sum(recv_chunks) == len(data)


@pytest.mark.unit
def test_ftp_atomic_rename_and_delete(ftp_profile):
    """Verify FTP rename with fallback and delete_file."""
    adapter = FtpStorageAdapter(ftp_profile, password="pass")
    mock_ftp = MagicMock()
    adapter._ftp = mock_ftp

    adapter.rename_atomic("/volume1/backups/file.part.1", "/volume1/backups/file.txt")
    mock_ftp.rename.assert_called_once()

    adapter.delete_file("/volume1/backups/file.txt")
    mock_ftp.delete.assert_called_once()
