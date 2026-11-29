"""Unit tests for StorageAdapter factory."""

from unittest.mock import patch

import pytest

from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.storage.factory import create_storage_adapter
from src.adapters.storage.ftp_nas import FtpStorageAdapter
from src.adapters.storage.sftp_nas import SftpStorageAdapter
from src.adapters.storage.smb_nas import SmbStorageAdapter
from src.domain.enums import ProtocolType
from src.domain.models import NasProfile


def _make_profile(protocol: ProtocolType) -> NasProfile:
    port_map = {
        ProtocolType.SMB: 445,
        ProtocolType.FTP: 21,
        ProtocolType.FTPS: 21,
        ProtocolType.SFTP: 22,
    }
    return NasProfile(
        profile_id=f"prof_{protocol.value.lower()}",
        name=f"Test {protocol.value}",
        protocol=protocol,
        host="192.168.1.50",
        port=port_map[protocol],
        username="backup_user",
        credential_key="cred_key",
        share_or_root="Backups",
    )


@pytest.mark.unit
def test_factory_creates_smb_adapter():
    """Factory creates SmbStorageAdapter for SMB protocol."""
    store = KeyringCredentialStore(fallback_vault_path=":memory:", force_fallback=True)
    profile = _make_profile(ProtocolType.SMB)

    adapter = create_storage_adapter(profile, credential_store=store, password="pw")

    assert isinstance(adapter, SmbStorageAdapter)
    assert adapter.profile == profile
    assert adapter._credential_store is store
    assert adapter._explicit_password == "pw"


@pytest.mark.unit
@pytest.mark.parametrize("protocol", [ProtocolType.FTP, ProtocolType.FTPS])
def test_factory_creates_ftp_adapter_for_ftp_and_ftps(protocol: ProtocolType):
    """Factory creates FtpStorageAdapter for both FTP and FTPS protocols."""
    store = KeyringCredentialStore(fallback_vault_path=":memory:", force_fallback=True)
    profile = _make_profile(protocol)

    adapter = create_storage_adapter(profile, credential_store=store, password="ftp_secret")

    assert isinstance(adapter, FtpStorageAdapter)
    assert adapter.profile.protocol == protocol
    assert adapter._credential_store is store
    assert adapter._explicit_password == "ftp_secret"


@pytest.mark.unit
def test_factory_creates_sftp_adapter():
    """Factory creates SftpStorageAdapter for SFTP protocol."""
    store = KeyringCredentialStore(fallback_vault_path=":memory:", force_fallback=True)
    profile = _make_profile(ProtocolType.SFTP)

    adapter = create_storage_adapter(profile, credential_store=store)

    assert isinstance(adapter, SftpStorageAdapter)
    assert adapter.profile == profile
    assert adapter._credential_store is store
    assert adapter._explicit_password is None


@pytest.mark.unit
def test_factory_defaults_to_keyring_credential_store():
    """Factory instantiates KeyringCredentialStore when credential_store is None."""
    profile = _make_profile(ProtocolType.SFTP)
    fake_store = KeyringCredentialStore(fallback_vault_path=":memory:", force_fallback=True)

    with patch(
        "src.adapters.storage.factory.KeyringCredentialStore",
        return_value=fake_store,
    ) as mock_cls:
        adapter = create_storage_adapter(profile)

    mock_cls.assert_called_once_with()
    assert isinstance(adapter, SftpStorageAdapter)
    assert adapter._credential_store is fake_store


@pytest.mark.unit
def test_factory_rejects_unsupported_protocol():
    """Factory raises ValueError when given an unsupported protocol value."""
    profile = NasProfile(
        profile_id="prof_bad",
        name="Invalid",
        protocol="WEBDAV",  # type: ignore[arg-type]
        host="nas.local",
        port=5005,
        username="u",
        credential_key="k",
        share_or_root="/",
    )
    store = KeyringCredentialStore(fallback_vault_path=":memory:", force_fallback=True)

    with pytest.raises(ValueError, match="Unsupported storage protocol"):
        create_storage_adapter(profile, credential_store=store)
