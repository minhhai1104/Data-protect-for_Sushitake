"""Unit tests for storage base utilities (hashing, byte formatting)."""

import hashlib
import io
import tempfile
from pathlib import Path

from src.adapters.storage.base import (
    calculate_eta,
    compute_file_sha256,
    compute_stream_sha256,
    format_bytes,
    format_speed,
)


def test_compute_stream_sha256():
    data = b"Hello, Synology NAS! " * 1000
    expected_hash = hashlib.sha256(data).hexdigest()

    stream = io.BytesIO(data)
    chunks_reported = []

    def on_chunk(bytes_len: int) -> None:
        chunks_reported.append(bytes_len)

    actual_hash = compute_stream_sha256(stream, chunk_size=512, on_chunk_read=on_chunk)
    assert actual_hash == expected_hash
    assert sum(chunks_reported) == len(data)


def test_compute_file_sha256():
    data = b"Arbitrary test data for file hashing..." * 500
    expected_hash = hashlib.sha256(data).hexdigest()

    with tempfile.NamedTemporaryFile(delete=False) as tf:
        tf.write(data)
        tf_path = tf.name

    try:
        actual_hash = compute_file_sha256(tf_path, chunk_size=256)
        assert actual_hash == expected_hash
    finally:
        Path(tf_path).unlink(missing_ok=True)


def test_format_bytes():
    assert format_bytes(0) == "0 B"
    assert format_bytes(512) == "512 B"
    assert format_bytes(1024) == "1.00 KB"
    assert format_bytes(1048576) == "1.00 MB"
    assert format_bytes(1572864) == "1.50 MB"
    assert format_bytes(1073741824) == "1.00 GB"
    assert format_bytes(1099511627776) == "1.00 TB"
    assert format_bytes(-1048576) == "-1.00 MB"


def test_format_speed():
    assert format_speed(0.0) == "0.00 B/s"
    assert format_speed(1048576) == "1.00 MB/s"
    assert format_speed(52428800) == "50.00 MB/s"


def test_calculate_eta():
    assert calculate_eta(0, 1000) == 0
    assert calculate_eta(1000, 0) is None
    assert calculate_eta(1000, -5) is None
    assert calculate_eta(1000, 500) == 2
    assert calculate_eta(1048576, 524288) == 2
