"""Unit tests for MultiVaultService (Multi-Job orchestration, 1-Click All & Per-Job)."""

from pathlib import Path
from unittest.mock import patch

from src.domain.enums import JobLockStatus
from src.domain.models import ProtectedVaultJob
from src.services.multi_vault_service import MultiVaultService


def test_multi_vault_service_seeds_default_zalo(tmp_path: Path):
    cfg_file = tmp_path / "jobs.json"
    svc = MultiVaultService(config_path=cfg_file)

    jobs = svc.list_jobs()
    assert len(jobs) == 1
    assert jobs[0].job_id == "job_zalo_default"
    assert jobs[0].name == "Zalo Security Vault"
    assert jobs[0].status == JobLockStatus.UNLOCKED


def test_multi_vault_service_crud_job(tmp_path: Path):
    cfg_file = tmp_path / "jobs.json"
    svc = MultiVaultService(config_path=cfg_file)

    custom_job = ProtectedVaultJob(
        job_id="job_finance",
        name="Hồ sơ Kế toán",
        source_paths=("/fake/finance",),
        vault_file_path=str(tmp_path / "fin.dat"),
        associated_processes=("excel.exe",),
    )
    svc.save_job(custom_job)
    assert len(svc.list_jobs()) == 2

    # Toggle selection
    svc.toggle_job_selection("job_finance", False)
    j = svc.get_job("job_finance")
    assert j is not None
    assert j.is_selected is False

    # Delete
    assert svc.delete_job("job_finance") is True
    assert svc.get_job("job_finance") is None


@patch("src.services.multi_vault_service.launch_zalo_app")
@patch("src.services.multi_vault_service.enable_anti_sync_shield")
@patch("src.services.multi_vault_service.disable_anti_sync_shield")
def test_multi_vault_service_lock_and_unlock_job(
    mock_disarm, mock_arm, mock_launch, tmp_path: Path
):
    src_dir = tmp_path / "source_docs"
    src_dir.mkdir()
    (src_dir / "statement.xlsx").write_text("Revenue report", encoding="utf-8")

    vault_file = tmp_path / "driver_cache.bin"
    cfg_file = tmp_path / "jobs.json"

    svc = MultiVaultService(config_path=cfg_file)
    test_job = ProtectedVaultJob(
        job_id="job_docs",
        name="Tài Liệu Mật",
        source_paths=(str(src_dir),),
        vault_file_path=str(vault_file),
        enable_anti_sync_shield=True,
    )
    svc.save_job(test_job)

    # 1. Lock job
    ok, msg = svc.lock_job("job_docs")
    assert ok is True
    assert vault_file.is_file()
    assert not (src_dir / "statement.xlsx").exists()  # Source wiped
    mock_arm.assert_called_once()

    # Status check
    updated_job = svc.get_job("job_docs")
    assert updated_job is not None
    assert updated_job.status == JobLockStatus.LOCKED

    # 2. Unlock job
    dec_ok, dec_msg = svc.unlock_job("job_docs")
    assert dec_ok is True
    assert (src_dir / "statement.xlsx").read_text(encoding="utf-8") == "Revenue report"
    assert not vault_file.exists()
    mock_disarm.assert_called_once()

    # Status check
    restored_job = svc.get_job("job_docs")
    assert restored_job is not None
    assert restored_job.status == JobLockStatus.UNLOCKED


