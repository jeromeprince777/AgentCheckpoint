"""Portable Markdown handoff report renderer."""

from __future__ import annotations

from agentcheckpoint.context.builder import HandoffContext


def _bullet_section(title: str, items: list[str], empty_text: str = "_None recorded._") -> str:
    lines = [f"## {title}", ""]
    if items:
        lines.extend(f"- {item}" for item in items)
    else:
        lines.append(empty_text)
    lines.append("")
    return "\n".join(lines)


def render_handoff_markdown(ctx: HandoffContext) -> str:
    """Render a 12-section HandoffContext into portable Markdown."""
    parts: list[str] = [
        f"# AgentCheckpoint Handoff: `{ctx.checkpoint_id}`",
        "",
        f"> **Schema:** `{ctx.schema_version}` | **Source Agent:** `{ctx.source_agent}` "
        f"| **Context Size:** {ctx.context_chars} chars"
        + (" (truncated to budget)" if ctx.truncated else ""),
        "",
        f"> {ctx.untrusted_data_notice}",
        "",
    ]

    if ctx.drift_warning:
        parts.extend(["## Drift & Staleness Warning", "", f"**{ctx.drift_warning}**", ""])

    parts.extend(
        [
            "## 1. Current Development Objective",
            "",
            ctx.objective,
            "",
            _bullet_section("2. Acceptance Criteria", ctx.acceptance_criteria),
            _bullet_section("3. Verified Repository State", ctx.verified_repository_state),
            _bullet_section("4. Relevant Changed Files", ctx.relevant_changed_files),
            _bullet_section("5. Completed Work", ctx.completed_work),
            _bullet_section("6. Pending Tasks", ctx.pending_tasks),
            _bullet_section("7. Architectural Decisions", ctx.architectural_decisions),
            _bullet_section("8. Previously Rejected Approaches", ctx.rejected_approaches),
            _bullet_section("9. Verified Test Evidence", ctx.verified_test_evidence),
            _bullet_section("10. Stale or Unverified Claims", ctx.stale_or_unverified_claims),
            _bullet_section("11. Known Blockers", ctx.known_blockers),
            "## 12. Recommended Next Action",
            "",
            ctx.recommended_next_action,
            "",
        ]
    )
    return "\n".join(parts)
