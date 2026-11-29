"""Unit tests for MultiFolderVaultAdapter (DPV2 Streaming AEAD, Dual-Slot, Zero-Failure Barrier)."""

from __future__ import annotations

import builtins
import io
import json
import os
import shutil
import threading
import zipfile
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.adapters.security.multi_vault_adapter import (
    DPV2_MAGIC,
    MANIFEST_FILENAME,
    MultiFolderVaultAdapter,
    derive_vault_key,
)
from src.adapters.storage.local_fs import normalize_windows_path


def test_pack_and_decrypt_happy_path(tmp_path: Path):
    dir_a = tmp_path / "source_a"
    dir_a.mkdir()
    (dir_a / "file1.txt").write_text("Hello from Folder A", encoding="utf-8")
    (dir_a / "sub").mkdir()
    (dir_a / "sub" / "file2.txt").write_text("Subfile in Folder A", encoding="utf-8")

    dir_b = tmp_path / "source_b"
    dir_b.mkdir()
    (dir_b / "doc.pdf").write_bytes(b"%PDF-1.4 simulated pdf content")

    vault_out = tmp_path / "vault_d" / "sys32cache.dat"

    ok, count, total_bytes, msg = MultiFolderVaultAdapter.pack_and_encrypt(
        source_paths=[str(dir_a), str(dir_b)],
        vault_file_path=str(vault_out),
        wipe_source=True,
        keep_skeleton=True,
    )
    assert ok is True
    assert count == 3
    assert total_bytes > 0
    assert vault_out.is_file()
    assert vault_out.read_bytes()[:4] == DPV2_MAGIC

    # Source files and subfolder trees deleted; only level-1 root skeleton kept
    assert not (dir_a / "file1.txt").exists()
    assert not (dir_a / "sub" / "file2.txt").exists()
    assert not (dir_b / "doc.pdf").exists()
    assert dir_a.is_dir()
    assert not (dir_a / "sub").exists()
    assert dir_b.is_dir()

    assert MultiFolderVaultAdapter.verify_vault_integrity(str(vault_out)) is True

    dec_ok, restored_count, dec_msg = MultiFolderVaultAdapter.decrypt_and_unpack(
        vault_file_path=str(vault_out),
        remove_vault_after=True,
    )
    assert dec_ok is True
    assert restored_count == 3
    assert not vault_out.exists()

    assert (dir_a / "file1.txt").read_text(encoding="utf-8") == "Hello from Folder A"
    assert (dir_a / "sub" / "file2.txt").read_text(encoding="utf-8") == "Subfile in Folder A"
    assert (dir_b / "doc.pdf").read_bytes() == b"%PDF-1.4 simulated pdf content"


def test_tampered_vault_rejected_by_gcm(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "secret.txt").write_text("Top secret content", encoding="utf-8")

    vault_out = tmp_path / "vault.dat"

    ok, _, _, _ = MultiFolderVaultAdapter.pack_and_encrypt(
        source_paths=[str(src_dir)],
        vault_file_path=str(vault_out),
        wipe_source=False,
    )
    assert ok is True

    data = bytearray(vault_out.read_bytes())
    data[-5] ^= 0xFF
    vault_out.write_bytes(bytes(data))

    assert MultiFolderVaultAdapter.verify_vault_integrity(str(vault_out)) is False

    dec_ok, count, msg = MultiFolderVaultAdapter.decrypt_and_unpack(str(vault_out))
    assert dec_ok is False
    assert count == 0


def test_empty_source_handled_gracefully(tmp_path: Path):
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    vault_out = tmp_path / "vault.dat"

    ok, count, total_bytes, msg = MultiFolderVaultAdapter.pack_and_encrypt(
        source_paths=[str(empty_dir)],
        vault_file_path=str(vault_out),
    )
    assert ok is False
    assert count == 0
    assert not vault_out.exists()


