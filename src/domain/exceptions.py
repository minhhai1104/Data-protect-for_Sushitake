"""Domain exceptions hierarchy for Backup-data-to-NAS.

Provides structured, specific domain error classes to ensure all failure modes
(network disconnects, credential failures, disk exhaustion, hash mismatches,
concurrent file modification, locked files, and path traversal exploits)
are precisely identified, logged, and surfaced to users and UI without crashing.
"""



class BackupAppError(Exception):
    """Base exception for all domain-specific errors in Backup-data-to-NAS."""

    def __init__(self, message: str = "", *args: object) -> None:
        super().__init__(message, *args)
        self.message = message

    def __str__(self) -> str:
        return self.message or self.__class__.__name__


class NasConnectionError(BackupAppError):
    """Raised when network connection to Synology NAS cannot be established or is lost."""

    def __init__(
        self,
        message: str = "Failed to connect to Synology NAS",
        host: str | None = None,
        port: int | None = None,
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.host = host
        self.port = port
        self.cause = cause


class NasAuthenticationError(NasConnectionError):
    """Raised when authentication credentials (username/password/key) are rejected by NAS."""

    def __init__(
        self,
        message: str = "Authentication failed for Synology NAS",
        username: str | None = None,
        host: str | None = None,
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message=message, host=host, cause=cause)
        self.username = username


class NasPathNotFoundError(BackupAppError):
    """Raised when a configured shared folder or remote path does not exist on NAS."""

    def __init__(
        self,
        message: str = "Remote path not found on NAS",
        remote_path: str | None = None,
    ) -> None:
        super().__init__(message)
        self.remote_path = remote_path


class StorageFullError(BackupAppError):
    """Raised when destination NAS or local PC volume runs out of free disk space."""

    def __init__(
        self,
        message: str = "Destination storage or local disk is full",
        available_bytes: int | None = None,
        required_bytes: int | None = None,
    ) -> None:
        super().__init__(message)
        self.available_bytes = available_bytes
        self.required_bytes = required_bytes


class VerificationFailedError(BackupAppError):
    """Raised when a file fails the Two-Layer Integrity Gate for any reason."""

    def __init__(
        self,
        message: str = "File failed Two-Layer Integrity Gate verification",
        file_path: str | None = None,
        reason: str | None = None,
    ) -> None:
        super().__init__(message)
        self.file_path = file_path
        self.reason = reason


class ChecksumMismatchError(VerificationFailedError):
    """Raised when source and destination SHA-256 hashes do not match."""

    def __init__(
        self,
        message: str = "Integrity check failed: SHA-256 checksum mismatch",
        file_path: str | None = None,
        expected_sha256: str | None = None,
        actual_sha256: str | None = None,
    ) -> None:
        super().__init__(message=message, file_path=file_path, reason=message)
        self.expected_sha256 = expected_sha256
        self.actual_sha256 = actual_sha256


class SourceFileModifiedError(BackupAppError):
    """Raised during Verify-Before-Delete if source file was modified concurrently on PC."""

    def __init__(
        self,
        message: str = "Source file was modified during backup; deletion safely aborted",
        file_path: str | None = None,
        expected_mtime_ns: int | None = None,
        actual_mtime_ns: int | None = None,
    ) -> None:
        super().__init__(message)
        self.file_path = file_path
        self.expected_mtime_ns = expected_mtime_ns
        self.actual_mtime_ns = actual_mtime_ns


class LockedFileError(BackupAppError):
    """Raised when local source file is locked by another process (e.g. Word, Excel, DB)."""

    def __init__(
        self,
        message: str = "File is locked by another process or access is denied",
        file_path: str | None = None,
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.file_path = file_path
        self.cause = cause


class PathTraversalSecurityError(BackupAppError):
    """Raised when an unsafe relative path attempts directory traversal (Zip Slip exploit)."""

    def __init__(
        self,
        message: str = "Security violation: Path traversal detected",
        attempted_path: str | None = None,
        base_dir: str | None = None,
    ) -> None:
        super().__init__(message)
        self.attempted_path = attempted_path
        self.base_dir = base_dir
