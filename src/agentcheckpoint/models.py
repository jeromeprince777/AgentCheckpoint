"""Versioned Pydantic data models for AgentCheckpoint."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

SCHEMA_VERSION = "1.0.0"
SUPPORTED_SCHEMA_VERSIONS: frozenset[str] = frozenset({"1.0.0"})


class EvidenceStatus(StrEnum):
    """Classification of trust and freshness for checkpoint fields."""

    OBSERVED = "observed"
    AGENT_REPORTED = "agent_reported"
    UNVERIFIED = "unverified"
    STALE = "stale"


class VerificationOutcome(StrEnum):
    """Execution outcome for an approved verification command."""

    PASSED = "passed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    SKIPPED = "skipped"
    INTERRUPTED = "interrupted"


class DriftStatus(StrEnum):
    """Structured status codes emitted during checkpoint verification."""

    VERIFIED_STATE_MATCH = "VERIFIED_STATE_MATCH"
    WORKING_TREE_CHANGED = "WORKING_TREE_CHANGED"
    BRANCH_CHANGED = "BRANCH_CHANGED"
    HEAD_CHANGED = "HEAD_CHANGED"
    REPOSITORY_MISMATCH = "REPOSITORY_MISMATCH"
    CHECKPOINT_CORRUPTED = "CHECKPOINT_CORRUPTED"
    INCOMPLETE_EVIDENCE = "INCOMPLETE_EVIDENCE"


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Normalize any datetime to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def format_utc_iso(value: datetime) -> str:
    """Format a datetime as canonical UTC ISO-8601 with trailing Z."""
    return ensure_utc(value).isoformat().replace("+00:00", "Z")


UtcDatetime = Annotated[
    datetime,
    AfterValidator(ensure_utc),
    PlainSerializer(format_utc_iso, return_type=str, when_used="json"),
]


def generate_checkpoint_id(created_at: datetime | None = None) -> str:
    """Generate a sortable, collision-resistant checkpoint identifier."""
    ts = ensure_utc(created_at or utc_now())
    stamp = ts.strftime("%Y%m%dT%H%M%SZ")
    suffix = secrets.token_hex(4)
    return f"ckpt_{stamp}_{suffix}"


class FileEntry(BaseModel):
    """Metadata and optional content fingerprint for a changed or untracked file."""

    model_config = ConfigDict(extra="forbid")

    path: str
    orig_path: str | None = None
    index_status: str = "."
    worktree_status: str = "."
    staged: bool = False
    unstaged: bool = False
    untracked: bool = False
    deleted: bool = False
    renamed: bool = False
    submodule: bool = False
    binary: bool = False
    size_bytes: int | None = None
    sha256: str | None = None
    excluded_reason: str | None = None


class RepositoryIdentity(BaseModel):
    """Observed identity of the inspected Git repository."""

    model_config = ConfigDict(extra="forbid")

    repo_id: str
    name: str
    root_path: str
    remote_url: str | None = None
    is_worktree: bool = False
    git_dir: str | None = None


class GitStateSnapshot(BaseModel):
    """Observed Git repository state captured via machine-readable Git CLI output."""

    model_config = ConfigDict(extra="forbid")

    evidence_status: EvidenceStatus = EvidenceStatus.OBSERVED
    captured_at: UtcDatetime = Field(default_factory=utc_now)
    repository: RepositoryIdentity
    branch_name: str | None = None
    detached_head: bool = False
    unborn_branch: bool = False
    head_sha: str | None = None
    upstream_ref: str | None = None
    ahead_count: int | None = None
    behind_count: int | None = None
    working_tree_fingerprint: str
    staged_fingerprint: str
    unstaged_fingerprint: str
    changed_files: list[FileEntry] = Field(default_factory=list)
    staged_files: list[FileEntry] = Field(default_factory=list)
    untracked_files: list[FileEntry] = Field(default_factory=list)
    diff_stat: str = ""
    staged_diff_stat: str = ""
    recent_commits: list[str] = Field(default_factory=list)
    submodules: list[str] = Field(default_factory=list)

    @field_validator("evidence_status")
    @classmethod
    def _require_observed_or_stale(cls, value: EvidenceStatus) -> EvidenceStatus:
        if value not in {EvidenceStatus.OBSERVED, EvidenceStatus.STALE}:
            raise ValueError("GitStateSnapshot evidence_status must be 'observed' or 'stale'.")
        return value


class ClaimItem(BaseModel):
    """An agent-reported or unverified engineering claim."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    evidence_status: EvidenceStatus = EvidenceStatus.AGENT_REPORTED

    @field_validator("text")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Claim text must not be empty.")
        return stripped

    @field_validator("evidence_status")
    @classmethod
    def _forbid_observed_claim(cls, value: EvidenceStatus) -> EvidenceStatus:
        if value == EvidenceStatus.OBSERVED:
            raise ValueError("Agent-reported claims cannot be classified as 'observed'.")
        return value


