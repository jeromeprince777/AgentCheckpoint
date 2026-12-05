"""Integration tests for all Typer CLI commands and read-only safety."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentcheckpoint.cli import app
from agentcheckpoint.integrations.github import GitHubMetadata

runner = CliRunner()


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
    _git(path, "config", "user.name", "CLI Tester")
    _git(path, "config", "user.email", "cli@example.com")
    (path / "app.py").write_text("value = 1\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "initial")
    return path


def test_cli_full_workflow_and_read_only_resume(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "cli_repo")
    db_path = tmp_path / "cli.db"

    ver = runner.invoke(app, ["--version"])
    assert ver.exit_code == 0
    assert "0.1.0" in ver.stdout

    init_res = runner.invoke(
        app,
        ["init", "--workspace", str(repo), "--db", str(db_path), "--json"],
    )
    assert init_res.exit_code == 0
    init_data = json.loads(init_res.stdout)
    assert Path(init_data["config_path"]).exists()

    # Configure an approved verification command
    Path(init_data["config_path"]).write_text(
        "[verification]\ntimeout_seconds = 30\n\n"
        "[[verification.commands]]\n"
        'name = "smoke"\n'
        f'argv = [{sys.executable!r}, "-c", "print(\'smoke ok\')"]\n',
        encoding="utf-8",
    )

    status_res = runner.invoke(app, ["status", "-C", str(repo), "--json"])
    assert status_res.exit_code == 0
    assert json.loads(status_res.stdout)["branch_name"] == "main"

    # Modify file and save first checkpoint with --verify
    (repo / "app.py").write_text("value = 2\n", encoding="utf-8")
    save1 = runner.invoke(
        app,
        [
            "save",
            "--task",
            "Implement auth",
            "--agent",
            "claude-code",
            "--done",
            "Updated app.py",
            "--pending",
            "Add tests",
            "--verify",
            "-C",
            str(repo),
            "--db",
            str(db_path),
            "--json",
        ],
    )
    assert save1.exit_code == 0
    ckpt1_id = json.loads(save1.stdout)["checkpoint_id"]

    # List, show, verify clean match
    list_res = runner.invoke(app, ["list", "-C", str(repo), "--db", str(db_path), "--json"])
    assert list_res.exit_code == 0
    assert len(json.loads(list_res.stdout)) == 1

    show_res = runner.invoke(app, ["show", ckpt1_id, "-C", str(repo), "--db", str(db_path)])
    assert show_res.exit_code == 0
    assert ckpt1_id in show_res.stdout

    verify_ok = runner.invoke(
        app, ["verify", ckpt1_id, "-C", str(repo), "--db", str(db_path), "--json"]
    )
    assert verify_ok.exit_code == 0
    assert json.loads(verify_ok.stdout)["is_clean_match"] is True

    # Export markdown & json
    md_out = tmp_path / "handoff.md"
    exp_md = runner.invoke(
        app,
        [
            "export",
            ckpt1_id,
            "--format",
            "markdown",
            "--output",
            str(md_out),
            "-C",
            str(repo),
            "--db",
            str(db_path),
        ],
    )
    assert exp_md.exit_code == 0
    assert "Implement auth" in md_out.read_text(encoding="utf-8")

    exp_json = runner.invoke(
        app,
        ["export", ckpt1_id, "--format", "json", "-C", str(repo), "--db", str(db_path)],
    )
    assert exp_json.exit_code == 0
    assert ckpt1_id in exp_json.stdout

    # Mutate repo after checkpoint -> verify returns exit code 2, resume warns & does NOT edit file
    (repo / "app.py").write_text("value = 999\n", encoding="utf-8")
    verify_drift = runner.invoke(app, ["verify", ckpt1_id, "-C", str(repo), "--db", str(db_path)])
    assert verify_drift.exit_code == 2

    resume_res = runner.invoke(app, ["resume", ckpt1_id, "-C", str(repo), "--db", str(db_path)])
    assert resume_res.exit_code == 0
    assert "Drift & Staleness Warning" in resume_res.stdout
    assert (repo / "app.py").read_text(encoding="utf-8") == "value = 999\n"

    # Save second checkpoint and diff
    save2 = runner.invoke(
        app,
        ["save", "--task", "Continue auth", "-C", str(repo), "--db", str(db_path), "--json"],
    )
    assert save2.exit_code == 0
    ckpt2_id = json.loads(save2.stdout)["checkpoint_id"]

    diff_res = runner.invoke(
        app,
        ["diff", ckpt1_id, ckpt2_id, "-C", str(repo), "--db", str(db_path), "--json"],
    )
    assert diff_res.exit_code == 0
    assert json.loads(diff_res.stdout)["working_tree_changed"] is True

    # Missing checkpoint -> exit code 3
    missing = runner.invoke(app, ["show", "ckpt_missing", "-C", str(repo), "--db", str(db_path)])
    assert missing.exit_code == 3


def test_cli_demo_command() -> None:
    res = runner.invoke(app, ["demo", "--json"])
    assert res.exit_code == 0
    metrics = json.loads(res.stdout)
    assert metrics["clean_match_statuses"] == ["VERIFIED_STATE_MATCH"]
    assert "WORKING_TREE_CHANGED" in metrics["drift_statuses"]
    assert metrics["stale_evidence_ids"] == ["unit-tests"]
    assert metrics["redaction_verified"] is True
    assert metrics["drift_warning_present"] is True

    human = runner.invoke(app, ["demo"])
    assert human.exit_code == 0
    assert "AgentCheckpoint Offline Demo" in human.stdout


def test_cli_terminal_renderers(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "term_repo")
    db_path = tmp_path / "term.db"
    assert runner.invoke(app, ["init", "-C", str(repo), "--db", str(db_path)]).exit_code == 0
    assert runner.invoke(app, ["status", "-C", str(repo)]).exit_code == 0

    s1 = runner.invoke(
        app,
        ["save", "--task", "T1", "-C", str(repo), "--db", str(db_path), "--json"],
    )
    c1 = json.loads(s1.stdout)["checkpoint_id"]
    (repo / "app.py").write_text("value = 10\n", encoding="utf-8")
    s2 = runner.invoke(
        app,
        ["save", "--task", "T2", "-C", str(repo), "--db", str(db_path), "--json"],
    )
    c2 = json.loads(s2.stdout)["checkpoint_id"]

    assert runner.invoke(app, ["list", "-C", str(repo), "--db", str(db_path)]).exit_code == 0
    assert (
        runner.invoke(app, ["diff", c1, c2, "-C", str(repo), "--db", str(db_path)]).exit_code == 0
    )
    assert (
        runner.invoke(
            app,
            ["resume", "--format", "terminal", "-C", str(repo), "--db", str(db_path)],
        ).exit_code
        == 0
    )
    tmpl = runner.invoke(
        app,
        ["resume", c1, "--template", "codex", "-C", str(repo), "--db", str(db_path)],
    )
    assert tmpl.exit_code == 0
    assert "Target Agent:** OpenAI Codex" in tmpl.stdout


def test_cli_save_fetch_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _init_repo(tmp_path / "gh_repo")
    db_path = tmp_path / "gh.db"

    def _fake_fetch(workspace: Path, *, kind: str, ref: str) -> GitHubMetadata:
        num = int(ref.lstrip("#"))
        return GitHubMetadata(
            kind=kind,
            number=num,
            title=f"Mock {kind} {ref}",
            state="OPEN",
            url=f"https://github.com/o/r/issues/{num}",
        )

    monkeypatch.setattr("agentcheckpoint.cli.fetch_github_metadata", _fake_fetch)
    res = runner.invoke(
        app,
        [
            "save",
            "--task",
            "Integrate metadata",
            "--issue",
            "#14",
            "--pr",
            "#15",
            "--fetch-github",
            "-C",
            str(repo),
            "--db",
            str(db_path),
            "--json",
        ],
    )
    assert res.exit_code == 0
    notes = json.loads(res.stdout)["agent_reported"]["notes"]
    assert "GitHub Issue #14 [OPEN]: Mock issue #14" in notes
    assert "GitHub PR #15 [OPEN]: Mock pr #15" in notes
