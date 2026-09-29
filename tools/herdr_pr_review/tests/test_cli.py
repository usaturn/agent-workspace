"""cli.py の試験。herdr は FakeHerdr、時計は ScheduledClock、作業ツリーは一時の git リポジトリを使う。"""

import subprocess
from pathlib import Path

import pytest

from tools.herdr_pr_review.cli import RepoRootError, resolve_repo_root

PARENT_ORIGIN = "https://github.com/usaturn/maatlog-poc.git"
_GIT_OPTIONS = ("-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false")


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *_GIT_OPTIONS, "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _init_repo(path: Path, *, origin: str | None = PARENT_ORIGIN, commit: bool = False) -> Path:
    """一時の git リポジトリを作り、実パスを返す。"""
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    if origin is not None:
        _git(path, "remote", "add", "origin", origin)
    if commit:
        _git(path, "commit", "-q", "--allow-empty", "-m", "init")
    return path.resolve()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _init_repo(tmp_path / "parent")


def test_repo_root_is_the_toplevel_from_a_subdirectory(repo: Path) -> None:
    nested = repo / "a" / "b"
    nested.mkdir(parents=True)
    assert resolve_repo_root(nested) == repo


def test_repo_root_moves_from_a_linked_worktree_to_the_main_worktree(tmp_path: Path) -> None:
    main = _init_repo(tmp_path / "parent", commit=True)
    linked = tmp_path / "linked"
    _git(main, "worktree", "add", "-q", "-b", "feature", str(linked))
    assert resolve_repo_root(linked) == main


def test_repo_root_moves_from_the_public_submodule_to_the_superproject(tmp_path: Path) -> None:
    source = _init_repo(tmp_path / "public-source", origin=None, commit=True)
    main = _init_repo(tmp_path / "parent", commit=True)
    _git(main, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "public")
    assert resolve_repo_root(main / "public") == main


@pytest.mark.parametrize(
    "origin",
    [
        "git@github.com:usaturn/maatlog-poc.git",
        "ssh://git@github.com/usaturn/maatlog-poc",
        "https://github.com/USATURN/maatlog-poc/",
        "https://x-access-token@github.com/usaturn/maatlog-poc.git",
    ],
)
def test_repo_root_accepts_the_parent_origin_forms(tmp_path: Path, origin: str) -> None:
    root = _init_repo(tmp_path / "parent", origin=origin)
    assert resolve_repo_root(root) == root


@pytest.mark.parametrize(
    "origin", ["https://github.com/usaturn/maatlog.git", "https://github.com/usaturn/maatlog-poc-fork.git", None]
)
def test_repo_root_rejects_other_repositories_without_showing_the_url(tmp_path: Path, origin: str | None) -> None:
    root = _init_repo(tmp_path / "other", origin=origin)
    with pytest.raises(RepoRootError, match="親リポジトリ usaturn/maatlog-poc の checkout の中で実行してください"):
        resolve_repo_root(root)
    with pytest.raises(RepoRootError) as caught:
        resolve_repo_root(root)
    assert "github.com" not in str(caught.value)


def test_repo_root_outside_git_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(RepoRootError, match="git の作業ツリーの中で実行してください"):
        resolve_repo_root(plain)
