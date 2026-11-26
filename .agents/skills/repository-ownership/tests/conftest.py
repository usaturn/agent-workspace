import shutil
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from tools.test_support.repos import Workspace, create_workspace


@pytest.fixture
def tool_workspace(tmp_path: Path) -> Callable[[Sequence[str]], Workspace]:
    """起動スクリプトの位置と登録先の両方を fixture の checkout に揃える。"""
    source = Path(__file__).resolve().parents[4]

    def create(projects: Sequence[str]) -> Workspace:
        workspace = create_workspace(tmp_path / "repos", projects=projects)
        scripts = workspace.root / ".agents/scripts"
        scripts.mkdir(parents=True)
        for name in ("workspace_ops.py", "secret_scan.py", "push_verified_sha.py"):
            shutil.copyfile(source / ".agents/scripts" / name, scripts / name)
        (workspace.root / "tools").symlink_to(source / "tools", target_is_directory=True)
        with (workspace.root / ".git/info/exclude").open("a") as exclude:
            exclude.write("\n/.agents/scripts/\n/tools\n")
        return workspace

    return create
