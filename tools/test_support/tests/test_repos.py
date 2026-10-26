"""`tools.test_support.repos` の factory が、利用側のテストが前提にする実環境の形を作ることを確かめる。

ここで確かめるのは、壊れても利用側のテストが落ちず、実環境と違う形を黙って検査するようになる性質だけ
（checkout が `origin/main` の detached HEAD でローカルの `main` を持たない、`public` の checkout がきれい、
owned worktree が detached、ワークスペースが origin で登録先と判定される、fetch・push がローカルの bare
remote に向く）。どれもローカルの bare remote だけで作る fixture の特性テスト。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tools.test_support.repos import SubmoduleState, create_owned_worktree, create_parent_repo, create_workspace
from tools.workspace import load_registry, which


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
    return result.stdout.rstrip("\n")


def test_parent_repo_head_is_detached_at_origin_main_without_local_main(tmp_path: Path) -> None:
    """親 checkout は実 checkout と同じく `origin/main` の detached HEAD で、ローカルの `main` を持たない。"""
    parent = create_parent_repo(tmp_path / "case", submodule_state=SubmoduleState.PINNED)

    assert _git(parent.root, "branch", "--show-current") == ""
    assert _git(parent.root, "rev-parse", "HEAD") == _git(parent.root, "rev-parse", "refs/remotes/origin/main")
    assert _git(parent.root, "for-each-ref", "refs/heads/main") == ""


def test_public_checkout_is_clean(tmp_path: Path) -> None:
    """旧 `public/` の撤去のテスト（`test_legacy_public_removal.py`）は、どれも public を残す側を確かめる。

    fixture の public が汚れていると、テストの条件（worktree・stash・未 push）が無くても汚れだけで残り、
    理由を取り違えたまま通る。
    """
    parent = create_parent_repo(tmp_path / "case", submodule_state=SubmoduleState.PINNED)

    assert _git(parent.root / "public", "status", "--porcelain") == ""


def test_owned_worktree_is_detached(tmp_path: Path) -> None:
    parent = create_parent_repo(tmp_path / "case", submodule_state=SubmoduleState.PINNED)
    head = _git(parent.root, "rev-parse", "HEAD")

    worktree = create_owned_worktree(parent.root, tmp_path / "wt")

    assert _git(worktree, "rev-parse", "HEAD") == head
    assert _git(worktree, "branch", "--show-current") == ""


def test_create_workspace_checkouts_are_detached_and_routed_by_origin(tmp_path: Path) -> None:
    workspace = create_workspace(tmp_path / "repos")
    clone = workspace.projects["maatlog"]
    for checkout in (workspace.root, clone.path):
        assert _git(checkout, "for-each-ref", "refs/heads") == ""  # ローカルの main が無い
        assert _git(checkout, "rev-parse", "HEAD") == _git(checkout, "rev-parse", "origin/main")
        detached = subprocess.run(["git", "-C", str(checkout), "symbolic-ref", "-q", "HEAD"], capture_output=True)
        assert detached.returncode == 1
    # ワークスペースの origin が登録先と判定されないと、別の登録先の checkout を拒否するテストが
    # 「一覧に無い origin」で止まり、理由を取り違えたまま通る
    assert which(load_registry(workspace.registry), workspace.root).entry.kind == "workspace"


def test_create_workspace_fetches_from_local_remotes(tmp_path: Path) -> None:
    """origin は GitHub の URL のまま、insteadOf で fetch（と push）がローカルの bare remote に向く。

    insteadOf が外れると、利用側のテストの push（`test_working_safety.py` など）が実際の GitHub のリポジトリへ届く。
    """
    workspace = create_workspace(tmp_path / "repos", projects=("maatlog", "wabun"))
    pairs = [(workspace.root, workspace.origin), *((c.path, c.origin) for c in workspace.projects.values())]
    for checkout, origin in pairs:
        _git(checkout, "fetch", "-q", "origin", "main")
        assert _git(checkout, "rev-parse", "FETCH_HEAD") == _git(origin, "rev-parse", "main")
