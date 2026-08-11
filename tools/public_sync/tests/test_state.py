from __future__ import annotations

from pathlib import PurePosixPath

from tools.public_sync.model import ExitCode, Manifest, SyncState
from tools.public_sync.state import classify_state, unclassified_parent_paths
from tools.public_sync.tests.conftest import RepoPair


def _sync_parent_shared(repo_pair: RepoPair) -> None:
    """Align parent shared content with the public initial tree."""
    repo_pair.commit_parent("README.rst", "public initial\n")


def _exit_for(state: SyncState) -> ExitCode:
    from tools.public_sync.cli import status_exit_code

    return status_exit_code(state)


def test_unclassified_parent_paths_lists_only_unknown(repo_pair: RepoPair, manifest: Manifest) -> None:
    repo_pair.commit_parent(".superpowers/config", "private\n")
    repo_pair.commit_parent("scripts/ci/verify.sh", "#!/bin/sh\n")
    repo_pair.commit_parent("scripts/release-private.sh", "private release\n")

    paths = unclassified_parent_paths(repo_pair.parent, manifest)

    assert paths == (PurePosixPath("scripts/release-private.sh"),)


def test_synchronized_when_gitlink_and_shared_match(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared(repo_pair)

    report = classify_state(repo_pair.parent, manifest)

    assert report.state is SyncState.SYNCHRONIZED
    assert report.refs is not None
    assert report.refs.gitlink_oid == report.refs.remote_main_oid
    assert report.parent_digest is not None
    assert report.public_digest is not None
    assert report.parent_digest == report.public_digest
    assert _exit_for(report.state) is ExitCode.OK


def test_parent_shared_edit_requires_export(repo_pair: RepoPair, manifest: Manifest) -> None:
    repo_pair.commit_parent("README.rst", "parent edit\n")

    report = classify_state(repo_pair.parent, manifest)

    assert report.state is SyncState.EXPORT_REQUIRED
    assert report.refs is not None
    assert report.refs.gitlink_oid == report.refs.remote_main_oid
    assert report.parent_digest != report.public_digest
    assert _exit_for(report.state) is ExitCode.ACTION_REQUIRED


def test_public_shared_fast_forward_requires_import(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared(repo_pair)
    public_oid = repo_pair.commit_public("README.rst", "from public\n")

    report = classify_state(repo_pair.parent, manifest)

    assert report.state is SyncState.IMPORT_REQUIRED
    assert report.refs is not None
    assert report.refs.remote_main_oid == public_oid
    assert report.refs.gitlink_oid != public_oid
    assert "ack allowed" not in report.reason
    assert _exit_for(report.state) is ExitCode.ACTION_REQUIRED


def test_public_shared_to_public_owned_rename_requires_import(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared(repo_pair)
    repo_pair.git(repo_pair.public_author, "mv", "README.rst", "CONTRIBUTING.md")
    repo_pair.git(repo_pair.public_author, "commit", "-m", "public: move shared file")
    repo_pair.git(repo_pair.public_author, "push", "origin", "HEAD:main")

    report = classify_state(repo_pair.parent, manifest)

    assert report.state is SyncState.IMPORT_REQUIRED
    assert "ack allowed" not in report.reason


def test_public_only_fast_forward_requires_ack(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared(repo_pair)
    repo_pair.commit_public(".github/workflows/ci.yml", "name: public\n")

    report = classify_state(repo_pair.parent, manifest)

    assert report.state is SyncState.IMPORT_REQUIRED
    assert "ack allowed" in report.reason
    assert _exit_for(report.state) is ExitCode.ACTION_REQUIRED


def test_public_rewritten_history_is_unsafe(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared(repo_pair)
    author = repo_pair.public_author
    repo_pair.git(author, "checkout", "--orphan", "rewrite")
    (author / "README.rst").write_text("rewritten history\n")
    repo_pair.git(author, "add", "README.rst")
    repo_pair.git(author, "commit", "-m", "public: rewrite")
    repo_pair.git(author, "push", "--force", "origin", "HEAD:main")

    report = classify_state(repo_pair.parent, manifest)

    assert report.state is SyncState.UNSAFE
    assert report.refs is not None
    assert (
        "fast-forward" in report.reason.lower()
        or "non-fast-forward" in report.reason.lower()
        or "diverg" in report.reason.lower()
    )
    assert _exit_for(report.state) is ExitCode.UNSAFE


def test_unclassified_parent_path_is_unsafe(repo_pair: RepoPair, manifest: Manifest) -> None:
    repo_pair.commit_parent(".superpowers/config", "private\n")
    repo_pair.commit_parent("scripts/ci/verify.sh", "#!/bin/sh\n")
    repo_pair.commit_parent("scripts/release-private.sh", "private release\n")

    report = classify_state(repo_pair.parent, manifest)

    assert report.state is SyncState.UNSAFE
    assert report.refs is None
    assert report.parent_digest is None
    assert report.public_digest is None
    assert "scripts/release-private.sh" in report.reason
    assert _exit_for(report.state) is ExitCode.UNSAFE


def test_unclassified_path_in_public_diff_is_unsafe(repo_pair: RepoPair, manifest: Manifest) -> None:
    _sync_parent_shared(repo_pair)
    repo_pair.commit_public("unknown-root/file.txt", "surprise\n")

    report = classify_state(repo_pair.parent, manifest)

    assert report.state is SyncState.UNSAFE
    assert report.refs is not None
    assert "unknown-root/file.txt" in report.reason
    assert _exit_for(report.state) is ExitCode.UNSAFE
