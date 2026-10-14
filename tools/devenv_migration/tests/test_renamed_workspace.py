"""Renamed origins must route through the unchanged workspace CLI."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.test_support import create_workspace

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize(
    "origin", ["https://github.com/usaturn/agent-workspace.git", "git@github.com:usaturn/agent-workspace.git"]
)
def test_renamed_origin_is_workspace(tmp_path: Path, origin: str) -> None:
    workspace = create_workspace(tmp_path / "fixture", projects=())
    subprocess.run(["git", "remote", "set-url", "origin", origin], cwd=workspace.root, check=True)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.workspace",
            "--registry",
            str(ROOT / "projects.toml"),
            "which",
            str(workspace.root),
        ],
        cwd=ROOT,
        env=dict(os.environ, HOME=str(tmp_path), PYTHONPATH=str(ROOT)),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    route = json.loads(result.stdout)
    assert route["kind"] == "workspace"
    assert route["checkout"] == str(workspace.root)
    assert route["name"] == "agent-workspace"
