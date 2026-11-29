"""Multi-Folder Encrypted Vault Adapter for Local Storage (DPV2 Streaming + v1 Legacy).

Implements ADR-007 & ADR-009:
- Format DPV2: Streaming Chunked AEAD (4 MB chunks) with constant low RAM (< 32 MB)
  and Dual Key-Slot Envelope Encryption:
  - Slot 1: HKDF-SHA256(hw_secret || MachineGuid, info=b"dp-slot1") -> Daily 1-Click
  - Slot 2: PBKDF2-HMAC-SHA256(normalize_recovery_key(rk), salt, 600_000) -> Disaster Recovery
- Adaptive per-file compression (COMP_RAW for media/archives, COMP_ZLIB level 4 for docs/DB).
- Windows long-path support (\\\\?\\) and Zip-Slip path traversal defense.
- Strict Zero-Failure Barrier, Snapshot Guard, Disk Space Check, and Verify-Before-Delete.
- Full backward compatibility for decrypting and verifying legacy v1 vaults.
"""

from __future__ import annotations

import contextlib
import ctypes
import fnmatch
import hashlib
import io
import json
import logging
import os
import shutil
import struct
import sys
import threading
import zipfile
import zlib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from src.adapters.security.hardware_key import (
    derive_slot1_hardware_secret,
    get_hardware_bound_seed,
    get_or_create_recovery_key,
    normalize_recovery_key,
)
from src.adapters.storage.local_fs import (
    normalize_windows_path,
    validate_safe_relative_path,
)
from src.domain.exceptions import PathTraversalSecurityError

logger = logging.getLogger(__name__)

# Legacy v1 constants
SALT_LEN = 32
NONCE_LEN = 12
GCM_TAG_LEN = 16
PBKDF2_ITERATIONS = 600_000
MANIFEST_FILENAME = "__VAULT_MANIFEST__.json"

# DPV2 constants
DPV2_MAGIC = b"DPV2"
DPV2_VERSION = 1
DPV2_HEADER_STRUCT = struct.Struct(">4sBB12s48s32s12s48s4s")  # 162 bytes
DPV2_HEADER_LEN = DPV2_HEADER_STRUCT.size  # 162
DPV2_CHUNK_SIZE = 4 * 1024 * 1024  # 4 MB
DPV2_READ_BUFFER_SIZE = 64 * 1024  # 64 KB
DISK_SAFETY_MARGIN_BYTES = 100 * 1024 * 1024  # 100 MB

# Stream record tags
_REC_HEADER = 0x00
_REC_FILE = 0x01
_REC_MANIFEST = 0x02

# Compression modes
COMP_RAW = 0
COMP_ZLIB = 1

PRECOMPRESSED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".mp4",
        ".mov",
        ".avi",
        ".mkv",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".zip",
        ".rar",
        ".7z",
        ".gz",
        ".pdf",
        ".docx",
        ".xlsx",
        ".pptx",
        ".mp3",
        ".aac",
    }
)

_BROWSER_CACHE_DIRS: frozenset[str] = frozenset(
    {
        "cache",
        "code cache",
        "gpucache",
        "dawncache",
        "crashpad",
        "logs",
        "blob_storage",
        "grshadercache",
        "shadercache",
    }
)

ProgressCallback = Callable[[int, int, str], None]


def derive_vault_key(salt: bytes, custom_pin: str | None = None) -> bytes:
    """Derive legacy v1 32-byte AES-256 key bound to hardware DPAPI, MachineGuid, and PIN."""
    seed = get_hardware_bound_seed(custom_pin)
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return kdf.derive(seed)


def _derive_slot1_kek(custom_pin: str | None = None) -> bytes:
    ikm = derive_slot1_hardware_secret()
    if custom_pin:
        ikm = ikm + b":::" + custom_pin.encode("utf-8")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"dp-slot1",
    )
    return hkdf.derive(ikm)


def _derive_slot2_kek(recovery_key: str, salt: bytes) -> bytes:
    normalized = normalize_recovery_key(recovery_key)
    if not normalized:
        raise ValueError("Recovery key cannot be empty.")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return kdf.derive(normalized.encode("utf-8"))


def _get_existing_ancestor(path: Path) -> Path:
    """Find nearest existing ancestor directory for shutil.disk_usage()."""
    curr = path
    while not curr.exists():
        parent = curr.parent
        if parent == curr:
            break
        curr = parent
    return curr


def _check_disk_free_bytes(path: Path) -> int:
    ancestor = _get_existing_ancestor(path)
    return shutil.disk_usage(normalize_windows_path(ancestor)).free


def _extended_walk_path(path: str | Path) -> str:
    """Return Windows extended-length path (\\\\?\\) for os.walk even if root < 240 chars."""
    norm = normalize_windows_path(path)
    if sys.platform != "win32" or not norm or norm.startswith(("\\\\?\\", "\\\\?\\UNC\\")):
        return norm
    if norm.startswith("\\\\"):
        return f"\\\\?\\UNC\\{norm[2:]}"
    return f"\\\\?\\{norm}"


_ALWAYS_NOISE_FILENAMES: frozenset[str] = frozenset(
    {
        "desktop.ini",
        "thumbs.db",
        ".ds_store",
    }
)

_EMPTY_LOCK_FILENAMES: frozenset[str] = frozenset(
    {
        "lock",
        "lockfile",
        "singletonlock",
        "singletoncookie",
        "singletonsocket",
        "parent.lock",
        "quota.lock",
    }
)


def _matches_exclude(name_or_part: str, patterns: tuple[str, ...]) -> bool:
    if not patterns:
        return False
    lowered = name_or_part.lower()
    for pat in patterns:
        clean_pat = pat.lower().rstrip("/\\")
        if clean_pat and fnmatch.fnmatch(lowered, clean_pat):
            return True
    return False


def is_ignorable_noise_file(
    file_path: str | Path,
    exclude_patterns: tuple[str, ...] = (),
) -> bool:
    """Return True if a file is OS/browser lock/metadata noise excluded from vault & status."""
    norm = normalize_windows_path(file_path)
    fname = os.path.basename(norm)
    low = fname.lower()
    if low in _ALWAYS_NOISE_FILENAMES:
        return True
    if _matches_exclude(fname, exclude_patterns):
        return True
    if low in _EMPTY_LOCK_FILENAMES:
        try:
            return os.path.getsize(norm) <= 64
        except OSError:
            return True
    return False


def _clear_win32_special_attrs(path_str: str) -> None:
    """Clear ReadOnly/Hidden/System NTFS attributes so desktop.ini & folders remove cleanly."""
    with contextlib.suppress(Exception):
        if sys.platform == "win32" and hasattr(ctypes, "windll"):
            ctypes.windll.kernel32.SetFileAttributesW(path_str, 0x80)
        os.chmod(path_str, 0o777)


