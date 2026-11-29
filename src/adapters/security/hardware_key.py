"""Hardware-Bound Cryptographic Key Provider & Recovery Key Manager.

Provides hardware-anchored secrets blending Windows DPAPI (Data Protection API),
TPM, and unique Windows MachineGuid:
- Slot 1 (DPV2): hw_secret || MachineGuid (independent of COMPUTERNAME/USERNAME).
- Slot 2 (DPV2): Master Recovery Key (DP-XXXX-...) sealed in rk_seal.bin + CredentialStore.
- Legacy v1 seed: Preserved intact via get_hardware_bound_seed() for backward decryption.
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import re
import secrets
import shutil
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import TYPE_CHECKING

from src.adapters.security.app_paths import get_app_data_dir

if TYPE_CHECKING:
    from src.domain.protocols import CredentialStore

logger = logging.getLogger(__name__)

# Unambiguous 32-char alphabet (5 bits/char -> 24 chars = 120 bits entropy)
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_RECOVERY_GROUP_COUNT = 6
_RECOVERY_GROUP_LEN = 4
_RECOVERY_SERVICE = "DataProtect"
_RECOVERY_USERNAME = "master_recovery_key"

# Windows Crypt32 constants and structures for DPAPI
if sys.platform == "win32":
    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]


def get_windows_machine_guid() -> str:
    """Retrieve unique 128-bit MachineGuid from Windows Registry.

    Returns:
        Hex-hyphenated UUID string (e.g. 'e55a09e2-5ec5-4ab3-9fdc-9e5b738d0241')
        or a fallback machine identifier if unavailable/non-Windows.
    """
    if sys.platform != "win32":
        return os.environ.get("COMPUTERNAME", "NON_WINDOWS_MACHINE")

    try:
        import winreg

        access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            access,
        ) as key:
            guid, _ = winreg.QueryValueEx(key, "MachineGuid")
            if isinstance(guid, str) and len(guid) >= 16:
                return guid
    except Exception as err:
        logger.warning("Could not query Windows MachineGuid: %s", err)

    return os.environ.get("COMPUTERNAME", "FALLBACK_MACHINE_ID")


def dpapi_protect(plaintext: bytes, description: str = "DataProtect_HardwareSecret") -> bytes:
    """Encrypt byte payload using Windows DPAPI (CryptProtectData).

    Tied strictly to the current Windows user and machine TPM/LSA secrets.
    Never falls back to plaintext on Windows.
    """
    if sys.platform != "win32":
        # For non-Windows test environments, return self-contained masked bytes
        return b"MOCK_DPAPI:" + plaintext

    try:
        in_blob = DATA_BLOB(
            len(plaintext),
            ctypes.cast(ctypes.create_string_buffer(plaintext), ctypes.POINTER(ctypes.c_char)),
        )
        out_blob = DATA_BLOB()
        # Flags: CRYPTPROTECT_UI_FORBIDDEN = 0x1
        flags = 0x1
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            description,
            None,
            None,
            None,
            flags,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise OSError(f"CryptProtectData failed with error code: {ctypes.GetLastError()}")

        ciphertext = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)
        return ciphertext
    except Exception as err:
        raise PermissionError(f"Windows DPAPI protection failed: {err}") from err


def dpapi_unprotect(ciphertext: bytes) -> bytes:
    """Decrypt byte payload using Windows DPAPI (CryptUnprotectData).

    Supports legacy FALLBACK_DPAPI: payloads for backward compatibility when reading,
    and MOCK_DPAPI: for non-Windows test environments.
    """
    if ciphertext.startswith(b"MOCK_DPAPI:"):
        return ciphertext[len(b"MOCK_DPAPI:"):]
    if ciphertext.startswith(b"FALLBACK_DPAPI:"):
        return ciphertext[len(b"FALLBACK_DPAPI:"):]

    if sys.platform != "win32":
        return ciphertext

    try:
        in_blob = DATA_BLOB(
            len(ciphertext),
            ctypes.cast(ctypes.create_string_buffer(ciphertext), ctypes.POINTER(ctypes.c_char)),
        )
        out_blob = DATA_BLOB()
        flags = 0x1
        ok = ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            flags,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise OSError(f"CryptUnprotectData failed with error code: {ctypes.GetLastError()}")

        plaintext = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)
        return plaintext
    except Exception as err:
        raise PermissionError(
            f"DPAPI decryption failed (file might be on another machine or profile): {err}"
        ) from err


def _backup_corrupt_key_file(key_file: Path) -> Path | None:
    """Create a timestamped backup copy without modifying or deleting the original file."""
    ts = int(time.time())
    backup_path = key_file.with_name(f"{key_file.name}.corrupt.{ts}")
    if backup_path.exists():
        backup_path = key_file.with_name(f"{key_file.name}.corrupt.{time.time_ns()}")
    try:
        shutil.copy2(key_file, backup_path)
        logger.critical("Backed up unreadable/corrupt key file %s -> %s", key_file, backup_path)
        return backup_path
    except OSError as backup_err:
        logger.error("Could not create backup of %s: %s", key_file, backup_err)
        return None


def _atomic_write_bytes(target_path: Path, payload: bytes) -> None:
    """Atomically write bytes to target_path using a staging file + os.replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_bytes(payload)
        os.replace(tmp_path, target_path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def get_hardware_master_secret(storage_dir: Path | None = None) -> bytes:
    """Return a 32-byte hardware-anchored master secret.

    If hw_master.bin does not exist or is 0 bytes, generates a 32-byte random secret,
    protects it with DPAPI, and writes it atomically.
    If hw_master.bin exists and is non-empty, NEVER overwrites or deletes it on error;
    instead creates a .corrupt.<ts> backup copy and raises PermissionError.
    """
    resolved_dir = Path(storage_dir) if storage_dir is not None else get_app_data_dir()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    key_file = resolved_dir / "hw_master.bin"

    if key_file.is_file():
        try:
            enc_data = key_file.read_bytes()
        except OSError as err:
            _backup_corrupt_key_file(key_file)
            raise PermissionError(
                f"Cannot read existing hardware master key '{key_file}': {err}"
            ) from err

        if len(enc_data) > 0:
            try:
                secret = dpapi_unprotect(enc_data)
            except Exception as err:
                _backup_corrupt_key_file(key_file)
                raise PermissionError(
                    f"DPAPI failed to unprotect existing '{key_file}' (original preserved): {err}"
                ) from err

            if len(secret) != 32:
                _backup_corrupt_key_file(key_file)
                raise PermissionError(
                    f"Existing '{key_file}' unprotected to invalid length ({len(secret)} bytes); "
                    "original preserved."
                )
            return secret

        logger.warning("Existing '%s' is empty (0 bytes); initializing new master key.", key_file)

    new_secret = os.urandom(32)
    enc_data = dpapi_protect(new_secret)
    _atomic_write_bytes(key_file, enc_data)
    return new_secret


def derive_slot1_hardware_secret(storage_dir: Path | None = None) -> bytes:
    """Derive DPV2 Slot 1 hardware secret using ONLY hw_secret || MachineGuid.

    Excludes COMPUTERNAME and USERNAME so renaming the PC or changing display
    names will never invalidate encrypted vaults.
    """
    hw_secret = get_hardware_master_secret(storage_dir=storage_dir)
    machine_guid = get_windows_machine_guid()
    return hw_secret + machine_guid.encode("utf-8")


def get_hardware_bound_seed(custom_pin: str | None = None) -> bytes:
    """Generate legacy v1 multi-factor hardware-bound cryptographic seed.

    Preserved for 100% backward compatibility with existing v1 vault decryption.
    """
    hw_secret = get_hardware_master_secret()
    machine_guid = get_windows_machine_guid()
    comp_name = os.environ.get("COMPUTERNAME", "PC")
    user_name = os.environ.get("USERNAME", "USER")
    platform_name = str(sys.platform)

    parts: list[bytes] = [
        hw_secret,
        machine_guid.encode("utf-8"),
        comp_name.encode("utf-8"),
        user_name.encode("utf-8"),
        platform_name.encode("utf-8"),
    ]
    if custom_pin:
        parts.append(custom_pin.encode("utf-8"))

    return b":::".join(parts)


def normalize_recovery_key(raw: str) -> str:
    """Normalize a recovery key by removing hyphens/whitespace and uppercasing."""
    return re.sub(r"[\s\-]+", "", raw.strip()).upper()


def _generate_recovery_key_string() -> str:
    """Generate a 120-bit entropy recovery key formatted as DP-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX."""
    total_chars = _RECOVERY_GROUP_COUNT * _RECOVERY_GROUP_LEN
    chars = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(total_chars))
    groups = [
        chars[i : i + _RECOVERY_GROUP_LEN]
        for i in range(0, total_chars, _RECOVERY_GROUP_LEN)
    ]
    return "DP-" + "-".join(groups)


