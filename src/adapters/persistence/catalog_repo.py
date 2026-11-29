"""SQLite implementation of CatalogRepository protocol.

Provides thread-safe transactional persistence for NAS profiles, backup jobs,
folder mappings, job run histories, and file transfer logs according to
docs/ARCHITECTURE_CONTRACT.md section 6.
"""

import contextlib
import json
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from src.domain.enums import (
    CleanupMode,
    DestinationMode,
    FileTransferStatus,
    PostBackupAction,
    ProtocolType,
    ScheduleType,
)
from src.domain.models import (
    BackupJob,
    CleanupConfig,
    FilterRule,
    FolderMapping,
    JobRunSummary,
    NasProfile,
    NotificationConfig,
    PostActionConfig,
    ScheduleConfig,
    ZaloVaultConfig,
)
from src.domain.protocols import CatalogRepository

from .sqlite_db import SqliteDatabase


class SqliteCatalogRepository(CatalogRepository):
    """Catalog repository powered by SQLite with automatic schema migration."""

    def __init__(self, db: SqliteDatabase) -> None:
        self.db = db
        # Automatically ensure database schema is at current version
        self.db.run_migrations()

    # ==========================================
    # NAS Profile Operations
    # ==========================================

    def save_profile(self, profile: NasProfile) -> None:
        """Create or update a NAS connection profile."""
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO nas_profiles (
                    profile_id, name, protocol, host, port, username,
                    credential_key, share_or_root, mac_address, timeout_sec, passive_mode
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET
                    name = excluded.name,
                    protocol = excluded.protocol,
                    host = excluded.host,
                    port = excluded.port,
                    username = excluded.username,
                    credential_key = excluded.credential_key,
                    share_or_root = excluded.share_or_root,
                    mac_address = excluded.mac_address,
                    timeout_sec = excluded.timeout_sec,
                    passive_mode = excluded.passive_mode;
                """,
                (
                    profile.profile_id,
                    profile.name,
                    profile.protocol.value,
                    profile.host,
                    profile.port,
                    profile.username,
                    profile.credential_key,
                    profile.share_or_root,
                    profile.mac_address,
                    profile.timeout_sec,
                    1 if profile.passive_mode else 0,
                ),
            )

    def get_profile(self, profile_id: str) -> NasProfile | None:
        """Retrieve a NAS profile by its unique identifier."""
        with contextlib.closing(self.db.get_connection()) as conn:
            cursor = conn.execute(
                """
                SELECT profile_id, name, protocol, host, port, username,
                       credential_key, share_or_root, mac_address, timeout_sec, passive_mode
                FROM nas_profiles
                WHERE profile_id = ?;
                """,
                (profile_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            return self._row_to_profile(row)

    def list_profiles(self) -> list[NasProfile]:
        """Retrieve all registered NAS profiles."""
        with contextlib.closing(self.db.get_connection()) as conn:
            cursor = conn.execute(
                """
                SELECT profile_id, name, protocol, host, port, username,
                       credential_key, share_or_root, mac_address, timeout_sec, passive_mode
                FROM nas_profiles
                ORDER BY name ASC;
                """
            )
            return [self._row_to_profile(row) for row in cursor.fetchall()]

    def delete_profile(self, profile_id: str) -> bool:
        """Delete NAS profile. Returns False if referenced by jobs or not found."""
        try:
            with self.db.transaction() as conn:
                cursor = conn.execute(
                    "DELETE FROM nas_profiles WHERE profile_id = ?;",
                    (profile_id,),
                )
                return cursor.rowcount > 0
        except sqlite3.IntegrityError:
            # Foreign key constraint violation (e.g. active jobs reference this profile)
            return False

    def _row_to_profile(self, row: sqlite3.Row) -> NasProfile:
        return NasProfile(
            profile_id=row["profile_id"],
            name=row["name"],
            protocol=ProtocolType(row["protocol"]),
            host=row["host"],
            port=row["port"],
            username=row["username"],
            credential_key=row["credential_key"],
            share_or_root=row["share_or_root"],
            mac_address=row["mac_address"],
            timeout_sec=row["timeout_sec"],
            passive_mode=bool(row["passive_mode"]),
        )

    # ==========================================
    # Backup Job Operations
    # ==========================================

    def save_job(self, job: BackupJob) -> None:
        """Create or update a backup job along with its folder mappings."""
        config_data = {
            "destination_mode": job.destination_mode.value,
            "filter_rule": asdict(job.filter_rule),
            "cleanup_config": {
                "cleanup_mode": job.cleanup_config.cleanup_mode.value,
                "keep_folder_structure": job.cleanup_config.keep_folder_structure,
                "require_sha256_verification": job.cleanup_config.require_sha256_verification,
            },
            "schedule_config": {
                "schedule_type": job.schedule_config.schedule_type.value,
                "time_of_day": job.schedule_config.time_of_day,
                "days_of_week": list(job.schedule_config.days_of_week),
                "interval_minutes": job.schedule_config.interval_minutes,
                "missed_run_catchup": job.schedule_config.missed_run_catchup,
                "wake_on_lan_before_run": job.schedule_config.wake_on_lan_before_run,
                "max_retries": job.schedule_config.max_retries,
                "retry_backoff_sec": job.schedule_config.retry_backoff_sec,
                "register_windows_task": job.schedule_config.register_windows_task,
            },
            "post_action_config": {
                "action": job.post_action_config.action.value,
                "countdown_seconds": job.post_action_config.countdown_seconds,
                "only_on_success": job.post_action_config.only_on_success,
            },
            "notification_config": asdict(job.notification_config),
            "chunk_size_bytes": job.chunk_size_bytes,
        }
        config_json = json.dumps(config_data, ensure_ascii=False)
        last_run_str = job.last_run_at.isoformat() if job.last_run_at else None

        with self.db.transaction() as conn:
            # 1. Upsert backup_jobs row
            conn.execute(
                """
                INSERT INTO backup_jobs (
                    job_id, name, nas_profile_id, config_json, enabled, last_run_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    name = excluded.name,
                    nas_profile_id = excluded.nas_profile_id,
                    config_json = excluded.config_json,
                    enabled = excluded.enabled,
                    last_run_at = excluded.last_run_at;
                """,
                (
                    job.job_id,
                    job.name,
                    job.nas_profile_id,
                    config_json,
                    1 if job.enabled else 0,
                    last_run_str,
                ),
            )

            # 2. Synchronize folder mappings
            conn.execute(
                "DELETE FROM folder_mappings WHERE job_id = ?;",
                (job.job_id,),
            )
            for mapping in job.folder_mappings:
                conn.execute(
                    """
                    INSERT INTO folder_mappings (
                        mapping_id, job_id, source_dir, destination_subpath, enabled
                    ) VALUES (?, ?, ?, ?, ?);
                    """,
                    (
                        mapping.mapping_id,
                        job.job_id,
                        mapping.source_dir,
                        mapping.destination_subpath,
                        1 if mapping.enabled else 0,
                    ),
                )

    def get_job(self, job_id: str) -> BackupJob | None:
        """Retrieve a backup job configuration by job_id."""
        with contextlib.closing(self.db.get_connection()) as conn:
            cursor = conn.execute(
                """
                SELECT job_id, name, nas_profile_id, config_json, enabled, last_run_at
                FROM backup_jobs
                WHERE job_id = ?;
                """,
                (job_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None

            mappings_cur = conn.execute(
                """
                SELECT mapping_id, source_dir, destination_subpath, enabled
                FROM folder_mappings
                WHERE job_id = ?
                ORDER BY mapping_id ASC;
                """,
                (job_id,),
            )
            mappings = tuple(
                FolderMapping(
                    mapping_id=m["mapping_id"],
                    source_dir=m["source_dir"],
                    destination_subpath=m["destination_subpath"],
                    enabled=bool(m["enabled"]),
                )
                for m in mappings_cur.fetchall()
            )

            return self._build_job(row, mappings)

    def list_jobs(self) -> list[BackupJob]:
        """Retrieve all configured backup jobs."""
        with contextlib.closing(self.db.get_connection()) as conn:
            cursor = conn.execute(
                """
                SELECT job_id, name, nas_profile_id, config_json, enabled, last_run_at
                FROM backup_jobs
                ORDER BY name ASC;
                """
            )
            jobs = []
            for row in cursor.fetchall():
                job_id = row["job_id"]
                mappings_cur = conn.execute(
                    """
                    SELECT mapping_id, source_dir, destination_subpath, enabled
                    FROM folder_mappings
                    WHERE job_id = ?
                    ORDER BY mapping_id ASC;
                    """,
                    (job_id,),
                )
                mappings = tuple(
                    FolderMapping(
                        mapping_id=m["mapping_id"],
                        source_dir=m["source_dir"],
                        destination_subpath=m["destination_subpath"],
                        enabled=bool(m["enabled"]),
                    )
                    for m in mappings_cur.fetchall()
                )
                jobs.append(self._build_job(row, mappings))
            return jobs

    def delete_job(self, job_id: str) -> bool:
        """Delete backup job. Cascades to folder_mappings and job_runs."""
        with self.db.transaction() as conn:
            cursor = conn.execute("DELETE FROM backup_jobs WHERE job_id = ?;", (job_id,))
            return cursor.rowcount > 0

    def _build_job(
        self,
        row: sqlite3.Row,
        mappings: tuple[FolderMapping, ...],
    ) -> BackupJob:
        config = json.loads(row["config_json"])
        dest_mode = DestinationMode(config.get("destination_mode", DestinationMode.INCREMENTAL_TREE.value))

        filter_dict = config.get("filter_rule", {})
        filter_rule = FilterRule(
            exclude_patterns=tuple(filter_dict.get("exclude_patterns", ())),
            include_extensions=tuple(filter_dict.get("include_extensions", ())),
            older_than_days=filter_dict.get("older_than_days"),
            min_size_bytes=filter_dict.get("min_size_bytes"),
            max_size_bytes=filter_dict.get("max_size_bytes"),
        )

        cleanup_dict = config.get("cleanup_config", {})
        cleanup_config = CleanupConfig(
            cleanup_mode=CleanupMode(cleanup_dict.get("cleanup_mode", CleanupMode.NONE.value)),
            keep_folder_structure=cleanup_dict.get("keep_folder_structure", True),
            require_sha256_verification=cleanup_dict.get("require_sha256_verification", True),
        )

        sched_dict = config.get("schedule_config", {})
        schedule_config = ScheduleConfig(
            schedule_type=ScheduleType(sched_dict.get("schedule_type", ScheduleType.MANUAL.value)),
            time_of_day=sched_dict.get("time_of_day", "22:00"),
            days_of_week=tuple(sched_dict.get("days_of_week", (0, 1, 2, 3, 4, 5, 6))),
            interval_minutes=sched_dict.get("interval_minutes", 60),
            missed_run_catchup=sched_dict.get("missed_run_catchup", True),
            wake_on_lan_before_run=sched_dict.get("wake_on_lan_before_run", False),
            max_retries=sched_dict.get("max_retries", 3),
            retry_backoff_sec=sched_dict.get("retry_backoff_sec", 15),
            register_windows_task=sched_dict.get("register_windows_task", False),
        )

        post_dict = config.get("post_action_config", {})
        post_action_config = PostActionConfig(
            action=PostBackupAction(post_dict.get("action", PostBackupAction.NONE.value)),
            countdown_seconds=post_dict.get("countdown_seconds", 60),
            only_on_success=post_dict.get("only_on_success", True),
        )

        notif_dict = config.get("notification_config", {})
        notification_config = NotificationConfig(
            enable_windows_toast=notif_dict.get("enable_windows_toast", True),
            enable_telegram=notif_dict.get("enable_telegram", False),
            telegram_bot_token_key=notif_dict.get("telegram_bot_token_key"),
            telegram_chat_id=notif_dict.get("telegram_chat_id"),
        )

        last_run_at = None
        if row["last_run_at"]:
            try:
                last_run_at = datetime.fromisoformat(row["last_run_at"])
            except Exception:
                last_run_at = None

        return BackupJob(
            job_id=row["job_id"],
            name=row["name"],
            nas_profile_id=row["nas_profile_id"],
            folder_mappings=mappings,
            destination_mode=dest_mode,
            filter_rule=filter_rule,
            cleanup_config=cleanup_config,
            schedule_config=schedule_config,
            post_action_config=post_action_config,
            notification_config=notification_config,
            chunk_size_bytes=config.get("chunk_size_bytes", 4 * 1024 * 1024),
            enabled=bool(row["enabled"]),
            last_run_at=last_run_at,
        )

    # ==========================================
    # Job Run History Operations
    # ==========================================

    def create_job_run(self, summary: JobRunSummary) -> None:
        """Record the initial state of a new job run."""
        summary_json = self._summary_to_json(summary)
        started_str = summary.started_at.isoformat()
        finished_str = summary.finished_at.isoformat() if summary.finished_at else None

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO job_runs (
                    run_id, job_id, started_at, finished_at, is_dry_run, status, summary_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    summary.run_id,
                    summary.job_id,
                    started_str,
                    finished_str,
                    1 if summary.is_dry_run else 0,
                    summary.status,
                    summary_json,
                ),
            )

    def update_job_run(self, summary: JobRunSummary) -> None:
        """Update metrics and final status of an existing job run."""
        summary_json = self._summary_to_json(summary)
        finished_str = summary.finished_at.isoformat() if summary.finished_at else None

        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE job_runs
                SET finished_at = ?, status = ?, summary_json = ?
                WHERE run_id = ?;
                """,
                (finished_str, summary.status, summary_json, summary.run_id),
            )

    def save_job_run(self, summary: JobRunSummary) -> None:
        """Create or update a job run summary."""
        existing = self.get_job_run(summary.run_id)
        if existing is None:
            self.create_job_run(summary)
        else:
            self.update_job_run(summary)

    def get_job_run(self, run_id: str) -> JobRunSummary | None:
        """Retrieve a specific job run by run_id."""
        with contextlib.closing(self.db.get_connection()) as conn:
            cursor = conn.execute(
                "SELECT summary_json FROM job_runs WHERE run_id = ?;",
                (run_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            return self._json_to_summary(row["summary_json"])

    def list_job_runs(
        self,
        job_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[JobRunSummary]:
        """List job runs, optionally filtered by job_id with pagination."""
        with contextlib.closing(self.db.get_connection()) as conn:
            if job_id:
                cursor = conn.execute(
                    """
                    SELECT summary_json FROM job_runs
                    WHERE job_id = ?
                    ORDER BY started_at DESC
                    LIMIT ? OFFSET ?;
                    """,
                    (job_id, limit, offset),
                )
            else:
                cursor = conn.execute(
                    """
                    SELECT summary_json FROM job_runs
                    ORDER BY started_at DESC
                    LIMIT ? OFFSET ?;
                    """,
                    (limit, offset),
                )
            return [self._json_to_summary(row["summary_json"]) for row in cursor.fetchall()]

    def _summary_to_json(self, summary: JobRunSummary) -> str:
        data = {
            "run_id": summary.run_id,
            "job_id": summary.job_id,
            "started_at": summary.started_at.isoformat(),
            "finished_at": summary.finished_at.isoformat() if summary.finished_at else None,
            "is_dry_run": summary.is_dry_run,
            "status": summary.status,
            "total_files": summary.total_files,
            "uploaded_files": summary.uploaded_files,
            "verified_files": summary.verified_files,
            "deleted_source_files": summary.deleted_source_files,
            "skipped_files": summary.skipped_files,
            "failed_files": summary.failed_files,
            "total_bytes_transferred": summary.total_bytes_transferred,
            "freed_pc_bytes": summary.freed_pc_bytes,
            "average_speed_bps": summary.average_speed_bps,
            "error_messages": list(summary.error_messages),
        }
        return json.dumps(data, ensure_ascii=False)

    def _json_to_summary(self, raw_json: str) -> JobRunSummary:
        d = json.loads(raw_json)
        started_at = datetime.fromisoformat(d["started_at"])
        finished_at = datetime.fromisoformat(d["finished_at"]) if d.get("finished_at") else None

        return JobRunSummary(
            run_id=d["run_id"],
            job_id=d["job_id"],
            started_at=started_at,
            finished_at=finished_at,
            is_dry_run=d.get("is_dry_run", False),
            status=d.get("status", "UNKNOWN"),
            total_files=d.get("total_files", 0),
            uploaded_files=d.get("uploaded_files", 0),
            verified_files=d.get("verified_files", 0),
            deleted_source_files=d.get("deleted_source_files", 0),
            skipped_files=d.get("skipped_files", 0),
            failed_files=d.get("failed_files", 0),
            total_bytes_transferred=d.get("total_bytes_transferred", 0),
            freed_pc_bytes=d.get("freed_pc_bytes", 0),
            average_speed_bps=float(d.get("average_speed_bps", 0.0)),
            error_messages=tuple(d.get("error_messages", ())),
        )

    # ==========================================
    # File Transfer Audit Log Operations
    # ==========================================

    def record_file_log(
        self,
        run_id: str,
        source_path: str,
        remote_path: str,
        size_bytes: int,
        source_sha256: str | None,
        remote_sha256: str | None,
        status: FileTransferStatus,
        source_deleted: bool,
        timestamp: str,
        error_message: str | None = None,
    ) -> None:
        """Record an individual file transfer log entry."""
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO file_transfer_logs (
                    run_id, source_path, remote_path, size_bytes,
                    source_sha256, remote_sha256, status,
                    source_deleted, timestamp, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    run_id,
                    source_path,
                    remote_path,
                    size_bytes,
                    source_sha256,
                    remote_sha256,
                    status.value if isinstance(status, FileTransferStatus) else str(status),
                    1 if source_deleted else 0,
                    timestamp,
                    error_message,
                ),
            )

    def record_file_logs_batch(
        self,
        logs: list[tuple[str, str, str, int, str | None, str | None, str, int, str, str | None]],
    ) -> None:
        """Batch record multiple file logs within a single high-performance transaction."""
        if not logs:
            return
        with self.db.transaction() as conn:
            conn.executemany(
                """
                INSERT INTO file_transfer_logs (
                    run_id, source_path, remote_path, size_bytes,
                    source_sha256, remote_sha256, status,
                    source_deleted, timestamp, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                logs,
            )

    def get_file_logs_by_run(
        self,
        run_id: str,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Retrieve audit file log records for a given run_id."""
        with contextlib.closing(self.db.get_connection()) as conn:
            cursor = conn.execute(
                """
                SELECT id, run_id, source_path, remote_path, size_bytes,
                       source_sha256, remote_sha256, status, source_deleted,
                       timestamp, error_message
                FROM file_transfer_logs
                WHERE run_id = ?
                ORDER BY id ASC
                LIMIT ? OFFSET ?;
                """,
                (run_id, limit, offset),
            )
            return [dict(row) for row in cursor.fetchall()]

    # ==========================================
    # Zalo Privacy Vault Configuration Operations
    # ==========================================

    def save_zalo_vault_config(self, config: ZaloVaultConfig) -> None:
        """Create or update a Zalo Privacy Vault configuration."""
        config_json = self._zalo_config_to_json(config)
        updated_at = datetime.now(UTC).isoformat()

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO zalo_vault_configs (
                    vault_id, nas_profile_id, config_json, updated_at
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(vault_id) DO UPDATE SET
                    nas_profile_id = excluded.nas_profile_id,
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at;
                """,
                (
                    config.vault_id,
                    config.nas_profile_id,
                    config_json,
                    updated_at,
                ),
            )

    def get_zalo_vault_config(
        self,
        vault_id: str = "zalo_vault_default",
    ) -> ZaloVaultConfig | None:
        """Retrieve a Zalo Privacy Vault configuration by vault_id."""
        with contextlib.closing(self.db.get_connection()) as conn:
            cursor = conn.execute(
                "SELECT config_json FROM zalo_vault_configs WHERE vault_id = ?;",
                (vault_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            return self._json_to_zalo_config(row["config_json"])

    @staticmethod
    def _zalo_config_to_json(config: ZaloVaultConfig) -> str:
        data = {
            "vault_id": config.vault_id,
            "nas_profile_id": config.nas_profile_id,
            "remote_vault_root": config.remote_vault_root,
            "zalo_data_dir": config.zalo_data_dir,
            "zalo_pc_dir": config.zalo_pc_dir,
            "zalo_received_dir": config.zalo_received_dir,
            "extra_dirs": list(config.extra_dirs),
            "skip_browser_cache": config.skip_browser_cache,
            "wipe_windows_traces": config.wipe_windows_traces,
            "auto_sync_interval_minutes": config.auto_sync_interval_minutes,
            "auto_wipe_on_tailscale_drop": config.auto_wipe_on_tailscale_drop,
            "anti_sync_shield_enabled": config.anti_sync_shield_enabled,
            "auto_restore_on_nas_reconnect": config.auto_restore_on_nas_reconnect,
            "require_confirmation_to_restore": config.require_confirmation_to_restore,
            "encrypt_unpushed_delta": config.encrypt_unpushed_delta,
            "last_verified_backup_at": (
                config.last_verified_backup_at.isoformat()
                if config.last_verified_backup_at
                else None
            ),
        }
        return json.dumps(data, ensure_ascii=False)

    @staticmethod
    def _json_to_zalo_config(raw_json: str) -> ZaloVaultConfig:
        d = json.loads(raw_json)
        last_verified_raw = d.get("last_verified_backup_at")
        last_verified = (
            datetime.fromisoformat(last_verified_raw) if last_verified_raw else None
        )
        return ZaloVaultConfig(
            vault_id=d.get("vault_id", "zalo_vault_default"),
            nas_profile_id=d.get("nas_profile_id", ""),
            remote_vault_root=d.get("remote_vault_root", "ZaloPrivacyVault/Default"),
            zalo_data_dir=d.get("zalo_data_dir", ""),
            zalo_pc_dir=d.get("zalo_pc_dir", ""),
            zalo_received_dir=d.get("zalo_received_dir", ""),
            extra_dirs=tuple(d.get("extra_dirs", ())),
            skip_browser_cache=bool(d.get("skip_browser_cache", True)),
            wipe_windows_traces=bool(d.get("wipe_windows_traces", True)),
            auto_sync_interval_minutes=int(d.get("auto_sync_interval_minutes", 0)),
            auto_wipe_on_tailscale_drop=bool(d.get("auto_wipe_on_tailscale_drop", False)),
            anti_sync_shield_enabled=bool(d.get("anti_sync_shield_enabled", True)),
            auto_restore_on_nas_reconnect=bool(d.get("auto_restore_on_nas_reconnect", False)),
            require_confirmation_to_restore=bool(
                d.get("require_confirmation_to_restore", True)
            ),
            encrypt_unpushed_delta=bool(d.get("encrypt_unpushed_delta", True)),
            last_verified_backup_at=last_verified,
        )

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Retrieve a global application setting string."""
        with contextlib.closing(self.db.get_connection()) as conn:
            cursor = conn.execute("SELECT setting_value FROM app_settings WHERE setting_key = ?;", (key,))
            row = cursor.fetchone()
            return str(row["setting_value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        """Store or update a global application setting string."""
        now_iso = datetime.now(UTC).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    setting_value = excluded.setting_value,
                    updated_at = excluded.updated_at
                """,
                (key, value, now_iso),
            )
