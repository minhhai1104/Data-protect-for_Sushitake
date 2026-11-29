"""Backup Scheduler Service with Zero-Touch scheduling, Wake-on-LAN, and Exponential Retry.

Strictly complies with docs/ARCHITECTURE_CONTRACT.md section 1 & 2:
- Supports MANUAL, DAILY, WEEKLY, and INTERVAL schedule policies.
- Automatically catches up on missed runs after PC boot (missed_run_catchup).
- Dispatches Wake-on-LAN Magic Packet to Synology NAS before backup execution.
- Handles NAS connectivity drops (NasConnectionError) with Exponential Backoff retry.
- Lightweight, self-contained Python threading loop with zero mandatory external daemon dependencies.
"""

import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from datetime import time as dt_time
from typing import Any

from src.adapters.system.wol import send_wake_on_lan
from src.domain.enums import ScheduleType
from src.domain.exceptions import NasConnectionError
from src.domain.models import BackupJob, NasProfile
from src.domain.protocols import CatalogRepository

logger = logging.getLogger(__name__)

JobExecutor = Callable[[BackupJob], Any]
WolSender = Callable[[str], bool]
Sleeper = Callable[[float], None]


class BackupScheduler:
    """Manages scheduled automatic backup executions, catch-up runs, and network retries."""

    def __init__(
        self,
        catalog_repo: CatalogRepository | None = None,
        job_executor: JobExecutor | None = None,
        wol_sender: WolSender | None = None,
        sleeper: Sleeper | None = None,
        wol_wait_seconds: float = 3.0,
    ) -> None:
        """Initialize the Backup Scheduler.

        Args:
            catalog_repo: Database repository to query profiles and jobs.
            job_executor: Callable that executes a BackupJob when triggered.
            wol_sender: Callable used to transmit Wake-on-LAN packets (defaults to send_wake_on_lan).
            sleeper: Callable used for backoff delays (defaults to time.sleep).
            wol_wait_seconds: Grace period in seconds to let NAS wake up before connection.
        """
        self.catalog_repo = catalog_repo
        self.job_executor = job_executor
        self.wol_sender = wol_sender or send_wake_on_lan
        self.sleeper = sleeper or time.sleep
        self.wol_wait_seconds = wol_wait_seconds

        self._in_memory_jobs: dict[str, BackupJob] = {}
        self._next_runs: dict[str, datetime] = {}
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ========================================================================
    # Job Registration & Query
    # ========================================================================

    def register_job(self, job: BackupJob, now: datetime | None = None) -> None:
        """Register or update a backup job in the scheduler."""
        with self._lock:
            self._in_memory_jobs[job.job_id] = job
            ref_time = now or datetime.now(UTC)
            next_run = self.compute_next_run(job, from_time=ref_time)
            if next_run:
                self._next_runs[job.job_id] = next_run
            else:
                self._next_runs.pop(job.job_id, None)

    def unregister_job(self, job_id: str) -> None:
        """Remove a job from the scheduler."""
        with self._lock:
            self._in_memory_jobs.pop(job_id, None)
            self._next_runs.pop(job_id, None)

    def get_all_jobs(self) -> list[BackupJob]:
        """Return all managed jobs, preferring database catalog if available."""
        if self.catalog_repo:
            try:
                db_jobs = self.catalog_repo.list_jobs()
                if db_jobs:
                    return db_jobs
            except Exception as exc:
                logger.warning("Failed to fetch jobs from catalog_repo: %s", exc)
        with self._lock:
            return list(self._in_memory_jobs.values())

    def get_next_run(self, job_id: str) -> datetime | None:
        """Return the next scheduled run timestamp for the specified job."""
        with self._lock:
            return self._next_runs.get(job_id)

    # ========================================================================
    # Next Run Calculation
    # ========================================================================

    @staticmethod
    def compute_next_run(
        job: BackupJob,
        from_time: datetime | None = None,
    ) -> datetime | None:
        """Calculate the next scheduled execution datetime for a BackupJob.

        Args:
            job: BackupJob configuration.
            from_time: Base reference datetime (defaults to current UTC time).

        Returns:
            Next execution datetime or None if manual or disabled.
        """
        if not job.enabled:
            return None

        sched = job.schedule_config
        if sched.schedule_type == ScheduleType.MANUAL:
            return None

        ref = from_time or datetime.now(UTC)

        # 1. Interval Schedule
        if sched.schedule_type == ScheduleType.INTERVAL:
            interval_delta = timedelta(minutes=max(1, sched.interval_minutes))
            if job.last_run_at:
                # Align to previous run time if timezone matches, or make comparable
                base = job.last_run_at
                if base.tzinfo is None and ref.tzinfo is not None:
                    base = base.replace(tzinfo=UTC)
                elif base.tzinfo is not None and ref.tzinfo is None:
                    ref = ref.replace(tzinfo=UTC)

                next_run = base + interval_delta
                while next_run <= ref:
                    next_run += interval_delta
                return next_run
            return ref + interval_delta

        # Parse target daily time (HH:MM)
        target_hour = 22
        target_minute = 0
        try:
            parts = sched.time_of_day.split(":")
            target_hour = int(parts[0])
            target_minute = int(parts[1])
        except (ValueError, IndexError):
            logger.warning("Invalid time_of_day '%s', defaulting to 22:00", sched.time_of_day)

        target_time = dt_time(hour=target_hour, minute=target_minute, tzinfo=ref.tzinfo)

        # 2. Daily Schedule
        if sched.schedule_type == ScheduleType.DAILY:
            candidate = datetime.combine(ref.date(), target_time)
            if candidate <= ref:
                candidate += timedelta(days=1)
            return candidate

        # 3. Weekly Schedule
        if sched.schedule_type == ScheduleType.WEEKLY:
            allowed_days = set(sched.days_of_week)
            if not allowed_days:
                allowed_days = {0, 1, 2, 3, 4, 5, 6}

            # Check next 8 days for the earliest matching day
            for day_offset in range(8):
                candidate_date = ref.date() + timedelta(days=day_offset)
                if candidate_date.weekday() in allowed_days:
                    candidate = datetime.combine(candidate_date, target_time)
                    if candidate > ref:
                        return candidate

            # Fallback 7 days ahead
            return datetime.combine(ref.date() + timedelta(days=7), target_time)

        return None

    # ========================================================================
    # Missed-Run Catch-up (Zero-Touch Boot Verification)
    # ========================================================================

    def check_missed_runs(
        self,
        current_time: datetime | None = None,
    ) -> list[BackupJob]:
        """Detect jobs whose scheduled runs were missed while PC was offline/asleep.

        A job qualifies as a missed run if:
        1. It is enabled.
        2. Its schedule_type is not MANUAL.
        3. Its missed_run_catchup configuration is True.
        4. At least one scheduled execution time falls between job.last_run_at and current_time.

        Args:
            current_time: Current evaluation datetime (defaults to current UTC time).

        Returns:
            List of BackupJob instances that need immediate catch-up execution.
        """
        now = current_time or datetime.now(UTC)
        jobs = self.get_all_jobs()
        missed: list[BackupJob] = []

        for job in jobs:
            if not job.enabled:
                continue
            cfg = job.schedule_config
            if cfg.schedule_type == ScheduleType.MANUAL or not cfg.missed_run_catchup:
                continue

            last_run = job.last_run_at
            if last_run is None:
                # If never run before, check if a scheduled time has already passed today
                if cfg.schedule_type in (ScheduleType.DAILY, ScheduleType.WEEKLY):
                    scheduled_today = self._get_day_target_datetime(job, now.date(), now.tzinfo)
                    if scheduled_today and scheduled_today < now:
                        missed.append(job)
                continue

            # Ensure timezones are comparable
            if last_run.tzinfo is None and now.tzinfo is not None:
                last_run = last_run.replace(tzinfo=UTC)
            elif last_run.tzinfo is not None and now.tzinfo is None:
                now = now.replace(tzinfo=UTC)

            # Evaluate based on schedule type
            if cfg.schedule_type == ScheduleType.INTERVAL:
                interval_delta = timedelta(minutes=max(1, cfg.interval_minutes))
                if now - last_run >= interval_delta:
                    missed.append(job)

            elif cfg.schedule_type == ScheduleType.DAILY:
                # Check each day between last_run and now
                cur_date = last_run.date()
                while cur_date <= now.date():
                    sched_dt = self._get_day_target_datetime(job, cur_date, now.tzinfo)
                    if sched_dt and last_run < sched_dt < now:
                        missed.append(job)
                        break
                    cur_date += timedelta(days=1)

            elif cfg.schedule_type == ScheduleType.WEEKLY:
                allowed_days = set(cfg.days_of_week)
                cur_date = last_run.date()
                while cur_date <= now.date():
                    if cur_date.weekday() in allowed_days:
                        sched_dt = self._get_day_target_datetime(job, cur_date, now.tzinfo)
                        if sched_dt and last_run < sched_dt < now:
                            missed.append(job)
                            break
                    cur_date += timedelta(days=1)

        return missed

    @staticmethod
    def _get_day_target_datetime(
        job: BackupJob,
        target_date: Any,
        tz: tzinfo | None = None,
    ) -> datetime | None:
        """Helper to get exact scheduled datetime for a given date."""
        try:
            parts = job.schedule_config.time_of_day.split(":")
            h, m = int(parts[0]), int(parts[1])
            return datetime.combine(target_date, dt_time(h, m, tzinfo=tz))
        except (ValueError, IndexError):
            return None

    # ========================================================================
    # Execution with Wake-on-LAN and Exponential Backoff Retry
    # ========================================================================

    def execute_job_with_retry(
        self,
        job: BackupJob,
        profile: NasProfile | None = None,
        executor: JobExecutor | None = None,
    ) -> Any:
        """Execute a BackupJob with pre-execution Wake-on-LAN and Exponential Backoff.

        If NasConnectionError occurs, automatically retries up to job.schedule_config.max_retries
        with exponential backoff delay (retry_backoff_sec * 2^attempt).

        Args:
            job: The BackupJob to execute.
            profile: Optional NasProfile (retrieved from catalog_repo if not provided).
            executor: Custom execution callable override (defaults to self.job_executor).

        Returns:
            The return value of the successful executor invocation.

        Raises:
            NasConnectionError: If all retry attempts are exhausted.
            Exception: Any other unexpected error raised by the executor.
        """
        run_fn = executor or self.job_executor
        if run_fn is None:
            raise RuntimeError("No job_executor configured for BackupScheduler.")

        # Resolve NAS Profile
        nas_prof = profile
        if nas_prof is None and self.catalog_repo:
            nas_prof = self.catalog_repo.get_profile(job.nas_profile_id)

        # Step 1: Pre-execution Wake-on-LAN
        if job.schedule_config.wake_on_lan_before_run:
            if nas_prof and nas_prof.mac_address:
                logger.info(
                    "Sending Wake-on-LAN packet to NAS %s (MAC: %s) before job '%s'",
                    nas_prof.name,
                    nas_prof.mac_address,
                    job.name,
                )
                self.wol_sender(nas_prof.mac_address)
                if self.wol_wait_seconds > 0:
                    self.sleeper(self.wol_wait_seconds)
            else:
                logger.warning(
                    "wake_on_lan_before_run enabled for job '%s', but no MAC address configured in profile.",
                    job.name,
                )

        # Step 2: Execution with Exponential Backoff
        max_retries = max(0, job.schedule_config.max_retries)
        base_backoff = max(1, job.schedule_config.retry_backoff_sec)
        attempt = 0

        while True:
            try:
                logger.info("Executing job '%s' (attempt %d/%d)", job.name, attempt + 1, max_retries + 1)
                result = run_fn(job)
                return result
            except NasConnectionError as conn_err:
                attempt += 1
                if attempt > max_retries:
                    logger.error(
                        "Job '%s' failed after %d retries due to NAS connection error: %s",
                        job.name,
                        max_retries,
                        conn_err,
                    )
                    raise

                wait_sec = base_backoff * (2 ** (attempt - 1))
                logger.warning(
                    "NAS connection error on job '%s': %s. Retrying in %ds (attempt %d/%d)...",
                    job.name,
                    conn_err,
                    wait_sec,
                    attempt,
                    max_retries,
                )
                self.sleeper(float(wait_sec))

    # ========================================================================
    # Periodic Tick & Background Daemon Loop
    # ========================================================================

    def tick(self, current_time: datetime | None = None) -> list[str]:
        """Evaluate schedule state at current_time and trigger due jobs.

        Args:
            current_time: Time of evaluation (defaults to current UTC time).

        Returns:
            List of job_ids that were triggered during this tick.
        """
        now = current_time or datetime.now(UTC)
        triggered_jobs: list[str] = []

        jobs = self.get_all_jobs()
        for job in jobs:
            if not job.enabled or job.schedule_config.schedule_type == ScheduleType.MANUAL:
                continue

            next_run = self.compute_next_run(job, from_time=now)
            last_scheduled = self.get_next_run(job.job_id)

            # If this job was scheduled and its time has arrived
            should_run = False
            if last_scheduled and now >= last_scheduled or last_scheduled is None and next_run and (next_run - now).total_seconds() <= 1:
                should_run = True

            if should_run:
                triggered_jobs.append(job.job_id)
                logger.info("Scheduler triggered job '%s' (%s)", job.name, job.job_id)
                try:
                    if self.job_executor:
                        self.execute_job_with_retry(job)
                except Exception as exc:
                    logger.error("Error executing scheduled job '%s': %s", job.name, exc)

                # Re-compute next run after execution
                ref_after = now + timedelta(seconds=2)
                new_next = self.compute_next_run(job, from_time=ref_after)
                with self._lock:
                    if new_next:
                        self._next_runs[job.job_id] = new_next
            else:
                with self._lock:
                    if next_run:
                        self._next_runs[job.job_id] = next_run

        return triggered_jobs

    def start(self, poll_interval_sec: float = 15.0) -> None:
        """Start background daemon thread to periodically poll for due jobs."""
        if self._thread and self._thread.is_alive():
            logger.warning("BackupScheduler is already running.")
            return

        self._stop_event.clear()

        def _loop() -> None:
            logger.info("BackupScheduler background loop started (interval=%.1fs)", poll_interval_sec)
            while not self._stop_event.is_set():
                try:
                    self.tick()
                except Exception as exc:
                    logger.error("Unhandled exception in scheduler tick: %s", exc)
                self._stop_event.wait(timeout=poll_interval_sec)
            logger.info("BackupScheduler background loop terminated.")

        self._thread = threading.Thread(target=_loop, name="BackupSchedulerDaemon", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Signal background daemon loop to stop and join thread."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
            self._thread = None
            logger.info("BackupScheduler stopped.")
