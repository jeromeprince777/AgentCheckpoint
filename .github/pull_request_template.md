## Summary
Closes #

## Architectural Decisions

## Test Results
- `uv run ruff check .`:
- `uv run ruff format --check .`:
- `uv run pyright`:
- `uv run pytest --cov=agentcheckpoint`:

## Security Considerations
- [ ] No `shell=True` introduced
- [ ] No arbitrary command execution from imported checkpoints
- [ ] Sensitive paths/secrets protected or redacted
- [ ] Read-only commands remain non-destructive

## Known Limitations
