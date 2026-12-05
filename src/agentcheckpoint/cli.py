"""Typer CLI entry point for AgentCheckpoint."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel

from agentcheckpoint import __version__
from agentcheckpoint.config import load_config, resolve_database_path
from agentcheckpoint.context.builder import build_handoff_context
from agentcheckpoint.core.checkpoint import capture_checkpoint, init_repository_storage
from agentcheckpoint.core.demo import run_offline_demo
from agentcheckpoint.core.drift import diff_checkpoints, verify_checkpoint_against_workspace
from agentcheckpoint.git.inspector import GitInspectionError, inspect_repository, resolve_repo_root
from agentcheckpoint.integrations.agents.templates import render_agent_handoff
from agentcheckpoint.integrations.github import fetch_github_metadata
from agentcheckpoint.reporters.json import render_model_json, render_payload_json
from agentcheckpoint.reporters.markdown import render_handoff_markdown
from agentcheckpoint.reporters.terminal import (
    render_checkpoint_show_terminal,
    render_checkpoints_table,
    render_diff_terminal,
    render_git_status_terminal,
    render_resume_terminal,
    render_verification_report_terminal,
)
from agentcheckpoint.storage.database import (
    CheckpointNotFoundError,
    StorageCorruptionError,
    StorageError,
)
from agentcheckpoint.storage.repository import CheckpointStore

app = typer.Typer(
    name="agentcheckpoint",
    help="Local-first, Git-aware checkpoint and handoff system for AI coding agents.",
    no_args_is_help=True,
)
console = Console()
err_console = Console(stderr=True)


class ExportFormat(StrEnum):
    """Supported export formats."""

    MARKDOWN = "markdown"
    JSON = "json"


class ResumeFormat(StrEnum):
    """Supported resume output formats."""

    TERMINAL = "terminal"
    MARKDOWN = "markdown"
    JSON = "json"


def _resolve_store(workspace: Path, db: Path | None) -> tuple[Path | None, CheckpointStore]:
    repo_root: Path | None = None
    try:
        repo_root = resolve_repo_root(workspace)
    except GitInspectionError:
        repo_root = None
    cfg = load_config(repo_root)
    db_path = resolve_database_path(repo_root, cfg, db_override=db)
    return repo_root, CheckpointStore(db_path)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"agentcheckpoint {__version__}")
        raise typer.Exit(0)


@app.callback()
def root_callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show version and exit.",
        ),
    ] = False,
) -> None:
    """AgentCheckpoint CLI."""


@app.command()
def init(
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    storage_mode: Annotated[
        str,
        typer.Option("--storage-mode", help="Storage mode: 'user_data' or 'local_dir'."),
    ] = "user_data",
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Initialize checkpoint configuration and storage for a Git repository."""
    try:
        res = init_repository_storage(workspace, storage_mode=storage_mode, db_override=db)
    except (GitInspectionError, StorageError, ValueError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if json_output:
        typer.echo(
            render_payload_json(
                {
                    "repo_root": res.repo_root.as_posix(),
                    "config_path": res.config_path.as_posix(),
                    "db_path": res.db_path.as_posix(),
                    "created_config": res.created_config,
                }
            )
        )
        return

    console.print(
        Panel(
            f"[bold]Repo Root:[/bold] {res.repo_root}\n"
            f"[bold]Config:[/bold] {res.config_path}\n"
            f"[bold]Database:[/bold] {res.db_path}",
            title="AgentCheckpoint Initialized",
            border_style="green",
        )
    )


@app.command()
def save(
    task: Annotated[
        str, typer.Option("--task", "--objective", "-t", help="Development objective.")
    ],
    agent: Annotated[str, typer.Option("--agent", "-a", help="Source coding agent ID.")] = "manual",
    criteria: Annotated[
        list[str] | None, typer.Option("--criteria", help="Acceptance criterion.")
    ] = None,
    done: Annotated[
        list[str] | None, typer.Option("--done", help="Agent-reported completed task.")
    ] = None,
    pending: Annotated[list[str] | None, typer.Option("--pending", help="Pending task.")] = None,
    decision: Annotated[
        list[str] | None, typer.Option("--decision", help="Architectural decision.")
    ] = None,
    rejected: Annotated[
        list[str] | None, typer.Option("--rejected", help="Rejected approach.")
    ] = None,
    blocker: Annotated[list[str] | None, typer.Option("--blocker", help="Known blocker.")] = None,
    next_action: Annotated[
        str | None, typer.Option("--next-action", help="Suggested next action.")
    ] = None,
    issue: Annotated[str | None, typer.Option("--issue", help="GitHub issue reference.")] = None,
    pr: Annotated[str | None, typer.Option("--pr", help="GitHub PR reference.")] = None,
    fetch_github: Annotated[
        bool,
        typer.Option(
            "--fetch-github",
            help="Optionally fetch read-only issue/PR metadata via local `gh` CLI.",
        ),
    ] = False,
    verify: Annotated[
        bool, typer.Option("--verify/--no-verify", help="Run approved local verification commands.")
    ] = False,
    verify_cmd: Annotated[
        list[str] | None, typer.Option("--verify-cmd", help="Filter verification command names.")
    ] = None,
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    config: Annotated[Path | None, typer.Option("--config", help="Explicit config path.")] = None,
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Capture an immutable checkpoint of observed Git state and agent context."""
    notes_lines: list[str] = []
    if fetch_github:
        if issue:
            issue_meta = fetch_github_metadata(workspace, kind="issue", ref=issue)
            if issue_meta is not None:
                notes_lines.append(
                    f"GitHub Issue #{issue_meta.number} [{issue_meta.state}]: {issue_meta.title}"
                )
        if pr:
            pr_meta = fetch_github_metadata(workspace, kind="pr", ref=pr)
            if pr_meta is not None:
                notes_lines.append(
                    f"GitHub PR #{pr_meta.number} [{pr_meta.state}]: {pr_meta.title}"
                )

    try:
        ckpt = capture_checkpoint(
            workspace,
            objective=task,
            source_agent=agent,
            acceptance_criteria=criteria,
            completed_tasks=done,
            pending_tasks=pending,
            architectural_decisions=decision,
            rejected_approaches=rejected,
            known_blockers=blocker,
            suggested_next_action=next_action,
            notes="\n".join(notes_lines),
            github_issue=issue,
            github_pr=pr,
            verify=verify,
            verify_commands=verify_cmd,
            config_path=config,
            db_override=db,
        )
    except (GitInspectionError, StorageError, ValueError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if json_output:
        typer.echo(render_model_json(ckpt))
        return

    render_checkpoint_show_terminal(console, ckpt)


@app.command()
def status(
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Inspect live observed Git state without modifying the repository."""
    try:
        snap = inspect_repository(workspace)
    except GitInspectionError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if json_output:
        typer.echo(render_model_json(snap))
        return

    render_git_status_terminal(console, snap)


@app.command(name="list")
def list_cmd(
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    all_repos: Annotated[
        bool, typer.Option("--all", help="List checkpoints across all repositories.")
    ] = False,
    branch: Annotated[str | None, typer.Option("--branch", help="Filter by branch name.")] = None,
    agent: Annotated[str | None, typer.Option("--agent", help="Filter by source agent.")] = None,
    query: Annotated[str | None, typer.Option("--query", "-q", help="Search objective/ID.")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Max results.")] = 20,
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """List saved checkpoints."""
    try:
        repo_root, store = _resolve_store(workspace, db)
        repo_id: str | None = None
        if not all_repos and repo_root is not None:
            repo_id = inspect_repository(repo_root).repository.repo_id
        rows = store.list_checkpoints(
            repo_id=repo_id,
            branch=branch,
            agent=agent,
            query=query,
            limit=limit,
        )
    except (GitInspectionError, StorageError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if json_output:
        typer.echo(render_payload_json([row.model_dump(mode="json") for row in rows]))
        return

    render_checkpoints_table(console, rows)


@app.command()
def show(
    checkpoint_id: Annotated[str, typer.Argument(help="Checkpoint ID to inspect.")],
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Display details of a stored checkpoint without modifying the workspace."""
    try:
        _, store = _resolve_store(workspace, db)
        ckpt = store.get(checkpoint_id)
    except CheckpointNotFoundError as exc:
        err_console.print(f"[red]Not found:[/red] {exc}")
        raise typer.Exit(3) from exc
    except StorageError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if json_output:
        typer.echo(render_model_json(ckpt))
        return

    render_checkpoint_show_terminal(console, ckpt)


@app.command()
def verify(
    checkpoint_id: Annotated[str, typer.Argument(help="Checkpoint ID to verify.")],
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Verify checkpoint integrity, schema, and live repository drift (read-only)."""
    try:
        _, store = _resolve_store(workspace, db)
        integrity = store.get_with_integrity(checkpoint_id)
    except CheckpointNotFoundError as exc:
        err_console.print(f"[red]Not found:[/red] {exc}")
        raise typer.Exit(3) from exc
    except StorageCorruptionError as exc:
        err_console.print(f"[red]Corrupted:[/red] {exc}")
        raise typer.Exit(2) from exc
    except StorageError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if integrity.checkpoint is None:
        if json_output:
            typer.echo(
                render_payload_json(
                    {
                        "checkpoint_id": checkpoint_id,
                        "integrity_valid": False,
                        "schema_supported": integrity.schema_supported,
                        "findings": [f.model_dump(mode="json") for f in integrity.findings],
                    }
                )
            )
        else:
            for finding in integrity.findings:
                err_console.print(f"[red]{finding.status.value}:[/red] {finding.message}")
        raise typer.Exit(2)

    report = verify_checkpoint_against_workspace(integrity.checkpoint, workspace)
    if json_output:
        typer.echo(render_model_json(report))
    else:
        render_verification_report_terminal(console, report)

    if not report.is_clean_match:
        raise typer.Exit(2)


@app.command()
def diff(
    checkpoint_a: Annotated[str, typer.Argument(help="Baseline checkpoint ID.")],
    checkpoint_b: Annotated[str, typer.Argument(help="Target checkpoint ID.")],
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Compare two checkpoints without modifying the workspace."""
    try:
        _, store = _resolve_store(workspace, db)
        ckpt_a = store.get(checkpoint_a)
        ckpt_b = store.get(checkpoint_b)
    except CheckpointNotFoundError as exc:
        err_console.print(f"[red]Not found:[/red] {exc}")
        raise typer.Exit(3) from exc
    except StorageError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    diff_res = diff_checkpoints(ckpt_a, ckpt_b)
    if json_output:
        typer.echo(render_model_json(diff_res))
        return

    render_diff_terminal(console, diff_res)


@app.command()
def resume(
    checkpoint_id: Annotated[
        str | None, typer.Argument(help="Checkpoint ID (defaults to latest for repo).")
    ] = None,
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    output_format: Annotated[
        ResumeFormat, typer.Option("--format", "-f", help="Output format.")
    ] = ResumeFormat.MARKDOWN,
    max_chars: Annotated[
        int | None, typer.Option("--max-chars", help="Maximum context character budget.")
    ] = None,
    template: Annotated[
        str | None,
        typer.Option(
            "--template",
            help=(
                "Agent handoff template "
                "(antigravity, claude-code, codex, gemini-cli, cursor, opencode)."
            ),
        ),
    ] = None,
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Generate verified handoff context for resuming work without altering the repository."""
    try:
        repo_root, store = _resolve_store(workspace, db)
        if checkpoint_id is not None:
            ckpt = store.get(checkpoint_id)
        else:
            repo_id = inspect_repository(repo_root).repository.repo_id if repo_root else None
            latest_ckpt = store.latest(repo_id=repo_id)
            if latest_ckpt is None:
                raise CheckpointNotFoundError("No checkpoints found for this repository.")
            ckpt = latest_ckpt
    except CheckpointNotFoundError as exc:
        err_console.print(f"[red]Not found:[/red] {exc}")
        raise typer.Exit(3) from exc
    except (GitInspectionError, StorageError) as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    cfg = load_config(repo_root)
    budget = max_chars if max_chars is not None else cfg.context.default_max_chars
    report = verify_checkpoint_against_workspace(ckpt, workspace)
    ctx = build_handoff_context(ckpt, verification_report=report, max_chars=budget)

    if json_output or output_format == ResumeFormat.JSON:
        typer.echo(render_model_json(ctx))
    elif output_format == ResumeFormat.TERMINAL:
        render_resume_terminal(console, ctx)
    elif template is not None:
        try:
            typer.echo(render_agent_handoff(ctx, template))
        except ValueError as exc:
            err_console.print(f"[red]Error:[/red] {exc}")
            raise typer.Exit(1) from exc
    else:
        typer.echo(render_handoff_markdown(ctx))


@app.command()
def export(
    checkpoint_id: Annotated[str, typer.Argument(help="Checkpoint ID to export.")],
    output_format: Annotated[
        ExportFormat, typer.Option("--format", "-f", help="Export format: markdown or json.")
    ] = ExportFormat.MARKDOWN,
    output_file: Annotated[
        Path | None, typer.Option("--output", "-o", help="Optional output file path.")
    ] = None,
    max_chars: Annotated[
        int | None, typer.Option("--max-chars", help="Max characters for markdown export.")
    ] = None,
    template: Annotated[
        str | None,
        typer.Option("--template", help="Optional agent-specific handoff template."),
    ] = None,
    workspace: Annotated[Path, typer.Option("--workspace", "-C", help="Repository path.")] = Path(
        "."
    ),
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
) -> None:
    """Export a checkpoint to portable Markdown or JSON."""
    try:
        repo_root, store = _resolve_store(workspace, db)
        ckpt = store.get(checkpoint_id)
    except CheckpointNotFoundError as exc:
        err_console.print(f"[red]Not found:[/red] {exc}")
        raise typer.Exit(3) from exc
    except StorageError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1) from exc

    if output_format == ExportFormat.JSON:
        rendered = render_model_json(ckpt)
    else:
        cfg = load_config(repo_root)
        budget = max_chars if max_chars is not None else cfg.context.default_max_chars
        ctx = build_handoff_context(ckpt, max_chars=budget)
        if template is not None:
            try:
                rendered = render_agent_handoff(ctx, template)
            except ValueError as exc:
                err_console.print(f"[red]Error:[/red] {exc}")
                raise typer.Exit(1) from exc
        else:
            rendered = render_handoff_markdown(ctx)

    if output_file is not None:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(rendered, encoding="utf-8")
        console.print(f"Exported checkpoint to {output_file}")
    else:
        typer.echo(rendered)


@app.command()
def mcp(
    workspace: Annotated[
        Path, typer.Option("--workspace", "-C", help="Authorized repository root.")
    ] = Path("."),
    allow_write: Annotated[
        bool,
        typer.Option("--allow-write", help="Enable explicit checkpoint_save MCP tool."),
    ] = False,
    db: Annotated[Path | None, typer.Option("--db", help="Explicit SQLite database path.")] = None,
) -> None:
    """Run the local stdio MCP server (read-only by default)."""
    from agentcheckpoint.mcp_server import run_stdio_server

    run_stdio_server(workspace=workspace, allow_write=allow_write, db_override=db)


@app.command()
def demo(
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON metrics.")] = False,
) -> None:
    """Run an offline reproducible cross-agent handoff and drift demonstration."""
    metrics = run_offline_demo()
    if json_output:
        typer.echo(render_model_json(metrics))
        return

    console.print(
        Panel(
            f"[bold]Checkpoint ID:[/bold] {metrics.checkpoint_id}\n"
            f"[bold]Create Latency:[/bold] {metrics.checkpoint_creation_ms} ms\n"
            f"[bold]Clean Verify:[/bold] {', '.join(metrics.clean_match_statuses)} "
            f"({metrics.clean_verify_ms} ms)\n"
            f"[bold]After Edit Drift:[/bold] {', '.join(metrics.drift_statuses)} "
            f"({metrics.drift_verify_ms} ms)\n"
            f"[bold]Stale Evidence Detected:[/bold] {', '.join(metrics.stale_evidence_ids)}\n"
            f"[bold]Storage Size:[/bold] {metrics.storage_size_bytes} bytes\n"
            f"[bold]Context Export Size:[/bold] {metrics.context_export_bytes} bytes\n"
            f"[bold]Secret Redaction Verified:[/bold] {metrics.redaction_verified}\n"
            f"[bold]Drift Warning Raised on Resume:[/bold] {metrics.drift_warning_present}",
            title="AgentCheckpoint Offline Demo",
            border_style="green",
        )
    )


def main() -> None:
    """CLI entry point."""
    app()


if __name__ == "__main__":
    main()
