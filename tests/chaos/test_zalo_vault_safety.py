"""Chaos & Data-Safety tests for ZaloVaultService Zero-Failure Barrier.

Strictly verifies all safety invariants:
1. NAS offline/unreachable -> Pre-flight fails fast, Zalo is NOT closed, ZERO PC files deleted.
2. NAS read-only -> Pre-flight rejects, ZERO PC files deleted.
3. Bit-rot / SHA-256 mismatch on NAS -> Zero-Failure Barrier aborts, ZERO PC files deleted,
   and remote vault_manifest.json is NOT overwritten.
4. Mid-transfer network drop -> Staging .part file cleaned, ZERO PC files deleted.
5. Manifest upload/verify failure -> ZERO PC files deleted.
6. Emergency offline wipe refuses execution unless confirm_offline_wipe=True.
"""

import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO
from unittest.mock import MagicMock

import pytest

from src.domain.enums import ProtocolType
from src.domain.exceptions import NasConnectionError
from src.domain.models import ConnectionTestResult, TailscaleStatus, ZaloVaultConfig
from src.services.zalo_vault_service import ZaloVaultService
from tests.unit.test_zalo_vault_service import InMemoryVaultStorageAdapter


def _setup_local_zalo_data(tmp_path: Path) -> tuple[ZaloVaultConfig, dict[Path, bytes]]:
    zdata = tmp_path / "ZaloData"
    zpc = tmp_path / "ZaloPC"
    zrecv = tmp_path / "Zalo Received Files"

    files = {
        zdata / "Database" / "ftsm_01.db": b"CRITICAL_DB_CONTENT_1234567890",
        zdata / "zsafe-storage.json": b'{"auth":"critical"}',
        zpc / "media" / "pic.jpg": b"PHOTO_BYTES_ABCDEF",
        zrecv / "TaiLieu.docx": b"DOCUMENT_PAYLOAD_XYZ",
    }
    for fpath, payload in files.items():
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_bytes(payload)

    cfg = ZaloVaultConfig(
        vault_id="zalo_chaos",
        nas_profile_id="prof_chaos",
        remote_vault_root="ZaloPrivacyVault/Chaos",
        zalo_data_dir=str(zdata),
        zalo_pc_dir=str(zpc),
        zalo_received_dir=str(zrecv),
        wipe_windows_traces=False,
    )
    return cfg, files


def _assert_pc_data_100_percent_intact(files: dict[Path, bytes]) -> None:
    for fpath, expected_bytes in files.items():
        assert fpath.exists(), f"SAFETY VIOLATION: PC file was deleted: {fpath}"
        actual_bytes = fpath.read_bytes()
        assert actual_bytes == expected_bytes, f"SAFETY VIOLATION: PC file altered: {fpath}"
        assert hashlib.sha256(actual_bytes).hexdigest() == hashlib.sha256(expected_bytes).hexdigest()


def _make_proc_ctl() -> SimpleNamespace:
    return SimpleNamespace(
        list_running_zalo_processes=MagicMock(return_value=["Zalo.exe"]),
        find_zalo_executable=MagicMock(return_value=r"C:\Zalo\Zalo.exe"),
        terminate_zalo_processes=MagicMock(return_value=True),
        launch_zalo_app=MagicMock(return_value=True),
    )


def _offline_ts() -> TailscaleStatus:
    return TailscaleStatus(installed=False, backend_state="NotInstalled", is_connected=False)


@pytest.mark.chaos
def test_chaos_nas_offline_does_not_close_zalo_or_wipe_pc(tmp_path: Path):
    """When NAS is unreachable, Pre-flight fails fast without closing Zalo or wiping PC."""
    cfg, files = _setup_local_zalo_data(tmp_path)
    proc_ctl = _make_proc_ctl()

    class OfflineAdapter(InMemoryVaultStorageAdapter):
        def connect(self) -> None:
            raise NasConnectionError("Connection refused: NAS sleeping or Tailscale down")

    svc = ZaloVaultService(
        storage_adapter=OfflineAdapter(),
        process_ctl=proc_ctl,
        tailscale_checker=_offline_ts,
    )

    report = svc.sync_and_wipe(cfg, wipe_after_verify=True, close_zalo=True)

    assert report.success is False
    assert report.files_wiped == 0
    assert report.is_local_clean_after is False
    assert "NAS connection failed" in (report.error_message or "")
    proc_ctl.terminate_zalo_processes.assert_not_called()
    _assert_pc_data_100_percent_intact(files)


@pytest.mark.chaos
def test_chaos_nas_read_only_aborts_before_wipe(tmp_path: Path):
    """When NAS share lacks write permission, Pre-flight aborts and PC remains untouched."""
    cfg, files = _setup_local_zalo_data(tmp_path)
    proc_ctl = _make_proc_ctl()

    class ReadOnlyAdapter(InMemoryVaultStorageAdapter):
        def test_connection(self) -> ConnectionTestResult:
            return ConnectionTestResult(
                ok=True,
                protocol=ProtocolType.SMB,
                latency_ms=2.0,
                write_permission_ok=False,
                message="Permission denied for write probe",
            )

    svc = ZaloVaultService(
        storage_adapter=ReadOnlyAdapter(),
        process_ctl=proc_ctl,
        tailscale_checker=_offline_ts,
    )

    report = svc.sync_and_wipe(cfg, wipe_after_verify=True, close_zalo=True)

    assert report.success is False
    assert report.files_wiped == 0
    proc_ctl.terminate_zalo_processes.assert_not_called()
    _assert_pc_data_100_percent_intact(files)


