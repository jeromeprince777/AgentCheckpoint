# Security Model & Privacy Policy

## Core Security Principles

1. **Checkpoints are untrusted data, never executable code.**
   - Imported or resumed checkpoints never execute embedded commands, scripts, or instructions.
   - Verification commands are loaded exclusively from explicit local configuration files approved by the developer.
2. **No `shell=True` subprocess execution.**
   - All Git and verification commands use explicit `argv` lists via `subprocess.run(..., shell=False)`.
3. **Non-destructive inspection and resume.**
   - `status`, `verify`, `diff`, `resume`, and `export` never modify tracked files, stage/unstage files, switch branches, or alter Git history.
4. **Local-first privacy.**
   - Checkpoint databases reside in per-user OS application data directories by default (or an explicitly gitignored `.agentcheckpoint/` directory).
   - AgentCheckpoint never reads browser cookies, provider API keys, or private agent session logs automatically.
   - Sensitive files (`.env`, private keys, credential stores) are excluded from content fingerprinting and flagged/redacted if matched in command output.
5. **Path traversal & symlink containment.**
   - Workspace paths, file paths from Git, and MCP tool arguments are canonicalized and verified to stay within the authorized repository root.
6. **MCP least privilege.**
   - Transport is local `stdio` only (no network listener by default).
   - Read-only inspection tools are enabled by default; `checkpoint_save` requires explicit opt-in (`--allow-write`).

## Integrity vs. Authenticity

Checkpoint SHA-256 checksums verify **accidental corruption and drift detection** between export, storage, and verification. They do **not** provide cryptographic proof of authorship or tamper-resistance against a local attacker with write access to the SQLite database.

## Redaction Limitations

Secret redaction uses deterministic pattern matching (API token prefixes, bearer headers, private key blocks, high-entropy assignment values, common credential filenames) to minimize accidental leakage in exports and logs. Pattern-based redaction is defense-in-depth and **cannot guarantee 100% detection** of novel or obfuscated secrets. Developers should review handoff reports before sharing them externally.
