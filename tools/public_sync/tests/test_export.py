from __future__ import annotations

from pathlib import Path, PurePosixPath

import pytest

from tools.public_sync.git import RepositoryError
from tools.public_sync.model import Manifest
from tools.public_sync.operations import UnsafeSyncError, prepare_export
from tools.public_sync.tests.conftest import RepoPair


def _sync_parent_shared_to_public(repo_pair: RepoPair) -> None:
    """Align parent shared content with the current public gitlink tip."""
    repo_pair.commit_parent("README.rst", "public initial\n")


def _seed_public_owned_ci(repo_pair: RepoPair) -> str:
    """Advance public with a public-owned CI file and align gitlink + checkout."""
    public_oid = repo_pair.commit_public(".github/workflows/ci.yml", "name: public-ci\n")
    repo_pair.git(repo_pair.public_checkout, "fetch", "origin")
    repo_pair.git(repo_pair.public_checkout, "checkout", "--detach", public_oid)
    repo_pair.git(
        repo_pair.parent,
        "update-index",
        "--add",
        "--cacheinfo",
        f"160000,{public_oid},public",
    )
    repo_pair.git(repo_pair.parent, "commit", "-m", "parent: ack public-owned ci")
    return public_oid


def _export_worktree_path(parent: Path, parent_head: str) -> Path:
    return parent / ".worktrees" / f"public-export-{parent_head[:12]}"


