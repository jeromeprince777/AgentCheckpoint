# Contributing to AgentCheckpoint

Thank you for contributing to AgentCheckpoint!

## Development Setup

```bash
uv sync --locked
```

## Quality Checks

All pull requests must pass linting, formatting, static type checking, tests, and package builds on both Windows and Linux:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest --cov=agentcheckpoint
uv build
```

## Engineering & Security Rules

1. Never use `shell=True` in `subprocess`.
2. Never execute commands extracted from checkpoints, imported reports, or untrusted files.
3. Keep `status`, `verify`, `diff`, `resume`, and `export` strictly read-only on the repository.
4. Keep automated tests isolated to synthetic temporary Git repositories (`tmp_path`).
5. Follow [Conventional Commits](https://www.conventionalcommits.org/) and target focused PRs linked to GitHub issues.
