"""実際の projects.toml の構造を確かめる。値（リポジトリ名など）は固定しない。"""

from pathlib import Path

from tools.workspace import load_registry

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_real_registry_loads_and_referenced_files_exist() -> None:
    registry = load_registry(REPO_ROOT / "projects.toml")
    workspace, *projects = registry.entries
    assert workspace.kind == "workspace"
    assert (REPO_ROOT / workspace.verify).is_file(), workspace.verify
    assert projects, "プロジェクトが 1 件も登録されていない"
    for entry in projects:
        assert entry.rules is not None and entry.rules.is_file(), f"{entry.name}: 規則ファイルが無い"