def test_dpv2_dual_slot_recovery_key_across_machines(tmp_path: Path):
    src_dir = tmp_path / "important_docs"
    src_dir.mkdir()
    target_file = src_dir / "hợp_đồng.txt"
    target_file.write_text("Nội dung hợp đồng mật 2026", encoding="utf-8")
    fixed_mtime_ns = 1_760_000_000_000_000_000
    os.utime(target_file, ns=(fixed_mtime_ns, fixed_mtime_ns))

    vault_out = tmp_path / "vault.dat"
    rk = "DP-ABCD-2345-EFGH-6789-JKLM-NPQR"

    ok, count, _, _ = MultiFolderVaultAdapter.pack_and_encrypt(
        source_paths=[str(src_dir)],
        vault_file_path=str(vault_out),
        wipe_source=True,
        recovery_key=rk,
    )
    assert ok is True
    assert count == 1
    assert not target_file.exists()

    # Wrong recovery key MUST fail even on the same PC (no silent Slot 1 fallback!)
    bad_ok, bad_cnt, _ = MultiFolderVaultAdapter.decrypt_with_recovery_key(
        vault_file_path=str(vault_out),
        recovery_key="DP-WRONG-KEY0-0000-0000-0000-0000",
        target_override_dir=str(tmp_path / "bad_out"),
    )
    assert bad_ok is False
    assert bad_cnt == 0

    # Simulate new machine where Slot 1 hardware key fails completely
    restore_dir = tmp_path / "recovered_new_pc"
    with patch(
        "src.adapters.security.multi_vault_adapter.derive_slot1_hardware_secret",
        side_effect=PermissionError("Different machine / broken C drive"),
    ):
        # Slot 1 fails cleanly
        s1_ok, _, _ = MultiFolderVaultAdapter.decrypt_and_unpack(str(vault_out))
        assert s1_ok is False

        # Slot 2 recovery key (lowercase + spaces) succeeds & restores mtime_ns!
        r_ok, r_cnt, _ = MultiFolderVaultAdapter.decrypt_with_recovery_key(
            vault_file_path=str(vault_out),
            recovery_key=rk.lower().replace("-", " "),
            target_override_dir=str(restore_dir),
            remove_vault_after=False,
        )
    assert r_ok is True
    assert r_cnt == 1
    restored_file = restore_dir / "hợp_đồng.txt"
    assert restored_file.read_text(encoding="utf-8") == "Nội dung hợp đồng mật 2026"
    assert abs(restored_file.stat().st_mtime_ns - fixed_mtime_ns) < 1_000_000


