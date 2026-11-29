"""Unit tests for SQLite database and CatalogRepository implementation."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.domain.enums import (
    CleanupMode,
    DestinationMode,
    FileTransferStatus,
    PostBackupAction,
    ProtocolType,
    ScheduleType,
)
from src.domain.models import (
    BackupJob,
    CleanupConfig,
    FilterRule,
    FolderMapping,
    JobRunSummary,
    NasProfile,
    NotificationConfig,
    PostActionConfig,
    ScheduleConfig,
)


@pytest.fixture
def repo(tmp_path: Path) -> SqliteCatalogRepository:
    db_file = tmp_path / "test_catalog.db"
    db = SqliteDatabase(db_file)
    return SqliteCatalogRepository(db)


def test_migrations_and_profile_crud(repo: SqliteCatalogRepository):
    profile = NasProfile(
        profile_id="syno_1",
        name="Office Synology DS920+",
        protocol=ProtocolType.SMB,
        host="192.168.1.50",
        port=445,
        username="backup_svc",
        credential_key="syno_1_key",
        share_or_root="Backups",
        mac_address="00:11:32:AA:BB:CC",
        timeout_sec=45,
        passive_mode=True,
    )

    # 1. Save profile
    repo.save_profile(profile)

    # 2. Retrieve profile
    fetched = repo.get_profile("syno_1")
    assert fetched is not None
    assert fetched.name == "Office Synology DS920+"
    assert fetched.protocol == ProtocolType.SMB
    assert fetched.host == "192.168.1.50"
    assert fetched.port == 445
    assert fetched.mac_address == "00:11:32:AA:BB:CC"

    # 3. List profiles
    profiles = repo.list_profiles()
    assert len(profiles) == 1
    assert profiles[0].profile_id == "syno_1"

    # 4. Update profile
    updated = NasProfile(
        profile_id="syno_1",
        name="Office Synology Updated",
        protocol=ProtocolType.SFTP,
        host="192.168.1.55",
        port=22,
        username="backup_svc",
        credential_key="syno_1_key",
        share_or_root="/volume1/backups",
    )
    repo.save_profile(updated)
    fetched_updated = repo.get_profile("syno_1")
    assert fetched_updated is not None
    assert fetched_updated.name == "Office Synology Updated"
    assert fetched_updated.protocol == ProtocolType.SFTP

    # 5. Delete profile
    deleted = repo.delete_profile("syno_1")
    assert deleted is True
    assert repo.get_profile("syno_1") is None


def test_backup_job_crud_with_mappings(repo: SqliteCatalogRepository):
    # Setup profile first
    profile = NasProfile(
        profile_id="syno_job",
        name="Synology Target",
        protocol=ProtocolType.SMB,
        host="10.0.0.10",
        port=445,
        username="admin",
        credential_key="key_1",
        share_or_root="Vault",
    )
    repo.save_profile(profile)

    mapping1 = FolderMapping(
        mapping_id="m1",
        source_dir="D:/Projects",
        destination_subpath="Projects",
        enabled=True,
    )
    mapping2 = FolderMapping(
        mapping_id="m2",
        source_dir="D:/Photos",
        destination_subpath="Photos",
        enabled=False,
    )

    job = BackupJob(
        job_id="job_full",
        name="Nightly Sync",
        nas_profile_id="syno_job",
        folder_mappings=(mapping1, mapping2),
        destination_mode=DestinationMode.INCREMENTAL_TREE,
        filter_rule=FilterRule(
            exclude_patterns=("*.tmp", "*.log"),
            include_extensions=(".docx", ".pdf", ".jpg"),
            older_than_days=7,
        ),
        cleanup_config=CleanupConfig(
            cleanup_mode=CleanupMode.RECYCLE_BIN,
            keep_folder_structure=True,
            require_sha256_verification=True,
        ),
        schedule_config=ScheduleConfig(
            schedule_type=ScheduleType.DAILY,
            time_of_day="23:30",
            days_of_week=(0, 1, 2, 3, 4),
            interval_minutes=120,
        ),
        post_action_config=PostActionConfig(
            action=PostBackupAction.SHUTDOWN,
            countdown_seconds=60,
            only_on_success=True,
        ),
        notification_config=NotificationConfig(
            enable_windows_toast=True,
            enable_telegram=True,
            telegram_chat_id="12345678",
        ),
        chunk_size_bytes=2 * 1024 * 1024,
        enabled=True,
        last_run_at=datetime(2026, 11, 10, 8, 0, 0, tzinfo=UTC),
    )

    # 1. Save job
    repo.save_job(job)

    # 2. Get job
    fetched = repo.get_job("job_full")
    assert fetched is not None
    assert fetched.name == "Nightly Sync"
    assert len(fetched.folder_mappings) == 2
    assert fetched.folder_mappings[0].source_dir == "D:/Projects"
    assert fetched.filter_rule.older_than_days == 7
    assert fetched.cleanup_config.cleanup_mode == CleanupMode.RECYCLE_BIN
    assert fetched.schedule_config.time_of_day == "23:30"
    assert fetched.post_action_config.action == PostBackupAction.SHUTDOWN
    assert fetched.notification_config.telegram_chat_id == "12345678"
    assert fetched.chunk_size_bytes == 2 * 1024 * 1024

    # 3. List jobs
    all_jobs = repo.list_jobs()
    assert len(all_jobs) == 1

    # 4. Cannot delete profile when referenced by job (Foreign Key Restrict)
    cannot_delete = repo.delete_profile("syno_job")
    assert cannot_delete is False
    assert repo.get_profile("syno_job") is not None

    # 5. Delete job
    deleted = repo.delete_job("job_full")
    assert deleted is True
    assert repo.get_job("job_full") is None

    # Now profile can be deleted
    assert repo.delete_profile("syno_job") is True


def test_job_runs_and_file_logs(repo: SqliteCatalogRepository):
    # Setup prerequisite profile and job
    profile = NasProfile(
        profile_id="p1",
        name="P1",
        protocol=ProtocolType.FTP,
        host="nas.local",
        port=21,
        username="u",
        credential_key="k",
        share_or_root="/",
    )
    repo.save_profile(profile)

    job = BackupJob(
        job_id="j1",
        name="J1",
        nas_profile_id="p1",
        folder_mappings=(),
    )
    repo.save_job(job)

    now = datetime.now(UTC)
    summary = JobRunSummary(
        run_id="run_101",
        job_id="j1",
        started_at=now,
        finished_at=None,
        is_dry_run=False,
        status="RUNNING",
        total_files=10,
        uploaded_files=3,
        verified_files=3,
        deleted_source_files=0,
        skipped_files=2,
        failed_files=0,
        total_bytes_transferred=1048576,
        freed_pc_bytes=0,
        average_speed_bps=524288.0,
        error_messages=(),
    )

    # 1. Create Job Run
    repo.create_job_run(summary)
    fetched_run = repo.get_job_run("run_101")
    assert fetched_run is not None
    assert fetched_run.status == "RUNNING"
    assert fetched_run.uploaded_files == 3

    # 2. Update Job Run to COMPLETED
    updated_summary = JobRunSummary(
        run_id="run_101",
        job_id="j1",
        started_at=now,
        finished_at=now,
        is_dry_run=False,
        status="COMPLETED",
        total_files=10,
        uploaded_files=8,
        verified_files=8,
        deleted_source_files=0,
        skipped_files=2,
        failed_files=0,
        total_bytes_transferred=20971520,
        freed_pc_bytes=0,
        average_speed_bps=1048576.0,
        error_messages=(),
    )
    repo.update_job_run(updated_summary)
    completed_run = repo.get_job_run("run_101")
    assert completed_run is not None
    assert completed_run.status == "COMPLETED"
    assert completed_run.total_bytes_transferred == 20971520

    # 3. Record file logs
    repo.record_file_log(
        run_id="run_101",
        source_path="C:/data/doc.pdf",
        remote_path="Backups/doc.pdf",
        size_bytes=1024,
        source_sha256="11112222",
        remote_sha256="11112222",
        status=FileTransferStatus.VERIFIED_OK,
        source_deleted=False,
        timestamp=now.isoformat(),
        error_message=None,
    )

    batch = [
        ("run_101", "C:/data/1.txt", "Backups/1.txt", 100, "hash1", "hash1", "VERIFIED_OK", 0, now.isoformat(), None),
        ("run_101", "C:/data/2.txt", "Backups/2.txt", 200, "hash2", "hash2", "VERIFIED_OK", 0, now.isoformat(), None),
    ]
    repo.record_file_logs_batch(batch)

    logs = repo.get_file_logs_by_run("run_101")
    assert len(logs) == 3
    assert logs[0]["source_path"] == "C:/data/doc.pdf"
    assert logs[0]["status"] == "VERIFIED_OK"


def test_vacuum_into(tmp_path: Path):
    db_file = tmp_path / "original.db"
    backup_file = tmp_path / "backup_snapshot.db"

    db = SqliteDatabase(db_file)
    repo = SqliteCatalogRepository(db)

    profile = NasProfile(
        profile_id="p_vac",
        name="Vacuum Profile",
        protocol=ProtocolType.SMB,
        host="1.1.1.1",
        port=445,
        username="u",
        credential_key="k",
        share_or_root="S",
    )
    repo.save_profile(profile)

    # Online backup snapshot
    db.vacuum_into(backup_file)
    assert backup_file.exists()

    # Verify snapshot can be read
    snapshot_db = SqliteDatabase(backup_file)
    snapshot_repo = SqliteCatalogRepository(snapshot_db)
    fetched = snapshot_repo.get_profile("p_vac")
    assert fetched is not None
    assert fetched.name == "Vacuum Profile"


def test_zero_connection_leaks_and_wal_pragma_only_once(tmp_path: Path):
    db_file = tmp_path / "leak_check.db"
    db = SqliteDatabase(db_file)
    tracked: list[object] = []
    orig_get_conn = db.get_connection

    class TrackedConnection:
        def __init__(self, inner):
            self._inner = inner
            self.closed = False
            self.sqls: list[str] = []

        def execute(self, sql, *args, **kwargs):
            self.sqls.append(str(sql))
            return self._inner.execute(sql, *args, **kwargs)

        def close(self):
            self.closed = True
            return self._inner.close()

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def tracked_get_connection():
        wrapper = TrackedConnection(orig_get_conn())
        tracked.append(wrapper)
        return wrapper

    db.get_connection = tracked_get_connection  # type: ignore[method-assign]

    repo = SqliteCatalogRepository(db)
    # Seed records
    repo.save_profile(
        NasProfile(
            profile_id="p_leak",
            name="P",
            protocol=ProtocolType.SMB,
            host="10.0.0.1",
            port=445,
            username="u",
            credential_key="k",
            share_or_root="S",
        )
    )
    repo.save_job(BackupJob(job_id="j_leak", name="J", nas_profile_id="p_leak", folder_mappings=()))
    now = datetime.now(UTC)
    repo.save_job_run(
        JobRunSummary(
            run_id="r_leak",
            job_id="j_leak",
            started_at=now,
            finished_at=now,
            is_dry_run=False,
            status="COMPLETED",
            total_files=1,
            uploaded_files=1,
            verified_files=1,
            deleted_source_files=0,
            skipped_files=0,
            failed_files=0,
            total_bytes_transferred=10,
            freed_pc_bytes=0,
            average_speed_bps=10.0,
        )
    )
    repo.record_file_log("r_leak", "a", "b", 10, "h1", "h1", FileTransferStatus.VERIFIED_OK, False, now.isoformat())
    repo.set_setting("theme", "dark")

    # Exercise all read & maintenance methods
    assert repo.get_profile("p_leak") is not None
    assert len(repo.list_profiles()) == 1
    assert repo.get_job("j_leak") is not None
    assert len(repo.list_jobs()) == 1
    assert repo.get_job_run("r_leak") is not None
    assert len(repo.list_job_runs("j_leak")) == 1
    assert len(repo.get_file_logs_by_run("r_leak")) == 1
    assert repo.get_zalo_vault_config() is None
    assert repo.get_setting("theme") == "dark"
    db.vacuum()
    db.vacuum_into(tmp_path / "snap.db")

    assert len(tracked) > 0
    assert all(c.closed for c in tracked)  # type: ignore[attr-defined]

    # PRAGMA journal_mode = WAL must run ONLY during initial migration (index 0)
    wal_executions = sum(
        1 for c in tracked for sql in c.sqls if "journal_mode" in sql.lower()  # type: ignore[attr-defined]
    )
    assert wal_executions == 1


def test_default_db_path_uses_dataprotect_dir(tmp_path: Path, monkeypatch):
    fake_dp = tmp_path / "DataProtect"
    fake_dp.mkdir()
    monkeypatch.setattr("src.adapters.persistence.sqlite_db.get_app_data_dir", lambda: fake_dp)

    db = SqliteDatabase()
    assert Path(db.db_path) == fake_dp / "backup_catalog.db"