def _remove_empty_dir(dir_path: str) -> bool:
    """Remove `dir_path` only if completely empty, clearing NTFS ReadOnly/System flags if needed."""
    try:
        with os.scandir(dir_path) as it:
            if any(it):
                return False
        os.rmdir(dir_path)
        return True
    except PermissionError:
        _clear_win32_special_attrs(dir_path)
        with contextlib.suppress(OSError):
            os.rmdir(dir_path)
            return True
        return False
    except OSError:
        return False


def _read_exact_raw(stream: BinaryIO, n: int) -> bytes:
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        data = stream.read(remaining)
        if not data:
            raise EOFError("Unexpected end of encrypted vault file")
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)


class ChunkedAEADWriter:
    """Streaming AES-256-GCM chunk writer with fixed 4 MB chunk buffer."""

    def __init__(
        self,
        file_obj: BinaryIO,
        dek: bytes,
        stream_nonce_prefix: bytes,
        chunk_size: int = DPV2_CHUNK_SIZE,
    ) -> None:
        self._file = file_obj
        self._aesgcm = AESGCM(dek)
        self._nonce_prefix = stream_nonce_prefix
        self._chunk_size = chunk_size
        self._buf = bytearray()
        self._chunk_index = 0
        self._finished = False

    def write(self, data: bytes) -> None:
        if self._finished:
            raise RuntimeError("Cannot write to finished ChunkedAEADWriter")
        if not data:
            return
        self._buf.extend(data)
        while len(self._buf) >= self._chunk_size:
            chunk = bytes(self._buf[: self._chunk_size])
            del self._buf[: self._chunk_size]
            self._emit_chunk(chunk, is_final=0)

    def finish(self) -> None:
        if self._finished:
            return
        final_plain = bytes(self._buf)
        self._buf.clear()
        self._emit_chunk(final_plain, is_final=1)
        self._finished = True

    def _emit_chunk(self, plaintext: bytes, is_final: int) -> None:
        nonce = self._nonce_prefix + self._chunk_index.to_bytes(8, "big")
        aad = DPV2_MAGIC + self._chunk_index.to_bytes(8, "big") + bytes([is_final])
        ct = self._aesgcm.encrypt(nonce, plaintext, aad)
        self._file.write(struct.pack(">IB", len(ct), is_final))
        self._file.write(ct)
        self._chunk_index += 1


class ChunkedAEADReader:
    """Streaming AES-256-GCM chunk reader verifying chunk indices and final marker."""

    def __init__(
        self,
        file_obj: BinaryIO,
        dek: bytes,
        stream_nonce_prefix: bytes,
        max_chunk_size: int = DPV2_CHUNK_SIZE,
    ) -> None:
        self._file = file_obj
        self._aesgcm = AESGCM(dek)
        self._nonce_prefix = stream_nonce_prefix
        self._max_chunk_size = max_chunk_size
        self._buf = bytearray()
        self._pos = 0
        self._chunk_index = 0
        self._seen_final = False

    def _fill_next_chunk(self) -> bool:
        hdr = self._file.read(5)
        if not hdr:
            if not self._seen_final:
                raise ValueError("Truncated DPV2 stream: missing final chunk marker")
            return False
        if len(hdr) != 5:
            raise ValueError("Corrupt DPV2 chunk frame header")
        if self._seen_final:
            raise ValueError("Unexpected data after final DPV2 chunk")

        ct_len, is_final = struct.unpack(">IB", hdr)
        if is_final not in (0, 1):
            raise ValueError(f"Invalid DPV2 final marker: {is_final}")
        if ct_len < GCM_TAG_LEN or ct_len > self._max_chunk_size + GCM_TAG_LEN + 1024:
            raise ValueError(f"Invalid DPV2 chunk length: {ct_len}")

        ct = _read_exact_raw(self._file, ct_len)
        nonce = self._nonce_prefix + self._chunk_index.to_bytes(8, "big")
        aad = DPV2_MAGIC + self._chunk_index.to_bytes(8, "big") + bytes([is_final])
        plaintext = self._aesgcm.decrypt(nonce, ct, aad)
        self._chunk_index += 1

        if is_final == 1:
            self._seen_final = True
            if self._file.read(1) != b"":
                raise ValueError("Unauthenticated trailing bytes after final DPV2 chunk")

        if self._pos > 0:
            del self._buf[: self._pos]
            self._pos = 0
        self._buf.extend(plaintext)
        return True

    def read_exact(self, n: int) -> bytes:
        while len(self._buf) - self._pos < n:
            if not self._fill_next_chunk():
                raise EOFError("Unexpected EOF in decrypted DPV2 stream")
        start = self._pos
        self._pos += n
        if self._pos >= len(self._buf):
            out = bytes(self._buf[start : self._pos])
            self._buf.clear()
            self._pos = 0
            return out
        return bytes(self._buf[start : self._pos])

    def read_record_type_or_eof(self) -> int | None:
        while len(self._buf) - self._pos < 1:
            if not self._fill_next_chunk():
                return None
        b = self._buf[self._pos]
        self._pos += 1
        return b

    def ensure_eof(self) -> None:
        if len(self._buf) - self._pos > 0:
            raise ValueError("Trailing unparsed bytes at end of DPV2 inner stream")
        while not self._seen_final:
            if not self._fill_next_chunk():
                break
            if len(self._buf) - self._pos > 0:
                raise ValueError("Trailing unparsed bytes after manifest in DPV2 stream")


