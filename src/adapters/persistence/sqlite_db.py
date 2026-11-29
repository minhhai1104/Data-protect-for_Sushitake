"""SQLite database manager and versioned schema migrations.

Manages connection pooling, WAL journal mode, busy timeouts, foreign keys,
schema version migrations, and online VACUUM INTO snapshots according to
docs/ARCHITECTURE_CONTRACT.md section 6.
"""

import contextlib
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from src.adapters.security.app_paths import get_app_data_dir

MIGRATIONS = [
    # Version 1: Initial schema for profiles, jobs, mappings, runs, and file logs
    """
    -- NAS profiles table
    CREATE TABLE IF NOT EXISTS nas_profiles (
        profile_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        protocol TEXT NOT NULL,
        host TEXT NOT NULL,
        port INTEGER NOT NULL,
        username TEXT NOT NULL,
        credential_key TEXT NOT NULL,
        share_or_root TEXT NOT NULL,
        mac_address TEXT,
        timeout_sec INTEGER NOT NULL DEFAULT 30,
        passive_mode INTEGER NOT NULL DEFAULT 1
    );

    -- Backup jobs table
    CREATE TABLE IF NOT EXISTS backup_jobs (
        job_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        nas_profile_id TEXT NOT NULL REFERENCES nas_profiles(profile_id) ON DELETE RESTRICT,
        config_json TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        last_run_at TEXT
    );

    -- Folder mappings table (1 job has many mappings)
    CREATE TABLE IF NOT EXISTS folder_mappings (
        mapping_id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL REFERENCES backup_jobs(job_id) ON DELETE CASCADE,
        source_dir TEXT NOT NULL,
        destination_subpath TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1
    );

    -- Job runs execution history table
    CREATE TABLE IF NOT EXISTS job_runs (
        run_id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL REFERENCES backup_jobs(job_id) ON DELETE CASCADE,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        is_dry_run INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL,
        summary_json TEXT NOT NULL
    );

    -- File transfer audit logs table
    CREATE TABLE IF NOT EXISTS file_transfer_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL REFERENCES job_runs(run_id) ON DELETE CASCADE,
        source_path TEXT NOT NULL,
        remote_path TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        source_sha256 TEXT,
        remote_sha256 TEXT,
        status TEXT NOT NULL,
        source_deleted INTEGER NOT NULL DEFAULT 0,
        timestamp TEXT NOT NULL,
        error_message TEXT
    );

    -- Optimization Indexes
    CREATE INDEX IF NOT EXISTS idx_backup_jobs_profile_id ON backup_jobs(nas_profile_id);
    CREATE INDEX IF NOT EXISTS idx_folder_mappings_job_id ON folder_mappings(job_id);
    CREATE INDEX IF NOT EXISTS idx_job_runs_job_id ON job_runs(job_id);
    CREATE INDEX IF NOT EXISTS idx_job_runs_started_at ON job_runs(started_at DESC);
    CREATE INDEX IF NOT EXISTS idx_file_transfer_logs_run_id ON file_transfer_logs(run_id);
    """,
    # Version 2: Zalo Privacy Vault configurations table
    """
    CREATE TABLE IF NOT EXISTS zalo_vault_configs (
        vault_id TEXT PRIMARY KEY,
        nas_profile_id TEXT,
        config_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_zalo_vault_configs_profile_id ON zalo_vault_configs(nas_profile_id);
    """,
    # Version 3: App global settings table
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        setting_key TEXT PRIMARY KEY,
        setting_value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
]


class SqliteDatabase:
    """Manages SQLite database connections, transactions, and migrations."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        if db_path is None:
            resolved_path: str | Path = get_app_data_dir() / "backup_catalog.db"
        else:
            resolved_path = db_path

        self.db_path = str(resolved_path)
        self.is_memory = self.db_path == ":memory:" or "mode=memory" in self.db_path
        self._shared_conn: sqlite3.Connection | None = None
        self._wal_configured = False

        if self.is_memory:
            self._mem_uri = f"file:memdb_{id(self)}?mode=memory&cache=shared"
            self._shared_conn = sqlite3.connect(
                self._mem_uri,
                uri=True,
                check_same_thread=False,
                isolation_level=None,
            )
            self._shared_conn.row_factory = sqlite3.Row
            self._shared_conn.execute("PRAGMA foreign_keys = ON;")
            self._shared_conn.execute("PRAGMA busy_timeout = 5000;")
        else:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    def get_connection(self) -> sqlite3.Connection:
        """Create and configure a new SQLite connection."""
        if self.is_memory:
            conn = sqlite3.connect(
                self._mem_uri,
                uri=True,
                timeout=5.0,
                check_same_thread=False,
                isolation_level=None,
            )
        else:
            conn = sqlite3.connect(
                self.db_path,
                timeout=5.0,
                check_same_thread=False,
                isolation_level=None,
            )
        conn.row_factory = sqlite3.Row

        # Enforce performance and safety pragmas (WAL mode is configured once in run_migrations)
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")

        if not self.is_memory:
            conn.execute("PRAGMA synchronous = NORMAL;")

        return conn

    def close(self) -> None:
        """Close any shared in-memory anchor connection."""
        if self._shared_conn is not None:
            with contextlib.suppress(Exception):
                self._shared_conn.close()
            self._shared_conn = None

    @contextmanager
    def transaction(
        self,
        existing_conn: sqlite3.Connection | None = None,
    ) -> Generator[sqlite3.Connection, None, None]:
        """Context manager providing an atomic database transaction.

        If an existing connection is provided, operates within it without closing it.
        Otherwise, opens a new connection, executes BEGIN/COMMIT/ROLLBACK, and closes it.
        """
        conn = existing_conn or self.get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            yield conn
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            if existing_conn is None:
                conn.close()

    def run_migrations(self) -> int:
        """Execute pending schema migrations up to the latest version.

        Returns:
            The latest applied schema version integer.
        """
        with contextlib.closing(self.get_connection()) as conn:
            if not self.is_memory and not self._wal_configured:
                conn.execute("PRAGMA journal_mode = WAL;")
                self._wal_configured = True

            # Create schema_migrations tracking table if not present
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                """
            )

            # Query current schema version
            cursor = conn.execute("SELECT MAX(version) FROM schema_migrations;")
            row = cursor.fetchone()
            current_version = row[0] if (row and row[0] is not None) else 0

            # Apply pending migrations sequentially
            for idx, migration_sql in enumerate(MIGRATIONS, start=1):
                if idx > current_version:
                    # Note: sqlite3 executescript() automatically commits any open transaction
                    # and executes multiple DDL statements atomically.
                    conn.executescript(migration_sql)
                    now_iso = datetime.now(UTC).isoformat()
                    conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?);",
                        (idx, now_iso),
                    )
                    current_version = idx

            return current_version

    def vacuum_into(self, dest_path: str | Path) -> None:
        """Perform an online, non-blocking backup copy via SQLite VACUUM INTO.

        Args:
            dest_path: Destination path where the snapshot DB will be written.
        """
        dest_str = str(dest_path)
        dest_p = Path(dest_str)
        if dest_p.exists():
            dest_p.unlink()
        else:
            dest_p.parent.mkdir(parents=True, exist_ok=True)

        with contextlib.closing(self.get_connection()) as conn:
            conn.execute("VACUUM INTO ?;", (dest_str,))

    def vacuum(self) -> None:
        """Perform an in-place SQLite VACUUM maintenance to defragment and reclaim unused space."""
        with contextlib.closing(self.get_connection()) as conn:
            conn.execute("VACUUM;")
