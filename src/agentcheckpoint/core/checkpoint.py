"""High-level checkpoint initialization and capture workflows."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agentcheckpoint.config import (
    DEFAULT_CONFIG_TEMPLATE,
    load_config,
    local_config_path,
    resolve_database_path,
)
from agentcheckpoint.core.verification import run_verification_suite
from agentcheckpoint.git.inspector import inspect_repository, resolve_repo_root
from agentcheckpoint.models import (
    AgentReportedState,
    Checkpoint,
    ClaimItem,
    EvidenceStatus,
    VerificationEvidence,
)
from agentcheckpoint.storage.repository import CheckpointStore


@dataclass(frozen=True)
class InitResult:
    """Paths initialized for a repository."""

    repo_root: Path
    config_path: Path
    db_path: Path
    created_config: bool


def init_repository_storage(
    workspace: Path,
    *,
    storage_mode: str = "user_data",
    db_override: Path | None = None,
) -> InitResult:
    """Initialize local checkpoint config, gitignore guard, and SQLite database."""
    repo_root = resolve_repo_root(workspace)
    local_dir = repo_root / ".agentcheckpoint"
    local_dir.mkdir(parents=True, exist_ok=True)

    # Ensure `.agentcheckpoint` artifacts are never accidentally committed.
    local_gitignore = local_dir / ".gitignore"
    if not local_gitignore.exists():
        local_gitignore.write_text("*\n", encoding="utf-8")

    cfg_path = local_config_path(repo_root)
    created_config = False
    if not cfg_path.exists():
        content = DEFAULT_CONFIG_TEMPLATE
        if storage_mode == "local_dir":
            content = content.replace('mode = "user_data"', 'mode = "local_dir"')
        cfg_path.write_text(content, encoding="utf-8")
        created_config = True

    cfg = load_config(repo_root)
    db_path = resolve_database_path(repo_root, cfg, db_override=db_override)
    CheckpointStore(db_path)

    return InitResult(
        repo_root=repo_root,
        config_path=cfg_path,
        db_path=db_path,
        created_config=created_config,
    )


def _to_claims(items: list[str] | None, *, status: EvidenceStatus) -> list[ClaimItem]:
    if not items:
        return []
    return [ClaimItem(text=item, evidence_status=status) for item in items if item.strip()]


def capture_checkpoint(
    workspace: Path,
    *,
    objective: str,
    source_agent: str = "manual",
    acceptance_criteria: list[str] | None = None,
    completed_tasks: list[str] | None = None,
    pending_tasks: list[str] | None = None,
    architectural_decisions: list[str] | None = None,
    rejected_approaches: list[str] | None = None,
    known_blockers: list[str] | None = None,
    suggested_next_action: str | None = None,
    notes: str = "",
    github_issue: str | None = None,
    github_pr: str | None = None,
    verify: bool = False,
    verify_commands: list[str] | None = None,
    config_path: Path | None = None,
    db_override: Path | None = None,
) -> Checkpoint:
    """Inspect repository state, optionally run approved verification, and persist a checkpoint."""
    repo_root = resolve_repo_root(workspace)
    cfg = load_config(repo_root, config_path=config_path)

    evidence: list[VerificationEvidence] = []
    if verify and cfg.verification.commands:
        evidence = run_verification_suite(
            repo_root,
            cfg.verification,
            only_commands=verify_commands,
        )

    observed_git = inspect_repository(repo_root)
    for item in evidence:
        if item.post_fingerprint != observed_git.working_tree_fingerprint:
            item.evidence_status = EvidenceStatus.STALE

    next_claim = (
        ClaimItem(text=suggested_next_action, evidence_status=EvidenceStatus.AGENT_REPORTED)
        if suggested_next_action and suggested_next_action.strip()
        else None
    )
    reported = AgentReportedState(
        source_agent=source_agent,
        objective=ClaimItem(text=objective, evidence_status=EvidenceStatus.AGENT_REPORTED),
        acceptance_criteria=_to_claims(acceptance_criteria, status=EvidenceStatus.AGENT_REPORTED),
        completed_tasks=_to_claims(completed_tasks, status=EvidenceStatus.AGENT_REPORTED),
        pending_tasks=_to_claims(pending_tasks, status=EvidenceStatus.AGENT_REPORTED),
        architectural_decisions=_to_claims(
            architectural_decisions, status=EvidenceStatus.AGENT_REPORTED
        ),
        rejected_approaches=_to_claims(rejected_approaches, status=EvidenceStatus.AGENT_REPORTED),
        known_blockers=_to_claims(known_blockers, status=EvidenceStatus.AGENT_REPORTED),
        suggested_next_action=next_claim,
        notes=notes,
        github_issue=github_issue,
        github_pr=github_pr,
    )

    checkpoint = Checkpoint(
        observed_git=observed_git,
        verification_evidence=evidence,
        agent_reported=reported,
    ).seal()

    db_path = resolve_database_path(repo_root, cfg, db_override=db_override)
    store = CheckpointStore(db_path)
    return store.save(checkpoint, max_per_repo=cfg.storage.max_checkpoints_per_repo)
