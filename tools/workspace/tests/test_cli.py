"""python -m tools.workspace の which を、実際の git の checkout で確かめる。"""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tools.test_support.repos import Workspace, create_workspace
from tools.workspace.cli import main


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    return create_workspace(tmp_path / "repos")


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, Any, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if code == 0 else None, captured.err


def test_which_routes_project_worktree_under_the_workspace_by_origin(
    workspace: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    # repository-ownership の app worktree と同じく、ワークスペースの .claude/worktrees/ の下に置く
    worktree = workspace.root / ".claude" / "worktrees" / "maatlog-topic"
    _git(workspace.projects["maatlog"].path, "worktree", "add", "-q", "--detach", str(worktree))
    code, payload, _ = run(capsys, "--registry", str(workspace.registry), "which", str(worktree))
    assert code == 0
    assert (payload["kind"], payload["name"]) == ("project", "maatlog")


def test_which_rejects_unregistered_github_origin(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = tmp_path / "unregistered"
    _git(tmp_path, "init", "-q", str(other))
    _git(other, "remote", "add", "origin", "https://github.com/unregistered-owner/unregistered-repo.git")

    code = main(["--registry", str(workspace.registry), "which", str(other)])
    captured = capsys.readouterr()

    assert code != 0
    assert not captured.out.strip()


def test_which_does_not_print_token_of_unrecognized_origin(
    workspace: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # userinfo が token だけでも user:token でも、秘密値を出さない。
    for name, userinfo in (("token-only", "s3cr3t-token"), ("user-token", "user:s3cr3t-token")):
        other = tmp_path / name
        _git(tmp_path, "init", "-q", str(other))
        _git(other, "remote", "add", "origin", f"https://{userinfo}@gitlab.example/usaturn/maatlog.git")
        code, _, err = run(capsys, "--registry", str(workspace.registry), "which", str(other))
        assert code != 0, name
        assert "s3cr3t-token" not in err, name
