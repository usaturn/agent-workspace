"""`tools.test_support.repos` の factory が実環境の形を再現することを固定する。

実親 checkout の `public` gitlink（mode 160000）・`git submodule status` の
先頭記号（`+` / ` ` / `-`）・venv の無い owned worktree を、ローカルの
bare remote だけで作る fixture の特性テスト。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tools.test_support.repos import SubmoduleState, create_owned_worktree, create_parent_repo


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-c",
            "protocol.file.allow=always",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-C",
            str(root),
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    # 先頭の空白は PINNED 状態の marker（' '）自体なので strip は末尾改行だけ。
    return result.stdout.rstrip("\n")


def _public_status_line(root: Path) -> str:
    status_lines = _git(root, "submodule", "status").splitlines()
    return next(line for line in status_lines if " public" in line)


@pytest.mark.parametrize(
    ("state", "marker"),
    [
        (SubmoduleState.DIVERGED, "+"),
        (SubmoduleState.PINNED, " "),
        (SubmoduleState.UNINITIALIZED, "-"),
    ],
)
def test_parent_repo_public_submodule_state(tmp_path: Path, state: SubmoduleState, marker: str) -> None:
    parent = create_parent_repo(tmp_path / "case", submodule_state=state)

    public_line = _public_status_line(parent.root)
    assert public_line[0] == marker
    entry = _git(parent.root, "ls-files", "-s", "public")
    assert entry.split()[0] == "160000"
    assert parent.gitlink_sha in entry


def test_parent_repo_has_local_origin_and_devenv_project_files(tmp_path: Path) -> None:
    parent = create_parent_repo(tmp_path / "case", submodule_state=SubmoduleState.DIVERGED)

    assert _git(parent.root, "remote", "get-url", "origin") == str(parent.origin)
    assert (parent.origin / "HEAD").exists()
    tracked = _git(parent.root, "ls-files").splitlines()
    assert "tools/devenv/pyproject.toml" in tracked
    assert "tools/devenv/uv.lock" in tracked
    assert ".gitmodules" in tracked


def test_pinned_head_matches_gitlink_and_diverged_differs(tmp_path: Path) -> None:
    pinned = create_parent_repo(tmp_path / "pinned", submodule_state=SubmoduleState.PINNED)
    assert pinned.submodule_head == pinned.gitlink_sha

    diverged = create_parent_repo(tmp_path / "diverged", submodule_state=SubmoduleState.DIVERGED)
    assert diverged.submodule_head is not None
    assert diverged.submodule_head != diverged.gitlink_sha

    uninit = create_parent_repo(tmp_path / "uninit", submodule_state=SubmoduleState.UNINITIALIZED)
    assert uninit.submodule_head is None
    assert (uninit.root / "public").is_dir()
    assert list((uninit.root / "public").iterdir()) == []


def test_owned_worktree_is_detached_and_has_no_venv(tmp_path: Path) -> None:
    parent = create_parent_repo(tmp_path / "case", submodule_state=SubmoduleState.PINNED)
    head = _git(parent.root, "rev-parse", "HEAD")

    worktree = create_owned_worktree(parent.root, tmp_path / "wt")

    assert _git(worktree, "rev-parse", "HEAD") == head
    assert _git(worktree, "branch", "--show-current") == ""
    assert not (worktree / ".venv").exists()
    assert not (worktree / "tools" / "devenv" / ".venv").exists()
    assert _git(worktree, "submodule", "status").splitlines()[0][0] == "-"
