"""P0 Chaos & Data-Safety test suite for DATA PROTECT v3.0 Multi-Folder Vaults.

Verifies critical safety invariants under hostile failure conditions:
1. Zero-Failure Barrier: PermissionError on 1 file aborts lock, leaves zero .tmp/.part, preserves 100% PC sources.
2. Vault Overwrite Protection & JobLockStatus.PARTIAL: refuses overwriting existing vault; collision guard.
3. Disk Full (ENOSPC): pre-check & mid-write failure on pack and unpack never lose source or vault.
4. Snapshot Guard: concurrent size or mtime_ns mutation aborts deletion of ALL source files.
5. Dual-Slot Recovery Key Unlock: survives total loss of hw_master.bin / DPAPI with full Vietnamese path & mtime_ns fidelity.
6. Windows Long Paths (>260 chars) + Vietnamese diacritics + Zip-Slip traversal rejection (DPV2 & v1).
"""

from __future__ import annotations

import builtins
import errno
import hashlib
import io
import json
import os
import struct
import zipfile
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.adapters.security.app_paths import get_app_data_dir
from src.adapters.security.hardware_key import get_or_create_recovery_key
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.security.multi_vault_adapter import (
    _REC_FILE,
    _REC_HEADER,
    _REC_MANIFEST,
    COMP_RAW,
    DPV2_HEADER_STRUCT,
    DPV2_MAGIC,
    DPV2_VERSION,
    MANIFEST_FILENAME,
    ChunkedAEADWriter,
    MultiFolderVaultAdapter,
    _derive_slot1_kek,
    _derive_slot2_kek,
    derive_vault_key,
)
from src.adapters.storage.local_fs import normalize_windows_path
from src.domain.enums import JobLockStatus
from src.domain.models import ProtectedVaultJob
from src.services.multi_vault_service import MultiVaultService

_DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.chaos
def test_chaos_zero_failure_barrier_permission_error_preserves_all_sources(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "company_docs"
    (src_dir / "sub").mkdir(parents=True)
    f_ok1 = src_dir / "important_a.txt"
    f_ok2 = src_dir / "sub" / "important_b.json"
    f_locked = src_dir / "locked_file.db"

    payload_1 = b"CRITICAL_CONTRACT_DATA_1"
    payload_2 = b'{"budget": 950000000}'
    payload_locked = b"SQLITE_LOCKED_BY_OTHER_PROCESS"

    f_ok1.write_bytes(payload_1)
    f_ok2.write_bytes(payload_2)
    f_locked.write_bytes(payload_locked)

    vault_dir = tmp_path / "vaults"
    vault_dir.mkdir()
    vault_path = vault_dir / "docs.dat"

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_barrier",
            name="Barrier Test",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
            wipe_source_after_lock=True,
        )
    )

    real_open = builtins.open

    def locked_open(file, mode="r", *args, **kwargs):
        if "r" in str(mode) and str(file).endswith("locked_file.db"):
            raise PermissionError("WinError 32: file locked by another process")
        return real_open(file, mode, *args, **kwargs)

    with patch("builtins.open", side_effect=locked_open):
        ok, msg = svc.lock_job("job_barrier")

    assert ok is False
    assert "giữ nguyên" in msg.lower() or "lỗi" in msg.lower()
    assert not vault_path.exists()
    # Zero leftover .tmp / .part staging files
    assert list(vault_dir.glob("*")) == []
    # Job stays UNLOCKED
    assert svc.get_job("job_barrier").status == JobLockStatus.UNLOCKED  # type: ignore[union-attr]
    # 100% of PC source files must remain intact
    assert f_ok1.read_bytes() == payload_1
    assert f_ok2.read_bytes() == payload_2
    assert f_locked.read_bytes() == payload_locked


