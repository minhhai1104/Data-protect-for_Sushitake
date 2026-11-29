"""Unit tests for encrypted delta buffer (AES-256-GCM)."""

from __future__ import annotations

from pathlib import Path

from src.adapters.security.delta_buffer import (
    decrypt_and_unpack_delta,
    has_encrypted_delta,
    pack_and_encrypt_delta,
)


def test_delta_buffer_pack_and_unpack(tmp_path: Path) -> None:
    """Test encrypting local files into delta buffer and decrypting them back."""
    data_dir = tmp_path / "ZaloData"
    pc_dir = tmp_path / "ZaloPC"
    data_dir.mkdir(parents=True)
    pc_dir.mkdir(parents=True)

    (data_dir / "chat.db").write_bytes(b"SQLITE_CHAT_CONTENT_SECRET")
    (data_dir / "pref.json").write_text('{"theme": "dark"}')
    (pc_dir / "thumb.jpg").write_bytes(b"JPEG_THUMB_DATA")

    buckets = {
        "zalo_data": str(data_dir),
        "zalo_pc": str(pc_dir),
    }

    delta_file = tmp_path / "delta_test.enc"
    assert not has_encrypted_delta(delta_file)

    # 1. Pack and encrypt
    ok, count, total_bytes = pack_and_encrypt_delta(buckets, delta_path=delta_file)
    assert ok is True
    assert count == 3
    assert total_bytes > 0
    assert has_encrypted_delta(delta_file)

    # Verify delta file contains ciphertext, not plain text
    raw_delta = delta_file.read_bytes()
    assert b"SQLITE_CHAT_CONTENT_SECRET" not in raw_delta
    assert b'{"theme": "dark"}' not in raw_delta

    # 2. Wipe original folders to simulate clean wipe
    for f in data_dir.iterdir():
        f.unlink()
    for f in pc_dir.iterdir():
        f.unlink()
    assert list(data_dir.iterdir()) == []
    assert list(pc_dir.iterdir()) == []

    # 3. Decrypt and unpack
    restore_ok, restored_count = decrypt_and_unpack_delta(
        buckets, delta_path=delta_file, remove_after=True
    )
    assert restore_ok is True
    assert restored_count == 3
    assert not delta_file.exists()  # Removed after unpack

    # 4. Verify restored content matches exactly
    assert (data_dir / "chat.db").read_bytes() == b"SQLITE_CHAT_CONTENT_SECRET"
    assert (data_dir / "pref.json").read_text() == '{"theme": "dark"}'
    assert (pc_dir / "thumb.jpg").read_bytes() == b"JPEG_THUMB_DATA"


def test_delta_buffer_default_path_and_zip_slip_blocked(tmp_path: Path, monkeypatch) -> None:
    import io
    import os
    import zipfile

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from src.adapters.security.delta_buffer import derive_delta_key, get_default_delta_path

    fake_dp = tmp_path / "DataProtect"
    fake_dp.mkdir()
    monkeypatch.setattr("src.adapters.security.delta_buffer.get_app_data_dir", lambda: fake_dp)
    assert get_default_delta_path() == fake_dp / "delta_vault.enc"

    # Craft malicious delta archive containing Zip-Slip relative path
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("zalo_data/../../escape.txt", b"EVIL")
    nonce = os.urandom(12)
    ct = AESGCM(derive_delta_key()).encrypt(nonce, zbuf.getvalue(), None)
    bad_delta = tmp_path / "evil_delta.enc"
    bad_delta.write_bytes(nonce + ct)

    target = tmp_path / "ZaloData"
    target.mkdir()
    ok, cnt = decrypt_and_unpack_delta({"zalo_data": str(target)}, delta_path=bad_delta)
    assert ok is False
    assert cnt == 0
    assert not (tmp_path.parent / "escape.txt").exists()
    assert not (tmp_path / "escape.txt").exists()

