"""Integration and security tests for the local stdio MCP server."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest
from mcp.types import CallToolResult

from agentcheckpoint.core.checkpoint import capture_checkpoint
from agentcheckpoint.mcp_server import (
    WorkspaceSecurityError,
    create_mcp_server,
    resolve_authorized_workspace,
    validate_checkpoint_id,
)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        shell=False,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "MCP Tester")
    _git(path, "config", "user.email", "mcp@example.com")
    (path / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (path / "sub").mkdir()
    _git(path, "add", ".")
    _git(path, "commit", "-m", "init")
    return path


def test_mcp_read_only_default_and_tools(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "mcp_repo")
    db_path = tmp_path / "mcp.db"
    ckpt = capture_checkpoint(repo, objective="MCP objective", db_override=db_path)

    ro_server = create_mcp_server(repo, allow_write=False, db_override=db_path)
    ro_tools = {t.name for t in asyncio.run(ro_server.list_tools())}
    assert ro_tools == {
        "repository_status",
        "checkpoint_list",
        "checkpoint_get",
        "checkpoint_verify",
        "checkpoint_compare",
        "checkpoint_export",
    }
    assert "checkpoint_save" not in ro_tools

    # Verify tool invocations via MCPServer.call_tool
    status_res = asyncio.run(ro_server.call_tool("repository_status", {}))
    assert isinstance(status_res, CallToolResult)
    assert status_res.is_error is False
    assert status_res.structured_content is not None
    assert status_res.structured_content["branch_name"] == "main"

    get_res = asyncio.run(
        ro_server.call_tool("checkpoint_get", {"checkpoint_id": ckpt.checkpoint_id})
    )
    assert isinstance(get_res, CallToolResult)
    assert get_res.is_error is False

    verify_res = asyncio.run(
        ro_server.call_tool("checkpoint_verify", {"checkpoint_id": ckpt.checkpoint_id})
    )
    assert isinstance(verify_res, CallToolResult)
    assert verify_res.is_error is False
    assert verify_res.structured_content is not None
    assert verify_res.structured_content["is_clean_match"] is True

    compare_res = asyncio.run(
        ro_server.call_tool(
            "checkpoint_compare",
            {"checkpoint_a": ckpt.checkpoint_id, "checkpoint_b": ckpt.checkpoint_id},
        )
    )
    assert isinstance(compare_res, CallToolResult)
    assert compare_res.is_error is False

    export_res = asyncio.run(
        ro_server.call_tool(
            "checkpoint_export",
            {"checkpoint_id": ckpt.checkpoint_id, "output_format": "markdown"},
        )
    )
    assert isinstance(export_res, CallToolResult)
    assert export_res.is_error is False
    assert export_res.structured_content is not None
    assert "MCP objective" in export_res.structured_content["markdown"]


def test_mcp_allow_write_enables_checkpoint_save(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "mcp_write_repo")
    db_path = tmp_path / "mcp_write.db"

    rw_server = create_mcp_server(repo, allow_write=True, db_override=db_path)
    rw_tools = {t.name for t in asyncio.run(rw_server.list_tools())}
    assert "checkpoint_save" in rw_tools

    save_res = asyncio.run(
        rw_server.call_tool(
            "checkpoint_save",
            {
                "objective": "Saved over MCP",
                "source_agent": "antigravity",
                "pending_tasks": ["Finish review"],
            },
        )
    )
    assert isinstance(save_res, CallToolResult)
    assert save_res.is_error is False

    list_res = asyncio.run(rw_server.call_tool("checkpoint_list", {"limit": 10}))
    assert isinstance(list_res, CallToolResult)
    assert list_res.is_error is False


def test_mcp_path_traversal_and_input_validation(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "sec_repo")
    outside = tmp_path / "outside"
    outside.mkdir()

    # Subdirectory inside authorized root is allowed
    assert resolve_authorized_workspace(repo, "sub") == (repo / "sub").resolve()

    # Traversal outside authorized root is blocked
    with pytest.raises(WorkspaceSecurityError):
        resolve_authorized_workspace(repo, "../outside")

    with pytest.raises(WorkspaceSecurityError):
        resolve_authorized_workspace(repo, str(outside))

    with pytest.raises(WorkspaceSecurityError):
        resolve_authorized_workspace(repo, "sub\x00evil")

    # Invalid checkpoint IDs are blocked
    with pytest.raises(WorkspaceSecurityError):
        validate_checkpoint_id("../secret")
    with pytest.raises(WorkspaceSecurityError):
        validate_checkpoint_id("ckpt; rm -rf /")
