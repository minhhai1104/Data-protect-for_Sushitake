"""Unified runtime application data path resolver and safe legacy migration.

Implements ADR-011:
- Consolidates all runtime data under %APPDATA%\\DataProtect (Windows) or
  ~/.config/DataProtect (non-Windows).
- Safely migrates legacy configuration and vault files from SynologyBackupApp
  and ZaloNASVault on first startup without overwriting existing files or
  touching hw_master.bin.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

APP_DIR_NAME = "DataProtect"
LEGACY_APP_DIR_NAME = "SynologyBackupApp"
LEGACY_ZALO_DIR_NAME = "ZaloNASVault"

_LEGACY_APP_FILES: tuple[str, ...] = (
    "backup_catalog.db",
    ".vault.enc",
    "multi_vault_jobs.json",
    "security_auth_config.json",
)

_PROTECTED_NO_OVERWRITE: frozenset[str] = frozenset({"hw_master.bin", "rk_seal.bin"})


def _get_roaming_base(create_config: bool = False) -> Path:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata and appdata.strip():
            return Path(appdata.strip())
        return Path.home() / "AppData" / "Roaming"
    base = Path.home() / ".config"
    if create_config:
        base.mkdir(parents=True, exist_ok=True)
    return base


def get_app_data_dir() -> Path:
    """Return unified DataProtect runtime directory and ensure it exists."""
    target = _get_roaming_base(create_config=True) / APP_DIR_NAME
    target.mkdir(parents=True, exist_ok=True)
    return target


def get_legacy_app_data_dir() -> Path:
    """Return legacy SynologyBackupApp directory without creating it."""
    return _get_roaming_base(create_config=False) / LEGACY_APP_DIR_NAME


def get_legacy_zalo_vault_dir() -> Path:
    """Return legacy ZaloNASVault directory without creating it."""
    if sys.platform == "win32":
        return _get_roaming_base(create_config=False) / LEGACY_ZALO_DIR_NAME
    appdata = os.environ.get("APPDATA")
    if appdata and appdata.strip():
        return Path(appdata.strip()) / LEGACY_ZALO_DIR_NAME
    return Path.home() / ".config" / LEGACY_ZALO_DIR_NAME


def _safe_copy_if_missing(src: Path, dst: Path) -> bool:
    """Copy src to dst atomically only when dst does not exist and src is safe."""
    if dst.name in _PROTECTED_NO_OVERWRITE:
        return False
    if not src.is_file():
        return False
    if dst.exists():
        return False
    try:
        if src.resolve() == dst.resolve():
            return False
    except OSError:
        pass

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst.with_name(f".{dst.name}.migrate.{os.getpid()}.tmp")
    try:
        shutil.copy2(src, tmp_dst)
        os.replace(tmp_dst, dst)
        logger.info("Migrated legacy file %s -> %s", src, dst)
        return True
    except OSError as err:
        logger.warning("Failed migrating %s -> %s: %s", src, dst, err)
        with contextlib.suppress(OSError):
            tmp_dst.unlink(missing_ok=True)
        return False


def migrate_legacy_appdata_once(
    target_dir: Path | None = None,
    legacy_dir: Path | None = None,
    legacy_zalo_dir: Path | None = None,
    force: bool = False,
) -> list[Path]:
    """Safely copy legacy runtime files into DataProtect if destination is missing.

    Originals in SynologyBackupApp and ZaloNASVault are preserved intact as backups.
    Never overwrites or removes existing destination files or hw_master.bin.
    Skips automatically during pytest runs unless explicit directories or force=True
    are provided.
    """
    if (
        os.environ.get("PYTEST_CURRENT_TEST")
        and target_dir is None
        and legacy_dir is None
        and legacy_zalo_dir is None
        and not force
    ):
        return []

    dst_root = Path(target_dir) if target_dir is not None else get_app_data_dir()
    dst_root.mkdir(parents=True, exist_ok=True)

    src_app_dir = Path(legacy_dir) if legacy_dir is not None else get_legacy_app_data_dir()
    src_zalo_dir = Path(legacy_zalo_dir) if legacy_zalo_dir is not None else get_legacy_zalo_vault_dir()

    migrated: list[Path] = []

    upgrade_markers: dict[str, str] = {
        "multi_vault_jobs.json": "sys_jobs.dat",
        "security_auth_config.json": "sys_state.dat",
    }

    if src_app_dir.is_dir():
        for filename in _LEGACY_APP_FILES:
            if filename in _PROTECTED_NO_OVERWRITE:
                continue
            dst_file = dst_root / filename
            upgraded_name = upgrade_markers.get(filename)
            if upgraded_name and (dst_root / upgraded_name).exists():
                continue
            src_file = src_app_dir / filename
            if _safe_copy_if_missing(src_file, dst_file):
                migrated.append(dst_file)
                if filename == "backup_catalog.db":
                    for suffix in ("-wal", "-shm"):
                        sidecar_src = src_app_dir / f"{filename}{suffix}"
                        sidecar_dst = dst_root / f"{filename}{suffix}"
                        if _safe_copy_if_missing(sidecar_src, sidecar_dst):
                            migrated.append(sidecar_dst)

    if src_zalo_dir.is_dir():
        delta_src = src_zalo_dir / "delta_vault.enc"
        delta_dst = dst_root / "delta_vault.enc"
        if _safe_copy_if_missing(delta_src, delta_dst):
            migrated.append(delta_dst)

    return migrated
