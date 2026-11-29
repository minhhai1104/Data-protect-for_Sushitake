"""Keyring credential store with safe encrypted AES-256-GCM + DPAPI fallback.

Stores NAS passwords and Telegram tokens in Windows Credential Manager
via 'keyring'. Provides an automatic fallback to an encrypted local vault
(AES-256-GCM + MachineGuid + Windows DPAPI) under %APPDATA%\\DataProtect\\.vault.enc
if the OS credential manager is unavailable (headless/CI).
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from src.adapters.security.app_paths import get_app_data_dir, get_legacy_app_data_dir
from src.adapters.security.hardware_key import (
    dpapi_protect,
    dpapi_unprotect,
    get_windows_machine_guid,
)
from src.domain.protocols import CredentialStore

keyring: Any
try:
    import keyring
    import keyring.errors
except ImportError:
    keyring = None

DEFAULT_SERVICE_NAME = "SynologyBackupApp"


class KeyringCredentialStore(CredentialStore):
    """Secure credential store leveraging Windows Credential Manager with AES-256-GCM fallback."""

    def __init__(
        self,
        default_service: str = DEFAULT_SERVICE_NAME,
        fallback_vault_path: str | Path | None = None,
        master_key: bytes | None = None,
        force_fallback: bool = False,
    ) -> None:
        """Initialize the credential store.

        Args:
            default_service: Default service name for Windows Credential Manager.
            fallback_vault_path: Path to encrypted fallback vault file, or ":memory:".
            master_key: 32-byte key for AES-256-GCM fallback. If None, derived from machine identity.
            force_fallback: If True, bypasses OS keyring entirely (useful for tests/CI).
        """
        self.default_service = default_service
        self.force_fallback = force_fallback
        self._memory_vault: dict[str, str] | None = None
        self.vault_path: Path | None = None
        self._legacy_vault_path: Path | None = None
        self._has_explicit_master_key = master_key is not None

        if fallback_vault_path is None:
            self.vault_path = get_app_data_dir() / ".vault.enc"
            self._legacy_vault_path = get_legacy_app_data_dir() / ".vault.enc"
        elif str(fallback_vault_path) == ":memory:":
            self.vault_path = None
            self._memory_vault = {}
        else:
            self.vault_path = Path(fallback_vault_path)

        # Derive or set 32-byte AES key
        if master_key is not None:
            if len(master_key) != 32:
                raise ValueError("master_key must be exactly 32 bytes for AES-256.")
            self._aes_key = master_key
        else:
            self._aes_key = self._derive_machine_key()

        # Check if OS keyring is functional
        self._keyring_available = not self.force_fallback and self._test_keyring()

    def save_password(self, service: str, username: str, password: str) -> None:
        """Store password in OS keyring or fallback encrypted vault."""
        svc = service or self.default_service
        if self._keyring_available:
            try:
                assert keyring is not None
                keyring.set_password(svc, username, password)
                return
            except Exception:
                self._keyring_available = False

        self._fallback_save(svc, username, password)

    def set_password(
        self,
        service_or_user: str,
        username_or_pwd: str,
        password: str | None = None,
    ) -> None:
        """Convenience alias supporting both set_password(svc, user, pwd) and set_password(user, pwd)."""
        if password is None:
            self.save_password(self.default_service, service_or_user, username_or_pwd)
        else:
            self.save_password(service_or_user, username_or_pwd, password)

    def get_password(self, service: str, username: str) -> str | None:
        """Retrieve password from OS keyring or fallback encrypted vault."""
        svc = service or self.default_service
        if self._keyring_available:
            try:
                assert keyring is not None
                val = keyring.get_password(svc, username)
                if val is not None:
                    return str(val)
            except Exception:
                self._keyring_available = False

        return self._fallback_get(svc, username)

    def delete_password(self, service: str, username: str) -> bool:
        """Delete password from OS keyring and fallback encrypted vault."""
        svc = service or self.default_service
        deleted = False

        if self._keyring_available:
            try:
                assert keyring is not None
                keyring.delete_password(svc, username)
                deleted = True
            except Exception:
                pass

        if self._fallback_delete(svc, username):
            deleted = True

        return deleted

    # ==========================================
    # Private Helpers & Fallback Vault Logic
    # ==========================================

    def _test_keyring(self) -> bool:
        """Probe if keyring backend is usable without crashing."""
        if keyring is None:
            return False
        try:
            test_svc = "__synology_probe_test__"
            test_user = "__probe__"
            keyring.set_password(test_svc, test_user, "probe_val")
            val = keyring.get_password(test_svc, test_user)
            keyring.delete_password(test_svc, test_user)
            return bool(val == "probe_val")
        except Exception:
            return False

    def _derive_machine_key(self) -> bytes:
        """Derive a stable 32-byte AES key bound to Windows MachineGuid and machine identity."""
        seed_components = [
            get_windows_machine_guid(),
            os.environ.get("COMPUTERNAME", "BACKUP_HOST"),
            os.environ.get("USERNAME", "DEFAULT_USER"),
            str(sys.platform),
        ]
        seed = ":".join(seed_components).encode("utf-8")
        salt = b"DataProtect.Vault.Salt.2026"

        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100_000,
        )
        return kdf.derive(seed)

    @staticmethod
    def _derive_legacy_machine_key() -> bytes:
        """Derive legacy SynologyBackupApp key (without MachineGuid) for safe read migration."""
        seed_components = [
            os.environ.get("COMPUTERNAME", "BACKUP_HOST"),
            os.environ.get("USERNAME", "DEFAULT_USER"),
            str(sys.platform),
        ]
        seed = ":".join(seed_components).encode("utf-8")
        salt = b"SynologyBackupApp.AegisVault.Salt.2026"

        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100_000,
        )
        return kdf.derive(seed)

    def _fallback_save(self, service: str, username: str, password: str) -> None:
        vault = self._load_vault()
        key = f"{service}:{username}"
        vault[key] = password
        self._save_vault(vault)

    def _fallback_get(self, service: str, username: str) -> str | None:
        vault = self._load_vault()
        key = f"{service}:{username}"
        return vault.get(key)

    def _fallback_delete(self, service: str, username: str) -> bool:
        vault = self._load_vault()
        key = f"{service}:{username}"
        if key in vault:
            del vault[key]
            self._save_vault(vault)
            return True
        return False

    @staticmethod
    def _decrypt_vault_blob(blob: bytes, aes_key: bytes) -> dict[str, str] | None:
        if len(blob) < 28:  # 12B nonce + 16B GCM tag
            return None
        nonce = blob[:12]
        ciphertext = blob[12:]
        aesgcm = AESGCM(aes_key)
        plaintext = aesgcm.decrypt(nonce, ciphertext, None)
        parsed = json.loads(plaintext.decode("utf-8"))
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items()}
        return None

    def _load_vault(self) -> dict[str, str]:
        if self._memory_vault is not None:
            return self._memory_vault

        read_path: Path | None = None
        if self.vault_path is not None and self.vault_path.is_file():
            read_path = self.vault_path
        elif self._legacy_vault_path is not None and self._legacy_vault_path.is_file():
            read_path = self._legacy_vault_path

        if read_path is None:
            return {}

        try:
            raw_data = read_path.read_bytes()
        except OSError:
            return {}

        candidate_blobs: list[bytes] = []
        if not self._has_explicit_master_key:
            with contextlib.suppress(Exception):
                candidate_blobs.append(dpapi_unprotect(raw_data))
        candidate_blobs.append(raw_data)

        keys_to_try = [self._aes_key]
        if not self._has_explicit_master_key:
            keys_to_try.append(self._derive_legacy_machine_key())

        for blob in candidate_blobs:
            for aes_key in keys_to_try:
                try:
                    parsed = self._decrypt_vault_blob(blob, aes_key)
                    if parsed is not None:
                        return parsed
                except Exception:
                    continue

        return {}

    def _save_vault(self, vault: dict[str, str]) -> None:
        if self._memory_vault is not None:
            self._memory_vault = vault
            return

        if self.vault_path is None:
            return

        self.vault_path.parent.mkdir(parents=True, exist_ok=True)
        plaintext = json.dumps(vault, ensure_ascii=False).encode("utf-8")
        nonce = os.urandom(12)
        aesgcm = AESGCM(self._aes_key)
        blob = nonce + aesgcm.encrypt(nonce, plaintext, None)

        if not self._has_explicit_master_key:
            with contextlib.suppress(Exception):
                blob = dpapi_protect(blob, description="DataProtect_CredentialVault")

        tmp_path = self.vault_path.with_name(f".{self.vault_path.name}.tmp.{os.getpid()}")
        try:
            tmp_path.write_bytes(blob)
            os.replace(tmp_path, self.vault_path)
        except Exception:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
            raise
