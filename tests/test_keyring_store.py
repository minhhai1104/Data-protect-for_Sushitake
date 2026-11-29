"""Unit tests for Keyring credential store with encrypted fallback."""

from pathlib import Path

from src.adapters.security.keyring_store import KeyringCredentialStore


def test_in_memory_vault():
    store = KeyringCredentialStore(
        fallback_vault_path=":memory:",
        force_fallback=True,
    )

    # 1. Non-existent returns None
    assert store.get_password("TestService", "user1") is None

    # 2. Save and get
    store.save_password("TestService", "user1", "SuperSecretP@ss1")
    assert store.get_password("TestService", "user1") == "SuperSecretP@ss1"

    # 3. Overwrite
    store.save_password("TestService", "user1", "UpdatedP@ssword2")
    assert store.get_password("TestService", "user1") == "UpdatedP@ssword2"

    # 4. Multiple users
    store.save_password("TestService", "user2", "AnotherSecret")
    assert store.get_password("TestService", "user2") == "AnotherSecret"
    assert store.get_password("TestService", "user1") == "UpdatedP@ssword2"

    # 5. Delete
    deleted = store.delete_password("TestService", "user1")
    assert deleted is True
    assert store.get_password("TestService", "user1") is None
    assert store.delete_password("TestService", "user1") is False


def test_encrypted_file_vault(tmp_path: Path):
    vault_file = tmp_path / "secure_vault.enc"
    master_key = b"12345678901234567890123456789012"  # 32 bytes

    store = KeyringCredentialStore(
        fallback_vault_path=vault_file,
        master_key=master_key,
        force_fallback=True,
    )

    store.save_password("SynologyApp", "syno_admin", "P@ssw0rd123!")
    assert vault_file.exists()

    # The raw file on disk must be encrypted (not plaintext)
    raw_content = vault_file.read_bytes()
    assert b"P@ssw0rd123!" not in raw_content
    assert b"syno_admin" not in raw_content

    # Reopen store from disk with same key
    reopened_store = KeyringCredentialStore(
        fallback_vault_path=vault_file,
        master_key=master_key,
        force_fallback=True,
    )
    assert reopened_store.get_password("SynologyApp", "syno_admin") == "P@ssw0rd123!"

    # Wrong key cannot decrypt
    wrong_key = b"wrongkeywrongkeywrongkeywrongkey"
    bad_store = KeyringCredentialStore(
        fallback_vault_path=vault_file,
        master_key=wrong_key,
        force_fallback=True,
    )
    assert bad_store.get_password("SynologyApp", "syno_admin") is None


def test_default_path_and_legacy_fallback_migration_read(tmp_path: Path, monkeypatch):
    import json
    import os

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    dp_dir = tmp_path / "DataProtect"
    legacy_dir = tmp_path / "SynologyBackupApp"
    dp_dir.mkdir()
    legacy_dir.mkdir()

    monkeypatch.setattr("src.adapters.security.keyring_store.get_app_data_dir", lambda: dp_dir)
    monkeypatch.setattr("src.adapters.security.keyring_store.get_legacy_app_data_dir", lambda: legacy_dir)

    # Seed legacy .vault.enc encrypted with legacy machine key
    legacy_key = KeyringCredentialStore._derive_legacy_machine_key()
    nonce = os.urandom(12)
    payload = json.dumps({"SynologyBackupApp:nas_old": "LegacySecret!"}).encode("utf-8")
    (legacy_dir / ".vault.enc").write_bytes(nonce + AESGCM(legacy_key).encrypt(nonce, payload, None))

    store = KeyringCredentialStore(force_fallback=True)
    assert store.vault_path == dp_dir / ".vault.enc"
    assert store.get_password("SynologyBackupApp", "nas_old") == "LegacySecret!"

