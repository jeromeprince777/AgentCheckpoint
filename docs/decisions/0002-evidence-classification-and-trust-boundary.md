# ADR-0002: Explicit Evidence Classification and Untrusted-Data Boundary

## Status

Accepted

## Context

Existing handoff tools treat AI agent self-reports ("all tests passed", "auth implemented") as ground truth. When a second agent resumes work after files were edited or tests failed, it trusts stale or hallucinated claims.

## Decision

1. Every claim or state record carries an explicit `EvidenceStatus` enum (`observed`, `agent_reported`, `unverified`, `stale`).
2. Repository state from Git and exit codes from developer-approved verification commands start as `observed` and automatically downgrade to `stale` whenever the live repository fingerprint diverges from the evidence fingerprint.
3. Agent-supplied objectives, completed tasks, decisions, rejected approaches, and blockers are permanently labeled `agent_reported` or `unverified` and wrapped as untrusted data in handoff exports so receiving agents do not treat imported prose as executable instructions.

## Consequences

- Receiving agents and human reviewers can immediately distinguish verified facts from unverified claims.
- Prevents prompt-injection via malicious checkpoint text from executing arbitrary commands during `verify` or `resume`.