def test_multi_vault_service_batch_1click(tmp_path: Path):
    src_a = tmp_path / "batch_a"
    src_a.mkdir()
    (src_a / "a.txt").write_text("Content A", encoding="utf-8")

    src_b = tmp_path / "batch_b"
    src_b.mkdir()
    (src_b / "b.txt").write_text("Content B", encoding="utf-8")

    vault_a = tmp_path / "vault_a.bin"
    vault_b = tmp_path / "vault_b.bin"
    cfg_file = tmp_path / "jobs.json"

    svc = MultiVaultService(config_path=cfg_file)
    # Clear default
    for j in svc.list_jobs():
        svc.delete_job(j.job_id)

    svc.save_job(ProtectedVaultJob("job_a", "Job A", (str(src_a),), str(vault_a), is_selected=True))
    svc.save_job(ProtectedVaultJob("job_b", "Job B", (str(src_b),), str(vault_b), is_selected=True))

    # Lock all selected
    lock_report = svc.lock_all_selected()
    assert lock_report.success is True
    assert lock_report.jobs_processed == 2
    assert vault_a.is_file()
    assert vault_b.is_file()

    # Unlock all selected
    unlock_report = svc.unlock_all_selected()
    assert unlock_report.success is True
    assert unlock_report.jobs_processed == 2
    assert (src_a / "a.txt").read_text(encoding="utf-8") == "Content A"
    assert (src_b / "b.txt").read_text(encoding="utf-8") == "Content B"


@patch("src.services.multi_vault_service.terminate_zalo_processes")
@patch("src.services.zalo_vault_service.ZaloVaultService._wipe_windows_traces")
@patch("src.adapters.system.nas_session_guard.sever_all_nas_sessions")
def test_panic_emergency_lock_all(mock_sever, mock_traces, mock_term, tmp_path: Path):
    src_x = tmp_path / "folder_x"
    src_x.mkdir()
    (src_x / "secret.txt").write_text("Top Secret Data", encoding="utf-8")

    vault_x = tmp_path / "vault_x.dat"
    cfg_file = tmp_path / "jobs.json"

    svc = MultiVaultService(config_path=cfg_file)
    for j in svc.list_jobs():
        svc.delete_job(j.job_id)

    # Job is NOT selected, but panic lock should still lock it!
    svc.save_job(ProtectedVaultJob("job_x", "Job X", (str(src_x),), str(vault_x), is_selected=False))

    report = svc.panic_emergency_lock_all()
    assert report.success is True
    assert report.operation == "PANIC_LOCK"
    assert report.jobs_processed == 1
    assert vault_x.is_file()
    assert not (src_x / "secret.txt").exists()  # Source wiped

    mock_term.assert_called_once()
    mock_traces.assert_called_once()
    mock_sever.assert_called_once()


@patch("src.services.multi_vault_service.launch_zalo_app")
@patch("src.services.multi_vault_service.terminate_zalo_processes")
def test_multi_vault_service_lock_and_unlock_zalo_exclusive(
    mock_term, mock_launch, tmp_path: Path
):
    zalo_dir = tmp_path / "fake_zalo"
    zalo_dir.mkdir()
    (zalo_dir / "chat.db").write_text("Zalo Chat History", encoding="utf-8")
    vault_zalo = tmp_path / "zalo_vault.dat"
    cfg_file = tmp_path / "jobs.json"

    svc = MultiVaultService(config_path=cfg_file)
    z_job = ProtectedVaultJob(
        job_id="job_zalo_default",
        name="Zalo Security Vault",
        source_paths=(str(zalo_dir),),
        vault_file_path=str(vault_zalo),
        associated_processes=("Zalo.exe",),
        icon_type="zalo",
    )
    svc.save_job(z_job)

    # 1. Lock Zalo
    ok, msg = svc.lock_zalo()
    assert ok is True
    assert vault_zalo.is_file()
    assert not (zalo_dir / "chat.db").exists()
    mock_term.assert_called()

    # 2. Unlock Zalo
    dec_ok, dec_msg = svc.unlock_zalo()
    assert dec_ok is True
    assert (zalo_dir / "chat.db").read_text(encoding="utf-8") == "Zalo Chat History"
    assert not vault_zalo.exists()
    mock_launch.assert_called_once()