class AgentReportedState(BaseModel):
    """Unverified context reported by the sending agent or developer."""

    model_config = ConfigDict(extra="forbid")

    source_agent: str = "unknown"
    objective: ClaimItem
    acceptance_criteria: list[ClaimItem] = Field(default_factory=list)
    completed_tasks: list[ClaimItem] = Field(default_factory=list)
    pending_tasks: list[ClaimItem] = Field(default_factory=list)
    architectural_decisions: list[ClaimItem] = Field(default_factory=list)
    rejected_approaches: list[ClaimItem] = Field(default_factory=list)
    known_blockers: list[ClaimItem] = Field(default_factory=list)
    suggested_next_action: ClaimItem | None = None
    notes: str = ""
    github_issue: str | None = None
    github_pr: str | None = None

    @field_validator("source_agent")
    @classmethod
    def _normalize_agent(cls, value: str) -> str:
        stripped = value.strip()
        return stripped or "unknown"


class VerificationEvidence(BaseModel):
    """Execution record for a single explicitly configured verification command."""

    model_config = ConfigDict(extra="forbid")

    command_id: str
    argv: list[str]
    started_at: UtcDatetime
    finished_at: UtcDatetime
    duration_seconds: float = Field(ge=0.0)
    exit_code: int | None = None
    outcome: VerificationOutcome
    sanitized_output: str = ""
    output_truncated: bool = False
    pre_fingerprint: str
    post_fingerprint: str
    evidence_status: EvidenceStatus = EvidenceStatus.OBSERVED

    @model_validator(mode="after")
    def _mark_stale_on_fingerprint_shift(self) -> VerificationEvidence:
        if self.pre_fingerprint != self.post_fingerprint:
            self.evidence_status = EvidenceStatus.STALE
        return self


class Checkpoint(BaseModel):
    """Immutable, versioned handoff checkpoint combining observed and reported state."""

    model_config = ConfigDict(extra="forbid")

    checkpoint_id: str = Field(default_factory=generate_checkpoint_id)
    schema_version: str = SCHEMA_VERSION
    created_at: UtcDatetime = Field(default_factory=utc_now)
    observed_git: GitStateSnapshot
    verification_evidence: list[VerificationEvidence] = Field(default_factory=list)
    agent_reported: AgentReportedState
    context_size_bytes: int = Field(default=0, ge=0)
    integrity_checksum: str = ""

    def canonical_payload_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict excluding the integrity checksum."""
        data = self.model_dump(mode="json")
        data["integrity_checksum"] = ""
        return data

    def canonical_payload_bytes(self) -> bytes:
        """Serialize the checkpoint deterministically to UTF-8 canonical JSON bytes."""
        serialized = json.dumps(
            self.canonical_payload_dict(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return serialized.encode("utf-8")

    def compute_checksum(self) -> str:
        """Compute the SHA-256 integrity checksum over the canonical payload."""
        return hashlib.sha256(self.canonical_payload_bytes()).hexdigest()

    def seal(self) -> Checkpoint:
        """Finalize context size and integrity checksum deterministically."""
        raw_bytes = self.model_dump_json().encode("utf-8")
        self.context_size_bytes = len(raw_bytes)
        self.integrity_checksum = self.compute_checksum()
        # Recompute context_size_bytes after setting 64-char hex checksum so size stays accurate.
        self.context_size_bytes = len(self.model_dump_json().encode("utf-8"))
        self.integrity_checksum = self.compute_checksum()
        return self


class DriftFinding(BaseModel):
    """Individual drift or integrity finding from checkpoint verification."""

    model_config = ConfigDict(extra="forbid")

    status: DriftStatus
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class VerificationReport(BaseModel):
    """Aggregated verification result for a checkpoint against current repository state."""

    model_config = ConfigDict(extra="forbid")

    checkpoint_id: str
    checked_at: UtcDatetime = Field(default_factory=utc_now)
    statuses: list[DriftStatus] = Field(default_factory=list)
    findings: list[DriftFinding] = Field(default_factory=list)
    integrity_valid: bool = True
    schema_supported: bool = True
    stale_evidence_ids: list[str] = Field(default_factory=list)
    is_clean_match: bool = False
