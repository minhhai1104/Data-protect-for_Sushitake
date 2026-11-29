"""Storage Adapter Factory for creating multi-protocol NAS connectors.

Instantiates the concrete StorageAdapter implementation (SMB, FTP, FTPS, or SFTP)
for a given NasProfile while cleanly wiring CredentialStore injection without
introducing any UI layer dependencies.
"""

from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.storage.ftp_nas import FtpStorageAdapter
from src.adapters.storage.sftp_nas import SftpStorageAdapter
from src.adapters.storage.smb_nas import SmbStorageAdapter
from src.domain.enums import ProtocolType
from src.domain.models import NasProfile
from src.domain.protocols import CredentialStore, StorageAdapter


def create_storage_adapter(
    profile: NasProfile,
    credential_store: CredentialStore | None = None,
    password: str | None = None,
) -> StorageAdapter:
    """Create the appropriate StorageAdapter instance for a NAS profile.

    Args:
        profile: NasProfile specifying protocol, host, port, credentials, and share root.
        credential_store: Optional CredentialStore implementation. Defaults to a new
            KeyringCredentialStore() instance when None.
        password: Optional explicit password overriding credential_store lookup.

    Returns:
        Configured StorageAdapter matching profile.protocol.

    Raises:
        ValueError: If profile.protocol is unsupported.
    """
    store: CredentialStore = (
        credential_store if credential_store is not None else KeyringCredentialStore()
    )

    if profile.protocol == ProtocolType.SMB:
        return SmbStorageAdapter(profile=profile, password=password, credential_store=store)

    if profile.protocol in (ProtocolType.FTP, ProtocolType.FTPS):
        return FtpStorageAdapter(profile=profile, password=password, credential_store=store)

    if profile.protocol == ProtocolType.SFTP:
        return SftpStorageAdapter(profile=profile, password=password, credential_store=store)

    raise ValueError(f"Unsupported storage protocol: {profile.protocol!r}")
