from __future__ import annotations

from pathlib import Path, PurePosixPath

import pytest

from tools.public_sync.git import RepositoryError
from tools.public_sync.model import Manifest
from tools.public_sync.operations import (
    AckRequired,
    MergeConflictError,
    UnsafeSyncError,
    prepare_import,
)
from tools.public_sync.tests.conftest import RepoPair


def _sync_parent_shared_to_origin(repo_pair: RepoPair) -> None:
    """Align parent shared content with public P0 and keep origin/main current."""
    repo_pair.commit_parent("README.rst", "public initial\n")
    repo_pair.git(repo_pair.parent, "push", "origin", "HEAD:main")


def _worktree_path(parent: Path, public_oid: str) -> Path:
    return parent / ".worktrees" / f"public-import-{public_oid[:12]}"


def test_import_prepares_only_a_local_parent_worktree(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    repo_pair.commit_parent("docs_draft/private-note.txt", "parent only\n")
    repo_pair.git(repo_pair.parent, "push", "origin", "HEAD:main")

    before_parent = repo_pair.parent_head()
    before_public_head = repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD")
    public_oid = repo_pair.commit_public("README.rst", "from public\n")
    # Capture remote refs after the intentional public advance so the assertion
    # proves prepare_import itself does not mutate remotes.
    before_remote = repo_pair.remote_refs()

    prepared = prepare_import(repo_pair.parent, manifest)

    assert prepared.branch == f"sync/import-public-{public_oid[:12]}"
    assert prepared.path == _worktree_path(repo_pair.parent, public_oid)
    assert prepared.base_oid == before_parent
    assert prepared.target_oid == public_oid
    assert PurePosixPath("README.rst") in prepared.staged_paths
    assert PurePosixPath("public") in prepared.staged_paths
    assert repo_pair.git(prepared.path, "diff", "--cached", "--name-only").splitlines() == ["README.rst", "public"]
    assert (prepared.path / "README.rst").read_text() == "from public\n"
    assert (prepared.path / "docs_draft" / "private-note.txt").read_text() == ("parent only\n")
    assert "docs_draft/private-note.txt" not in repo_pair.git(prepared.path, "diff", "--cached", "--name-only")
    # No commit created on the import branch or parent.
    assert repo_pair.git(prepared.path, "rev-parse", "HEAD") == before_parent
    assert repo_pair.parent_head() == before_parent
    assert repo_pair.remote_refs() == before_remote
    assert repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD") == before_public_head
    # Existing checkouts unchanged (parent still on original shared content).
    assert (repo_pair.parent / "README.rst").read_text() == "public initial\n"


def test_import_conflict_creates_no_branch_or_worktree(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    repo_pair.commit_parent("README.rst", "parent side\n")
    repo_pair.git(repo_pair.parent, "push", "origin", "HEAD:main")
    public_oid = repo_pair.commit_public("README.rst", "public side\n")

    branches_before = repo_pair.git(repo_pair.parent, "branch", "--list")
    worktrees_before = repo_pair.git(repo_pair.parent, "worktree", "list")
    before_parent = repo_pair.parent_head()
    before_remote = repo_pair.remote_refs()

    with pytest.raises(MergeConflictError) as exc_info:
        prepare_import(repo_pair.parent, manifest)

    assert exc_info.value.conflicts
    assert any(c.path == PurePosixPath("README.rst") for c in exc_info.value.conflicts)
    assert not _worktree_path(repo_pair.parent, public_oid).exists()
    assert repo_pair.git(repo_pair.parent, "branch", "--list") == branches_before
    assert repo_pair.git(repo_pair.parent, "worktree", "list") == worktrees_before
    assert repo_pair.parent_head() == before_parent
    assert repo_pair.remote_refs() == before_remote


def test_import_public_only_changes_require_ack(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    public_oid = repo_pair.commit_public("CONTRIBUTING.md", "please contribute\n")

    branches_before = repo_pair.git(repo_pair.parent, "branch", "--list")
    before_parent = repo_pair.parent_head()
    before_remote = repo_pair.remote_refs()

    with pytest.raises(AckRequired):
        prepare_import(repo_pair.parent, manifest)

    assert not _worktree_path(repo_pair.parent, public_oid).exists()
    assert repo_pair.git(repo_pair.parent, "branch", "--list") == branches_before
    assert repo_pair.parent_head() == before_parent
    assert repo_pair.remote_refs() == before_remote


def test_import_rejects_dirty_parent(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    repo_pair.commit_public("README.rst", "from public\n")
    (repo_pair.parent / "README.rst").write_text("dirty parent\n")

    with pytest.raises(RepositoryError, match="dirty"):
        prepare_import(repo_pair.parent, manifest)


def test_import_rejects_dirty_public_checkout(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    repo_pair.commit_public("README.rst", "from public\n")
    (repo_pair.public_checkout / "README.rst").write_text("dirty public\n")

    with pytest.raises(RepositoryError, match="dirty"):
        prepare_import(repo_pair.parent, manifest)


def test_import_rejects_unclassified_parent_paths_before_remote(repo_pair: RepoPair, manifest: Manifest) -> None:
    """Ownership gate matches classify_state: no worktree when parent has unknown paths."""
    _sync_parent_shared_to_origin(repo_pair)
    repo_pair.commit_parent("scripts/release-private.sh", "private\n")
    repo_pair.git(repo_pair.parent, "push", "origin", "HEAD:main")
    public_oid = repo_pair.commit_public("README.rst", "from public\n")

    branches_before = repo_pair.git(repo_pair.parent, "branch", "--list")
    worktrees_before = repo_pair.git(repo_pair.parent, "worktree", "list")
    before_parent = repo_pair.parent_head()
    before_remote = repo_pair.remote_refs()

    with pytest.raises(UnsafeSyncError, match="unclassified parent paths") as exc_info:
        prepare_import(repo_pair.parent, manifest)

    assert "scripts/release-private.sh" in str(exc_info.value)
    assert not _worktree_path(repo_pair.parent, public_oid).exists()
    assert repo_pair.git(repo_pair.parent, "branch", "--list") == branches_before
    assert repo_pair.git(repo_pair.parent, "worktree", "list") == worktrees_before
    assert repo_pair.parent_head() == before_parent
    assert repo_pair.remote_refs() == before_remote


def test_import_uses_origin_main_for_parent_snapshot_and_worktree(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    repo_pair.commit_parent("docs/guide.rst", "origin main content\n")
    repo_pair.git(repo_pair.parent, "push", "origin", "HEAD:main")
    origin_main = repo_pair.parent_head()
    repo_pair.git(repo_pair.parent, "reset", "--hard", "HEAD~1")
    public_oid = repo_pair.commit_public("README.rst", "from public\n")

    prepared = prepare_import(repo_pair.parent, manifest)

    assert prepared.base_oid == origin_main
    assert repo_pair.git(prepared.path, "rev-parse", "HEAD") == origin_main
    assert (prepared.path / "docs/guide.rst").read_text() == "origin main content\n"
    staged = repo_pair.git(prepared.path, "diff", "--cached", "--name-status")
    assert "docs/guide.rst" not in staged
    assert prepared.target_oid == public_oid


def test_import_rejects_non_fast_forward_as_unsafe(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    # Rewrite public main so origin/main is not a descendant of the gitlink.
    repo_pair.git(repo_pair.public_author, "checkout", "--orphan", "rewrite")
    (repo_pair.public_author / "README.rst").write_text("rewritten history\n")
    repo_pair.git(repo_pair.public_author, "add", "README.rst")
    repo_pair.git(repo_pair.public_author, "commit", "-m", "public: rewrite")
    public_oid = repo_pair.git(repo_pair.public_author, "rev-parse", "HEAD")
    repo_pair.git(repo_pair.public_author, "push", "--force", "origin", "HEAD:main")

    with pytest.raises(UnsafeSyncError, match="fast-forward|diverged"):
        prepare_import(repo_pair.parent, manifest)

    assert not _worktree_path(repo_pair.parent, public_oid).exists()


def test_import_rejects_shared_file_ignored_by_parent(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    repo_pair.commit_parent(".gitignore", "images/\n")
    repo_pair.git(repo_pair.parent, "push", "origin", "HEAD:main")
    public_oid = repo_pair.commit_public("docs/images/diagram.svg", "<svg/>\n")
    worktree = _worktree_path(repo_pair.parent, public_oid)

    with pytest.raises(RepositoryError, match="import snapshot parity failed") as exc_info:
        prepare_import(repo_pair.parent, manifest)

    assert worktree.is_dir()
    assert (worktree / "docs/images/diagram.svg").is_file()
    assert repo_pair.git(worktree, "ls-files", "--", "docs/images/diagram.svg") == ""
    assert repo_pair.git(worktree, "diff", "--cached", "--name-only") == ""
    message = str(exc_info.value)
    assert "worktree remove" in message
    # The parity failure must name the dropped path, not just report a digest mismatch.
    assert "missing: docs/images/diagram.svg" in message


def test_import_reports_non_ascii_staged_paths(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_origin(repo_pair)
    repo_pair.commit_public("docs/日本語ガイド.rst", "公開側の変更\n")

    prepared = prepare_import(repo_pair.parent, manifest)

    assert PurePosixPath("docs/日本語ガイド.rst") in prepared.staged_paths
    assert all('"' not in path.as_posix() for path in prepared.staged_paths)
