"""テスト用の一覧が、ワークスペースの CI の扱いを実際の一覧とそろえることを確かめる。"""

from pathlib import Path

from tools.test_support.registry import write_registry
from tools.workspace import DEFAULT_REGISTRY, parse_registry


def test_written_registry_exempts_the_workspace_like_the_real_registry(tmp_path: Path) -> None:
    """ずれると、finalize などの利用側が実環境と逆の CI の扱いのワークスペースを黙って検査する。"""
    path = write_registry(tmp_path / "projects.toml", workspace_repo="usaturn/maatlog-poc")
    real = parse_registry(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    assert parse_registry(path.read_text(encoding="utf-8")).workspace.ci_required is real.workspace.ci_required
