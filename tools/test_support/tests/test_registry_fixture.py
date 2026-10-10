"""テスト用の一覧と、origin を GitHub の URL に向ける fixture が実際の git で使えることを確かめる。"""

import subprocess
from pathlib import Path

from tools.test_support.registry import point_origin, write_registry
from tools.test_support.repos import SubmoduleState, create_parent_repo
from tools.workspace import parse_registry


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_point_origin_keeps_github_url_and_fetches_from_local_remote(tmp_path: Path) -> None:
    parent = create_parent_repo(tmp_path / "repos", submodule_state=SubmoduleState.PINNED)
    public = parent.root / "public"
    point_origin(public, github_repo="usaturn/maatlog")
    assert _git(public, "config", "--get", "remote.origin.url") == "https://github.com/usaturn/maatlog.git"
    _git(public, "fetch", "-q", "origin", "main")
    assert _git(public, "rev-parse", "FETCH_HEAD") == _git(parent.public_origin, "rev-parse", "main")


def test_write_registry_round_trips(tmp_path: Path) -> None:
    path = write_registry(
        tmp_path / "projects.toml",
        workspace_repo="usaturn/maatlog-poc",
        projects={
            "maatlog": {
                "repo": "usaturn/maatlog",
                "path": "public",
                "verify": "./v.sh",
                "release": True,
                "setup": [["uv", "run", "x y"], ["sh", "-c", 'echo "a"']],
            }
        },
    )
    parsed = parse_registry(path.read_text(encoding="utf-8"))
    assert parsed.workspace.repo == "usaturn/maatlog-poc" and parsed.workspace.ci_required is False
    assert parsed.projects["maatlog"].path == "public" and parsed.projects["maatlog"].release is True
    assert parsed.projects["maatlog"].setup == [["uv", "run", "x y"], ["sh", "-c", 'echo "a"']]
