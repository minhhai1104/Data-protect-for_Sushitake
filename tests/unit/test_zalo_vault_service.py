"""Unit tests for ZaloVaultService (Happy Path, Incremental Skip, Trace Wipe, Restore)."""

import hashlib
import io
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO
from unittest.mock import MagicMock

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.domain.enums import ProtocolType
from src.domain.models import (
    ConnectionTestResult,
    FileLogEvent,
    ProgressEvent,
    RemoteFileStat,
    TailscaleStatus,
    VaultManifest,
    VaultManifestEntry,
    ZaloVaultConfig,
)
from src.domain.protocols import StorageAdapter
from src.services.zalo_vault_service import ZaloVaultService


class InMemoryVaultStorageAdapter(StorageAdapter):
    """Complete in-memory StorageAdapter implementation for deterministic Zalo Vault tests."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.upload_calls: list[str] = []
        self.connected = False

    @staticmethod
    def _norm(path: str) -> str:
        return "/" + path.replace("\\", "/").strip("/")

    def connect(self) -> None:
        self.connected = True

    def disconnect(self) -> None:
        self.connected = False

    def test_connection(self) -> ConnectionTestResult:
        return ConnectionTestResult(
            ok=True,
            protocol=ProtocolType.SMB,
            latency_ms=1.5,
            write_permission_ok=True,
            free_space_bytes=100 * 1024 * 1024 * 1024,
            message="OK",
        )

    def stat_file(self, remote_path: str) -> RemoteFileStat:
        norm = self._norm(remote_path)
        if norm in self.files:
            return RemoteFileStat(
                remote_path=norm,
                exists=True,
                size_bytes=len(self.files[norm]),
                mtime_epoch=1700000000.0,
            )
        return RemoteFileStat(remote_path=norm, exists=False)

    def list_dir(self, remote_dir: str) -> list[RemoteFileStat]:
        return []

    def mkdirs(self, remote_dir: str) -> None:
        pass

    def upload_stream(
        self,
        stream: BinaryIO,
        remote_staging_path: str,
        expected_size: int,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_sent=None,
    ) -> str:
        norm = self._norm(remote_staging_path)
        self.upload_calls.append(norm)
        hasher = hashlib.sha256()
        buf = bytearray()
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            buf.extend(chunk)
            if on_chunk_sent:
                on_chunk_sent(len(chunk))
        self.files[norm] = bytes(buf)
        return hasher.hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        src = self._norm(remote_staging_path)
        dst = self._norm(remote_final_path)
        self.files[dst] = self.files.pop(src)

    def compute_remote_sha256(
        self,
        remote_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_read=None,
    ) -> str:
        norm = self._norm(remote_path)
        data = self.files[norm]
        hasher = hashlib.sha256()
        for i in range(0, len(data), chunk_size):
            part = data[i : i + chunk_size]
            hasher.update(part)
            if on_chunk_read:
                on_chunk_read(len(part))
        return hasher.hexdigest()

    def download_stream(
        self,
        remote_path: str,
        local_staging_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_received=None,
    ) -> str:
        norm = self._norm(remote_path)
        data = self.files[norm]
        Path(local_staging_path).write_bytes(data)
        if on_chunk_received:
            on_chunk_received(len(data))
        return hashlib.sha256(data).hexdigest()

    def delete_file(self, remote_path: str) -> None:
        self.files.pop(self._norm(remote_path), None)


def _make_fake_process_ctl(running: list[str] | None = None, exe_path: str = r"C:\Zalo\Zalo.exe"):
    return SimpleNamespace(
        list_running_zalo_processes=MagicMock(return_value=running or []),
        find_zalo_executable=MagicMock(return_value=exe_path),
        terminate_zalo_processes=MagicMock(return_value=True),
        launch_zalo_app=MagicMock(return_value=True),
    )


def _make_connected_ts() -> TailscaleStatus:
    return TailscaleStatus(
        installed=True,
        backend_state="Running",
        is_connected=True,
        self_ip="100.64.0.10",
        message="Connected",
    )


def _populate_sample_zalo_tree(base: Path) -> tuple[ZaloVaultConfig, dict[Path, bytes]]:
    zdata = base / "AppDataRoaming" / "ZaloData"
    zpc = base / "AppDataLocal" / "ZaloPC"
    zrecv = base / "Documents" / "Zalo Received Files"
    zextra = base / "ExtraZalo"

    # Essential files that MUST be synced and restored accurately
    essential_files: dict[Path, bytes] = {
        zdata / "Database" / "ftsm_1001.db": b"SQLITE_DB_BINARY_PAYLOAD_001",
        zdata / "zsafe-storage.json": b'{"token":"secret-vault-token"}',
        zdata / "zsvm.bin": b"\x00\x01\x02ZSVM_KEY",
        zdata / "pin-vault-data" / "pin.dat": b"PIN_DATA_BYTES",
        zpc / "Local Storage" / "leveldb" / "000003.log": b"LEVELDB_ENTRIES",
        zpc / "media" / "avatar.png": b"\x89PNG_IMAGE_BYTES",
        zrecv / "HopDong_2026.pdf": b"%PDF-1.7 CONTRACT CONTENT",
        zextra / "custom_notes.txt": b"Sensitive note",
    }
    for fpath, payload in essential_files.items():
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_bytes(payload)

    # Browser cache + lock/temp files that MUST be ignored when skip_browser_cache=True
    cache_paths = [
        (zdata / "Cache" / "data_0", b"cache"),
        (zdata / "Code Cache" / "js" / "index", b"codecache"),
        (zpc / "GPUCache" / "f_000001", b"gpu"),
        (zpc / "logs" / "zalo.log", b"log"),
        (zdata / "lockfile", b"lock"),
        (zpc / "SingletonLock", b"slock"),
        (zdata / "tmp_download.tmp", b"tmp"),
        (zdata / "partial.part.123", b"part"),
    ]
    for cpath, cdata in cache_paths:
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_bytes(cdata)

    cfg = ZaloVaultConfig(
        vault_id="zalo_vault_default",
        nas_profile_id="prof_01",
        remote_vault_root="ZaloPrivacyVault/UnitTest",
        zalo_data_dir=str(zdata),
        zalo_pc_dir=str(zpc),
        zalo_received_dir=str(zrecv),
        extra_dirs=(str(zextra),),
        skip_browser_cache=True,
        wipe_windows_traces=True,
    )
    return cfg, essential_files


@pytest.mark.unit
def test_detect_default_paths_windows_env(tmp_path: Path, monkeypatch):
    """Test detect_default_paths resolves APPDATA, LOCALAPPDATA, USERPROFILE and ZaloPC fallback."""
    roaming = tmp_path / "Roaming"
    local = tmp_path / "Local"
    profile = tmp_path / "User"
    roaming.mkdir()
    (roaming / "ZaloPC").mkdir()

    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("USERPROFILE", str(profile))

    cfg = ZaloVaultService.detect_default_paths(nas_profile_id="nas_99")
    assert cfg.nas_profile_id == "nas_99"
    # Should pick Roaming\ZaloPC because Roaming\ZaloData doesn't exist yet
    assert cfg.zalo_data_dir == str(roaming / "ZaloPC")
    assert cfg.zalo_pc_dir == str(local / "ZaloPC")
    assert cfg.zalo_received_dir == str(profile / "Documents" / "Zalo Received Files")

    # Once Roaming\ZaloData exists, prefer ZaloData
    (roaming / "ZaloData").mkdir()
    cfg2 = ZaloVaultService.detect_default_paths()
    assert cfg2.zalo_data_dir == str(roaming / "ZaloData")


@pytest.mark.unit
def test_inspect_local_status(tmp_path: Path):
    """Verify inspect_local_status aggregates local file counts, sizes, and system monitors."""
    cfg, essential = _populate_sample_zalo_tree(tmp_path)
    proc_ctl = _make_fake_process_ctl(running=["Zalo.exe"])
    svc = ZaloVaultService(
        process_ctl=proc_ctl,
        tailscale_checker=_make_connected_ts,
    )

    status = svc.inspect_local_status(cfg)
    assert status.zalo_running is True
    assert status.zalo_exe_path == r"C:\Zalo\Zalo.exe"
    assert status.tailscale.is_connected is True
    assert status.local_file_count == len(essential)
    assert status.local_total_bytes > 0
    assert status.is_local_clean is False


@pytest.mark.unit
def test_happy_path_sync_verify_wipe_traces_and_restore(tmp_path: Path, monkeypatch):
    """End-to-end Sync -> Verify 2 Layers -> Clean Wipe + Traces -> 1-Click Restore matching SHA-256."""
    cfg, essential_files = _populate_sample_zalo_tree(tmp_path)

    # Setup isolated Windows %TEMP% and Recent trace directories
    fake_temp = tmp_path / "WinTemp"
    fake_roaming = tmp_path / "WinRoaming"
    fake_recent = fake_roaming / "Microsoft" / "Windows" / "Recent"
    fake_temp.mkdir()
    fake_recent.mkdir(parents=True)

    (fake_temp / "ZaloUpdate.tmp").write_bytes(b"trace1")
    (fake_temp / "keep_other_app.tmp").write_bytes(b"safe")
    (fake_recent / "HopDong_Zalo_Chat.lnk").write_bytes(b"trace2")
    (fake_recent / "WorkReport.lnk").write_bytes(b"safe")

    monkeypatch.setenv("TEMP", str(fake_temp))
    monkeypatch.setenv("APPDATA", str(fake_roaming))

    db = SqliteDatabase(tmp_path / "catalog.db")
    repo = SqliteCatalogRepository(db)
    repo.save_zalo_vault_config(cfg)

    storage = InMemoryVaultStorageAdapter()
    proc_ctl = _make_fake_process_ctl(running=["Zalo.exe"])
    progress_events: list[ProgressEvent] = []
    log_events: list[FileLogEvent] = []

    svc = ZaloVaultService(
        storage_adapter=storage,
        catalog_repo=repo,
        on_progress=progress_events.append,
        on_file_log=log_events.append,
        process_ctl=proc_ctl,
        tailscale_checker=_make_connected_ts,
    )

    # Compute expected pre-wipe SHA-256 hashes
    expected_hashes = {
        p: hashlib.sha256(data).hexdigest() for p, data in essential_files.items()
    }

    # --- Execute Sync & Wipe ---
    report = svc.sync_and_wipe(cfg, wipe_after_verify=True, close_zalo=True)

    assert report.success is True
    assert report.operation == "SYNC_AND_WIPE"
    assert report.files_synced == len(essential_files)
    assert report.files_skipped == 4  # 4 lock/temp files skipped; cache dirs pruned
    assert report.files_wiped == len(essential_files) + 8
    assert report.is_local_clean_after is True
    assert report.error_message is None

    # Verify DB last_verified_backup_at updated
    persisted = repo.get_zalo_vault_config(cfg.vault_id)
    assert persisted is not None
    assert persisted.last_verified_backup_at is not None

    # Verify root directories still exist cleanly but are completely empty
    for d in (cfg.zalo_data_dir, cfg.zalo_pc_dir, cfg.zalo_received_dir, *cfg.extra_dirs):
        assert Path(d).is_dir()
        assert list(Path(d).iterdir()) == []

    # Verify Windows Zalo traces wiped while non-Zalo files remained intact
    assert not (fake_temp / "ZaloUpdate.tmp").exists()
    assert (fake_temp / "keep_other_app.tmp").exists()
    assert not (fake_recent / "HopDong_Zalo_Chat.lnk").exists()
    assert (fake_recent / "WorkReport.lnk").exists()
    assert len(progress_events) > 0
    assert any(e.relative_path.endswith("zsafe-storage.json") for e in log_events)

    # --- Execute 1-Click Restore from NAS ---
    restore_report = svc.restore_from_nas(cfg, launch_after_restore=True)

    assert restore_report.success is True
    assert restore_report.operation == "RESTORE"
    assert restore_report.files_restored == len(essential_files)
    assert restore_report.is_local_clean_after is False
    proc_ctl.launch_zalo_app.assert_called_once()

    # Verify 100% SHA-256 & content equality of every restored essential file
    for orig_path, expected_hash in expected_hashes.items():
        assert orig_path.exists(), f"Missing restored file: {orig_path}"
        actual_hash = hashlib.sha256(orig_path.read_bytes()).hexdigest()
        assert actual_hash == expected_hash

    # Browser cache & lock files were not synced, so they remain clean
    assert not (Path(cfg.zalo_data_dir) / "Cache").exists()
    assert not (Path(cfg.zalo_data_dir) / "lockfile").exists()


@pytest.mark.unit
def test_incremental_sync_skips_unchanged_files(tmp_path: Path):
    """Second sync without wipe skips identical files via manifest + remote stat check."""
    cfg, essential = _populate_sample_zalo_tree(tmp_path)
    cfg = ZaloVaultConfig(
        vault_id=cfg.vault_id,
        nas_profile_id=cfg.nas_profile_id,
        remote_vault_root=cfg.remote_vault_root,
        zalo_data_dir=cfg.zalo_data_dir,
        zalo_pc_dir=cfg.zalo_pc_dir,
        zalo_received_dir=cfg.zalo_received_dir,
        extra_dirs=cfg.extra_dirs,
        skip_browser_cache=True,
        wipe_windows_traces=False,
    )

    storage = InMemoryVaultStorageAdapter()
    svc = ZaloVaultService(
        storage_adapter=storage,
        process_ctl=_make_fake_process_ctl(),
        tailscale_checker=_make_connected_ts,
    )

    # Run 1: Sync only (no wipe)
    r1 = svc.sync_and_wipe(cfg, wipe_after_verify=False, close_zalo=False)
    assert r1.success is True
    assert r1.files_synced == len(essential)
    assert r1.files_wiped == 0
    assert r1.is_local_clean_after is False

    storage.upload_calls.clear()

    # Add 1 brand-new file before Run 2
    new_file = Path(cfg.zalo_received_dir) / "brand_new.txt"
    new_file.write_bytes(b"NEW_ATTACHMENT_DATA")

    # Run 2: Incremental sync -> only 1 new file + 1 manifest uploaded!
    r2 = svc.sync_and_wipe(cfg, wipe_after_verify=False, close_zalo=False)
    assert r2.success is True
    assert r2.files_synced == 1
    assert r2.files_skipped == len(essential) + 4  # 8 unchanged + 4 ignored lock/tmp files
    assert len(storage.upload_calls) == 2
    assert any("brand_new.txt" in path for path in storage.upload_calls)
    assert any("vault_manifest.json" in path for path in storage.upload_calls)


@pytest.mark.unit
def test_restore_fails_cleanly_when_manifest_missing(tmp_path: Path):
    """Restore returns success=False cleanly if no vault_manifest.json exists on NAS."""
    cfg = ZaloVaultConfig(
        zalo_data_dir=str(tmp_path / "ZaloData"),
        remote_vault_root="ZaloPrivacyVault/Empty",
    )
    storage = InMemoryVaultStorageAdapter()
    svc = ZaloVaultService(
        storage_adapter=storage,
        process_ctl=_make_fake_process_ctl(),
        tailscale_checker=_make_connected_ts,
    )

    report = svc.restore_from_nas(cfg)
    assert report.success is False
    assert "manifest not found" in (report.error_message or "").lower()


@pytest.mark.unit
def test_sync_and_wipe_arms_shield_and_restore_disarms(tmp_path: Path, monkeypatch):
    """Test sync_and_wipe with wipe_after_verify=True arms the shield and restore disarms it."""
    cfg, essential = _populate_sample_zalo_tree(tmp_path)
    cfg = replace(cfg, anti_sync_shield_enabled=True)

    storage = InMemoryVaultStorageAdapter()
    proc_ctl = _make_fake_process_ctl()

    armed_status = []

    def fake_enable(force_kill_zalo=False, check_running=False):
        armed_status.append("ARMED")
        return True

    def fake_disable(force_kill_zalo=False, check_running=False):
        armed_status.append("DISARMED")
        return True

    monkeypatch.setattr("src.services.zalo_vault_service.enable_anti_sync_shield", fake_enable)
    monkeypatch.setattr("src.services.zalo_vault_service.disable_anti_sync_shield", fake_disable)

    svc = ZaloVaultService(
        storage_adapter=storage,
        process_ctl=proc_ctl,
        tailscale_checker=_make_connected_ts,
    )

    # 1. Sync & wipe
    rep_sync = svc.sync_and_wipe(cfg, wipe_after_verify=True, close_zalo=True)
    assert rep_sync.success is True
    assert "ARMED" in armed_status

    # 2. Restore
    rep_restore = svc.restore_from_nas(cfg, launch_after_restore=False)
    assert rep_restore.success is True
    assert "DISARMED" in armed_status


@pytest.mark.unit
def test_emergency_offline_wipe_with_encrypted_delta(tmp_path: Path, monkeypatch):
    """Test emergency offline wipe packs encrypted delta, and restore unpacks it."""
    cfg, essential = _populate_sample_zalo_tree(tmp_path)
    cfg = replace(cfg, encrypt_unpushed_delta=True, anti_sync_shield_enabled=True)

    delta_storage_dir = tmp_path / "delta_stash"
    delta_file = delta_storage_dir / "zalo_delta.enc"

    monkeypatch.setattr("src.adapters.security.delta_buffer.get_default_delta_path", lambda: delta_file)
    monkeypatch.setattr("src.services.zalo_vault_service.enable_anti_sync_shield", lambda **kw: True)
    monkeypatch.setattr("src.services.zalo_vault_service.disable_anti_sync_shield", lambda **kw: True)

    storage = InMemoryVaultStorageAdapter()
    proc_ctl = _make_fake_process_ctl()
    svc = ZaloVaultService(
        storage_adapter=storage,
        process_ctl=proc_ctl,
        tailscale_checker=_make_connected_ts,
    )

    # First do a regular sync so manifest exists on storage
    svc.sync_and_wipe(cfg, wipe_after_verify=False, close_zalo=False)

    # Emergency offline wipe
    rep_wipe = svc.emergency_offline_wipe(cfg, confirm_offline_wipe=True, save_encrypted_delta=True)
    assert rep_wipe.success is True
    assert rep_wipe.is_local_clean_after is True
    assert delta_file.exists()

    # Now restore from NAS -> should unpack encrypted delta
    rep_restore = svc.restore_from_nas(cfg, launch_after_restore=False)
    assert rep_restore.success is True
    assert not delta_file.exists()  # Removed after successful unpacking
    # Verify local files exist again
    data_file = Path(cfg.zalo_data_dir) / "Database" / "ftsm_1001.db"
    assert data_file.exists()
    assert data_file.read_bytes() == b"SQLITE_DB_BINARY_PAYLOAD_001"


@pytest.mark.unit
def test_restore_self_heals_stale_manifest_hash(tmp_path: Path):
    """Restore recovers and auto-heals when remote file has newer bytes than a stale manifest."""
    zalo_data = tmp_path / "ZaloData"
    zalo_data.mkdir(parents=True, exist_ok=True)

    cfg = ZaloVaultConfig(
        zalo_data_dir=str(zalo_data),
        remote_vault_root="ZaloPrivacyVault/TestStale",
    )
    storage = InMemoryVaultStorageAdapter()
    proc_ctl = _make_fake_process_ctl()
    svc = ZaloVaultService(
        storage_adapter=storage,
        process_ctl=proc_ctl,
        tailscale_checker=_make_connected_ts,
    )

    # 1. Put actual live file on NAS (e.g. uploaded during partial/interrupted backup)
    live_content = b"GENUINE_LIVE_NAS_CONTENT_AFTER_INTERRUPTED_SYNC"
    live_sha = hashlib.sha256(live_content).hexdigest()
    storage.upload_stream(
        stream=io.BytesIO(live_content),
        remote_staging_path="/ZaloPrivacyVault/TestStale/zalo_data/Local State",
        expected_size=len(live_content),
    )

    # 2. Manifest has a stale hash (from an earlier run before the partial backup)
    stale_sha = "0000000000000000000000000000000000000000000000000000000000000000"
    stale_manifest = VaultManifest(
        vault_id="test_stale_vault",
        created_at=datetime.now(UTC).isoformat(),
        buckets={"zalo_data": str(zalo_data)},
        entries=(
            VaultManifestEntry(
                bucket="zalo_data",
                relative_path="Local State",
                remote_path="/ZaloPrivacyVault/TestStale/zalo_data/Local State",
                size_bytes=len(live_content),
                sha256=stale_sha,
            ),
        ),
    )
    # Upload stale manifest to storage
    svc._upload_and_verify_manifest(
        manifest=stale_manifest,
        manifest_remote_path="/ZaloPrivacyVault/TestStale/vault_manifest.json",
        run_id="test_stale",
    )

    # 3. Restore from NAS: self-healing should detect stale manifest, verify remote NAS bits, and succeed
    report = svc.restore_from_nas(cfg, launch_after_restore=False)
    assert report.success is True
    assert report.files_restored == 1

    # Verify local file restored correctly with live content
    restored_file = zalo_data / "Local State"
    assert restored_file.exists()
    assert restored_file.read_bytes() == live_content

    # Verify the manifest on storage was healed with live sha
    healed_raw = storage.files[storage._norm("/ZaloPrivacyVault/TestStale/vault_manifest.json")]
    healed_dict = json.loads(healed_raw.decode("utf-8"))
    assert healed_dict["entries"][0]["sha256"] == live_sha