def _format_recovery_key_display(raw_or_norm: str) -> str:
    """Format a normalized or formatted recovery key consistently for display."""
    norm = normalize_recovery_key(raw_or_norm)
    if norm.startswith("DP") and len(norm) == 2 + (_RECOVERY_GROUP_COUNT * _RECOVERY_GROUP_LEN):
        body = norm[2:]
        groups = [
            body[i : i + _RECOVERY_GROUP_LEN]
            for i in range(0, len(body), _RECOVERY_GROUP_LEN)
        ]
        return "DP-" + "-".join(groups)
    return raw_or_norm.strip().upper()


def get_or_create_recovery_key(
    credential_store: CredentialStore | None = None,
    storage_dir: Path | None = None,
) -> str:
    """Retrieve or generate the machine's DPV2 Slot 2 Master Recovery Key.

    Stored DPAPI-sealed in %APPDATA%\\DataProtect\\rk_seal.bin (and optionally mirrored
    into the provided CredentialStore). Returns display format DP-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX.
    """
    resolved_dir = Path(storage_dir) if storage_dir is not None else get_app_data_dir()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    rk_file = resolved_dir / "rk_seal.bin"

    if rk_file.is_file():
        try:
            enc_data = rk_file.read_bytes()
        except OSError as err:
            _backup_corrupt_key_file(rk_file)
            raise PermissionError(f"Cannot read existing recovery key seal '{rk_file}': {err}") from err

        if len(enc_data) > 0:
            try:
                raw_key = dpapi_unprotect(enc_data).decode("utf-8").strip()
            except Exception as err:
                _backup_corrupt_key_file(rk_file)
                if credential_store is not None:
                    with contextlib.suppress(Exception):
                        stored = credential_store.get_password(_RECOVERY_SERVICE, _RECOVERY_USERNAME)
                        if stored and len(normalize_recovery_key(stored)) >= 16:
                            return _format_recovery_key_display(stored)
                raise PermissionError(
                    f"DPAPI failed to unprotect '{rk_file}' (original preserved): {err}"
                ) from err

            if len(normalize_recovery_key(raw_key)) >= 16:
                formatted = _format_recovery_key_display(raw_key)
                if credential_store is not None:
                    with contextlib.suppress(Exception):
                        if not credential_store.get_password(_RECOVERY_SERVICE, _RECOVERY_USERNAME):
                            credential_store.save_password(
                                _RECOVERY_SERVICE, _RECOVERY_USERNAME, formatted
                            )
                return formatted

            _backup_corrupt_key_file(rk_file)
            raise PermissionError(f"Recovery key seal '{rk_file}' contains invalid key data.")

    if credential_store is not None:
        with contextlib.suppress(Exception):
            existing = credential_store.get_password(_RECOVERY_SERVICE, _RECOVERY_USERNAME)
            if existing and len(normalize_recovery_key(existing)) >= 16:
                formatted = _format_recovery_key_display(existing)
                _atomic_write_bytes(
                    rk_file,
                    dpapi_protect(formatted.encode("utf-8"), description="DataProtect_RecoveryKey"),
                )
                return formatted

    new_key = _generate_recovery_key_string()
    _atomic_write_bytes(
        rk_file,
        dpapi_protect(new_key.encode("utf-8"), description="DataProtect_RecoveryKey"),
    )
    if credential_store is not None:
        with contextlib.suppress(Exception):
            credential_store.save_password(_RECOVERY_SERVICE, _RECOVERY_USERNAME, new_key)
    return new_key