def test_dpv2_streaming_large_multichunk_and_vietnamese_long_paths(tmp_path: Path):
    src_dir = tmp_path / "data_root"
    src_dir.mkdir()

    # 5.5 MB file -> spans > 1 chunk of 4 MB in ChunkedAEAD
    large_payload = (b"DATA_PROTECT_STREAMING_BLOCK_2026_" * 165_000)[: 5_500_000]
    (src_dir / "large_report.txt").write_bytes(large_payload)
    # Pre-compressed file (.mp4 -> COMP_RAW)
    media_payload = os.urandom(128 * 1024)
    (src_dir / "clip.mp4").write_bytes(media_payload)

    # Vietnamese nested directory exceeding 260 characters total path length
    deep_dir = src_dir
    for seg in (
        "Thư_mục_hồ_sơ_tiếng_Việt_có_dấu_rất_dài_01",
        "Phân_hệ_tài_chính_doanh_nghiệp_năm_2026_02",
        "Biên_bản_nghiệm_thu_hợp_đồng_chi_tiết_03",
        "Lưu_trữ_chứng_từ_quan_trọng_bảo_mật_cao_04",
        "Tài_liệu_nội_bộ_phòng_kế_toán_tổng_hợp_05",
    ):
        deep_dir = deep_dir / seg
    long_file = deep_dir / "bảng_kê_chi_tiết_tiếng_Việt.json"
    assert len(str(long_file)) > 265
    os.makedirs(normalize_windows_path(deep_dir), exist_ok=True)
    with open(normalize_windows_path(long_file), "wb") as f:
        f.write('{"trạng_thái": "an toàn tuyệt đối"}'.encode())

    vault_out = tmp_path / "stream_v2.dat"
    progress_calls: list[tuple[int, int, str]] = []

    ok, count, total_bytes, msg = MultiFolderVaultAdapter.pack_and_encrypt(
        source_paths=[str(src_dir)],
        vault_file_path=str(vault_out),
        wipe_source=True,
        keep_skeleton=False,
        progress_cb=lambda done, tot, name: progress_calls.append((done, tot, name)),
    )
    assert ok is True
    assert count == 3
    assert total_bytes > 5_500_000
    assert len(progress_calls) >= 2
    assert not os.path.exists(normalize_windows_path(long_file))
    assert not (src_dir / "large_report.txt").exists()

    dec_ok, dec_count, _ = MultiFolderVaultAdapter.decrypt_and_unpack(
        vault_file_path=str(vault_out),
        remove_vault_after=True,
    )
    assert dec_ok is True
    assert dec_count == 3
    assert (src_dir / "large_report.txt").read_bytes() == large_payload
    assert (src_dir / "clip.mp4").read_bytes() == media_payload
    with open(normalize_windows_path(long_file), "rb") as f:
        assert json.loads(f.read().decode("utf-8")) == {"trạng_thái": "an toàn tuyệt đối"}


def test_zero_failure_barrier_when_one_file_locked(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    ok_file = src_dir / "readable.txt"
    locked_file = src_dir / "locked.db"
    ok_file.write_text("Must not be deleted!", encoding="utf-8")
    locked_file.write_text("Locked by another app!", encoding="utf-8")

    vault_out = tmp_path / "vault.dat"
    real_open = builtins.open

    def guarded_open(file, mode="r", *args, **kwargs):
        if "r" in str(mode) and str(file).endswith("locked.db"):
            raise PermissionError("WinError 32: file in use by another process")
        return real_open(file, mode, *args, **kwargs)

    with patch("builtins.open", side_effect=guarded_open):
        ok, count, total_bytes, msg = MultiFolderVaultAdapter.pack_and_encrypt(
            source_paths=[str(src_dir)],
            vault_file_path=str(vault_out),
            wipe_source=True,
        )

    assert ok is False
    assert not vault_out.exists()
    # BOTH source files must be preserved 100%!
    assert ok_file.is_file()
    assert locked_file.is_file()
    assert ok_file.read_text(encoding="utf-8") == "Must not be deleted!"


def test_snapshot_guard_aborts_wipe_on_concurrent_modification(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    stable = src_dir / "stable.txt"
    changing = src_dir / "changing.txt"
    stable.write_text("Stable content", encoding="utf-8")
    changing.write_text("Original content", encoding="utf-8")

    vault_out = tmp_path / "vault.dat"
    real_open = builtins.open

    class MutatingReader:
        def __init__(self, inner):
            self._inner = inner

        def read(self, n=-1):
            data = self._inner.read(n)
            if not data:
                # Modify file right after EOF before post-read stat check
                self._inner.close()
                changing.write_text("Modified concurrently during pack!!", encoding="utf-8")
            return data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._inner.close()

    def mutating_open(file, mode="r", *args, **kwargs):
        f = real_open(file, mode, *args, **kwargs)
        if mode == "rb" and str(file).endswith("changing.txt"):
            return MutatingReader(f)
        return f

    with patch("builtins.open", side_effect=mutating_open):
        ok, _, _, msg = MultiFolderVaultAdapter.pack_and_encrypt(
            source_paths=[str(src_dir)],
            vault_file_path=str(vault_out),
            wipe_source=True,
        )

    assert ok is False
    assert not vault_out.exists()
    assert stable.is_file()
    assert changing.is_file()


def test_disk_space_check_blocks_pack_and_unpack(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "doc.txt").write_text("Important payload" * 50, encoding="utf-8")
    vault_out = tmp_path / "vault.dat"

    DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])

    with patch.object(shutil, "disk_usage", return_value=DiskUsage(1000, 900, 100)):
        ok, _, _, msg = MultiFolderVaultAdapter.pack_and_encrypt(
            source_paths=[str(src_dir)],
            vault_file_path=str(vault_out),
            wipe_source=True,
        )
    assert ok is False
    assert "Không đủ dung lượng trống" in msg
    assert (src_dir / "doc.txt").is_file()

    # Now pack normally, then simulate low disk space during unpack
    ok2, _, _, _ = MultiFolderVaultAdapter.pack_and_encrypt(
        source_paths=[str(src_dir)],
        vault_file_path=str(vault_out),
        wipe_source=True,
    )
    assert ok2 is True

    with patch.object(shutil, "disk_usage", return_value=DiskUsage(1000, 995, 5)):
        dec_ok, _, dec_msg = MultiFolderVaultAdapter.decrypt_and_unpack(str(vault_out))
    assert dec_ok is False
    assert "Không đủ dung lượng trống" in dec_msg
    assert vault_out.is_file()


