"""Integration tests for verification runner and drift detection."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from agentcheckpoint.config import VerificationCommandConfig, VerificationConfig, load_config
from agentcheckpoint.core.drift import diff_checkpoints, verify_checkpoint_against_workspace
from agentcheckpoint.core.verification import run_verification_command, run_verification_suite
from agentcheckpoint.git.inspector import inspect_repository
from agentcheckpoint.models import (
    AgentReportedState,
    Checkpoint,
    ClaimItem,
    DriftStatus,
    EvidenceStatus,
    VerificationOutcome,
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
    (path / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "init")
    return path


def test_verification_suite_outcomes_truncation_and_redaction(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    cfg = VerificationConfig(
        timeout_seconds=10,
        max_output_bytes=512,
        commands=[
            VerificationCommandConfig(
                name="pass-with-secret",
                argv=[
                    sys.executable,
                    "-c",
                    "print('ok TOKEN=' + 'ghp_' + '0'*28 + ' ' + 'A'*800)",
                ],
            ),
            VerificationCommandConfig(
                name="fail-cmd",
                argv=[sys.executable, "-c", "import sys; print('boom'); sys.exit(2)"],
            ),
            VerificationCommandConfig(
                name="disabled-cmd",
                argv=[sys.executable, "-c", "print('skip')"],
                enabled=False,
            ),
            VerificationCommandConfig(
                name="timeout-cmd",
                argv=[sys.executable, "-c", "import time; time.sleep(2)"],
                timeout_seconds=1,
            ),
            VerificationCommandConfig(
                name="missing-bin",
                argv=["nonexistent_binary_xyz_123"],
            ),
        ],
    )
    results = run_verification_suite(repo, cfg)
    by_id = {ev.command_id: ev for ev in results}

    assert by_id["pass-with-secret"].outcome == VerificationOutcome.PASSED
    assert by_id["pass-with-secret"].output_truncated is True
    assert ("ghp_" + "0" * 28) not in by_id["pass-with-secret"].sanitized_output
    assert by_id["pass-with-secret"].evidence_status == EvidenceStatus.OBSERVED

    assert by_id["fail-cmd"].outcome == VerificationOutcome.FAILED
    assert by_id["fail-cmd"].exit_code == 2

    assert by_id["disabled-cmd"].outcome == VerificationOutcome.SKIPPED
    assert by_id["timeout-cmd"].outcome == VerificationOutcome.TIMED_OUT
    assert by_id["missing-bin"].outcome == VerificationOutcome.FAILED


def test_verification_marks_stale_if_command_mutates_repo(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "mutate")
    cmd = VerificationCommandConfig(
        name="mutator",
        argv=[sys.executable, "-c", "open('generated.txt', 'w').write('dirty')"],
    )
    ev = run_verification_command(repo, cmd)
    assert ev.outcome == VerificationOutcome.PASSED
    assert ev.evidence_status == EvidenceStatus.STALE
    assert ev.pre_fingerprint != ev.post_fingerprint


def test_drift_detection_and_diff_checkpoints(tmp_path: Path) -> None:
    repo_a = _init_repo(tmp_path / "repo_a")
    repo_b = _init_repo(tmp_path / "repo_b")
    (repo_b / "other.py").write_text("y = 2\n", encoding="utf-8")
    _git(repo_b, "add", ".")
    _git(repo_b, "commit", "-m", "repo b commit")

    pass_cmd = VerificationCommandConfig(
        name="unit",
        argv=[sys.executable, "-c", "print('1 passed')"],
    )
    ev = run_verification_command(repo_a, pass_cmd)
    git_a1 = inspect_repository(repo_a)
    ckpt_a = Checkpoint(
        observed_git=git_a1,
        verification_evidence=[ev],
        agent_reported=AgentReportedState(
            source_agent="codex",
            objective=ClaimItem(text="Build feature A"),
            completed_tasks=[ClaimItem(text="Step 1")],
            pending_tasks=[ClaimItem(text="Step 2")],
        ),
    ).seal()

    # Exact match right after save
    match_report = verify_checkpoint_against_workspace(ckpt_a, repo_a)
    assert match_report.is_clean_match is True
    assert match_report.statuses == [DriftStatus.VERIFIED_STATE_MATCH]
    assert match_report.stale_evidence_ids == []

    # Modify file -> WORKING_TREE_CHANGED + INCOMPLETE_EVIDENCE (stale)
    (repo_a / "app.py").write_text("x = 99\n", encoding="utf-8")
    dirty_report = verify_checkpoint_against_workspace(ckpt_a, repo_a)
    assert dirty_report.is_clean_match is False
    assert DriftStatus.WORKING_TREE_CHANGED in dirty_report.statuses
    assert DriftStatus.INCOMPLETE_EVIDENCE in dirty_report.statuses
    assert dirty_report.stale_evidence_ids == ["unit"]

    # Commit and switch branch -> BRANCH_CHANGED + HEAD_CHANGED
    _git(repo_a, "checkout", "-b", "feat/new")
    _git(repo_a, "add", "app.py")
    _git(repo_a, "commit", "-m", "update app")
    branch_report = verify_checkpoint_against_workspace(ckpt_a, repo_a)
    assert DriftStatus.BRANCH_CHANGED in branch_report.statuses
    assert DriftStatus.HEAD_CHANGED in branch_report.statuses

    # Save second checkpoint and diff
    git_a2 = inspect_repository(repo_a)
    ckpt_b = Checkpoint(
        observed_git=git_a2,
        verification_evidence=[],
        agent_reported=AgentReportedState(
            source_agent="claude-code",
            objective=ClaimItem(text="Build feature A"),
            completed_tasks=[ClaimItem(text="Step 1"), ClaimItem(text="Step 2")],
            pending_tasks=[],
        ),
    ).seal()
    diff = diff_checkpoints(ckpt_a, ckpt_b)
    assert diff.same_repository is True
    assert diff.branch_changed is True
    assert diff.head_changed is True
    assert diff.new_completed_tasks == ["Step 2"]
    assert len(diff.verification_changes) == 1

    # Different repository -> REPOSITORY_MISMATCH
    mismatch_report = verify_checkpoint_against_workspace(ckpt_a, repo_b)
    assert DriftStatus.REPOSITORY_MISMATCH in mismatch_report.statuses


def test_load_config_from_local_file(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "cfg_repo")
    cfg_dir = repo / ".agentcheckpoint"
    cfg_dir.mkdir()
    (cfg_dir / "config.toml").write_text(
        "[verification]\n"
        "timeout_seconds = 45\n\n"
        "[[verification.commands]]\n"
        'name = "check"\n'
        'argv = ["python", "--version"]\n',
        encoding="utf-8",
    )
    loaded = load_config(repo)
    assert loaded.verification.timeout_seconds == 45
    assert loaded.verification.commands[0].name == "check"