def test_export_preserves_public_owned_files_and_remote(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    before_remote = repo_pair.remote_refs()
    public_ci = (repo_pair.public_checkout / ".github/workflows/ci.yml").read_bytes()
    parent_head = repo_pair.commit_parent("README.rst", "from parent\n")
    before_parent = parent_head
    before_public_head = repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD")

    prepared = prepare_export(repo_pair.parent, manifest)

    assert prepared.branch == f"sync/export-parent-{parent_head[:12]}"
    assert prepared.path == _export_worktree_path(repo_pair.parent, parent_head)
    assert prepared.base_oid == before_public_head
    assert prepared.target_oid == parent_head
    assert (prepared.path / "README.rst").read_text() == "from parent\n"
    assert (prepared.path / ".github/workflows/ci.yml").read_bytes() == public_ci
    assert PurePosixPath(".github/workflows/ci.yml") not in prepared.staged_paths
    assert PurePosixPath("README.rst") in prepared.staged_paths
    assert repo_pair.git(prepared.path, "rev-parse", "HEAD") == before_public_head
    assert repo_pair.parent_head() == before_parent
    assert repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD") == before_public_head
    assert (repo_pair.public_checkout / "README.rst").read_text() == "public initial\n"
    assert repo_pair.remote_refs() == before_remote


def test_export_stages_shared_file_deletion(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    repo_pair.commit_parent("src/app.py", "print('shared')\n")
    # Mirror the shared file onto public so P0 includes it, then re-align gitlink.
    public_oid = repo_pair.commit_public("src/app.py", "print('shared')\n")
    repo_pair.git(repo_pair.public_checkout, "fetch", "origin")
    repo_pair.git(repo_pair.public_checkout, "checkout", "--detach", public_oid)
    repo_pair.git(
        repo_pair.parent,
        "update-index",
        "--add",
        "--cacheinfo",
        f"160000,{public_oid},public",
    )
    repo_pair.git(repo_pair.parent, "commit", "-m", "parent: align gitlink with src")

    (repo_pair.parent / "src" / "app.py").unlink()
    repo_pair.git(repo_pair.parent, "add", "-A", "--", "src")
    repo_pair.git(repo_pair.parent, "commit", "-m", "parent: drop src")
    parent_head = repo_pair.parent_head()
    before_remote = repo_pair.remote_refs()

    prepared = prepare_export(repo_pair.parent, manifest)

    assert PurePosixPath("src/app.py") in prepared.staged_paths or PurePosixPath("src") in prepared.staged_paths
    staged = repo_pair.git(prepared.path, "diff", "--cached", "--name-only")
    assert "src/app.py" in staged
    assert not (prepared.path / "src" / "app.py").exists()
    assert repo_pair.remote_refs() == before_remote
    assert prepared.target_oid == parent_head


def test_export_reports_non_ascii_staged_paths(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    repo_pair.commit_parent("docs/日本語ガイド.rst", "親側の変更\n")

    prepared = prepare_export(repo_pair.parent, manifest)

    assert PurePosixPath("docs/日本語ガイド.rst") in prepared.staged_paths
    assert all('"' not in path.as_posix() for path in prepared.staged_paths)


def test_export_parity_failure_names_the_dropped_path(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    # A public-owned .gitignore makes `git add -A` skip a shared file; the design
    # forbids `git add -f`, so parity is the only guard against silent drops.
    public_oid = repo_pair.commit_public(".gitignore", "images/\n")
    repo_pair.git(repo_pair.public_checkout, "fetch", "origin")
    repo_pair.git(repo_pair.public_checkout, "checkout", "--detach", public_oid)
    repo_pair.git(
        repo_pair.parent,
        "update-index",
        "--add",
        "--cacheinfo",
        f"160000,{public_oid},public",
    )
    repo_pair.git(repo_pair.parent, "commit", "-m", "parent: ack public gitignore")
    parent_head = repo_pair.commit_parent("docs/images/diagram.svg", "<svg/>\n")
    worktree = _export_worktree_path(repo_pair.parent, parent_head)
    before_remote = repo_pair.remote_refs()

    with pytest.raises(RepositoryError, match="export snapshot parity failed") as exc_info:
        prepare_export(repo_pair.parent, manifest)

    message = str(exc_info.value)
    assert "missing: docs/images/diagram.svg" in message
    assert "worktree remove" in message
    assert worktree.is_dir()
    assert repo_pair.remote_refs() == before_remote


def test_export_refuses_when_public_advanced(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    repo_pair.commit_parent("README.rst", "from parent\n")
    public_oid = repo_pair.commit_public("README.rst", "from public\n")
    before_remote = repo_pair.remote_refs()
    before_parent = repo_pair.parent_head()
    branches_before = repo_pair.git(repo_pair.public_checkout, "branch", "--list")

    with pytest.raises(RepositoryError, match="import or ack"):
        prepare_export(repo_pair.parent, manifest)

    assert not _export_worktree_path(repo_pair.parent, before_parent).exists()
    assert repo_pair.git(repo_pair.public_checkout, "branch", "--list") == branches_before
    assert repo_pair.parent_head() == before_parent
    assert repo_pair.remote_refs() == before_remote
    assert not _export_worktree_path(repo_pair.parent, public_oid).exists()


def test_export_rejects_dirty_parent(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    (repo_pair.parent / "README.rst").write_text("dirty\n")

    with pytest.raises(RepositoryError, match="dirty"):
        prepare_export(repo_pair.parent, manifest)


def test_export_rejects_dirty_public_checkout(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    (repo_pair.public_checkout / "README.rst").write_text("dirty public\n")

    with pytest.raises(RepositoryError, match="dirty"):
        prepare_export(repo_pair.parent, manifest)


def test_export_rejects_unclassified_parent_paths(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    repo_pair.commit_parent("scripts/release-private.sh", "private\n")
    parent_head = repo_pair.parent_head()
    before_remote = repo_pair.remote_refs()

    with pytest.raises(UnsafeSyncError, match="unclassified parent paths"):
        prepare_export(repo_pair.parent, manifest)

    assert not _export_worktree_path(repo_pair.parent, parent_head).exists()
    assert repo_pair.remote_refs() == before_remote


def test_export_existing_worktree_path_names_public_owner(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    parent_head = repo_pair.commit_parent("README.rst", "from parent\n")
    worktree = _export_worktree_path(repo_pair.parent, parent_head)
    worktree.parent.mkdir(parents=True, exist_ok=True)
    worktree.mkdir()
    before_remote = repo_pair.remote_refs()

    with pytest.raises(RepositoryError) as exc_info:
        prepare_export(repo_pair.parent, manifest)

    message = str(exc_info.value)
    public_abs = str(repo_pair.public_checkout.resolve())
    worktree_abs = str(worktree.resolve())
    assert public_abs in message
    assert "worktree remove" in message
    assert worktree_abs in message
    assert "git -C" in message
    assert repo_pair.remote_refs() == before_remote


def test_export_leaves_worktree_when_post_create_step_fails(
    repo_pair: RepoPair,
    manifest: Manifest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.public_sync.operations as ops

    _sync_parent_shared_to_public(repo_pair)
    _seed_public_owned_ci(repo_pair)
    parent_head = repo_pair.commit_parent("README.rst", "from parent\n")
    worktree = _export_worktree_path(repo_pair.parent, parent_head)
    before_remote = repo_pair.remote_refs()
    public_abs = str(repo_pair.public_checkout.resolve())
    worktree_abs = str(worktree.resolve())

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RepositoryError("simulated materialize failure")

    monkeypatch.setattr(ops, "materialize", boom)

    with pytest.raises(RepositoryError) as exc_info:
        prepare_export(repo_pair.parent, manifest)

    message = str(exc_info.value)
    assert "simulated materialize failure" in message
    assert public_abs in message
    assert "owner repository:" in message
    assert "worktree remove" in message
    assert worktree_abs in message
    assert "git -C" in message
    assert f"git -C {public_abs} worktree remove {worktree_abs}" in message
    assert worktree.is_dir()
    assert repo_pair.remote_refs() == before_remote
    # Branch was created in the public repository owner.
    assert f"sync/export-parent-{parent_head[:12]}" in repo_pair.git(repo_pair.public_checkout, "branch", "--list")
