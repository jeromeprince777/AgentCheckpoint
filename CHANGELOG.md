# Changelog

All notable changes to AgentCheckpoint are documented in this file.

## [0.1.0] - 2026-12-05

### Added
- Versioned Pydantic v2 checkpoint schema (`1.0.0`) with deterministic UTC timestamps, canonical JSON serialization, and SHA-256 integrity checksums.
- Explicit evidence classification (`observed`, `agent_reported`, `unverified`, `stale`).
- Read-only Git inspection engine via `git -c core.quotePath=false status --porcelain=v2 --branch -z` supporting dirty trees, detached HEAD, unborn branches, renames, deletions, binary/Unicode filenames, submodules, and Git worktrees.
- SHA-256 working-tree, staged, and unstaged fingerprinting with sensitive-file exclusions.
- Opt-in verification command runner (`shell=False`, timeouts, output truncation, secret redaction, pre/post fingerprint staleness checks).
- Drift detection (`VERIFIED_STATE_MATCH`, `WORKING_TREE_CHANGED`, `BRANCH_CHANGED`, `HEAD_CHANGED`, `REPOSITORY_MISMATCH`, `CHECKPOINT_CORRUPTED`, `INCOMPLETE_EVIDENCE`) and checkpoint diffing.
- Atomic, immutable SQLite checkpoint persistence with WAL mode, schema migrations, retention pruning, corruption checks, and portable JSON export/import.
- 12-section context builder with priority-preserving character budgeting, secret redaction, and untrusted-data framing.
- Typer + Rich CLI (`init`, `save`, `status`, `list`, `show`, `verify`, `diff`, `resume`, `export`, `mcp`, `demo`).
- Local `stdio` MCP server (`mcp>=2.0.0`) with read-only defaults, path-traversal guards, and explicit `--allow-write` opt-in.
- Non-executable handoff templates for Antigravity, Claude Code, Codex, Gemini CLI, Cursor, and OpenCode, plus offline `gh` CLI metadata helper.
