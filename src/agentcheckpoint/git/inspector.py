"""Safe, read-only Git CLI subprocess inspector."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from agentcheckpoint.git.fingerprint import (
    compute_staged_fingerprint,
    compute_unstaged_fingerprint,
    compute_working_tree_fingerprint,
    populate_file_fingerprints,
)
from agentcheckpoint.git.parser import parse_porcelain_v2_z
from agentcheckpoint.models import GitStateSnapshot, RepositoryIdentity, utc_now


class GitInspectionError(RuntimeError):
    """Raised when a workspace is not a valid Git repository or Git inspection fails."""


def sanitize_remote_url(raw_url: str | None) -> str | None:
    """Strip embedded credentials from HTTP/HTTPS/SSH remote URLs before storing."""
    if not raw_url:
        return None
    stripped = raw_url.strip()
    if not stripped:
        return None
    if "://" in stripped:
        parts = urlsplit(stripped)
        if parts.username or parts.password:
            host = parts.hostname or ""
            netloc = f"{host}:{parts.port}" if parts.port else host
            return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    return stripped


def _run_git_bytes(
    cwd: Path, args: list[str], *, check: bool = True
) -> subprocess.CompletedProcess[bytes]:
    """Execute a read-only Git command with explicit argv and shell=False."""
    argv = ["git", "-c", "core.quotePath=false", *args]
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            shell=False,
            check=False,
            timeout=30,
        )
    except FileNotFoundError as exc:
        raise GitInspectionError("Git CLI executable ('git') was not found on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitInspectionError(f"Git command timed out: {' '.join(argv)}") from exc

    if check and proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise GitInspectionError(f"Git command failed ({' '.join(argv)}): {stderr}")
    return proc


def _run_git_text(cwd: Path, args: list[str], *, check: bool = True) -> str:
    proc = _run_git_bytes(cwd, args, check=check)
    return proc.stdout.decode("utf-8", errors="replace").strip()


def resolve_repo_root(workspace: Path) -> Path:
    """Resolve and validate the Git top-level directory for a given path."""
    resolved = workspace.resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise GitInspectionError(
            f"Workspace path does not exist or is not a directory: {workspace}"
        )

    proc = _run_git_bytes(resolved, ["rev-parse", "--show-toplevel"], check=False)
    if proc.returncode != 0:
        raise GitInspectionError(f"Path is not inside a Git repository: {resolved}")

    toplevel = proc.stdout.decode("utf-8", errors="replace").strip()
    if not toplevel:
        raise GitInspectionError(f"Could not determine Git root for: {resolved}")
    return Path(toplevel).resolve()


def _compute_repo_id(
    *,
    common_dir: Path,
    root_commits: list[str],
    remote_url: str | None,
) -> str:
    if root_commits:
        roots = "|".join(sorted(root_commits))
        seed = f"{roots}|{remote_url}" if remote_url else f"{roots}|{common_dir.as_posix()}"
    elif remote_url:
        seed = f"unborn|{remote_url}"
    else:
        seed = f"local|{common_dir.as_posix()}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
    return f"repo_{digest}"


def inspect_repository(workspace: Path) -> GitStateSnapshot:
    """Inspect a Git repository without modifying files, index, or history."""
    repo_root = resolve_repo_root(workspace)

    git_dir_raw = _run_git_text(repo_root, ["rev-parse", "--git-dir"])
    common_dir_raw = _run_git_text(repo_root, ["rev-parse", "--git-common-dir"])
    git_dir = (repo_root / git_dir_raw).resolve()
    common_dir = (repo_root / common_dir_raw).resolve()
    is_worktree = git_dir != common_dir

    remote_proc = _run_git_bytes(repo_root, ["remote", "get-url", "origin"], check=False)
    raw_remote = (
        remote_proc.stdout.decode("utf-8", errors="replace").strip()
        if remote_proc.returncode == 0
        else None
    )
    remote_url = sanitize_remote_url(raw_remote)

    root_commits_proc = _run_git_bytes(
        repo_root,
        ["rev-list", "--max-parents=0", "HEAD"],
        check=False,
    )
    root_commits = (
        [
            line.strip()
            for line in root_commits_proc.stdout.decode("utf-8", errors="replace").splitlines()
            if line.strip()
        ]
        if root_commits_proc.returncode == 0
        else []
    )

    repo_id = _compute_repo_id(
        common_dir=common_dir,
        root_commits=root_commits,
        remote_url=remote_url,
    )

    status_bytes = _run_git_bytes(
        repo_root,
        ["status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all"],
    ).stdout
    parsed = parse_porcelain_v2_z(status_bytes)

    enriched_entries = populate_file_fingerprints(repo_root, parsed.entries)
    changed_files = [e for e in enriched_entries if not e.untracked]
    staged_files = [e for e in enriched_entries if e.staged]
    untracked_files = [e for e in enriched_entries if e.untracked]

    index_stage_bytes = _run_git_bytes(repo_root, ["ls-files", "--stage", "-z"]).stdout
    staged_fp = compute_staged_fingerprint(index_stage_bytes)
    unstaged_fp = compute_unstaged_fingerprint(enriched_entries)
    working_tree_fp = compute_working_tree_fingerprint(staged_fp, unstaged_fp)

    diff_stat = _run_git_text(repo_root, ["diff", "--stat"], check=False)
    staged_diff_stat = _run_git_text(repo_root, ["diff", "--cached", "--stat"], check=False)

    recent_commits: list[str] = []
    if not parsed.unborn_branch:
        log_proc = _run_git_bytes(repo_root, ["log", "-5", "--oneline"], check=False)
        if log_proc.returncode == 0:
            recent_commits = [
                line.strip()
                for line in log_proc.stdout.decode("utf-8", errors="replace").splitlines()
                if line.strip()
            ]

    return GitStateSnapshot(
        captured_at=utc_now(),
        repository=RepositoryIdentity(
            repo_id=repo_id,
            name=repo_root.name,
            root_path=repo_root.as_posix(),
            remote_url=remote_url,
            is_worktree=is_worktree,
            git_dir=git_dir.as_posix(),
        ),
        branch_name=parsed.branch_name,
        detached_head=parsed.detached_head,
        unborn_branch=parsed.unborn_branch,
        head_sha=parsed.head_sha,
        upstream_ref=parsed.upstream_ref,
        ahead_count=parsed.ahead_count,
        behind_count=parsed.behind_count,
        working_tree_fingerprint=working_tree_fp,
        staged_fingerprint=staged_fp,
        unstaged_fingerprint=unstaged_fp,
        changed_files=changed_files,
        staged_files=staged_files,
        untracked_files=untracked_files,
        diff_stat=diff_stat,
        staged_diff_stat=staged_diff_stat,
        recent_commits=recent_commits,
        submodules=parsed.submodules,
    )
