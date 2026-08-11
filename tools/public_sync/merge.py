from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from tools.public_sync.git import RepositoryError
from tools.public_sync.snapshot import Blob, Snapshot

MergeFileRunner = Callable[
    [Path, Path, Path], subprocess.CompletedProcess[bytes]
]

# Only git conflict openers — bare "=======" must not match RST section underlines.
_CONFLICT_MARKER_PREFIXES = (b"<<<<<<<", b"|||||||")


@dataclass(frozen=True)
class MergeConflict:
    path: PurePosixPath
    reason: str


@dataclass(frozen=True)
class MergeResult:
    snapshot: Snapshot
    conflicts: tuple[MergeConflict, ...]


def _is_binary(data: bytes) -> bool:
    if b"\0" in data:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _contains_conflict_markers(data: bytes) -> bool:
    for line in data.splitlines():
        if line.startswith(_CONFLICT_MARKER_PREFIXES):
            return True
    return False


def _default_run_merge_file(
    ours_path: Path, base_path: Path, theirs_path: Path
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [
            "git",
            "merge-file",
            "-p",
            "--diff3",
            str(ours_path),
            str(base_path),
            str(theirs_path),
        ],
        check=False,
        capture_output=True,
    )


def _merge_text_with_git(
    path: PurePosixPath,
    base: Blob,
    ours: Blob,
    theirs: Blob,
    run_merge_file: MergeFileRunner,
) -> Blob | MergeConflict:
    with TemporaryDirectory(prefix="public-sync-merge-") as tmp:
        root = Path(tmp)
        ours_path = root / "ours"
        base_path = root / "base"
        theirs_path = root / "theirs"
        ours_path.write_bytes(ours.data)
        base_path.write_bytes(base.data)
        theirs_path.write_bytes(theirs.data)

        result = run_merge_file(ours_path, base_path, theirs_path)

    if result.returncode < 0 or result.returncode >= 128:
        detail = (result.stderr or result.stdout or b"").decode(
            "utf-8", errors="replace"
        ).strip()
        raise RepositoryError(
            f"git merge-file failed for {path.as_posix()} "
            f"(exit {result.returncode}): {detail}"
        )

    if result.returncode == 0:
        merged = result.stdout
        if _contains_conflict_markers(merged):
            raise RepositoryError(
                f"git merge-file returned 0 with conflict markers for "
                f"{path.as_posix()}"
            )
        return Blob(mode=ours.mode, data=merged)

    # 1..127: conflict count — discard marker-bearing stdout (fail-closed)
    return MergeConflict(path=path, reason="content")


def _merge_changed_on_both_sides(
    path: PurePosixPath,
    base: Blob | None,
    ours: Blob | None,
    theirs: Blob | None,
    run_merge_file: MergeFileRunner,
) -> Blob | MergeConflict | None:
    if base is None:
        # Both sides added (identical add is handled by ours == theirs).
        if ours is not None and theirs is not None:
            return MergeConflict(path=path, reason="add-add")
        # One side added, the other absent is a fast-path elsewhere.
        raise RepositoryError(
            f"unexpected add/absent pair for {path.as_posix()}"
        )

    if ours is None or theirs is None:
        return MergeConflict(path=path, reason="delete-modify")

    if ours.mode != theirs.mode:
        return MergeConflict(path=path, reason="mode")

    if _is_binary(base.data) or _is_binary(ours.data) or _is_binary(theirs.data):
        return MergeConflict(path=path, reason="binary")

    return _merge_text_with_git(path, base, ours, theirs, run_merge_file)


def merge_snapshots(
    base: Snapshot,
    ours: Snapshot,
    theirs: Snapshot,
    *,
    run_merge_file: MergeFileRunner | None = None,
) -> MergeResult:
    """Three-way merge of shared-file snapshots.

    ``None`` blob means the path is absent. Conflicts never write markers into
    the result snapshot (fail-closed).
    """
    runner = run_merge_file or _default_run_merge_file
    paths = sorted(
        set(base.entries) | set(ours.entries) | set(theirs.entries)
    )
    merged_entries: dict[PurePosixPath, Blob] = {}
    conflicts: list[MergeConflict] = []

    for path in paths:
        base_blob = base.entries.get(path)
        ours_blob = ours.entries.get(path)
        theirs_blob = theirs.entries.get(path)

        if ours_blob == theirs_blob:
            merged: Blob | MergeConflict | None = ours_blob
        elif ours_blob == base_blob:
            merged = theirs_blob
        elif theirs_blob == base_blob:
            merged = ours_blob
        else:
            merged = _merge_changed_on_both_sides(
                path, base_blob, ours_blob, theirs_blob, runner
            )

        if isinstance(merged, MergeConflict):
            conflicts.append(merged)
        elif merged is not None:
            merged_entries[path] = merged

    return MergeResult(
        snapshot=Snapshot(merged_entries),
        conflicts=tuple(conflicts),
    )
