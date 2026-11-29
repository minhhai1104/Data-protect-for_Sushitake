"""Chaos test suite for Mid-Transfer Network Drop scenarios.

Tests that simulated network drops (NasConnectionError, IOError, ConnectionResetError)
during chunked streaming to Synology NAS:
1. Guarantee 100% source file preservation on PC (never deleted or corrupted).
2. Clean up temporary staging files (.part.<run_id>) on NAS.
3. Record FileTransferStatus.FAILED in audit logs and execution summaries.

Strictly conforms to docs/ARCHITECTURE_CONTRACT.md section 4 & 5
and .agents/rules/tester-agent.md 3-Facet Testing Strategy.
"""

import hashlib
import time
from pathlib import Path
from typing import BinaryIO
from unittest.mock import MagicMock

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.domain.enums import (
    CleanupMode,
    DestinationMode,
    FileTransferStatus,
    ProtocolType,
)
from src.domain.exceptions import (
    NasConnectionError,
)
from src.domain.models import (
    BackupJob,
    CleanupConfig,
    FileLogEvent,
    FilterRule,
    FolderMapping,
    NasProfile,
    RemoteFileStat,
)
from src.domain.protocols import StorageAdapter
from src.services.backup_engine import BackupEngine


class ChaosDroppingStorageAdapter(StorageAdapter):
    """Storage adapter that deterministically simulates network failure mid-transfer."""

    def __init__(
        self,
        drop_after_bytes: int | None = None,
        drop_ratio: float | None = None,
        drop_exception_class: type[Exception] = NasConnectionError,
        drop_error_message: str = "Simulated network drop: connection to Synology NAS lost",
        simulate_cleanup_failure: bool = False,
    ) -> None:
        self.files: dict[str, bytes] = {}
        self.mtimes: dict[str, float] = {}
        self.deleted_paths: list[str] = []
        self.renamed_paths: list[tuple[str, str]] = []
        self.is_connected = False

        self.drop_after_bytes = drop_after_bytes
        self.drop_ratio = drop_ratio
        self.drop_exception_class = drop_exception_class
        self.drop_error_message = drop_error_message
        self.simulate_cleanup_failure = simulate_cleanup_failure

        self.total_bytes_streamed = 0
        self.drop_triggered = False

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
                mtime_epoch=self.mtimes.get(norm, time.time()),
            )
        return RemoteFileStat(remote_path=norm, exists=False, size_bytes=0, mtime_epoch=0.0)

    def list_dir(self, remote_dir: str):
        return []

    def mkdirs(self, remote_dir: str) -> None:
        pass

    def upload_stream(
        self,
        stream: BinaryIO,
        remote_staging_path: str,
        expected_size: int,
        chunk_size: int = 1024 * 1024,
        on_chunk_sent=None,
    ) -> str:
        norm = remote_staging_path.replace("\\", "/").strip("/")
        hasher = hashlib.sha256()
        buf = bytearray()

        # Determine threshold
        threshold = self.drop_after_bytes
        if threshold is None and self.drop_ratio is not None:
            threshold = int(expected_size * self.drop_ratio)

        bytes_written_this_call = 0
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break

            # Check if this chunk crosses the drop threshold
            if threshold is not None and (bytes_written_this_call + len(chunk) >= threshold):
                # Write partial chunk up to threshold if desired
                allowed = max(0, threshold - bytes_written_this_call)
                if allowed > 0:
                    buf.extend(chunk[:allowed])
                    hasher.update(chunk[:allowed])
                    bytes_written_this_call += allowed
                    self.total_bytes_streamed += allowed
                    if on_chunk_sent:
                        on_chunk_sent(allowed)

                # Store partial file on remote staging (mimics partial write on NAS disk)
                self.files[norm] = bytes(buf)
                self.mtimes[norm] = time.time()
                self.drop_triggered = True

                raise self.drop_exception_class(
                    f"{self.drop_error_message} (after {bytes_written_this_call} / {expected_size} bytes)"
                )

            buf.extend(chunk)
            hasher.update(chunk)
            bytes_written_this_call += len(chunk)
            self.total_bytes_streamed += len(chunk)
            if on_chunk_sent:
                on_chunk_sent(len(chunk))

        self.files[norm] = bytes(buf)
        self.mtimes[norm] = time.time()
        return hasher.hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        src = remote_staging_path.replace("\\", "/").strip("/")
        dst = remote_final_path.replace("\\", "/").strip("/")
        self.renamed_paths.append((src, dst))
        if src in self.files:
            self.files[dst] = self.files.pop(src)
            self.mtimes[dst] = self.mtimes.pop(src, time.time())

    def compute_remote_sha256(self, remote_path: str, chunk_size: int = 1024 * 1024, on_chunk_read=None) -> str:
        norm = remote_path.replace("\\", "/").strip("/")
        if norm not in self.files:
            raise FileNotFoundError(f"Remote file not found: {norm}")
        data = self.files[norm]
        hasher = hashlib.sha256()
        for i in range(0, len(data), chunk_size):
            part = data[i : i + chunk_size]
            hasher.update(part)
            if on_chunk_read:
                on_chunk_read(len(part))
        return hasher.hexdigest()

    def download_stream(self, remote_path: str, local_staging_path: str, chunk_size: int = 1024 * 1024, on_chunk_received=None) -> str:
        norm = remote_path.replace("\\", "/").strip("/")
        data = self.files[norm]
        Path(local_staging_path).write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def delete_file(self, remote_path: str) -> None:
        norm = remote_path.replace("\\", "/").strip("/")
        self.deleted_paths.append(norm)
        if self.simulate_cleanup_failure:
            raise NasConnectionError("Failed to delete staging file: NAS unreachable")
        self.files.pop(norm, None)
        self.mtimes.pop(norm, None)