class MultiFolderVaultAdapter:
    """Adapter for locking (packing, encrypting, wiping) and unlocking multi-folder vaults."""

    @staticmethod
    def _is_dpv2_file(norm_path: str) -> bool:
        try:
            if not os.path.isfile(norm_path) or os.path.getsize(norm_path) < DPV2_HEADER_LEN:
                return False
            with open(norm_path, "rb") as f:
                return f.read(4) == DPV2_MAGIC
        except OSError:
            return False

    @staticmethod
    def _unwrap_dpv2_header(
        file_obj: BinaryIO,
        custom_pin: str | None = None,
        recovery_key: str | None = None,
        require_slot2_only: bool = False,
    ) -> tuple[bytes, bytes]:
        header_bytes = _read_exact_raw(file_obj, DPV2_HEADER_LEN)
        (
            magic,
            version,
            _flags,
            slot1_nonce,
            slot1_ct,
            slot2_salt,
            slot2_nonce,
            slot2_ct,
            stream_nonce_prefix,
        ) = DPV2_HEADER_STRUCT.unpack(header_bytes)

        if magic != DPV2_MAGIC:
            raise ValueError("Not a DPV2 vault file")
        if version != DPV2_VERSION:
            raise ValueError(f"Unsupported DPV2 version: {version}")

        if require_slot2_only:
            if not recovery_key or not normalize_recovery_key(recovery_key):
                raise ValueError("Recovery key is required")
            kek2 = _derive_slot2_kek(recovery_key, slot2_salt)
            dek = AESGCM(kek2).decrypt(slot2_nonce, slot2_ct, b"DPV2-SLOT2")
            return dek, stream_nonce_prefix

        if recovery_key is not None:
            kek2 = _derive_slot2_kek(recovery_key, slot2_salt)
            dek = AESGCM(kek2).decrypt(slot2_nonce, slot2_ct, b"DPV2-SLOT2")
            return dek, stream_nonce_prefix

        kek1 = _derive_slot1_kek(custom_pin)
        dek = AESGCM(kek1).decrypt(slot1_nonce, slot1_ct, b"DPV2-SLOT1")
        return dek, stream_nonce_prefix

    @staticmethod
    def pack_and_encrypt(
        source_paths: list[str] | tuple[str, ...],
        vault_file_path: str,
        wipe_source: bool = True,
        keep_skeleton: bool = True,
        custom_pin: str | None = None,
        progress_cb: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        exclude_patterns: tuple[str, ...] = (),
        recovery_key: str | None = None,
        clean_ignored_caches: bool = False,
    ) -> tuple[bool, int, int, str]:
        """Pack source directories into a DPV2 streaming AEAD encrypted vault file.

        Enforces disk space check, snapshot guard, zero-failure barrier, and
        verify-before-delete.
        """
        dest_path = Path(vault_file_path)
        norm_dest_parent = normalize_windows_path(dest_path.parent)
        os.makedirs(norm_dest_parent, exist_ok=True)

        # 1. Scan source paths, build bucket manifest & file list
        path_manifest: dict[str, str] = {}
        planned_entries: list[tuple[str, str, str, int, int]] = []  # (bucket_key, rel, norm_path, size, mtime_ns)
        ignored_cache_dirs: list[str] = []
        failed_files: list[str] = []
        total_source_bytes = 0
        skipped_noise_count = 0

        for idx, raw_src in enumerate(source_paths):
            if cancel_event is not None and cancel_event.is_set():
                return False, 0, 0, "Đã hủy thao tác đóng gói theo yêu cầu."

            src = Path(raw_src)
            norm_src = normalize_windows_path(src)
            idx_key = f"bucket_{idx}"

            if os.path.isfile(norm_src):
                path_manifest[idx_key] = str(src.parent.resolve())
                if not is_ignorable_noise_file(norm_src, exclude_patterns):
                    try:
                        st = os.stat(norm_src)
                        planned_entries.append(
                            (idx_key, src.name, norm_src, st.st_size, st.st_mtime_ns)
                        )
                        total_source_bytes += st.st_size
                    except OSError as err:
                        logger.warning("Error reading file stat %s: %s", src, err)
                        failed_files.append(str(src))
                else:
                    skipped_noise_count += 1
            elif os.path.isdir(norm_src):
                path_manifest[idx_key] = str(src.resolve())
                walk_src = _extended_walk_path(norm_src)
                for root, dirs, files in os.walk(walk_src):
                    if cancel_event is not None and cancel_event.is_set():
                        return False, 0, 0, "Đã hủy thao tác đóng gói theo yêu cầu."

                    kept_dirs: list[str] = []
                    for dname in dirs:
                        if _matches_exclude(dname, exclude_patterns):
                            skipped_noise_count += 1
                            if dname.lower() in _BROWSER_CACHE_DIRS:
                                ignored_cache_dirs.append(os.path.join(root, dname))
                        else:
                            kept_dirs.append(dname)
                    dirs[:] = kept_dirs

                    for fname in files:
                        full_walk = os.path.join(root, fname)
                        full_norm = normalize_windows_path(full_walk)
                        if is_ignorable_noise_file(full_norm, exclude_patterns):
                            skipped_noise_count += 1
                            continue
                        try:
                            rel = os.path.relpath(full_walk, walk_src).replace("\\", "/")
                            st = os.stat(full_norm)
                            planned_entries.append(
                                (idx_key, rel, full_norm, st.st_size, st.st_mtime_ns)
                            )
                            total_source_bytes += st.st_size
                        except OSError as err:
                            logger.warning("Error reading file stat %s: %s", full_norm, err)
                            failed_files.append(full_norm)
            else:
                path_manifest[idx_key] = str(src.resolve())

        if failed_files:
            return (
                False,
                0,
                0,
                f"Phát hiện {len(failed_files)} tệp nguồn bị khóa/lỗi đọc ({failed_files[0]}). "
                "Đã giữ nguyên 100% dữ liệu gốc.",
            )

        if not planned_entries and skipped_noise_count == 0:
            return False, 0, 0, "Không tìm thấy tệp tin nào trong các thư mục nguồn."

        # 2. Disk Space Check on target drive
        estimated_needed = total_source_bytes + DISK_SAFETY_MARGIN_BYTES
        try:
            free_bytes = _check_disk_free_bytes(dest_path.parent)
            if free_bytes < estimated_needed:
                return (
                    False,
                    0,
                    0,
                    f"Không đủ dung lượng trống trên ổ đĩa đích "
                    f"(còn {free_bytes // (1024 * 1024)} MB, cần ít nhất "
                    f"{estimated_needed // (1024 * 1024)} MB).",
                )
        except OSError as err:
            logger.warning("Could not query free disk space for %s: %s", dest_path.parent, err)

        # 3. Prepare DPV2 Dual-Slot Keys and Header
        try:
            dek = os.urandom(32)
            slot1_nonce = os.urandom(NONCE_LEN)
            kek1 = _derive_slot1_kek(custom_pin)
            slot1_ct = AESGCM(kek1).encrypt(slot1_nonce, dek, b"DPV2-SLOT1")

            effective_rk = recovery_key if recovery_key is not None else get_or_create_recovery_key()
            slot2_salt = os.urandom(SALT_LEN)
            slot2_nonce = os.urandom(NONCE_LEN)
            kek2 = _derive_slot2_kek(effective_rk, slot2_salt)
            slot2_ct = AESGCM(kek2).encrypt(slot2_nonce, dek, b"DPV2-SLOT2")

            stream_nonce_prefix = os.urandom(4)
            header_bytes = DPV2_HEADER_STRUCT.pack(
                DPV2_MAGIC,
                DPV2_VERSION,
                0,
                slot1_nonce,
                slot1_ct,
                slot2_salt,
                slot2_nonce,
                slot2_ct,
                stream_nonce_prefix,
            )
        except Exception as err:
            return False, 0, 0, f"Lỗi khởi tạo khóa mã hóa DPV2: {err}"

        # 4. Stream-pack and encrypt directly into .tmp file (constant low RAM)
        temp_dest = dest_path.with_name(f".{dest_path.name}.tmp.{os.getpid()}")
        norm_temp = normalize_windows_path(temp_dest)
        norm_dest = normalize_windows_path(dest_path)

        verified_files: list[str] = []
        manifest_files: list[dict[str, Any]] = []
        packed_count = 0
        packed_bytes = 0
        bytes_processed = 0
        aborted_reason: str | None = None

        try:
            with open(norm_temp, "wb") as out_f:
                out_f.write(header_bytes)
                writer = ChunkedAEADWriter(out_f, dek, stream_nonce_prefix)

                # Write initial bucket mapping header record
                hdr_payload = json.dumps(
                    {"buckets": path_manifest}, ensure_ascii=False
                ).encode("utf-8")
                writer.write(struct.pack(">BI", _REC_HEADER, len(hdr_payload)))
                writer.write(hdr_payload)

                for idx_key, rel_posix, full_norm, snap_size, snap_mtime_ns in planned_entries:
                    if cancel_event is not None and cancel_event.is_set():
                        aborted_reason = "Đã hủy thao tác đóng gói theo yêu cầu."
                        break

                    try:
                        pre_st = os.stat(full_norm)
                        if pre_st.st_size != snap_size or pre_st.st_mtime_ns != snap_mtime_ns:
                            failed_files.append(full_norm)
                            aborted_reason = (
                                f"Tệp '{Path(full_norm).name}' bị thay đổi trước khi đọc; "
                                "đã hủy xóa dữ liệu gốc."
                            )
                            break

                        ext = Path(rel_posix).suffix.lower()
                        comp_mode = COMP_RAW if ext in PRECOMPRESSED_EXTENSIONS else COMP_ZLIB
                        bucket_b = idx_key.encode("utf-8")
                        rel_b = rel_posix.encode("utf-8")

                        file_hdr = (
                            struct.pack(">BHH", _REC_FILE, len(bucket_b), len(rel_b))
                            + bucket_b
                            + rel_b
                            + struct.pack(">BQq", comp_mode, snap_size, snap_mtime_ns)
                        )
                        writer.write(file_hdr)

                        hasher = hashlib.sha256()
                        compressor = (
                            zlib.compressobj(level=4) if comp_mode == COMP_ZLIB else None
                        )
                        read_total = 0

                        with open(full_norm, "rb") as src_f:
                            while True:
                                if cancel_event is not None and cancel_event.is_set():
                                    aborted_reason = "Đã hủy thao tác đóng gói theo yêu cầu."
                                    break
                                buf = src_f.read(DPV2_READ_BUFFER_SIZE)
                                if not buf:
                                    break
                                hasher.update(buf)
                                read_total += len(buf)
                                bytes_processed += len(buf)

                                out_chunk = compressor.compress(buf) if compressor else buf
                                if out_chunk:
                                    writer.write(struct.pack(">I", len(out_chunk)))
                                    writer.write(out_chunk)

                                if progress_cb is not None:
                                    progress_cb(bytes_processed, total_source_bytes, rel_posix)

                        if aborted_reason is not None:
                            break

                        if compressor is not None:
                            flushed = compressor.flush()
                            if flushed:
                                writer.write(struct.pack(">I", len(flushed)))
                                writer.write(flushed)

                        # End of file frames sentinel + 32-byte SHA-256 digest
                        writer.write(struct.pack(">I", 0))
                        digest_bytes = hasher.digest()
                        writer.write(digest_bytes)

                        # Post-read Snapshot Guard
                        post_st = os.stat(full_norm)
                        if (
                            read_total != snap_size
                            or post_st.st_size != snap_size
                            or post_st.st_mtime_ns != snap_mtime_ns
                        ):
                            failed_files.append(full_norm)
                            aborted_reason = (
                                f"Tệp '{Path(full_norm).name}' bị sửa đổi trong lúc đóng gói; "
                                "đã hủy xóa dữ liệu gốc."
                            )
                            break

                        verified_files.append(full_norm)
                        manifest_files.append(
                            {
                                "bucket": idx_key,
                                "rel": rel_posix,
                                "size": snap_size,
                                "mtime_ns": snap_mtime_ns,
                                "sha256": digest_bytes.hex(),
                            }
                        )
                        packed_count += 1
                        packed_bytes += snap_size

                    except (PermissionError, OSError) as err:
                        logger.warning("Failed reading source file %s: %s", full_norm, err)
                        failed_files.append(full_norm)
                        aborted_reason = (
                            f"Lỗi đọc tệp nguồn '{Path(full_norm).name}' ({err}); "
                            "đã hủy xóa dữ liệu gốc."
                        )
                        break

                if aborted_reason is None and not failed_files:
                    manifest_obj = {
                        "format": "DPV2",
                        "version": DPV2_VERSION,
                        "created_at": datetime.now(UTC).isoformat(),
                        "buckets": path_manifest,
                        "files": manifest_files,
                    }
                    manifest_bytes = json.dumps(manifest_obj, ensure_ascii=False).encode("utf-8")
                    writer.write(struct.pack(">BI", _REC_MANIFEST, len(manifest_bytes)))
                    writer.write(manifest_bytes)
                    writer.finish()

            if aborted_reason is not None or failed_files:
                with contextlib.suppress(OSError):
                    if os.path.exists(norm_temp):
                        os.unlink(norm_temp)
                return False, 0, 0, aborted_reason or "Lỗi đọc tệp nguồn; đã giữ nguyên dữ liệu gốc."

            os.replace(norm_temp, norm_dest)

        except OSError as err:
            with contextlib.suppress(OSError):
                if os.path.exists(norm_temp):
                    os.unlink(norm_temp)
            return False, 0, 0, f"Lỗi ghi tệp két mã hóa ra ổ đĩa: {err}"

        # 5. Strict Verify-Before-Delete Gate (streaming verification)
        verified_ok = MultiFolderVaultAdapter.verify_vault_integrity(
            str(dest_path),
            custom_pin=custom_pin,
            recovery_key=recovery_key if recovery_key is not None else None,
        )
        if not verified_ok:
            with contextlib.suppress(OSError):
                if os.path.exists(norm_dest):
                    os.unlink(norm_dest)
            return (
                False,
                0,
                0,
                "Kiểm chứng tệp két mã hóa thất bại. Dữ liệu gốc được bảo vệ an toàn.",
            )

        # 6. Clean up ONLY verified source files when zero failures & verified
        wipe_msg = ""
        if wipe_source and len(failed_files) == 0 and verified_ok:
            wipe_errors: list[str] = []
            MultiFolderVaultAdapter.wipe_sources(
                source_paths,
                keep_skeleton=keep_skeleton,
                only_files=verified_files,
                extra_cache_dirs=ignored_cache_dirs if clean_ignored_caches else None,
                exclude_patterns=exclude_patterns,
                errors_out=wipe_errors,
            )
            if wipe_errors:
                wipe_msg = (
                    f" (Cảnh báo: {len(wipe_errors)} tệp nguồn không thể xóa do bị khóa quyền: "
                    f"{wipe_errors[0]})"
                )

        return (
            True,
            packed_count,
            packed_bytes,
            f"Đã mã hóa an toàn {packed_count} tệp ({packed_bytes} bytes).{wipe_msg}",
        )

    @staticmethod
    def verify_vault_integrity(
        vault_file_path: str,
        custom_pin: str | None = None,
        recovery_key: str | None = None,
    ) -> bool:
        """Verify integrity and GCM authentication tags of a DPV2 or legacy v1 vault file."""
        norm_path = normalize_windows_path(vault_file_path)
        if not os.path.isfile(norm_path):
            return False

        if MultiFolderVaultAdapter._is_dpv2_file(norm_path):
            return MultiFolderVaultAdapter._verify_dpv2_integrity(
                norm_path, custom_pin=custom_pin, recovery_key=recovery_key
            )

        # Legacy v1 verification
        min_len = SALT_LEN + NONCE_LEN + GCM_TAG_LEN
        try:
            if os.path.getsize(norm_path) <= min_len:
                return False

            with open(norm_path, "rb") as f:
                salt = f.read(SALT_LEN)
                nonce = f.read(NONCE_LEN)
                ciphertext = f.read()

            key = derive_vault_key(salt, custom_pin)
            aesgcm = AESGCM(key)
            plaintext = aesgcm.decrypt(nonce, ciphertext, None)

            with zipfile.ZipFile(io.BytesIO(plaintext), "r") as zf:
                if MANIFEST_FILENAME not in zf.namelist():
                    return False
            return True
        except Exception as err:
            logger.warning("Vault v1 integrity check failed for %s: %s", vault_file_path, err)
            return False

    @staticmethod
    def _verify_dpv2_integrity(
        norm_path: str,
        custom_pin: str | None = None,
        recovery_key: str | None = None,
    ) -> bool:
        try:
            with open(norm_path, "rb") as f:
                dek, stream_nonce_prefix = MultiFolderVaultAdapter._unwrap_dpv2_header(
                    f, custom_pin=custom_pin, recovery_key=recovery_key
                )
                reader = ChunkedAEADReader(f, dek, stream_nonce_prefix)
                seen_manifest = False

                while True:
                    rec_type = reader.read_record_type_or_eof()
                    if rec_type is None:
                        break
                    if rec_type == _REC_HEADER:
                        (hdr_len,) = struct.unpack(">I", reader.read_exact(4))
                        if hdr_len > 16 * 1024 * 1024:
                            return False
                        json.loads(reader.read_exact(hdr_len).decode("utf-8"))
                    elif rec_type == _REC_FILE:
                        bucket_len, rel_len = struct.unpack(">HH", reader.read_exact(4))
                        if bucket_len > 1024 or rel_len > 32768:
                            return False
                        reader.read_exact(bucket_len + rel_len)
                        comp_mode, orig_size, _mtime_ns = struct.unpack(
                            ">BQq", reader.read_exact(17)
                        )
                        hasher = hashlib.sha256()
                        decomp = zlib.decompressobj() if comp_mode == COMP_ZLIB else None
                        total_out = 0

                        while True:
                            (frame_len,) = struct.unpack(">I", reader.read_exact(4))
                            if frame_len == 0:
                                break
                            if frame_len > DPV2_CHUNK_SIZE:
                                return False
                            payload = reader.read_exact(frame_len)
                            out_bytes = decomp.decompress(payload) if decomp else payload
                            total_out += len(out_bytes)
                            if total_out > orig_size:
                                return False
                            hasher.update(out_bytes)

                        if decomp is not None:
                            tail = decomp.flush()
                            total_out += len(tail)
                            if total_out > orig_size:
                                return False
                            hasher.update(tail)

                        expected_digest = reader.read_exact(32)
                        if total_out != orig_size or hasher.digest() != expected_digest:
                            return False
                    elif rec_type == _REC_MANIFEST:
                        (manifest_len,) = struct.unpack(">I", reader.read_exact(4))
                        if manifest_len > 128 * 1024 * 1024:
                            return False
                        manifest = json.loads(reader.read_exact(manifest_len).decode("utf-8"))
                        if "buckets" not in manifest or "files" not in manifest:
                            return False
                        seen_manifest = True
                    else:
                        return False

                reader.ensure_eof()
                return seen_manifest
        except Exception as err:
            logger.warning("DPV2 integrity check failed for %s: %s", norm_path, err)
            return False

    @staticmethod
    def decrypt_and_unpack(
        vault_file_path: str,
        remove_vault_after: bool = True,
        custom_pin: str | None = None,
        recovery_key: str | None = None,
        target_override_dir: str | None = None,
        progress_cb: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, int, str]:
        """Decrypt a DPV2 or legacy v1 vault file and unpack files safely."""
        norm_path = normalize_windows_path(vault_file_path)
        if not os.path.isfile(norm_path):
            return False, 0, "Tệp két mã hóa không tồn tại."

        if MultiFolderVaultAdapter._is_dpv2_file(norm_path):
            return MultiFolderVaultAdapter._decrypt_dpv2_and_unpack(
                norm_path=norm_path,
                remove_vault_after=remove_vault_after,
                custom_pin=custom_pin,
                recovery_key=recovery_key,
                require_slot2_only=False,
                target_override_dir=target_override_dir,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )

        return MultiFolderVaultAdapter._decrypt_v1_and_unpack(
            norm_path=norm_path,
            remove_vault_after=remove_vault_after,
            custom_pin=custom_pin,
            target_override_dir=target_override_dir,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )

    @staticmethod
    def decrypt_with_recovery_key(
        vault_file_path: str,
        recovery_key: str,
        target_override_dir: str | None = None,
        remove_vault_after: bool = False,
        progress_cb: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, int, str]:
        """Disaster recovery restore using DPV2 Slot 2 Master Recovery Key only."""
        norm_path = normalize_windows_path(vault_file_path)
        if not os.path.isfile(norm_path):
            return False, 0, "Tệp két mã hóa không tồn tại."
        if not MultiFolderVaultAdapter._is_dpv2_file(norm_path):
            return False, 0, "Tệp két định dạng cũ (v1) không hỗ trợ mở bằng Recovery Key."

        return MultiFolderVaultAdapter._decrypt_dpv2_and_unpack(
            norm_path=norm_path,
            remove_vault_after=remove_vault_after,
            custom_pin=None,
            recovery_key=recovery_key,
            require_slot2_only=True,
            target_override_dir=target_override_dir,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )

    @staticmethod
    def _resolve_target_roots(
        path_manifest: dict[str, str],
        target_override_dir: str | None,
    ) -> dict[str, Path]:
        if target_override_dir is None:
            return {k: Path(v) for k, v in path_manifest.items()}

        override_base = Path(target_override_dir)
        if len(path_manifest) <= 1:
            return dict.fromkeys(path_manifest, override_base)

        resolved: dict[str, Path] = {}
        used_names: set[str] = set()
        for idx_key, orig_root in path_manifest.items():
            base_name = Path(orig_root).name or idx_key
            candidate = base_name
            if candidate.lower() in used_names:
                candidate = f"{idx_key}_{base_name}"
            used_names.add(candidate.lower())
            resolved[idx_key] = override_base / candidate
        return resolved

    @staticmethod
    def _check_target_roots_space(
        target_roots: dict[str, Path],
        required_by_root: dict[str, int] | None = None,
        fallback_min_bytes: int = 0,
    ) -> str | None:
        checked_roots: set[str] = set()
        for idx_key, root_path in target_roots.items():
            needed = (
                required_by_root.get(idx_key, 0)
                if required_by_root is not None
                else fallback_min_bytes
            )
            try:
                anchor = _get_existing_ancestor(root_path)
                anchor_key = os.path.normcase(str(anchor))
                if anchor_key in checked_roots and required_by_root is None:
                    continue
                checked_roots.add(anchor_key)
                free = shutil.disk_usage(normalize_windows_path(anchor)).free
                if free < needed or free == 0:
                    return (
                        f"Không đủ dung lượng trống trên ổ đĩa đích '{anchor}' "
                        f"(còn {free} bytes, cần {needed} bytes)."
                    )
            except OSError:
                continue
        return None

    @staticmethod
    def _cleanup_orphan_sqlite_sidecars(
        restored_db_paths: list[tuple[str, str, Path]],
        restored_arcnames: set[str],
    ) -> None:
        for idx_key, rel_part, db_dest in restored_db_paths:
            for ext_suffix in ("-wal", "-shm"):
                sidecar_arc = f"{idx_key}/{rel_part}{ext_suffix}"
                if sidecar_arc not in restored_arcnames:
                    sidecar_path = db_dest.with_name(db_dest.name + ext_suffix)
                    norm_sidecar = normalize_windows_path(sidecar_path)
                    with contextlib.suppress(OSError):
                        if os.path.exists(norm_sidecar):
                            os.unlink(norm_sidecar)

    @staticmethod
    def _decrypt_dpv2_and_unpack(
        norm_path: str,
        remove_vault_after: bool,
        custom_pin: str | None,
        recovery_key: str | None,
        require_slot2_only: bool,
        target_override_dir: str | None,
        progress_cb: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> tuple[bool, int, str]:
        try:
            vault_size = os.path.getsize(norm_path)
            if vault_size < DPV2_HEADER_LEN + 21:
                return False, 0, "Tệp két mã hóa DPV2 bị hỏng hoặc dung lượng không hợp lệ."

            restored_count = 0
            bytes_restored = 0
            restored_arcnames: set[str] = set()
            restored_db_paths: list[tuple[str, str, Path]] = []
            target_roots: dict[str, Path] = {}
            seen_manifest = False

            with open(norm_path, "rb") as f:
                dek, stream_nonce_prefix = MultiFolderVaultAdapter._unwrap_dpv2_header(
                    f,
                    custom_pin=custom_pin,
                    recovery_key=recovery_key,
                    require_slot2_only=require_slot2_only,
                )
                reader = ChunkedAEADReader(f, dek, stream_nonce_prefix)

                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        return False, restored_count, "Đã hủy thao tác giải mã theo yêu cầu."

                    rec_type = reader.read_record_type_or_eof()
                    if rec_type is None:
                        break

                    if rec_type == _REC_HEADER:
                        (hdr_len,) = struct.unpack(">I", reader.read_exact(4))
                        if hdr_len > 16 * 1024 * 1024:
                            return False, 0, "Header luồng DPV2 không hợp lệ."
                        hdr_obj = json.loads(reader.read_exact(hdr_len).decode("utf-8"))
                        raw_buckets: dict[str, str] = hdr_obj.get("buckets", {})
                        target_roots = MultiFolderVaultAdapter._resolve_target_roots(
                            raw_buckets, target_override_dir
                        )
                        space_err = MultiFolderVaultAdapter._check_target_roots_space(
                            target_roots, fallback_min_bytes=0
                        )
                        if space_err:
                            return False, 0, space_err

                    elif rec_type == _REC_FILE:
                        bucket_len, rel_len = struct.unpack(">HH", reader.read_exact(4))
                        if bucket_len > 1024 or rel_len > 32768:
                            return False, restored_count, "Độ dài đường dẫn tệp trong két không hợp lệ."
                        idx_key = reader.read_exact(bucket_len).decode("utf-8")
                        rel_part = reader.read_exact(rel_len).decode("utf-8")
                        comp_mode, orig_size, mtime_ns = struct.unpack(
                            ">BQq", reader.read_exact(17)
                        )

                        target_root = target_roots.get(idx_key)
                        if target_root is None and target_override_dir is not None:
                            target_root = Path(target_override_dir)
                        if target_root is None:
                            # Drain frames safely if bucket unknown
                            while True:
                                (frame_len,) = struct.unpack(">I", reader.read_exact(4))
                                if frame_len == 0:
                                    break
                                reader.read_exact(frame_len)
                            reader.read_exact(32)
                            continue

                        dest_file = validate_safe_relative_path(target_root, rel_part)
                        free_err = MultiFolderVaultAdapter._check_target_roots_space(
                            {idx_key: target_root},
                            required_by_root={idx_key: orig_size},
                        )
                        if free_err:
                            return False, restored_count, free_err

                        os.makedirs(normalize_windows_path(dest_file.parent), exist_ok=True)
                        part_file = dest_file.with_name(
                            f".dp_part_{os.getpid()}_{restored_count}.tmp"
                        )
                        norm_part = normalize_windows_path(part_file)
                        norm_dest = normalize_windows_path(dest_file)

                        hasher = hashlib.sha256()
                        decomp = zlib.decompressobj() if comp_mode == COMP_ZLIB else None
                        written_total = 0

                        try:
                            with open(norm_part, "wb") as dst_f:
                                while True:
                                    if cancel_event is not None and cancel_event.is_set():
                                        raise InterruptedError("Đã hủy thao tác giải mã theo yêu cầu.")
                                    (frame_len,) = struct.unpack(">I", reader.read_exact(4))
                                    if frame_len == 0:
                                        break
                                    if frame_len > DPV2_CHUNK_SIZE:
                                        raise ValueError("Kích thước frame nén vượt giới hạn cho phép.")
                                    payload = reader.read_exact(frame_len)
                                    out_bytes = decomp.decompress(payload) if decomp else payload
                                    if out_bytes:
                                        written_total += len(out_bytes)
                                        if written_total > orig_size:
                                            raise ValueError("Dữ liệu giải nén vượt quá kích thước gốc.")
                                        hasher.update(out_bytes)
                                        dst_f.write(out_bytes)

                                if decomp is not None:
                                    tail = decomp.flush()
                                    if tail:
                                        written_total += len(tail)
                                        if written_total > orig_size:
                                            raise ValueError("Dữ liệu giải nén vượt quá kích thước gốc.")
                                        hasher.update(tail)
                                        dst_f.write(tail)

                            expected_digest = reader.read_exact(32)
                            if written_total != orig_size or hasher.digest() != expected_digest:
                                raise ValueError(
                                    f"Kiểm tra SHA-256 thất bại cho '{rel_part}'."
                                )

                            if os.path.exists(norm_dest):
                                with contextlib.suppress(OSError):
                                    os.chmod(norm_dest, 0o666)
                            os.replace(norm_part, norm_dest)
                            with contextlib.suppress(OSError):
                                os.utime(norm_dest, ns=(mtime_ns, mtime_ns))

                        except Exception:
                            with contextlib.suppress(OSError):
                                if os.path.exists(norm_part):
                                    os.unlink(norm_part)
                            raise

                        restored_arcnames.add(f"{idx_key}/{rel_part}")
                        if dest_file.suffix.lower() == ".db":
                            restored_db_paths.append((idx_key, rel_part, dest_file))

                        restored_count += 1
                        bytes_restored += orig_size
                        if progress_cb is not None:
                            progress_cb(bytes_restored, max(vault_size, bytes_restored), rel_part)

                    elif rec_type == _REC_MANIFEST:
                        (manifest_len,) = struct.unpack(">I", reader.read_exact(4))
                        if manifest_len > 128 * 1024 * 1024:
                            return False, restored_count, "Chỉ mục MANIFEST vượt quá giới hạn."
                        json.loads(reader.read_exact(manifest_len).decode("utf-8"))
                        seen_manifest = True
                    else:
                        return False, restored_count, f"Bản ghi không hợp lệ trong két: {rec_type}"

                reader.ensure_eof()

            if not seen_manifest:
                return False, restored_count, "Tệp két thiếu chỉ mục phục hồi MANIFEST."

            MultiFolderVaultAdapter._cleanup_orphan_sqlite_sidecars(
                restored_db_paths, restored_arcnames
            )

            if remove_vault_after:
                with contextlib.suppress(OSError):
                    os.unlink(norm_path)
                logger.info("Removed processed vault file %s", Path(norm_path).name)

            return True, restored_count, f"Phục hồi thành công {restored_count} tệp tin."

        except PathTraversalSecurityError as sec_err:
            logger.critical("Zip-Slip blocked during DPV2 unpack: %s", sec_err)
            return False, 0, f"Lỗi bảo mật đường dẫn: {sec_err}"
        except InterruptedError as cancel_err:
            return False, 0, str(cancel_err)
        except Exception as err:
            logger.error("Failed decrypting DPV2 vault %s: %s", norm_path, err)
            return False, 0, f"Giải mã thất bại: {err}"

    @staticmethod
    def _decrypt_v1_and_unpack(
        norm_path: str,
        remove_vault_after: bool,
        custom_pin: str | None,
        target_override_dir: str | None,
        progress_cb: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> tuple[bool, int, str]:
        min_len = SALT_LEN + NONCE_LEN + GCM_TAG_LEN
        try:
            if os.path.getsize(norm_path) <= min_len:
                return False, 0, "Tệp két mã hóa bị hỏng hoặc dung lượng không hợp lệ."

            with open(norm_path, "rb") as f:
                salt = f.read(SALT_LEN)
                nonce = f.read(NONCE_LEN)
                ciphertext = f.read()

            key = derive_vault_key(salt, custom_pin)
            aesgcm = AESGCM(key)
            plaintext = aesgcm.decrypt(nonce, ciphertext, None)

            restored_count = 0
            with zipfile.ZipFile(io.BytesIO(plaintext), "r") as zf:
                namelist = zf.namelist()
                if MANIFEST_FILENAME not in namelist:
                    return False, 0, "Tệp két thiếu chỉ mục phục hồi."

                manifest_raw = zf.read(MANIFEST_FILENAME)
                path_manifest: dict[str, str] = json.loads(manifest_raw.decode("utf-8"))
                target_roots = MultiFolderVaultAdapter._resolve_target_roots(
                    path_manifest, target_override_dir
                )

                # Pre-calculate required bytes per target root & check Zip-Slip upfront
                required_by_root: dict[str, int] = {}
                entries_to_extract: list[tuple[zipfile.ZipInfo, str, str, Path]] = []
                total_bytes = 0

                for info in zf.infolist():
                    item = info.filename
                    if info.is_dir() or item == MANIFEST_FILENAME or "/" not in item:
                        continue
                    idx_key, rel_part = item.split("/", 1)
                    target_root = target_roots.get(idx_key)
                    if target_root is None:
                        continue
                    dest_file = validate_safe_relative_path(target_root, rel_part)
                    required_by_root[idx_key] = required_by_root.get(idx_key, 0) + info.file_size
                    total_bytes += info.file_size
                    entries_to_extract.append((info, idx_key, rel_part, dest_file))

                space_err = MultiFolderVaultAdapter._check_target_roots_space(
                    target_roots, required_by_root=required_by_root
                )
                if space_err:
                    return False, 0, space_err

                restored_arcnames: set[str] = set()
                restored_db_paths: list[tuple[str, str, Path]] = []
                bytes_done = 0

                for info, idx_key, rel_part, dest_file in entries_to_extract:
                    if cancel_event is not None and cancel_event.is_set():
                        return False, restored_count, "Đã hủy thao tác giải mã theo yêu cầu."

                    os.makedirs(normalize_windows_path(dest_file.parent), exist_ok=True)
                    part_file = dest_file.with_name(
                        f".dp_part_{os.getpid()}_{restored_count}.tmp"
                    )
                    norm_part = normalize_windows_path(part_file)
                    norm_dest = normalize_windows_path(dest_file)

                    try:
                        with zf.open(info, "r") as src, open(norm_part, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        if os.path.exists(norm_dest):
                            with contextlib.suppress(OSError):
                                os.chmod(norm_dest, 0o666)
                        os.replace(norm_part, norm_dest)

                        if info.date_time and info.date_time[0] >= 1980:
                            dt = datetime(*info.date_time)
                            ts = dt.timestamp()
                            with contextlib.suppress(OSError):
                                os.utime(norm_dest, (ts, ts))
                    except Exception:
                        with contextlib.suppress(OSError):
                            if os.path.exists(norm_part):
                                os.unlink(norm_part)
                        raise

                    restored_arcnames.add(f"{idx_key}/{rel_part}")
                    if dest_file.suffix.lower() == ".db":
                        restored_db_paths.append((idx_key, rel_part, dest_file))

                    restored_count += 1
                    bytes_done += info.file_size
                    if progress_cb is not None:
                        progress_cb(bytes_done, max(total_bytes, 1), rel_part)

                MultiFolderVaultAdapter._cleanup_orphan_sqlite_sidecars(
                    restored_db_paths, restored_arcnames
                )

            if remove_vault_after:
                with contextlib.suppress(OSError):
                    os.unlink(norm_path)
                logger.info("Removed processed vault file %s", Path(norm_path).name)

            return True, restored_count, f"Phục hồi thành công {restored_count} tệp tin."
        except PathTraversalSecurityError as sec_err:
            logger.critical("Zip-Slip blocked during v1 unpack: %s", sec_err)
            return False, 0, f"Lỗi bảo mật đường dẫn: {sec_err}"
        except Exception as err:
            logger.error("Failed decrypting v1 vault %s: %s", norm_path, err)
            return False, 0, f"Giải mã thất bại: {err}"

    @staticmethod
    def _delete_single_file(norm_path: str, errors_out: list[str] | None = None) -> bool:
        try:
            os.unlink(norm_path)
            return True
        except PermissionError as err:
            # Retry once after clearing ReadOnly/Hidden/System NTFS attributes (e.g. desktop.ini)
            _clear_win32_special_attrs(norm_path)
            with contextlib.suppress(OSError):
                os.unlink(norm_path)
                return True
            logger.warning("PermissionError deleting %s: %s", norm_path, err)
            if errors_out is not None:
                errors_out.append(f"{norm_path}: {err}")
            return False
        except OSError as err:
            logger.warning("Error deleting file %s: %s", norm_path, err)
            if errors_out is not None:
                errors_out.append(f"{norm_path}: {err}")
            return False

    @staticmethod
    def wipe_sources(
        source_paths: list[str] | tuple[str, ...],
        keep_skeleton: bool = False,
        only_files: list[str] | tuple[str, ...] | None = None,
        extra_cache_dirs: list[str] | tuple[str, ...] | None = None,
        exclude_patterns: tuple[str, ...] = (),
        errors_out: list[str] | None = None,
    ) -> int:
        """Wipe verified source files, ignorable OS/lock noise, and subfolder trees.

        - When `only_files` is provided, deletes ONLY verified packed files plus
          ignorable system/lock noise (`desktop.ini`, `Thumbs.db`, 0-byte `LOCK`, etc.),
          guaranteeing any newly added real user file created mid-pack is untouched.
        - Always removes empty subdirectories (`root != walk_src`) so subfolder trees
          are never left exposed on PC.
        - When `keep_skeleton=False` (default for Data Protect), removes the root folder
          itself so the protected directory disappears completely.
        - When `keep_skeleton=True` (used for Zalo root buckets or explicit option),
          retains ONLY the empty level-1 root directory.
        """
        deleted_count = 0

        if only_files is not None:
            for raw_file in only_files:
                norm_f = normalize_windows_path(raw_file)
                if os.path.isfile(norm_f) and MultiFolderVaultAdapter._delete_single_file(
                    norm_f, errors_out=errors_out
                ):
                    deleted_count += 1

            if extra_cache_dirs:
                for cache_dir in extra_cache_dirs:
                    walk_cache = _extended_walk_path(cache_dir)
                    if not os.path.isdir(walk_cache):
                        continue
                    for root, _dirs, files in os.walk(walk_cache, topdown=False):
                        for fname in files:
                            f_norm = normalize_windows_path(os.path.join(root, fname))
                            if MultiFolderVaultAdapter._delete_single_file(f_norm):
                                deleted_count += 1
                        _remove_empty_dir(root)

            for raw_src in source_paths:
                walk_src = _extended_walk_path(raw_src)
                norm_src = normalize_windows_path(raw_src)
                if os.path.isdir(walk_src):
                    for root, _dirs, files in os.walk(walk_src, topdown=False):
                        for fname in files:
                            f_norm = normalize_windows_path(os.path.join(root, fname))
                            if is_ignorable_noise_file(f_norm, exclude_patterns):
                                MultiFolderVaultAdapter._delete_single_file(f_norm)
                        if root != walk_src:
                            _remove_empty_dir(root)
                    if not keep_skeleton:
                        _remove_empty_dir(walk_src)

                if keep_skeleton and not os.path.isfile(norm_src):
                    with contextlib.suppress(OSError):
                        os.makedirs(norm_src, exist_ok=True)
            return deleted_count

        # Full directory walk mode (direct caller without only_files)
        for raw_src in source_paths:
            walk_src = _extended_walk_path(raw_src)
            norm_src = normalize_windows_path(raw_src)
            if not os.path.exists(walk_src):
                if keep_skeleton:
                    with contextlib.suppress(OSError):
                        os.makedirs(norm_src, exist_ok=True)
                continue

            if os.path.isfile(norm_src):
                if MultiFolderVaultAdapter._delete_single_file(norm_src, errors_out=errors_out):
                    deleted_count += 1
            elif os.path.isdir(walk_src):
                for root, _dirs, files in os.walk(walk_src, topdown=False):
                    for fname in files:
                        f_norm = normalize_windows_path(os.path.join(root, fname))
                        if MultiFolderVaultAdapter._delete_single_file(
                            f_norm, errors_out=errors_out
                        ):
                            deleted_count += 1
                    if root != walk_src:
                        _remove_empty_dir(root)
                if not keep_skeleton:
                    _remove_empty_dir(walk_src)
                else:
                    with contextlib.suppress(OSError):
                        os.makedirs(norm_src, exist_ok=True)

        return deleted_count
