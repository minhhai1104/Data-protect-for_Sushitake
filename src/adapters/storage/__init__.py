"""Storage adapters and filesystem utilities."""

from .base import (
    DEFAULT_CHUNK_SIZE,
    calculate_eta,
    compute_file_sha256,
    compute_stream_sha256,
    format_bytes,
    format_speed,
)
from .factory import create_storage_adapter
from .ftp_nas import FtpStorageAdapter
from .local_fs import (
    clean_empty_directories,
    create_file_snapshot,
    has_file_modified,
    normalize_windows_path,
    safe_delete_file,
    safe_delete_permanent,
    safe_delete_to_recycle_bin,
    validate_safe_relative_path,
)
from .sftp_nas import SftpStorageAdapter
from .smb_nas import SmbStorageAdapter

__all__ = [
    "DEFAULT_CHUNK_SIZE",
    "compute_stream_sha256",
    "compute_file_sha256",
    "format_bytes",
    "format_speed",
    "calculate_eta",
    "normalize_windows_path",
    "validate_safe_relative_path",
    "create_file_snapshot",
    "has_file_modified",
    "safe_delete_file",
    "safe_delete_permanent",
    "safe_delete_to_recycle_bin",
    "clean_empty_directories",
    "FtpStorageAdapter",
    "SftpStorageAdapter",
    "SmbStorageAdapter",
    "create_storage_adapter",
]
