"""ワークスペースが扱うリポジトリの一覧（projects.toml）を読み、作業場所の登録先を判定する。"""

from tools.workspace.errors import WorkspaceError
from tools.workspace.git import repo_from_url
from tools.workspace.locate import Located, which
from tools.workspace.registry import DEFAULT_REGISTRY, Entry, Registry, load_registry, parse_registry

__all__ = [
    "DEFAULT_REGISTRY",
    "Entry",
    "Located",
    "Registry",
    "WorkspaceError",
    "load_registry",
    "parse_registry",
    "repo_from_url",
    "which",
]
