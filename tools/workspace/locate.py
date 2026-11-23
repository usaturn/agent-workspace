"""作業場所（パス）の checkout が、一覧のどの登録先かを判定する。"""

import os
from dataclasses import dataclass
from pathlib import Path

from tools.workspace.errors import WorkspaceError
from tools.workspace.git import is_linked_worktree, origin_url, redact_url, repo_from_url, toplevel
from tools.workspace.registry import Entry, Registry


@dataclass(frozen=True, slots=True)
class Located:
    entry: Entry
    checkout: Path


def which(registry: Registry, path: Path) -> Located:
    """パスではなく checkout の origin の URL を一覧と照合する。一覧に無ければ WorkspaceError。"""
    if not path.exists():
        raise WorkspaceError(f"パスが無い: {path}")
    checkout = toplevel(path if path.is_dir() else path.parent)
    url = origin_url(checkout)
    repo = repo_from_url(url)
    if repo is None:
        raise WorkspaceError(f"origin が GitHub の URL ではない: {redact_url(url)}")
    entry = registry.find_repo(repo)
    if entry is None:
        raise WorkspaceError(f"origin のリポジトリ {repo} は projects.toml に登録されていない")
    return Located(entry, checkout)


def working_root(registry: Registry, cwd: Path, key: str) -> Path:
    """登録先に対応する linked worktree の物理 root を返す。"""
    if any(name in os.environ for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")):
        raise WorkspaceError("Git の作業場所を上書きする環境変数が設定されている")

    expected = registry.find_repo(key) if "/" in key else registry.find_name(key)
    if expected is None:
        raise WorkspaceError(f"projects.toml に {key} が無い")

    physical_cwd = cwd.resolve(strict=True)
    located = which(registry, physical_cwd)
    if (
        located.entry != expected
        or located.checkout != physical_cwd
        or located.checkout == expected.path.resolve()
        or not is_linked_worktree(located.checkout)
    ):
        raise WorkspaceError(f"{expected.repo} の linked worktree の root で実行する")
    return located.checkout