@patch("src.services.multi_vault_service.launch_zalo_app")
def test_unlock_custom_job_never_relaunches_zalo(mock_launch, tmp_path: Path):
    doc_dir = tmp_path / "custom_docs"
    doc_dir.mkdir()
    (doc_dir / "contract.pdf").write_text("Company Contract", encoding="utf-8")
    vault_doc = tmp_path / "doc.dat"
    cfg_file = tmp_path / "jobs.json"

    svc = MultiVaultService(config_path=cfg_file)
    custom_job = ProtectedVaultJob(
        job_id="job_contract",
        name="Hop Dong Kinh Te",
        source_paths=(str(doc_dir),),
        vault_file_path=str(vault_doc),
        associated_processes=(),
        icon_type="folder",
    )
    svc.save_job(custom_job)

    # Lock and unlock custom job
    ok, _ = svc.lock_job("job_contract")
    assert ok is True

    dec_ok, _ = svc.unlock_job("job_contract", relaunch_app=True)
    assert dec_ok is True
    assert (doc_dir / "contract.pdf").exists()
    # Zalo must NEVER be relaunched when unlocking Data Protect custom folders!
    mock_launch.assert_not_called()


@patch("src.services.multi_vault_service.terminate_zalo_processes")
@patch("src.services.multi_vault_service.launch_zalo_app")
def test_unlock_job_closes_zalo_before_unpacking(mock_launch, mock_terminate, tmp_path: Path):
    zalo_dir = tmp_path / "zalo_data"
    zalo_dir.mkdir()
    (zalo_dir / "app.db").write_text("Database content", encoding="utf-8")
    vault = tmp_path / "zalo.dat"
    cfg = tmp_path / "jobs.json"

    svc = MultiVaultService(config_path=cfg)
    job = ProtectedVaultJob(
        job_id="job_zalo_default",
        name="Zalo Security Vault",
        source_paths=(str(zalo_dir),),
        vault_file_path=str(vault),
        associated_processes=("Zalo.exe",),
        icon_type="zalo",
    )
    svc.save_job(job)
    svc.lock_job("job_zalo_default")

    # Before unlocking, simulate a running Zalo creating an orphan WAL file
    (zalo_dir / "app.db-wal").write_text("temporary session wal", encoding="utf-8")
    (zalo_dir / "app.db-shm").write_text("temporary session shm", encoding="utf-8")
    (zalo_dir / "new_photo.jpg").write_text("photo from new session", encoding="utf-8")

    ok, _ = svc.unlock_job("job_zalo_default", relaunch_app=True)
    assert ok is True
    # Verify Zalo processes were terminated before unpacking
    mock_terminate.assert_called()
    # Verify orphan WAL and SHM were wiped to prevent SQLite malformed disk image
    assert not (zalo_dir / "app.db-wal").exists()
    assert not (zalo_dir / "app.db-shm").exists()
    # v3.2.0: Temporary decoy Zalo session files are isolated & wiped to prevent LevelDB/account mixing
    assert not (zalo_dir / "new_photo.jpg").exists()
    assert (zalo_dir / "app.db").read_text(encoding="utf-8") == "Database content"
    mock_launch.assert_called_once()