def test_zip_slip_blocked_on_legacy_v1_and_backward_compat(tmp_path: Path):
    # 1. Valid legacy v1 vault decrypts cleanly
    target_dir = tmp_path / "v1_target"
    target_dir.mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bucket_0/hello.txt", b"legacy v1 content")
        zf.writestr(MANIFEST_FILENAME, json.dumps({"bucket_0": str(target_dir)}).encode("utf-8"))
    salt = os.urandom(32)
    nonce = os.urandom(12)
    ct = AESGCM(derive_vault_key(salt)).encrypt(nonce, buf.getvalue(), None)
    v1_path = tmp_path / "legacy_v1.dat"
    v1_path.write_bytes(salt + nonce + ct)

    assert MultiFolderVaultAdapter.verify_vault_integrity(str(v1_path)) is True
    ok, cnt, _ = MultiFolderVaultAdapter.decrypt_and_unpack(str(v1_path), remove_vault_after=False)
    assert ok is True
    assert cnt == 1
    assert (target_dir / "hello.txt").read_bytes() == b"legacy v1 content"

    # 2. Malicious Zip-Slip entry inside v1 vault MUST be blocked
    evil_target = tmp_path / "evil_outside.txt"
    buf_evil = io.BytesIO()
    with zipfile.ZipFile(buf_evil, "w") as zf:
        zf.writestr("bucket_0/../evil_outside.txt", b"HACKED")
        zf.writestr(MANIFEST_FILENAME, json.dumps({"bucket_0": str(target_dir)}).encode("utf-8"))
    ct_evil = AESGCM(derive_vault_key(salt)).encrypt(nonce, buf_evil.getvalue(), None)
    v1_evil = tmp_path / "evil_v1.dat"
    v1_evil.write_bytes(salt + nonce + ct_evil)

    evil_ok, evil_cnt, evil_msg = MultiFolderVaultAdapter.decrypt_and_unpack(str(v1_evil))
    assert evil_ok is False
    assert evil_cnt == 0
    assert not evil_target.exists()


def test_cancel_event_aborts_pack_cleanly(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "a.txt").write_text("Cancel test", encoding="utf-8")
    vault_out = tmp_path / "vault.dat"

    cancel_ev = threading.Event()
    cancel_ev.set()

    ok, cnt, _, _ = MultiFolderVaultAdapter.pack_and_encrypt(
        source_paths=[str(src_dir)],
        vault_file_path=str(vault_out),
        wipe_source=True,
        cancel_event=cancel_ev,
    )
    assert ok is False
    assert cnt == 0
    assert not vault_out.exists()
    assert (src_dir / "a.txt").is_file()
