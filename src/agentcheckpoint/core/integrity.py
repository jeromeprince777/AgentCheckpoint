"""Checkpoint payload integrity and schema version validation."""

from __future__ import annotations

import hmac
import json
from typing import Any

from pydantic import ValidationError

from agentcheckpoint.models import (
    SUPPORTED_SCHEMA_VERSIONS,
    Checkpoint,
    DriftFinding,
    DriftStatus,
)


class IntegrityCheckResult:
    """Result of validating schema version, structure, and SHA-256 checksum."""

    def __init__(
        self,
        checkpoint: Checkpoint | None,
        findings: list[DriftFinding],
        integrity_valid: bool,
        schema_supported: bool,
    ) -> None:
        self.checkpoint = checkpoint
        self.findings = findings
        self.integrity_valid = integrity_valid
        self.schema_supported = schema_supported


def verify_checkpoint_integrity(checkpoint: Checkpoint) -> IntegrityCheckResult:
    """Validate schema version and SHA-256 checksum on an instantiated Checkpoint."""
    findings: list[DriftFinding] = []
    schema_supported = checkpoint.schema_version in SUPPORTED_SCHEMA_VERSIONS
    if not schema_supported:
        findings.append(
            DriftFinding(
                status=DriftStatus.CHECKPOINT_CORRUPTED,
                message=f"Unsupported checkpoint schema version: {checkpoint.schema_version}",
                details={"schema_version": checkpoint.schema_version},
            )
        )

    expected = checkpoint.compute_checksum()
    integrity_valid = bool(checkpoint.integrity_checksum) and hmac.compare_digest(
        checkpoint.integrity_checksum, expected
    )
    if not integrity_valid:
        findings.append(
            DriftFinding(
                status=DriftStatus.CHECKPOINT_CORRUPTED,
                message=(
                    "Checkpoint integrity checksum mismatch; payload may be corrupted or modified."
                ),
                details={
                    "expected_checksum": expected,
                    "recorded_checksum": checkpoint.integrity_checksum,
                },
            )
        )

    return IntegrityCheckResult(
        checkpoint=checkpoint,
        findings=findings,
        integrity_valid=integrity_valid,
        schema_supported=schema_supported,
    )


def parse_and_verify_checkpoint_json(raw_json: str) -> IntegrityCheckResult:
    """Parse untrusted JSON text into a Checkpoint and verify schema and checksum."""
    try:
        raw_data: Any = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        return IntegrityCheckResult(
            checkpoint=None,
            findings=[
                DriftFinding(
                    status=DriftStatus.CHECKPOINT_CORRUPTED,
                    message=f"Invalid checkpoint JSON payload: {exc.msg}",
                    details={"lineno": exc.lineno, "colno": exc.colno},
                )
            ],
            integrity_valid=False,
            schema_supported=False,
        )

    if not isinstance(raw_data, dict):
        return IntegrityCheckResult(
            checkpoint=None,
            findings=[
                DriftFinding(
                    status=DriftStatus.CHECKPOINT_CORRUPTED,
                    message="Checkpoint payload root must be a JSON object.",
                )
            ],
            integrity_valid=False,
            schema_supported=False,
        )

    schema_version = raw_data.get("schema_version")
    if not isinstance(schema_version, str) or schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        return IntegrityCheckResult(
            checkpoint=None,
            findings=[
                DriftFinding(
                    status=DriftStatus.CHECKPOINT_CORRUPTED,
                    message=f"Unsupported or missing checkpoint schema version: {schema_version!r}",
                    details={"schema_version": schema_version},
                )
            ],
            integrity_valid=False,
            schema_supported=False,
        )

    try:
        checkpoint = Checkpoint.model_validate(raw_data)
    except ValidationError as exc:
        return IntegrityCheckResult(
            checkpoint=None,
            findings=[
                DriftFinding(
                    status=DriftStatus.CHECKPOINT_CORRUPTED,
                    message="Checkpoint payload failed schema validation.",
                    details={"error_count": exc.error_count()},
                )
            ],
            integrity_valid=False,
            schema_supported=True,
        )

    return verify_checkpoint_integrity(checkpoint)
