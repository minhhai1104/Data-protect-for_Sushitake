"""Tests for MultiVaultWorkerThread & AsyncTaskRunner (v3.0 background execution)."""

from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.hardware_key import get_or_create_recovery_key
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.domain.enums import JobLockStatus, UIState
from src.domain.models import (
    MultiVaultJobReport,
    ProgressEvent,
    ProtectedVaultJob,
    TailscaleStatus,
    ZaloVaultConfig,
)
from src.services.multi_vault_service import MultiVaultService
from src.ui.workers.multi_vault_worker import (
    AsyncTaskResult,
    AsyncTaskRunner,
    MultiVaultWorkerThread,
    RecoveryUnlockResult,
    VaultSnapshotEvent,
)


def _drain_queue(q: queue.Queue[Any]) -> list[Any]:
    items: list[Any] = []
    while not q.empty():
        items.append(q.get_nowait())
    return items


def test_worker_lock_and_unlock_job_emits_progress_and_report(tmp_path: Path) -> None:
    src_dir = tmp_path / "docs"
    src_dir.mkdir()
    # Create a large enough payload so progress callback emits at least once
    (src_dir / "report.txt").write_text("DATA_PROTECT_V3_" * 2048, encoding="utf-8")
    (src_dir / "sub").mkdir()
    (src_dir / "sub" / "notes.md").write_text("Ghi chú tiếng Việt có dấu", encoding="utf-8")

    vault_path = tmp_path / "docs_vault.dat"
    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    job = ProtectedVaultJob(
        job_id="job_docs",
        name="Tài Liệu Công Ty",
        source_paths=(str(src_dir),),
        vault_file_path=str(vault_path),
        wipe_source_after_lock=True,
        keep_empty_skeleton=True,
    )
    svc.save_job(job)

    # 1. LOCK_JOB
    lock_q: queue.Queue[Any] = queue.Queue()
    w_lock = MultiVaultWorkerThread(
        event_queue=lock_q,
        service=svc,
        action="LOCK_JOB",
        job_id="job_docs",
    )
    w_lock.start()
    w_lock.join(timeout=10.0)
    assert not w_lock.is_alive()

    lock_events = _drain_queue(lock_q)
    progress_events = [e for e in lock_events if isinstance(e, ProgressEvent)]
    reports = [e for e in lock_events if isinstance(e, MultiVaultJobReport)]

    assert len(progress_events) >= 1
    assert all(e.ui_state == UIState.RUNNING for e in progress_events)
    assert len(reports) == 1
    assert reports[0].operation == "LOCK"
    assert reports[0].success is True
    assert reports[0].total_files == 2
    assert reports[0].job_results == {"job_docs": True}
    assert vault_path.is_file()
    assert not (src_dir / "report.txt").exists()

    # 2. UNLOCK_JOB
    unlock_q: queue.Queue[Any] = queue.Queue()
    w_unlock = MultiVaultWorkerThread(
        event_queue=unlock_q,
        service=svc,
        action="UNLOCK_JOB",
        job_id="job_docs",
    )
    w_unlock.start()
    w_unlock.join(timeout=10.0)
    assert not w_unlock.is_alive()

    unlock_events = _drain_queue(unlock_q)
    u_reports = [e for e in unlock_events if isinstance(e, MultiVaultJobReport)]
    assert len(u_reports) == 1
    assert u_reports[0].operation == "UNLOCK"
    assert u_reports[0].success is True
    assert u_reports[0].total_files == 2
    assert not vault_path.exists()
    assert (src_dir / "sub" / "notes.md").read_text(encoding="utf-8") == "Ghi chú tiếng Việt có dấu"


