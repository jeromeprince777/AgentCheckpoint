# Checkpoint Schema (`v1.0.0`)

## Design Principles

1. **Deterministic Canonical Serialization**: Checkpoints serialize via sorted-key UTF-8 JSON with explicit UTC timestamps (`Z`), producing identical SHA-256 `integrity_checksum` digests across platforms.
2. **Evidence Classification (`EvidenceStatus`)**:
   - `observed`: Captured directly from read-only Git CLI queries or executed verification profiles.
   - `agent_reported`: Supplied by the sending coding agent or user flags (`objective`, `completed_tasks`, `architectural_decisions`, `rejected_approaches`, `known_blockers`). Schema validation rejects `observed` on `ClaimItem`.
   - `unverified`: Imported or incomplete claims lacking corroborating observed evidence.
   - `stale`: Observed Git or test evidence whose fingerprint no longer matches the current repository state.
3. **Integrity vs. Authenticity**: `integrity_checksum` detects accidental corruption, truncation, or payload modification, not adversarial local tampering.

## Top-Level Fields

| Field | Type | Trust Classification | Description |
|---|---|---|---|
| `checkpoint_id` | `string` | System-generated | Unique sortable ID (`ckpt_YYYYMMDDTHHMMSSZ_<hex>`) |
| `schema_version` | `string` | System-generated | Semantic schema version (`1.0.0`) |
| `created_at` | `datetime (UTC)` | System-generated | UTC creation timestamp |
| `observed_git` | `GitStateSnapshot` | `observed` / `stale` | Repository identity, branch, HEAD, upstream, fingerprints, file entries |
| `verification_evidence` | `list[VerificationEvidence]` | `observed` / `stale` | Approved command execution records with pre/post fingerprints |
| `agent_reported` | `AgentReportedState` | `agent_reported` / `unverified` | Source agent ID, objective, criteria, tasks, decisions, blockers |
| `context_size_bytes` | `int` | System-generated | UTF-8 byte length of serialized checkpoint |
| `integrity_checksum` | `string` | System-generated | SHA-256 hex digest over canonical payload |