@pytest.fixture
def chaos_env(tmp_path):
    """Sets up a clean isolated local source and SQLite catalog for chaos testing."""
    source_dir = tmp_path / "pc_source"
    source_dir.mkdir(parents=True, exist_ok=True)

    db_path = tmp_path / "chaos_catalog.db"
    db = SqliteDatabase(db_path)
    db.run_migrations()
    repo = SqliteCatalogRepository(db)

    # Register default NAS profile
    profile = NasProfile(
        profile_id="prof_synology_nas",
        name="Test Synology Profile",
        protocol=ProtocolType.SMB,
        host="192.168.1.100",
        port=445,
        username="backup_user",
        credential_key="vault_test_key",
        share_or_root="Backups",
    )
    repo.save_profile(profile)

    mapping = FolderMapping(
        mapping_id="map_chaos",
        source_dir=str(source_dir),
        destination_subpath="vault/chaos_backup",
        enabled=True,
    )

    def register_job(job: BackupJob) -> BackupJob:
        repo.save_job(job)
        return job

    return {
        "source_dir": source_dir,
        "mapping": mapping,
        "repo": repo,
        "register_job": register_job,
    }


@pytest.mark.chaos
def test_mid_transfer_network_drop_nas_connection_error_50_percent(chaos_env):
    """Chaos test: Mid-transfer drop (NasConnectionError) at 50% of a 10 MB file.

    Verifications:
    1. Local source file on PC remains 100% intact (not deleted, size and SHA-256 unchanged).
    2. Temporary staging file .part.<run_id> on NAS is deleted by cleanup handler.
    3. File transfer log in callback and SQLite catalog records status FAILED.
    """
    source_dir: Path = chaos_env["source_dir"]
    mapping: FolderMapping = chaos_env["mapping"]
    repo: SqliteCatalogRepository = chaos_env["repo"]

    # 1. Create a 10 MB payload file on local PC
    file_size_10mb = 10 * 1024 * 1024
    large_file = source_dir / "large_dataset_10mb.bin"
    chunk_pattern = b"CHAOS_TEST_BLOCK_0123456789ABCDEF" * 32  # 1 KB pattern
    with open(large_file, "wb") as f:
        written = 0
        while written < file_size_10mb:
            to_write = min(len(chunk_pattern), file_size_10mb - written)
            f.write(chunk_pattern[:to_write])
            written += to_write

    # Compute pre-test SHA-256 of PC file
    pre_test_hasher = hashlib.sha256()
    with open(large_file, "rb") as f:
        while c := f.read(1024 * 1024):
            pre_test_hasher.update(c)
    expected_source_sha256 = pre_test_hasher.hexdigest()

    # Configure job with PERMANENT_DELETE enabled (highest risk condition)
    job = chaos_env["register_job"](
        BackupJob(
            job_id="job_chaos_50pct",
            name="Chaos 50% Drop Test",
            nas_profile_id="prof_synology_nas",
            folder_mappings=(mapping,),
            destination_mode=DestinationMode.INCREMENTAL_TREE,
            filter_rule=FilterRule(),
            cleanup_config=CleanupConfig(
                cleanup_mode=CleanupMode.PERMANENT_DELETE,
                require_sha256_verification=True,
            ),
            chunk_size_bytes=1024 * 1024,  # 1 MB chunks
        )
    )

    # Configure adapter to fail at 50% (5 MB) with NasConnectionError
    adapter = ChaosDroppingStorageAdapter(
        drop_ratio=0.50,
        drop_exception_class=NasConnectionError,
        drop_error_message="NAS cable disconnected during transmission",
    )

    logged_events: list[FileLogEvent] = []
    engine = BackupEngine(
        job=job,
        storage_adapter=adapter,
        catalog_repo=repo,
        on_file_log=lambda evt: logged_events.append(evt),
    )

    summary = engine.run()

    # --- Assertion 1: Source file on PC remains 100% intact ---
    assert large_file.exists(), "CRITICAL FAILURE: Source file on PC was deleted after network drop!"
    assert large_file.stat().st_size == file_size_10mb, "Source file size on PC was mutated!"

    post_test_hasher = hashlib.sha256()
    with open(large_file, "rb") as f:
        while c := f.read(1024 * 1024):
            post_test_hasher.update(c)
    assert post_test_hasher.hexdigest() == expected_source_sha256, "Source file content/hash was corrupted!"

    # --- Assertion 2: NAS Staging file cleanup ---
    assert adapter.drop_triggered is True, "Chaos trigger was not activated!"
    # Verify delete_file was called on the staging file (.part.<run_id>)
    part_deletions = [p for p in adapter.deleted_paths if ".part." in p]
    assert len(part_deletions) == 1, f"Expected 1 staging .part deletion, got: {adapter.deleted_paths}"
    # Verify no .part file remains lingering on the NAS
    remaining_parts = [k for k in adapter.files if ".part." in k]
    assert len(remaining_parts) == 0, f"Lingering staging file found on NAS: {remaining_parts}"
    # Final target file was never renamed to NAS
    assert len(adapter.renamed_paths) == 0, "Atomic rename should not have occurred!"

    # --- Assertion 3: Audit log and summary recorded as FAILED ---
    assert summary.status == "COMPLETED_WITH_ERRORS"
    assert summary.failed_files == 1
    assert summary.deleted_source_files == 0
    assert summary.verified_files == 0
    assert summary.uploaded_files == 0

    # Verify UI FileLogEvent
    assert len(logged_events) >= 1
    failed_event = next(e for e in logged_events if e.relative_path == "large_dataset_10mb.bin")
    assert failed_event.status == FileTransferStatus.FAILED
    assert "NAS cable disconnected" in failed_event.message

    # Verify SQLite DB catalog
    db_logs = repo.get_file_logs_by_run(summary.run_id)
    assert len(db_logs) == 1
    assert db_logs[0]["status"] == FileTransferStatus.FAILED
    assert db_logs[0]["source_deleted"] == 0
    assert "NAS cable disconnected" in (db_logs[0]["error_message"] or "")


