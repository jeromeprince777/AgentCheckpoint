# MCP Integration Guide

AgentCheckpoint provides a local `stdio` Model Context Protocol (MCP) server built on the official `mcp` Python SDK (`mcp>=2.0.0`).

## Security Defaults

- **Transport:** `stdio` only (no network ports opened by default).
- **Permissions:** Read-only inspection tools are exposed by default:
  - `repository_status`
  - `checkpoint_list`
  - `checkpoint_get`
  - `checkpoint_verify`
  - `checkpoint_compare`
  - `checkpoint_export`
- **Opt-in Write Tool:** `checkpoint_save` is registered **only** when starting the server with `--allow-write`.
- **Workspace Containment:** All `workspace_path` parameters are canonicalized and rejected if they traverse or symlink outside the authorized repository root.
- **No Arbitrary Shell Execution:** No MCP tool accepts arbitrary shell commands; verification runs only pre-approved commands from local `.agentcheckpoint/config.toml`.

## Starting the Server

Read-only mode (recommended default):

```bash
agentcheckpoint mcp --workspace /path/to/repo
```

With explicit local checkpoint creation enabled:

```bash
agentcheckpoint mcp --workspace /path/to/repo --allow-write
```

## Example Client Configuration

These configuration snippets illustrate standard `stdio` MCP registration for compatible clients. Validate against your installed client version in your environment:

```json
{
  "mcpServers": {
    "agentcheckpoint": {
      "command": "agentcheckpoint",
      "args": ["mcp", "--workspace", "/path/to/your/repo"]
    }
  }
}
```
