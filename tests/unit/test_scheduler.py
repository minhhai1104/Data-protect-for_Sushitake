"""Unit tests for BackupScheduler with Zero-Touch scheduling, WoL, and Exponential Backoff."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from src.domain.enums import ScheduleType
from src.domain.exceptions import NasConnectionError
from src.domain.models import BackupJob, NasProfile, ProtocolType, ScheduleConfig
from src.domain.protocols import CatalogRepository
from src.services.scheduler import BackupScheduler


@pytest.fixture
def sample_profile():
    """Fixture providing a sample NasProfile with MAC address."""
    return NasProfile(
        profile_id="prof_synology_01",
        name="Home Synology DS920+",
        protocol=ProtocolType.SMB,
        host="192.168.1.50",
        port=445,
        username="admin_backup",
        credential_key="syno_key",
        share_or_root="Backups",
        mac_address="00:11:32:AA:BB:CC",
    )


@pytest.fixture
def mock_repo(sample_profile):
    """Fixture providing a mock CatalogRepository."""
    repo = MagicMock(spec=CatalogRepository)
    repo.get_profile.return_value = sample_profile
    return repo


# ============================================================================
# 1. Next Run Computation Tests
# ============================================================================

@pytest.mark.unit
def test_compute_next_run_manual_or_disabled():
    """Test MANUAL or disabled jobs return None for next run."""
    job_manual = BackupJob(
        job_id="job_man",
        name="Manual Job",
        nas_profile_id="prof_01",
        folder_mappings=(),
        schedule_config=ScheduleConfig(schedule_type=ScheduleType.MANUAL),
    )
    assert BackupScheduler.compute_next_run(job_manual) is None

    job_disabled = BackupJob(
        job_id="job_dis",
        name="Disabled Job",
        nas_profile_id="prof_01",
        folder_mappings=(),
        enabled=False,
        schedule_config=ScheduleConfig(schedule_type=ScheduleType.DAILY),
    )
    assert BackupScheduler.compute_next_run(job_disabled) is None


@pytest.mark.unit
def test_compute_next_run_interval():
    """Test INTERVAL schedule adds configured interval_minutes."""
    base_time = datetime(2026, 11, 10, 10, 0, 0, tzinfo=UTC)
    job = BackupJob(
        job_id="job_interval",
        name="Interval Job",
        nas_profile_id="prof_01",
        folder_mappings=(),
        schedule_config=ScheduleConfig(
            schedule_type=ScheduleType.INTERVAL,
            interval_minutes=45,
        ),
    )
    next_run = BackupScheduler.compute_next_run(job, from_time=base_time)
    assert next_run == base_time + timedelta(minutes=45)


@pytest.mark.unit
def test_compute_next_run_daily():
    """Test DAILY schedule schedules for today if before time_of_day, else tomorrow."""
    # Case 1: Before 22:00 today -> scheduled for 22:00 today
    ref_morning = datetime(2026, 11, 10, 9, 30, 0, tzinfo=UTC)
    job = BackupJob(
        job_id="job_daily",
        name="Daily Job",
        nas_profile_id="prof_01",
        folder_mappings=(),
        schedule_config=ScheduleConfig(
            schedule_type=ScheduleType.DAILY,
            time_of_day="22:00",
        ),
    )
    next_run = BackupScheduler.compute_next_run(job, from_time=ref_morning)
    assert next_run == datetime(2026, 11, 10, 22, 0, 0, tzinfo=UTC)

    # Case 2: After 22:00 today -> scheduled for 22:00 tomorrow
    ref_night = datetime(2026, 11, 10, 22, 30, 0, tzinfo=UTC)
    next_run_tomorrow = BackupScheduler.compute_next_run(job, from_time=ref_night)
    assert next_run_tomorrow == datetime(2026, 11, 11, 22, 0, 0, tzinfo=UTC)


@pytest.mark.unit
def test_compute_next_run_weekly():
    """Test WEEKLY schedule finds the nearest matching weekday."""
    # 2026-11-10 is a Tuesday (weekday 1)
    ref_time = datetime(2026, 11, 10, 10, 0, 0, tzinfo=UTC)
    # Target: Friday (weekday 4) at 18:00
    job = BackupJob(
        job_id="job_weekly",
        name="Weekly Job",
        nas_profile_id="prof_01",
        folder_mappings=(),
        schedule_config=ScheduleConfig(
            schedule_type=ScheduleType.WEEKLY,
            time_of_day="18:00",
            days_of_week=(4,),  # Friday
        ),
    )
    next_run = BackupScheduler.compute_next_run(job, from_time=ref_time)
    assert next_run.date().weekday() == 4
    assert next_run.hour == 18
    assert next_run.minute == 0


# ============================================================================
# 2. Missed-Run Catch-up Tests
# ============================================================================

@pytest.mark.unit
def test_check_missed_runs_catchup():
    """Test detection of missed runs when PC was off during scheduled execution."""
    # PC was last run on 2026-11-09 20:00. Now is 2026-11-10 10:00.
    # Daily job was scheduled for 22:00 daily.
    # Therefore, 2026-11-09 22:00 was MISSED.
    last_run = datetime(2026, 11, 9, 20, 0, 0, tzinfo=UTC)
    current_time = datetime(2026, 11, 10, 10, 0, 0, tzinfo=UTC)

    job_catchup = BackupJob(
        job_id="job_missed",
        name="Missed Job",
        nas_profile_id="prof_01",
        folder_mappings=(),
        last_run_at=last_run,
        schedule_config=ScheduleConfig(
            schedule_type=ScheduleType.DAILY,
            time_of_day="22:00",
            missed_run_catchup=True,
        ),
    )

    job_no_catchup = BackupJob(
        job_id="job_ignored",
        name="No Catchup Job",
        nas_profile_id="prof_01",
        folder_mappings=(),
        last_run_at=last_run,
        schedule_config=ScheduleConfig(
            schedule_type=ScheduleType.DAILY,
            time_of_day="22:00",
            missed_run_catchup=False,
        ),
    )

    scheduler = BackupScheduler()
    scheduler.register_job(job_catchup)
    scheduler.register_job(job_no_catchup)

    missed = scheduler.check_missed_runs(current_time=current_time)
    assert len(missed) == 1
    assert missed[0].job_id == "job_missed"


# ============================================================================
# 3. Wake-on-LAN Integration Tests
# ============================================================================

@pytest.mark.unit
def test_execute_job_sends_wol_when_configured(sample_profile, mock_repo):
    """Test WoL Magic Packet is dispatched before job runs when configured."""
    job = BackupJob(
        job_id="job_wol",
        name="WoL Backup Job",
        nas_profile_id="prof_synology_01",
        folder_mappings=(),
        schedule_config=ScheduleConfig(
            wake_on_lan_before_run=True,
        ),
    )

    mock_wol = MagicMock(return_value=True)
    mock_executor = MagicMock(return_value="BACKUP_OK")
    mock_sleeper = MagicMock()

    scheduler = BackupScheduler(
        catalog_repo=mock_repo,
        job_executor=mock_executor,
        wol_sender=mock_wol,
        sleeper=mock_sleeper,
        wol_wait_seconds=2.0,
    )

    result = scheduler.execute_job_with_retry(job)

    assert result == "BACKUP_OK"
    mock_wol.assert_called_once_with("00:11:32:AA:BB:CC")
    mock_sleeper.assert_called_once_with(2.0)
    mock_executor.assert_called_once_with(job)


# ============================================================================
# 4. Exponential Backoff Retry Tests
# ============================================================================

@pytest.mark.unit
def test_execute_job_retry_exponential_backoff_success(sample_profile, mock_repo):
    """Test retry with exponential delays when NasConnectionError occurs."""
    job = BackupJob(
        job_id="job_retry",
        name="Retry Job",
        nas_profile_id="prof_synology_01",
        folder_mappings=(),
        schedule_config=ScheduleConfig(
            max_retries=3,
            retry_backoff_sec=5,
            wake_on_lan_before_run=False,
        ),
    )

    # Fail twice with NasConnectionError, then succeed
    mock_executor = MagicMock()
    mock_executor.side_effect = [
        NasConnectionError("Network timeout 1"),
        NasConnectionError("Network timeout 2"),
        "BACKUP_RECOVERED_OK",
    ]
    mock_sleeper = MagicMock()

    scheduler = BackupScheduler(
        catalog_repo=mock_repo,
        job_executor=mock_executor,
        sleeper=mock_sleeper,
    )

    result = scheduler.execute_job_with_retry(job)

    assert result == "BACKUP_RECOVERED_OK"
    assert mock_executor.call_count == 3
    # Check exponential backoff delays:
    # Attempt 1 failed: wait 5 * 2^0 = 5.0
    # Attempt 2 failed: wait 5 * 2^1 = 10.0
    assert mock_sleeper.call_count == 2
    mock_sleeper.assert_any_call(5.0)
    mock_sleeper.assert_any_call(10.0)


@pytest.mark.unit
def test_execute_job_retry_exhausted_raises(sample_profile, mock_repo):
    """Test that exhausting max_retries re-raises NasConnectionError."""
    job = BackupJob(
        job_id="job_fail",
        name="Failing Job",
        nas_profile_id="prof_synology_01",
        folder_mappings=(),
        schedule_config=ScheduleConfig(
            max_retries=2,
            retry_backoff_sec=2,
            wake_on_lan_before_run=False,
        ),
    )

    mock_executor = MagicMock(side_effect=NasConnectionError("Permanent NAS down"))
    mock_sleeper = MagicMock()

    scheduler = BackupScheduler(
        catalog_repo=mock_repo,
        job_executor=mock_executor,
        sleeper=mock_sleeper,
    )

    with pytest.raises(NasConnectionError):
        scheduler.execute_job_with_retry(job)

    # Initial run + 2 retries = 3 calls
    assert mock_executor.call_count == 3
    assert mock_sleeper.call_count == 2


# ============================================================================
# 5. Periodic Tick & Lifecycle Tests
# ============================================================================

@pytest.mark.unit
def test_scheduler_tick_triggers_due_job():
    """Test that scheduler tick triggers a job whose scheduled time has arrived."""
    due_time = datetime(2026, 11, 10, 10, 0, 0, tzinfo=UTC)
    job = BackupJob(
        job_id="job_due",
        name="Due Job",
        nas_profile_id="prof_01",
        folder_mappings=(),
        schedule_config=ScheduleConfig(
            schedule_type=ScheduleType.DAILY,
            time_of_day="10:00",
        ),
    )

    mock_executor = MagicMock(return_value="OK")
    scheduler = BackupScheduler(job_executor=mock_executor)
    scheduler.register_job(job, now=due_time - timedelta(minutes=5))

    triggered = scheduler.tick(current_time=due_time)

    assert "job_due" in triggered
    mock_executor.assert_called_once_with(job)


@pytest.mark.unit
def test_scheduler_start_and_stop():
    """Test starting and stopping scheduler daemon loop cleanly."""
    scheduler = BackupScheduler()
    scheduler.start(poll_interval_sec=0.1)
    assert scheduler._thread is not None
    assert scheduler._thread.is_alive()

    scheduler.stop()
    assert scheduler._thread is None
