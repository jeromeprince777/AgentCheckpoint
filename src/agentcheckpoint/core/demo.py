"""Reproducible offline synthetic Git repository demonstration and benchmark."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from agentcheckpoint.context.builder import build_handoff_context
from agentcheckpoint.context.redaction import redact_secrets
from agentcheckpoint.core.checkpoint import capture_checkpoint, init_repository_storage
from agentcheckpoint.core.drift import verify_checkpoint_against_workspace
from agentcheckpoint.models import DriftStatus
from agentcheckpoint.reporters.markdown import render_handoff_markdown


class DemoMetrics(BaseModel):
    """Observed measurements from the reproducible offline handoff demonstration."""

    model_config = ConfigDict(extra="forbid")

    checkpoint_id: str
    checkpoint_creation_ms: float
    clean_verify_ms: float
    drift_verify_ms: float
    storage_size_bytes: int
    context_export_bytes: int
    clean_match_statuses: list[str]
    drift_statuses: list[str]
    stale_evidence_ids: list[str]
    redaction_verified: bool
    drift_warning_present: bool


def _run_git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        shell=False,
        check=True,
    )


def run_offline_demo() -> DemoMetrics:
    """Run the 9-step offline cross-agent handoff demonstration in a temp Git repo."""
    with tempfile.TemporaryDirectory(prefix="agentcheckpoint_demo_") as tmp_dir:
        tmp = Path(tmp_dir)
        repo = tmp / "synthetic_repo"
        repo.mkdir(parents=True, exist_ok=True)
        db_path = tmp / "demo_checkpoints.db"

        _run_git(repo, "init", "-b", "main")
        _run_git(repo, "config", "user.name", "Demo Agent")
        _run_git(repo, "config", "user.email", "demo@example.invalid")

        (repo / "auth.py").write_text(
            "def verify(token: str) -> bool:\n    return False\n", encoding="utf-8"
        )
        _run_git(repo, "add", ".")
        _run_git(repo, "commit", "-m", "initial commit")

        # 1-2. Agent starts task and modifies repository.
        init_res = init_repository_storage(repo, db_override=db_path)
        script = "import auth; assert auth.verify('tok'); print('1 passed')"
        init_res.config_path.write_text(
            "[verification]\ntimeout_seconds = 30\n\n"
            "[[verification.commands]]\n"
            'name = "unit-tests"\n'
            f'argv = [{sys.executable!r}, "-B", "-c", {script!r}]\n',
            encoding="utf-8",
        )
        (repo / "auth.py").write_text(
            "def verify(token: str) -> bool:\n    return token == 'tok'\n",
            encoding="utf-8",
        )

        # 3-4. Run approved verification and capture checkpoint.
        t0 = time.perf_counter()
        ckpt = capture_checkpoint(
            repo,
            objective="Implement token verification and refresh flow",
            source_agent="claude-code",
            acceptance_criteria=["verify() validates signed token", "refresh endpoint covered"],
            completed_tasks=["Implemented initial verify() stub"],
            pending_tasks=["Add token expiry check"],
            architectural_decisions=["Keep verification stateless"],
            rejected_approaches=["Rejected in-memory session dict"],
            known_blockers=["Refresh endpoint not yet wired"],
            suggested_next_action="Add expiry validation in auth.py",
            verify=True,
            db_override=db_path,
        )
        create_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # 5-6. Receiving agent verifies checkpoint against untouched repository.
        t1 = time.perf_counter()
        clean_report = verify_checkpoint_against_workspace(ckpt, repo)
        clean_ms = round((time.perf_counter() - t1) * 1000.0, 2)

        clean_ctx = build_handoff_context(ckpt, verification_report=clean_report)
        md_export = render_handoff_markdown(clean_ctx)

        # 7-9. Working tree changes after checkpoint -> stale evidence + drift warning.
        (repo / "auth.py").write_text(
            "def verify(token: str) -> bool:\n    return False  # edited after checkpoint\n",
            encoding="utf-8",
        )
        t2 = time.perf_counter()
        drift_report = verify_checkpoint_against_workspace(ckpt, repo)
        drift_ms = round((time.perf_counter() - t2) * 1000.0, 2)
        drift_ctx = build_handoff_context(ckpt, verification_report=drift_report)

        # Redaction effectiveness check against synthetic token fixture.
        fake_token = "ghp_" + ("0" * 28)
        synthetic = f"GITHUB_TOKEN={fake_token}"
        redacted = redact_secrets(synthetic)
        redaction_ok = fake_token not in redacted.text and redacted.redaction_count >= 1

        storage_bytes = db_path.stat().st_size if db_path.exists() else 0

        return DemoMetrics(
            checkpoint_id=ckpt.checkpoint_id,
            checkpoint_creation_ms=create_ms,
            clean_verify_ms=clean_ms,
            drift_verify_ms=drift_ms,
            storage_size_bytes=storage_bytes,
            context_export_bytes=len(md_export.encode("utf-8")),
            clean_match_statuses=[s.value for s in clean_report.statuses],
            drift_statuses=[s.value for s in drift_report.statuses],
            stale_evidence_ids=drift_report.stale_evidence_ids,
            redaction_verified=redaction_ok,
            drift_warning_present=(
                drift_ctx.drift_warning is not None
                and DriftStatus.WORKING_TREE_CHANGED in drift_report.statuses
            ),
        )
