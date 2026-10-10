"""`tools.test_support` の pytest fixture。

利用側の test module で ``pytest_plugins = ("tools.test_support.plugin",)``
を宣言して読み込む。fixture は factory 関数への薄い wrapper であり、
プロジェクトの指定・複数個の構築が要る場合は ``workspace_factory`` を使うか
``tools.test_support.repos`` の関数を直接呼ぶ。
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from tools.test_support.repos import Workspace, create_owned_worktree, create_workspace


@pytest.fixture
def workspace_factory(tmp_path: Path) -> Callable[..., Workspace]:
    """`tmp_path` 配下に連番ディレクトリを作ってワークスペースと clone を構築する factory。"""
    counter = itertools.count()

    def factory(*, projects: Sequence[str] = ("maatlog",)) -> Workspace:
        return create_workspace(tmp_path / f"case{next(counter)}", projects=projects)

    return factory


@pytest.fixture
def workspace(workspace_factory: Callable[..., Workspace]) -> Workspace:
    """`projects/maatlog` の clone を持つワークスペース（実 Dev Container と同じ形）。"""
    return workspace_factory()


@pytest.fixture
def owned_worktree(workspace: Workspace, tmp_path: Path) -> Path:
    """`workspace` から作る、`.venv` を持たない detached worktree。"""
    return create_owned_worktree(workspace.root, tmp_path / "owned")
