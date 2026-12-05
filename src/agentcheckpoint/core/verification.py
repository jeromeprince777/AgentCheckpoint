"""Opt-in verification command runner tied to repository fingerprints."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from agentcheckpoint.config import VerificationCommandConfig, VerificationConfig
from agentcheckpoint.context.redaction import redact_secrets
from agentcheckpoint.git.inspector import inspect_repository
from agentcheckpoint.models import (
    EvidenceStatus,
    VerificationEvidence,
    VerificationOutcome,
    utc_now,
)


def _truncate_output(raw_text: str, max_bytes: int) -> tuple[str, bool]:
    encoded = raw_text.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return raw_text, False

    marker = "\n...[output truncated]...\n"
    marker_bytes = marker.encode("utf-8")
    budget = max(0, max_bytes - len(marker_bytes))
    head_bytes = budget // 2
    tail_bytes = budget - head_bytes
    head = encoded[:head_bytes].decode("utf-8", errors="ignore")
    tail = (
        encoded[len(encoded) - tail_bytes :].decode("utf-8", errors="ignore") if tail_bytes else ""
    )
    return f"{head}{marker}{tail}", True


def _decode_stream(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


def run_verification_command(
    repo_root: Path,
    command: VerificationCommandConfig,
    *,
    default_timeout_seconds: int = 120,
    max_output_bytes: int = 32768,
) -> VerificationEvidence:
    """Execute one explicitly approved verification command without shell=True."""
    pre_snapshot = inspect_repository(repo_root)
    pre_fp = pre_snapshot.working_tree_fingerprint
    started_at = utc_now()

    if not command.enabled:
        finished_at = utc_now()
        return VerificationEvidence(
            command_id=command.name,
            argv=list(command.argv),
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=0.0,
            exit_code=None,
            outcome=VerificationOutcome.SKIPPED,
            sanitized_output="Command disabled in verification configuration.",
            output_truncated=False,
            pre_fingerprint=pre_fp,
            post_fingerprint=pre_fp,
            evidence_status=EvidenceStatus.OBSERVED,
        )

    timeout = command.timeout_seconds or default_timeout_seconds
    t0 = time.monotonic()
    exit_code: int | None = None
    outcome = VerificationOutcome.FAILED
    combined_output = ""

    try:
        proc = subprocess.run(
            command.argv,
            cwd=repo_root,
            capture_output=True,
            shell=False,
            timeout=timeout,
            check=False,
        )
        exit_code = proc.returncode
        outcome = VerificationOutcome.PASSED if proc.returncode == 0 else VerificationOutcome.FAILED
        stdout_text = _decode_stream(proc.stdout)
        stderr_text = _decode_stream(proc.stderr)
        combined_output = "\n".join(part for part in (stdout_text, stderr_text) if part).strip()
    except subprocess.TimeoutExpired as exc:
        outcome = VerificationOutcome.TIMED_OUT
        stdout_text = _decode_stream(exc.stdout)
        stderr_text = _decode_stream(exc.stderr)
        combined_output = "\n".join(
            part
            for part in (
                stdout_text,
                stderr_text,
                f"Command timed out after {timeout} seconds.",
            )
            if part
        ).strip()
    except FileNotFoundError:
        outcome = VerificationOutcome.FAILED
        combined_output = f"Verification executable not found: {command.argv[0]}"
    except KeyboardInterrupt:
        outcome = VerificationOutcome.INTERRUPTED
        combined_output = "Verification command interrupted by user or signal."

    duration = round(time.monotonic() - t0, 4)
    finished_at = utc_now()
    post_snapshot = inspect_repository(repo_root)
    post_fp = post_snapshot.working_tree_fingerprint

    truncated_output, was_truncated = _truncate_output(combined_output, max_output_bytes)
    redacted = redact_secrets(truncated_output)

    status = EvidenceStatus.STALE if pre_fp != post_fp else EvidenceStatus.OBSERVED

    return VerificationEvidence(
        command_id=command.name,
        argv=list(command.argv),
        started_at=started_at,
        finished_at=finished_at,
        duration_seconds=duration,
        exit_code=exit_code,
        outcome=outcome,
        sanitized_output=redacted.text,
        output_truncated=was_truncated,
        pre_fingerprint=pre_fp,
        post_fingerprint=post_fp,
        evidence_status=status,
    )


def run_verification_suite(
    repo_root: Path,
    config: VerificationConfig,
    *,
    only_commands: list[str] | None = None,
) -> list[VerificationEvidence]:
    """Execute all selected commands from a trusted VerificationConfig."""
    selected = set(only_commands) if only_commands else None
    results: list[VerificationEvidence] = []

    for command in config.commands:
        if selected is not None and command.name not in selected:
            continue
        evidence = run_verification_command(
            repo_root,
            command,
            default_timeout_seconds=config.timeout_seconds,
            max_output_bytes=config.max_output_bytes,
        )
        results.append(evidence)
        if evidence.outcome == VerificationOutcome.INTERRUPTED:
            break

    return results