@pytest.mark.chaos
def test_chaos_sha256_bit_rot_blocks_wipe_and_manifest_update(tmp_path: Path):
    """Bit-rot on 1 file triggers Zero-Failure Barrier: aborts, preserves PC, skips manifest."""
    cfg, files = _setup_local_zalo_data(tmp_path)
    proc_ctl = _make_proc_ctl()

    class BitRotAdapter(InMemoryVaultStorageAdapter):
        def upload_stream(
            self,
            stream: BinaryIO,
            remote_staging_path: str,
            expected_size: int,
            chunk_size: int = 4 * 1024 * 1024,
            on_chunk_sent=None,
        ) -> str:
            source_sha = super().upload_stream(
                stream, remote_staging_path, expected_size, chunk_size, on_chunk_sent
            )
            # Corrupt 1 bit on media/pic.jpg after upload
            if "pic.jpg" in remote_staging_path:
                norm = self._norm(remote_staging_path)
                corrupted = bytearray(self.files[norm])
                corrupted[0] ^= 0x01
                self.files[norm] = bytes(corrupted)
            return source_sha

    adapter = BitRotAdapter()
    svc = ZaloVaultService(
        storage_adapter=adapter,
        process_ctl=proc_ctl,
        tailscale_checker=_offline_ts,
    )

    report = svc.sync_and_wipe(cfg, wipe_after_verify=True, close_zalo=True)

    assert report.success is False
    assert report.files_wiped == 0
    assert report.is_local_clean_after is False
    assert "Verification failed" in (report.error_message or "")
    # Manifest must NOT have been committed on NAS
    assert "/ZaloPrivacyVault/Chaos/vault_manifest.json" not in adapter.files
    _assert_pc_data_100_percent_intact(files)


@pytest.mark.chaos
def test_chaos_mid_transfer_network_drop_cleans_part_and_preserves_pc(tmp_path: Path):
    """Network drop mid-upload deletes partial .part file on NAS and preserves 100% of PC."""
    cfg, files = _setup_local_zalo_data(tmp_path)

    class MidDropAdapter(InMemoryVaultStorageAdapter):
        def upload_stream(
            self,
            stream: BinaryIO,
            remote_staging_path: str,
            expected_size: int,
            chunk_size: int = 4 * 1024 * 1024,
            on_chunk_sent=None,
        ) -> str:
            if "TaiLieu.docx" in remote_staging_path:
                self.files[self._norm(remote_staging_path)] = b"PARTIAL"
                raise NasConnectionError("Wi-Fi dropped mid-upload")
            return super().upload_stream(
                stream, remote_staging_path, expected_size, chunk_size, on_chunk_sent
            )

    adapter = MidDropAdapter()
    svc = ZaloVaultService(
        storage_adapter=adapter,
        process_ctl=_make_proc_ctl(),
        tailscale_checker=_offline_ts,
    )

    report = svc.sync_and_wipe(cfg, wipe_after_verify=True, close_zalo=True)

    assert report.success is False
    assert report.files_wiped == 0
    # No lingering .part files on NAS
    assert not any(".part." in p for p in adapter.files)
    assert "/ZaloPrivacyVault/Chaos/vault_manifest.json" not in adapter.files
    _assert_pc_data_100_percent_intact(files)


@pytest.mark.chaos
def test_chaos_manifest_verify_failure_blocks_wipe(tmp_path: Path):
    """Even after all data files pass, if manifest SHA-256 fails on NAS, PC is NOT wiped."""
    cfg, files = _setup_local_zalo_data(tmp_path)

    class CorruptManifestAdapter(InMemoryVaultStorageAdapter):
        def compute_remote_sha256(
            self,
            remote_path: str,
            chunk_size: int = 4 * 1024 * 1024,
            on_chunk_read=None,
        ) -> str:
            if remote_path.endswith("vault_manifest.json"):
                return "0" * 64
            return super().compute_remote_sha256(remote_path, chunk_size, on_chunk_read)

    svc = ZaloVaultService(
        storage_adapter=CorruptManifestAdapter(),
        process_ctl=_make_proc_ctl(),
        tailscale_checker=_offline_ts,
    )

    report = svc.sync_and_wipe(cfg, wipe_after_verify=True, close_zalo=True)

    assert report.success is False
    assert report.files_wiped == 0
    assert "Manifest verification failed" in (report.error_message or "")
    _assert_pc_data_100_percent_intact(files)


@pytest.mark.chaos
def test_chaos_emergency_offline_wipe_guard(tmp_path: Path):
    """Emergency offline wipe refuses unless confirm_offline_wipe=True, then wipes cleanly."""
    cfg, files = _setup_local_zalo_data(tmp_path)
    proc_ctl = _make_proc_ctl()

    svc = ZaloVaultService(
        storage_adapter=None,
        process_ctl=proc_ctl,
        tailscale_checker=_offline_ts,
    )

    # Without explicit confirmation -> MUST refuse and preserve PC
    refused = svc.emergency_offline_wipe(cfg, confirm_offline_wipe=False)
    assert refused.success is False
    assert refused.files_wiped == 0
    assert "confirm_offline_wipe=True" in (refused.error_message or "")
    proc_ctl.terminate_zalo_processes.assert_not_called()
    _assert_pc_data_100_percent_intact(files)

    # With explicit confirmation -> terminates Zalo and wipes PC cleanly
    confirmed = svc.emergency_offline_wipe(cfg, confirm_offline_wipe=True)
    assert confirmed.success is True
    assert confirmed.operation == "EMERGENCY_WIPE"
    assert confirmed.files_wiped == len(files)
    assert confirmed.is_local_clean_after is True
    proc_ctl.terminate_zalo_processes.assert_called_once()
    for d in (cfg.zalo_data_dir, cfg.zalo_pc_dir, cfg.zalo_received_dir):
        assert Path(d).is_dir()
        assert list(Path(d).iterdir()) == []
