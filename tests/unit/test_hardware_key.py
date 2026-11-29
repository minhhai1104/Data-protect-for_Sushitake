"""Unit tests for Hardware-Bound Cryptographic Key Provider, Recovery Key & AppPaths."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from src.adapters.security.app_paths import get_app_data_dir, migrate_legacy_appdata_once
from src.adapters.security.hardware_key import (
    derive_slot1_hardware_secret,
    dpapi_protect,
    dpapi_unprotect,
    get_hardware_bound_seed,
    get_hardware_master_secret,
    get_or_create_recovery_key,
    get_windows_machine_guid,
    normalize_recovery_key,
)
from src.adapters.security.keyring_store import KeyringCredentialStore


def test_get_windows_machine_guid():
    guid = get_windows_machine_guid()
    assert isinstance(guid, str)
    assert len(guid) >= 1


def test_dpapi_roundtrip():
    secret = b"hardware_super_secret_payload_2026"
    encrypted = dpapi_protect(secret)
    assert encrypted != secret
    decrypted = dpapi_unprotect(encrypted)
    assert decrypted == secret


def test_dpapi_unprotect_still_reads_legacy_fallback_prefix():
    legacy = b"FALLBACK_DPAPI:legacy_secret_bytes"
    assert dpapi_unprotect(legacy) == b"legacy_secret_bytes"


def test_dpapi_protect_never_writes_plaintext_fallback_on_win32_failure(monkeypatch):
    import sys

    if sys.platform != "win32":
        pytest.skip("Win32 CryptProtectData failure behavior applies on Windows")

    with (
        patch("ctypes.windll.crypt32.CryptProtectData", return_value=0),
        pytest.raises(PermissionError),
    ):
        dpapi_protect(b"super_secret")


def test_get_hardware_master_secret(tmp_path: Path):
    s1 = get_hardware_master_secret(storage_dir=tmp_path)
    s2 = get_hardware_master_secret(storage_dir=tmp_path)
    assert isinstance(s1, bytes)
    assert len(s1) == 32
    assert s1 == s2  # Consistent across calls


def test_hw_master_never_overwritten_on_dpapi_failure(tmp_path: Path):
    key_file = tmp_path / "hw_master.bin"
    corrupt_bytes = b"UNPROTECTABLE_DPAPI_BLOB_FROM_OTHER_PROFILE_12345"
    key_file.write_bytes(corrupt_bytes)

    with (
        patch(
            "src.adapters.security.hardware_key.dpapi_unprotect",
            side_effect=PermissionError("DPAPI profile mismatch"),
        ),
        pytest.raises(PermissionError),
    ):
        get_hardware_master_secret(storage_dir=tmp_path)

    # Original hw_master.bin MUST remain untouched
    assert key_file.is_file()
    assert key_file.read_bytes() == corrupt_bytes

    # A timestamped backup copy MUST have been created
    backups = list(tmp_path.glob("hw_master.bin.corrupt.*"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == corrupt_bytes


def test_hw_master_empty_0_byte_file_reinitialized(tmp_path: Path):
    key_file = tmp_path / "hw_master.bin"
    key_file.write_bytes(b"")

    secret = get_hardware_master_secret(storage_dir=tmp_path)
    assert len(secret) == 32
    assert key_file.stat().st_size > 0


def test_derive_slot1_independent_of_computername_and_username(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", "PC-ALPHA")
    monkeypatch.setenv("USERNAME", "Alice")
    # Also ensure get_windows_machine_guid is stable across hostname changes
    with patch(
        "src.adapters.security.hardware_key.get_windows_machine_guid",
        return_value="e55a09e2-5ec5-4ab3-9fdc-9e5b738d0241",
    ):
        slot1_a = derive_slot1_hardware_secret(storage_dir=tmp_path)

        monkeypatch.setenv("COMPUTERNAME", "PC-RENAMED-BETA")
        monkeypatch.setenv("USERNAME", "BobAdmin")
        slot1_b = derive_slot1_hardware_secret(storage_dir=tmp_path)

    assert slot1_a == slot1_b


def test_get_hardware_bound_seed(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        "src.adapters.security.hardware_key.get_app_data_dir",
        lambda: tmp_path,
    )
    seed1 = get_hardware_bound_seed()
    seed2 = get_hardware_bound_seed()
    assert seed1 == seed2

    seed_with_pin = get_hardware_bound_seed(custom_pin="123456")
    assert seed_with_pin != seed1


def test_recovery_key_generation_and_normalization(tmp_path: Path):
    store = KeyringCredentialStore(fallback_vault_path=":memory:", force_fallback=True)
    rk1 = get_or_create_recovery_key(credential_store=store, storage_dir=tmp_path)
    assert rk1.startswith("DP-")
    parts = rk1.split("-")
    assert len(parts) == 7  # DP + 6 groups of 4
    assert all(len(g) == 4 for g in parts[1:])

    # Persisted identically on subsequent calls and mirrored into CredentialStore
    rk2 = get_or_create_recovery_key(storage_dir=tmp_path)
    assert rk2 == rk1
    assert store.get_password("DataProtect", "master_recovery_key") == rk1

    # Normalization strips whitespace/hyphens and uppercases
    raw_user_input = f"  {rk1.lower().replace('-', ' ')}  "
    assert normalize_recovery_key(raw_user_input) == rk1.replace("-", "")


def test_app_paths_get_dir_and_safe_legacy_migration(tmp_path: Path, monkeypatch):
    # Skip automatically in pytest when called with no args
    assert os.environ.get("PYTEST_CURRENT_TEST")
    assert migrate_legacy_appdata_once() == []

    legacy_app = tmp_path / "SynologyBackupApp"
    legacy_zalo = tmp_path / "ZaloNASVault"
    target_dp = tmp_path / "DataProtect"
    legacy_app.mkdir()
    legacy_zalo.mkdir()
    target_dp.mkdir()

    # Pre-existing hw_master.bin and backup_catalog.db at destination MUST NOT be overwritten
    existing_hw = b"EXISTING_HW_MASTER_DO_NOT_TOUCH"
    (target_dp / "hw_master.bin").write_bytes(existing_hw)
    (target_dp / "backup_catalog.db").write_bytes(b"NEW_DB_KEEP_ME")

    (legacy_app / "hw_master.bin").write_bytes(b"OLD_HW_MUST_BE_IGNORED")
    (legacy_app / "backup_catalog.db").write_bytes(b"OLD_DB")
    (legacy_app / ".vault.enc").write_bytes(b"OLD_VAULT_ENC")
    (legacy_app / "multi_vault_jobs.json").write_text("[]", encoding="utf-8")
    (legacy_app / "security_auth_config.json").write_text("{}", encoding="utf-8")
    (legacy_zalo / "delta_vault.enc").write_bytes(b"OLD_DELTA")

    migrated = migrate_legacy_appdata_once(
        target_dir=target_dp,
        legacy_dir=legacy_app,
        legacy_zalo_dir=legacy_zalo,
    )
    migrated_names = {p.name for p in migrated}
    assert migrated_names == {
        ".vault.enc",
        "multi_vault_jobs.json",
        "security_auth_config.json",
        "delta_vault.enc",
    }

    # Protected/existing files preserved; originals kept as backups
    assert (target_dp / "hw_master.bin").read_bytes() == existing_hw
    assert (target_dp / "backup_catalog.db").read_bytes() == b"NEW_DB_KEEP_ME"
    assert (target_dp / ".vault.enc").read_bytes() == b"OLD_VAULT_ENC"
    assert (target_dp / "delta_vault.enc").read_bytes() == b"OLD_DELTA"
    assert (legacy_app / ".vault.enc").is_file()

    # Verify get_app_data_dir resolves under APPDATA/HOME cleanly
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    resolved = get_app_data_dir()
    assert resolved.is_dir()
    assert resolved.name == "DataProtect"
