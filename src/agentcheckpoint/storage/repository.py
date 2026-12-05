"""Atomic, immutable checkpoint persistence and repository-scoped queries."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from agentcheckpoint.core.integrity import IntegrityCheckResult, parse_and_verify_checkpoint_json
from agentcheckpoint.models import Checkpoint
from agentcheckpoint.storage.database import (
    CheckpointAlreadyExistsError,
    CheckpointDatabase,
    CheckpointNotFoundError,
    StorageCorruptionError,
)


class CheckpointSummary(BaseModel):
    """Lightweight metadata row returned by checkpoint list/search queries."""

    model_config = ConfigDict(extra="forbid")

    checkpoint_id: str
    schema_version: str
    created_at: str
    repo_id: str
    repo_name: str
    repo_root: str
    branch_name: str | None
    head_sha: str | None
    source_agent: str
    objective: str
    working_tree_fingerprint: str
    integrity_checksum: str


class CheckpointStore:
    """Repository-scoped SQLite store for immutable versioned checkpoints."""

    def __init__(self, db_path: Path) -> None:
        self.db = CheckpointDatabase(db_path)
        self.db.initialize()

    def save(self, checkpoint: Checkpoint, *, max_per_repo: int | None = None) -> Checkpoint:
        """Persist a sealed checkpoint atomically without overwriting existing IDs."""
        if not checkpoint.integrity_checksum:
            checkpoint.seal()

        payload_json = checkpoint.model_dump_json()
        created_iso = checkpoint.created_at.isoformat().replace("+00:00", "Z")

        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                existing = conn.execute(
                    "SELECT 1 FROM checkpoints WHERE checkpoint_id = ?;",
                    (checkpoint.checkpoint_id,),
                ).fetchone()
                if existing is not None:
                    raise CheckpointAlreadyExistsError(
                        f"Checkpoint '{checkpoint.checkpoint_id}' already exists and is immutable."
                    )

                conn.execute(
                    """
                    INSERT INTO checkpoints (
                        checkpoint_id,
                        schema_version,
                        created_at,
                        repo_id,
                        repo_name,
                        repo_root,
                        branch_name,
                        head_sha,
                        source_agent,
                        objective,
                        working_tree_fingerprint,
                        integrity_checksum,
                        payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        checkpoint.checkpoint_id,
                        checkpoint.schema_version,
                        created_iso,
                        checkpoint.observed_git.repository.repo_id,
                        checkpoint.observed_git.repository.name,
                        checkpoint.observed_git.repository.root_path,
                        checkpoint.observed_git.branch_name,
                        checkpoint.observed_git.head_sha,
                        checkpoint.agent_reported.source_agent,
                        checkpoint.agent_reported.objective.text,
                        checkpoint.observed_git.working_tree_fingerprint,
                        checkpoint.integrity_checksum,
                        payload_json,
                    ),
                )

                if max_per_repo is not None and max_per_repo > 0:
                    conn.execute(
                        """
                        DELETE FROM checkpoints
                        WHERE repo_id = ?
                          AND checkpoint_id NOT IN (
                              SELECT checkpoint_id FROM checkpoints
                              WHERE repo_id = ?
                              ORDER BY created_at DESC, rowid DESC
                              LIMIT ?
                          );
                        """,
                        (
                            checkpoint.observed_git.repository.repo_id,
                            checkpoint.observed_git.repository.repo_id,
                            max_per_repo,
                        ),
                    )
                conn.execute("COMMIT;")
            except sqlite3.IntegrityError as exc:
                conn.execute("ROLLBACK;")
                raise CheckpointAlreadyExistsError(
                    f"Checkpoint '{checkpoint.checkpoint_id}' already exists."
                ) from exc
            except Exception:
                conn.execute("ROLLBACK;")
                raise

        return checkpoint

    def get_raw_payload(self, checkpoint_id: str) -> str:
        """Fetch raw JSON payload string for a checkpoint ID."""
        with self.db.connect() as conn:
            try:
                row = conn.execute(
                    "SELECT payload_json FROM checkpoints WHERE checkpoint_id = ?;",
                    (checkpoint_id,),
                ).fetchone()
            except sqlite3.DatabaseError as exc:
                raise StorageCorruptionError(
                    f"Failed reading checkpoint {checkpoint_id}: {exc}"
                ) from exc

        if row is None:
            raise CheckpointNotFoundError(f"Checkpoint '{checkpoint_id}' not found.")
        return str(row["payload_json"])

    def get_with_integrity(self, checkpoint_id: str) -> IntegrityCheckResult:
        """Load a checkpoint and validate schema and checksum without raising on corruption."""
        raw_json = self.get_raw_payload(checkpoint_id)
        return parse_and_verify_checkpoint_json(raw_json)

    def get(self, checkpoint_id: str) -> Checkpoint:
        """Load and integrity-verify a checkpoint, raising StorageCorruptionError if invalid."""
        res = self.get_with_integrity(checkpoint_id)
        if res.checkpoint is None or not res.integrity_valid or not res.schema_supported:
            details = "; ".join(f.message for f in res.findings)
            raise StorageCorruptionError(
                f"Checkpoint '{checkpoint_id}' failed integrity check: {details}"
            )
        return res.checkpoint

    def list_checkpoints(
        self,
        *,
        repo_id: str | None = None,
        branch: str | None = None,
        agent: str | None = None,
        query: str | None = None,
        limit: int = 50,
    ) -> list[CheckpointSummary]:
        """List stored checkpoints filtered by repository, branch, agent, or text query."""
        like = f"%{query.strip()}%" if query and query.strip() else None
        sql = """
            SELECT
                checkpoint_id,
                schema_version,
                created_at,
                repo_id,
                repo_name,
                repo_root,
                branch_name,
                head_sha,
                source_agent,
                objective,
                working_tree_fingerprint,
                integrity_checksum
            FROM checkpoints
            WHERE (? IS NULL OR repo_id = ?)
              AND (? IS NULL OR branch_name = ?)
              AND (? IS NULL OR source_agent = ?)
              AND (? IS NULL OR objective LIKE ? OR checkpoint_id LIKE ?)
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?;
        """
        params = (
            repo_id,
            repo_id,
            branch,
            branch,
            agent,
            agent,
            like,
            like,
            like,
            max(1, limit),
        )

        with self.db.connect() as conn:
            try:
                rows = conn.execute(sql, params).fetchall()
            except sqlite3.DatabaseError as exc:
                raise StorageCorruptionError(f"Failed querying checkpoints: {exc}") from exc

        return [
            CheckpointSummary(
                checkpoint_id=str(row["checkpoint_id"]),
                schema_version=str(row["schema_version"]),
                created_at=str(row["created_at"]),
                repo_id=str(row["repo_id"]),
                repo_name=str(row["repo_name"]),
                repo_root=str(row["repo_root"]),
                branch_name=str(row["branch_name"]) if row["branch_name"] is not None else None,
                head_sha=str(row["head_sha"]) if row["head_sha"] is not None else None,
                source_agent=str(row["source_agent"]),
                objective=str(row["objective"]),
                working_tree_fingerprint=str(row["working_tree_fingerprint"]),
                integrity_checksum=str(row["integrity_checksum"]),
            )
            for row in rows
        ]

    def latest(self, *, repo_id: str | None = None) -> Checkpoint | None:
        """Return the most recent valid checkpoint for a repository (or globally)."""
        summaries = self.list_checkpoints(repo_id=repo_id, limit=1)
        if not summaries:
            return None
        return self.get(summaries[0].checkpoint_id)

    def delete(self, checkpoint_id: str) -> bool:
        """Explicitly delete a checkpoint by ID. Returns True if a row was removed."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                cur = conn.execute(
                    "DELETE FROM checkpoints WHERE checkpoint_id = ?;",
                    (checkpoint_id,),
                )
                conn.execute("COMMIT;")
                return cur.rowcount > 0
            except Exception:
                conn.execute("ROLLBACK;")
                raise

    def export_json(self, checkpoint_id: str) -> str:
        """Return deterministic indented JSON for a valid checkpoint."""
        ckpt = self.get(checkpoint_id)
        return ckpt.model_dump_json(indent=2)

    def import_json(self, raw_json: str, *, max_per_repo: int | None = None) -> Checkpoint:
        """Validate and import a portable checkpoint JSON payload into the store."""
        res = parse_and_verify_checkpoint_json(raw_json)
        if res.checkpoint is None or not res.integrity_valid or not res.schema_supported:
            details = "; ".join(f.message for f in res.findings)
            raise StorageCorruptionError(f"Refusing to import invalid checkpoint: {details}")
        return self.save(res.checkpoint, max_per_repo=max_per_repo)
