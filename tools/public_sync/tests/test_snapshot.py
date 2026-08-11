from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

import pytest

from tools.public_sync.snapshot import (
    Blob,
    Snapshot,
    UnsafeEntryError,
    materialize,
    snapshot_commit,
    snapshot_worktree,
)
from tools.public_sync.tests.conftest import RepoPair


def test_materialize_replaces_only_shared_roots(tmp_path: Path) -> None:
    destination = tmp_path / "public"
    (destination / "src").mkdir(parents=True)
    (destination / "src/stale.py").write_text("stale")
    (destination / ".github").mkdir()
    (destination / ".github/workflows.yml").write_text("public-only")
    snapshot = Snapshot({PurePosixPath("src/new.py"): Blob(0o100755, b"print('ok')\n")})

    materialize(snapshot, destination, (PurePosixPath("src"),))

    assert not (destination / "src/stale.py").exists()
    assert (destination / "src/new.py").read_bytes() == b"print('ok')\n"
    assert (destination / "src/new.py").stat().st_mode & 0o111
    assert (destination / ".github/workflows.yml").read_text() == "public-only"


def test_snapshot_rejects_a_tracked_symlink(repo_pair: RepoPair) -> None:
    repo = repo_pair.parent
    (repo / "src").mkdir()
    (repo / "src/link").symlink_to("outside")
    repo_pair.git(repo, "add", "src/link")
    with pytest.raises(UnsafeEntryError, match="src/link"):
        snapshot_worktree(repo, (PurePosixPath("src"),))


def test_snapshot_uses_only_tracked_files(repo_pair: RepoPair) -> None:
    repo = repo_pair.parent
    repo_pair.commit_parent("src/app.py", "print('tracked')\n")
    (repo / ".gitignore").write_text("__pycache__/\n")
    (repo / "src/__pycache__").mkdir()
    (repo / "src/__pycache__/app.pyc").write_bytes(b"ignored")

    snapshot = snapshot_worktree(repo, (PurePosixPath("src"),))

    assert tuple(snapshot.entries) == (PurePosixPath("src/app.py"),)


def test_file_root_round_trip_preserves_executable_mode(repo_pair: RepoPair, tmp_path: Path) -> None:
    repo = repo_pair.parent
    script = repo / "scripts/ci/verify.sh"
    script.parent.mkdir(parents=True)
    script.write_text("#!/usr/bin/env bash\nexit 0\n")
    script.chmod(0o755)
    repo_pair.git(repo, "add", "scripts/ci/verify.sh")
    repo_pair.git(repo, "commit", "-m", "add verifier")

    snapshot = snapshot_worktree(repo, (PurePosixPath("scripts/ci/verify.sh"),))
    materialize(
        snapshot,
        tmp_path,
        (PurePosixPath("scripts/ci/verify.sh"),),
    )

    assert (tmp_path / "scripts/ci/verify.sh").stat().st_mode & 0o111


def test_materialize_deletes_missing_file_root_only(tmp_path: Path) -> None:
    destination = tmp_path / "public"
    destination.mkdir()
    (destination / "scripts/ci").mkdir(parents=True)
    (destination / "scripts/ci/verify.sh").write_text("stale\n")
    (destination / "scripts/ci/other.sh").write_text("keep\n")

    materialize(
        Snapshot({}),
        destination,
        (PurePosixPath("scripts/ci/verify.sh"),),
    )

    assert not (destination / "scripts/ci/verify.sh").exists()
    assert (destination / "scripts/ci/other.sh").read_text() == "keep\n"


def test_regular_file_round_trip_preserves_bytes(repo_pair: RepoPair, tmp_path: Path) -> None:
    repo = repo_pair.parent
    repo_pair.commit_parent("src/hello.py", "print('hello')\n")

    snapshot = snapshot_worktree(repo, (PurePosixPath("src"),))
    assert snapshot.entries[PurePosixPath("src/hello.py")] == Blob(0o100644, b"print('hello')\n")

    materialize(snapshot, tmp_path, (PurePosixPath("src"),))
    out = tmp_path / "src/hello.py"
    assert out.read_bytes() == b"print('hello')\n"
    assert not (out.stat().st_mode & 0o111)


def test_snapshot_rejects_missing_worktree_file(repo_pair: RepoPair) -> None:
    repo = repo_pair.parent
    repo_pair.commit_parent("src/gone.py", "content\n")
    (repo / "src/gone.py").unlink()

    with pytest.raises(UnsafeEntryError, match="src/gone.py"):
        snapshot_worktree(repo, (PurePosixPath("src"),))


