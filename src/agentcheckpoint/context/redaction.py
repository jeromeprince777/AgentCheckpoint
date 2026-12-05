"""Deterministic secret detection and redaction for logs and handoff contexts."""

from __future__ import annotations

import re
from dataclasses import dataclass

REDACTED_PLACEHOLDER = "[REDACTED_SECRET]"

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.MULTILINE,
        ),
    ),
    (
        "github_token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    ),
    (
        "openai_or_anthropic_key",
        re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b"),
    ),
    (
        "aws_access_key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    (
        "google_api_key",
        re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"),
    ),
    (
        "slack_or_pypi_token",
        re.compile(
            r"\b(?:xox[baprs]-[A-Za-z0-9-]{10,}|pypi-[A-Za-z0-9_-]{20,}|npm_[A-Za-z0-9]{20,})\b"
        ),
    ),
    (
        "bearer_header",
        re.compile(r"(?i)\b(Authorization\s*:\s*(?:Bearer|Basic)\s+)([^\s\"']{8,})"),
    ),
    (
        "url_credentials",
        re.compile(r"(https?://)([^:/\s@]+:[^@/\s]+)(@)"),
    ),
    (
        "env_secret_assignment",
        re.compile(
            r"(?im)\b([A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY|ACCESS_KEY)"
            r"[A-Z0-9_]*)\s*([=:])\s*(['\"]?)([^\s'\"\r\n]{6,})\3"
        ),
    ),
)


@dataclass(frozen=True)
class RedactionResult:
    """Result of scanning and redacting text."""

    text: str
    redaction_count: int
    matched_rules: tuple[str, ...]


def redact_secrets(text: str) -> RedactionResult:
    """Redact known credential patterns from arbitrary diagnostic or context text."""
    if not text:
        return RedactionResult(text="", redaction_count=0, matched_rules=())

    redacted = text
    total_count = 0
    matched: list[str] = []

    for rule_name, pattern in _PATTERNS:
        if rule_name == "bearer_header":
            redacted, count = pattern.subn(rf"\1{REDACTED_PLACEHOLDER}", redacted)
        elif rule_name == "url_credentials":
            redacted, count = pattern.subn(rf"\1{REDACTED_PLACEHOLDER}\3", redacted)
        elif rule_name == "env_secret_assignment":
            matches_replaced = 0

            def _replace_env(match: re.Match[str]) -> str:
                nonlocal matches_replaced
                if match.group(4) == REDACTED_PLACEHOLDER:
                    return match.group(0)
                matches_replaced += 1
                return (
                    f"{match.group(1)}{match.group(2)}{match.group(3)}"
                    f"{REDACTED_PLACEHOLDER}{match.group(3)}"
                )

            redacted = pattern.sub(_replace_env, redacted)
            count = matches_replaced
        else:
            redacted, count = pattern.subn(REDACTED_PLACEHOLDER, redacted)

        if count > 0:
            total_count += count
            matched.append(rule_name)

    return RedactionResult(
        text=redacted,
        redaction_count=total_count,
        matched_rules=tuple(matched),
    )