@pytest.mark.chaos
def test_chaos_vault_overwrite_protection_partial_and_midpack_error(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "finance"
    src_dir.mkdir()
    (src_dir / "ledger.txt").write_text("Original Financial Ledger 2026", encoding="utf-8")

    vault_path = tmp_path / "finance.dat"
    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_fin",
            name="Tài Chính",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
        )
    )

    # 1. Lock cleanly -> creates vault_path and completely removes source folder
    assert svc.lock_job("job_fin")[0] is True
    assert not src_dir.exists()
    original_vault_bytes = vault_path.read_bytes()
    original_vault_sha = _sha256_bytes(original_vault_bytes)

    # 2. Leftover/new file appears on PC while vault exists -> PARTIAL
    src_dir.mkdir(parents=True, exist_ok=True)
    leftover = src_dir / "partial_leftover.txt"
    leftover.write_text("Interrupted session file", encoding="utf-8")
    inspected = svc.inspect_job_status("job_fin")
    assert inspected.status == JobLockStatus.PARTIAL

    # 3. Attempting to lock PARTIAL job MUST refuse to overwrite original vault
    lock_ok, lock_msg = svc.lock_job("job_fin")
    assert lock_ok is False
    assert "PARTIAL" in lock_msg
    assert _sha256_bytes(vault_path.read_bytes()) == original_vault_sha
    assert leftover.exists()

    # 4. Unique path collision check across jobs (case-insensitive)
    with pytest.raises(ValueError):
        svc.save_job(
            ProtectedVaultJob(
                job_id="job_dup",
                name="Duplicate Target",
                source_paths=(str(src_dir),),
                vault_file_path=str(tmp_path / "FINANCE.dat"),
            )
        )

    # 5. Even if pack_and_encrypt is called directly against an existing vault path and fails
    # mid-stream, staging .tmp is cleaned and existing vault is never overwritten
    other_src = tmp_path / "other_src"
    other_src.mkdir()
    (other_src / "fail.txt").write_text("will fail", encoding="utf-8")
    real_open = builtins.open

    def fail_mid_read(file, mode="r", *args, **kwargs):
        if "r" in str(mode) and str(file).endswith("fail.txt"):
            raise OSError("Simulated I/O read failure")
        return real_open(file, mode, *args, **kwargs)

    with patch("builtins.open", side_effect=fail_mid_read):
        ok_direct, _, _, _ = MultiFolderVaultAdapter.pack_and_encrypt(
            source_paths=[str(other_src)],
            vault_file_path=str(vault_path),
            wipe_source=True,
        )
    assert ok_direct is False
    assert _sha256_bytes(vault_path.read_bytes()) == original_vault_sha
    assert list(tmp_path.glob("*.tmp.*")) == []


@pytest.mark.chaos
def test_chaos_disk_full_enospc_on_pack_and_unpack(tmp_path: Path) -> None:
    src_dir = tmp_path / "disk_full_src"
    src_dir.mkdir()
    src_file = src_dir / "payload.bin"
    payload = b"DISK_FULL_SAFETY_TEST_" * 500
    src_file.write_bytes(payload)

    vault_path = tmp_path / "disk_full.dat"
    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_enospc",
            name="Disk Full Job",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
        )
    )

    # 1. Pre-check Disk Full during Pack (< 100 MB safety margin)
    low_space = _DiskUsage(total=100 * 1024**3, used=99 * 1024**3, free=20 * 1024 * 1024)
    with patch("src.adapters.security.multi_vault_adapter.shutil.disk_usage", return_value=low_space):
        ok, msg = svc.lock_job("job_enospc")
    assert ok is False
    assert "dung lượng" in msg.lower()
    assert not vault_path.exists()
    assert src_file.read_bytes() == payload

    # 2. ENOSPC raised mid-write during Pack -> cleans temp, preserves source
    real_open = builtins.open

    def enospc_open(file, mode="r", *args, **kwargs):
        if "w" in str(mode) and ".tmp." in str(file):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(file, mode, *args, **kwargs)

    with patch("builtins.open", side_effect=enospc_open):
        ok_io, msg_io = svc.lock_job("job_enospc")
    assert ok_io is False
    assert not vault_path.exists()
    assert list(tmp_path.glob(".*.tmp.*")) == []
    assert src_file.read_bytes() == payload

    # 3. Lock normally, then simulate Disk Full during Unpack -> vault NOT deleted!
    assert svc.lock_job("job_enospc")[0] is True
    assert vault_path.is_file()
    assert not src_file.exists()

    zero_space = _DiskUsage(total=100 * 1024**3, used=100 * 1024**3, free=10)
    with patch(
        "src.adapters.security.multi_vault_adapter.shutil.disk_usage",
        return_value=zero_space,
    ):
        u_ok, u_cnt, u_msg = MultiFolderVaultAdapter.decrypt_and_unpack(
            vault_file_path=str(vault_path),
            remove_vault_after=True,
        )
    assert u_ok is False
    assert u_cnt == 0
    assert "dung lượng" in u_msg.lower()
    # Critical: vault MUST NOT be deleted when unpack fails!
    assert vault_path.is_file()
    assert list(src_dir.glob(".dp_part_*")) == []