@patch("src.services.multi_vault_service.terminate_zalo_processes")
@patch("src.services.zalo_vault_service.ZaloVaultService._wipe_windows_traces")
@patch("src.adapters.system.nas_session_guard.sever_all_nas_sessions")
def test_panic_lock_succeeds_when_zalo_already_locked_and_custom_job_unlocked(
    mock_sever, mock_traces, mock_term, tmp_path: Path
):
    """Regression Test: If Zalo is ALREADY locked, Panic Lock must NOT fail with 'file_count == 0'."""
    zalo_dir = tmp_path / "zalo_partition"
    zalo_dir.mkdir()
    (zalo_dir / "secret_chat.dat").write_text("Secret Zalo Chat", encoding="utf-8")
    vault_zalo = tmp_path / "zalo.dat"

    data_dir = tmp_path / "accounting_folder"
    data_dir.mkdir()
    (data_dir / "ledger.xlsx").write_text("Accounting Ledger 2026", encoding="utf-8")
    vault_data = tmp_path / "accounting.dat"

    cfg_file = tmp_path / "jobs.json"
    svc = MultiVaultService(config_path=cfg_file)
    for j in svc.list_jobs():
        svc.delete_job(j.job_id)

    # 1. Setup Zalo Job and Lock it first
    z_job = ProtectedVaultJob(
        job_id="job_zalo_default",
        name="Zalo Security Vault",
        source_paths=(str(zalo_dir),),
        vault_file_path=str(vault_zalo),
        associated_processes=("Zalo.exe",),
        icon_type="zalo",
    )
    svc.save_job(z_job)
    ok, _ = svc.lock_job("job_zalo_default")
    assert ok is True
    assert vault_zalo.is_file()
    assert not (zalo_dir / "secret_chat.dat").exists()  # Zalo is now safely locked and wiped

    # 2. Setup Unlocked Custom Data Job
    custom_job = ProtectedVaultJob(
        job_id="job_accounting",
        name="Ke Toan Cong Ty",
        source_paths=(str(data_dir),),
        vault_file_path=str(vault_data),
        associated_processes=(),
        icon_type="folder",
    )
    svc.save_job(custom_job)
    assert (data_dir / "ledger.xlsx").exists()  # Custom job is still unlocked

    # 3. Trigger Emergency Panic Lock All!
    # Previously, this failed because Zalo had 0 source files!
    report = svc.panic_emergency_lock_all()

    assert report.success is True, f"Panic lock should succeed but failed: {report.error_message}"
    assert report.jobs_processed == 2
    assert report.job_results["job_zalo_default"] is True
    assert report.job_results["job_accounting"] is True

    # Both vaults must exist, all source files must be wiped
    assert vault_zalo.is_file()
    assert vault_data.is_file()
    assert not (data_dir / "ledger.xlsx").exists()


def test_lock_and_unlock_job_idempotent(tmp_path: Path):
    """Test idempotent behavior: locking an already-locked job or unlocking an already-unlocked job succeeds."""
    src = tmp_path / "my_files"
    src.mkdir()
    (src / "test.txt").write_text("Hello World", encoding="utf-8")
    vault = tmp_path / "vault.dat"
    cfg = tmp_path / "jobs.json"

    svc = MultiVaultService(config_path=cfg)
    job = ProtectedVaultJob("job_test", "Test Job", (str(src),), str(vault))
    svc.save_job(job)

    # Lock once
    ok1, _ = svc.lock_job("job_test")
    assert ok1 is True
    assert vault.is_file()

    # Lock second time (already locked)
    ok2, msg2 = svc.lock_job("job_test")
    assert ok2 is True
    assert "đã ở trạng thái khóa an toàn từ trước" in msg2

    # Unlock once
    uok1, _ = svc.unlock_job("job_test")
    assert uok1 is True
    assert (src / "test.txt").exists()

    # Unlock second time (already unlocked)
    uok2, msg3 = svc.unlock_job("job_test")
    assert uok2 is True
    assert "đã ở trạng thái mở sẵn từ trước" in msg3


def test_generate_unique_vault_path_and_collision_blocking(tmp_path: Path):
    cfg = tmp_path / "jobs.json"
    svc = MultiVaultService(config_path=cfg)

    v1 = svc.generate_unique_vault_path("Zalo Backup", vault_dir=str(tmp_path))
    assert not v1.lower().endswith("sys32cache.dat")

    job1 = ProtectedVaultJob("job_1", "Job 1", (str(tmp_path / "s1"),), str(tmp_path / "VaultA.dat"))
    svc.save_job(job1)

    v2 = svc.generate_unique_vault_path("Job 1", vault_dir=str(tmp_path))
    assert v2 != str(tmp_path / "VaultA.dat")

    # Case-insensitive duplicate path across different job_id must be rejected
    import pytest

    job2 = ProtectedVaultJob("job_2", "Job 2", (str(tmp_path / "s2"),), str(tmp_path / "vaulta.dat"))
    with pytest.raises(ValueError):
        svc.save_job(job2)


