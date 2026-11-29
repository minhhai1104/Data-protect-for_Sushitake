"""FTP and FTPS Storage Adapter for Synology NAS using Python ftplib.

Implements StorageAdapter protocol supporting:
- Standard FTP (port 21) and Explicit FTPS (TLS/SSL).
- UTF-8 encoding support for non-ASCII/Vietnamese file and folder names.
- Passive Mode (PASV) data connections.
- Chunked single-pass SHA-256 upload, atomic rename, probe testing, and stream restore
according to docs/ARCHITECTURE_CONTRACT.md.
"""

import contextlib
import ftplib
import hashlib
import io
import posixpath
import ssl
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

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


class _HashingStreamReader:
    """Wrapper around binary stream to compute SHA-256 and notify progress during FTP STOR."""

    def __init__(
        self,
        raw_stream: BinaryIO,
        hasher: Any,
        on_chunk_sent: ProgressCallback | None = None,
    ) -> None:
        self.raw_stream = raw_stream
        self.hasher = hasher
        self.on_chunk_sent = on_chunk_sent

    def read(self, size: int = DEFAULT_CHUNK_SIZE) -> bytes:
        chunk = self.raw_stream.read(size)
        if chunk:
            self.hasher.update(chunk)
            if self.on_chunk_sent is not None:
                self.on_chunk_sent(len(chunk))
        return chunk


