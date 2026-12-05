"""Checkpoint drift detection, stale-evidence checks, and checkpoint diffing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from agentcheckpoint.core.integrity import verify_checkpoint_integrity
from agentcheckpoint.git.inspector import GitInspectionError, inspect_repository
from agentcheckpoint.models import (
    Checkpoint,
    DriftFinding,
    DriftStatus,
    EvidenceStatus,
    FileEntry,
    GitStateSnapshot,
    VerificationOutcome,
    VerificationReport,
    utc_now,
)


class CheckpointDiff(BaseModel):
    """Structured comparison between two checkpoints."""

    model_config = ConfigDict(extra="forbid")

    checkpoint_a_id: str
    checkpoint_b_id: str
    same_repository: bool
    branch_changed: bool
    head_changed: bool
    working_tree_changed: bool
    added_files: list[str] = Field(default_factory=list)
    removed_files: list[str] = Field(default_factory=list)
    modified_files: list[str] = Field(default_factory=list)
    new_completed_tasks: list[str] = Field(default_factory=list)
    new_pending_tasks: list[str] = Field(default_factory=list)
    verification_changes: list[dict[str, Any]] = Field(default_factory=list)


def _index_entries(snapshot: GitStateSnapshot) -> dict[str, FileEntry]:
    combined: dict[str, FileEntry] = {}
    for entry in [*snapshot.changed_files, *snapshot.untracked_files]:
        combined[entry.path] = entry
    return combined


def _compare_file_sets(
    old_snap: GitStateSnapshot,
    new_snap: GitStateSnapshot,
) -> tuple[list[str], list[str], list[str]]:
    old_map = _index_entries(old_snap)
    new_map = _index_entries(new_snap)
    old_paths = set(old_map)
    new_paths = set(new_map)

    added = sorted(new_paths - old_paths)
    removed = sorted(old_paths - new_paths)
    modified: list[str] = []
    for path in sorted(old_paths & new_paths):
        a = old_map[path]
        b = new_map[path]
        if (
            a.sha256 != b.sha256
            or a.index_status != b.index_status
            or a.worktree_status != b.worktree_status
            or a.deleted != b.deleted
            or a.renamed != b.renamed
        ):
            modified.append(path)

    return added, removed, modified


def verify_checkpoint_against_workspace(
    checkpoint: Checkpoint,
    workspace: Path | None = None,
) -> VerificationReport:
    """Verify checkpoint integrity, schema support, repository drift, and evidence freshness."""
    findings: list[DriftFinding] = []
    integrity_res = verify_checkpoint_integrity(checkpoint)
    findings.extend(integrity_res.findings)

    stale_evidence_ids: list[str] = []
    live_git: GitStateSnapshot | None = None
    if workspace is not None:
        try:
            live_git = inspect_repository(workspace)
        except GitInspectionError as exc:
            findings.append(
                DriftFinding(
                    status=DriftStatus.REPOSITORY_MISMATCH,
                    message=str(exc),
                    details={"workspace": workspace.as_posix()},
                )
            )

    if live_git is not None:
        saved_git = checkpoint.observed_git
        if live_git.repository.repo_id != saved_git.repository.repo_id:
            findings.append(
                DriftFinding(
                    status=DriftStatus.REPOSITORY_MISMATCH,
                    message="Current repository identity differs from the checkpoint repository.",
                    details={
                        "checkpoint_repo_id": saved_git.repository.repo_id,
                        "live_repo_id": live_git.repository.repo_id,
                        "checkpoint_repo_name": saved_git.repository.name,
                        "live_repo_name": live_git.repository.name,
                    },
                )
            )
        else:
            if (
                live_git.branch_name != saved_git.branch_name
                or live_git.detached_head != saved_git.detached_head
            ):
                findings.append(
                    DriftFinding(
                        status=DriftStatus.BRANCH_CHANGED,
                        message="Active branch changed since checkpoint creation.",
                        details={
                            "checkpoint_branch": saved_git.branch_name,
                            "live_branch": live_git.branch_name,
                            "checkpoint_detached": saved_git.detached_head,
                            "live_detached": live_git.detached_head,
                        },
                    )
                )

            if (
                live_git.head_sha != saved_git.head_sha
                or live_git.unborn_branch != saved_git.unborn_branch
            ):
                findings.append(
                    DriftFinding(
                        status=DriftStatus.HEAD_CHANGED,
                        message="HEAD commit changed since checkpoint creation.",
                        details={
                            "checkpoint_head": saved_git.head_sha,
                            "live_head": live_git.head_sha,
                        },
                    )
                )

            if live_git.working_tree_fingerprint != saved_git.working_tree_fingerprint:
                added, removed, modified = _compare_file_sets(saved_git, live_git)
                findings.append(
                    DriftFinding(
                        status=DriftStatus.WORKING_TREE_CHANGED,
                        message="Working tree or staging area changed since checkpoint creation.",
                        details={
                            "checkpoint_fingerprint": saved_git.working_tree_fingerprint,
                            "live_fingerprint": live_git.working_tree_fingerprint,
                            "added_files": added,
                            "removed_files": removed,
                            "modified_files": modified,
                        },
                    )
                )

        # Evaluate verification evidence freshness against live repository state.
        for ev in checkpoint.verification_evidence:
            if (
                ev.evidence_status == EvidenceStatus.STALE
                or ev.pre_fingerprint != ev.post_fingerprint
                or ev.post_fingerprint != live_git.working_tree_fingerprint
                or live_git.repository.repo_id != saved_git.repository.repo_id
            ):
                stale_evidence_ids.append(ev.command_id)

        if not checkpoint.verification_evidence:
            findings.append(
                DriftFinding(
                    status=DriftStatus.INCOMPLETE_EVIDENCE,
                    message="Checkpoint contains no observed verification command evidence.",
                )
            )
        elif stale_evidence_ids:
            findings.append(
                DriftFinding(
                    status=DriftStatus.INCOMPLETE_EVIDENCE,
                    message="One or more verification results are stale due to repository changes.",
                    details={"stale_evidence_ids": stale_evidence_ids},
                )
            )
        elif any(
            ev.outcome != VerificationOutcome.PASSED for ev in checkpoint.verification_evidence
        ):
            failed_ids = [
                ev.command_id
                for ev in checkpoint.verification_evidence
                if ev.outcome != VerificationOutcome.PASSED
            ]
            findings.append(
                DriftFinding(
                    status=DriftStatus.INCOMPLETE_EVIDENCE,
                    message="One or more verification checks did not pass.",
                    details={"non_passing_commands": failed_ids},
                )
            )

    repo_drift_statuses = {
        DriftStatus.REPOSITORY_MISMATCH,
        DriftStatus.BRANCH_CHANGED,
        DriftStatus.HEAD_CHANGED,
        DriftStatus.WORKING_TREE_CHANGED,
        DriftStatus.CHECKPOINT_CORRUPTED,
    }
    has_repo_or_integrity_issue = any(f.status in repo_drift_statuses for f in findings)

    statuses: list[DriftStatus] = []
    if not has_repo_or_integrity_issue and live_git is not None:
        statuses.append(DriftStatus.VERIFIED_STATE_MATCH)
    for finding in findings:
        if finding.status not in statuses:
            statuses.append(finding.status)

    return VerificationReport(
        checkpoint_id=checkpoint.checkpoint_id,
        checked_at=utc_now(),
        statuses=statuses,
        findings=findings,
        integrity_valid=integrity_res.integrity_valid,
        schema_supported=integrity_res.schema_supported,
        stale_evidence_ids=stale_evidence_ids,
        is_clean_match=(
            not has_repo_or_integrity_issue
            and integrity_res.integrity_valid
            and integrity_res.schema_supported
        ),
    )


def diff_checkpoints(ckpt_a: Checkpoint, ckpt_b: Checkpoint) -> CheckpointDiff:
    """Compare two saved checkpoints without modifying the workspace."""
    git_a = ckpt_a.observed_git
    git_b = ckpt_b.observed_git
    added, removed, modified = _compare_file_sets(git_a, git_b)

    completed_a = {item.text for item in ckpt_a.agent_reported.completed_tasks}
    completed_b = [item.text for item in ckpt_b.agent_reported.completed_tasks]
    pending_a = {item.text for item in ckpt_a.agent_reported.pending_tasks}
    pending_b = [item.text for item in ckpt_b.agent_reported.pending_tasks]

    ev_a = {ev.command_id: ev.outcome.value for ev in ckpt_a.verification_evidence}
    ev_b = {ev.command_id: ev.outcome.value for ev in ckpt_b.verification_evidence}
    ver_changes: list[dict[str, Any]] = []
    for cmd in sorted(set(ev_a) | set(ev_b)):
        if ev_a.get(cmd) != ev_b.get(cmd):
            ver_changes.append(
                {
                    "command_id": cmd,
                    "before": ev_a.get(cmd),
                    "after": ev_b.get(cmd),
                }
            )

    return CheckpointDiff(
        checkpoint_a_id=ckpt_a.checkpoint_id,
        checkpoint_b_id=ckpt_b.checkpoint_id,
        same_repository=git_a.repository.repo_id == git_b.repository.repo_id,
        branch_changed=(
            git_a.branch_name != git_b.branch_name or git_a.detached_head != git_b.detached_head
        ),
        head_changed=git_a.head_sha != git_b.head_sha,
        working_tree_changed=git_a.working_tree_fingerprint != git_b.working_tree_fingerprint,
        added_files=added,
        removed_files=removed,
        modified_files=modified,
        new_completed_tasks=[t for t in completed_b if t not in completed_a],
        new_pending_tasks=[t for t in pending_b if t not in pending_a],
        verification_changes=ver_changes,
    )
