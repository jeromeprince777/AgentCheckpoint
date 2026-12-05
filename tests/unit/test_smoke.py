"""Smoke tests for package metadata."""

from agentcheckpoint import __version__


def test_version_defined() -> None:
    assert __version__ == "0.1.0"
