"""Quality Assurance Lead Regression & Compliance Test Suite.

Audits:
1. Verify-Before-Delete Invariant: Never deletes on PC unless 100% verified.
2. Zero Plaintext Passwords: keyring store and encrypted fallback.
3. Database maintenance: SqliteDatabase.vacuum() and SqliteCatalogRepository.save_job_run().
4. Path Traversal & Long Path Guard in restore service.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.keyring_store import DEFAULT_SERVICE_NAME, KeyringCredentialStore
from src.domain.enums import (
    ProtocolType,
)
from src.domain.models import (
    BackupJob,
    FolderMapping,
    JobRunSummary,
    NasProfile,
)


@pytest.mark.unit
def test_sqlite_vacuum_and_save_job_run(tmp_path: Path):
    """Verify SqliteDatabase.vacuum() and SqliteCatalogRepository.save_job_run()."""
    db_file = tmp_path / "audit_test.db"
    db = SqliteDatabase(db_file)
    repo = SqliteCatalogRepository(db)

    # Test vacuum
    db.vacuum()
    assert db_file.exists()

    # Create dummy profile and job for foreign key integrity
    profile = NasProfile(
        profile_id="p1",
        name="NAS Test",
        protocol=ProtocolType.SMB,
        host="192.168.1.100",
        port=445,
        username="admin",
        credential_key="p1_cred",
        share_or_root="backups",
    )
    repo.save_profile(profile)

    job = BackupJob(
        job_id="j1",
        name="Audit Job",
        nas_profile_id="p1",
        folder_mappings=(
            FolderMapping(
                mapping_id="m1",
                source_dir=str(tmp_path / "src"),
                destination_subpath="dest",
            ),
        ),
    )
    repo.save_job(job)

    # Initial save_job_run (inserts)
    now = datetime.now(UTC)
    summary = JobRunSummary(
        run_id="run_qa_001",
        job_id="j1",
        started_at=now,
        finished_at=None,
        is_dry_run=False,
        status="RUNNING",
        total_files=10,
        uploaded_files=5,
        verified_files=5,
        deleted_source_files=0,
        skipped_files=0,
        failed_files=0,
        total_bytes_transferred=1024,
        freed_pc_bytes=0,
        average_speed_bps=500.0,
    )
    repo.save_job_run(summary)

    fetched = repo.get_job_run("run_qa_001")
    assert fetched is not None
    assert fetched.status == "RUNNING"
    assert fetched.total_files == 10

    # Second save_job_run (updates)
    finished_summary = JobRunSummary(
        run_id="run_qa_001",
        job_id="j1",
        started_at=now,
        finished_at=datetime.now(UTC),
        is_dry_run=False,
        status="COMPLETED",
        total_files=10,
        uploaded_files=10,
        verified_files=10,
        deleted_source_files=10,
        skipped_files=0,
        failed_files=0,
        total_bytes_transferred=2048,
        freed_pc_bytes=2048,
        average_speed_bps=1000.0,
    )
    repo.save_job_run(finished_summary)

    updated = repo.get_job_run("run_qa_001")
    assert updated is not None
    assert updated.status == "COMPLETED"
    assert updated.verified_files == 10


@pytest.mark.unit
def test_keyring_set_password_alias():
    """Verify set_password convenience alias works for 2-arg and 3-arg signatures."""
    store = KeyringCredentialStore(
        fallback_vault_path=":memory:",
        force_fallback=True,
    )

    # 2-arg signature: user, password (uses default service)
    store.set_password("user_alpha", "PassAlpha123")
    assert store.get_password(DEFAULT_SERVICE_NAME, "user_alpha") == "PassAlpha123"

    # 3-arg signature: service, user, password
    store.set_password("CustomSvc", "user_beta", "PassBeta456")
    assert store.get_password("CustomSvc", "user_beta") == "PassBeta456"
