from __future__ import annotations

from pathlib import Path, PurePosixPath

import pytest

from tools.public_sync.git import (
    RepositoryError,
    add_worktree,
    ensure_clean,
    gitlink_oid,
    is_ancestor,
    read_public_refs,
    run_git,
    run_git_result,
    stage_gitlink,
)
from tools.public_sync.tests.conftest import RepoPair


def test_reads_matching_gitlink_checkout_and_remote(repo_pair: RepoPair) -> None:
    refs = read_public_refs(repo_pair.parent, Path("public"), repo_pair.public_remote.as_uri())
    assert refs.gitlink_oid == repo_pair.public_oid
    assert refs.checkout_oid == repo_pair.public_oid
    assert refs.remote_main_oid == repo_pair.public_oid
    assert refs.remote_url == repo_pair.public_remote.as_uri()


def test_rejects_wrong_remote(repo_pair: RepoPair) -> None:
    repo_pair.git(
        repo_pair.public_checkout,
        "remote",
        "set-url",
        "origin",
        "https://example.invalid/x.git",
    )
    with pytest.raises(RepositoryError, match="remote URL"):
        read_public_refs(repo_pair.parent, Path("public"), repo_pair.public_remote.as_uri())


def test_rejects_dirty_public_checkout(repo_pair: RepoPair) -> None:
    (repo_pair.public_checkout / "README.rst").write_text("dirty")
    with pytest.raises(RepositoryError, match="dirty"):
        read_public_refs(repo_pair.parent, Path("public"), repo_pair.public_remote.as_uri())


def test_rejects_attached_public_head(repo_pair: RepoPair) -> None:
    repo_pair.git(repo_pair.public_checkout, "checkout", "main")
    with pytest.raises(RepositoryError, match="detached"):
        read_public_refs(repo_pair.parent, Path("public"), repo_pair.public_remote.as_uri())


def test_gitlink_oid_parses_submodule_entry(repo_pair: RepoPair) -> None:
    assert gitlink_oid(repo_pair.parent, PurePosixPath("public")) == repo_pair.public_oid


def test_gitlink_oid_parses_a_path_containing_a_space(repo_pair: RepoPair) -> None:
    repo_pair.git(
        repo_pair.parent,
        "update-index",
        "--add",
        "--cacheinfo",
        f"160000,{repo_pair.public_oid},public repo",
    )
    repo_pair.git(repo_pair.parent, "commit", "-m", "parent: add spaced gitlink")

    assert gitlink_oid(repo_pair.parent, PurePosixPath("public repo")) == repo_pair.public_oid


def test_gitlink_oid_rejects_regular_tree_entry(repo_pair: RepoPair) -> None:
    repo_pair.commit_parent("src/app.py", "print('x')\n")
    with pytest.raises(RepositoryError, match="not a gitlink"):
        gitlink_oid(repo_pair.parent, PurePosixPath("src/app.py"))


def test_read_public_refs_fetches_advanced_main(repo_pair: RepoPair) -> None:
    advanced = repo_pair.commit_public("README.rst", "advanced\n")
    refs = read_public_refs(repo_pair.parent, Path("public"), repo_pair.public_remote.as_uri())
    assert refs.gitlink_oid == repo_pair.public_oid
    assert refs.checkout_oid == repo_pair.public_oid
    assert refs.remote_main_oid == advanced


def test_is_ancestor_detects_fast_forward(repo_pair: RepoPair) -> None:
    p0 = repo_pair.public_oid
    p1 = repo_pair.commit_public("README.rst", "ff\n")
    repo_pair.git(repo_pair.public_checkout, "fetch", "origin", "main")
    assert is_ancestor(repo_pair.public_checkout, p0, p1) is True
    assert is_ancestor(repo_pair.public_checkout, p1, p0) is False


def test_symbolic_ref_detached_returns_one(repo_pair: RepoPair) -> None:
    result = run_git_result(repo_pair.public_checkout, "symbolic-ref", "-q", "HEAD")
    assert result.returncode == 1


def test_symbolic_ref_on_branch_returns_zero(repo_pair: RepoPair) -> None:
    result = run_git_result(repo_pair.public_author, "symbolic-ref", "-q", "HEAD")
    assert result.returncode == 0
    assert result.stdout.strip() == "refs/heads/main"


def test_symbolic_ref_invalid_repo_returns_128(tmp_path: Path) -> None:
    empty = tmp_path / "not-a-repo"
    empty.mkdir()
    result = run_git_result(empty, "symbolic-ref", "-q", "HEAD")
    assert result.returncode == 128
    with pytest.raises(RepositoryError):
        run_git(empty, "symbolic-ref", "-q", "HEAD")


def test_ensure_clean_rejects_dirty_parent(repo_pair: RepoPair) -> None:
    (repo_pair.parent / "scratch.txt").write_text("dirty\n")
    with pytest.raises(RepositoryError, match="dirty"):
        ensure_clean(repo_pair.parent)


def test_add_worktree_and_stage_gitlink(repo_pair: RepoPair, tmp_path: Path) -> None:
    worktree = tmp_path / "import-wt"
    branch = "sync/test-import"
    start = repo_pair.parent_head()
    add_worktree(repo_pair.parent, worktree, branch=branch, start_point=start)
    assert repo_pair.git(worktree, "rev-parse", "--abbrev-ref", "HEAD") == branch
    assert repo_pair.git(worktree, "rev-parse", "HEAD") == start

    new_oid = repo_pair.commit_public("README.rst", "for-gitlink\n")
    stage_gitlink(worktree, PurePosixPath("public"), new_oid)
    staged = repo_pair.git(worktree, "ls-files", "-s", "--", "public")
    assert staged.startswith("160000")
    assert new_oid in staged
