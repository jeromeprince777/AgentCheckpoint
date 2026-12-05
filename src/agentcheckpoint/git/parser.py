"""Machine-readable parser for `git status --porcelain=v2 --branch -z` output."""

from __future__ import annotations

from dataclasses import dataclass, field

from agentcheckpoint.models import FileEntry


@dataclass
class ParsedPorcelainStatus:
    """Structured result parsed from NUL-delimited Git porcelain v2 output."""

    branch_name: str | None = None
    detached_head: bool = False
    unborn_branch: bool = False
    head_sha: str | None = None
    upstream_ref: str | None = None
    ahead_count: int | None = None
    behind_count: int | None = None
    entries: list[FileEntry] = field(default_factory=list)
    submodules: list[str] = field(default_factory=list)


def _normalize_git_path(path: str) -> str:
    return path.replace("\\", "/")


def parse_porcelain_v2_z(raw_bytes: bytes) -> ParsedPorcelainStatus:
    """Parse NUL-delimited `git status --porcelain=v2 --branch -z` bytes."""
    result = ParsedPorcelainStatus()
    if not raw_bytes:
        return result

    tokens = raw_bytes.split(b"\x00")
    idx = 0
    total = len(tokens)

    while idx < total:
        token_bytes = tokens[idx]
        idx += 1
        if not token_bytes:
            continue

        record = token_bytes.decode("utf-8", errors="surrogateescape")

        if record.startswith("# "):
            _parse_header_line(record, result)
            continue

        tag = record[0]
        if tag == "1":
            # Format: 1 <XY> <sub> <mH> <mI> <mW> <hH> <hI> <path>
            parts = record.split(" ", 8)
            if len(parts) < 9:
                continue
            xy, sub, path = parts[1], parts[2], _normalize_git_path(parts[8])
            entry = _build_tracked_entry(xy=xy, sub=sub, path=path, orig_path=None, renamed=False)
            result.entries.append(entry)
            if entry.submodule:
                result.submodules.append(path)
        elif tag == "2":
            # Format: 2 <XY> <sub> <mH> <mI> <mW> <hH> <hI> <X><score> <path>\0<origPath>
            parts = record.split(" ", 9)
            if len(parts) < 10:
                continue
            xy, sub, path = parts[1], parts[2], _normalize_git_path(parts[9])
            orig_path: str | None = None
            if idx < total and tokens[idx]:
                orig_path = _normalize_git_path(
                    tokens[idx].decode("utf-8", errors="surrogateescape")
                )
                idx += 1
            entry = _build_tracked_entry(
                xy=xy,
                sub=sub,
                path=path,
                orig_path=orig_path,
                renamed=True,
            )
            result.entries.append(entry)
            if entry.submodule:
                result.submodules.append(path)
        elif tag == "u":
            # Unmerged: u <XY> <sub> <m1> <m2> <m3> <mW> <h1> <h2> <h3> <path>
            parts = record.split(" ", 10)
            if len(parts) < 11:
                continue
            xy, sub, path = parts[1], parts[2], _normalize_git_path(parts[10])
            entry = _build_tracked_entry(xy=xy, sub=sub, path=path, orig_path=None, renamed=False)
            result.entries.append(entry)
        elif tag == "?":
            path = _normalize_git_path(record[2:])
            result.entries.append(
                FileEntry(
                    path=path,
                    index_status="?",
                    worktree_status="?",
                    staged=False,
                    unstaged=True,
                    untracked=True,
                )
            )
        elif tag == "!":
            # Ignored entries are intentionally skipped unless explicitly requested.
            continue

    result.submodules = sorted(set(result.submodules))
    return result


def _parse_header_line(record: str, result: ParsedPorcelainStatus) -> None:
    if record.startswith("# branch.oid "):
        oid = record[len("# branch.oid ") :].strip()
        if oid == "(initial)":
            result.unborn_branch = True
            result.head_sha = None
        else:
            result.head_sha = oid
    elif record.startswith("# branch.head "):
        head = record[len("# branch.head ") :].strip()
        if head == "(detached)":
            result.detached_head = True
            result.branch_name = None
        else:
            result.detached_head = False
            result.branch_name = head
    elif record.startswith("# branch.upstream "):
        result.upstream_ref = record[len("# branch.upstream ") :].strip() or None
    elif record.startswith("# branch.ab "):
        counts = record[len("# branch.ab ") :].strip().split()
        for part in counts:
            if part.startswith("+"):
                result.ahead_count = int(part[1:])
            elif part.startswith("-"):
                result.behind_count = int(part[1:])


def _build_tracked_entry(
    *,
    xy: str,
    sub: str,
    path: str,
    orig_path: str | None,
    renamed: bool,
) -> FileEntry:
    index_status = xy[0] if len(xy) >= 1 else "."
    worktree_status = xy[1] if len(xy) >= 2 else "."
    staged = index_status not in {".", "?"}
    unstaged = worktree_status not in {".", "?"}
    deleted = index_status == "D" or worktree_status == "D"
    is_submodule = sub.startswith("S")
    return FileEntry(
        path=path,
        orig_path=orig_path,
        index_status=index_status,
        worktree_status=worktree_status,
        staged=staged,
        unstaged=unstaged,
        untracked=False,
        deleted=deleted,
        renamed=renamed,
        submodule=is_submodule,
    )
