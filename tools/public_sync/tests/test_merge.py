from __future__ import annotations

import subprocess
from pathlib import Path, PurePosixPath

import pytest

from tools.public_sync.merge import MergeConflict, merge_snapshots
from tools.public_sync.snapshot import Blob, Snapshot


def B(text: str, mode: int = 0o100644) -> Blob:
    return Blob(mode, text.encode())


def snapshot_for(blob: Blob | None) -> Snapshot:
    if blob is None:
        return Snapshot({})
    return Snapshot({PurePosixPath("README.rst"): blob})


@pytest.mark.parametrize(
    ("base", "ours", "theirs", "expected", "reason"),
    [
        (B("a\n"), B("a\n"), B("b\n"), B("b\n"), None),
        (B("a\n"), B("b\n"), B("a\n"), B("b\n"), None),
        (B("a\n"), B("b\n"), B("b\n"), B("b\n"), None),
        (B("a\n"), None, B("b\n"), None, "delete-modify"),
        (None, B("a\n"), B("a\n"), B("a\n"), None),
        (None, B("a\n"), B("b\n"), None, "add-add"),
        (B("a\n"), B("x\n", 0o100755), B("x\n"), None, "mode"),
        (B("a\x00"), B("b\x00"), B("c\x00"), None, "binary"),
    ],
)
def test_single_path_merge_matrix(
    base: Blob | None,
    ours: Blob | None,
    theirs: Blob | None,
    expected: Blob | None,
    reason: str | None,
) -> None:
    result = merge_snapshots(
        snapshot_for(base), snapshot_for(ours), snapshot_for(theirs)
    )
    assert result.snapshot.entries.get(PurePosixPath("README.rst")) == expected
    assert tuple(conflict.reason for conflict in result.conflicts) == (
        () if reason is None else (reason,)
    )


def test_disjoint_utf8_text_edits_merge_cleanly() -> None:
    # Adjacent-only edits form one overlapping hunk under git merge-file, so
    # use a stable middle line so the two edits are truly disjoint.
    base = B("one\nmiddle\ntwo\n")
    ours = B("ONE\nmiddle\ntwo\n")
    theirs = B("one\nmiddle\nTWO\n")

    result = merge_snapshots(
        snapshot_for(base), snapshot_for(ours), snapshot_for(theirs)
    )

    assert result.conflicts == ()
    merged = result.snapshot.entries[PurePosixPath("README.rst")]
    assert merged.data == b"ONE\nmiddle\nTWO\n"
    assert merged.mode == 0o100644


def test_clean_merge_keeps_rst_section_underlines() -> None:
    """RST underlines use '======='; must not be treated as conflict markers."""
    base = B("Title\n=======\n\nline one\nmiddle\nline two\n")
    ours = B("Title\n=======\n\nLINE ONE\nmiddle\nline two\n")
    theirs = B("Title\n=======\n\nline one\nmiddle\nLINE TWO\n")

    result = merge_snapshots(
        snapshot_for(base), snapshot_for(ours), snapshot_for(theirs)
    )

    assert result.conflicts == ()
    merged = result.snapshot.entries[PurePosixPath("README.rst")]
    assert merged.data == b"Title\n=======\n\nLINE ONE\nmiddle\nLINE TWO\n"
    assert b"<<<<<<<" not in merged.data


def test_same_line_edit_is_content_conflict() -> None:
    base = B("same line\n")
    ours = B("ours line\n")
    theirs = B("theirs line\n")

    result = merge_snapshots(
        snapshot_for(base), snapshot_for(ours), snapshot_for(theirs)
    )

    assert PurePosixPath("README.rst") not in result.snapshot.entries
    assert result.conflicts == (
        MergeConflict(PurePosixPath("README.rst"), "content"),
    )


def test_fake_merge_file_returncode_2_is_content_conflict_without_markers() -> None:
    base = B("base\n")
    ours = B("ours\n")
    theirs = B("theirs\n")
    marker_output = b"<<<<<<< ours\nours\n=======\ntheirs\n>>>>>>> theirs\n"

    def fake_runner(
        ours_path: Path, base_path: Path, theirs_path: Path
    ) -> subprocess.CompletedProcess[bytes]:
        assert ours_path.read_bytes() == b"ours\n"
        assert base_path.read_bytes() == b"base\n"
        assert theirs_path.read_bytes() == b"theirs\n"
        return subprocess.CompletedProcess(
            args=["git", "merge-file", "-p", "--diff3", str(ours_path), str(base_path), str(theirs_path)],
            returncode=2,
            stdout=marker_output,
            stderr=b"",
        )

    result = merge_snapshots(
        snapshot_for(base),
        snapshot_for(ours),
        snapshot_for(theirs),
        run_merge_file=fake_runner,
    )

    assert result.conflicts == (
        MergeConflict(PurePosixPath("README.rst"), "content"),
    )
    assert PurePosixPath("README.rst") not in result.snapshot.entries
    for blob in result.snapshot.entries.values():
        assert b"<<<<<<<" not in blob.data