class FtpStorageAdapter(StorageAdapter):
    """Storage adapter communicating with Synology NAS over FTP / FTPS."""

    def __init__(
        self,
        profile: NasProfile,
        password: str | None = None,
        credential_store: CredentialStore | None = None,
    ) -> None:
        """Initialize FTP/FTPS adapter.

        Args:
            profile: NasProfile with host, port, username, share_or_root, passive_mode, etc.
            password: Optional raw password.
            credential_store: Optional CredentialStore to look up stored password.
        """
        self.profile = profile
        self._explicit_password = password
        self._credential_store = credential_store
        self._ftp: ftplib.FTP | ftplib.FTP_TLS | None = None

    def _resolve_password(self) -> str:
        """Resolve password from explicit parameter or credential store."""
        if self._explicit_password is not None:
            return self._explicit_password
        if self._credential_store is not None and self.profile.credential_key:
            pwd = self._credential_store.get_password(
                service="SynologyBackupApp",
                username=self.profile.credential_key,
            )
            if pwd is not None:
                return pwd
        return ""

    @staticmethod
    def _normalize_path(remote_path: str) -> str:
        """Convert path to clean POSIX forward-slash format."""
        norm = remote_path.replace("\\", "/").strip()
        if not norm.startswith("/"):
            norm = "/" + norm
        return posixpath.normpath(norm)

    def is_connected(self) -> bool:
        """Check whether the active FTP session is responsive."""
        if self._ftp is None or self._ftp.sock is None:
            return False
        try:
            self._ftp.voidcmd("NOOP")
            return True
        except Exception:
            return False

    def _ensure_connected(self) -> ftplib.FTP | ftplib.FTP_TLS:
        """Ensure FTP client is connected, reconnecting if disconnected."""
        if not self.is_connected():
            self.connect()
        assert self._ftp is not None
        return self._ftp

    def connect(self) -> None:
        """Establish authenticated connection session to Synology NAS."""
        self.disconnect()

        port = self.profile.port if self.profile.port > 0 else 21
        timeout = float(self.profile.timeout_sec) if self.profile.timeout_sec > 0 else 30.0
        password = self._resolve_password()
        is_ftps = self.profile.protocol == ProtocolType.FTPS

        ftp: ftplib.FTP | ftplib.FTP_TLS
        try:
            if is_ftps:
                context = ssl.create_default_context()
                # Synology local self-signed certificates tolerance
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                ftp = ftplib.FTP_TLS(context=context, timeout=timeout)
            else:
                ftp = ftplib.FTP(timeout=timeout)

            ftp.connect(host=self.profile.host, port=port, timeout=timeout)
            ftp.login(user=self.profile.username, passwd=password)

            # Explicit FTPS: secure data connection
            if is_ftps and hasattr(ftp, "prot_p"):
                ftp.prot_p()

            # Set passive mode
            ftp.set_pasv(self.profile.passive_mode)

            # Enable UTF-8 for Vietnamese path support
            ftp.encoding = "utf-8"
            with contextlib.suppress(Exception):
                ftp.sendcmd("OPTS UTF8 ON")

            self._ftp = ftp
        except ftplib.error_perm as exc:
            msg = str(exc)
            if "530" in msg or "login" in msg.lower() or "auth" in msg.lower():
                raise NasAuthenticationError(
                    message=f"FTP authentication rejected for user '{self.profile.username}' at {self.profile.host}:{port}: {msg}",
                    username=self.profile.username,
                    host=self.profile.host,
                    cause=exc,
                ) from exc
            raise NasConnectionError(
                message=f"FTP protocol error connecting to {self.profile.host}:{port}: {msg}",
                host=self.profile.host,
                port=port,
                cause=exc,
            ) from exc
        except TimeoutError as exc:
            raise NasConnectionError(
                message=f"FTP connection timed out connecting to {self.profile.host}:{port} ({timeout}s)",
                host=self.profile.host,
                port=port,
                cause=exc,
            ) from exc
        except OSError as exc:
            raise NasConnectionError(
                message=f"FTP socket error connecting to {self.profile.host}:{port}: {exc}",
                host=self.profile.host,
                port=port,
                cause=exc,
            ) from exc

    def disconnect(self) -> None:
        """Gracefully close FTP network session."""
        if self._ftp is not None:
            try:
                self._ftp.quit()
            except Exception:
                with contextlib.suppress(Exception):
                    self._ftp.close()
            self._ftp = None

    def test_connection(self) -> ConnectionTestResult:
        """Probe FTP connectivity, authentication, root path, write probe, and free disk space."""
        t_start = time.perf_counter()
        probe_path = ""
        ftp = None
        try:
            self.connect()
            latency_ms = (time.perf_counter() - t_start) * 1000.0
            ftp = self._ftp
            assert ftp is not None

            # Verify root path
            root_dir = self._normalize_path(self.profile.share_or_root)
            try:
                ftp.cwd(root_dir)
            except ftplib.error_perm:
                # Attempt to create root if permitted
                try:
                    self.mkdirs(root_dir)
                    ftp.cwd(root_dir)
                except Exception as exc:
                    return ConnectionTestResult(
                        ok=False,
                        protocol=self.profile.protocol,
                        latency_ms=latency_ms,
                        write_permission_ok=False,
                        message=f"Root directory '{root_dir}' does not exist on NAS: {exc}",
                    )

            # Probe write permission
            probe_filename = f".nas_probe_{uuid.uuid4().hex[:8]}.tmp"
            probe_path = posixpath.join(root_dir, probe_filename)
            probe_bytes = b"synology_ftp_probe_ok"

            ftp.storbinary(f"STOR {probe_path}", io.BytesIO(probe_bytes))

            # Verify size
            size = ftp.size(probe_path)
            if size != len(probe_bytes):
                raise OSError(f"Probe write size mismatch: expected {len(probe_bytes)}, got {size}")

            # Delete probe file
            try:
                ftp.delete(probe_path)
                probe_path = ""
            except Exception:
                pass

            # Query free space if server supports AVBL command (e.g. Pure-FTPd / ProFTPD)
            free_bytes: int | None = None
            try:
                resp = ftp.sendcmd(f"AVBL {root_dir}")
                # Format: "213 <bytes>"
                parts = resp.strip().split()
                if len(parts) >= 2 and parts[0] == "213":
                    free_bytes = int(parts[1])
            except Exception:
                free_bytes = None

            return ConnectionTestResult(
                ok=True,
                protocol=self.profile.protocol,
                latency_ms=round(latency_ms, 2),
                write_permission_ok=True,
                free_space_bytes=free_bytes,
                message="FTP connection, authentication, and write probe succeeded",
            )
        except (NasAuthenticationError, NasConnectionError) as exc:
            return ConnectionTestResult(
                ok=False,
                protocol=self.profile.protocol,
                latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                write_permission_ok=False,
                message=str(exc),
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                protocol=self.profile.protocol,
                latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                write_permission_ok=False,
                message=f"FTP connection test failed: {exc}",
            )
        finally:
            if probe_path and ftp is not None:
                with contextlib.suppress(Exception):
                    ftp.delete(probe_path)

    def stat_file(self, remote_path: str) -> RemoteFileStat:
        """Inspect existence, size, and mtime timestamp of remote file on NAS."""
        ftp = self._ensure_connected()
        norm_path = self._normalize_path(remote_path)

        try:
            size = ftp.size(norm_path)
            if size is None:
                # Some servers return None for directories or non-existent files
                return RemoteFileStat(remote_path=norm_path, exists=False)

            # Query mtime via MDTM command
            mtime_epoch = 0.0
            try:
                mdtm_resp = ftp.sendcmd(f"MDTM {norm_path}")
                # Format: "213 YYYYMMDDhhmmss"
                code, _, ts_str = mdtm_resp.partition(" ")
                if code == "213":
                    dt = datetime.strptime(ts_str.strip()[:14], "%Y%m%d%H%M%S")
                    mtime_epoch = dt.timestamp()
            except Exception:
                mtime_epoch = 0.0

            return RemoteFileStat(
                remote_path=norm_path,
                exists=True,
                size_bytes=int(size),
                mtime_epoch=mtime_epoch,
            )
        except (ftplib.error_perm, ftplib.error_temp, OSError):
            return RemoteFileStat(
                remote_path=norm_path,
                exists=False,
                size_bytes=0,
                mtime_epoch=0.0,
            )

    def list_dir(self, remote_dir: str) -> list[RemoteFileStat]:
        """List immediate child files and directories inside remote_dir."""
        ftp = self._ensure_connected()
        norm_dir = self._normalize_path(remote_dir)

        results: list[RemoteFileStat] = []

        # Try MLSD (RFC 3659 structured machine-readable directory listing)
        try:
            for item_name, facts in ftp.mlsd(norm_dir):
                if item_name in (".", ".."):
                    continue
                child_path = posixpath.join(norm_dir, item_name)
                size_bytes = int(facts.get("size", 0))
                mtime_epoch = 0.0
                modify_str = facts.get("modify")
                if modify_str:
                    try:
                        dt = datetime.strptime(modify_str[:14], "%Y%m%d%H%M%S")
                        mtime_epoch = dt.timestamp()
                    except Exception:
                        pass
                results.append(
                    RemoteFileStat(
                        remote_path=child_path,
                        exists=True,
                        size_bytes=size_bytes,
                        mtime_epoch=mtime_epoch,
                    )
                )
            return results
        except (ftplib.error_perm, AttributeError):
            pass

        # Fallback to NLST
        try:
            entries = ftp.nlst(norm_dir)
        except ftplib.error_perm as exc:
            raise NasPathNotFoundError(
                message=f"Remote directory not found on FTP NAS: {norm_dir}",
                remote_path=norm_dir,
            ) from exc

        for entry in entries:
            # NLST may return basename or full path depending on FTP server
            child_name = posixpath.basename(entry)
            if child_name in (".", "..", ""):
                continue
            child_path = posixpath.join(norm_dir, child_name)
            stat = self.stat_file(child_path)
            results.append(stat)

        return results

    def mkdirs(self, remote_dir: str) -> None:
        """Recursively create directory hierarchy on NAS if not already existing."""
        ftp = self._ensure_connected()
        norm_dir = self._normalize_path(remote_dir)
        parts = [p for p in norm_dir.strip("/").split("/") if p]
        curr = "/" if norm_dir.startswith("/") else ""

        for part in parts:
            curr = posixpath.join(curr, part) if curr and curr != "/" else f"/{part}"
            with contextlib.suppress(ftplib.error_perm, ftplib.error_temp, OSError):
                ftp.mkd(curr)

    def upload_stream(
        self,
        stream: BinaryIO,
        remote_staging_path: str,
        expected_size: int,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_chunk_sent: ProgressCallback | None = None,
    ) -> str:
        """Upload stream to remote staging file (.part.<run_id>) while computing SHA-256."""
        ftp = self._ensure_connected()
        norm_staging = self._normalize_path(remote_staging_path)

        parent_dir = posixpath.dirname(norm_staging)
        if parent_dir and parent_dir != "/":
            self.mkdirs(parent_dir)

        hasher = hashlib.sha256()
        reader = _HashingStreamReader(stream, hasher, on_chunk_sent)

        # Upload using binary mode with chunk size blocksize
        ftp.storbinary(f"STOR {norm_staging}", reader, blocksize=chunk_size)

        return hasher.hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        """Atomically rename staging file (.part.<run_id>) to final destination on NAS."""
        ftp = self._ensure_connected()
        src = self._normalize_path(remote_staging_path)
        dst = self._normalize_path(remote_final_path)

        # Ensure destination parent exists
        dst_parent = posixpath.dirname(dst)
        if dst_parent and dst_parent != "/":
            self.mkdirs(dst_parent)

        try:
            ftp.rename(src, dst)
        except ftplib.error_perm:
            # Some FTP servers reject rename if destination exists
            with contextlib.suppress(Exception):
                ftp.delete(dst)
            ftp.rename(src, dst)

    def compute_remote_sha256(
        self,
        remote_path: str,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_chunk_read: ProgressCallback | None = None,
    ) -> str:
        """Stream read remote file from NAS in chunks and calculate its actual SHA-256."""
        ftp = self._ensure_connected()
        norm_path = self._normalize_path(remote_path)

        hasher = hashlib.sha256()

        def _chunk_callback(chunk: bytes) -> None:
            hasher.update(chunk)
            if on_chunk_read is not None:
                on_chunk_read(len(chunk))

        try:
            ftp.retrbinary(f"RETR {norm_path}", _chunk_callback, blocksize=chunk_size)
        except ftplib.error_perm as exc:
            raise NasPathNotFoundError(
                message=f"Cannot compute SHA-256; file not found on FTP server: {norm_path}",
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
        ftp = self._ensure_connected()
        norm_remote = self._normalize_path(remote_path)
        local_target = Path(local_staging_path).resolve()
        local_target.parent.mkdir(parents=True, exist_ok=True)

        hasher = hashlib.sha256()
        with open(local_target, "wb") as f_out:
            def _chunk_callback(chunk: bytes) -> None:
                hasher.update(chunk)
                f_out.write(chunk)
                if on_chunk_received is not None:
                    on_chunk_received(len(chunk))

            ftp.retrbinary(f"RETR {norm_remote}", _chunk_callback, blocksize=chunk_size)

        return hasher.hexdigest()

    def delete_file(self, remote_path: str) -> None:
        """Delete file on NAS (safely ignores non-existent files)."""
        ftp = self._ensure_connected()
        norm_path = self._normalize_path(remote_path)
        with contextlib.suppress(ftplib.error_perm, ftplib.error_temp, OSError):
            ftp.delete(norm_path)
