"""`tools.test_support.plugin` の pytest fixture が利用できることを固定する。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from tools.test_support.repos import Workspace

pytest_plugins = ("tools.test_support.plugin",)


def test_workspace_fixture_has_the_registered_clone(workspace: Workspace) -> None:
    clone = workspace.projects["maatlog"]
    assert (clone.path / ".git").exists()
    assert clone.path == workspace.root / "projects" / "maatlog"


def test_workspace_factory_overrides_projects(workspace_factory: Callable[..., Workspace]) -> None:
    built = workspace_factory(projects=("alpha", "beta"))
    assert sorted(built.projects) == ["alpha", "beta"]
    assert (built.root / "projects" / "beta" / ".git").exists()


def test_owned_worktree_fixture_has_no_venv(owned_worktree: Path) -> None:
    assert not (owned_worktree / ".venv").exists()