def test_worker_lock_all_unlock_all_and_panic_lock(tmp_path: Path) -> None:
    zalo_dir = tmp_path / "zalo_src"
    zalo_dir.mkdir()
    (zalo_dir / "chat.db").write_text("zalo chat", encoding="utf-8")

    doc_dir = tmp_path / "doc_src"
    doc_dir.mkdir()
    (doc_dir / "contract.txt").write_text("hop dong", encoding="utf-8")

    zalo_vault = tmp_path / "sys32cache.dat"
    doc_vault = tmp_path / "contract.dat"

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_zalo_default",
            name="Zalo Security Vault",
            source_paths=(str(zalo_dir),),
            vault_file_path=str(zalo_vault),
            associated_processes=("Zalo.exe",),
            icon_type="zalo",
            is_selected=True,
        )
    )
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_doc",
            name="Contract Docs",
            source_paths=(str(doc_dir),),
            vault_file_path=str(doc_vault),
            is_selected=True,
        )
    )

    with (
        patch("src.services.multi_vault_service.terminate_zalo_processes"),
        patch("src.services.multi_vault_service.launch_zalo_app"),
        patch("src.services.multi_vault_service.enable_anti_sync_shield"),
        patch("src.services.multi_vault_service.disable_anti_sync_shield"),
        patch("src.services.zalo_vault_service.ZaloVaultService._wipe_windows_traces"),
        patch("src.adapters.system.nas_session_guard.sever_all_nas_sessions"),
    ):
        # 1. LOCK_ALL with exclude_zalo=True only locks job_doc
        q1: queue.Queue[Any] = queue.Queue()
        w1 = MultiVaultWorkerThread(
            event_queue=q1,
            service=svc,
            action="LOCK_ALL",
            exclude_zalo=True,
        )
        w1.start()
        w1.join(timeout=10.0)
        rep1 = [e for e in _drain_queue(q1) if isinstance(e, MultiVaultJobReport)][0]
        assert rep1.success is True
        assert rep1.job_results == {"job_doc": True}
        assert doc_vault.is_file()
        assert not zalo_vault.exists()

        # 2. PANIC_LOCK locks remaining Zalo + keeps job_doc safe
        q2: queue.Queue[Any] = queue.Queue()
        w2 = MultiVaultWorkerThread(event_queue=q2, service=svc, action="PANIC_LOCK")
        w2.start()
        w2.join(timeout=10.0)
        rep2 = [e for e in _drain_queue(q2) if isinstance(e, MultiVaultJobReport)][0]
        assert rep2.operation == "PANIC_LOCK"
        assert rep2.success is True
        assert zalo_vault.is_file()
        assert not (zalo_dir / "chat.db").exists()

        # 3. UNLOCK_ALL with exclude_zalo=True unlocks job_doc only
        q3: queue.Queue[Any] = queue.Queue()
        w3 = MultiVaultWorkerThread(
            event_queue=q3,
            service=svc,
            action="UNLOCK_ALL",
            exclude_zalo=True,
        )
        w3.start()
        w3.join(timeout=10.0)
        rep3 = [e for e in _drain_queue(q3) if isinstance(e, MultiVaultJobReport)][0]
        assert rep3.success is True
        assert rep3.job_results == {"job_doc": True}
        assert (doc_dir / "contract.txt").exists()
        assert zalo_vault.is_file()

        # 4. UNLOCK_ZALO unlocks job_zalo_default
        q4: queue.Queue[Any] = queue.Queue()
        w4 = MultiVaultWorkerThread(event_queue=q4, service=svc, action="UNLOCK_ZALO")
        w4.start()
        w4.join(timeout=10.0)
        rep4 = [e for e in _drain_queue(q4) if isinstance(e, MultiVaultJobReport)][0]
        assert rep4.operation == "UNLOCK_ZALO"
        assert rep4.success is True
        assert (zalo_dir / "chat.db").exists()


