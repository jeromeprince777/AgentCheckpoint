"""Readable Rich terminal output renderers."""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from agentcheckpoint.context.builder import HandoffContext
from agentcheckpoint.core.drift import CheckpointDiff
from agentcheckpoint.models import Checkpoint, GitStateSnapshot, VerificationReport
from agentcheckpoint.storage.repository import CheckpointSummary


def render_git_status_terminal(console: Console, snap: GitStateSnapshot) -> None:
    """Render live observed repository state."""
    branch_label = "(detached HEAD)" if snap.detached_head else (snap.branch_name or "(unknown)")
    if snap.unborn_branch:
        branch_label = f"{branch_label} [unborn]"
    head_label = snap.head_sha[:12] if snap.head_sha else "(none)"

    lines = [
        f"[bold]Repository:[/bold] {snap.repository.name} ({snap.repository.repo_id})",
        f"[bold]Root:[/bold] {snap.repository.root_path}",
        f"[bold]Branch:[/bold] {branch_label}   [bold]HEAD:[/bold] {head_label}",
        f"[bold]Fingerprint:[/bold] {snap.working_tree_fingerprint}",
        (
            f"[bold]Files:[/bold] {len(snap.changed_files)} changed, "
            f"{len(snap.staged_files)} staged, {len(snap.untracked_files)} untracked"
        ),
    ]
    console.print(Panel("\n".join(lines), title="Observed Repository State", border_style="cyan"))


def render_checkpoints_table(console: Console, rows: list[CheckpointSummary]) -> None:
    """Render a table of stored checkpoints."""
    table = Table(title="Checkpoints")
    table.add_column("Checkpoint ID", style="cyan", no_wrap=True)
    table.add_column("Created (UTC)", no_wrap=True)
    table.add_column("Branch")
    table.add_column("Agent")
    table.add_column("Objective")
    for row in rows:
        table.add_row(
            row.checkpoint_id,
            row.created_at,
            row.branch_name or "(detached)",
            row.source_agent,
            row.objective[:60],
        )
    console.print(table)


def render_verification_report_terminal(console: Console, report: VerificationReport) -> None:
    """Render drift and integrity verification findings."""
    style = "green" if report.is_clean_match else "yellow"
    status_line = ", ".join(s.value for s in report.statuses)
    lines = [
        f"[bold]Checkpoint:[/bold] {report.checkpoint_id}",
        f"[bold]Statuses:[/bold] {status_line}",
        f"[bold]Integrity Valid:[/bold] {report.integrity_valid}",
        f"[bold]Schema Supported:[/bold] {report.schema_supported}",
    ]
    if report.stale_evidence_ids:
        lines.append(f"[bold]Stale Evidence:[/bold] {', '.join(report.stale_evidence_ids)}")
    for finding in report.findings:
        lines.append(f"- [{finding.status.value}] {finding.message}")
    console.print(Panel("\n".join(lines), title="Verification Report", border_style=style))


def render_checkpoint_show_terminal(console: Console, ckpt: Checkpoint) -> None:
    """Render a summary of a single checkpoint."""
    lines = [
        f"[bold]ID:[/bold] {ckpt.checkpoint_id} (schema {ckpt.schema_version})",
        f"[bold]Created:[/bold] {ckpt.created_at.isoformat()}",
        f"[bold]Agent:[/bold] {ckpt.agent_reported.source_agent} [dim][agent_reported][/dim]",
        f"[bold]Objective:[/bold] {ckpt.agent_reported.objective.text}",
        (
            f"[bold]Branch:[/bold] {ckpt.observed_git.branch_name or '(detached)'} "
            "[dim][observed][/dim]"
        ),
        f"[bold]HEAD:[/bold] {ckpt.observed_git.head_sha or '(unborn)'}",
        f"[bold]Fingerprint:[/bold] {ckpt.observed_git.working_tree_fingerprint}",
        f"[bold]Checksum:[/bold] {ckpt.integrity_checksum}",
        f"[bold]Verification Commands:[/bold] {len(ckpt.verification_evidence)}",
    ]
    console.print(Panel("\n".join(lines), title="Checkpoint Details", border_style="blue"))


def render_diff_terminal(console: Console, diff: CheckpointDiff) -> None:
    """Render comparison between two checkpoints."""
    lines = [
        f"[bold]Compare:[/bold] {diff.checkpoint_a_id} -> {diff.checkpoint_b_id}",
        f"[bold]Same Repository:[/bold] {diff.same_repository}",
        f"[bold]Branch Changed:[/bold] {diff.branch_changed}",
        f"[bold]HEAD Changed:[/bold] {diff.head_changed}",
        f"[bold]Working Tree Changed:[/bold] {diff.working_tree_changed}",
        f"[bold]Added Files:[/bold] {', '.join(diff.added_files) or '(none)'}",
        f"[bold]Removed Files:[/bold] {', '.join(diff.removed_files) or '(none)'}",
        f"[bold]Modified Files:[/bold] {', '.join(diff.modified_files) or '(none)'}",
    ]
    console.print(Panel("\n".join(lines), title="Checkpoint Diff", border_style="magenta"))


def render_resume_terminal(console: Console, ctx: HandoffContext) -> None:
    """Render non-destructive resume context."""
    border = "yellow" if ctx.drift_warning else "green"
    lines = [
        f"[bold]Checkpoint:[/bold] {ctx.checkpoint_id} (from {ctx.source_agent})",
        f"[bold]Objective:[/bold] {ctx.objective}",
    ]
    if ctx.drift_warning:
        lines.append(f"[bold red]{ctx.drift_warning}[/bold red]")
    lines.append(f"[bold]Next Action:[/bold] {ctx.recommended_next_action}")
    lines.append(f"[dim]{ctx.untrusted_data_notice}[/dim]")
    console.print(Panel("\n".join(lines), title="Resume Handoff (Read-Only)", border_style=border))
