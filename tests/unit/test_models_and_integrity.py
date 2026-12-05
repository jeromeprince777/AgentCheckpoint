"""Unit tests for checkpoint data models and integrity verification."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from agentcheckpoint.core.integrity import (
    parse_and_verify_checkpoint_json,
    verify_checkpoint_integrity,
)
from agentcheckpoint.models import (
    SCHEMA_VERSION,
    AgentReportedState,
    Checkpoint,
    ClaimItem,
    DriftStatus,
    EvidenceStatus,
    FileEntry,
    GitStateSnapshot,
    RepositoryIdentity,
    VerificationEvidence,
    VerificationOutcome,
)


def _sample_checkpoint() -> Checkpoint:
    naive_dt = datetime(2026, 12, 5, 4, 0, 0)
    git_state = GitStateSnapshot(
        captured_at=naive_dt,
        repository=RepositoryIdentity(
            repo_id="repo_abc123",
            name="demo-repo",
            root_path="/tmp/demo-repo",
        ),
        branch_name="feat/auth",
        head_sha="a" * 40,
        working_tree_fingerprint="b" * 64,
        staged_fingerprint="c" * 64,
        unstaged_fingerprint="d" * 64,
        changed_files=[
            FileEntry(
                path="src/auth.py",
                index_status=".",
                worktree_status="M",
                unstaged=True,
                sha256="e" * 64,
            )
        ],
    )
    reported = AgentReportedState(
        source_agent="claude-code",
        objective=ClaimItem(text="Implement JWT authentication"),
        acceptance_criteria=[ClaimItem(text="Verify token expiry")],
        completed_tasks=[ClaimItem(text="Added token parser")],
        pending_tasks=[ClaimItem(text="Add refresh endpoint")],
        architectural_decisions=[ClaimItem(text="Use HS256 for local tests")],
        rejected_approaches=[ClaimItem(text="Rejected stateful cookie store")],
        known_blockers=[ClaimItem(text="Missing secret rotation test")],
        suggested_next_action=ClaimItem(text="Write refresh endpoint tests"),
    )
    ckpt = Checkpoint(
        checkpoint_id="ckpt_20261205T040000Z_12345678",
        created_at=naive_dt,
        observed_git=git_state,
        verification_evidence=[
            VerificationEvidence(
                command_id="unit-tests",
                argv=["uv", "run", "pytest"],
                started_at=naive_dt,
                finished_at=naive_dt + timedelta(seconds=2),
                duration_seconds=2.0,
                exit_code=0,
                outcome=VerificationOutcome.PASSED,
                sanitized_output="5 passed",
                pre_fingerprint="b" * 64,
                post_fingerprint="b" * 64,
            )
        ],
        agent_reported=reported,
    )
    return ckpt.seal()


def test_claim_item_cannot_be_marked_observed() -> None:
    with pytest.raises(ValidationError):
        ClaimItem(text="Tests pass", evidence_status=EvidenceStatus.OBSERVED)


def test_utc_timestamp_normalization_and_deterministic_seal() -> None:
    ckpt = _sample_checkpoint()
    assert ckpt.schema_version == SCHEMA_VERSION
    assert ckpt.created_at.tzinfo == UTC
    assert ckpt.observed_git.captured_at.tzinfo == UTC
    assert ckpt.context_size_bytes > 0
    assert len(ckpt.integrity_checksum) == 64

    # Re-sealing an identical object produces the exact same checksum.
    first_checksum = ckpt.integrity_checksum
    ckpt.seal()
    assert ckpt.integrity_checksum == first_checksum

    # Converting from another timezone produces identical canonical checksum.
    offset_tz = timezone(timedelta(hours=5, minutes=30))
    ckpt.created_at = ckpt.created_at.astimezone(offset_tz)
    assert ckpt.compute_checksum() == first_checksum


def test_verification_evidence_marks_stale_if_fingerprint_shifted_during_run() -> None:
    now = datetime.now(UTC)
    ev = VerificationEvidence(
        command_id="lint",
        argv=["ruff", "check"],
        started_at=now,
        finished_at=now,
        duration_seconds=0.5,
        exit_code=0,
        outcome=VerificationOutcome.PASSED,
        pre_fingerprint="1" * 64,
        post_fingerprint="2" * 64,
    )
    assert ev.evidence_status == EvidenceStatus.STALE


def test_integrity_detects_tampered_payload() -> None:
    ckpt = _sample_checkpoint()
    ok_res = verify_checkpoint_integrity(ckpt)
    assert ok_res.integrity_valid is True
    assert ok_res.schema_supported is True
    assert ok_res.findings == []

    payload = json.loads(ckpt.model_dump_json())
    payload["agent_reported"]["objective"]["text"] = "Injected objective"
    tampered_res = parse_and_verify_checkpoint_json(json.dumps(payload))
    assert tampered_res.integrity_valid is False
    assert tampered_res.checkpoint is not None
    assert tampered_res.findings[0].status == DriftStatus.CHECKPOINT_CORRUPTED


def test_integrity_rejects_unsupported_schema_and_corrupt_json() -> None:
    ckpt = _sample_checkpoint()
    payload = json.loads(ckpt.model_dump_json())
    payload["schema_version"] = "99.0.0"

    unsupported = parse_and_verify_checkpoint_json(json.dumps(payload))
    assert unsupported.schema_supported is False
    assert unsupported.integrity_valid is False
    assert unsupported.findings[0].status == DriftStatus.CHECKPOINT_CORRUPTED

    invalid_json = parse_and_verify_checkpoint_json("{not valid json")
    assert invalid_json.checkpoint is None
    assert invalid_json.findings[0].status == DriftStatus.CHECKPOINT_CORRUPTED
