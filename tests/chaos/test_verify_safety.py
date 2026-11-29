"""Chaos test suite for Data Integrity Verification & Verify-Before-Delete Safety.

Covers:
1. Bit-rot & Corrupted Transfer Simulation:
   - Storage adapter intentionally corrupts 1 byte of the payload on NAS.
   - TwoLayerIntegrityGate detects ChecksumMismatchError.
   - SourceCleanupService strictly blocks PC file deletion.
   - Local source file on PC remains 100% intact and unmutated.
2. Concurrent Modification Guard:
   - User on PC modifies/touches file content (changing mtime and size) during the backup/verify window.
   - has_file_modified returns True.
   - System refuses to delete source file on PC to protect the user's latest changes.
   - Audit log and database record FileTransferStatus.SOURCE_KEPT_MODIFIED.

Conforms strictly to docs/ARCHITECTURE_CONTRACT.md section 4 (Integrity Gate)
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
from src.adapters.storage.local_fs import (
    create_file_snapshot,
    has_file_modified,
)
from src.domain.enums import (
    CleanupMode,
    DestinationMode,
    FileTransferStatus,
    ProtocolType,
)
from src.domain.exceptions import (
    ChecksumMismatchError,
    SourceFileModifiedError,
    VerificationFailedError,
)
from src.domain.models import (
    BackupJob,
    CleanupConfig,
    FileLogEvent,
    FolderMapping,
    NasProfile,
    RemoteFileStat,
    VerificationResult,
)
from src.domain.protocols import StorageAdapter
from src.services.backup_engine import BackupEngine
from src.services.cleanup_service import SourceCleanupService
from src.services.verification import TwoLayerIntegrityGate


class BitRotCorruptedStorageAdapter(StorageAdapter):
    """Storage adapter that corrupts 1 byte of uploaded data to simulate bit-rot or network corruption."""

    def __init__(self, corrupt_byte_index: int | None = 0, on_remote_verify_read=None) -> None:
        self.files: dict[str, bytes] = {}
        self.mtimes: dict[str, float] = {}
        self.deleted_paths: list[str] = []
        self.renamed_paths: list[tuple[str, str]] = []
        self.is_connected = False
        self.corrupt_byte_index = corrupt_byte_index
        self.on_remote_verify_read = on_remote_verify_read
        self.bytes_corrupted_count = 0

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

        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            buf.extend(chunk)
            if on_chunk_sent:
                on_chunk_sent(len(chunk))

        # Intentionally mutate exactly 1 byte in the stored NAS buffer if configured
        if self.corrupt_byte_index is not None and len(buf) > 0:
            target_idx = min(self.corrupt_byte_index, len(buf) - 1)
            # Flip the lowest bit of the byte
            buf[target_idx] ^= 0x01
            self.bytes_corrupted_count += 1

        self.files[norm] = bytes(buf)
        self.mtimes[norm] = time.time()
        # Return source stream hash (legitimate source hash)
        return hasher.hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        src = remote_staging_path.replace("\\", "/").strip("/")
        dst = remote_final_path.replace("\\", "/").strip("/")
        self.renamed_paths.append((src, dst))
        if src in self.files:
            self.files[dst] = self.files.pop(src)
            self.mtimes[dst] = self.mtimes.pop(src, time.time())

    def compute_remote_sha256(self, remote_path: str, chunk_size: int = 1024 * 1024, on_chunk_read=None) -> str:
        # Trigger concurrent hook if registered
        if self.on_remote_verify_read:
            self.on_remote_verify_read()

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
        self.files.pop(norm, None)
        self.mtimes.pop(norm, None)


@pytest.fixture
def safety_env(tmp_path):
    """Sets up an isolated environment with local directory, profile, and catalog repo."""
    source_dir = tmp_path / "safety_source"
    source_dir.mkdir(parents=True, exist_ok=True)

    db_path = tmp_path / "safety_catalog.db"
    db = SqliteDatabase(db_path)
    db.run_migrations()
    repo = SqliteCatalogRepository(db)

    profile = NasProfile(
        profile_id="prof_synology_safety",
        name="Safety Test Synology",
        protocol=ProtocolType.SMB,
        host="192.168.1.200",
        port=445,
        username="sec_admin",
        credential_key="vault_sec_key",
        share_or_root="SecureShare",
    )
    repo.save_profile(profile)

    mapping = FolderMapping(
        mapping_id="map_safety",
        source_dir=str(source_dir),
        destination_subpath="vault/safety",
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


# =========================================================================
# Part 1: Corrupted Transfer / Bit-rot Simulation
# =========================================================================

@pytest.mark.chaos
def test_corrupted_transfer_detected_by_two_layer_integrity_gate(safety_env):
    """Chaos test: Verify TwoLayerIntegrityGate catches single-byte bit-rot and raises ChecksumMismatchError.

    Verifications:
    1. Layer 1 (Size match) passes because byte size is identical.
    2. Layer 2 detects SHA-256 mismatch between source and corrupted remote NAS file.
    3. verify_file returns passed=False with sha256_matched=False.
    4. verify_file_strict raises ChecksumMismatchError with expected vs actual hashes.
    """
    source_dir: Path = safety_env["source_dir"]
    test_file = source_dir / "bit_rot_sample.docx"
    file_content = b"CRITICAL_FINANCIAL_DOCUMENT_DATA_1234567890" * 1024  # ~44 KB
    test_file.write_bytes(file_content)

    source_sha256 = hashlib.sha256(file_content).hexdigest()
    snapshot = create_file_snapshot(str(test_file), str(source_dir), compute_hash=True)

    adapter = BitRotCorruptedStorageAdapter(corrupt_byte_index=42)
    adapter.connect()

    # Upload using corrupted adapter
    remote_path = "vault/safety/bit_rot_sample.docx"
    with open(test_file, "rb") as f_src:
        adapter.upload_stream(
            stream=f_src,
            remote_staging_path=f"{remote_path}.part",
            expected_size=len(file_content),
        )
    adapter.rename_atomic(f"{remote_path}.part", remote_path)

    gate = TwoLayerIntegrityGate(adapter)

    # 1. Standard non-raising verification
    result = gate.verify_file(
        source_snapshot=snapshot,
        source_sha256=source_sha256,
        remote_path=remote_path,
    )

    assert result.passed is False, "Verification must fail on corrupted NAS file!"
    assert result.size_matched is True, "Size was identical; Layer 1 should have matched!"
    assert result.sha256_matched is False, "Layer 2 must detect SHA-256 mismatch!"
    assert result.source_sha256 == source_sha256
    assert result.remote_sha256 != source_sha256
    assert "Layer 2 SHA-256 mismatch" in (result.failure_reason or "")

    # 2. Strict verification must raise ChecksumMismatchError
    with pytest.raises(ChecksumMismatchError) as exc_info:
        gate.verify_file_strict(
            source_snapshot=snapshot,
            source_sha256=source_sha256,
            remote_path=remote_path,
        )

    err = exc_info.value
    assert err.file_path == str(test_file)
    assert err.expected_sha256 == source_sha256
    assert err.actual_sha256 == result.remote_sha256
    assert isinstance(err, VerificationFailedError), "ChecksumMismatchError must be a VerificationFailedError!"


@pytest.mark.chaos
def test_cleanup_service_blocks_deletion_on_checksum_mismatch(safety_env):
    """Chaos test: Verify SourceCleanupService strictly blocks PC deletion when checksum fails.

    Verifications:
    1. SourceCleanupService.cleanup_source_file raises ChecksumMismatchError.
    2. Local file on PC remains 100% intact with unaltered content and hash.
    """
    source_dir: Path = safety_env["source_dir"]
    test_file = source_dir / "safety_shield.pdf"
    content = b"%PDF-1.4 TEST_PAYLOAD_FOR_CLEANUP_GUARD" * 500
    test_file.write_bytes(content)
    orig_sha256 = hashlib.sha256(content).hexdigest()

    snapshot = create_file_snapshot(str(test_file), str(source_dir), compute_hash=True)

    failed_result = VerificationResult(
        passed=False,
        size_matched=True,
        sha256_matched=False,
        source_unmodified=True,
        source_sha256=orig_sha256,
        remote_sha256="ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
        failure_reason="Layer 2 SHA-256 mismatch: corrupted remote block",
    )

    cleanup_cfg = CleanupConfig(
        cleanup_mode=CleanupMode.PERMANENT_DELETE,
        require_sha256_verification=True,
    )

    # Attempt to clean up
    with pytest.raises(ChecksumMismatchError) as exc_info:
        SourceCleanupService.cleanup_source_file(
            source_snapshot=snapshot,
            verification=failed_result,
            cleanup_config=cleanup_cfg,
            root_dir=source_dir,
        )

    assert "Checksum mismatch" in str(exc_info.value)
    # File on PC MUST NOT BE DELETED
    assert test_file.exists(), "CRITICAL: PC file was deleted despite checksum failure!"
    assert test_file.read_bytes() == content, "PC file content was modified!"
    assert hashlib.sha256(test_file.read_bytes()).hexdigest() == orig_sha256


@pytest.mark.chaos
def test_backup_engine_e2e_bit_rot_blocks_deletion_and_preserves_source(safety_env):
    """Chaos test: End-to-end BackupEngine execution with 1-byte corrupted NAS storage.

    Verifications:
    1. BackupEngine runs with PERMANENT_DELETE enabled.
    2. NAS adapter corrupts 1 byte.
    3. Engine verifies remote file, detects checksum error, refuses to delete PC file.
    4. Source file on PC remains 100% untouched.
    5. Summary records failed_files=1, deleted_source_files=0, status=COMPLETED_WITH_ERRORS.
    6. Audit log in DB records FileTransferStatus.VERIFY_FAILED.
    """
    source_dir: Path = safety_env["source_dir"]
    mapping: FolderMapping = safety_env["mapping"]
    repo: SqliteCatalogRepository = safety_env["repo"]

    file_to_backup = source_dir / "master_record.sqlite"
    original_data = b"SQLITE_DATABASE_HEADER_DATA" * 5000
    file_to_backup.write_bytes(original_data)
    expected_hash = hashlib.sha256(original_data).hexdigest()

    job = safety_env["register_job"](
        BackupJob(
            job_id="job_e2e_bitrot",
            name="Bit-Rot E2E Test",
            nas_profile_id="prof_synology_safety",
            folder_mappings=(mapping,),
            destination_mode=DestinationMode.INCREMENTAL_TREE,
            cleanup_config=CleanupConfig(
                cleanup_mode=CleanupMode.PERMANENT_DELETE,
                require_sha256_verification=True,
            ),
        )
    )

    adapter = BitRotCorruptedStorageAdapter(corrupt_byte_index=15)
    logged_events: list[FileLogEvent] = []

    engine = BackupEngine(
        job=job,
        storage_adapter=adapter,
        catalog_repo=repo,
        on_file_log=lambda evt: logged_events.append(evt),
    )

    summary = engine.run()

    # --- Assertion 1: Source file preserved 100% on PC ---
    assert file_to_backup.exists(), "Source file on PC was deleted despite corrupted backup on NAS!"
    assert file_to_backup.read_bytes() == original_data, "Source file content on PC was altered!"
    assert hashlib.sha256(file_to_backup.read_bytes()).hexdigest() == expected_hash

    # --- Assertion 2: Summary checks ---
    assert summary.status == "COMPLETED_WITH_ERRORS"
    assert summary.failed_files == 1
    assert summary.verified_files == 0
    assert summary.deleted_source_files == 0
    assert summary.uploaded_files == 1  # Was uploaded, but failed verify gate

    # --- Assertion 3: Event & DB log checks ---
    verify_failed_evts = [e for e in logged_events if e.status == FileTransferStatus.VERIFY_FAILED]
    assert len(verify_failed_evts) == 1
    assert "Verification failed" in verify_failed_evts[0].message

    db_logs = repo.get_file_logs_by_run(summary.run_id)
    assert len(db_logs) == 1
    assert db_logs[0]["status"] == FileTransferStatus.VERIFY_FAILED
    assert db_logs[0]["source_deleted"] == 0


# =========================================================================
# Part 2: Concurrent Modification Guard
# =========================================================================

@pytest.mark.chaos
def test_concurrent_modification_detected_by_has_file_modified(safety_env):
    """Verify has_file_modified accurately detects size and mtime modifications."""
    source_dir: Path = safety_env["source_dir"]
    target_file = source_dir / "user_notes.txt"
    target_file.write_text("Original text 1.0", encoding="utf-8")

    snapshot = create_file_snapshot(str(target_file), str(source_dir), compute_hash=True)
    assert has_file_modified(snapshot) is False, "Fresh snapshot must indicate unmodified!"

    # Simulate user concurrently appending text
    time.sleep(0.02)
    with open(target_file, "a", encoding="utf-8") as f:
        f.write(" - Modified by user concurrently!")

    assert has_file_modified(snapshot) is True, "has_file_modified must detect appended content!"


@pytest.mark.chaos
def test_concurrent_modification_during_verify_gate(safety_env):
    """Chaos test: File on PC is modified concurrently during remote SHA-256 calculation.

    Verifications:
    1. TwoLayerIntegrityGate Layer 3 snapshot guard catches modification.
    2. verify_file returns passed=False and source_unmodified=False.
    3. verify_file_strict raises SourceFileModifiedError.
    """
    source_dir: Path = safety_env["source_dir"]
    live_file = source_dir / "concurrent_doc.txt"
    initial_content = b"Initial document content before user typing"
    live_file.write_bytes(initial_content)

    initial_sha256 = hashlib.sha256(initial_content).hexdigest()
    snapshot = create_file_snapshot(str(live_file), str(source_dir), compute_hash=True)

    # Hook to concurrently modify PC file when remote hash is being computed
    def modify_pc_file():
        time.sleep(0.02)
        with open(live_file, "ab") as f:
            f.write(b" -- CONCURRENT_USER_INPUT_ADDITION")

    # In this adapter, remote bytes are not corrupted, but we hook into compute_remote_sha256
    adapter = BitRotCorruptedStorageAdapter(
        corrupt_byte_index=None,  # No corruption
        on_remote_verify_read=modify_pc_file,
    )
    adapter.connect()

    remote_path = "vault/safety/concurrent_doc.txt"
    with open(live_file, "rb") as f_src:
        # Upload initial bytes
        adapter.upload_stream(f_src, f"{remote_path}.part", expected_size=len(initial_content))
    adapter.rename_atomic(f"{remote_path}.part", remote_path)

    gate = TwoLayerIntegrityGate(adapter)

    # 1. Non-raising verification
    result = gate.verify_file(
        source_snapshot=snapshot,
        source_sha256=initial_sha256,
        remote_path=remote_path,
    )

    assert result.passed is False, "Verification must fail when source file was concurrently modified!"
    assert result.source_unmodified is False, "Layer 3 snapshot guard must flag source_unmodified=False!"
    assert "snapshot guard" in (result.failure_reason or "")

    # 2. Strict verification raises SourceFileModifiedError
    with pytest.raises(SourceFileModifiedError) as exc_info:
        gate.verify_file_strict(
            source_snapshot=snapshot,
            source_sha256=initial_sha256,
            remote_path=remote_path,
        )

    assert exc_info.value.file_path == str(live_file)
    assert "concurrently modified" in str(exc_info.value)


@pytest.mark.chaos
def test_cleanup_service_refuses_deletion_when_source_modified(safety_env):
    """Verify SourceCleanupService re-checks snapshot right before deletion and refuses to delete."""
    source_dir: Path = safety_env["source_dir"]
    code_file = source_dir / "source_code.py"
    code_file.write_text("print('version 1.0')", encoding="utf-8")

    snapshot = create_file_snapshot(str(code_file), str(source_dir), compute_hash=True)

    # Assume verification had passed
    valid_verification = VerificationResult(
        passed=True,
        size_matched=True,
        sha256_matched=True,
        source_unmodified=True,
        source_sha256=snapshot.sha256_hex or "",
        remote_sha256=snapshot.sha256_hex or "",
    )

    # User modifies file on PC right before cleanup step runs
    time.sleep(0.02)
    code_file.write_text("print('version 2.0 edited by developer')", encoding="utf-8")

    cleanup_cfg = CleanupConfig(cleanup_mode=CleanupMode.PERMANENT_DELETE)

    with pytest.raises(SourceFileModifiedError):
        SourceCleanupService.cleanup_source_file(
            source_snapshot=snapshot,
            verification=valid_verification,
            cleanup_config=cleanup_cfg,
            root_dir=source_dir,
        )

    # Verified: user's version 2.0 on PC is NOT deleted!
    assert code_file.exists()
    assert "version 2.0" in code_file.read_text(encoding="utf-8")


@pytest.mark.chaos
def test_backup_engine_e2e_concurrent_modification_records_source_kept_modified(safety_env):
    """Chaos test: End-to-end BackupEngine test where file is concurrently edited on PC.

    Verifications:
    1. During backup of a live file, user modifies content on PC.
    2. BackupEngine detects concurrent modification.
    3. File is NOT deleted from PC (protecting user's latest work).
    4. UI FileLogEvent records status FileTransferStatus.SOURCE_KEPT_MODIFIED.
    5. Database catalog records status FileTransferStatus.SOURCE_KEPT_MODIFIED.
    6. summary.deleted_source_files == 0.
    """
    source_dir: Path = safety_env["source_dir"]
    mapping: FolderMapping = safety_env["mapping"]
    repo: SqliteCatalogRepository = safety_env["repo"]

    live_doc = source_dir / "quarterly_report.xlsx"
    live_doc.write_bytes(b"EXCEL_INITIAL_TABULAR_DATA" * 1000)

    job = safety_env["register_job"](
        BackupJob(
            job_id="job_e2e_concurrent",
            name="Concurrent Modification E2E Test",
            nas_profile_id="prof_synology_safety",
            folder_mappings=(mapping,),
            destination_mode=DestinationMode.INCREMENTAL_TREE,
            cleanup_config=CleanupConfig(
                cleanup_mode=CleanupMode.PERMANENT_DELETE,
                require_sha256_verification=True,
            ),
        )
    )

    # When remote verification hash is computed, modify the PC file!
    def user_saves_new_changes():
        time.sleep(0.02)
        with open(live_doc, "ab") as f:
            f.write(b" -- NEW_EXCEL_CHANGES_SAVED_BY_USER_2026")

    adapter = BitRotCorruptedStorageAdapter(
        corrupt_byte_index=None,  # Keep remote intact
        on_remote_verify_read=user_saves_new_changes,
    )

    logged_events: list[FileLogEvent] = []

    engine = BackupEngine(
        job=job,
        storage_adapter=adapter,
        catalog_repo=repo,
        on_file_log=lambda evt: logged_events.append(evt),
    )

    summary = engine.run()

    # --- Assertion 1: Local file on PC preserved with user's new changes ---
    assert live_doc.exists(), "CRITICAL: PC file was deleted despite concurrent user edits!"
    content = live_doc.read_bytes()
    assert b"NEW_EXCEL_CHANGES_SAVED_BY_USER_2026" in content, "User's new changes were lost!"

    # --- Assertion 2: Summary checks ---
    assert summary.deleted_source_files == 0, "No files should have been deleted on PC!"
    assert summary.failed_files == 1

    # --- Assertion 3: Event & DB records SOURCE_KEPT_MODIFIED ---
    kept_events = [e for e in logged_events if e.status == FileTransferStatus.SOURCE_KEPT_MODIFIED]
    assert len(kept_events) == 1, f"Expected SOURCE_KEPT_MODIFIED event, got: {[e.status for e in logged_events]}"
    assert "snapshot guard" in kept_events[0].message or "modified" in kept_events[0].message

    db_logs = repo.get_file_logs_by_run(summary.run_id)
    assert len(db_logs) == 1
    assert db_logs[0]["status"] == FileTransferStatus.SOURCE_KEPT_MODIFIED
    assert db_logs[0]["source_deleted"] == 0