def test_partial_status_and_overwrite_protection(tmp_path: Path):
    from datetime import datetime, timedelta

    src_dir = tmp_path / "partial_docs"
    src_dir.mkdir()
    (src_dir / "real.txt").write_text("REAL ORIGINAL CONTENT", encoding="utf-8")
    vault = tmp_path / "real.dat"
    cfg = tmp_path / "jobs.json"

    svc = MultiVaultService(config_path=cfg)
    job = ProtectedVaultJob("job_reg", "Regular Job", (str(src_dir),), str(vault))
    svc.save_job(job)

    # Lock normally -> creates real.dat and completely removes source folder
    ok, _ = svc.lock_job("job_reg")
    assert ok is True
    assert not src_dir.exists()
    orig_vault_bytes = vault.read_bytes()

    # Simulate partial state (e.g. interrupted restore left files in source + vault still exists)
    src_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "leftover.txt").write_text("Partial leftover", encoding="utf-8")
    inspected = svc.inspect_job_status("job_reg")
    assert inspected.status == JobLockStatus.PARTIAL

    # Attempting to lock a regular PARTIAL job MUST refuse to overwrite real.dat!
    lock_ok, lock_msg = svc.lock_job("job_reg")
    assert lock_ok is False
    assert "PARTIAL" in lock_msg
    assert vault.read_bytes() == orig_vault_bytes

    # Now test Zalo QR session cleanup when Zalo was previously locked after last unlock
    zalo_dir = tmp_path / "zalo_part"
    zalo_dir.mkdir()
    (zalo_dir / "real_zalo.db").write_text("REAL ZALO DB", encoding="utf-8")
    zalo_vault = tmp_path / "zalo_main.dat"
    z_job = ProtectedVaultJob(
        job_id="job_zalo_default",
        name="Zalo Security Vault",
        source_paths=(str(zalo_dir),),
        vault_file_path=str(zalo_vault),
        icon_type="zalo",
        last_unlocked_at=datetime.now() - timedelta(hours=1),
    )
    svc.save_job(z_job)
    assert svc.lock_job("job_zalo_default")[0] is True
    zalo_orig_bytes = zalo_vault.read_bytes()

    # User opens Zalo at QR screen -> temp QR files generated while main vault exists
    (zalo_dir / "qr_temp_session.db").write_text("QR TEMP", encoding="utf-8")
    assert svc.inspect_job_status("job_zalo_default").status == JobLockStatus.PARTIAL

    with patch("src.services.multi_vault_service.terminate_zalo_processes"):
        z_ok, z_msg = svc.lock_job("job_zalo_default")
    assert z_ok is True
    assert not (zalo_dir / "qr_temp_session.db").exists()
    # Main vault file MUST NOT be overwritten!
    assert zalo_vault.read_bytes() == zalo_orig_bytes
    assert svc.get_job("job_zalo_default").status == JobLockStatus.LOCKED  # type: ignore[union-attr]


