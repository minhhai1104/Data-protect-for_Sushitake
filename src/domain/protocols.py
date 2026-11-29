"""Domain protocols (structural typing interfaces) for Backup-data-to-NAS.

Defines abstraction boundaries for storage adapters, credential security stores,
and persistence catalog repositories according to docs/ARCHITECTURE_CONTRACT.md.
"""

from collections.abc import Callable
from typing import Any, BinaryIO, Protocol, runtime_checkable

from .enums import FileTransferStatus
from .models import (
    BackupJob,
    ConnectionTestResult,
    JobRunSummary,
    NasProfile,
    RemoteFileStat,
    ZaloVaultConfig,
)

ProgressCallback = Callable[[int], None]
"""Callback signature receiving the number of newly transferred/read bytes in each chunk."""


@runtime_checkable
class StorageAdapter(Protocol):
    """Abstract protocol for multi-protocol storage targets (SMB, FTP, FTPS, SFTP)."""

    def connect(self) -> None:
        """Establish authenticated connection session to the Synology NAS."""
        ...

    def disconnect(self) -> None:
        """Gracefully close network connections and release sockets/handles."""
        ...

    def test_connection(self) -> ConnectionTestResult:
        """Probe NAS connectivity: authentication, root path, write probe, free disk space."""
        ...

    def stat_file(self, remote_path: str) -> RemoteFileStat:
        """Inspect existence, size in bytes, and mtime timestamp of remote file on NAS."""
        ...

    def list_dir(self, remote_dir: str) -> list[RemoteFileStat]:
        """List immediate child files and directories inside remote_dir."""
        ...

    def mkdirs(self, remote_dir: str) -> None:
        """Recursively create directory hierarchy on NAS if not already existing."""
        ...

    def upload_stream(
        self,
        stream: BinaryIO,
        remote_staging_path: str,
        expected_size: int,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_sent: ProgressCallback | None = None,
    ) -> str:
        """Upload stream to remote staging file (.part.<run_id>) in chunks.

        Calculates SHA-256 single-pass during upload and returns hex digest.
        """
        ...

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        """Atomically rename staging file (.part.<run_id>) to final destination on NAS."""
        ...

    def compute_remote_sha256(
        self,
        remote_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_read: ProgressCallback | None = None,
    ) -> str:
        """Stream read remote file from NAS in chunks and calculate its actual SHA-256."""
        ...

    def download_stream(
        self,
        remote_path: str,
        local_staging_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_received: ProgressCallback | None = None,
    ) -> str:
        """Download file from NAS to local staging path (for 1-click restore) and return SHA-256."""
        ...

    def delete_file(self, remote_path: str) -> None:
        """Delete file on NAS (used for cleaning aborted .part files or probe files)."""
        ...


@runtime_checkable
class CredentialStore(Protocol):
    """Abstract protocol for secure credential persistence (OS Keyring / AES-256-GCM)."""

    def save_password(self, service: str, username: str, password: str) -> None:
        """Store password or secret token securely."""
        ...

    def get_password(self, service: str, username: str) -> str | None:
        """Retrieve stored password or secret token, or None if not found."""
        ...

    def delete_password(self, service: str, username: str) -> bool:
        """Delete credential from store. Returns True if deleted, False if not found."""
        ...


@runtime_checkable
class CatalogRepository(Protocol):
    """Abstract protocol for SQLite metadata persistence (Profiles, Jobs, Runs, File Logs)."""

    # --- NAS Profile Management ---
    def save_profile(self, profile: NasProfile) -> None:
        """Create or update a NAS connection profile."""
        ...

    def get_profile(self, profile_id: str) -> NasProfile | None:
        """Retrieve NAS profile by its unique identifier."""
        ...

    def list_profiles(self) -> list[NasProfile]:
        """Retrieve all registered NAS profiles."""
        ...

    def delete_profile(self, profile_id: str) -> bool:
        """Delete NAS profile. Returns False if referenced by active jobs or not found."""
        ...

    # --- Backup Job Management ---
    def save_job(self, job: BackupJob) -> None:
        """Create or update a backup job configuration."""
        ...

    def get_job(self, job_id: str) -> BackupJob | None:
        """Retrieve backup job by its unique identifier."""
        ...

    def list_jobs(self) -> list[BackupJob]:
        """Retrieve all registered backup jobs."""
        ...

    def delete_job(self, job_id: str) -> bool:
        """Delete backup job. Returns True if deleted, False if not found."""
        ...

    # --- Job Run History ---
    def create_job_run(self, summary: JobRunSummary) -> None:
        """Record the initial state of a new job run."""
        ...

    def update_job_run(self, summary: JobRunSummary) -> None:
        """Update status and summary metrics of an existing job run."""
        ...

    def save_job_run(self, summary: JobRunSummary) -> None:
        """Create or update a job run summary."""
        ...

    def get_job_run(self, run_id: str) -> JobRunSummary | None:
        """Retrieve job run summary by run_id."""
        ...

    def list_job_runs(
        self,
        job_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[JobRunSummary]:
        """List job runs, optionally filtered by job_id with pagination."""
        ...

    # --- File Transfer Audit Logs ---
    def record_file_log(
        self,
        run_id: str,
        source_path: str,
        remote_path: str,
        size_bytes: int,
        source_sha256: str | None,
        remote_sha256: str | None,
        status: FileTransferStatus,
        source_deleted: bool,
        timestamp: str,
        error_message: str | None = None,
    ) -> None:
        """Record an individual file transfer/verification audit log entry."""
        ...

    def get_file_logs_by_run(
        self,
        run_id: str,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Retrieve file transfer log records for a given run_id."""
        ...

    # --- Zalo Privacy Vault Configuration ---
    def save_zalo_vault_config(self, config: ZaloVaultConfig) -> None:
        """Create or update a Zalo Privacy Vault configuration."""
        ...

    def get_zalo_vault_config(self, vault_id: str = "zalo_vault_default") -> ZaloVaultConfig | None:
        """Retrieve a Zalo Privacy Vault configuration by vault_id."""
        ...
