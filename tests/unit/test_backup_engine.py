"""Unit tests for BackupEngine service."""

import hashlib
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.domain.enums import (
    CleanupMode,
    DestinationMode,
    ProtocolType,
)
from src.domain.models import (
    BackupJob,
    CleanupConfig,
    FilterRule,
    FolderMapping,
    NasProfile,
    RemoteFileStat,
)
from src.domain.protocols import StorageAdapter
from src.services.backup_engine import BackupEngine


class InMemoryStorageAdapter(StorageAdapter):
    """In-memory StorageAdapter for high-speed deterministic testing."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.mtimes: dict[str, float] = {}
        self.is_connected = False

    def connect(self) -> None:
        self.is_connected = True

    def disconnect(self) -> None:
        self.is_connected = False

    def test_connection(self):
        return MagicMock(ok=True)

    def stat_file(self, remote_path: str) -> RemoteFileStat:
        norm = remote_path.replace("\\", "/").strip("/")
        if norm in self.files:
            return RemoteFileStat(
                remote_path=norm,
                exists=True,
                size_bytes=len(self.files[norm]),
                mtime_epoch=self.mtimes.get(norm, 1000.0),
            )
        return RemoteFileStat(remote_path=norm, exists=False, size_bytes=0, mtime_epoch=0.0)

    def list_dir(self, remote_dir: str):
        return []

    def mkdirs(self, remote_dir: str) -> None:
        pass

    def upload_stream(self, stream, remote_staging_path, expected_size, chunk_size=4096, on_chunk_sent=None) -> str:
        norm = remote_staging_path.replace("\\", "/").strip("/")
        hasher = hashlib.sha256()
        buf = bytearray()
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            buf.extend(chunk)
            if on_chunk_sent:
                on_chunk_sent(len(chunk))
        self.files[norm] = bytes(buf)
        self.mtimes[norm] = time.time()
        return hasher.hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        src = remote_staging_path.replace("\\", "/").strip("/")
        dst = remote_final_path.replace("\\", "/").strip("/")
        if src in self.files:
            self.files[dst] = self.files.pop(src)
            self.mtimes[dst] = self.mtimes.pop(src, time.time())

    def compute_remote_sha256(self, remote_path: str, chunk_size=4096, on_chunk_read=None) -> str:
        norm = remote_path.replace("\\", "/").strip("/")
        data = self.files[norm]
        hasher = hashlib.sha256()
        for i in range(0, len(data), chunk_size):
            chunk = data[i : i + chunk_size]
            hasher.update(chunk)
            if on_chunk_read:
                on_chunk_read(len(chunk))
        return hasher.hexdigest()

    def download_stream(self, remote_path, local_staging_path, chunk_size=4096, on_chunk_received=None) -> str:
        norm = remote_path.replace("\\", "/").strip("/")
        data = self.files[norm]
        Path(local_staging_path).write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def delete_file(self, remote_path: str) -> None:
        norm = remote_path.replace("\\", "/").strip("/")
        self.files.pop(norm, None)
        self.mtimes.pop(norm, None)


@pytest.fixture
def test_setup(tmp_path):
    source_dir = tmp_path / "source"
    source_dir.mkdir()

    # Create dummy source files
    (source_dir / "valid_doc.txt").write_text("Hello Synology NAS Backup", encoding="utf-8")
    (source_dir / "temp_file.tmp").write_text("Should be filtered", encoding="utf-8")
    sub_dir = source_dir / "nested"
    sub_dir.mkdir()
    (sub_dir / "sheet.xlsx").write_bytes(b"Spreadsheet binary data" * 10)

    mapping = FolderMapping(
        mapping_id="map_1",
        source_dir=str(source_dir),
        destination_subpath="work_backup",
        enabled=True,
    )

    job = BackupJob(
        job_id="job_test_01",
        name="Test Backup Job",
        nas_profile_id="prof_1",
        folder_mappings=(mapping,),
        destination_mode=DestinationMode.INCREMENTAL_TREE,
        filter_rule=FilterRule(),
        cleanup_config=CleanupConfig(cleanup_mode=CleanupMode.NONE),
    )

    db_path = tmp_path / "test_catalog.db"
    db = SqliteDatabase(db_path)
    db.run_migrations()
    repo = SqliteCatalogRepository(db)

    profile = NasProfile(
        profile_id="prof_1",
        name="Mock Profile",
        protocol=ProtocolType.SMB,
        host="localhost",
        port=445,
        username="user",
        credential_key="key",
        share_or_root="share",
    )
    repo.save_profile(profile)
    repo.save_job(job)

    adapter = InMemoryStorageAdapter()
    return job, adapter, repo, source_dir


@pytest.mark.unit
def test_backup_engine_dry_run(test_setup):
    """Verify dry_run previews actions, counts, and filters without transferring files."""
    job, adapter, repo, source_dir = test_setup
    engine = BackupEngine(job=job, storage_adapter=adapter, catalog_repo=repo)

    report = engine.dry_run()

    assert report.total_files_scanned == 3
    assert report.files_filtered_out == 1  # temp_file.tmp filtered
    assert report.files_to_upload == 2      # valid_doc.txt and sheet.xlsx
    assert report.files_to_skip == 0
    assert report.files_to_delete_on_pc == 0
    assert report.total_upload_bytes > 0
    # No files transferred in dry run
    assert len(adapter.files) == 0


@pytest.mark.unit
def test_backup_engine_live_run_and_incremental(test_setup):
    """Verify live run transfers, verifies, logs, and second run skips unchanged files."""
    job, adapter, repo, source_dir = test_setup

    progress_events = []
    file_log_events = []

    engine = BackupEngine(
        job=job,
        storage_adapter=adapter,
        catalog_repo=repo,
        on_progress=lambda e: progress_events.append(e),
        on_file_log=lambda e: file_log_events.append(e),
    )

    # First Run
    summary1 = engine.run()

    assert summary1.status == "COMPLETED"
    assert summary1.uploaded_files == 2
    assert summary1.verified_files == 2
    assert summary1.skipped_files == 1  # 1 filtered out
    assert summary1.failed_files == 0
    assert len(progress_events) > 0
    assert len(file_log_events) == 3

    # Check database records
    run_rec = repo.get_job_run(summary1.run_id)
    assert run_rec is not None
    assert run_rec.status == "COMPLETED"

    file_logs = repo.get_file_logs_by_run(summary1.run_id)
    assert len(file_logs) == 3

    # Second Run (incremental: should skip identical files)
    engine2 = BackupEngine(job=job, storage_adapter=adapter, catalog_repo=repo)
    summary2 = engine2.run()

    assert summary2.status == "COMPLETED"
    assert summary2.uploaded_files == 0
    assert summary2.skipped_files == 3  # 2 skipped unchanged + 1 filtered out


@pytest.mark.unit
def test_backup_engine_cleanup_mode_permanent(test_setup):
    """Verify cleanup_mode == PERMANENT_DELETE deletes verified files from PC."""
    job, adapter, repo, source_dir = test_setup

    # Enable permanent cleanup
    job_with_cleanup = BackupJob(
        job_id=job.job_id,
        name=job.name,
        nas_profile_id=job.nas_profile_id,
        folder_mappings=job.folder_mappings,
        destination_mode=job.destination_mode,
        filter_rule=job.filter_rule,
        cleanup_config=CleanupConfig(
            cleanup_mode=CleanupMode.PERMANENT_DELETE,
            keep_folder_structure=True,
        ),
    )

    engine = BackupEngine(job=job_with_cleanup, storage_adapter=adapter, catalog_repo=repo)
    summary = engine.run()

    assert summary.status == "COMPLETED"
    assert summary.deleted_source_files == 2
    assert summary.freed_pc_bytes > 0

    # Verified files removed from source dir
    assert not (source_dir / "valid_doc.txt").exists()
    assert not (source_dir / "nested" / "sheet.xlsx").exists()
    # Filtered file remained intact
    assert (source_dir / "temp_file.tmp").exists()
    # Skeleton folder preserved
    assert (source_dir / "nested").exists()


@pytest.mark.unit
def test_backup_engine_cancellation(test_setup):
    """Verify cancel() cleanly aborts run and marks status CANCELLED."""
    job, adapter, repo, source_dir = test_setup
    engine = BackupEngine(job=job, storage_adapter=adapter, catalog_repo=repo)

    # Cancel immediately
    engine.cancel()
    summary = engine.run()

    assert summary.status == "CANCELLED"