def test_worker_inspect_status_emits_vault_snapshot_event(tmp_path: Path) -> None:
    z_data = tmp_path / "ZaloData"
    z_pc = tmp_path / "ZaloPC"
    z_recv = tmp_path / "ZaloRecv"
    for d in (z_data, z_pc, z_recv):
        d.mkdir()
    (z_data / "db.sqlite").write_bytes(b"1234567890")
    (z_recv / "photo.png").write_bytes(b"PNG" * 20)

    custom_dir = tmp_path / "CustomData"
    custom_dir.mkdir()
    (custom_dir / "a.txt").write_text("hello", encoding="utf-8")

    db = SqliteDatabase(tmp_path / "snap.db")
    catalog = SqliteCatalogRepository(db)
    z_cfg = ZaloVaultConfig(
        zalo_data_dir=str(z_data),
        zalo_pc_dir=str(z_pc),
        zalo_received_dir=str(z_recv),
    )
    catalog.save_zalo_vault_config(z_cfg)

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.sync_zalo_paths_from_config(z_cfg)
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_custom",
            name="Custom",
            source_paths=(str(custom_dir),),
            vault_file_path=str(tmp_path / "custom.dat"),
        )
    )

    q: queue.Queue[Any] = queue.Queue()
    with patch(
        "src.services.zalo_vault_service.get_tailscale_status",
        return_value=TailscaleStatus(
            installed=True,
            backend_state="Running",
            is_connected=True,
            self_ip="100.80.1.2",
        ),
    ), patch(
        "src.adapters.system.process_ctl.list_running_zalo_processes",
        return_value=[],
    ):
        worker = MultiVaultWorkerThread(
            event_queue=q,
            service=svc,
            action="INSPECT_STATUS",
            zalo_config=z_cfg,
            catalog_repo=catalog,
        )
        worker.start()
        worker.join(timeout=10.0)

    events = _drain_queue(q)
    snapshots = [e for e in events if isinstance(e, VaultSnapshotEvent)]
    assert len(snapshots) == 1
    snap = snapshots[0]
    assert snap.disk_free_bytes > 0
    assert snap.zalo_status is not None
    assert snap.zalo_status.tailscale.is_connected is True
    assert snap.partition_stats["zalo_data"] == (True, 1, 10)
    assert snap.partition_stats["zalo_pc"] == (True, 0, 0)
    assert snap.partition_stats["zalo_received"] == (True, 1, 60)
    assert any(j.job_id == "job_custom" and j.file_count == 1 for j in snap.jobs)


def test_worker_recovery_decrypt_emits_result_success_and_failure(tmp_path: Path) -> None:
    src_dir = tmp_path / "rec_src"
    src_dir.mkdir()
    (src_dir / "secret.txt").write_text("Khôi phục bằng Slot 2", encoding="utf-8")
    vault_path = tmp_path / "rec_vault.dat"

    store = KeyringCredentialStore(fallback_vault_path=":memory:", force_fallback=True)
    rk = get_or_create_recovery_key(credential_store=store)

    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_rec",
            name="Recovery Job",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
        )
    )
    assert svc.lock_job("job_rec")[0] is True
    assert vault_path.is_file()

    # 1. Wrong recovery key -> RecoveryUnlockResult(ok=False)
    bad_q: queue.Queue[Any] = queue.Queue()
    bad_worker = MultiVaultWorkerThread(
        event_queue=bad_q,
        service=svc,
        action="RECOVERY_DECRYPT",
        vault_file_path=str(vault_path),
        recovery_key="DP-0000-0000-0000-0000-0000-0000",
        target_override_dir=str(tmp_path / "bad_out"),
    )
    bad_worker.start()
    bad_worker.join(timeout=10.0)
    bad_res = [e for e in _drain_queue(bad_q) if isinstance(e, RecoveryUnlockResult)][0]
    assert bad_res.ok is False
    assert bad_res.restored_count == 0

    # 2. Valid recovery key -> RecoveryUnlockResult(ok=True)
    out_dir = tmp_path / "good_out"
    ok_q: queue.Queue[Any] = queue.Queue()
    ok_worker = MultiVaultWorkerThread(
        event_queue=ok_q,
        service=svc,
        action="RECOVERY_DECRYPT",
        vault_file_path=str(vault_path),
        recovery_key=rk,
        target_override_dir=str(out_dir),
    )
    ok_worker.start()
    ok_worker.join(timeout=10.0)
    ok_res = [e for e in _drain_queue(ok_q) if isinstance(e, RecoveryUnlockResult)][0]
    assert ok_res.ok is True
    assert ok_res.restored_count == 1
    assert (out_dir / "secret.txt").read_text(encoding="utf-8") == "Khôi phục bằng Slot 2"


