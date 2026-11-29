"""Adapters layer: storage, persistence, security, and OS integrations.

Pure Python adapters adhering to domain protocols. No GUI dependencies.
"""

from .persistence import SqliteCatalogRepository, SqliteDatabase
from .security import DEFAULT_SERVICE_NAME, KeyringCredentialStore
from .storage import (
    DEFAULT_CHUNK_SIZE,
    calculate_eta,
    clean_empty_directories,
    compute_file_sha256,
    compute_stream_sha256,
    create_file_snapshot,
    format_bytes,
    format_speed,
    has_file_modified,
    normalize_windows_path,
    safe_delete_file,
    validate_safe_relative_path,
)

__all__ = [
    # Storage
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
    "clean_empty_directories",
    # Persistence
    "SqliteDatabase",
    "SqliteCatalogRepository",
    # Security
    "KeyringCredentialStore",
    "DEFAULT_SERVICE_NAME",
]
