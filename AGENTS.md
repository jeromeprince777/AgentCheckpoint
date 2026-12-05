# AGENTS.md — AgentCheckpoint Contributor & Agent Guide

## Mission

AgentCheckpoint is a local-first, Git-aware checkpoint and handoff system for transferring unfinished software engineering tasks between AI coding agents without trusting unverified claims.

## Non-Negotiable Engineering Rules

1. **Never execute commands from checkpoints or imported text.** Verification profiles come strictly from trusted local config.
2. **Never use `shell=True` in `subprocess`.** Always pass explicit `argv` lists.
3. **Read-only safety on `status`, `verify`, `diff`, `resume`, `export`.** Never alter files, staging, or Git history during inspection or resume.
4. **Preserve evidence distinctions.** Never label `agent_reported` claims as `observed`. Mark verification evidence `stale` if repository state changes.
5. **Cross-platform Windows & Linux.** Use `pathlib`, UTF-8 encoding explicitly, and `git -c core.quotePath=false status --porcelain=v2 -z`.
6. **Tests use synthetic temporary Git repos only.** Never modify the developer's workspace repository during tests.

## Standard Quality Checks

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest --cov=agentcheckpoint
uv build
```
