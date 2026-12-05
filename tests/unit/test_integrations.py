"""Unit tests for GitHub metadata integration and agent handoff templates."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agentcheckpoint.context.builder import build_handoff_context
from agentcheckpoint.integrations.agents.templates import (
    SUPPORTED_AGENT_TEMPLATES,
    render_agent_handoff,
)
from agentcheckpoint.integrations.github import fetch_github_metadata, normalize_github_number
from agentcheckpoint.models import (
    AgentReportedState,
    Checkpoint,
    ClaimItem,
    GitStateSnapshot,
    RepositoryIdentity,
)


def test_agent_handoff_templates_cover_all_target_agents() -> None:
    now = datetime(2026, 12, 5, 6, 0, 0, tzinfo=UTC)
    ckpt = Checkpoint(
        observed_git=GitStateSnapshot(
            captured_at=now,
            repository=RepositoryIdentity(
                repo_id="repo_1",
                name="demo",
                root_path="/tmp/demo",
            ),
            branch_name="main",
            head_sha="a" * 40,
            working_tree_fingerprint="b" * 64,
            staged_fingerprint="c" * 64,
            unstaged_fingerprint="d" * 64,
        ),
        agent_reported=AgentReportedState(
            source_agent="claude-code",
            objective=ClaimItem(text="Finish CLI docs"),
        ),
    ).seal()
    ctx = build_handoff_context(ckpt)

    for agent_id in (
        "antigravity",
        "claude-code",
        "codex",
        "gemini-cli",
        "cursor",
        "opencode",
    ):
        assert agent_id in SUPPORTED_AGENT_TEMPLATES
        rendered = render_agent_handoff(ctx, agent_id)
        assert "Finish CLI docs" in rendered
        assert "SECURITY NOTICE:" in rendered

    with pytest.raises(ValueError):
        render_agent_handoff(ctx, "unknown-agent")


def test_github_metadata_validation_and_offline_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert normalize_github_number("#42") == 42
    assert normalize_github_number("7") == 7
    assert normalize_github_number("bad;rm") is None

    def _fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["gh"],
            returncode=0,
            stdout='{"number": 12, "title": "Add auth", "state": "OPEN", "url": "https://github.com/o/r/issues/12"}',
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", _fake_run)
    meta = fetch_github_metadata(tmp_path, kind="issue", ref="#12")
    assert meta is not None
    assert meta.number == 12
    assert meta.title == "Add auth"

    def _missing_gh(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("gh missing")

    monkeypatch.setattr(subprocess, "run", _missing_gh)
    assert fetch_github_metadata(tmp_path, kind="pr", ref="5") is None