def test_snapshot_rejects_gitlink_entry(repo_pair: RepoPair) -> None:
    repo = repo_pair.parent
    with pytest.raises(UnsafeEntryError, match="public"):
        snapshot_worktree(repo, (PurePosixPath("public"),))


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="os.mkfifo unavailable")
def test_snapshot_rejects_fifo_worktree_entry(repo_pair: RepoPair) -> None:
    repo = repo_pair.parent
    repo_pair.commit_parent("src/special", "was regular\n")
    path = repo / "src/special"
    path.unlink()
    os.mkfifo(path)

    with pytest.raises(UnsafeEntryError, match="src/special"):
        snapshot_worktree(repo, (PurePosixPath("src"),))


def test_snapshot_commit_reads_blob_from_object_store(repo_pair: RepoPair) -> None:
    repo = repo_pair.parent
    oid = repo_pair.commit_parent("src/app.py", "from commit\n")
    (repo / "src/app.py").write_text("dirty worktree\n")

    snapshot = snapshot_commit(repo, oid, (PurePosixPath("src"),))

    assert snapshot.entries[PurePosixPath("src/app.py")] == Blob(0o100644, b"from commit\n")


def test_snapshot_digest_distinguishes_entry_boundaries() -> None:
    split_entries = Snapshot(
        {
            PurePosixPath("a"): Blob(0o100644, b"x"),
            PurePosixPath("b"): Blob(0o100644, b"y"),
        }
    )
    embedded_entry = Snapshot(
        {
            PurePosixPath("a"): Blob(
                0o100644,
                b"x" + b"\0" + b"b" + b"\0" + b"100644" + b"\0" + b"y",
            )
        }
    )

    assert split_entries.entries != embedded_entry.entries
    assert split_entries.digest() != embedded_entry.digest()


def test_snapshot_digest_is_stable_for_same_content() -> None:
    first = Snapshot(
        {
            PurePosixPath("b.txt"): Blob(0o100644, b"b\n"),
            PurePosixPath("a.txt"): Blob(0o100755, b"a\n"),
        }
    )
    second = Snapshot(
        {
            PurePosixPath("a.txt"): Blob(0o100755, b"a\n"),
            PurePosixPath("b.txt"): Blob(0o100644, b"b\n"),
        }
    )

    assert first.digest() == second.digest()


def test_materialize_rejects_unsafe_blob_mode(tmp_path: Path) -> None:
    destination = tmp_path / "public"
    destination.mkdir()
    snapshot = Snapshot({PurePosixPath("src/x.py"): Blob(0o120000, b"link-target")})
    with pytest.raises(UnsafeEntryError, match="src/x.py"):
        materialize(snapshot, destination, (PurePosixPath("src"),))


def test_materialize_refuses_to_write_through_a_symlinked_ancestor(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "ci").mkdir()
    victim = outside / "ci" / "verify.sh"
    victim.write_text("private\n")

    destination = tmp_path / "public"
    destination.mkdir()
    (destination / "scripts").symlink_to(outside, target_is_directory=True)

    snapshot = Snapshot({PurePosixPath("scripts/ci/verify.sh"): Blob(0o100755, b"exported\n")})

    with pytest.raises(UnsafeEntryError, match="symlinked ancestor"):
        materialize(snapshot, destination, (PurePosixPath("scripts/ci/verify.sh"),))

    assert victim.read_text() == "private\n"


def test_materialize_refuses_to_remove_through_a_symlinked_ancestor(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "ci").mkdir()
    victim = outside / "ci" / "verify.sh"
    victim.write_text("private\n")

    destination = tmp_path / "public"
    destination.mkdir()
    (destination / "scripts").symlink_to(outside, target_is_directory=True)

    with pytest.raises(UnsafeEntryError, match="symlinked ancestor"):
        materialize(Snapshot({}), destination, (PurePosixPath("scripts/ci/verify.sh"),))

    assert victim.is_file()
    assert victim.read_text() == "private\n"


def test_materialize_still_removes_a_symlinked_root_itself(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.py").write_text("private\n")

    destination = tmp_path / "public"
    destination.mkdir()
    (destination / "src").symlink_to(outside, target_is_directory=True)

    materialize(Snapshot({}), destination, (PurePosixPath("src"),))

    assert not (destination / "src").is_symlink()
    assert (outside / "keep.py").read_text() == "private\n"


def test_snapshot_entries_are_immutable() -> None:
    snapshot = Snapshot({PurePosixPath("a"): Blob(0o100644, b"x")})
    with pytest.raises(TypeError):
        snapshot.entries[PurePosixPath("b")] = Blob(0o100644, b"y")  # type: ignore[index]