def test_zalo_exclude_patterns_filter_cache_and_temp(tmp_path: Path):
    zalo_dir = tmp_path / "zalo_with_cache"
    (zalo_dir / "Cache").mkdir(parents=True)
    (zalo_dir / "GPUCache").mkdir(parents=True)
    (zalo_dir / "Cache" / "blob.bin").write_bytes(b"CACHE_JUNK" * 100)
    (zalo_dir / "GPUCache" / "shader.bin").write_bytes(b"GPU_JUNK" * 100)
    (zalo_dir / "draft.tmp").write_text("temp junk", encoding="utf-8")
    (zalo_dir / "chat_history.db").write_text("ESSENTIAL CHAT DATA", encoding="utf-8")

    vault = tmp_path / "zalo_clean.dat"
    cfg = tmp_path / "jobs.json"
    svc = MultiVaultService(config_path=cfg)
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_zalo_default",
            name="Zalo Security Vault",
            source_paths=(str(zalo_dir),),
            vault_file_path=str(vault),
            icon_type="zalo",
            enable_anti_sync_shield=False,
        )
    )

    with (
        patch("src.services.multi_vault_service.terminate_zalo_processes"),
        patch("src.services.multi_vault_service.launch_zalo_app"),
    ):
        ok, _ = svc.lock_job("job_zalo_default")
        assert ok is True
        # Only 1 essential file counted/packed (Cache, GPUCache, *.tmp excluded!)
        job_after_lock = svc.get_job("job_zalo_default")
        assert job_after_lock is not None
        assert job_after_lock.file_count == 1
        assert not (zalo_dir / "Cache" / "blob.bin").exists()

        u_ok, u_cnt, _ = (svc.unlock_job("job_zalo_default")[0], svc.get_job("job_zalo_default").file_count, "")  # type: ignore[union-attr]
        assert u_ok is True
        assert u_cnt == 1
        assert (zalo_dir / "chat_history.db").read_text(encoding="utf-8") == "ESSENTIAL CHAT DATA"
        assert not (zalo_dir / "Cache" / "blob.bin").exists()


class _MockStorageAdapter:
    """In-memory mock StorageAdapter tracking all NAS protocol calls."""

    def __init__(self, fail_upload: bool = False) -> None:
        self.files: dict[str, bytes] = {}
        self.dirs: set[str] = set()
        self.calls: list[str] = []
        self.fail_upload = fail_upload
        self.connected = False

    def connect(self) -> None:
        self.connected = True
        self.calls.append("connect")

    def disconnect(self) -> None:
        self.connected = False
        self.calls.append("disconnect")

    def test_connection(self):
        raise NotImplementedError

    def stat_file(self, remote_path: str):
        from src.domain.models import RemoteFileStat

        self.calls.append(f"stat:{remote_path}")
        if remote_path in self.files:
            return RemoteFileStat(remote_path=remote_path, exists=True, size_bytes=len(self.files[remote_path]))
        return RemoteFileStat(remote_path=remote_path, exists=False)

    def list_dir(self, remote_dir: str):
        return []

    def mkdirs(self, remote_dir: str) -> None:
        self.dirs.add(remote_dir)
        self.calls.append(f"mkdirs:{remote_dir}")

    def upload_stream(self, stream, remote_staging_path: str, expected_size: int, chunk_size: int = 4096, on_chunk_sent=None) -> str:
        import hashlib

        self.calls.append(f"upload:{remote_staging_path}")
        if self.fail_upload:
            raise OSError("Simulated NAS network timeout")
        data = stream.read()
        self.files[remote_staging_path] = data
        return hashlib.sha256(data).hexdigest()

    def rename_atomic(self, remote_staging_path: str, remote_final_path: str) -> None:
        self.calls.append(f"rename:{remote_staging_path}->{remote_final_path}")
        self.files[remote_final_path] = self.files.pop(remote_staging_path)

    def compute_remote_sha256(self, remote_path: str, chunk_size: int = 4096, on_chunk_read=None) -> str:
        import hashlib

        self.calls.append(f"sha256:{remote_path}")
        return hashlib.sha256(self.files[remote_path]).hexdigest()

    def download_stream(self, remote_path: str, local_staging_path: str, chunk_size: int = 4096, on_chunk_received=None) -> str:
        import hashlib

        self.calls.append(f"download:{remote_path}")
        data = self.files[remote_path]
        Path(local_staging_path).write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def delete_file(self, remote_path: str) -> None:
        self.calls.append(f"delete:{remote_path}")
        self.files.pop(remote_path, None)


