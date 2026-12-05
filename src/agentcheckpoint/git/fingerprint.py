"""SHA-256 content and working-tree fingerprinting with sensitive-file exclusions."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath

from agentcheckpoint.models import FileEntry

MAX_HASHABLE_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB

SENSITIVE_BASENAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".git-credentials",
        ".netrc",
        ".npmrc",
        ".pypirc",
        "credentials.json",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "id_rsa",
        "secrets.json",
        "secrets.yaml",
        "secrets.yml",
    }
)

SENSITIVE_SUFFIXES: tuple[str, ...] = (
    ".jks",
    ".key",
    ".kdbx",
    ".p12",
    ".pem",
    ".pfx",
)


def sensitive_exclusion_reason(rel_path: str) -> str | None:
    """Return an exclusion reason if a relative path matches sensitive-file patterns."""
    posix = PurePosixPath(rel_path)
    name = posix.name.lower()
    if name in SENSITIVE_BASENAMES or name.startswith(".env."):
        return "sensitive_file"
    if any(name.endswith(suffix) for suffix in SENSITIVE_SUFFIXES):
        return "sensitive_file"
    if ".agentcheckpoint" in posix.parts:
        return "checkpoint_storage"
    return None


def _is_within_root(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def populate_file_fingerprints(repo_root: Path, entries: list[FileEntry]) -> list[FileEntry]:
    """Safely inspect working-tree files to attach size, binary flag, and SHA-256 hashes."""
    resolved_root = repo_root.resolve()
    enriched: list[FileEntry] = []

    for entry in entries:
        updated = entry.model_copy()
        if updated.deleted or updated.submodule:
            enriched.append(updated)
            continue

        exclusion = sensitive_exclusion_reason(updated.path)
        if exclusion is not None:
            updated.excluded_reason = exclusion
            enriched.append(updated)
            continue

        target = resolved_root / Path(updated.path)
        if not _is_within_root(resolved_root, target):
            updated.excluded_reason = (
                "symlink_outside_workspace" if target.is_symlink() else "path_outside_workspace"
            )
            enriched.append(updated)
            continue

        if not target.exists():
            updated.excluded_reason = "missing_on_disk"
            enriched.append(updated)
            continue

        if target.is_dir():
            updated.excluded_reason = "directory_entry"
            enriched.append(updated)
            continue

        size = target.stat().st_size
        updated.size_bytes = size
        if size > MAX_HASHABLE_FILE_BYTES:
            updated.excluded_reason = "file_too_large"
            enriched.append(updated)
            continue

        digest = hashlib.sha256()
        is_binary = False
        with target.open("rb") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                if not is_binary and b"\x00" in chunk:
                    is_binary = True
                digest.update(chunk)

        updated.binary = is_binary
        updated.sha256 = digest.hexdigest()
        enriched.append(updated)

    return enriched


def compute_staged_fingerprint(index_stage_bytes: bytes) -> str:
    """Compute a deterministic SHA-256 fingerprint of the Git index (`ls-files --stage -z`)."""
    return hashlib.sha256(index_stage_bytes).hexdigest()


def compute_unstaged_fingerprint(entries: list[FileEntry]) -> str:
    """Compute a deterministic SHA-256 fingerprint over unstaged and untracked file states."""
    relevant = [
        {
            "path": e.path,
            "orig_path": e.orig_path,
            "index_status": e.index_status,
            "worktree_status": e.worktree_status,
            "staged": e.staged,
            "unstaged": e.unstaged,
            "untracked": e.untracked,
            "deleted": e.deleted,
            "renamed": e.renamed,
            "submodule": e.submodule,
            "size_bytes": e.size_bytes,
            "sha256": e.sha256,
            "excluded_reason": e.excluded_reason,
        }
        for e in sorted(entries, key=lambda item: (item.path, item.orig_path or ""))
    ]
    payload = json.dumps(relevant, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_working_tree_fingerprint(staged_fingerprint: str, unstaged_fingerprint: str) -> str:
    """Combine staged and unstaged fingerprints into a single working-tree fingerprint."""
    combined = f"staged:{staged_fingerprint}\nunstaged:{unstaged_fingerprint}".encode()
    return hashlib.sha256(combined).hexdigest()
