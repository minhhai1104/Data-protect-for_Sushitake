"""Local filesystem access adapter with Windows long-path and safety guards.

Handles Windows path normalization (\\?\\ and \\?\\UNC\\ prefixes for paths > 240 chars),
safe file snapshot creation, modification verification, and conditional deletion
according to docs/ARCHITECTURE_CONTRACT.md.
"""

import os
import sys
from pathlib import Path

try:
    import send2trash
except ImportError:
    send2trash = None

from src.adapters.storage.base import DEFAULT_CHUNK_SIZE, compute_file_sha256
from src.domain.exceptions import (
    LockedFileError,
    PathTraversalSecurityError,
)
from src.domain.models import SourceFileSnapshot

WINDOWS_MAX_PATH_THRESHOLD = 240


def normalize_windows_path(path: str | Path) -> str:
    """Normalize file path for Windows filesystem, handling long paths (> 240 chars).

    Automatically applies the extended-length prefixes:
    - '\\?\\' for standard drive paths (e.g. C:\\)
    - '\\?\\UNC\\' for network UNC paths (e.g. \\\\server\\share)

    Args:
        path: String or Path object.

    Returns:
        Normalized path string safe for Windows API operations.
    """
    raw_str = str(path).strip()
    if not raw_str:
        return raw_str

    # Convert POSIX forward slashes to Windows backslashes
    norm = raw_str.replace("/", "\\")

    # If not on Windows, return standard normalized absolute path
    if sys.platform != "win32":
        return os.path.abspath(raw_str)

    # Already has long-path extended prefix
    if norm.startswith(("\\\\?\\", "\\\\?\\UNC\\", "\\\\?\\unc\\")):
        return norm

    # Resolve to full absolute path first
    abs_path = os.path.abspath(norm)

    # If path exceeds safe threshold, apply Windows extended-length prefix
    if len(abs_path) > WINDOWS_MAX_PATH_THRESHOLD:
        if abs_path.startswith("\\\\"):
            # UNC path: \\server\share -> \\?\UNC\server\share
            return f"\\\\?\\UNC\\{abs_path[2:]}"
        else:
            # Drive letter path: C:\dir -> \\?\C:\dir
            return f"\\\\?\\{abs_path}"

    return abs_path


def validate_safe_relative_path(
    base_dir: str | Path,
    relative_path: str,
) -> Path:
    """Validate that relative_path does not escape base_dir (anti-path traversal).

    Args:
        base_dir: Absolute root directory.
        relative_path: Candidate relative path (from archive, remote NAS, etc.).

    Returns:
        Resolved absolute Path safe within base_dir.

    Raises:
        PathTraversalSecurityError: If candidate path escapes base_dir.
    """
    base = Path(base_dir).resolve()
    # Remove leading slashes to prevent root-anchoring
    clean_rel = relative_path.lstrip("/\\")
    target = (base / clean_rel).resolve()

    try:
        target.relative_to(base)
    except ValueError as exc:
        raise PathTraversalSecurityError(
            message=f"Path traversal exploit detected: '{relative_path}' escapes base directory '{base}'",
            attempted_path=str(target),
            base_dir=str(base),
        ) from exc

    return target


