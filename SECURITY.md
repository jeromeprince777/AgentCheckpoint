# Security Policy

## Reporting a Vulnerability

Please do not open public GitHub issues for suspected security vulnerabilities. Report vulnerabilities privately to the repository maintainer via GitHub Security Advisories (`jeromeprince777/AgentCheckpoint`).

## Security Design Guarantees

- **Local-first storage:** Checkpoints stay in local per-user application data directories or explicitly gitignored `.agentcheckpoint/` storage.
- **No arbitrary command execution:** Verification commands are loaded strictly from trusted local `.agentcheckpoint/config.toml` files using explicit `argv` lists with `shell=False`.
- **Untrusted checkpoint boundary:** Resuming or importing a checkpoint never executes embedded prose or modifies working-tree files.
- **Read-only MCP default:** `agentcheckpoint mcp` exposes read-only tools unless `--allow-write` is explicitly passed, and enforces strict repository path containment.
- **Sensitive file exclusions & redaction:** `.env*`, private keys, and credential files are excluded from file content hashing, and common secret patterns are redacted from command output and exports. See [docs/security.md](docs/security.md) for redaction limitations.
