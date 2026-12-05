"""Trusted local configuration and storage path resolution."""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator


class VerificationCommandConfig(BaseModel):
    """Single explicitly approved verification command."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    argv: list[str] = Field(min_length=1)
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)
    enabled: bool = True

    @field_validator("argv")
    @classmethod
    def _validate_argv(cls, value: list[str]) -> list[str]:
        cleaned = [item for item in value if item != ""]
        if len(cleaned) != len(value) or not cleaned:
            raise ValueError("Verification command argv must contain non-empty strings.")
        return cleaned


class VerificationConfig(BaseModel):
    """Verification execution settings loaded from trusted local config."""

    model_config = ConfigDict(extra="forbid")

    timeout_seconds: int = Field(default=120, ge=1, le=3600)
    max_output_bytes: int = Field(default=32768, ge=512, le=1_048_576)
    commands: list[VerificationCommandConfig] = Field(default_factory=list)


class StorageConfig(BaseModel):
    """Storage and retention configuration."""

    model_config = ConfigDict(extra="forbid")

    mode: str = Field(default="user_data")
    max_checkpoints_per_repo: int = Field(default=200, ge=1, le=10000)

    @field_validator("mode")
    @classmethod
    def _validate_mode(cls, value: str) -> str:
        if value not in {"user_data", "local_dir"}:
            raise ValueError("storage.mode must be 'user_data' or 'local_dir'.")
        return value


class ContextConfig(BaseModel):
    """Context budget defaults for handoff generation."""

    model_config = ConfigDict(extra="forbid")

    default_max_chars: int = Field(default=12000, ge=1000, le=500_000)


class AgentCheckpointConfig(BaseModel):
    """Root local configuration for AgentCheckpoint."""

    model_config = ConfigDict(extra="forbid")

    verification: VerificationConfig = Field(default_factory=VerificationConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    context: ContextConfig = Field(default_factory=ContextConfig)


DEFAULT_CONFIG_TEMPLATE = """# AgentCheckpoint trusted local configuration.
# Only commands listed here will be executed by `agentcheckpoint save --verify` or `verify`.

[storage]
mode = "user_data"
max_checkpoints_per_repo = 200

[context]
default_max_chars = 12000

[verification]
timeout_seconds = 120
max_output_bytes = 32768

# Example verification commands (uncomment or customize for your repository):
# [[verification.commands]]
# name = "unit-tests"
# argv = ["uv", "run", "pytest"]
#
# [[verification.commands]]
# name = "lint"
# argv = ["uv", "run", "ruff", "check", "."]
#
# [[verification.commands]]
# name = "type-check"
# argv = ["uv", "run", "pyright"]
"""


def default_user_data_dir() -> Path:
    """Return the cross-platform per-user application data directory for AgentCheckpoint."""
    override = os.environ.get("AGENTCHECKPOINT_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()

    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return (Path(local_app_data) / "AgentCheckpoint").resolve()
        return (Path.home() / "AppData" / "Local" / "AgentCheckpoint").resolve()

    xdg_data = os.environ.get("XDG_DATA_HOME")
    if xdg_data:
        return (Path(xdg_data) / "agentcheckpoint").resolve()
    return (Path.home() / ".local" / "share" / "agentcheckpoint").resolve()


def local_config_path(repo_root: Path) -> Path:
    """Return the trusted per-repository local config path."""
    return repo_root / ".agentcheckpoint" / "config.toml"


def load_config(
    repo_root: Path | None = None, config_path: Path | None = None
) -> AgentCheckpointConfig:
    """Load configuration from an explicit path or `.agentcheckpoint/config.toml`."""
    target = config_path
    if target is None and repo_root is not None:
        candidate = local_config_path(repo_root)
        if candidate.exists():
            target = candidate

    if target is None or not target.exists():
        return AgentCheckpointConfig()

    raw_bytes = target.read_bytes()
    data = tomllib.loads(raw_bytes.decode("utf-8"))
    return AgentCheckpointConfig.model_validate(data)


def resolve_database_path(
    repo_root: Path | None = None,
    config: AgentCheckpointConfig | None = None,
    db_override: Path | None = None,
) -> Path:
    """Determine the SQLite database file path without touching tracked repository files."""
    if db_override is not None:
        return db_override.expanduser().resolve()

    cfg = config or load_config(repo_root)
    if cfg.storage.mode == "local_dir" and repo_root is not None:
        return (repo_root / ".agentcheckpoint" / "checkpoints.db").resolve()
    return (default_user_data_dir() / "checkpoints.db").resolve()
