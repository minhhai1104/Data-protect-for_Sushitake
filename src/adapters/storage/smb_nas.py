"""SMB/UNC Storage Adapter for Synology NAS on Windows.

Implements StorageAdapter protocol supporting:
- Native Windows UNC paths (\\\\host\\share\\subpath) with Windows Long Path (\\\\?\\UNC\\).
- Windows Network Credential Authentication via WNetAddConnection2W (mpr.dll).
- Chunked single-pass SHA-256 upload, atomic os.replace rename, probe test,
and stream download according to docs/ARCHITECTURE_CONTRACT.md.
"""

import contextlib
import ctypes
import hashlib
import os
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import BinaryIO

from src.adapters.storage.base import DEFAULT_CHUNK_SIZE
from src.adapters.storage.local_fs import normalize_windows_path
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

# Windows Networking API Constants
RESOURCETYPE_DISK = 0x00000001
CONNECT_TEMPORARY = 0x00000004
NO_ERROR = 0
ERROR_ALREADY_ASSIGNED = 85
ERROR_SESSION_CREDENTIAL_CONFLICT = 1219
ERROR_LOGON_FAILURE = 1326
ERROR_BAD_NETPATH = 53
ERROR_NETWORK_UNREACHABLE = 1231


if sys.platform == "win32":
    from ctypes import wintypes

    class _NETRESOURCEW(ctypes.Structure):
        _fields_ = [
            ("dwScope", wintypes.DWORD),
            ("dwType", wintypes.DWORD),
            ("dwDisplayType", wintypes.DWORD),
            ("dwUsage", wintypes.DWORD),
            ("lpLocalName", wintypes.LPWSTR),
            ("lpRemoteName", wintypes.LPWSTR),
            ("lpComment", wintypes.LPWSTR),
            ("lpProvider", wintypes.LPWSTR),
        ]