@pytest.mark.chaos
def test_chaos_snapshot_guard_aborts_on_concurrent_size_or_mtime_change(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "snapshot_src"
    src_dir.mkdir()
    stable_file = src_dir / "stable.txt"
    changing_size = src_dir / "changing_size.txt"
    changing_mtime = src_dir / "changing_mtime.txt"

    stable_file.write_text("Never delete me!", encoding="utf-8")
    changing_size.write_text("Initial123", encoding="utf-8")
    changing_mtime.write_text("SameSize00", encoding="utf-8")

    vault_path = tmp_path / "snap_vault.dat"
    real_open = builtins.open

    class MutateOnEofReader:
        def __init__(self, inner, on_eof) -> None:
            self._inner = inner
            self._on_eof = on_eof
            self._triggered = False

        def read(self, n: int = -1) -> bytes:
            data = self._inner.read(n)
            if not data and not self._triggered:
                self._triggered = True
                self._inner.close()
                self._on_eof()
            return data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._inner.close()

    # Case A: File content & size changes mid-pack
    def mutate_size_open(file, mode="r", *args, **kwargs):
        f = real_open(file, mode, *args, **kwargs)
        if mode == "rb" and str(file).endswith("changing_size.txt"):
            return MutateOnEofReader(
                f,
                lambda: changing_size.write_text("MODIFIED_WITH_LONGER_SIZE!", encoding="utf-8"),
            )
        return f

    with patch("builtins.open", side_effect=mutate_size_open):
        ok_size, _, _, msg_size = MultiFolderVaultAdapter.pack_and_encrypt(
            source_paths=[str(src_dir)],
            vault_file_path=str(vault_path),
            wipe_source=True,
        )
    assert ok_size is False
    assert "sửa đổi" in msg_size.lower()
    assert not vault_path.exists()
    assert stable_file.read_text(encoding="utf-8") == "Never delete me!"
    assert changing_size.is_file()

    # Case B: Exact same size, only mtime_ns bumped mid-pack
    def mutate_mtime_open(file, mode="r", *args, **kwargs):
        f = real_open(file, mode, *args, **kwargs)
        if mode == "rb" and str(file).endswith("changing_mtime.txt"):
            st = changing_mtime.stat()
            return MutateOnEofReader(
                f,
                lambda: os.utime(
                    changing_mtime,
                    ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000),
                ),
            )
        return f

    with patch("builtins.open", side_effect=mutate_mtime_open):
        ok_mtime, _, _, msg_mtime = MultiFolderVaultAdapter.pack_and_encrypt(
            source_paths=[str(src_dir)],
            vault_file_path=str(vault_path),
            wipe_source=True,
        )
    assert ok_mtime is False
    assert "sửa đổi" in msg_mtime.lower()
    assert not vault_path.exists()
    assert stable_file.read_text(encoding="utf-8") == "Never delete me!"
    assert changing_mtime.is_file()


