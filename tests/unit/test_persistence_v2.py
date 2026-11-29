"""Unit tests for SQLite Migration Version 2 and ZaloVaultConfig persistence."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import MIGRATIONS, SqliteDatabase
from src.domain.models import ZaloVaultConfig


@pytest.mark.unit
def test_migration_v2_creates_zalo_vault_configs_table(tmp_path: Path):
    """Fresh database migrates cleanly to version 2 with zalo_vault_configs table."""
    db_file = tmp_path / "fresh_v2.db"
    db = SqliteDatabase(db_file)
    version = db.run_migrations()

    assert version == len(MIGRATIONS)
    assert version >= 2

    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='zalo_vault_configs';"
        ).fetchone()
        assert row is not None

        migrations = conn.execute(
            "SELECT version FROM schema_migrations ORDER BY version ASC;"
        ).fetchall()
        assert [m["version"] for m in migrations] == list(range(1, len(MIGRATIONS) + 1))


@pytest.mark.unit
def test_migration_v1_to_v2_preserves_existing_data(tmp_path: Path):
    """Upgrading an existing v1 database to v2 preserves all v1 profiles and jobs."""
    db_file = tmp_path / "upgrade_v1_to_v2.db"

    # Manually create a v1 database state before v2 existed
    raw_conn = sqlite3.connect(db_file)
    raw_conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);"
    )
    raw_conn.executescript(MIGRATIONS[0])
    raw_conn.execute(
        "INSERT INTO schema_migrations (version, applied_at) VALUES (1, '2026-01-01T00:00:00+00:00');"
    )
    raw_conn.execute(
        """
        INSERT INTO nas_profiles (
            profile_id, name, protocol, host, port, username, credential_key, share_or_root
        ) VALUES ('prof_v1', 'Legacy NAS', 'SMB', '192.168.1.10', 445, 'admin', 'k1', 'Share');
        """
    )
    raw_conn.commit()
    raw_conn.close()

    # Now instantiate SqliteCatalogRepository -> triggers automatic v2 migration
    db = SqliteDatabase(db_file)
    repo = SqliteCatalogRepository(db)

    # Verify v1 profile is completely intact
    prof = repo.get_profile("prof_v1")
    assert prof is not None
    assert prof.name == "Legacy NAS"

    # Verify v2 table is now active and writable
    with db.get_connection() as conn:
        v_row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations;").fetchone()
        assert v_row["v"] == len(MIGRATIONS)


@pytest.mark.unit
def test_zalo_vault_config_crud_roundtrip(tmp_path: Path):
    """Test saving, fetching, and updating ZaloVaultConfig in SqliteCatalogRepository."""
    db = SqliteDatabase(tmp_path / "vault_repo.db")
    repo = SqliteCatalogRepository(db)

    assert repo.get_zalo_vault_config() is None

    verified_ts = datetime(2026, 11, 11, 6, 30, 0, tzinfo=UTC)
    cfg = ZaloVaultConfig(
        vault_id="zalo_vault_default",
        nas_profile_id="prof_syno_ts",
        remote_vault_root="ZaloPrivacyVault/WorkPC",
        zalo_data_dir=r"C:\Users\Alice\AppData\Roaming\ZaloData",
        zalo_pc_dir=r"C:\Users\Alice\AppData\Local\ZaloPC",
        zalo_received_dir=r"C:\Users\Alice\Documents\Zalo Received Files",
        extra_dirs=(r"D:\ZaloExtra",),
        skip_browser_cache=False,
        wipe_windows_traces=True,
        auto_sync_interval_minutes=15,
        auto_wipe_on_tailscale_drop=True,
        last_verified_backup_at=verified_ts,
    )
    repo.save_zalo_vault_config(cfg)

    loaded = repo.get_zalo_vault_config("zalo_vault_default")
    assert loaded == cfg

    # Update existing config
    updated = ZaloVaultConfig(
        vault_id="zalo_vault_default",
        nas_profile_id="prof_syno_new",
        remote_vault_root="ZaloPrivacyVault/Updated",
        auto_sync_interval_minutes=30,
        auto_wipe_on_tailscale_drop=False,
        last_verified_backup_at=None,
    )
    repo.save_zalo_vault_config(updated)

    reloaded = repo.get_zalo_vault_config()
    assert reloaded == updated
