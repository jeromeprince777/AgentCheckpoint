"""SQLite database initialization, migrations, and corruption checks."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

_INIT_LOCK = threading.Lock()


class StorageError(RuntimeError):
    """Base error for checkpoint persistence failures."""


class StorageCorruptionError(StorageError):
    """Raised when the SQLite database file or stored payload is corrupted."""


class CheckpointNotFoundError(StorageError):
    """Raised when a requested checkpoint ID does not exist."""


class CheckpointAlreadyExistsError(StorageError):
    """Raised when attempting to overwrite an immutable checkpoint record."""


MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS checkpoints (
            checkpoint_id TEXT PRIMARY KEY,
            schema_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            repo_id TEXT NOT NULL,
            repo_name TEXT NOT NULL,
            repo_root TEXT NOT NULL,
            branch_name TEXT,
            head_sha TEXT,
            source_agent TEXT NOT NULL,
            objective TEXT NOT NULL,
            working_tree_fingerprint TEXT NOT NULL,
            integrity_checksum TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_checkpoints_repo_created
            ON checkpoints (repo_id, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_checkpoints_branch
            ON checkpoints (branch_name);

        CREATE INDEX IF NOT EXISTS idx_checkpoints_agent
            ON checkpoints (source_agent);
        """,
    ),
)


class CheckpointDatabase:
    """Manages SQLite connections, WAL locking, and schema migrations."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.expanduser().resolve()

    def initialize(self) -> None:
        """Create parent directories, configure SQLite pragmas, and apply migrations."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with _INIT_LOCK:
            for attempt in range(5):
                try:
                    with self.connect() as conn:
                        mode_row = conn.execute("PRAGMA journal_mode;").fetchone()
                        if mode_row is None or str(mode_row[0]).lower() != "wal":
                            conn.execute("PRAGMA journal_mode=WAL;")
                        conn.execute("PRAGMA synchronous=NORMAL;")
                        check_row = conn.execute("PRAGMA quick_check;").fetchone()
                        if check_row is None or check_row[0] != "ok":
                            raise StorageCorruptionError(
                                f"SQLite quick_check failed for {self.db_path}: {check_row!r}"
                            )
                        self._apply_migrations(conn)
                    return
                except sqlite3.OperationalError as exc:
                    if "locked" in str(exc).lower() and attempt < 4:
                        time.sleep(0.05 * (attempt + 1))
                        continue
                    raise StorageCorruptionError(
                        f"Database file is invalid or corrupted ({self.db_path}): {exc}"
                    ) from exc
                except sqlite3.DatabaseError as exc:
                    raise StorageCorruptionError(
                        f"Database file is invalid or corrupted ({self.db_path}): {exc}"
                    ) from exc

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a configured SQLite connection with explicit transaction control."""
        try:
            conn = sqlite3.connect(
                self.db_path,
                timeout=30.0,
                isolation_level=None,
            )
        except sqlite3.DatabaseError as exc:
            raise StorageCorruptionError(
                f"Unable to open SQLite database ({self.db_path}): {exc}"
            ) from exc

        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
        finally:
            conn.close()

    def _apply_migrations(self, conn: sqlite3.Connection) -> None:
        conn.execute("BEGIN IMMEDIATE;")
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                """
            )
            rows = conn.execute("SELECT version FROM schema_migrations;").fetchall()
            applied = {int(row["version"]) for row in rows}
            now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            for version, ddl in MIGRATIONS:
                if version in applied:
                    continue
                for statement in ddl.split(";"):
                    stmt = statement.strip()
                    if stmt:
                        conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?);",
                    (version, now_iso),
                )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
