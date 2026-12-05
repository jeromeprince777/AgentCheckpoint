"""Unit tests for file fingerprinting exclusions and safety guards."""

from __future__ import annotations

from pathlib import Path

from agentcheckpoint.git import fingerprint
from agentcheckpoint.models import FileEntry


def test_sensitive_exclusion_reasons() -> None:
    assert fingerprint.sensitive_exclusion_reason(".env") == "sensitive_file"
    assert fingerprint.sensitive_exclusion_reason(".env.production") == "sensitive_file"
    assert fingerprint.sensitive_exclusion_reason("certs/server.pem") == "sensitive_file"
    assert fingerprint.sensitive_exclusion_reason(".agentcheckpoint/db.sqlite") == (
        "checkpoint_storage"
    )
    assert fingerprint.sensitive_exclusion_reason("src/main.py") is None


def test_populate_file_fingerprints_safety_bounds(tmp_path: Path, monkeypatch: object) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "normal.txt").write_text("abc", encoding="utf-8")
    (root / "subdir").mkdir()
    (root / "big.bin").write_bytes(b"0123456789")

    # Temporarily lower size cap to exercise large-file exclusion cleanly.
    import pytest

    assert isinstance(monkeypatch, pytest.MonkeyPatch)
    monkeypatch.setattr(fingerprint, "MAX_HASHABLE_FILE_BYTES", 5)

    entries = [
        FileEntry(path="normal.txt", untracked=True),
        FileEntry(path="missing.txt", untracked=True),
        FileEntry(path="subdir", untracked=True),
        FileEntry(path="big.bin", untracked=True),
        FileEntry(path="../outside.txt", untracked=True),
    ]
    out = fingerprint.populate_file_fingerprints(root, entries)
    by_path = {item.path: item for item in out}

    assert by_path["normal.txt"].sha256 is not None
    assert by_path["missing.txt"].excluded_reason == "missing_on_disk"
    assert by_path["subdir"].excluded_reason == "directory_entry"
    assert by_path["big.bin"].excluded_reason == "file_too_large"
    assert by_path["../outside.txt"].excluded_reason == "path_outside_workspace"
