"""SFTP Storage Adapter for Synology NAS using Paramiko.

Implements StorageAdapter protocol for secure file transfer over SSH/SFTP (port 22).
Provides chunked single-pass SHA-256 upload, atomic rename, statvfs free disk probe,
and stream download according to docs/ARCHITECTURE_CONTRACT.md.
"""

import contextlib
import hashlib
import posixpath
import time
import uuid
from pathlib import Path
from typing import BinaryIO

import paramiko

from src.adapters.storage.base import DEFAULT_CHUNK_SIZE
from src.domain.enums import ProtocolType
from src.domain.exceptions import (
    NasAuthenticationError,
    NasConnectionError,
    NasPathNotFoundError,
)
from src.domain.models import (
    ConnectionTestResult,
    NasProfile,
    RemoteFileStat,
)
from src.domain.protocols import CredentialStore, ProgressCallback, StorageAdapter


class SftpStorageAdapter(StorageAdapter):
    """Storage adapter communicating with Synology NAS over SFTP/SSH."""

    def __init__(
        self,
        profile: NasProfile,
        password: str | None = None,
        credential_store: CredentialStore | None = None,
    ) -> None:
        """Initialize SFTP adapter with NAS profile and credentials.

        Args:
            profile: NasProfile dataclass containing host, port, username, share root, etc.
            password: Optional raw password. If None, queried from credential_store.
            credential_store: Optional CredentialStore to look up stored password.
        """
        self.profile = profile
        self._explicit_password = password
        self._credential_store = credential_store
        self._ssh_client: paramiko.SSHClient | None = None
        self._sftp_client: paramiko.SFTPClient | None = None

    def _resolve_password(self) -> str | None:
        """Resolve password from explicit parameter or credential store."""
        if self._explicit_password is not None:
            return self._explicit_password
        if self._credential_store is not None and self.profile.credential_key:
            return self._credential_store.get_password(
                service="SynologyBackupApp",
                username=self.profile.credential_key,
            )
        return None

    @staticmethod
    def _normalize_path(remote_path: str) -> str:
        """Convert path to clean POSIX forward-slash format."""
        norm = remote_path.replace("\\", "/").strip()
        if not norm.startswith("/"):
            norm = "/" + norm
        return posixpath.normpath(norm)

    def is_connected(self) -> bool:
        """Check whether the active SSH and SFTP session is alive."""
        if self._ssh_client is None or self._sftp_client is None:
            return False
        transport = self._ssh_client.get_transport()
        return bool(transport is not None and transport.is_active())

    def _ensure_connected(self) -> paramiko.SFTPClient:
        """Ensure SFTP client is connected and active, reconnecting if necessary."""
        if not self.is_connected():
            self.connect()
        assert self._sftp_client is not None
        return self._sftp_client

    def connect(self) -> None:
        """Establish authenticated SSH/SFTP connection to Synology NAS."""
        if self.is_connected():
            return

        self.disconnect()
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        port = self.profile.port if self.profile.port > 0 else 22
        timeout = float(self.profile.timeout_sec) if self.profile.timeout_sec > 0 else 30.0
        password = self._resolve_password()

        try:
            ssh.connect(
                hostname=self.profile.host,
                port=port,
                username=self.profile.username,
                password=password,
                timeout=timeout,
                banner_timeout=timeout,
                auth_timeout=timeout,
                look_for_keys=False,
                allow_agent=False,
            )
            sftp = ssh.open_sftp()
            self._ssh_client = ssh
            self._sftp_client = sftp
        except paramiko.AuthenticationException as exc:
            ssh.close()
            raise NasAuthenticationError(
                message=f"SFTP authentication rejected for user '{self.profile.username}' at {self.profile.host}:{port}",
                username=self.profile.username,
                host=self.profile.host,
                cause=exc,
            ) from exc
        except TimeoutError as exc:
            ssh.close()
            raise NasConnectionError(
                message=f"SFTP connection timed out connecting to {self.profile.host}:{port} ({timeout}s)",
                host=self.profile.host,
                port=port,
                cause=exc,
            ) from exc
        except (paramiko.SSHException, OSError) as exc:
            ssh.close()
            raise NasConnectionError(
                message=f"SFTP connection error to {self.profile.host}:{port}: {exc}",
                host=self.profile.host,
                port=port,
                cause=exc,
            ) from exc

    def disconnect(self) -> None:
        """Gracefully close SFTP and SSH client connections."""
        if self._sftp_client is not None:
            with contextlib.suppress(Exception):
                self._sftp_client.close()
            self._sftp_client = None

        if self._ssh_client is not None:
            with contextlib.suppress(Exception):
                self._ssh_client.close()
            self._ssh_client = None

    def test_connection(self) -> ConnectionTestResult:
        """Probe SFTP latency, authentication, write permission, and free space."""
        t_start = time.perf_counter()
        probe_path = ""
        sftp = None
        try:
            self.connect()
            latency_ms = (time.perf_counter() - t_start) * 1000.0
            sftp = self._sftp_client
            assert sftp is not None

            # Verify root path
            root_dir = self._normalize_path(self.profile.share_or_root)
            try:
                sftp.stat(root_dir)
            except OSError:
                # Attempt to create root if permitted
                try:
                    self.mkdirs(root_dir)
                except Exception as exc:
                    return ConnectionTestResult(
                        ok=False,
                        protocol=ProtocolType.SFTP,
                        latency_ms=latency_ms,
                        write_permission_ok=False,
                        message=f"Root path '{root_dir}' does not exist on NAS and cannot be created: {exc}",
                    )

            # Probe write permission
            probe_filename = f".nas_probe_{uuid.uuid4().hex[:8]}.tmp"
            probe_path = posixpath.join(root_dir, probe_filename)
            probe_data = b"synology_sftp_probe_ok"

            with sftp.file(probe_path, "wb") as f_probe:
                f_probe.write(probe_data)

            stat_probe = sftp.stat(probe_path)
            if stat_probe.st_size != len(probe_data):
                raise OSError(f"Probe write size mismatch: expected {len(probe_data)}, got {stat_probe.st_size}")

            # Delete probe file
            try:
                sftp.remove(probe_path)
                probe_path = ""
            except Exception:
                pass

            # Query free space via statvfs if supported
            free_bytes: int | None = None
            statvfs_fn = getattr(sftp, "statvfs", None)
            if callable(statvfs_fn):
                try:
                    vfs = statvfs_fn(root_dir)
                    frsize = getattr(vfs, "f_frsize", 0) or getattr(vfs, "f_bsize", 4096)
                    bavail = getattr(vfs, "f_bavail", 0)
                    free_bytes = int(bavail * frsize)
                except Exception:
                    free_bytes = None

            return ConnectionTestResult(
                ok=True,
                protocol=ProtocolType.SFTP,
                latency_ms=round(latency_ms, 2),
                write_permission_ok=True,
                free_space_bytes=free_bytes,
                message="SFTP connection, authentication, and write probe succeeded",
            )
        except (NasAuthenticationError, NasConnectionError) as exc:
            return ConnectionTestResult(
                ok=False,
                protocol=ProtocolType.SFTP,
                latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                write_permission_ok=False,
                message=str(exc),
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                protocol=ProtocolType.SFTP,
                latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                write_permission_ok=False,
                message=f"SFTP connection test failed: {exc}",
            )
        finally:
            if probe_path and sftp is not None:
                with contextlib.suppress(Exception):
                    sftp.remove(probe_path)

    def stat_file(self, remote_path: str) -> RemoteFileStat:
        """Inspect existence, size, and mtime timestamp of remote file on NAS."""
        sftp = self._ensure_connected()
        norm_path = self._normalize_path(remote_path)
        try:
            st = sftp.stat(norm_path)
            return RemoteFileStat(
                remote_path=norm_path,
                exists=True,
                size_bytes=int(st.st_size or 0),
                mtime_epoch=float(st.st_mtime or 0.0),
            )
        except (FileNotFoundError, OSError):
            return RemoteFileStat(
                remote_path=norm_path,
                exists=False,
                size_bytes=0,
                mtime_epoch=0.0,
            )

    def list_dir(self, remote_dir: str) -> list[RemoteFileStat]:
        """List immediate child files and directories inside remote_dir."""
        sftp = self._ensure_connected()
        norm_dir = self._normalize_path(remote_dir)
        try:
            attrs = sftp.listdir_attr(norm_dir)
        except (FileNotFoundError, OSError) as exc:
            raise NasPathNotFoundError(
                message=f"Remote directory not found on NAS: {norm_dir}",
                remote_path=norm_dir,
            ) from exc

        results: list[RemoteFileStat] = []
        for attr in attrs:
            child_name = attr.filename
            if child_name in (".", ".."):
                continue
            child_path = posixpath.join(norm_dir, child_name)
            results.append(
                RemoteFileStat(
                    remote_path=child_path,
                    exists=True,
                    size_bytes=int(attr.st_size or 0),
                    mtime_epoch=float(attr.st_mtime or 0.0),
                )
            )
        return results

    def mkdirs(self, remote_dir: str) -> None:
        """Recursively create directory hierarchy on NAS if not already existing."""
        sftp = self._ensure_connected()
        norm_dir = self._normalize_path(remote_dir)
        parts = [p for p in norm_dir.strip("/").split("/") if p]
        curr = "/" if norm_dir.startswith("/") else ""

        for part in parts:
            curr = posixpath.join(curr, part) if curr and curr != "/" else f"/{part}"
            try:
                sftp.stat(curr)
            except (FileNotFoundError, OSError):
                with contextlib.suppress(OSError):
                    sftp.mkdir(curr)

    def upload_stream(
        self,
        stream: BinaryIO,
        remote_staging_path: str,
        expected_size: int,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_chunk_sent: ProgressCallback | None = None,
    ) -> str:
        """Upload stream to staging file (.part.<run_id>) in chunks while computing SHA-256."""
        sftp = self._ensure_connected()
        norm_staging = self._normalize_path(remote_staging_path)

        parent_dir = posixpath.dirname(norm_staging)
        if parent_dir and parent_dir != "/":
            self.mkdirs(parent_dir)

        hasher = hashlib.sha256()
        with sftp.file(norm_staging, "wb") as remote_file:
            with contextlib.suppress(Exception):
                remote_file.set_pipelined(True)

            while True:
                chunk = stream.read(chunk_size)
                if not chunk:
                    break
                hasher.update(chunk)
                remote_file.write(chunk)
                if on_chunk_sent is not None:
                    on_chunk_sent(len(chunk))

            remote_file.flush()

        return hasher.hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        """Atomically rename staging file (.part.<run_id>) to final destination on NAS."""
        sftp = self._ensure_connected()
        src = self._normalize_path(remote_staging_path)
        dst = self._normalize_path(remote_final_path)

        # Ensure destination parent exists
        dst_parent = posixpath.dirname(dst)
        if dst_parent and dst_parent != "/":
            self.mkdirs(dst_parent)

        # Try POSIX atomic rename first (overwrites destination atomically if supported)
        try:
            posix_rename_fn = getattr(sftp, "posix_rename", None)
            if callable(posix_rename_fn):
                posix_rename_fn(src, dst)
                return
        except Exception:
            pass

        # Fallback standard SFTP rename (remove destination if exists, then rename)
        with contextlib.suppress(Exception):
            sftp.remove(dst)

        sftp.rename(src, dst)

    def compute_remote_sha256(
        self,
        remote_path: str,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_chunk_read: ProgressCallback | None = None,
    ) -> str:
        """Stream read remote file from NAS in chunks and calculate its actual SHA-256."""
        sftp = self._ensure_connected()
        norm_path = self._normalize_path(remote_path)

        hasher = hashlib.sha256()
        try:
            with sftp.file(norm_path, "rb") as remote_file:
                with contextlib.suppress(Exception):
                    remote_file.set_pipelined(True)

                while True:
                    chunk = remote_file.read(chunk_size)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    if on_chunk_read is not None:
                        on_chunk_read(len(chunk))
        except (FileNotFoundError, OSError) as exc:
            raise NasPathNotFoundError(
                message=f"Cannot compute SHA-256; file not found on NAS: {norm_path}",
                remote_path=norm_path,
            ) from exc

        return hasher.hexdigest()

    def download_stream(
        self,
        remote_path: str,
        local_staging_path: str,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_chunk_received: ProgressCallback | None = None,
    ) -> str:
        """Download file from NAS to local staging path and return its SHA-256."""
        sftp = self._ensure_connected()
        norm_remote = self._normalize_path(remote_path)
        local_target = Path(local_staging_path).resolve()
        local_target.parent.mkdir(parents=True, exist_ok=True)

        hasher = hashlib.sha256()
        with sftp.file(norm_remote, "rb") as remote_file, open(local_target, "wb") as local_file:
            while True:
                    chunk = remote_file.read(chunk_size)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    local_file.write(chunk)
                    if on_chunk_received is not None:
                        on_chunk_received(len(chunk))

        return hasher.hexdigest()

    def delete_file(self, remote_path: str) -> None:
        """Delete file on NAS (safely ignores non-existent files)."""
        sftp = self._ensure_connected()
        norm_path = self._normalize_path(remote_path)
        with contextlib.suppress(FileNotFoundError, OSError):
            sftp.remove(norm_path)
