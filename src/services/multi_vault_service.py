"""Multi-Folder Encrypted Vault Orchestration Service (v3.0).

Implements ADR-007, ADR-009, ADR-010 & ADR-011:
- Single unified engine for Data Protect & Zalo Protect workflows.
- DPAPI-sealed job catalog at %APPDATA%\\DataProtect\\sys_jobs.dat (with safe
  migration from legacy multi_vault_jobs.json and thread-safe atomic writes).
- Vault overwrite protection via JobLockStatus.PARTIAL & unique .dat validation.
- Real Synology NAS sync (WoL -> connect -> mkdirs -> .part upload -> rename_atomic
  -> TwoLayerIntegrityGate -> disconnect) plus automatic NAS restore on missing local vault.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from src.adapters.security.app_paths import get_app_data_dir, get_legacy_app_data_dir
from src.adapters.security.hardware_key import dpapi_protect, dpapi_unprotect
from src.adapters.security.multi_vault_adapter import (
    MultiFolderVaultAdapter,
    _extended_walk_path,
    is_ignorable_noise_file,
)
from src.adapters.storage.base import compute_file_sha256
from src.adapters.storage.factory import create_storage_adapter
from src.adapters.storage.local_fs import create_file_snapshot, normalize_windows_path
from src.adapters.system.process_ctl import launch_zalo_app, terminate_zalo_processes
from src.adapters.system.wol import send_wake_on_lan
from src.adapters.system.zalo_network_guard import block_zalo_network, unblock_zalo_network
from src.adapters.system.zalo_shield import disable_anti_sync_shield, enable_anti_sync_shield
from src.adapters.system.zalo_sync_guard import (
    arm_zalo_sync_guard,
    disarm_zalo_sync_guard,
    is_guard_proxy_config_file,
)
from src.domain.enums import JobLockStatus
from src.domain.models import (
    MultiVaultJobReport,
    NasProfile,
    ProtectedVaultJob,
    ZaloVaultConfig,
)
from src.domain.protocols import CredentialStore, StorageAdapter
from src.services.verification import TwoLayerIntegrityGate
from src.services.zalo_vault_service import (
    ALWAYS_IGNORED_FILENAMES,
    BROWSER_CACHE_DIR_NAMES,
    ZaloVaultService,
)

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str, int, int, str], None]

BASE_TEMP_EXCLUDE_PATTERNS: tuple[str, ...] = (
    "*.tmp",
    "~$*",
    "Thumbs.db",
    "desktop.ini",
    "*.part.*",
)

ZALO_CACHE_EXCLUDE_PATTERNS: tuple[str, ...] = tuple(
    sorted(BROWSER_CACHE_DIR_NAMES | ALWAYS_IGNORED_FILENAMES)
)


def _normalize_path_cmp(path_str: str) -> str:
    return os.path.normcase(os.path.abspath(path_str.strip()))


def _slugify_job_name(job_name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", job_name)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_only).strip("_")
    if not slug or slug == "sys32cache":
        return "vcache"
    return slug[:32]


def _get_existing_ancestor(path: Path) -> Path:
    curr = path
    while not curr.exists():
        parent = curr.parent
        if parent == curr:
            break
        curr = parent
    return curr


class MultiVaultService:
    """Orchestrates configuration, locking, unlocking, and NAS sync of protected vault jobs."""

    def __init__(
        self,
        config_path: Path | None = None,
        storage_adapter: StorageAdapter | None = None,
        nas_profile: NasProfile | None = None,
        credential_store: CredentialStore | None = None,
        device_id: str = "default_pc",
    ) -> None:
        self._lock = threading.RLock()
        self._use_dpapi_config = config_path is None
        self.config_path = config_path or self._get_default_config_path()
        self.storage_adapter = storage_adapter
        self.nas_profile = nas_profile
        self.credential_store = credential_store
        self.device_id = (device_id or "default_pc").strip() or "default_pc"
        self._zalo_skip_browser_cache = True
        self._zalo_offline_block_when_locked = False
        self._jobs: dict[str, ProtectedVaultJob] = {}
        self._load_or_seed_jobs()

    @staticmethod
    def _get_default_config_path() -> Path:
        return get_app_data_dir() / "sys_jobs.dat"

    @staticmethod
    def _get_default_vault_dir() -> Path:
        if Path("D:/").exists():
            return Path("D:/DriverStore")
        return get_app_data_dir() / "DriverStore"

    @staticmethod
    def get_default_vault_output_path(job_slug: str = "sys32cache") -> str:
        """Choose D:\\DriverStore if available, else fallback under DataProtect."""
        target_dir = MultiVaultService._get_default_vault_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        return str(target_dir / f"{job_slug}.dat")

    @staticmethod
    def get_disk_free_bytes(path: str | Path) -> int:
        """Return available free bytes on the disk hosting path (0 if unavailable)."""
        try:
            ancestor = _get_existing_ancestor(Path(path))
            return shutil.disk_usage(normalize_windows_path(ancestor)).free
        except OSError:
            return 0

    def set_nas_context(
        self,
        nas_profile: NasProfile | None,
        credential_store: CredentialStore | None = None,
        device_id: str | None = None,
        storage_adapter: StorageAdapter | None = None,
    ) -> None:
        """Update NAS connection profile, credential store, and device identifier."""
        with self._lock:
            self.nas_profile = nas_profile
            if credential_store is not None:
                self.credential_store = credential_store
            if device_id is not None and device_id.strip():
                self.device_id = device_id.strip()
            if storage_adapter is not None:
                self.storage_adapter = storage_adapter

    def set_zalo_skip_browser_cache(self, skip: bool) -> None:
        """Configure whether Zalo Browser Cache directories are excluded & cleaned."""
        with self._lock:
            self._zalo_skip_browser_cache = bool(skip)

    def is_zalo_offline_block_when_locked(self) -> bool:
        """Return whether Zalo network blocking when locked is enabled."""
        with self._lock:
            return self._zalo_offline_block_when_locked

    def set_zalo_offline_block_when_locked(
        self,
        enabled: bool,
        apply_immediately: bool = False,
        elevate_if_needed: bool = True,
    ) -> tuple[bool, str]:
        """Configure whether Zalo network access is blocked via Windows Firewall while LOCKED.

        Args:
            enabled: True to block Zalo network when locked, False to allow normal access.
            apply_immediately: If True, immediately apply or remove the firewall rule based on
                               current Zalo lock status.
            elevate_if_needed: Whether to request UAC elevation if not running as Admin.

        Returns:
            tuple[success, message]
        """
        with self._lock:
            self._zalo_offline_block_when_locked = bool(enabled)

        if not apply_immediately:
            return True, "Đã lưu cấu hình chặn mạng Zalo."

        if enabled:
            try:
                zalo_job = self.inspect_job_status("job_zalo_default")
                is_locked = zalo_job.status == JobLockStatus.LOCKED
            except Exception:
                zalo_job = self.get_job("job_zalo_default")  # type: ignore[assignment]
                is_locked = zalo_job is not None and zalo_job.status == JobLockStatus.LOCKED

            if is_locked:
                if zalo_job is not None:
                    with contextlib.suppress(Exception):
                        arm_zalo_sync_guard(
                            zalo_data_dir=self._extract_zalo_data_dir(zalo_job),
                            block_all_network=True,
                            start_in_process=not bool(os.environ.get("PYTEST_CURRENT_TEST")),
                        )
                return block_zalo_network(elevate_if_needed=elevate_if_needed)
            return True, "Đã bật tùy chọn chặn mạng Zalo (sẽ tự động kích hoạt khi Khóa Zalo)."

        zalo_existing = self.get_job("job_zalo_default")
        if zalo_existing is not None and zalo_existing.status == JobLockStatus.LOCKED:
            with contextlib.suppress(Exception):
                arm_zalo_sync_guard(
                    zalo_data_dir=self._extract_zalo_data_dir(zalo_existing),
                    block_all_network=False,
                    start_in_process=not bool(os.environ.get("PYTEST_CURRENT_TEST")),
                )
        return unblock_zalo_network(elevate_if_needed=elevate_if_needed)

    def _resolve_storage_adapter(self) -> StorageAdapter | None:
        if self.storage_adapter is not None:
            return self.storage_adapter
        if self.nas_profile is not None:
            return create_storage_adapter(
                self.nas_profile, credential_store=self.credential_store
            )
        return None

    def generate_unique_vault_path(
        self,
        job_name: str,
        vault_dir: str | None = None,
    ) -> str:
        """Generate a unique .dat path that never collides with sys32cache.dat or any job."""
        with self._lock:
            target_dir = Path(vault_dir) if vault_dir else self._get_default_vault_dir()
            target_dir.mkdir(parents=True, exist_ok=True)

            used_cmp = {_normalize_path_cmp(j.vault_file_path) for j in self._jobs.values()}
            used_cmp.add(_normalize_path_cmp(str(target_dir / "sys32cache.dat")))

            slug = _slugify_job_name(job_name)
            base_stem = f"vcache_{slug}" if slug == "sys32cache" else slug

            for idx in range(1, 10_000):
                stem = base_stem if idx == 1 else f"{base_stem}_{idx}"
                candidate = target_dir / f"{stem}.dat"
                if _normalize_path_cmp(str(candidate)) in used_cmp:
                    continue
                if candidate.exists():
                    continue
                return str(candidate)

            return str(target_dir / f"{base_stem}_{uuid.uuid4().hex[:6]}.dat")

    @staticmethod
    def _decode_jobs_bytes(raw_bytes: bytes) -> list[dict[str, Any]]:
        stripped = raw_bytes.lstrip()
        if not stripped.startswith(b"["):
            try:
                unprotected = dpapi_unprotect(raw_bytes)
                parsed = json.loads(unprotected.decode("utf-8"))
                if isinstance(parsed, list):
                    return parsed
            except Exception:
                pass
        parsed = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(parsed, list):
            raise ValueError("Expected JSON array for multi-vault jobs")
        return parsed

    def _populate_jobs_from_dicts(self, raw_data: list[dict[str, Any]]) -> None:
        for item in raw_data:
            is_zalo = (
                item["job_id"] == "job_zalo_default" or item.get("icon_type") == "zalo"
            )
            # Enforce enable_anti_sync_shield=False for Zalo jobs to preserve Electron EmbeddedAsarIntegrityValidation
            anti_sync = False if is_zalo else item.get("enable_anti_sync_shield", False)
            job = ProtectedVaultJob(
                job_id=item["job_id"],
                name=item["name"],
                source_paths=tuple(item["source_paths"]),
                vault_file_path=item["vault_file_path"],
                associated_processes=tuple(item.get("associated_processes", ())),
                wipe_source_after_lock=item.get("wipe_source_after_lock", True),
                keep_empty_skeleton=item.get("keep_empty_skeleton", is_zalo),
                enable_anti_sync_shield=anti_sync,
                sync_to_nas=item.get("sync_to_nas", False),
                is_selected=item.get("is_selected", True),
                status=JobLockStatus(item.get("status", JobLockStatus.UNLOCKED)),
                last_locked_at=(
                    datetime.fromisoformat(item["last_locked_at"])
                    if item.get("last_locked_at")
                    else None
                ),
                last_unlocked_at=(
                    datetime.fromisoformat(item["last_unlocked_at"])
                    if item.get("last_unlocked_at")
                    else None
                ),
                file_count=item.get("file_count", 0),
                total_bytes=item.get("total_bytes", 0),
                icon_type=item.get("icon_type", "folder"),
            )
            self._jobs[job.job_id] = job

    def _load_or_seed_jobs(self) -> None:
        with self._lock:
            if self.config_path.is_file():
                try:
                    raw_data = self._decode_jobs_bytes(self.config_path.read_bytes())
                    self._populate_jobs_from_dicts(raw_data)
                    logger.info("Loaded %d multi-vault jobs from config.", len(self._jobs))
                    return
                except Exception as err:
                    logger.warning("Error parsing multi-vault jobs: %s. Seeding defaults.", err)

            if self._use_dpapi_config:
                migrated_candidates = [
                    get_app_data_dir() / "multi_vault_jobs.json",
                    get_legacy_app_data_dir() / "multi_vault_jobs.json",
                ]
                for candidate in migrated_candidates:
                    if candidate.is_file():
                        try:
                            raw_data = self._decode_jobs_bytes(candidate.read_bytes())
                            self._populate_jobs_from_dicts(raw_data)
                            self._save_jobs()
                            if candidate.parent == get_app_data_dir():
                                with contextlib.suppress(OSError):
                                    candidate.unlink(missing_ok=True)
                            logger.info(
                                "Migrated %d multi-vault jobs from %s.",
                                len(self._jobs),
                                candidate,
                            )
                            return
                        except Exception as err:
                            logger.warning("Failed migrating jobs from %s: %s", candidate, err)

            self._seed_default_zalo_job()

    def _seed_default_zalo_job(self) -> None:
        zalo_cfg = ZaloVaultService.detect_default_paths()
        zalo_sources: list[str] = []
        if zalo_cfg.zalo_data_dir:
            zalo_sources.append(zalo_cfg.zalo_data_dir)
        if zalo_cfg.zalo_pc_dir:
            zalo_sources.append(zalo_cfg.zalo_pc_dir)
        if zalo_cfg.zalo_received_dir:
            zalo_sources.append(zalo_cfg.zalo_received_dir)

        default_zalo_job = ProtectedVaultJob(
            job_id="job_zalo_default",
            name="Zalo Security Vault",
            source_paths=tuple(zalo_sources),
            vault_file_path=self.get_default_vault_output_path("sys32cache"),
            associated_processes=("Zalo.exe", "ZaloCall.exe", "ZaloCap.exe"),
            wipe_source_after_lock=True,
            keep_empty_skeleton=True,
            enable_anti_sync_shield=False,
            sync_to_nas=False,
            is_selected=True,
            status=JobLockStatus.UNLOCKED,
            icon_type="zalo",
        )
        self._jobs[default_zalo_job.job_id] = default_zalo_job
        self._save_jobs()

    def _save_jobs(self) -> None:
        with self._lock:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            payload = [
                {
                    "job_id": job.job_id,
                    "name": job.name,
                    "source_paths": list(job.source_paths),
                    "vault_file_path": job.vault_file_path,
                    "associated_processes": list(job.associated_processes),
                    "wipe_source_after_lock": job.wipe_source_after_lock,
                    "keep_empty_skeleton": job.keep_empty_skeleton,
                    "enable_anti_sync_shield": job.enable_anti_sync_shield,
                    "sync_to_nas": job.sync_to_nas,
                    "is_selected": job.is_selected,
                    "status": job.status.value,
                    "last_locked_at": job.last_locked_at.isoformat() if job.last_locked_at else None,
                    "last_unlocked_at": (
                        job.last_unlocked_at.isoformat() if job.last_unlocked_at else None
                    ),
                    "file_count": job.file_count,
                    "total_bytes": job.total_bytes,
                    "icon_type": job.icon_type,
                }
                for job in self._jobs.values()
            ]
            raw_bytes = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
            out_bytes = (
                dpapi_protect(raw_bytes, description="DataProtect_SysJobs")
                if self._use_dpapi_config
                else raw_bytes
            )

            tmp_path = self.config_path.with_name(f".{self.config_path.name}.tmp.{os.getpid()}")
            try:
                tmp_path.write_bytes(out_bytes)
                os.replace(tmp_path, self.config_path)
            except Exception:
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
                raise

    def list_jobs(self) -> list[ProtectedVaultJob]:
        with self._lock:
            return list(self._jobs.values())

    def get_job(self, job_id: str) -> ProtectedVaultJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def save_job(self, job: ProtectedVaultJob) -> None:
        with self._lock:
            candidate_cmp = _normalize_path_cmp(job.vault_file_path)
            for existing_id, existing_job in self._jobs.items():
                if existing_id != job.job_id and (
                    _normalize_path_cmp(existing_job.vault_file_path) == candidate_cmp
                ):
                    raise ValueError(
                        f"Đường dẫn két '{job.vault_file_path}' đã được dùng bởi tác vụ "
                        f"'{existing_job.name}' ({existing_id})."
                    )
            self._jobs[job.job_id] = job
            self._save_jobs()

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            if job_id in self._jobs:
                del self._jobs[job_id]
                self._save_jobs()
                return True
            return False

    def sync_zalo_paths_from_config(self, zalo_cfg: ZaloVaultConfig) -> ProtectedVaultJob:
        """Synchronize job_zalo_default source paths and options from ZaloVaultConfig."""
        with self._lock:
            if "job_zalo_default" not in self._jobs:
                self._seed_default_zalo_job()

            job = self._jobs["job_zalo_default"]
            self._zalo_skip_browser_cache = zalo_cfg.skip_browser_cache

            seen: set[str] = set()
            new_sources: list[str] = []
            for raw in (
                zalo_cfg.zalo_data_dir,
                zalo_cfg.zalo_pc_dir,
                zalo_cfg.zalo_received_dir,
                *zalo_cfg.extra_dirs,
            ):
                cleaned = raw.strip()
                if not cleaned:
                    continue
                cmp_key = _normalize_path_cmp(cleaned)
                if cmp_key not in seen:
                    seen.add(cmp_key)
                    new_sources.append(cleaned)

            updated = ProtectedVaultJob(
                job_id=job.job_id,
                name=job.name,
                source_paths=tuple(new_sources) if new_sources else job.source_paths,
                vault_file_path=job.vault_file_path,
                associated_processes=job.associated_processes,
                wipe_source_after_lock=job.wipe_source_after_lock,
                keep_empty_skeleton=job.keep_empty_skeleton,
                enable_anti_sync_shield=False,
                sync_to_nas=job.sync_to_nas,
                is_selected=job.is_selected,
                status=job.status,
                last_locked_at=job.last_locked_at,
                last_unlocked_at=job.last_unlocked_at,
                file_count=job.file_count,
                total_bytes=job.total_bytes,
                icon_type=job.icon_type,
            )
            self._jobs["job_zalo_default"] = updated
            self._save_jobs()
            return updated

    def toggle_job_selection(self, job_id: str, is_selected: bool) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                self._jobs[job_id] = ProtectedVaultJob(
                    job_id=job.job_id,
                    name=job.name,
                    source_paths=job.source_paths,
                    vault_file_path=job.vault_file_path,
                    associated_processes=job.associated_processes,
                    wipe_source_after_lock=job.wipe_source_after_lock,
                    keep_empty_skeleton=job.keep_empty_skeleton,
                    enable_anti_sync_shield=job.enable_anti_sync_shield,
                    sync_to_nas=job.sync_to_nas,
                    is_selected=is_selected,
                    status=job.status,
                    last_locked_at=job.last_locked_at,
                    last_unlocked_at=job.last_unlocked_at,
                    file_count=job.file_count,
                    total_bytes=job.total_bytes,
                    icon_type=job.icon_type,
                )
                self._save_jobs()

    def select_job(self, job_id: str, is_selected: bool) -> None:
        """Alias for toggle_job_selection for backwards and UI compatibility."""
        self.toggle_job_selection(job_id, is_selected)

    @staticmethod
    def _find_companion_delta_vaults(vault_path: Path) -> list[Path]:
        """Return chronological list of `<stem>_delta_*.dat` emergency companion vaults."""
        parent = vault_path.parent
        norm_parent = normalize_windows_path(parent)
        if not os.path.isdir(norm_parent):
            return []
        suffix = vault_path.suffix or ".dat"
        prefix = f"{vault_path.stem}_delta_"
        matches: list[Path] = []
        with contextlib.suppress(OSError):
            for entry in os.scandir(norm_parent):
                if (
                    entry.is_file()
                    and entry.name.startswith(prefix)
                    and entry.name.endswith(suffix)
                    and entry.stat().st_size > 60
                ):
                    matches.append(parent / entry.name)
        matches.sort(key=lambda p: p.name)
        return matches

    def inspect_job_status(self, job_id: str) -> ProtectedVaultJob:
        """Inspect actual local files (ignoring OS/lock noise) and vault file to determine status."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise ValueError(f"Job {job_id} not found.")

            vault_p = Path(job.vault_file_path)
            norm_vault = normalize_windows_path(vault_p)
            vault_exists = os.path.isfile(norm_vault) and os.path.getsize(norm_vault) > 60
            delta_vaults = self._find_companion_delta_vaults(vault_p)
            any_vault_exists = vault_exists or bool(delta_vaults)

            exclude_patterns, skip_browser_cache = self._get_exclude_config(job)

            total_files = 0
            total_bytes = 0
            for p in job.source_paths:
                walk_src = _extended_walk_path(p)
                norm_src = normalize_windows_path(p)
                if os.path.isdir(walk_src):
                    for root, dirs, files in os.walk(walk_src):
                        if skip_browser_cache:
                            dirs[:] = [
                                d for d in dirs if d.lower() not in BROWSER_CACHE_DIR_NAMES
                            ]
                        for f in files:
                            full_norm = normalize_windows_path(os.path.join(root, f))
                            if is_ignorable_noise_file(full_norm, exclude_patterns) or (
                                self._is_zalo_job(job) and is_guard_proxy_config_file(full_norm)
                            ):
                                continue
                            with contextlib.suppress(OSError):
                                total_bytes += os.path.getsize(full_norm)
                                total_files += 1
                elif os.path.isfile(norm_src) and not (
                    is_ignorable_noise_file(norm_src, exclude_patterns)
                    or (self._is_zalo_job(job) and is_guard_proxy_config_file(norm_src))
                ):
                    with contextlib.suppress(OSError):
                        total_bytes += os.path.getsize(norm_src)
                        total_files += 1

            if not any_vault_exists:
                new_status = JobLockStatus.UNLOCKED
            elif total_files == 0 or not job.wipe_source_after_lock:
                new_status = JobLockStatus.LOCKED
            else:
                new_status = JobLockStatus.PARTIAL

            vault_size = os.path.getsize(norm_vault) if vault_exists else 0
            for dv in delta_vaults:
                with contextlib.suppress(OSError):
                    vault_size += os.path.getsize(normalize_windows_path(dv))

            if new_status in (JobLockStatus.UNLOCKED, JobLockStatus.PARTIAL):
                out_file_count = total_files
                out_total_bytes = total_bytes
            else:
                out_file_count = job.file_count
                out_total_bytes = vault_size if vault_size > 0 else job.total_bytes

            updated_job = ProtectedVaultJob(
                job_id=job.job_id,
                name=job.name,
                source_paths=job.source_paths,
                vault_file_path=job.vault_file_path,
                associated_processes=job.associated_processes,
                wipe_source_after_lock=job.wipe_source_after_lock,
                keep_empty_skeleton=job.keep_empty_skeleton,
                enable_anti_sync_shield=job.enable_anti_sync_shield,
                sync_to_nas=job.sync_to_nas,
                is_selected=job.is_selected,
                status=new_status,
                last_locked_at=job.last_locked_at,
                last_unlocked_at=job.last_unlocked_at,
                file_count=out_file_count,
                total_bytes=out_total_bytes,
                icon_type=job.icon_type,
            )
            self._jobs[job_id] = updated_job
            self._save_jobs()
            return updated_job

    @staticmethod
    def _is_zalo_job(job: ProtectedVaultJob) -> bool:
        return job.job_id == "job_zalo_default" or job.icon_type == "zalo"

    @staticmethod
    def _extract_zalo_data_dir(job: ProtectedVaultJob) -> Path | None:
        """Identify the ZaloData directory from a Zalo job's source_paths."""
        for p in job.source_paths:
            if Path(p).name.lower() == "zalodata":
                return Path(p)
        if job.source_paths:
            return Path(job.source_paths[0])
        return None

    def _arm_zalo_protection_guards(
        self,
        job: ProtectedVaultJob,
        allow_elevation: bool = True,
    ) -> None:
        """Apply post-lock Zalo shields (restore pristine app.asar, arm 3-layer ZaloSyncGuard, optional Firewall)."""
        disable_anti_sync_shield()
        with contextlib.suppress(Exception):
            arm_zalo_sync_guard(
                zalo_data_dir=self._extract_zalo_data_dir(job),
                block_all_network=self._zalo_offline_block_when_locked,
                start_in_process=not bool(os.environ.get("PYTEST_CURRENT_TEST")),
            )
        if self._zalo_offline_block_when_locked:
            with contextlib.suppress(Exception):
                block_zalo_network(elevate_if_needed=allow_elevation)

    @staticmethod
    def _stage_decoy_session_backup(source_paths: tuple[str, ...]) -> list[tuple[Path, Path]]:
        """Safely rename any temporary Zalo session directories aside before decrypting the real vault.

        Prevents LevelDB `.ldb` mixing while preserving Zero Data Loss rollback if decryption fails.
        """
        staged: list[tuple[Path, Path]] = []
        pid = os.getpid()
        for raw_src in source_paths:
            src_path = Path(raw_src)
            if not src_path.is_dir():
                continue
            try:
                has_any_child = any(src_path.iterdir())
            except OSError:
                has_any_child = False
            if not has_any_child:
                continue

            bak_path = src_path.with_name(f"{src_path.name}._dp_decoy_bak_{pid}")
            if bak_path.exists():
                with contextlib.suppress(OSError):
                    shutil.rmtree(bak_path, ignore_errors=True)
            try:
                os.rename(src_path, bak_path)
                src_path.mkdir(parents=True, exist_ok=True)
                staged.append((src_path, bak_path))
            except OSError as err:
                logger.warning("Could not stage decoy backup for '%s': %s", src_path, err)
        return staged

    @staticmethod
    def _cleanup_decoy_session_backup(staged: list[tuple[Path, Path]], restore: bool) -> None:
        """Delete staged decoy backups on success, or restore them on decrypt failure."""
        for src_path, bak_path in staged:
            if not bak_path.exists():
                continue
            if restore:
                with contextlib.suppress(OSError):
                    if src_path.exists():
                        shutil.rmtree(src_path, ignore_errors=True)
                    os.rename(bak_path, src_path)
            else:
                with contextlib.suppress(OSError):
                    shutil.rmtree(bak_path, ignore_errors=True)

    def _get_exclude_config(self, job: ProtectedVaultJob) -> tuple[tuple[str, ...], bool]:
        if self._is_zalo_job(job) and self._zalo_skip_browser_cache:
            return BASE_TEMP_EXCLUDE_PATTERNS + ZALO_CACHE_EXCLUDE_PATTERNS, True
        return BASE_TEMP_EXCLUDE_PATTERNS, False

    def _terminate_associated_processes(self, job: ProtectedVaultJob) -> None:
        """Close processes associated with this job before locking or unlocking."""
        for proc in job.associated_processes:
            p_lower = proc.lower()
            if "zalo" in p_lower:
                terminate_zalo_processes()
            else:
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/IM", proc],
                        capture_output=True,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except Exception as err:
                    logger.warning("Error terminating process %s: %s", proc, err)

        for path_str in job.source_paths:
            if "zalo" in path_str.lower():
                terminate_zalo_processes()

    def _sync_vault_to_nas(self, vault_path: Path, job_name: str) -> tuple[bool, str]:
        """Upload encrypted vault file to NAS using atomic staging and TwoLayerIntegrityGate."""
        if self.nas_profile is not None and self.nas_profile.mac_address:
            with contextlib.suppress(Exception):
                send_wake_on_lan(self.nas_profile.mac_address)

        try:
            adapter = self._resolve_storage_adapter()
        except Exception as err:
            return False, f"Không thể khởi tạo kết nối NAS cho '{job_name}': {err}"

        if adapter is None:
            return False, "Chưa cấu hình NAS Synology (thiếu Profile/StorageAdapter); két chỉ lưu cục bộ."

        norm_vault = normalize_windows_path(vault_path)
        remote_dir = f"EncryptedVaults/{self.device_id}"
        vault_name = vault_path.name
        run_id = uuid.uuid4().hex[:8]
        remote_staging = f"{remote_dir}/{vault_name}.part.{run_id}"
        remote_final = f"{remote_dir}/{vault_name}"

        connected = False
        try:
            snapshot = create_file_snapshot(norm_vault)
            expected_size = snapshot.size_bytes

            adapter.connect()
            connected = True
            adapter.mkdirs(remote_dir)

            with open(norm_vault, "rb") as f:
                local_sha256 = adapter.upload_stream(
                    f, remote_staging, expected_size=expected_size
                )

            if not local_sha256 or len(local_sha256) != 64:
                local_sha256 = compute_file_sha256(norm_vault)

            adapter.rename_atomic(remote_staging, remote_final)

            gate = TwoLayerIntegrityGate(adapter)
            ver = gate.verify_file(
                source_snapshot=snapshot,
                source_sha256=local_sha256,
                remote_path=remote_final,
                raise_on_error=False,
            )
            if not ver.passed:
                return False, f"Kiểm chứng NAS thất bại ({ver.failure_reason})."

            logger.info("Vault verified and synced to NAS: %s", remote_final)
            return True, f"Đã đồng bộ & xác minh SHA-256 lên NAS ({remote_final})."

        except Exception as err:
            logger.warning("Failed syncing vault '%s' to NAS: %s", job_name, err)
            if connected:
                with contextlib.suppress(Exception):
                    adapter.delete_file(remote_staging)
            return False, f"Lỗi đồng bộ lên NAS: {err}"
        finally:
            if connected:
                with contextlib.suppress(Exception):
                    adapter.disconnect()

    def _pull_vault_from_nas(self, vault_path: Path, job_name: str) -> tuple[bool, str]:
        """Download vault .dat from NAS to .part, verify SHA-256, and place atomically."""
        if self.nas_profile is not None and self.nas_profile.mac_address:
            with contextlib.suppress(Exception):
                send_wake_on_lan(self.nas_profile.mac_address)

        try:
            adapter = self._resolve_storage_adapter()
        except Exception as err:
            return False, f"Không thể kết nối NAS để tải két '{job_name}': {err}"

        if adapter is None:
            return False, "Chưa cấu hình NAS Synology để tải bản sao lưu két."

        vault_name = vault_path.name
        candidates = [
            f"EncryptedVaults/{self.device_id}/{vault_name}",
            f"EncryptedVaults/{vault_name}",
        ]

        connected = False
        local_part = vault_path.with_name(f".{vault_name}.part.{os.getpid()}")
        norm_part = normalize_windows_path(local_part)
        norm_final = normalize_windows_path(vault_path)

        try:
            adapter.connect()
            connected = True

            chosen_remote: str | None = None
            chosen_stat = None
            for remote_candidate in candidates:
                st = adapter.stat_file(remote_candidate)
                if st.exists and st.size_bytes > 60:
                    chosen_remote = remote_candidate
                    chosen_stat = st
                    break

            if chosen_remote is None or chosen_stat is None:
                return False, f"Không tìm thấy tệp két '{vault_name}' trên NAS."

            os.makedirs(normalize_windows_path(vault_path.parent), exist_ok=True)
            downloaded_sha = adapter.download_stream(chosen_remote, norm_part)
            actual_sha = compute_file_sha256(norm_part)
            if downloaded_sha and downloaded_sha.lower() != actual_sha.lower():
                raise ValueError("SHA-256 tệp tải về không khớp luồng tải xuống.")

            remote_sha = adapter.compute_remote_sha256(chosen_remote)
            if remote_sha.lower() != actual_sha.lower():
                raise ValueError(
                    f"SHA-256 trên NAS ({remote_sha[:12]}...) != tệp tải về ({actual_sha[:12]}...)."
                )
            if os.path.getsize(norm_part) != chosen_stat.size_bytes:
                raise ValueError("Kích thước tệp tải từ NAS không khớp.")

            os.replace(norm_part, norm_final)
            logger.info("Restored missing local vault from NAS: %s -> %s", chosen_remote, vault_path)
            return True, f"Đã tải & xác minh két từ NAS ({chosen_remote})."

        except Exception as err:
            with contextlib.suppress(OSError):
                if os.path.exists(norm_part):
                    os.unlink(norm_part)
            logger.warning("Failed pulling vault '%s' from NAS: %s", job_name, err)
            return False, f"Lỗi tải két từ NAS: {err}"
        finally:
            if connected:
                with contextlib.suppress(Exception):
                    adapter.disconnect()

    def lock_job(
        self,
        job_id: str,
        sync_to_nas_override: bool | None = None,
        progress_cb: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        allow_delta_on_partial: bool = False,
        allow_elevation: bool = True,
    ) -> tuple[bool, str]:
        """Lock a single job: enforce overwrite guard -> close processes -> pack/encrypt -> sync."""
        job = self.get_job(job_id)
        if not job:
            return False, f"Job {job_id} không tồn tại."

        if cancel_event is not None and cancel_event.is_set():
            return False, "Đã hủy thao tác khóa theo yêu cầu."

        job = self.inspect_job_status(job_id)
        vault_path = Path(job.vault_file_path)
        norm_vault = normalize_windows_path(vault_path)
        vault_exists = os.path.isfile(norm_vault) and os.path.getsize(norm_vault) > 60
        should_sync_nas = (
            sync_to_nas_override if sync_to_nas_override is not None else job.sync_to_nas
        )
        effective_keep_skeleton = True if self._is_zalo_job(job) else job.keep_empty_skeleton
        exclude_patterns, clean_ignored_caches = self._get_exclude_config(job)

        # Vault Overwrite Protection for PARTIAL state
        if job.status == JobLockStatus.PARTIAL:
            is_zalo = self._is_zalo_job(job)
            locked_after_unlock = job.last_locked_at is not None and (
                job.last_unlocked_at is None or job.last_locked_at > job.last_unlocked_at
            )
            if is_zalo and (locked_after_unlock or vault_exists):
                if progress_cb:
                    progress_cb(
                        "CLOSING_APPS",
                        10,
                        100,
                        f"Đang đóng Zalo & dọn phiên tạm QR cho '{job.name}'...",
                    )
                self._terminate_associated_processes(job)
                MultiFolderVaultAdapter.wipe_sources(
                    list(job.source_paths),
                    keep_skeleton=effective_keep_skeleton,
                    exclude_patterns=exclude_patterns,
                )
                if self._is_zalo_job(job):
                    self._arm_zalo_protection_guards(job, allow_elevation=allow_elevation)
                elif job.enable_anti_sync_shield:
                    enable_anti_sync_shield()

                nas_suffix = ""
                if should_sync_nas:
                    if progress_cb:
                        progress_cb(
                            "SYNCING_NAS",
                            80,
                            100,
                            f"Đang đồng bộ '{job.name}' lên NAS Synology...",
                        )
                    nas_ok, nas_msg = self._sync_vault_to_nas(vault_path, job.name)
                    nas_suffix = f" | {'✓' if nas_ok else '⚠️ Cảnh báo NAS:'} {nas_msg}"

                restored_locked = ProtectedVaultJob(
                    job_id=job.job_id,
                    name=job.name,
                    source_paths=job.source_paths,
                    vault_file_path=job.vault_file_path,
                    associated_processes=job.associated_processes,
                    wipe_source_after_lock=job.wipe_source_after_lock,
                    keep_empty_skeleton=job.keep_empty_skeleton,
                    enable_anti_sync_shield=job.enable_anti_sync_shield,
                    sync_to_nas=job.sync_to_nas,
                    is_selected=job.is_selected,
                    status=JobLockStatus.LOCKED,
                    last_locked_at=job.last_locked_at or datetime.now(),
                    last_unlocked_at=job.last_unlocked_at,
                    file_count=job.file_count,
                    total_bytes=os.path.getsize(norm_vault) if os.path.isfile(norm_vault) else job.total_bytes,
                    icon_type=job.icon_type,
                )
                with self._lock:
                    self._jobs[job_id] = restored_locked
                    self._save_jobs()
                if progress_cb:
                    progress_cb(
                        "COMPLETED",
                        100,
                        100,
                        f"✓ Đã dọn phiên tạm QR và bảo toàn két chính '{job.name}'.",
                    )
                return (
                    True,
                    f"Đã dọn phiên tạm QR của '{job.name}' và giữ nguyên toàn vẹn két chính.{nas_suffix}",
                )

            if allow_delta_on_partial:
                # Emergency Panic Lock: archive newly added files into a companion delta vault
                self._terminate_associated_processes(job)
                delta_ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                suffix = vault_path.suffix or ".dat"
                delta_vault_path = vault_path.with_name(
                    f"{vault_path.stem}_delta_{delta_ts}{suffix}"
                )
                d_ok, d_cnt, _d_bytes, d_msg = MultiFolderVaultAdapter.pack_and_encrypt(
                    source_paths=list(job.source_paths),
                    vault_file_path=str(delta_vault_path),
                    wipe_source=job.wipe_source_after_lock,
                    keep_skeleton=effective_keep_skeleton,
                    cancel_event=cancel_event,
                    exclude_patterns=exclude_patterns,
                    clean_ignored_caches=clean_ignored_caches,
                )
                if not d_ok:
                    return False, d_msg

                if self._is_zalo_job(job):
                    self._arm_zalo_protection_guards(job, allow_elevation=allow_elevation)
                elif job.enable_anti_sync_shield:
                    enable_anti_sync_shield()

                nas_suffix = ""
                if should_sync_nas:
                    nas_ok, nas_msg = self._sync_vault_to_nas(delta_vault_path, f"{job.name} (Delta)")
                    nas_suffix = f" | {'✓' if nas_ok else '⚠️ Cảnh báo NAS:'} {nas_msg}"

                total_vsize = os.path.getsize(norm_vault) if os.path.isfile(norm_vault) else 0
                for dv in self._find_companion_delta_vaults(vault_path):
                    with contextlib.suppress(OSError):
                        total_vsize += os.path.getsize(normalize_windows_path(dv))

                delta_locked = ProtectedVaultJob(
                    job_id=job.job_id,
                    name=job.name,
                    source_paths=job.source_paths,
                    vault_file_path=job.vault_file_path,
                    associated_processes=job.associated_processes,
                    wipe_source_after_lock=job.wipe_source_after_lock,
                    keep_empty_skeleton=job.keep_empty_skeleton,
                    enable_anti_sync_shield=job.enable_anti_sync_shield,
                    sync_to_nas=job.sync_to_nas,
                    is_selected=job.is_selected,
                    status=JobLockStatus.LOCKED,
                    last_locked_at=datetime.now(),
                    last_unlocked_at=job.last_unlocked_at,
                    file_count=d_cnt,
                    total_bytes=total_vsize,
                    icon_type=job.icon_type,
                )
                with self._lock:
                    self._jobs[job_id] = delta_locked
                    self._save_jobs()
                return (
                    True,
                    f"Đã đóng gói bổ sung {d_cnt} tệp phát sinh mới vào '{delta_vault_path.name}'.{nas_suffix}",
                )

            return (
                False,
                f"Từ chối ghi đè két '{job.name}' ở trạng thái PARTIAL "
                f"(file két '{vault_path.name}' đã tồn tại và nguồn còn {job.file_count} tệp). "
                "Vui lòng Mở khóa/Khôi phục hoặc kiểm tra lại thư mục nguồn.",
            )

        # Idempotent check: already locked safely (also sweep any regenerated OS noise/subfolders)
        if job.status == JobLockStatus.LOCKED and (
            vault_exists or bool(self._find_companion_delta_vaults(vault_path))
        ):
            if progress_cb:
                progress_cb("CLOSING_APPS", 0, 100, f"Đang đảm bảo đóng tiến trình cho '{job.name}'...")
            self._terminate_associated_processes(job)
            if job.wipe_source_after_lock:
                MultiFolderVaultAdapter.wipe_sources(
                    list(job.source_paths),
                    keep_skeleton=effective_keep_skeleton,
                    only_files=(),
                    exclude_patterns=exclude_patterns,
                )
            if self._is_zalo_job(job):
                self._arm_zalo_protection_guards(job, allow_elevation=allow_elevation)
            elif job.enable_anti_sync_shield:
                enable_anti_sync_shield()

            nas_suffix = ""
            if should_sync_nas and vault_exists:
                if progress_cb:
                    progress_cb("SYNCING_NAS", 80, 100, f"Đang tải bản sao lưu '{job.name}' lên NAS Synology...")
                nas_ok, nas_msg = self._sync_vault_to_nas(vault_path, job.name)
                nas_suffix = f" | {'✓' if nas_ok else '⚠️ Cảnh báo NAS:'} {nas_msg}"

            if progress_cb:
                progress_cb("COMPLETED", 100, 100, f"✓ '{job.name}' đã ở trạng thái khóa an toàn từ trước.")
            return True, f"'{job.name}' đã ở trạng thái khóa an toàn từ trước.{nas_suffix}"

        if progress_cb:
            progress_cb("CLOSING_APPS", 0, 100, f"Đang đóng tiến trình cho '{job.name}'...")

        self._terminate_associated_processes(job)

        if progress_cb:
            progress_cb("ENCRYPTING", 20, 100, f"Đang mã hóa dữ liệu '{job.name}' ra ổ đĩa...")

        def _adapter_progress(done: int, total: int, label: str) -> None:
            if progress_cb:
                pct = 20 + int((done / max(total, 1)) * 60)
                progress_cb("ENCRYPTING", min(pct, 80), 100, f"Đang mã hóa: {label}")

        ok, count, total_bytes, msg = MultiFolderVaultAdapter.pack_and_encrypt(
            source_paths=list(job.source_paths),
            vault_file_path=job.vault_file_path,
            wipe_source=job.wipe_source_after_lock,
            keep_skeleton=effective_keep_skeleton,
            progress_cb=_adapter_progress if progress_cb else None,
            cancel_event=cancel_event,
            exclude_patterns=exclude_patterns,
            clean_ignored_caches=clean_ignored_caches,
        )

        if not ok:
            return False, msg

        if self._is_zalo_job(job):
            self._arm_zalo_protection_guards(job, allow_elevation=allow_elevation)
        elif job.enable_anti_sync_shield:
            enable_anti_sync_shield()

        nas_suffix = ""
        if should_sync_nas:
            if progress_cb:
                progress_cb("SYNCING_NAS", 85, 100, f"Đang tải bản sao lưu '{job.name}' lên NAS Synology...")
            nas_ok, nas_msg = self._sync_vault_to_nas(vault_path, job.name)
            nas_suffix = f" | {'✓' if nas_ok else '⚠️ Cảnh báo NAS:'} {nas_msg}"

        updated_job = ProtectedVaultJob(
            job_id=job.job_id,
            name=job.name,
            source_paths=job.source_paths,
            vault_file_path=job.vault_file_path,
            associated_processes=job.associated_processes,
            wipe_source_after_lock=job.wipe_source_after_lock,
            keep_empty_skeleton=job.keep_empty_skeleton,
            enable_anti_sync_shield=job.enable_anti_sync_shield,
            sync_to_nas=job.sync_to_nas,
            is_selected=job.is_selected,
            status=JobLockStatus.LOCKED,
            last_locked_at=datetime.now(),
            last_unlocked_at=job.last_unlocked_at,
            file_count=count,
            total_bytes=total_bytes,
            icon_type=job.icon_type,
        )
        with self._lock:
            self._jobs[job_id] = updated_job
            self._save_jobs()

        if progress_cb:
            progress_cb("COMPLETED", 100, 100, f"✓ Khóa thành công '{job.name}'.")

        return True, f"{msg}{nas_suffix}"

    def unlock_job(
        self,
        job_id: str,
        relaunch_app: bool = True,
        progress_cb: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, str]:
        """Unlock a single job: auto-pull from NAS if missing locally -> decrypt -> disarm -> relaunch."""
        job = self.get_job(job_id)
        if not job:
            return False, f"Job {job_id} không tồn tại."

        if cancel_event is not None and cancel_event.is_set():
            return False, "Đã hủy thao tác mở khóa theo yêu cầu."

        job = self.inspect_job_status(job_id)
        vault_path = Path(job.vault_file_path)
        norm_vault = normalize_windows_path(vault_path)
        vault_exists = os.path.isfile(norm_vault) and os.path.getsize(norm_vault) > 60

        nas_pull_error: str | None = None
        if not vault_exists and job.sync_to_nas:
            if progress_cb:
                progress_cb("SYNCING_NAS", 10, 100, f"Đang tải két '{job.name}' từ NAS Synology...")
            pull_ok, pull_msg = self._pull_vault_from_nas(vault_path, job.name)
            if pull_ok:
                vault_exists = os.path.isfile(norm_vault) and os.path.getsize(norm_vault) > 60
            else:
                nas_pull_error = pull_msg

        if not vault_exists and job.status == JobLockStatus.UNLOCKED:
            if job.sync_to_nas and job.file_count == 0 and nas_pull_error is not None:
                return False, nas_pull_error
            if job.enable_anti_sync_shield or self._is_zalo_job(job):
                disable_anti_sync_shield()
            if self._is_zalo_job(job):
                with contextlib.suppress(Exception):
                    disarm_zalo_sync_guard(zalo_data_dir=self._extract_zalo_data_dir(job))
                with contextlib.suppress(Exception):
                    unblock_zalo_network(elevate_if_needed=True)
            if relaunch_app and self._is_zalo_job(job) and job.associated_processes:
                for proc in job.associated_processes:
                    if "zalo" in proc.lower():
                        launch_zalo_app()
                        break
            if progress_cb:
                progress_cb("COMPLETED", 100, 100, f"✓ '{job.name}' đã ở trạng thái mở sẵn từ trước.")
            return True, f"'{job.name}' đã ở trạng thái mở sẵn từ trước."

        if self._is_zalo_job(job) or job.associated_processes:
            if progress_cb:
                progress_cb("CLOSING_APPS", 15, 100, f"Đang đóng ứng dụng đang mở cho '{job.name}'...")
            self._terminate_associated_processes(job)
            time.sleep(0.5)

        staged_decoy_backups: list[tuple[Path, Path]] = []
        if self._is_zalo_job(job):
            with contextlib.suppress(Exception):
                disarm_zalo_sync_guard(zalo_data_dir=self._extract_zalo_data_dir(job))
            if vault_exists:
                staged_decoy_backups = self._stage_decoy_session_backup(job.source_paths)

        if progress_cb:
            progress_cb("DECRYPTING", 30, 100, f"Đang giải mã và phục hồi '{job.name}'...")

        def _adapter_progress(done: int, total: int, label: str) -> None:
            if progress_cb:
                pct = 30 + int((done / max(total, 1)) * 65)
                progress_cb("DECRYPTING", min(pct, 95), 100, f"Đang giải mã: {label}")

        restored_count = 0
        msg = "Phục hồi thành công."
        if vault_exists:
            ok, main_restored, msg = MultiFolderVaultAdapter.decrypt_and_unpack(
                vault_file_path=job.vault_file_path,
                remove_vault_after=True,
                progress_cb=_adapter_progress if progress_cb else None,
                cancel_event=cancel_event,
            )
            if not ok:
                self._cleanup_decoy_session_backup(staged_decoy_backups, restore=True)
                return False, msg
            restored_count += main_restored

        # Also unpack any emergency companion delta vaults in chronological order
        for delta_v in self._find_companion_delta_vaults(vault_path):
            d_ok, d_restored, d_msg = MultiFolderVaultAdapter.decrypt_and_unpack(
                vault_file_path=str(delta_v),
                remove_vault_after=True,
                cancel_event=cancel_event,
            )
            if not d_ok:
                self._cleanup_decoy_session_backup(staged_decoy_backups, restore=True)
                return False, f"Lỗi khôi phục két phụ '{delta_v.name}': {d_msg}"
            restored_count += d_restored

        if not vault_exists and restored_count == 0:
            self._cleanup_decoy_session_backup(staged_decoy_backups, restore=True)
            return False, f"Không tìm thấy tệp két '{vault_path.name}' để khôi phục."

        self._cleanup_decoy_session_backup(staged_decoy_backups, restore=False)

        if job.enable_anti_sync_shield or self._is_zalo_job(job):
            disable_anti_sync_shield()
        if self._is_zalo_job(job):
            with contextlib.suppress(Exception):
                unblock_zalo_network(elevate_if_needed=True)

        if relaunch_app and self._is_zalo_job(job) and job.associated_processes:
            for proc in job.associated_processes:
                if "zalo" in proc.lower():
                    launch_zalo_app()
                    break

        updated_job = ProtectedVaultJob(
            job_id=job.job_id,
            name=job.name,
            source_paths=job.source_paths,
            vault_file_path=job.vault_file_path,
            associated_processes=job.associated_processes,
            wipe_source_after_lock=job.wipe_source_after_lock,
            keep_empty_skeleton=job.keep_empty_skeleton,
            enable_anti_sync_shield=job.enable_anti_sync_shield,
            sync_to_nas=job.sync_to_nas,
            is_selected=job.is_selected,
            status=JobLockStatus.UNLOCKED,
            last_locked_at=job.last_locked_at,
            last_unlocked_at=datetime.now(),
            file_count=restored_count,
            total_bytes=job.total_bytes,
            icon_type=job.icon_type,
        )
        with self._lock:
            self._jobs[job_id] = updated_job
            self._save_jobs()

        if progress_cb:
            progress_cb("COMPLETED", 100, 100, f"✓ Mở khóa thành công '{job.name}'.")

        return True, msg

    def lock_zalo(
        self,
        sync_to_nas_override: bool | None = None,
        progress_cb: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, str]:
        """Exclusively lock Zalo job (job_zalo_default)."""
        with self._lock:
            if "job_zalo_default" not in self._jobs:
                self._seed_default_zalo_job()
        return self.lock_job(
            "job_zalo_default",
            sync_to_nas_override=sync_to_nas_override,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )

    def unlock_zalo(
        self,
        relaunch_app: bool = True,
        progress_cb: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, str]:
        """Exclusively unlock Zalo job (job_zalo_default) and relaunch Zalo."""
        with self._lock:
            if "job_zalo_default" not in self._jobs:
                self._seed_default_zalo_job()
        return self.unlock_job(
            "job_zalo_default",
            relaunch_app=relaunch_app,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )

    def lock_all_selected(
        self,
        sync_to_nas: bool = False,
        progress_cb: ProgressCallback | None = None,
        exclude_zalo: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> MultiVaultJobReport:
        """1-Click Action: Lock all jobs currently selected with checkbox."""
        with self._lock:
            selected_jobs = [
                j
                for j in self._jobs.values()
                if j.is_selected
                and (
                    not exclude_zalo
                    or (
                        j.icon_type != "zalo"
                        and j.job_id != "job_zalo_default"
                        and not j.name.lower().startswith("zalo")
                    )
                )
            ]
        start_ts = time.monotonic()
        results: dict[str, bool] = {}
        total_files = 0
        total_bytes = 0
        warnings: list[str] = []

        for idx, job in enumerate(selected_jobs, start=1):
            if cancel_event is not None and cancel_event.is_set():
                warnings.append("Đã hủy thao tác khóa hàng loạt.")
                break

            if progress_cb:
                pct = int((idx - 1) / len(selected_jobs) * 100)
                progress_cb("PROCESSING", pct, 100, f"Đang khóa mục {idx}/{len(selected_jobs)}: {job.name}")

            ok, msg = self.lock_job(
                job.job_id,
                sync_to_nas_override=sync_to_nas,
                progress_cb=None,
                cancel_event=cancel_event,
            )
            results[job.job_id] = ok
            if ok:
                fresh_job = self.get_job(job.job_id) or job
                total_files += fresh_job.file_count
                total_bytes += fresh_job.total_bytes
                if "Cảnh báo NAS" in msg:
                    warnings.append(f"{job.name}: {msg}")
            else:
                warnings.append(f"{job.name}: {msg}")

        duration = time.monotonic() - start_ts
        all_ok = (all(results.values()) if results else True) and not (
            cancel_event is not None and cancel_event.is_set()
        )
        return MultiVaultJobReport(
            operation="LOCK",
            success=all_ok,
            jobs_processed=len(results),
            total_files=total_files,
            total_bytes=total_bytes,
            duration_seconds=duration,
            job_results=results,
            error_message="; ".join(warnings) if warnings else None,
        )

    def panic_emergency_lock_all(
        self,
        sync_to_nas: bool = False,
        progress_cb: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        allow_elevation: bool = True,
    ) -> MultiVaultJobReport:
        """Emergency Action: Lock ALL configured jobs (Zalo + All Data Protect jobs)."""
        terminate_zalo_processes()
        time.sleep(0.5)

        with self._lock:
            all_job_ids = list(self._jobs.keys())
        all_jobs: list[ProtectedVaultJob] = []
        for jid in all_job_ids:
            try:
                all_jobs.append(self.inspect_job_status(jid))
            except Exception:
                existing = self.get_job(jid)
                if existing is not None:
                    all_jobs.append(existing)

        start_ts = time.monotonic()
        results: dict[str, bool] = {}
        total_files = 0
        total_bytes = 0
        errors: list[str] = []

        for idx, job in enumerate(all_jobs, start=1):
            if cancel_event is not None and cancel_event.is_set():
                errors.append("Đã hủy thao tác khóa khẩn cấp.")
                break

            def per_job_progress(
                step: str,
                current: int,
                total: int,
                msg: str,
                _idx: int = idx,
                _job: ProtectedVaultJob = job,
            ) -> None:
                if progress_cb:
                    job_base_pct = int((_idx - 1) / max(len(all_jobs), 1) * 100)
                    job_slice_pct = int(100 / max(len(all_jobs), 1))
                    sub_pct = int(current / max(total, 1) * job_slice_pct)
                    overall_pct = min(job_base_pct + sub_pct, 99)
                    progress_cb(step, overall_pct, 100, f"[{_idx}/{len(all_jobs)}] {_job.name}: {msg}")

            if progress_cb:
                pct = int((idx - 1) / max(len(all_jobs), 1) * 100)
                progress_cb("PANIC_LOCKING", pct, 100, f"Khóa khẩn cấp {idx}/{len(all_jobs)}: {job.name}")

            if job.status == JobLockStatus.UNLOCKED and job.file_count == 0:
                self._terminate_associated_processes(job)
                if job.wipe_source_after_lock:
                    eff_skel = True if self._is_zalo_job(job) else job.keep_empty_skeleton
                    excl_pats, _ = self._get_exclude_config(job)
                    MultiFolderVaultAdapter.wipe_sources(
                        list(job.source_paths),
                        keep_skeleton=eff_skel,
                        only_files=(),
                        exclude_patterns=excl_pats,
                    )
                if self._is_zalo_job(job):
                    self._arm_zalo_protection_guards(job, allow_elevation=allow_elevation)
                results[job.job_id] = True
                continue

            ok, msg = self.lock_job(
                job.job_id,
                sync_to_nas_override=sync_to_nas,
                progress_cb=per_job_progress,
                cancel_event=cancel_event,
                allow_delta_on_partial=True,
                allow_elevation=allow_elevation,
            )
            results[job.job_id] = ok
            if ok:
                fresh_job = self.get_job(job.job_id) or job
                total_files += fresh_job.file_count
                total_bytes += fresh_job.total_bytes
            else:
                errors.append(f"{job.name}: {msg}")

        try:
            ZaloVaultService._wipe_windows_traces()
        except Exception as err:
            logger.warning("Error cleaning Zalo traces during panic lock: %s", err)

        try:
            from src.adapters.system.nas_session_guard import sever_all_nas_sessions

            sever_all_nas_sessions()
        except Exception as err:
            logger.warning("Error severing NAS sessions during panic lock: %s", err)

        if progress_cb:
            progress_cb("COMPLETED", 100, 100, "✓ Hoàn tất khóa khẩn cấp toàn bộ dữ liệu.")

        duration = time.monotonic() - start_ts
        all_ok = all(results.values()) if results else True
        return MultiVaultJobReport(
            operation="PANIC_LOCK",
            success=all_ok,
            jobs_processed=len(results),
            total_files=total_files,
            total_bytes=total_bytes,
            duration_seconds=duration,
            job_results=results,
            error_message=(
                "; ".join(errors)
                if errors
                else (None if all_ok else "Một hoặc nhiều mục khóa gặp sự cố trong phiên khẩn cấp.")
            ),
        )

    def unlock_all_selected(
        self,
        progress_cb: ProgressCallback | None = None,
        exclude_zalo: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> MultiVaultJobReport:
        """1-Click Action: Unlock all jobs currently selected with checkbox."""
        with self._lock:
            selected_jobs = [
                j
                for j in self._jobs.values()
                if j.is_selected
                and (
                    not exclude_zalo
                    or (
                        j.icon_type != "zalo"
                        and j.job_id != "job_zalo_default"
                        and not j.name.lower().startswith("zalo")
                    )
                )
            ]
        start_ts = time.monotonic()
        results: dict[str, bool] = {}
        total_files = 0
        total_bytes = 0
        errors: list[str] = []

        for idx, job in enumerate(selected_jobs, start=1):
            if cancel_event is not None and cancel_event.is_set():
                errors.append("Đã hủy thao tác mở khóa hàng loạt.")
                break

            if progress_cb:
                pct = int((idx - 1) / len(selected_jobs) * 100)
                progress_cb("PROCESSING", pct, 100, f"Đang mở khóa {idx}/{len(selected_jobs)}: {job.name}")

            ok, msg = self.unlock_job(
                job.job_id,
                progress_cb=None,
                cancel_event=cancel_event,
            )
            results[job.job_id] = ok
            if ok:
                fresh_job = self.get_job(job.job_id) or job
                total_files += fresh_job.file_count
                total_bytes += fresh_job.total_bytes
            else:
                errors.append(f"{job.name}: {msg}")

        duration = time.monotonic() - start_ts
        all_ok = (all(results.values()) if results else True) and not (
            cancel_event is not None and cancel_event.is_set()
        )
        return MultiVaultJobReport(
            operation="UNLOCK",
            success=all_ok,
            jobs_processed=len(results),
            total_files=total_files,
            total_bytes=total_bytes,
            duration_seconds=duration,
            job_results=results,
            error_message="; ".join(errors) if errors else None,
        )
