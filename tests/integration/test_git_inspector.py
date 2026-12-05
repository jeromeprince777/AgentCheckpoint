"""Integration tests for Git inspection and repository fingerprinting."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from agentcheckpoint.git.inspector import (
    GitInspectionError,
    inspect_repository,
    sanitize_remote_url,
)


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
    return path


def test_non_git_directory_raises_inspection_error(tmp_path: Path) -> None:
    with pytest.raises(GitInspectionError):
        inspect_repository(tmp_path)


def test_unborn_branch_and_remote_sanitization(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "unborn")
    _git(repo, "remote", "add", "origin", "https://user:secret_tok@github.com/org/demo.git")
    (repo / "draft.txt").write_text("hello", encoding="utf-8")

    snap = inspect_repository(repo)
    assert snap.unborn_branch is True
    assert snap.branch_name == "main"
    assert snap.head_sha is None
    assert snap.repository.remote_url == "https://github.com/org/demo.git"
    assert len(snap.untracked_files) == 1
    assert snap.untracked_files[0].sha256 is not None
    assert sanitize_remote_url("git@github.com:org/demo.git") == "git@github.com:org/demo.git"


def test_dirty_tree_staged_unstaged_deleted_renamed_binary_unicode_and_sensitive(
    tmp_path: Path,
) -> None:
    repo = _init_repo(tmp_path / "dirty")
    (repo / "keep.txt").write_text("v1\n", encoding="utf-8")
    (repo / "remove.txt").write_text("bye\n", encoding="utf-8")
    (repo / "rename_me.txt").write_text("move\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial commit")

    clean_snap = inspect_repository(repo)
    assert clean_snap.head_sha is not None
    assert clean_snap.changed_files == []
    assert clean_snap.untracked_files == []

    # Unstaged modification, staged rename, staged deletion, binary, unicode, sensitive file.
    (repo / "keep.txt").write_text("v2\n", encoding="utf-8")
    _git(repo, "rm", "remove.txt")
    _git(repo, "mv", "rename_me.txt", "renamed.txt")
    (repo / "café_résumé.txt").write_text("unicode content", encoding="utf-8")
    (repo / "blob.bin").write_bytes(b"\x00\x01\x02\x03")
    (repo / ".env").write_text("API_KEY=supersecret\n", encoding="utf-8")

    dirty_snap = inspect_repository(repo)
    assert dirty_snap.working_tree_fingerprint != clean_snap.working_tree_fingerprint
    assert dirty_snap.staged_fingerprint != clean_snap.staged_fingerprint
    assert dirty_snap.unstaged_fingerprint != clean_snap.unstaged_fingerprint

    untracked_by_path = {entry.path: entry for entry in dirty_snap.untracked_files}
    assert "café_résumé.txt" in untracked_by_path
    assert untracked_by_path["blob.bin"].binary is True
    assert untracked_by_path[".env"].sha256 is None
    assert untracked_by_path[".env"].excluded_reason == "sensitive_file"

    changed_by_path = {entry.path: entry for entry in dirty_snap.changed_files}
    assert changed_by_path["renamed.txt"].renamed is True
    assert changed_by_path["renamed.txt"].orig_path == "rename_me.txt"
    assert changed_by_path["remove.txt"].deleted is True


def test_detached_head_and_git_worktree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "main_repo")
    (repo / "app.py").write_text("print('hi')\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    _git(repo, "checkout", "--detach", "HEAD")

    detached_snap = inspect_repository(repo)
    assert detached_snap.detached_head is True
    assert detached_snap.branch_name is None
    assert detached_snap.repository.is_worktree is False

    wt_path = tmp_path / "wt_feature"
    _git(repo, "worktree", "add", "-b", "feat/wt", str(wt_path))
    wt_snap = inspect_repository(wt_path)
    assert wt_snap.repository.is_worktree is True
    assert wt_snap.branch_name == "feat/wt"
    assert wt_snap.repository.repo_id == detached_snap.repository.repo_id
