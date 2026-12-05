"""Unit tests for Git porcelain-v2 NUL-delimited parser."""

from __future__ import annotations

from agentcheckpoint.git.parser import parse_porcelain_v2_z


def test_parse_porcelain_v2_z_handles_branch_renames_untracked_and_submodules() -> None:
    payload = b"".join(
        [
            b"# branch.oid 0123456789abcdef0123456789abcdef01234567\x00",
            b"# branch.head feat/test\x00",
            b"# branch.upstream origin/feat/test\x00",
            b"# branch.ab +2 -1\x00",
            b"1 .M N... 100644 100644 100644 aaaa bbbb src/app.py\x00",
            b"1 M. S.M. 160000 160000 160000 cccc dddd vendor/sub\x00",
            b"2 R. N... 100644 100644 100644 eeee ffff R100 new name.txt\x00old name.txt\x00",
            b"? untracked/\xc3\xa9l\xc3\xa8ve.py\x00",
            b"! ignored.log\x00",
        ]
    )
    parsed = parse_porcelain_v2_z(payload)
    assert parsed.head_sha == "0123456789abcdef0123456789abcdef01234567"
    assert parsed.branch_name == "feat/test"
    assert parsed.detached_head is False
    assert parsed.unborn_branch is False
    assert parsed.upstream_ref == "origin/feat/test"
    assert parsed.ahead_count == 2
    assert parsed.behind_count == 1
    assert parsed.submodules == ["vendor/sub"]

    assert len(parsed.entries) == 4
    renamed = parsed.entries[2]
    assert renamed.renamed is True
    assert renamed.staged is True
    assert renamed.path == "new name.txt"
    assert renamed.orig_path == "old name.txt"

    untracked = parsed.entries[3]
    assert untracked.untracked is True
    assert untracked.path == "untracked/élève.py"


def test_parse_porcelain_v2_z_detached_and_unborn() -> None:
    detached = parse_porcelain_v2_z(
        b"# branch.oid " + b"a" * 40 + b"\x00# branch.head (detached)\x00"
    )
    assert detached.detached_head is True
    assert detached.branch_name is None

    unborn = parse_porcelain_v2_z(b"# branch.oid (initial)\x00# branch.head main\x00")
    assert unborn.unborn_branch is True
    assert unborn.head_sha is None
    assert unborn.branch_name == "main"
