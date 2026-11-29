"""Anti-Sync Inspection Shield Adapter for Zalo PC.

This module provides low-level neutralization of Zalo PC's automatic mobile-to-PC
chat synchronization mechanisms when the Synology NAS Privacy Vault is in
STEALTH_DISCONNECTED mode.

By neutralizing Sync V2, Transfer When Login (Sync V1), AFMC (Auto-Fetch Message Cloud),
and background offline sync queues in runtime Electron app.asar resources, the user
can safely perform a decoy QR login under inspection without any historical chat,
media, or Cloud messages syncing down to the PC.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from ...domain.enums import AntiSyncShieldStatus
from .process_ctl import (
    _version_sort_key,
    find_zalo_executable,
    is_zalo_running,
    terminate_zalo_processes,
)

logger = logging.getLogger(__name__)

# Legacy v2.0 broken signature (caused JS SyntaxError before b.b.MISSING_CONVERSATIONS)
_LEGACY_BROKEN_SIG = b"isMissingConversations:e=>false/*_________________*/"

# Exact length-preserving byte replacement signatures (1:1 byte substitutions, 100% valid JS AST)
SHIELD_SIGNATURES: tuple[tuple[bytes, bytes], ...] = (
    # 1. Neutralize Transfer When Login (Sync V1) control event from phone
    (b'"transfer_after_login"', b'"disabled_after_login"'),
    # 2. Neutralize Sync V2 mobile request sync HTTP endpoint
    (b"/api/transfer-sync-v2/request-sync", b"/api/transfer-sync-v2/req-disabled"),
    # 3. Neutralize backup message info pull API
    (b"/api/message/get_backupmsginfo", b"/api/message/dis_backupmsginfo"),
    # 4. Neutralize Sync V2 state machine missing conversations check (valid JS strict equality)
    (
        b"isMissingConversations:e=>e.messageReadinessState===",
        b'isMissingConversations:e=>"_VAULT_BLOCK_SYNC_00_"===',
    ),
    # 5. Hide all "Sync messages from phone" UI entry points in initial state
    (
        b"isDisplayedEntryPoints:!0,syncStatus:",
        b"isDisplayedEntryPoints:!1,syncStatus:",
    ),
    # 6. Force TransferMessagesManager.isTransferredMessages() -> true to suppress all sync footers/modals/ecards
    (
        b"isTransferredMessages(){return Boolean(this.transferMessagesData&&null!=this.transferMessagesData.lastTransferSuccessTime)}",
        b"isTransferredMessages(){return Boolean(!0||this.transferMessagesData&&this.transferMessagesData.lastTransferSuccessTime  )}",
    ),
    # 7. Force TransferMessagesManager.isRegisteredOnThisDevice() -> true to turn off entry points on app ready
    (
        b"isRegisteredOnThisDevice(){return this._isRegisteredOnThisDevice}",
        b"isRegisteredOnThisDevice(){return!0||!this._isRegisteredOnThisDe}",
    ),
    # 8. Block BannerSyncController from showing the "Sync messages" suggestion banner after QR login
    (
        b"canShowSyncSuggestion(e){return!!this.syncConfigService.isFeatureEnabled()&&",
        b"canShowSyncSuggestion(e){return!1&&this.syncConfigService.isFeatureEnabled&&",
    ),
    # 9. Disable SyncController V2 feature flags across all sync sources (AUTO_SYNC, MANUAL, SETTING, etc.)
    (
        b"isFeatureEnabled(){return this.syncConfigService.isFeatureEnabled()}isFeatureEnabledBySyncSource(e){return this.syncConfigService.isFeatureEnabledBySyncSource(e)}",
        b"isFeatureEnabled(){return!1&&this.syncConfigService.isFeatureEnable}isFeatureEnabledBySyncSource(e){return!1&&this.syncConfigService.isFeatureEnabledBySyncSource}",
    ),
    # 10. Disable SyncMessageController V1 feature flag (also hides Sync & Backup tab in Settings)
    (
        b'isEnable(){const e=this.config.get("cross_setting.offFeature"),t=this.config.get("cross_setting.enable");return!e&&t}',
        b'isEnable(){const e=this.config.get("cross_setting.offFeature"),t=this.config.get("cross_setting.enable");return!1&&t}',
    ),
)


def find_zalo_asar_path() -> Path | None:
    """Locate the Zalo Electron app.asar package on the Windows system.

    Returns:
        Path to app.asar if found, or None.
    """
    # 1. Try finding via installed Zalo executable path
    exe_path = find_zalo_executable()
    if exe_path:
        candidate = Path(exe_path).parent / "resources" / "app.asar"
        if candidate.is_file():
            return candidate

    # 2. Check standard Windows LocalAppData installation paths (newest version first)
    local_app_data = os.getenv("LOCALAPPDATA", "")
    if local_app_data:
        zalo_base = Path(local_app_data) / "Programs" / "Zalo"
        if zalo_base.is_dir():
            candidates: list[Path] = []
            for child in zalo_base.iterdir():
                if child.is_dir() and child.name.startswith("Zalo-"):
                    asar_file = child / "resources" / "app.asar"
                    if asar_file.is_file():
                        candidates.append(asar_file)
            if candidates:
                candidates.sort(
                    key=lambda p: _version_sort_key(p.parent.parent / "Zalo.exe"),
                    reverse=True,
                )
                return candidates[0]

    return None


def get_shield_status(asar_path: Path | None = None) -> AntiSyncShieldStatus:
    """Query current status of the Anti-Sync Inspection Shield.

    Args:
        asar_path: Optional explicit path to app.asar.

    Returns:
        AntiSyncShieldStatus enum (ENABLED, DISABLED, or UNAVAILABLE).
    """
    path = asar_path or find_zalo_asar_path()
    if not path or not path.is_file():
        return AntiSyncShieldStatus.UNAVAILABLE

    backup_path = path.with_name("app.asar.vault_orig")
    if not backup_path.is_file():
        return AntiSyncShieldStatus.DISABLED

    try:
        found_valid_patch = False
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024 * 30)
                if not chunk:
                    break
                if _LEGACY_BROKEN_SIG in chunk:
                    # Force re-patch from pristine backup to fix legacy JS SyntaxError
                    return AntiSyncShieldStatus.DISABLED
                if (
                    b'"disabled_after_login"' in chunk
                    or b"/api/transfer-sync-v2/req-disabled" in chunk
                    or b'isMissingConversations:e=>"_VAULT_BLOCK_SYNC_00_"===' in chunk
                ):
                    found_valid_patch = True
        if found_valid_patch:
            return AntiSyncShieldStatus.ENABLED
    except OSError as err:
        logger.warning("Error reading app.asar for shield status: %s", err)

    return AntiSyncShieldStatus.DISABLED


def enable_anti_sync_shield(
    asar_path: Path | None = None,
    force_kill_zalo: bool = True,
    check_running: bool = True,
) -> bool:
    """Activate the Anti-Sync Inspection Shield by patching app.asar in-place.

    Args:
        asar_path: Optional explicit path to app.asar.
        force_kill_zalo: If True, terminates running Zalo processes first.
        check_running: Whether to check and enforce Zalo process state.

    Returns:
        True if shield was successfully enabled or already enabled.
    """
    path = asar_path or find_zalo_asar_path()
    if not path or not path.is_file():
        logger.error("Cannot enable Anti-Sync Shield: app.asar not found")
        return False

    if check_running and is_zalo_running():
        if force_kill_zalo:
            logger.info("Terminating Zalo processes before enabling shield")
            terminate_zalo_processes(timeout_sec=5.0)
        else:
            logger.error("Cannot enable shield while Zalo is running")
            return False

    current_status = get_shield_status(path)
    if current_status == AntiSyncShieldStatus.ENABLED:
        logger.info("Anti-Sync Shield is already enabled")
        return True

    backup_path = path.with_name("app.asar.vault_orig")

    # Step 1: Ensure safe pristine backup exists
    if not backup_path.is_file():
        logger.info("Creating pristine backup: %s -> %s", path.name, backup_path.name)
        shutil.copy2(path, backup_path)

    # Step 2: Read binary content from pristine backup or current file
    source_to_patch = backup_path if backup_path.is_file() else path
    with open(source_to_patch, "rb") as f:
        content = bytearray(f.read())

    # Step 3: Apply exact length-preserving byte substitutions
    replaced_count = 0
    for target, replacement in SHIELD_SIGNATURES:
        assert len(target) == len(replacement), "Replacement must be exact length"
        cnt = content.count(target)
        if cnt > 0:
            content = bytearray(bytes(content).replace(target, replacement))
            replaced_count += cnt
            logger.debug("Shield patched %d occurrences of %s", cnt, target[:30])

    if replaced_count == 0:
        logger.warning("Shield signatures not found in %s; file may already be patched", path)
        return False

    # Step 4: Atomically write patched asar
    temp_path = path.with_suffix(".asar.tmp")
    try:
        with open(temp_path, "wb") as f:
            f.write(content)
        shutil.move(temp_path, path)
        logger.info("Anti-Sync Inspection Shield successfully ENABLED (%d patches applied)", replaced_count)
        return True
    except OSError as err:
        logger.error("Failed to write shielded app.asar: %s", err)
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        return False


def disable_anti_sync_shield(
    asar_path: Path | None = None,
    force_kill_zalo: bool = True,
    check_running: bool = True,
) -> bool:
    """Restore pristine app.asar from backup, disabling the Anti-Sync Shield.

    Args:
        asar_path: Optional explicit path to app.asar.
        force_kill_zalo: If True, terminates running Zalo processes first.
        check_running: Whether to check and enforce Zalo process state.

    Returns:
        True if pristine version was restored or shield was already disabled.
    """
    path = asar_path or find_zalo_asar_path()
    if not path:
        return False

    backup_path = path.with_name("app.asar.vault_orig")
    if not backup_path.is_file():
        logger.debug("No app.asar.vault_orig found; shield is already inactive")
        return True

    if check_running and is_zalo_running():
        if force_kill_zalo:
            logger.info("Terminating Zalo processes before disabling shield")
            terminate_zalo_processes(timeout_sec=5.0)
        else:
            logger.error("Cannot disable shield while Zalo is running")
            return False

    try:
        temp_path = path.with_suffix(".asar.restore_tmp")
        shutil.copy2(backup_path, temp_path)
        shutil.move(temp_path, path)
        logger.info("Anti-Sync Inspection Shield successfully DISABLED (pristine runtime restored)")
        return True
    except OSError as err:
        logger.error("Failed to restore pristine app.asar: %s", err)
        return False


def clean_decoy_session(
    zalo_data_dir: Path | None = None,
    zalo_pc_dir: Path | None = None,
    received_dir: Path | None = None,
) -> int:
    """Clean up any temporary decoy login files generated during an inspection.

    Args:
        zalo_data_dir: Optional %APPDATA%\\ZaloData directory.
        zalo_pc_dir: Optional %LOCALAPPDATA%\\ZaloPC directory.
        received_dir: Optional Zalo Received Files directory.

    Returns:
        Number of items deleted.
    """
    deleted_count = 0
    dirs_to_clean: list[Path] = []
    if zalo_data_dir is not None:
        dirs_to_clean.append(zalo_data_dir)
    if zalo_pc_dir is not None:
        dirs_to_clean.append(zalo_pc_dir)
    if received_dir is not None:
        dirs_to_clean.append(received_dir)

    for base_dir in dirs_to_clean:
        if not base_dir.is_dir():
            continue
        for child in base_dir.iterdir():
            try:
                if child.is_file() or child.is_symlink():
                    child.unlink()
                    deleted_count += 1
                elif child.is_dir():
                    shutil.rmtree(child)
                    deleted_count += 1
            except OSError as err:
                logger.warning("Error cleaning decoy item %s: %s", child, err)

    logger.info("Cleaned %d decoy session items from PC", deleted_count)
    return deleted_count