@pytest.mark.chaos
def test_mid_transfer_network_drop_io_error_99_percent(chaos_env):
    """Chaos test: Drop at 99% of transmission with IOError ('Connection reset by peer').

    Verifies boundary condition right before file completion.
    """
    source_dir: Path = chaos_env["source_dir"]
    mapping: FolderMapping = chaos_env["mapping"]
    repo: SqliteCatalogRepository = chaos_env["repo"]

    file_size_10mb = 10 * 1024 * 1024
    payload_file = source_dir / "near_complete_fail.bin"
    payload_file.write_bytes(b"Z" * file_size_10mb)

    job = chaos_env["register_job"](
        BackupJob(
            job_id="job_chaos_99pct",
            name="Chaos 99% Drop Test",
            nas_profile_id="prof_synology_nas",
            folder_mappings=(mapping,),
            destination_mode=DestinationMode.INCREMENTAL_TREE,
            filter_rule=FilterRule(),
            cleanup_config=CleanupConfig(
                cleanup_mode=CleanupMode.PERMANENT_DELETE,
                require_sha256_verification=True,
            ),
            chunk_size_bytes=1024 * 1024,
        )
    )

    adapter = ChaosDroppingStorageAdapter(
        drop_ratio=0.99,
        drop_exception_class=IOError,
        drop_error_message="Connection reset by peer",
    )

    logged_events: list[FileLogEvent] = []
    engine = BackupEngine(
        job=job,
        storage_adapter=adapter,
        catalog_repo=repo,
        on_file_log=lambda evt: logged_events.append(evt),
    )

    summary = engine.run()

    # Source file 100% preserved
    assert payload_file.exists()
    assert payload_file.stat().st_size == file_size_10mb

    # Staging cleanup verified
    assert adapter.drop_triggered is True
    assert any(".part." in p for p in adapter.deleted_paths)
    assert not any(".part." in k for k in adapter.files)

    # Status recorded as FAILED
    assert summary.status == "COMPLETED_WITH_ERRORS"
    assert summary.failed_files == 1
    assert summary.deleted_source_files == 0
    assert logged_events[-1].status == FileTransferStatus.FAILED
    assert "Connection reset by peer" in logged_events[-1].message


