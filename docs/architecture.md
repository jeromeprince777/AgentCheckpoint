# AgentCheckpoint Architecture

## Design Goals

- **Local-first, zero-cloud**: Operates offline using Python standard library, SQLite, Git CLI, Pydantic, Typer, Rich, and the official MCP Python SDK.
- **Read-only safety by default**: Inspecting Git, verifying checkpoints, resuming context, and exposing MCP inspection tools never mutate the repository working tree or Git history.
- **Explicit trust boundaries**: Observed repository facts and verification command outputs are strictly separated from agent-reported objectives, tasks, decisions, and blockers.

## System Architecture

```mermaid
flowchart TD
    CLI["CLI (Typer + Rich)"] --> Core["Core Engine (capture, verify, drift, integrity)"]
    MCP["Local Stdio MCP Server"] --> Core

    Core --> Git["Git Inspection Engine (porcelain=v2 -z, SHA-256 fingerprint)"]
    Core --> Verify["Verification Runner (approved profiles only, no shell=True)"]
    Core --> Storage["SQLite + Immutable JSON Store"]
    Core --> Context["Context Builder & Redaction"]

    Context --> Reporters["Reporters (Markdown, JSON, Terminal, Agent Templates)"]
```

## Module Responsibilities

| Module | Responsibility |
|---|---|
| `models.py` | Versioned Pydantic v2 schemas (`Checkpoint`, `VerificationEvidence`, `DriftReport`, `EvidenceStatus`) with deterministic canonical JSON serialization and SHA-256 integrity checksums |
| `config.py` | Safe loading of developer-approved verification profiles, storage paths, and context budget settings |
| `git/parser.py` | Pure, cross-platform parser for `git status --porcelain=v2 -z` (handles renames, copies, deletions, binary/unicode paths, submodules, detached HEAD, unborn branches) |
| `git/inspector.py` | Safe `subprocess.run(..., shell=False)` wrapper for read-only Git queries within workspace boundaries |
| `git/fingerprint.py` | Deterministic SHA-256 working-tree fingerprinting over HEAD, index, unstaged changes, and untracked files (with size limits) |
| `core/verification.py` | Opt-in command runner with timeout enforcement, output truncation, secret redaction, and pre/post-execution fingerprint checks |
| `core/integrity.py` | Payload checksum verification and schema version validation |
| `core/drift.py` | Compares a saved checkpoint against live repository state or another checkpoint, surfacing multiple findings and stale verification evidence |
| `core/checkpoint.py` | Orchestrates checkpoint capture, verification, and non-destructive resume context generation |
| `storage/database.py` | SQLite connection management (WAL mode, busy timeout, schema migrations, corruption detection) |
| `storage/repository.py` | Atomic, immutable repository-scoped checkpoint CRUD, filtering, retention, and portable export/import |
| `context/redaction.py` | Secret/credential detection and redaction for diagnostic output and context exports |
| `context/budget.py` | Configurable character/size budgeting that preserves objectives, blockers, and verification status under truncation |
| `context/builder.py` | Builds structured 12-section handoff contexts with explicit untrusted-data framing |
| `reporters/*` | Renders Markdown, JSON, and Rich terminal output |
| `integrations/github.py` | Optional local `gh` CLI metadata lookup (issues/PRs) with graceful offline fallback |
| `integrations/agents/` | Non-executable prompt/handoff templates for Antigravity, Claude Code, Codex, Gemini CLI, Cursor, and OpenCode |
| `cli.py` | Typer CLI exposing `init`, `save`, `status`, `list`, `show`, `verify`, `diff`, `resume`, `export`, `mcp`, `demo` |
| `mcp_server.py` | Local stdio MCP server (read-only by default; explicit flag required to enable `checkpoint_save`) |
