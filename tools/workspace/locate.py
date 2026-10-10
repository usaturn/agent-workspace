"""作業場所（パス）の checkout が、一覧のどの登録先かを判定する。"""

from dataclasses import dataclass
from pathlib import Path

from tools.workspace.errors import WorkspaceError
from tools.workspace.git import origin_url, redact_url, repo_from_url, toplevel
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
