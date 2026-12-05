# ADR-0001: Local SQLite Storage and Machine-Readable Git CLI Inspection

## Status

Accepted

## Context

AgentCheckpoint must work offline on Windows and Linux without external databases, daemons, or cloud infrastructure, while reliably inspecting Git state across edge cases (detached HEAD, unborn branches, renames, Unicode filenames, worktrees, submodules).

## Decision

1. **Storage**: Use Python's built-in `sqlite3` (WAL mode + `BEGIN IMMEDIATE` transactions) storing indexed metadata columns alongside canonical versioned JSON payloads in per-user application data directories (`LOCALAPPDATA` on Windows, `XDG_DATA_HOME` / `~/.local/share` on Linux) by default.
2. **Git Inspection**: Invoke `git` via `subprocess.run(..., shell=False)` using `-c core.quotePath=false` and `git status --porcelain=v2 -z` (NUL-delimited machine-readable output) instead of parsing human-oriented status output or adding native C-library bindings (`pygit2`) that complicate cross-platform binary wheels.

## Consequences

- Zero native C build dependencies; single `uv tool install agentcheckpoint` works cleanly on Windows and Linux.
- NUL-delimited `porcelain=v2 -z` eliminates filename quoting/escaping bugs for spaces and Unicode paths.
- Requires `git` CLI to be installed on `PATH`, which is standard for all target coding-agent environments.
