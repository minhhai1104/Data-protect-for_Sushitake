"""Shared storage and stream hashing utilities.

Provides chunked single-pass SHA-256 calculation (constant low-RAM footprint)
and human-readable byte/speed formatting utilities according to
docs/ARCHITECTURE_CONTRACT.md.
"""

import hashlib
from pathlib import Path
from typing import BinaryIO

from src.domain.exceptions import LockedFileError
from src.domain.protocols import ProgressCallback

DEFAULT_CHUNK_SIZE = 1024 * 1024  # 1 MB


def compute_stream_sha256(
    stream: BinaryIO,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    on_chunk_read: ProgressCallback | None = None,
) -> str:
    """Compute SHA-256 hex digest of a readable binary stream in chunks.

    Guarantees flat memory usage (< 100 MB RAM) regardless of stream/file size.

    Args:
        stream: Readable binary I/O stream.
        chunk_size: Size of read buffer in bytes (default 1 MB).
        on_chunk_read: Optional callback invoked with the number of bytes read.

    Returns:
        Hexadecimal SHA-256 digest string (lowercase 64 chars).
    """
    hasher = hashlib.sha256()
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        hasher.update(chunk)
        if on_chunk_read is not None:
            on_chunk_read(len(chunk))
    return hasher.hexdigest()


def compute_file_sha256(
    file_path: str | Path,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    on_chunk_read: ProgressCallback | None = None,
) -> str:
    """Compute SHA-256 hex digest of a local file in chunks.

    Args:
        file_path: Path to the target file.
        chunk_size: Size of read buffer in bytes.
        on_chunk_read: Optional callback invoked with the number of bytes read.

    Returns:
        Hexadecimal SHA-256 digest string.

    Raises:
        LockedFileError: If file is locked or access denied.
        FileNotFoundError: If file does not exist.
    """
    resolved = Path(file_path)
    try:
        with open(resolved, "rb") as f:
            return compute_stream_sha256(f, chunk_size=chunk_size, on_chunk_read=on_chunk_read)
    except PermissionError as exc:
        raise LockedFileError(
            message=f"Cannot access file for hash calculation: {resolved}",
            file_path=str(resolved),
            cause=exc,
        ) from exc


def format_bytes(bytes_val: int | float) -> str:
    """Format a byte count into a human-readable string (B, KB, MB, GB, TB, PB).

    Examples:
        format_bytes(512) -> "512 B"
        format_bytes(1048576) -> "1.00 MB"
        format_bytes(5368709120) -> "5.00 GB"
    """
    if bytes_val < 0:
        return f"-{format_bytes(-bytes_val)}"

    units = ("B", "KB", "MB", "GB", "TB", "PB")
    value = float(bytes_val)
    unit_index = 0

    while value >= 1024.0 and unit_index < len(units) - 1:
        value /= 1024.0
        unit_index += 1

    if unit_index == 0:
        return f"{int(value)} B"
    return f"{value:.2f} {units[unit_index]}"


def format_speed(bytes_per_sec: float) -> str:
    """Format transfer speed into human-readable string (e.g. '12.50 MB/s')."""
    if bytes_per_sec <= 0:
        return "0.00 B/s"
    return f"{format_bytes(bytes_per_sec)}/s"


def calculate_eta(remaining_bytes: int, bytes_per_sec: float) -> int | None:
    """Calculate estimated seconds remaining for a transfer.

    Returns:
        Remaining seconds rounded to integer, or None if speed is negligible or bytes <= 0.
    """
    if remaining_bytes <= 0:
        return 0
    if bytes_per_sec <= 0:
        return None
    return max(0, int(round(remaining_bytes / bytes_per_sec)))
