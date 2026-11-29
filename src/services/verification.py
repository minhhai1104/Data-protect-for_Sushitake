"""Two-Layer Integrity Gate verification service for Backup-data-to-NAS.

Executes mandatory verification checks according to docs/ARCHITECTURE_CONTRACT.md section 4:
1. Layer 1: 100% byte size equality between local source snapshot and remote NAS target.
2. Layer 2: 100% SHA-256 hash match between single-pass source hash and computed remote NAS hash.
3. Layer 3 (Snapshot Guard): Verify local source file on PC was not modified or corrupted
   during transfer before any cleanup can proceed.
"""


from src.adapters.storage.local_fs import has_file_modified
from src.domain.exceptions import (
    ChecksumMismatchError,
    SourceFileModifiedError,
    VerificationFailedError,
)
from src.domain.models import (
    RemoteFileStat,
    SourceFileSnapshot,
    VerificationResult,
)
from src.domain.protocols import ProgressCallback, StorageAdapter


class TwoLayerIntegrityGate:
    """Verifies file integrity across local PC and remote Synology NAS."""

    def __init__(self, storage_adapter: StorageAdapter) -> None:
        """Initialize the verification gate with an active storage adapter.

        Args:
            storage_adapter: StorageAdapter used to query stats and stream hashes from NAS.
        """
        self.storage_adapter = storage_adapter

    def verify_file(
        self,
        source_snapshot: SourceFileSnapshot,
        source_sha256: str,
        remote_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_verify_chunk: ProgressCallback | None = None,
        raise_on_error: bool = False,
    ) -> VerificationResult:
        """Perform the 3-layer verification process on a backed-up file.

        Args:
            source_snapshot: Snapshot of local file taken before transfer started.
            source_sha256: 64-character lowercase SHA-256 hex digest of source file.
            remote_path: Final target path of the file on NAS.
            chunk_size: Streaming chunk size in bytes for hash computation.
            on_verify_chunk: Optional progress callback receiving bytes read during verification.
            raise_on_error: If True, raises domain exception (ChecksumMismatchError, etc.) on failure.

        Returns:
            VerificationResult with detailed pass/fail status and flags.

        Raises:
            VerificationFailedError: If remote file does not exist, Layer 1 size mismatch, or remote read fails.
            ChecksumMismatchError: If Layer 2 SHA-256 does not match between local and remote.
            SourceFileModifiedError: If Layer 3 snapshot guard detects concurrent source modification.
        """
        # --- Layer 1: Byte-size verification ---
        remote_stat: RemoteFileStat = self.storage_adapter.stat_file(remote_path)
        if not remote_stat.exists:
            reason = f"Remote file does not exist on NAS: {remote_path}"
            if raise_on_error:
                raise VerificationFailedError(reason, file_path=source_snapshot.source_path, reason=reason)
            return VerificationResult(
                passed=False,
                size_matched=False,
                sha256_matched=False,
                source_unmodified=True,
                source_sha256=source_sha256,
                remote_sha256="",
                failure_reason=reason,
            )

        if remote_stat.size_bytes != source_snapshot.size_bytes:
            reason = (
                f"Layer 1 size mismatch: local source is {source_snapshot.size_bytes} B, "
                f"remote NAS is {remote_stat.size_bytes} B"
            )
            if raise_on_error:
                raise VerificationFailedError(reason, file_path=source_snapshot.source_path, reason=reason)
            return VerificationResult(
                passed=False,
                size_matched=False,
                sha256_matched=False,
                source_unmodified=True,
                source_sha256=source_sha256,
                remote_sha256="",
                failure_reason=reason,
            )

        # --- Layer 2: Remote SHA-256 stream verification ---
        try:
            remote_sha256 = self.storage_adapter.compute_remote_sha256(
                remote_path=remote_path,
                chunk_size=chunk_size,
                on_chunk_read=on_verify_chunk,
            )
        except Exception as exc:
            reason = f"Layer 2 failed to read and compute remote hash from NAS: {exc}"
            if raise_on_error:
                raise VerificationFailedError(reason, file_path=source_snapshot.source_path, reason=reason) from exc
            return VerificationResult(
                passed=False,
                size_matched=True,
                sha256_matched=False,
                source_unmodified=True,
                source_sha256=source_sha256,
                remote_sha256="",
                failure_reason=reason,
            )

        if remote_sha256.lower() != source_sha256.lower():
            reason = (
                f"Layer 2 SHA-256 mismatch: local {source_sha256[:12]}... "
                f"!= remote {remote_sha256[:12]}..."
            )
            if raise_on_error:
                raise ChecksumMismatchError(
                    message=reason,
                    file_path=source_snapshot.source_path,
                    expected_sha256=source_sha256,
                    actual_sha256=remote_sha256,
                )
            return VerificationResult(
                passed=False,
                size_matched=True,
                sha256_matched=False,
                source_unmodified=True,
                source_sha256=source_sha256,
                remote_sha256=remote_sha256,
                failure_reason=reason,
            )

        # --- Layer 3: Snapshot Guard (concurrent modification detection) ---
        if has_file_modified(source_snapshot):
            reason = (
                "Layer 3 snapshot guard: source file on PC was concurrently modified or touched "
                "during the backup session; file safely retained on PC"
            )
            if raise_on_error:
                raise SourceFileModifiedError(
                    message=reason,
                    file_path=source_snapshot.source_path,
                    expected_mtime_ns=source_snapshot.mtime_ns,
                )
            return VerificationResult(
                passed=False,
                size_matched=True,
                sha256_matched=True,
                source_unmodified=False,
                source_sha256=source_sha256,
                remote_sha256=remote_sha256,
                failure_reason=reason,
            )

        # All 3 layers passed 100%
        return VerificationResult(
            passed=True,
            size_matched=True,
            sha256_matched=True,
            source_unmodified=True,
            source_sha256=source_sha256,
            remote_sha256=remote_sha256,
            failure_reason=None,
        )

    def verify_file_strict(
        self,
        source_snapshot: SourceFileSnapshot,
        source_sha256: str,
        remote_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_verify_chunk: ProgressCallback | None = None,
    ) -> VerificationResult:
        """Perform 3-layer verification and raise domain exceptions on any failure."""
        return self.verify_file(
            source_snapshot=source_snapshot,
            source_sha256=source_sha256,
            remote_path=remote_path,
            chunk_size=chunk_size,
            on_verify_chunk=on_verify_chunk,
            raise_on_error=True,
        )


# Alias for clean architecture conventions
VerificationService = TwoLayerIntegrityGate