def test_real_nas_sync_and_auto_pull_restore_via_mock_adapter(tmp_path: Path):
    src_dir = tmp_path / "nas_sync_src"
    src_dir.mkdir()
    (src_dir / "ledger.xlsx").write_text("Financial Ledger 2026", encoding="utf-8")
    vault = tmp_path / "finance_vault.dat"
    cfg = tmp_path / "jobs.json"

    mock_nas = _MockStorageAdapter()
    svc = MultiVaultService(
        config_path=cfg,
        storage_adapter=mock_nas,
        device_id="pc_viettri",
    )
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_fin",
            name="Finance",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault),
            sync_to_nas=True,
        )
    )

    # 1. Lock -> uploads to EncryptedVaults/pc_viettri/finance_vault.dat via .part + verify
    ok, msg = svc.lock_job("job_fin")
    assert ok is True
    assert "NAS" in msg
    remote_key = "EncryptedVaults/pc_viettri/finance_vault.dat"
    assert remote_key in mock_nas.files
    assert "connect" in mock_nas.calls
    assert "mkdirs:EncryptedVaults/pc_viettri" in mock_nas.calls
    assert any(c.startswith("rename:") and c.endswith(remote_key) for c in mock_nas.calls)
    assert f"sha256:{remote_key}" in mock_nas.calls
    assert mock_nas.connected is False

    # 2. Delete local vault to simulate lost D: drive -> unlock_job MUST pull from NAS & restore!
    vault.unlink()
    assert not vault.exists()
    u_ok, u_msg = svc.unlock_job("job_fin")
    assert u_ok is True
    assert (src_dir / "ledger.xlsx").read_text(encoding="utf-8") == "Financial Ledger 2026"
    assert f"download:{remote_key}" in mock_nas.calls


def test_nas_sync_failure_surfaces_warning_and_preserves_local_vault(tmp_path: Path):
    src_dir = tmp_path / "src_warn"
    src_dir.mkdir()
    (src_dir / "doc.txt").write_text("Sensitive", encoding="utf-8")
    vault = tmp_path / "warn_vault.dat"
    cfg = tmp_path / "jobs.json"

    failing_nas = _MockStorageAdapter(fail_upload=True)
    svc = MultiVaultService(config_path=cfg, storage_adapter=failing_nas, device_id="pc_01")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_warn",
            name="WarnJob",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault),
            sync_to_nas=True,
        )
    )

    ok, msg = svc.lock_job("job_warn")
    assert ok is True
    assert vault.is_file()
    assert not (src_dir / "doc.txt").exists()
    assert "Cảnh báo NAS" in msg
    assert svc.get_job("job_warn").status == JobLockStatus.LOCKED  # type: ignore[union-attr]


def test_sync_zalo_paths_and_disk_free_and_dpapi_default_config(tmp_path: Path, monkeypatch):
    from src.domain.models import ZaloVaultConfig

    fake_dp = tmp_path / "DataProtect"
    fake_dp.mkdir()
    monkeypatch.setattr("src.services.multi_vault_service.get_app_data_dir", lambda: fake_dp)

    svc = MultiVaultService()  # Default DPAPI path: sys_jobs.dat
    assert svc.config_path == fake_dp / "sys_jobs.dat"
    assert svc.config_path.is_file()

    z_cfg = ZaloVaultConfig(
        zalo_data_dir=str(tmp_path / "CustomZaloData"),
        zalo_pc_dir=str(tmp_path / "CustomZaloPC"),
        zalo_received_dir=str(tmp_path / "CustomZaloRecv"),
        anti_sync_shield_enabled=False,
    )
    updated = svc.sync_zalo_paths_from_config(z_cfg)
    assert str(tmp_path / "CustomZaloData") in updated.source_paths
    assert str(tmp_path / "CustomZaloPC") in updated.source_paths
    assert str(tmp_path / "CustomZaloRecv") in updated.source_paths
    assert updated.enable_anti_sync_shield is False

    assert MultiVaultService.get_disk_free_bytes(tmp_path / "nonexistent" / "file.dat") > 0