@pytest.mark.chaos
def test_chaos_dual_slot_recovery_key_unlock_after_losing_hw_master_and_dpapi(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "vip_docs"
    src_dir.mkdir()
    doc_file = src_dir / "Hợp_đồng_mật_2026.txt"
    doc_content = "Nội dung bảo mật tuyệt đối tiếng Việt có dấu 2026"
    doc_file.write_text(doc_content, encoding="utf-8")
    fixed_mtime_ns = 1_762_000_123_000_000_000
    os.utime(doc_file, ns=(fixed_mtime_ns, fixed_mtime_ns))

    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    rk = get_or_create_recovery_key(credential_store=store)
    vault_path = tmp_path / "vip_vault.dat"

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_vip",
            name="VIP Docs",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
            wipe_source_after_lock=True,
        )
    )
    assert svc.lock_job("job_vip")[0] is True
    assert vault_path.is_file()
    assert not doc_file.exists()

    # Disaster: delete hw_master.bin and rk_seal.bin completely (new Windows / broken C:)
    dp_dir = get_app_data_dir()
    hw_file = dp_dir / "hw_master.bin"
    rk_file = dp_dir / "rk_seal.bin"
    assert hw_file.is_file()
    hw_file.unlink()
    if rk_file.is_file():
        rk_file.unlink()

    # Normal Slot 1 unlock MUST now fail (different hw_master generated)
    unlock_ok, _ = svc.unlock_job("job_vip")
    assert unlock_ok is False
    assert vault_path.is_file()

    # Also test when DPAPI itself refuses decryption completely
    recovery_out = tmp_path / "disaster_recovered"
    with patch(
        "src.adapters.security.multi_vault_adapter.derive_slot1_hardware_secret",
        side_effect=PermissionError("DPAPI profile lost"),
    ):
        rec_ok, rec_cnt, rec_msg = MultiFolderVaultAdapter.decrypt_with_recovery_key(
            vault_file_path=str(vault_path),
            recovery_key=rk.lower().replace("-", " "),
            target_override_dir=str(recovery_out),
            remove_vault_after=False,
        )

    assert rec_ok is True, rec_msg
    assert rec_cnt == 1
    restored = recovery_out / "Hợp_đồng_mật_2026.txt"
    assert restored.is_file()
    assert restored.read_text(encoding="utf-8") == doc_content
    assert abs(restored.stat().st_mtime_ns - fixed_mtime_ns) < 1_000_000


