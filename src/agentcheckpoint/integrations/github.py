"""Optional read-only GitHub issue and PR metadata lookup via `gh` CLI."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict

_REF_RE = re.compile(r"^#?([1-9][0-9]{0,7})$")


class GitHubMetadata(BaseModel):
    """Read-only metadata fetched from GitHub CLI when available and authenticated."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    number: int
    title: str
    state: str
    url: str


def normalize_github_number(ref: str) -> int | None:
    """Validate and extract an integer issue or PR number from '#123' or '123'."""
    match = _REF_RE.match(ref.strip())
    if not match:
        return None
    return int(match.group(1))


def fetch_github_metadata(
    workspace: Path,
    *,
    kind: str,
    ref: str,
) -> GitHubMetadata | None:
    """Fetch read-only issue or PR metadata via `gh`, returning None if offline or unavailable."""
    if kind not in {"issue", "pr"}:
        raise ValueError("kind must be 'issue' or 'pr'.")

    number = normalize_github_number(ref)
    if number is None:
        return None

    argv = ["gh", kind, "view", str(number), "--json", "number,title,state,url"]
    try:
        proc = subprocess.run(
            argv,
            cwd=workspace,
            capture_output=True,
            text=True,
            encoding="utf-8",
            shell=False,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None

    if proc.returncode != 0 or not proc.stdout.strip():
        return None

    try:
        payload = json.loads(proc.stdout)
        return GitHubMetadata(
            kind=kind,
            number=int(payload["number"]),
            title=str(payload["title"]),
            state=str(payload["state"]),
            url=str(payload["url"]),
        )
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None
