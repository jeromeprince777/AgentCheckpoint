# AgentCheckpoint

**Local-first, Git-aware checkpoint and handoff system for transferring unfinished software engineering tasks between AI coding agents without trusting unverified claims.**

AgentCheckpoint snapshots observed Git repository state, SHA-256 working-tree fingerprints, and developer-approved verification command results alongside clearly separated agent-reported tasks, architectural decisions, rejected approaches, and blockers.

## Why AgentCheckpoint?

Existing cross-agent tools typically translate raw chat logs or generate unstructured Markdown summaries—propagating hallucinated "tests pass" claims, stale context after files change, and potential secrets or prompt injections. See [docs/competitive-analysis.md](docs/competitive-analysis.md) for a detailed comparison against CatchUp, Agent Relay, Catalyst, and Baton.

AgentCheckpoint enforces three invariants:

1. **Observed Facts vs. Agent Claims:** Every field is explicitly classified as `observed`, `agent_reported`, `unverified`, or `stale`.
2. **Drift & Stale Evidence Detection:** Before resuming work, `verify` and `resume` re-inspect Git state (`porcelain=v2 -z`) and warn if branches, `HEAD`, or working-tree fingerprints changed.
3. **Untrusted Data Boundary:** Checkpoints are portable context artifacts, never executable scripts. Resuming never edits files, alters Git history, or runs commands embedded in checkpoints.

## Installation

Install globally with `uv` (once published on PyPI):

```bash
uv tool install agentcheckpoint
```

Or run from source in a cloned repository:

```bash
uv sync --locked
uv run agentcheckpoint --version
```

## Quickstart

![AgentCheckpoint Terminal Demo](docs/assets/demo.gif)

```bash
# 1. Initialize local config and storage for your Git repository
agentcheckpoint init

# 2. Inspect observed Git state without modifying anything
agentcheckpoint status

# 3. Capture a checkpoint (optionally running approved verification commands in .agentcheckpoint/config.toml)
agentcheckpoint save \
  --task "Implement JWT authentication" \
  --agent claude-code \
  --done "Added token parser" \
  --pending "Add refresh endpoint tests" \
  --decision "Use stateless verification" \
  --rejected "Rejected global mutable session cache" \
  --verify

# 4. Verify repository state before another agent continues
agentcheckpoint verify CHECKPOINT_ID

# 5. Generate a read-only handoff context for the receiving agent
agentcheckpoint resume CHECKPOINT_ID --template codex

# 6. Export portable Markdown or JSON, or run the offline demo
agentcheckpoint export CHECKPOINT_ID --format markdown
agentcheckpoint demo
```

## Architecture

```mermaid
flowchart TD
    CLI["CLI (Typer + Rich)"] --> Core["Core Engine (capture, verify, drift, integrity)"]
    MCP["Local Stdio MCP Server"] --> Core

    Core --> Git["Git Inspection Engine (porcelain=v2 -z, SHA-256)"]
    Core --> Verify["Verification Runner (approved profiles only, shell=False)"]
    Core --> Storage["SQLite + Immutable JSON Store"]
    Core --> Context["Context Builder & Secret Redaction"]

    Context --> Reporters["Markdown / JSON / Terminal / Agent Templates"]
```

## Evidence Classification

| Status | Meaning |
|---|---|
| `observed` | Directly observed via read-only Git CLI or executed local verification profiles |
| `agent_reported` | Claimed by the sending agent or developer (never promoted to `observed`) |
| `unverified` | Lacks corroborating observed verification evidence |
| `stale` | Observed state or test output invalidated by subsequent repository changes |

## Supported Platforms

| Platform | Python | Status |
|---|---|---|
| Linux (`ubuntu-latest`) | 3.11, 3.12, 3.13 | Supported (CI configured) |
| Windows (`windows-latest`) | 3.11, 3.12, 3.13 | Supported & tested locally (Python 3.13) |

## MCP Integration

Start the local `stdio` MCP server in read-only mode (default):

```bash
agentcheckpoint mcp --workspace /path/to/repo
```

Enable explicit checkpoint creation via `--allow-write`:

```bash
agentcheckpoint mcp --workspace /path/to/repo --allow-write
```

See [docs/mcp-integration.md](docs/mcp-integration.md) for tool definitions, security containment, and client configuration examples.

## Documentation

- [Architecture Overview](docs/architecture.md)
- [Competitive Analysis](docs/competitive-analysis.md)
- [Checkpoint Schema (`v1.0.0`)](docs/checkpoint-schema.md)
- [Security & Trust Model](docs/security.md)
- [MCP Integration Guide](docs/mcp-integration.md)
- [Architecture Decision Records](docs/decisions/0001-local-sqlite-and-git-cli.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [Changelog](CHANGELOG.md)

## Known Limitations

- **Pattern-Based Redaction:** Regex redaction catches common token prefixes, private key blocks, and credential assignments, but cannot guarantee 100% detection of custom or obfuscated secrets.
- **Integrity vs. Authenticity:** SHA-256 checksums detect accidental corruption and drift, not malicious local tampering by a process with write access to the SQLite database.
- **Character Budgeting:** Context size limits use character and UTF-8 byte counts rather than model-specific tokenizers.
- **Client Compatibility:** Target agent templates (`antigravity`, `claude-code`, `codex`, `gemini-cli`, `cursor`, `opencode`) and MCP snippets are non-executable formatters/examples; verify client-specific MCP registration against your installed client version.

## Good First Issues

- Add configurable custom redaction regexes in `.agentcheckpoint/config.toml`.
- Add optional `tiktoken` byte/token estimation behind an optional extra.
- Add interactive Textual TUI checkpoint browser (`agentcheckpoint browse`).

## License

MIT License — see [LICENSE](LICENSE).