def create_file_snapshot(
    file_path: str | Path,
    base_dir: str | Path | None = None,
    compute_hash: bool = False,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> SourceFileSnapshot:
    """Capture a point-in-time snapshot of local file metadata.

    Args:
        file_path: Path to the target local file.
        base_dir: Base directory to compute relative_path against.
        compute_hash: Whether to compute SHA-256 immediately.
        chunk_size: Chunk size in bytes for hash computation.

    Returns:
        SourceFileSnapshot instance.

    Raises:
        LockedFileError: If file cannot be read or is locked by another process.
        FileNotFoundError: If file does not exist.
    """
    norm_path = normalize_windows_path(file_path)

    # Compute relative path
    if base_dir is not None:
        try:
            norm_base = normalize_windows_path(base_dir)
            # Use os.path.relpath for prefix compatibility
            rel_path = os.path.relpath(norm_path, norm_base).replace("\\", "/")
        except Exception:
            rel_path = Path(file_path).name
    else:
        rel_path = Path(file_path).name

    try:
        stat_info = os.stat(norm_path)
    except PermissionError as exc:
        raise LockedFileError(
            message=f"Source file is locked or access denied: {norm_path}",
            file_path=norm_path,
            cause=exc,
        ) from exc
    except OSError as exc:
        raise LockedFileError(
            message=f"OS error reading source file attributes: {norm_path} ({exc})",
            file_path=norm_path,
            cause=exc,
        ) from exc

    sha256_hex = None
    if compute_hash:
        sha256_hex = compute_file_sha256(norm_path, chunk_size=chunk_size)

    return SourceFileSnapshot(
        source_path=norm_path,
        relative_path=rel_path,
        size_bytes=stat_info.st_size,
        mtime_ns=stat_info.st_mtime_ns,
        sha256_hex=sha256_hex,
    )


def has_file_modified(snapshot: SourceFileSnapshot) -> bool:
    """Check if the source file on disk was modified compared to its earlier snapshot.

    Used by Step 5 of the Verify-Before-Delete workflow to ensure concurrent edits
    are never wiped out.

    Args:
        snapshot: The snapshot taken before backup upload started.

    Returns:
        True if file was modified, deleted, or inaccessible.
        False if file on disk strictly matches snapshot size and mtime_ns.
    """
    try:
        current_stat = os.stat(snapshot.source_path)
        if current_stat.st_size != snapshot.size_bytes:
            return True
        return current_stat.st_mtime_ns != snapshot.mtime_ns
    except (OSError, PermissionError):
        # If file disappeared or cannot be read, treat as modified/unsafe
        return True


def safe_delete_file(
    file_path: str | Path,
    permanent: bool = False,
) -> bool:
    """Delete a local file, either to the Windows Recycle Bin or permanently.

    Args:
        file_path: Path of the file to remove.
        permanent: True for permanent deletion, False for Recycle Bin.

    Returns:
        True if deletion succeeded.

    Raises:
        LockedFileError: If file is in use or permission denied.
        FileNotFoundError: If file no longer exists.
        RuntimeError: If Recycle Bin is requested but send2trash is unavailable.
    """
    norm_path = normalize_windows_path(file_path)

    if not os.path.exists(norm_path):
        raise FileNotFoundError(f"File not found for deletion: {norm_path}")

    try:
        if permanent:
            os.remove(norm_path)
            return True
        else:
            if send2trash is None:
                raise RuntimeError(
                    "Recycle Bin deletion requested but 'send2trash' is not installed."
                )
            send2trash.send2trash(norm_path)
            return True
    except PermissionError as exc:
        raise LockedFileError(
            message=f"Cannot delete locked file: {norm_path}",
            file_path=norm_path,
            cause=exc,
        ) from exc


def safe_delete_permanent(file_path: str | Path) -> bool:
    """Permanently delete local file on PC."""
    return safe_delete_file(file_path, permanent=True)


def safe_delete_to_recycle_bin(file_path: str | Path) -> bool:
    """Move local file to Windows Recycle Bin via send2trash."""
    return safe_delete_file(file_path, permanent=False)



def clean_empty_directories(
    leaf_dir: str | Path,
    root_dir: str | Path,
) -> int:
    """Recursively remove empty directories up from leaf_dir towards root_dir.

    Will never remove root_dir itself.

    Args:
        leaf_dir: Directory to start pruning from.
        root_dir: Stop boundary that must remain intact.

    Returns:
        Number of empty directories removed.
    """
    leaf = Path(leaf_dir).resolve()
    root = Path(root_dir).resolve()

    removed_count = 0
    curr = leaf

    while curr != root and root in curr.parents:
        try:
            if curr.exists() and not any(curr.iterdir()):
                curr.rmdir()
                removed_count += 1
                curr = curr.parent
            else:
                break
        except OSError:
            break

    return removed_count
