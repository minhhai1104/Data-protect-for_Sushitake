"""Encrypted local differential delta buffer for Zalo Privacy Vault.

When Tailscale or NAS connectivity drops abruptly during active Zalo usage,
unpushed differential data on PC is compressed into a temporary archive,
encrypted with AES-256-GCM using a hardware-bound key, and stored under
%APPDATA%\\DataProtect\\delta_vault.enc while plaintext Zalo folders are wiped clean.

Uses Windows long-path normalization (\\\\?\\) and Zip-Slip path traversal validation.
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import shutil
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from src.adapters.security.app_paths import get_app_data_dir
from src.adapters.security.hardware_key import get_hardware_bound_seed
from src.adapters.security.multi_vault_adapter import _extended_walk_path
from src.adapters.storage.local_fs import (
    normalize_windows_path,
    validate_safe_relative_path,
)
from src.domain.exceptions import PathTraversalSecurityError

logger = logging.getLogger(__name__)

SALT: bytes = b"ZaloNASVault.DeltaBuffer.Salt.v2.0.2026"


def get_default_delta_path() -> Path:
    """Return default storage path for the encrypted delta buffer file."""
    return get_app_data_dir() / "delta_vault.enc"


def derive_delta_key() -> bytes:
    """Derive a stable 32-byte AES-256 key bound to hardware DPAPI and MachineGuid."""
    seed = get_hardware_bound_seed()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=SALT,
        iterations=100_000,
    )
    return kdf.derive(seed)


def has_encrypted_delta(delta_path: Path | None = None) -> bool:
    """Check if an encrypted delta buffer is present and non-empty."""
    path = delta_path or get_default_delta_path()
    try:
        norm = normalize_windows_path(path)
        return os.path.isfile(norm) and os.path.getsize(norm) > 28  # 12B nonce + 16B tag
    except OSError:
        return False


def pack_and_encrypt_delta(
    buckets: dict[str, str],
    delta_path: Path | None = None,
) -> tuple[bool, int, int]:
    """Compress and encrypt files from local Zalo buckets into AES-256-GCM buffer.

    Args:
        buckets: Mapping of bucket_name -> directory path.
        delta_path: Optional explicit output path for delta_vault.enc.

    Returns:
        Tuple of (success, file_count, total_bytes).
    """
    path = delta_path or get_default_delta_path()
    os.makedirs(normalize_windows_path(path.parent), exist_ok=True)

    file_count = 0
    total_bytes = 0

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for b_name, b_dir in buckets.items():
            b_path = Path(b_dir)
            walk_b_dir = _extended_walk_path(b_path)
            if not os.path.isdir(walk_b_dir):
                continue
            for root, _dirs, files in os.walk(walk_b_dir):
                for fname in files:
                    full_walk = os.path.join(root, fname)
                    norm_file = normalize_windows_path(full_walk)
                    try:
                        rel = os.path.relpath(full_walk, walk_b_dir).replace("\\", "/")
                        archive_name = f"{b_name}/{rel}"
                        with open(norm_file, "rb") as src_f:
                            zf.writestr(archive_name, src_f.read())
                        file_count += 1
                        total_bytes += os.path.getsize(norm_file)
                    except OSError as err:
                        logger.warning("Error reading file for delta buffer: %s (%s)", full_walk, err)

    if file_count == 0:
        logger.debug("No files found to pack into delta buffer")
        return True, 0, 0

    plaintext = zip_buf.getvalue()
    key = derive_delta_key()
    aesgcm = AESGCM(key)
    nonce = os.urandom(12)
    ciphertext = aesgcm.encrypt(nonce, plaintext, None)

    temp_target = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    norm_temp = normalize_windows_path(temp_target)
    norm_dest = normalize_windows_path(path)
    try:
        with open(norm_temp, "wb") as f:
            f.write(nonce)
            f.write(ciphertext)
        os.replace(norm_temp, norm_dest)
        logger.info(
            "Encrypted delta buffer created: %d files (%d bytes) -> %s",
            file_count,
            total_bytes,
            path.name,
        )
        return True, file_count, total_bytes
    except OSError as err:
        logger.error("Failed writing encrypted delta buffer: %s", err)
        with contextlib.suppress(OSError):
            if os.path.exists(norm_temp):
                os.unlink(norm_temp)
        return False, 0, 0


def decrypt_and_unpack_delta(
    buckets: dict[str, str],
    delta_path: Path | None = None,
    remove_after: bool = True,
) -> tuple[bool, int]:
    """Decrypt and unpack files from delta_vault.enc into respective local buckets.

    Applies validate_safe_relative_path (anti Zip-Slip) and normalize_windows_path.

    Args:
        buckets: Mapping of bucket_name -> directory path.
        delta_path: Optional explicit path to delta_vault.enc.
        remove_after: Whether to delete the delta buffer file after successful unpack.

    Returns:
        Tuple of (success, restored_file_count).
    """
    path = delta_path or get_default_delta_path()
    norm_path = normalize_windows_path(path)
    if not os.path.isfile(norm_path):
        return False, 0

    try:
        with open(norm_path, "rb") as f:
            data = f.read()

        if len(data) < 28:
            logger.error("Corrupt delta buffer: file size %d < 28 bytes", len(data))
            return False, 0

        nonce = data[:12]
        ciphertext = data[12:]
        key = derive_delta_key()
        aesgcm = AESGCM(key)
        plaintext = aesgcm.decrypt(nonce, ciphertext, None)

        restored_count = 0
        with zipfile.ZipFile(io.BytesIO(plaintext), "r") as zf:
            for info in zf.infolist():
                item = info.filename
                if info.is_dir() or "/" not in item:
                    continue
                b_name, rel_path = item.split("/", 1)
                target_dir = buckets.get(b_name)
                if not target_dir or not rel_path:
                    continue

                dest_file = validate_safe_relative_path(target_dir, rel_path)
                os.makedirs(normalize_windows_path(dest_file.parent), exist_ok=True)
                part_file = dest_file.with_name(f".dp_delta_{os.getpid()}_{restored_count}.tmp")
                norm_part = normalize_windows_path(part_file)
                norm_dest = normalize_windows_path(dest_file)
                try:
                    with zf.open(info, "r") as src, open(norm_part, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    os.replace(norm_part, norm_dest)
                except Exception:
                    with contextlib.suppress(OSError):
                        if os.path.exists(norm_part):
                            os.unlink(norm_part)
                    raise
                restored_count += 1

        if remove_after:
            with contextlib.suppress(OSError):
                os.unlink(norm_path)
            logger.info("Removed processed delta buffer file %s", path.name)

        logger.info("Successfully decrypted and unpacked %d delta files", restored_count)
        return True, restored_count
    except PathTraversalSecurityError as sec_err:
        logger.critical("Security violation in delta buffer: %s", sec_err)
        return False, 0
    except Exception as err:
        logger.error("Failed decrypting/unpacking delta buffer: %s", err)
        return False, 0
