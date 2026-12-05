"""Integration tests for SQLite storage, concurrency, corruption, and capture."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from agentcheckpoint.core.checkpoint import capture_checkpoint, init_repository_storage
from agentcheckpoint.core.drift import verify_checkpoint_against_workspace
from agentcheckpoint.models import DriftStatus, VerificationOutcome
from agentcheckpoint.storage.database import (
    CheckpointAlreadyExistsError,
    CheckpointNotFoundError,
    StorageCorruptionError,
)
from agentcheckpoint.storage.repository import CheckpointStore


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        shell=False,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Test User")
    _git(path, "config", "user.email", "test@example.com")
    (path / "main.py").write_text("print('ok')\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "initial")
    return path


def test_init_capture_list_export_import_and_delete(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    db_path = tmp_path / "data" / "checkpoints.db"

    init_res = init_repository_storage(repo, db_override=db_path)
    assert init_res.created_config is True
    assert (repo / ".agentcheckpoint" / ".gitignore").read_text(encoding="utf-8") == "*\n"

    # Add an approved verification command to local config
    init_res.config_path.write_text(
        "[verification]\ntimeout_seconds = 30\n\n"
        "[[verification.commands]]\n"
        'name = "smoke"\n'
        f'argv = [{sys.executable!r}, "-c", "print(\'verified\')"]\n',
        encoding="utf-8",
    )

    ckpt = capture_checkpoint(
        repo,
        objective="Implement login",
        source_agent="claude-code",
        completed_tasks=["Added user model"],
        pending_tasks=["Add session check"],
        verify=True,
        db_override=db_path,
    )
    assert len(ckpt.verification_evidence) == 1
    assert ckpt.verification_evidence[0].outcome == VerificationOutcome.PASSED

    report = verify_checkpoint_against_workspace(ckpt, repo)
    assert report.is_clean_match is True

    store = CheckpointStore(db_path)
    # Immutability check
    with pytest.raises(CheckpointAlreadyExistsError):
        store.save(ckpt)

    # Filtering & latest
    items = store.list_checkpoints(repo_id=ckpt.observed_git.repository.repo_id, query="login")
    assert len(items) == 1
    assert store.latest(repo_id=ckpt.observed_git.repository.repo_id) is not None

    # Export / delete / import round-trip
    exported = store.export_json(ckpt.checkpoint_id)
    assert store.delete(ckpt.checkpoint_id) is True
    assert store.delete(ckpt.checkpoint_id) is False
    with pytest.raises(CheckpointNotFoundError):
        store.get(ckpt.checkpoint_id)

    imported = store.import_json(exported)
    assert imported.checkpoint_id == ckpt.checkpoint_id

    # Reject corrupted import
    with pytest.raises(StorageCorruptionError):
        store.import_json('{"checkpoint_id": "bad", "schema_version": "1.0.0"}')


def test_retention_and_concurrent_writes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "concurrent")
    db_path = tmp_path / "concurrent.db"

    def _worker(idx: int) -> str:
        ckpt = capture_checkpoint(
            repo,
            objective=f"Task {idx}",
            source_agent="codex",
            db_override=db_path,
        )
        return ckpt.checkpoint_id

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(_worker, range(8)))

    assert len(set(ids)) == 8
    store = CheckpointStore(db_path)
    all_rows = store.list_checkpoints(limit=20)
    assert len(all_rows) == 8

    # Retention check
    repo_id = store.get(ids[0]).observed_git.repository.repo_id
    extra = capture_checkpoint(repo, objective="Task final", db_override=db_path)
    store.delete(extra.checkpoint_id)
    extra.seal()
    store.save(extra, max_per_repo=3)
    assert len(store.list_checkpoints(repo_id=repo_id, limit=20)) == 3


def test_corrupted_sqlite_file_and_tampered_row(tmp_path: Path) -> None:
    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"this is definitely not a sqlite database")
    with pytest.raises(StorageCorruptionError):
        CheckpointStore(bad_db)

    repo = _init_repo(tmp_path / "tamper")
    good_db = tmp_path / "good.db"
    ckpt = capture_checkpoint(repo, objective="Safe objective", db_override=good_db)

    # Simulate out-of-band payload corruption in SQLite
    conn = sqlite3.connect(good_db)
    conn.execute(
        "UPDATE checkpoints "
        "SET payload_json = replace(payload_json, 'Safe objective', 'Evil objective') "
        "WHERE checkpoint_id = ?",
        (ckpt.checkpoint_id,),
    )
    conn.commit()
    conn.close()

    store = CheckpointStore(good_db)
    integrity = store.get_with_integrity(ckpt.checkpoint_id)
    assert integrity.integrity_valid is False
    assert integrity.findings[0].status == DriftStatus.CHECKPOINT_CORRUPTED
    with pytest.raises(StorageCorruptionError):
        store.get(ckpt.checkpoint_id)