class SmbStorageAdapter(StorageAdapter):
    """Storage adapter communicating with Synology NAS over Windows SMB / UNC Share."""

    def __init__(
        self,
        profile: NasProfile,
        password: str | None = None,
        credential_store: CredentialStore | None = None,
    ) -> None:
        """Initialize SMB/UNC adapter.

        Args:
            profile: NasProfile containing host, share_or_root, username, etc.
            password: Optional raw password.
            credential_store: Optional CredentialStore to look up stored password.
        """
        self.profile = profile
        self._explicit_password = password
        self._credential_store = credential_store
        self._connected = False
        self._unc_root = self._build_unc_root()

    def _build_unc_root(self) -> str:
        """Construct the UNC root prefix (e.g. \\\\192.168.1.10\\BackupShare)."""
        raw = self.profile.share_or_root.replace("/", "\\").strip()
        if raw.startswith("\\\\"):
            return raw
        if ":" in raw:
            return raw
        share = raw.strip("\\")
        return f"\\\\{self.profile.host}\\{share}"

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

    def _resolve_unc_path(self, remote_path: str) -> str:
        """Resolve an abstract remote path to a full normalized Windows UNC path."""
        clean = remote_path.replace("/", "\\").strip()
        if clean.startswith(("\\\\", "\\\\?\\UNC\\", "\\\\?\\unc\\")):
            return normalize_windows_path(clean)

        clean = clean.lstrip("\\")
        if ":" in self._unc_root:
            full = os.path.join(self._unc_root, clean)
            return normalize_windows_path(full)

        # If remote_path already repeats the share name at start, don't duplicate
        share_part = self.profile.share_or_root.replace("/", "\\").strip("\\")
        if clean.startswith(share_part + "\\"):
            full = f"\\\\{self.profile.host}\\{clean}"
        elif clean == share_part:
            full = f"\\\\{self.profile.host}\\{share_part}"
        else:
            full = os.path.join(self._unc_root, clean)

        return normalize_windows_path(full)

    def is_connected(self) -> bool:
        """Check whether SMB connection session is established."""
        return self._connected

    def connect(self) -> None:
        """Establish authenticated SMB session to Synology NAS UNC share."""
        password = self._resolve_password()
        username = self.profile.username

        # On Windows, authenticate UNC share if credentials provided and it's a network UNC
        if sys.platform == "win32" and (username or password) and self._unc_root.startswith("\\\\") and ":" not in self._unc_root:
            try:
                mpr = ctypes.WinDLL("mpr.dll")
                net_res = _NETRESOURCEW()
                net_res.dwType = RESOURCETYPE_DISK
                net_res.lpRemoteName = self._unc_root
                net_res.lpLocalName = None
                net_res.lpProvider = None

                ret = mpr.WNetAddConnection2W(
                    ctypes.byref(net_res),
                    password or "",
                    username or "",
                    CONNECT_TEMPORARY,
                )

                if ret in (NO_ERROR, ERROR_ALREADY_ASSIGNED, ERROR_SESSION_CREDENTIAL_CONFLICT):
                    self._connected = True
                    return
                elif ret == ERROR_LOGON_FAILURE:
                    raise NasAuthenticationError(
                        message=f"SMB authentication rejected for user '{username}' on share {self._unc_root}",
                        username=username,
                        host=self.profile.host,
                    )
                elif ret in (ERROR_BAD_NETPATH, ERROR_NETWORK_UNREACHABLE):
                    raise NasConnectionError(
                        message=f"Cannot reach SMB host/share at {self._unc_root} (Error {ret})",
                        host=self.profile.host,
                        port=self.profile.port or 445,
                    )
                else:
                    # Other win32 network errors
                    raise NasConnectionError(
                        message=f"Failed to authenticate SMB connection to {self._unc_root}: Win32 Error {ret}",
                        host=self.profile.host,
                        port=self.profile.port or 445,
                    )
            except (NasAuthenticationError, NasConnectionError):
                raise
            except Exception as exc:
                raise NasConnectionError(
                    message=f"Failed to establish SMB session to {self._unc_root}: {exc}",
                    host=self.profile.host,
                    port=self.profile.port or 445,
                    cause=exc,
                ) from exc

        self._connected = True

    def disconnect(self) -> None:
        """Gracefully release SMB authenticated share session."""
        if sys.platform == "win32" and self._connected:
            try:
                mpr = ctypes.WinDLL("mpr.dll")
                # WNetCancelConnection2W(lpName, dwFlags, fForce)
                mpr.WNetCancelConnection2W(self._unc_root, 0, True)
            except Exception:
                pass
        self._connected = False

    def test_connection(self) -> ConnectionTestResult:
        """Probe SMB latency, authentication, write permission, and free disk space."""
        t_start = time.perf_counter()
        probe_path = ""
        try:
            self.connect()
            latency_ms = (time.perf_counter() - t_start) * 1000.0

            unc_root_norm = normalize_windows_path(self._unc_root)

            # Check root exists or create
            if not os.path.exists(unc_root_norm):
                try:
                    os.makedirs(unc_root_norm, exist_ok=True)
                except Exception as exc:
                    return ConnectionTestResult(
                        ok=False,
                        protocol=ProtocolType.SMB,
                        latency_ms=round(latency_ms, 2),
                        write_permission_ok=False,
                        message=f"SMB UNC root does not exist or inaccessible: {unc_root_norm} ({exc})",
                    )

            # Write probe
            probe_filename = f".nas_probe_{uuid.uuid4().hex[:8]}.tmp"
            probe_path = os.path.join(unc_root_norm, probe_filename)
            probe_bytes = b"synology_smb_probe_ok"

            with open(probe_path, "wb") as f_probe:
                f_probe.write(probe_bytes)

            probe_size = os.path.getsize(probe_path)
            if probe_size != len(probe_bytes):
                raise OSError(f"Probe write size mismatch: expected {len(probe_bytes)}, got {probe_size}")

            # Delete probe
            try:
                os.remove(probe_path)
                probe_path = ""
            except Exception:
                pass

            # Query disk free space
            free_bytes: int | None = None
            try:
                usage = shutil.disk_usage(unc_root_norm)
                free_bytes = int(usage.free)
            except Exception:
                free_bytes = None

            return ConnectionTestResult(
                ok=True,
                protocol=ProtocolType.SMB,
                latency_ms=round(latency_ms, 2),
                write_permission_ok=True,
                free_space_bytes=free_bytes,
                message="SMB share connection, authentication, and write probe succeeded",
            )
        except (NasAuthenticationError, NasConnectionError) as exc:
            return ConnectionTestResult(
                ok=False,
                protocol=ProtocolType.SMB,
                latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                write_permission_ok=False,
                message=str(exc),
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                protocol=ProtocolType.SMB,
                latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                write_permission_ok=False,
                message=f"SMB connection test failed: {exc}",
            )
        finally:
            if probe_path and os.path.exists(probe_path):
                with contextlib.suppress(Exception):
                    os.remove(probe_path)

    def stat_file(self, remote_path: str) -> RemoteFileStat:
        """Inspect existence, size, and mtime timestamp of remote file on NAS UNC share."""
        unc_target = self._resolve_unc_path(remote_path)
        try:
            st = os.stat(unc_target)
            return RemoteFileStat(
                remote_path=remote_path,
                exists=True,
                size_bytes=int(st.st_size),
                mtime_epoch=float(st.st_mtime),
            )
        except (FileNotFoundError, OSError):
            return RemoteFileStat(
                remote_path=remote_path,
                exists=False,
                size_bytes=0,
                mtime_epoch=0.0,
            )

    def list_dir(self, remote_dir: str) -> list[RemoteFileStat]:
        """List immediate child files and directories inside remote_dir."""
        unc_target = self._resolve_unc_path(remote_dir)
        if not os.path.exists(unc_target):
            raise NasPathNotFoundError(
                message=f"Remote directory not found on SMB share: {unc_target}",
                remote_path=remote_dir,
            )

        results: list[RemoteFileStat] = []
        try:
            with os.scandir(unc_target) as it:
                for entry in it:
                    try:
                        st = entry.stat()
                        clean_dir = remote_dir.rstrip("/\\")
                        child_rel = f"{clean_dir}/{entry.name}"
                        results.append(
                            RemoteFileStat(
                                remote_path=child_rel,
                                exists=True,
                                size_bytes=int(st.st_size),
                                mtime_epoch=float(st.st_mtime),
                            )
                        )
                    except OSError:
                        continue
        except OSError as exc:
            raise NasPathNotFoundError(
                message=f"Error listing SMB directory: {unc_target} ({exc})",
                remote_path=remote_dir,
            ) from exc

        return results

    def mkdirs(self, remote_dir: str) -> None:
        """Recursively create directory hierarchy on SMB share if not already existing."""
        unc_target = self._resolve_unc_path(remote_dir)
        os.makedirs(unc_target, exist_ok=True)

    def upload_stream(
        self,
        stream: BinaryIO,
        remote_staging_path: str,
        expected_size: int,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_chunk_sent: ProgressCallback | None = None,
    ) -> str:
        """Upload stream to remote staging file (.part.<run_id>) in chunks while computing SHA-256."""
        unc_staging = self._resolve_unc_path(remote_staging_path)
        parent_dir = os.path.dirname(unc_staging)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

        hasher = hashlib.sha256()
        with open(unc_staging, "wb") as f_out:
            while True:
                chunk = stream.read(chunk_size)
                if not chunk:
                    break
                hasher.update(chunk)
                f_out.write(chunk)
                if on_chunk_sent is not None:
                    on_chunk_sent(len(chunk))

            f_out.flush()
            os.fsync(f_out.fileno())

        return hasher.hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        """Atomically rename staging file (.part.<run_id>) to final destination on SMB share."""
        unc_staging = self._resolve_unc_path(remote_staging_path)
        unc_final = self._resolve_unc_path(remote_final_path)

        final_parent = os.path.dirname(unc_final)
        if final_parent:
            os.makedirs(final_parent, exist_ok=True)

        # os.replace is atomic on Windows NTFS and SMB shares
        os.replace(unc_staging, unc_final)

    def compute_remote_sha256(
        self,
        remote_path: str,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_chunk_read: ProgressCallback | None = None,
    ) -> str:
        """Stream read remote file from SMB share in chunks and calculate its actual SHA-256."""
        unc_target = self._resolve_unc_path(remote_path)
        if not os.path.exists(unc_target):
            raise NasPathNotFoundError(
                message=f"Cannot compute SHA-256; file not found on SMB share: {unc_target}",
                remote_path=remote_path,
            )

        hasher = hashlib.sha256()
        with open(unc_target, "rb") as f_in:
            while True:
                chunk = f_in.read(chunk_size)
                if not chunk:
                    break
                hasher.update(chunk)
                if on_chunk_read is not None:
                    on_chunk_read(len(chunk))

        return hasher.hexdigest()

    def download_stream(
        self,
        remote_path: str,
        local_staging_path: str,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        on_chunk_received: ProgressCallback | None = None,
    ) -> str:
        """Download file from SMB share to local staging path and return its SHA-256."""
        unc_target = self._resolve_unc_path(remote_path)
        if not os.path.exists(unc_target):
            raise NasPathNotFoundError(
                message=f"Cannot download; file not found on SMB share: {unc_target}",
                remote_path=remote_path,
            )

        local_path = Path(local_staging_path).resolve()
        local_path.parent.mkdir(parents=True, exist_ok=True)

        hasher = hashlib.sha256()
        with open(unc_target, "rb") as f_in, open(local_path, "wb") as f_out:
            while True:
                chunk = f_in.read(chunk_size)
                if not chunk:
                    break
                hasher.update(chunk)
                f_out.write(chunk)
                if on_chunk_received is not None:
                    on_chunk_received(len(chunk))

            f_out.flush()

        return hasher.hexdigest()

    def delete_file(self, remote_path: str) -> None:
        """Delete file on SMB share (safely ignores non-existent files)."""
        unc_target = self._resolve_unc_path(remote_path)
        try:
            if os.path.exists(unc_target):
                os.remove(unc_target)
        except OSError:
            pass