@pytest.mark.chaos
def test_chaos_long_paths_vietnamese_and_zip_slip_rejection(tmp_path: Path) -> None:
    # 1. Windows Long Path (>260 chars) + Vietnamese diacritics roundtrip
    src_dir = tmp_path / "long_root"
    deep_dir = src_dir
    for seg in (
        "Thư_mục_hồ_sơ_tiếng_Việt_có_dấu_rất_dài_01",
        "Phân_hệ_tài_chính_doanh_nghiệp_năm_2026_02",
        "Biên_bản_nghiệm_thu_hợp_đồng_chi_tiết_03",
        "Lưu_trữ_chứng_từ_quan_trọng_bảo_mật_cao_04",
        "Tài_liệu_nội_bộ_phòng_kế_toán_tổng_hợp_05",
    ):
        deep_dir = deep_dir / seg
    long_file = deep_dir / "tài_liệu_dài_tiếng_Việt.txt"
    assert len(str(long_file)) > 265
    os.makedirs(normalize_windows_path(deep_dir), exist_ok=True)
    with open(normalize_windows_path(long_file), "wb") as f:
        f.write("Nội dung đường dẫn > 260 ký tự an toàn".encode())

    vault_long = tmp_path / "long_vault.dat"
    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_long",
            name="Long Path Job",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_long),
            wipe_source_after_lock=True,
            keep_empty_skeleton=False,
        )
    )
    assert svc.lock_job("job_long")[0] is True
    assert not os.path.exists(normalize_windows_path(long_file))
    assert svc.unlock_job("job_long")[0] is True
    with open(normalize_windows_path(long_file), "rb") as f:
        assert f.read().decode("utf-8") == "Nội dung đường dẫn > 260 ký tự an toàn"

    # 2. Craft malicious DPV2 vault with Zip-Slip path traversal entry ('../../evil_dpv2.txt')
    evil_target_dpv2 = tmp_path / "evil_dpv2.txt"
    extract_root = tmp_path / "safe_extract" / "nested"
    extract_root.mkdir(parents=True)
    malicious_dpv2 = tmp_path / "malicious_dpv2.dat"

    dek = os.urandom(32)
    s1_nonce = os.urandom(12)
    s1_ct = AESGCM(_derive_slot1_kek()).encrypt(s1_nonce, dek, b"DPV2-SLOT1")
    s2_salt = os.urandom(32)
    s2_nonce = os.urandom(12)
    s2_ct = AESGCM(_derive_slot2_kek("DP-AAAA-BBBB-CCCC-DDDD-EEEE-FFFF", s2_salt)).encrypt(
        s2_nonce, dek, b"DPV2-SLOT2"
    )
    prefix = os.urandom(4)
    hdr = DPV2_HEADER_STRUCT.pack(
        DPV2_MAGIC, DPV2_VERSION, 0, s1_nonce, s1_ct, s2_salt, s2_nonce, s2_ct, prefix
    )

    evil_bytes = b"PWNED_DPV2"
    with open(malicious_dpv2, "wb") as f:
        f.write(hdr)
        w = ChunkedAEADWriter(f, dek, prefix)
        hdr_json = json.dumps({"buckets": {"bucket_0": str(extract_root)}}).encode("utf-8")
        w.write(struct.pack(">BI", _REC_HEADER, len(hdr_json)))
        w.write(hdr_json)

        b_key = b"bucket_0"
        rel_evil = b"../../evil_dpv2.txt"
        w.write(
            struct.pack(">BHH", _REC_FILE, len(b_key), len(rel_evil))
            + b_key
            + rel_evil
            + struct.pack(">BQq", COMP_RAW, len(evil_bytes), 1_700_000_000_000_000_000)
        )
        w.write(struct.pack(">I", len(evil_bytes)))
        w.write(evil_bytes)
        w.write(struct.pack(">I", 0))
        w.write(hashlib.sha256(evil_bytes).digest())

        man_bytes = json.dumps({"format": "DPV2", "buckets": {}, "files": []}).encode("utf-8")
        w.write(struct.pack(">BI", _REC_MANIFEST, len(man_bytes)))
        w.write(man_bytes)
        w.finish()

    ok_z2, cnt_z2, msg_z2 = MultiFolderVaultAdapter.decrypt_and_unpack(
        vault_file_path=str(malicious_dpv2),
        remove_vault_after=True,
    )
    assert ok_z2 is False
    assert cnt_z2 == 0
    assert "bảo mật" in msg_z2.lower()
    assert not evil_target_dpv2.exists()
    assert malicious_dpv2.is_file()

    # 3. Craft malicious legacy v1 ZIP vault with Zip-Slip entry ('bucket_0/../../evil_v1.txt')
    evil_target_v1 = tmp_path / "evil_v1.txt"
    malicious_v1 = tmp_path / "malicious_v1.dat"
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr(MANIFEST_FILENAME, json.dumps({"bucket_0": str(extract_root)}))
        zf.writestr("bucket_0/../../evil_v1.txt", b"PWNED_V1")
    salt = os.urandom(32)
    nonce = os.urandom(12)
    v1_key = derive_vault_key(salt)
    ct_v1 = AESGCM(v1_key).encrypt(nonce, zip_buf.getvalue(), None)
    malicious_v1.write_bytes(salt + nonce + ct_v1)

    ok_v1, cnt_v1, msg_v1 = MultiFolderVaultAdapter.decrypt_and_unpack(
        vault_file_path=str(malicious_v1),
        remove_vault_after=True,
    )
    assert ok_v1 is False
    assert cnt_v1 == 0
    assert "bảo mật" in msg_v1.lower()
    assert not evil_target_v1.exists()
    assert malicious_v1.is_file()
