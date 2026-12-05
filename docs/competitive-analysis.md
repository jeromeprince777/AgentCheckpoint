# Competitive Analysis & Product Differentiation

## Overview

Before implementing StintLock, we evaluated existing cross-agent handoff, session portability, and checkpoint tools to ensure StintLock addresses verified engineering gaps rather than duplicating conversation-history converters or Markdown summary generators.

## Evaluated Tools

| Tool | Primary Mechanism | Target Problem | Key Limitations Relative to StintLock |
|---|---|---|---|
| **CatchUp** (`wilbeibi/catchup`) | Parses and translates local session transcripts between coding agents (Claude Code, Codex, Cursor, OpenCode, etc.) | Resuming an interrupted chat session in another agent | Relies on proprietary agent session formats; trusts chat claims without verifying repository state; no independent test execution or stale-evidence detection |
| **Agent Relay** (`AgentWorkforce/relay`, `robbin/agent-relay`) | Multi-agent messaging/control plane (WebSockets, virtual FS) or Git-tracked Markdown task files | Multi-agent coordination and task routing | `AgentWorkforce/relay` requires heavier daemon/orchestration runtime; `robbin/agent-relay` lacks schema-validated evidence classification, SHA-256 working-tree fingerprinting, and automated drift/staleness detection |
| **Catalyst** (`akashrtd/catalyst`) | Rust TUI coding agent with built-in context engine (token budgeting, sliding window) | Context rot within a single coding agent | Coupled to its own agent runtime rather than an agent-independent portable standard across Antigravity, Claude Code, Codex, Gemini CLI, Cursor, and OpenCode |
| **Baton** (`@kasabeh/baton-mcp`) | Lossless round-trip conversation converter and MCP server | Converting chat threads between clients | Transfers conversation logs (high token overhead, potential secret leakage, prompt-injection exposure) without cryptographic state fingerprinting or observed vs. claimed separation |
| **Ad-hoc Markdown Handoffs** | Prompt-generated `HANDOFF.md` summaries | Quick manual copy-paste between sessions | Unstructured, unvalidated, prone to agent self-report bias ("all tests pass" without fresh evidence), and cannot detect post-handoff repository drift |

## StintLock Differentiation

StintLock treats a handoff as a **verifiable engineering state snapshot**, not a chat transcript:

1. **Observed Facts vs. Agent Claims (`EvidenceStatus`)**: Every field is explicitly classified as `observed`, `agent_reported`, `unverified`, or `stale`. An agent claiming a task is done never upgrades a task or check to `observed`.
2. **Git-Backed State & SHA-256 Fingerprinting**: Uses machine-readable `git status --porcelain=v2 -z` and content hashing across staged, unstaged, and untracked files to fingerprint the exact workspace state.
3. **Independently Collected Verification Evidence**: Executes only developer-approved profile commands (`pyproject.toml` / `.stintlock/config.toml`) via `subprocess` without `shell=True`, capturing start/finish UTC timestamps, exit codes, pre/post fingerprints, and sanitized output.
4. **Drift & Stale Evidence Detection**: Detects `REPOSITORY_MISMATCH`, `BRANCH_CHANGED`, `HEAD_CHANGED`, `WORKING_TREE_CHANGED`, `CHECKPOINT_CORRUPTED`, and `INCOMPLETE_EVIDENCE` before a receiving agent touches the codebase.
5. **Untrusted Data Boundary**: Checkpoints are portable context artifacts, never executable scripts. Imported or resumed checkpoints never run embedded commands, overwrite working tree files, or alter Git state.
6. **Privacy-Preserving Local Storage**: Stores checkpoints in per-user OS application data directories (or an explicitly gitignored workspace store) using SQLite + immutable versioned JSON payloads with regex/entropy secret redaction on exports and diagnostics.

## Package & Repository Name Verification

- **GitHub Repository**: `jeromeprince777/StintLock` (renamed from `AgentCheckpoint` prior to public PyPI registration).
- **PyPI Package Name**: `stintlock` (verified `404` on `https://pypi.org/simple/stintlock/` and `https://pypi.org/pypi/stintlock/json`, `404` on npm, and `0` conflicting GitHub repositories; chosen after `agentcheckpoint` conflicted on PyPI).