def test_worker_cancel_event_aborts_cleanly_without_deleting_sources(tmp_path: Path) -> None:
    src_dir = tmp_path / "cancel_src"
    src_dir.mkdir()
    for i in range(6):
        (src_dir / f"doc_{i}.txt").write_text("Cancel safety payload " * 100, encoding="utf-8")

    vault_path = tmp_path / "cancel_vault.dat"
    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    svc.save_job(
        ProtectedVaultJob(
            job_id="job_cancel",
            name="Cancel Job",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
        )
    )

    started = threading.Event()
    original_lock = svc.lock_job

    def slow_lock(job_id: str, **kwargs: Any) -> tuple[bool, str]:
        started.set()
        cancel_ev = kwargs.get("cancel_event")
        for _ in range(40):
            if cancel_ev is not None and cancel_ev.is_set():
                return original_lock(job_id, **kwargs)
            time.sleep(0.02)
        return original_lock(job_id, **kwargs)

    q: queue.Queue[Any] = queue.Queue()
    with patch.object(svc, "lock_job", side_effect=slow_lock):
        worker = MultiVaultWorkerThread(
            event_queue=q,
            service=svc,
            action="LOCK_JOB",
            job_id="job_cancel",
        )
        worker.start()
        assert started.wait(timeout=3.0)
        worker.cancel()
        assert worker.is_cancelled is True
        worker.join(timeout=5.0)
        assert not worker.is_alive()

    reports = [e for e in _drain_queue(q) if isinstance(e, MultiVaultJobReport)]
    assert len(reports) == 1
    assert reports[0].success is False
    assert not vault_path.exists()
    assert svc.get_job("job_cancel").status == JobLockStatus.UNLOCKED  # type: ignore[union-attr]
    for i in range(6):
        assert (src_dir / f"doc_{i}.txt").is_file()


def test_worker_unsupported_action_and_async_task_runner(tmp_path: Path) -> None:
    svc = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    q: queue.Queue[Any] = queue.Queue()

    bad_worker = MultiVaultWorkerThread(event_queue=q, service=svc, action="UNKNOWN_OP")
    bad_worker.start()
    bad_worker.join(timeout=5.0)
    reports = [e for e in _drain_queue(q) if isinstance(e, MultiVaultJobReport)]
    assert len(reports) == 1
    assert reports[0].success is False
    assert "Unsupported worker action" in (reports[0].error_message or "")

    # AsyncTaskRunner tuple, direct AsyncTaskResult, plain value, and exception
    async_q: queue.Queue[Any] = queue.Queue()
    runners = [
        AsyncTaskRunner(async_q, "t_tuple", lambda: (True, {"n": 1}, "OK tuple")),
        AsyncTaskRunner(
            async_q,
            "t_result",
            lambda: AsyncTaskResult(task_name="t_result", ok=True, payload=[1, 2], message="Done"),
        ),
        AsyncTaskRunner(async_q, "t_plain", lambda: "plain_val"),
        AsyncTaskRunner(async_q, "t_err", lambda: (_ for _ in ()).throw(RuntimeError("boom"))),
    ]
    for r in runners:
        r.start()
    for r in runners:
        r.join(timeout=5.0)
        assert not r.is_alive()

    results = {res.task_name: res for res in _drain_queue(async_q) if isinstance(res, AsyncTaskResult)}
    assert results["t_tuple"].ok is True and results["t_tuple"].payload == {"n": 1}
    assert results["t_result"].ok is True and results["t_result"].payload == [1, 2]
    assert results["t_plain"].ok is True and results["t_plain"].payload == "plain_val"
    assert results["t_err"].ok is False and "boom" in results["t_err"].message