@pytest.mark.chaos
def test_network_drop_staging_cleanup_failure_resilience(chaos_env):
    """Chaos test: Network drops mid-transfer AND subsequent delete_file on NAS also fails.

    Verifies engine does not raise an unhandled exception or crash, and source file
    remains strictly untouched on PC.
    """
    source_dir: Path = chaos_env["source_dir"]
    mapping: FolderMapping = chaos_env["mapping"]

    test_file = source_dir / "double_failure.dat"
    test_file.write_bytes(b"DOUBLE_FAILURE_CONTENT" * 50000)
    initial_bytes = test_file.read_bytes()

    job = BackupJob(
        job_id="job_double_fail",
        name="Double Failure Test",
        nas_profile_id="prof_synology_nas",
        folder_mappings=(mapping,),
        destination_mode=DestinationMode.INCREMENTAL_TREE,
        cleanup_config=CleanupConfig(cleanup_mode=CleanupMode.PERMANENT_DELETE),
    )

    # Adapter drops AND fails during cleanup
    adapter = ChaosDroppingStorageAdapter(
        drop_ratio=0.50,
        drop_exception_class=NasConnectionError,
        simulate_cleanup_failure=True,
    )

    engine = BackupEngine(job=job, storage_adapter=adapter)
    summary = engine.run()

    # Engine caught exception gracefully
    assert summary.status == "COMPLETED_WITH_ERRORS"
    assert summary.failed_files == 1
    assert summary.deleted_source_files == 0

    # Source file on PC 100% untouched
    assert test_file.exists()
    assert test_file.read_bytes() == initial_bytes


@pytest.mark.chaos
def test_multi_file_partial_network_drop_isolation(chaos_env):
    """Chaos test: Multi-file backup where 1 file fails mid-transfer, other files succeed.

    Verifies file-level fault isolation: failure on 1 file does not compromise or prevent
    successful backup and cleanup of valid files, while keeping the failed file untouched on PC.
    """
    source_dir: Path = chaos_env["source_dir"]
    mapping: FolderMapping = chaos_env["mapping"]
    repo: SqliteCatalogRepository = chaos_env["repo"]

    f1 = source_dir / "01_success.txt"
    f1.write_text("Success file 1 content", encoding="utf-8")

    f2_drop = source_dir / "02_drop_network.bin"
    f2_drop.write_bytes(b"FAIL_PAYLOAD" * 100000)
    f2_expected_bytes = f2_drop.read_bytes()

    f3 = source_dir / "03_success.txt"
    f3.write_text("Success file 3 content", encoding="utf-8")

    # Custom adapter that drops ONLY when uploading f2_drop
    class SelectiveDroppingAdapter(ChaosDroppingStorageAdapter):
        def upload_stream(self, stream, remote_staging_path, expected_size, chunk_size=1024*1024, on_chunk_sent=None):
            if "02_drop_network" in remote_staging_path:
                raise NasConnectionError("Simulated drop on 02_drop_network")
            return super().upload_stream(stream, remote_staging_path, expected_size, chunk_size, on_chunk_sent)

    job = chaos_env["register_job"](
        BackupJob(
            job_id="job_selective_drop",
            name="Selective Drop Test",
            nas_profile_id="prof_synology_nas",
            folder_mappings=(mapping,),
            destination_mode=DestinationMode.INCREMENTAL_TREE,
            cleanup_config=CleanupConfig(cleanup_mode=CleanupMode.PERMANENT_DELETE),
        )
    )

    adapter = SelectiveDroppingAdapter()
    engine = BackupEngine(job=job, storage_adapter=adapter, catalog_repo=repo)
    summary = engine.run()

    # f1 and f3 were uploaded, verified, and cleaned up
    assert not f1.exists(), "f1 should have been cleaned up after verified backup"
    assert not f3.exists(), "f3 should have been cleaned up after verified backup"

    # f2 dropped: MUST BE PRESERVED 100% on PC
    assert f2_drop.exists(), "f2 must remain safely on PC!"
    assert f2_drop.read_bytes() == f2_expected_bytes

    # Summary checks
    assert summary.uploaded_files == 2
    assert summary.verified_files == 2
    assert summary.deleted_source_files == 2
    assert summary.failed_files == 1
    assert summary.status == "COMPLETED_WITH_ERRORS"
