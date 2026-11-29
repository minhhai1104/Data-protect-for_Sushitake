"""Unit tests for domain models, enums, and exceptions."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from src.domain.enums import (
    CleanupMode,
    DestinationMode,
    FileTransferStatus,
    PostBackupAction,
    ProtocolType,
    ScheduleType,
    UIState,
)
from src.domain.exceptions import (
    BackupAppError,
    ChecksumMismatchError,
    NasAuthenticationError,
    NasConnectionError,
    PathTraversalSecurityError,
)
from src.domain.models import (
    BackupJob,
    FileLogEvent,
    FolderMapping,
    NasProfile,
    ProgressEvent,
    SourceFileSnapshot,
)


def test_enums_values():
    assert ProtocolType.SMB == "SMB"
    assert ProtocolType.SFTP == "SFTP"
    assert DestinationMode.INCREMENTAL_TREE == "INCREMENTAL_TREE"
    assert CleanupMode.RECYCLE_BIN == "RECYCLE_BIN"
    assert ScheduleType.DAILY == "DAILY"
    assert PostBackupAction.SHUTDOWN == "SHUTDOWN"
    assert UIState.RUNNING == "RUNNING"
    assert FileTransferStatus.VERIFIED_OK == "VERIFIED_OK"


def test_nas_profile_immutability():
    profile = NasProfile(
        profile_id="prof_01",
        name="Main Synology",
        protocol=ProtocolType.SMB,
        host="192.168.1.100",
        port=445,
        username="admin",
        credential_key="syno_admin",
        share_or_root="Backups",
    )
    assert profile.profile_id == "prof_01"
    assert profile.timeout_sec == 30
    assert profile.passive_mode is True

    with pytest.raises(FrozenInstanceError):
        profile.port = 446  # type: ignore


def test_backup_job_defaults():
    mapping = FolderMapping(
        mapping_id="m_01",
        source_dir="D:/Work",
        destination_subpath="Work",
    )
    job = BackupJob(
        job_id="job_01",
        name="Daily Work Backup",
        nas_profile_id="prof_01",
        folder_mappings=(mapping,),
    )
    assert job.destination_mode == DestinationMode.INCREMENTAL_TREE
    assert job.chunk_size_bytes == 4 * 1024 * 1024
    assert job.enabled is True
    assert job.last_run_at is None
    assert job.cleanup_config.cleanup_mode == CleanupMode.NONE
    assert job.schedule_config.schedule_type == ScheduleType.MANUAL

    with pytest.raises(FrozenInstanceError):
        job.enabled = False  # type: ignore


def test_source_file_snapshot():
    snap = SourceFileSnapshot(
        source_path="C:/Data/file.txt",
        relative_path="file.txt",
        size_bytes=1024,
        mtime_ns=1700000000000000000,
        sha256_hex="abcdef123456",
    )
    assert snap.size_bytes == 1024
    assert snap.sha256_hex == "abcdef123456"


def test_domain_exceptions_hierarchy():
    base_err = BackupAppError("Base backup error")
    assert isinstance(base_err, Exception)

    conn_err = NasConnectionError("Connection lost", host="192.168.1.50", port=445)
    assert isinstance(conn_err, BackupAppError)
    assert conn_err.host == "192.168.1.50"

    auth_err = NasAuthenticationError("Bad password", username="admin", host="192.168.1.50")
    assert isinstance(auth_err, NasConnectionError)
    assert auth_err.username == "admin"

    hash_err = ChecksumMismatchError(
        "SHA256 mismatch",
        file_path="/data/file.bin",
        expected_sha256="aaa",
        actual_sha256="bbb",
    )
    assert isinstance(hash_err, BackupAppError)
    assert hash_err.expected_sha256 == "aaa"

    sec_err = PathTraversalSecurityError("Exploit detected", attempted_path="../../etc/passwd")
    assert isinstance(sec_err, BackupAppError)
    assert sec_err.attempted_path == "../../etc/passwd"


def test_ui_events_instantiation():
    progress = ProgressEvent(
        run_id="run_1",
        job_id="job_1",
        ui_state=UIState.RUNNING,
        current_file_path="C:/docs/report.pdf",
        current_phase="UPLOADING",
        files_processed=5,
        total_files=10,
        bytes_processed=5242880,
        total_bytes=10485760,
        current_speed_mbps=25.5,
        eta_seconds=2,
        verified_ok_count=4,
        deleted_on_pc_count=0,
    )
    assert progress.ui_state == UIState.RUNNING
    assert progress.eta_seconds == 2

    log_event = FileLogEvent(
        run_id="run_1",
        timestamp_iso=datetime.now(UTC).isoformat(),
        relative_path="report.pdf",
        status=FileTransferStatus.VERIFIED_OK,
        size_bytes=1024,
        sha256_short="abcdef12",
        message="Upload and verified successfully",
    )
    assert log_event.status == FileTransferStatus.VERIFIED_OK
