"""P0 Chaos test suite for MultiVaultService Selective Synology NAS Sync & Auto-Pull.

Verifies:
1. Full NAS Sync lifecycle via set_nas_context + StorageAdapter:
   mkdirs(EncryptedVaults/{device_id}) -> .part.{run_id} upload -> rename_atomic
   -> TwoLayerIntegrityGate -> disconnect.
2. Mid-transfer network drop (ConnectionError in upload_stream):
   cleans .part staging on NAS, preserves any prior NAS vault, surfaces error safely,
   keeps local vault & data 100% recoverable.
3. Bit-rot / Checksum mismatch on NAS (TwoLayerIntegrityGate failure):
   flags verification failure, preserves local encrypted vault and unlocks source cleanly.
4. Auto-pull from NAS on unlock_job when local .dat vault is missing, plus corrupted
   download rejection (cleans local .part, preserves NAS vault).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, BinaryIO
from unittest.mock import patch

import pytest

from src.adapters.security.keyring_store import KeyringCredentialStore
from src.domain.enums import JobLockStatus, ProtocolType
from src.domain.models import (
    ConnectionTestResult,
    NasProfile,
    ProtectedVaultJob,
    RemoteFileStat,
)
from src.domain.protocols import StorageAdapter
from src.services.multi_vault_service import MultiVaultService


class _ChaosNasAdapter(StorageAdapter):
    """Stateful in-memory NAS StorageAdapter with configurable chaos faults."""

    def __init__(
        self,
        *,
        drop_during_upload: bool = False,
        corrupt_on_upload: bool = False,
        corrupt_on_download: bool = False,
    ) -> None:
        self.files: dict[str, bytes] = {}
        self.dirs: set[str] = set()
        self.calls: list[str] = []
        self.connected = False
        self.drop_during_upload = drop_during_upload
        self.corrupt_on_upload = corrupt_on_upload
        self.corrupt_on_download = corrupt_on_download

    def connect(self) -> None:
        self.connected = True
        self.calls.append("connect")

    def disconnect(self) -> None:
        self.connected = False
        self.calls.append("disconnect")

    def test_connection(self) -> ConnectionTestResult:
        return ConnectionTestResult(
            ok=True,
            protocol=ProtocolType.SMB,
            latency_ms=2.1,
            write_permission_ok=True,
            free_space_bytes=1024**4,
            message="OK",
        )

    def stat_file(self, remote_path: str) -> RemoteFileStat:
        self.calls.append(f"stat:{remote_path}")
        if remote_path in self.files:
            return RemoteFileStat(
                remote_path=remote_path,
                exists=True,
                size_bytes=len(self.files[remote_path]),
            )
        return RemoteFileStat(remote_path=remote_path, exists=False)

    def list_dir(self, remote_dir: str) -> list[RemoteFileStat]:
        return []

    def mkdirs(self, remote_dir: str) -> None:
        self.dirs.add(remote_dir)
        self.calls.append(f"mkdirs:{remote_dir}")

    def upload_stream(
        self,
        stream: BinaryIO,
        remote_staging_path: str,
        expected_size: int,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_sent: Any = None,
    ) -> str:
        self.calls.append(f"upload:{remote_staging_path}")
        raw = stream.read()
        source_sha = hashlib.sha256(raw).hexdigest()

        if self.drop_during_upload:
            half = max(1, len(raw) // 2)
            self.files[remote_staging_path] = raw[:half]
            raise ConnectionError("Simulated TCP connection reset during NAS upload")

        stored = bytearray(raw)
        if self.corrupt_on_upload and len(stored) > 0:
            stored[-1] ^= 0xFF
        self.files[remote_staging_path] = bytes(stored)
        if on_chunk_sent:
            on_chunk_sent(len(raw))
        return source_sha

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        self.calls.append(f"rename:{remote_staging_path}->{remote_final_path}")
        self.files[remote_final_path] = self.files.pop(remote_staging_path)

    def compute_remote_sha256(
        self,
        remote_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_read: Any = None,
    ) -> str:
        self.calls.append(f"sha256:{remote_path}")
        data = self.files[remote_path]
        if on_chunk_read:
            on_chunk_read(len(data))
        return hashlib.sha256(data).hexdigest()

    def download_stream(
        self,
        remote_path: str,
        local_staging_path: str,
        chunk_size: int = 4 * 1024 * 1024,
        on_chunk_received: Any = None,
    ) -> str:
        self.calls.append(f"download:{remote_path}")
        data = bytearray(self.files[remote_path])
        expected_sha = hashlib.sha256(data).hexdigest()
        if self.corrupt_on_download and len(data) > 0:
            data[0] ^= 0x01
        Path(local_staging_path).parent.mkdir(parents=True, exist_ok=True)
        Path(local_staging_path).write_bytes(bytes(data))
        if on_chunk_received:
            on_chunk_received(len(data))
        return expected_sha

    def delete_file(self, remote_path: str) -> None:
        self.calls.append(f"delete:{remote_path}")
        self.files.pop(remote_path, None)


def _make_nas_profile() -> NasProfile:
    return NasProfile(
        profile_id="prof_syno",
        name="Synology Office",
        protocol=ProtocolType.SMB,
        host="100.80.10.20",
        port=445,
        username="vault_sync",
        credential_key="cred_syno",
        share_or_root="DataProtectShare",
        mac_address="00:11:32:AA:BB:CC",
    )


@pytest.mark.chaos
def test_chaos_nas_sync_full_lifecycle_via_set_nas_context(tmp_path: Path) -> None:
    src_dir = tmp_path / "docs"
    src_dir.mkdir()
    doc = src_dir / "bao_cao_2026.txt"
    doc.write_text("Báo cáo tài chính đã kiểm toán", encoding="utf-8")

    vault_path = tmp_path / "docs_vault.dat"
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    nas = _ChaosNasAdapter()
    profile = _make_nas_profile()

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.set_nas_context(
        nas_profile=profile,
        credential_store=store,
        device_id="pc_bac_ninh",
        storage_adapter=nas,
    )
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_sync",
            name="Báo Cáo",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
            sync_to_nas=True,
        )
    )

    with patch("src.services.multi_vault_service.send_wake_on_lan") as mock_wol:
        ok, msg = svc.lock_job("job_sync")

    assert ok is True
    assert "EncryptedVaults/pc_bac_ninh/docs_vault.dat" in msg
    mock_wol.assert_called_once_with("00:11:32:AA:BB:CC")

    remote_dir = "EncryptedVaults/pc_bac_ninh"
    remote_final = f"{remote_dir}/docs_vault.dat"
    assert remote_final in nas.files
    assert nas.files[remote_final] == vault_path.read_bytes()
    assert not doc.exists()

    # Exact lifecycle ordering: connect -> mkdirs -> upload(.part.) -> rename_atomic -> verify -> disconnect
    assert nas.calls[0] == "connect"
    assert f"mkdirs:{remote_dir}" in nas.calls
    assert any(c.startswith(f"upload:{remote_final}.part.") for c in nas.calls)
    assert any(c.startswith(f"rename:{remote_final}.part.") and c.endswith(f"->{remote_final}") for c in nas.calls)
    assert f"sha256:{remote_final}" in nas.calls
    assert nas.calls[-1] == "disconnect"
    assert nas.connected is False


@pytest.mark.chaos
def test_chaos_nas_mid_transfer_connection_error_preserves_target_and_local_data(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "contracts"
    src_dir.mkdir()
    orig_payload = "Hợp đồng nguyên tắc số 99/2026"
    (src_dir / "contract.txt").write_text(orig_payload, encoding="utf-8")

    vault_path = tmp_path / "contracts.dat"
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    nas = _ChaosNasAdapter(drop_during_upload=True)
    remote_final = "EncryptedVaults/pc_bac_ninh/contracts.dat"
    previous_good_remote = b"PREVIOUS_VERIFIED_REMOTE_SNAPSHOT_DO_NOT_CORRUPT"
    nas.files[remote_final] = previous_good_remote

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.set_nas_context(
        nas_profile=_make_nas_profile(),
        credential_store=store,
        device_id="pc_bac_ninh",
        storage_adapter=nas,
    )
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_drop",
            name="Contracts",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
            sync_to_nas=True,
        )
    )

    with patch("src.services.multi_vault_service.send_wake_on_lan"):
        ok, msg = svc.lock_job("job_drop")

    # Lock succeeded locally (zero data loss) and safely reported NAS sync error
    assert ok is True
    assert "Cảnh báo NAS" in msg
    assert "Lỗi đồng bộ lên NAS" in msg
    assert svc.get_job("job_drop").status == JobLockStatus.LOCKED  # type: ignore[union-attr]

    # Staging .part file on NAS cleaned, previous final remote file NOT corrupted, disconnected cleanly
    assert not any(".part." in k for k in nas.files)
    assert any(c.startswith(f"delete:{remote_final}.part.") for c in nas.calls)
    assert nas.files[remote_final] == previous_good_remote
    assert nas.connected is False

    # Local encrypted vault unlocks back to exact original data
    assert vault_path.is_file()
    u_ok, _ = svc.unlock_job("job_drop")
    assert u_ok is True
    assert (src_dir / "contract.txt").read_text(encoding="utf-8") == orig_payload


@pytest.mark.chaos
def test_chaos_nas_checksum_mismatch_detected_by_two_layer_gate(tmp_path: Path) -> None:
    src_dir = tmp_path / "checksum_src"
    src_dir.mkdir()
    secret_bytes = b"CHECKSUM_GATE_TEST_PAYLOAD_2026"
    (src_dir / "key_notes.txt").write_bytes(secret_bytes)

    vault_path = tmp_path / "key_notes.dat"
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    nas = _ChaosNasAdapter(corrupt_on_upload=True)

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.set_nas_context(
        nas_profile=_make_nas_profile(),
        credential_store=store,
        device_id="pc_vinh_phuc",
        storage_adapter=nas,
    )
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_bitrot",
            name="BitRot Test",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
            sync_to_nas=True,
        )
    )

    with patch("src.services.multi_vault_service.send_wake_on_lan"):
        ok, msg = svc.lock_job("job_bitrot")

    assert ok is True
    assert "Cảnh báo NAS" in msg
    assert "Kiểm chứng NAS thất bại" in msg
    assert nas.connected is False

    # Local vault on PC remains 100% valid and unlocks source without corruption
    assert vault_path.is_file()
    assert svc.unlock_job("job_bitrot")[0] is True
    assert (src_dir / "key_notes.txt").read_bytes() == secret_bytes


@pytest.mark.chaos
def test_chaos_nas_auto_pull_on_missing_local_vault_and_corrupt_download_guard(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "autopull_src"
    src_dir.mkdir()
    secret_text = "Khôi phục tự động từ Synology NAS khi mất file két local"
    (src_dir / "readme.txt").write_text(secret_text, encoding="utf-8")

    vault_path = tmp_path / "autopull_vault.dat"
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    nas = _ChaosNasAdapter()

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.set_nas_context(
        nas_profile=_make_nas_profile(),
        credential_store=store,
        device_id="pc_viet_tri",
        storage_adapter=nas,
    )
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_pull",
            name="Auto Pull Job",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
            sync_to_nas=True,
        )
    )

    with patch("src.services.multi_vault_service.send_wake_on_lan"):
        assert svc.lock_job("job_pull")[0] is True

    # Delete local .dat vault completely (e.g. D: drive swapped or wiped)
    vault_path.unlink()
    assert not vault_path.exists()
    assert not (src_dir / "readme.txt").exists()

    # 1. Corrupt download stream first -> must reject, clean local .part, keep NAS copy safe
    nas.corrupt_on_download = True
    with patch("src.services.multi_vault_service.send_wake_on_lan"):
        bad_ok, bad_msg = svc.unlock_job("job_pull")
    assert bad_ok is False
    assert "SHA-256" in bad_msg or "Lỗi tải két từ NAS" in bad_msg
    assert not vault_path.exists()
    assert list(tmp_path.glob("*.part.*")) == []

    # 2. Healthy download stream -> auto-pulls, verifies SHA-256, and restores PC files!
    nas.corrupt_on_download = False
    with patch("src.services.multi_vault_service.send_wake_on_lan"):
        pull_ok, pull_msg = svc.unlock_job("job_pull")
    assert pull_ok is True, pull_msg
    assert (src_dir / "readme.txt").read_text(encoding="utf-8") == secret_text
    assert not vault_path.exists()
    assert nas.connected is False
