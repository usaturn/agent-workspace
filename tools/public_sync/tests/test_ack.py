from __future__ import annotations

from pathlib import PurePosixPath

import pytest

from tools.public_sync.git import RepositoryError
from tools.public_sync.model import AckResult, Manifest
from tools.public_sync.operations import UnsafeSyncError, prepare_ack
from tools.public_sync.tests.conftest import RepoPair


def _sync_parent_shared_to_public(repo_pair: RepoPair) -> None:
    repo_pair.commit_parent("README.rst", "public initial\n")


def test_ack_stages_only_the_new_public_gitlink(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    before_parent = repo_pair.parent_head()
    public_oid = repo_pair.commit_public(".github/workflows/ci.yml", "name: changed\n")
    # Capture after the intentional public advance; prepare_ack must not mutate remotes.
    before_remote = repo_pair.remote_refs()

    result = prepare_ack(repo_pair.parent, manifest)

    assert result == AckResult(public_oid, PurePosixPath("public"))
    assert repo_pair.git(repo_pair.parent, "diff", "--cached", "--name-only") == "public"
    assert repo_pair.git(repo_pair.public_checkout, "branch", "--show-current") == ""
    assert repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD") == public_oid
    assert repo_pair.parent_head() == before_parent
    assert repo_pair.remote_refs() == before_remote


def test_ack_when_parent_shared_matches_public_p1(repo_pair: RepoPair, manifest: Manifest) -> None:
    """Case (b): shared digest equals P1 after public absorbed parent content."""
    _sync_parent_shared_to_public(repo_pair)
    repo_pair.commit_parent("README.rst", "exported content\n")
    # Public advances with the same shared content (simulates merged export PR).
    public_oid = repo_pair.commit_public("README.rst", "exported content\n")
    before_remote = repo_pair.remote_refs()
    before_parent = repo_pair.parent_head()

    result = prepare_ack(repo_pair.parent, manifest)

    assert result.public_oid == public_oid
    assert result.staged_path == PurePosixPath("public")
    assert repo_pair.git(repo_pair.parent, "diff", "--cached", "--name-only") == "public"
    assert repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD") == public_oid
    assert repo_pair.parent_head() == before_parent
    assert repo_pair.remote_refs() == before_remote


def test_ack_rejects_unimported_shared_differences(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    public_oid = repo_pair.commit_public("README.rst", "from public\n")
    before_remote = repo_pair.remote_refs()
    before_parent = repo_pair.parent_head()
    before_public = repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD")

    with pytest.raises(UnsafeSyncError, match="unimported shared"):
        prepare_ack(repo_pair.parent, manifest)

    assert repo_pair.parent_head() == before_parent
    assert repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD") == before_public
    assert repo_pair.git(repo_pair.parent, "diff", "--cached", "--name-only") == ""
    assert repo_pair.remote_refs() == before_remote
    assert public_oid != before_public


def test_ack_rejects_shared_to_public_owned_rename(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    repo_pair.git(repo_pair.public_author, "mv", "README.rst", "CONTRIBUTING.md")
    repo_pair.git(repo_pair.public_author, "commit", "-m", "public: move shared file")
    public_oid = repo_pair.git(repo_pair.public_author, "rev-parse", "HEAD")
    repo_pair.git(repo_pair.public_author, "push", "origin", "HEAD:main")

    with pytest.raises(UnsafeSyncError, match="unimported shared"):
        prepare_ack(repo_pair.parent, manifest)

    assert repo_pair.git(repo_pair.public_checkout, "rev-parse", "HEAD") != public_oid
    assert repo_pair.git(repo_pair.parent, "diff", "--cached", "--name-only") == ""


def test_ack_rejects_dirty_parent(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    repo_pair.commit_public(".github/workflows/ci.yml", "name: changed\n")
    (repo_pair.parent / "README.rst").write_text("dirty\n")

    with pytest.raises(RepositoryError, match="dirty"):
        prepare_ack(repo_pair.parent, manifest)


def test_ack_rejects_dirty_public_checkout(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    repo_pair.commit_public(".github/workflows/ci.yml", "name: changed\n")
    (repo_pair.public_checkout / "README.rst").write_text("dirty public\n")

    with pytest.raises(RepositoryError, match="dirty"):
        prepare_ack(repo_pair.parent, manifest)


def test_ack_rejects_non_fast_forward(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    repo_pair.git(repo_pair.public_author, "checkout", "--orphan", "rewrite")
    (repo_pair.public_author / "README.rst").write_text("rewritten history\n")
    repo_pair.git(repo_pair.public_author, "add", "README.rst")
    repo_pair.git(repo_pair.public_author, "commit", "-m", "public: rewrite")
    repo_pair.git(repo_pair.public_author, "push", "--force", "origin", "HEAD:main")
    before_remote = repo_pair.remote_refs()
    before_parent = repo_pair.parent_head()

    with pytest.raises(UnsafeSyncError, match="fast-forward|diverged"):
        prepare_ack(repo_pair.parent, manifest)

    assert repo_pair.parent_head() == before_parent
    assert repo_pair.git(repo_pair.parent, "diff", "--cached", "--name-only") == ""
    assert repo_pair.remote_refs() == before_remote


def test_ack_nothing_when_p0_equals_p1(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    before_remote = repo_pair.remote_refs()

    with pytest.raises(RepositoryError, match="nothing to ack"):
        prepare_ack(repo_pair.parent, manifest)

    assert repo_pair.remote_refs() == before_remote


def test_ack_rejects_unclassified_parent_paths(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared_to_public(repo_pair)
    repo_pair.commit_parent("scripts/release-private.sh", "private\n")
    repo_pair.commit_public(".github/workflows/ci.yml", "name: changed\n")
    before_remote = repo_pair.remote_refs()

    with pytest.raises(UnsafeSyncError, match="unclassified parent paths"):
        prepare_ack(repo_pair.parent, manifest)

    assert repo_pair.remote_refs() == before_remote
