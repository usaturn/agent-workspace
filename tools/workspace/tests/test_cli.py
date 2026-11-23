"""python -m tools.workspace の which を、実際の git の checkout で確かめる。"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tools.test_support.repos import WORKSPACE_REPO, Workspace, create_workspace
from tools.workspace import locate
from tools.workspace.cli import main
from tools.workspace.errors import WorkspaceError
from tools.workspace.registry import load_registry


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


def test_working_root_rejects_a_worktree_of_another_registered_repo(workspace: Workspace) -> None:
    worktree = workspace.root / "worktree"
    _git(workspace.projects["maatlog"].path, "worktree", "add", "-q", "--detach", str(worktree))

    with pytest.raises(WorkspaceError):
        locate.working_root(load_registry(workspace.registry), worktree, WORKSPACE_REPO)


def test_working_root_rejects_the_registered_clone(workspace: Workspace) -> None:
    with pytest.raises(WorkspaceError):
        locate.working_root(load_registry(workspace.registry), workspace.projects["maatlog"].path, "maatlog")


def test_working_root_preserves_whitespace_in_git_paths(workspace: Workspace) -> None:
    worktree = workspace.root / "検証 'worktree' \r\n"
    _git(workspace.projects["maatlog"].path, "worktree", "add", "-q", "--detach", str(worktree))

    assert locate.working_root(load_registry(workspace.registry), worktree, "usaturn/maatlog") == worktree


def test_route_rejects_caller_outside_tool_root(workspace: Workspace) -> None:
    tool_root = Path(__file__).resolve().parents[3]
    script = tool_root / ".agents/scripts/workspace_ops.py"
    argv = [sys.executable, str(script), "route", "--registry", str(workspace.registry), "show", "maatlog"]
    routed = subprocess.run(argv, cwd=tool_root, capture_output=True)
    assert routed.returncode == 0
    assert json.loads(routed.stdout)["repo"] == "usaturn/maatlog"

    misplaced = subprocess.run(argv, cwd=workspace.root, capture_output=True)
    assert misplaced.returncode == 2
    assert not misplaced.stdout


def test_working_root_rejects_an_overridden_git_checkout(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    worktree = workspace.root / "worktree"
    _git(workspace.projects["maatlog"].path, "worktree", "add", "-q", "--detach", str(worktree))
    registry = load_registry(workspace.registry)
    unrelated = workspace.root / "unrelated"
    unrelated.mkdir()
    git_dir = (worktree / ".git").read_text(encoding="utf-8").removeprefix("gitdir: ").removesuffix("\n")
    monkeypatch.setenv("GIT_DIR", git_dir)
    monkeypatch.setenv("GIT_WORK_TREE", str(unrelated))

    with pytest.raises(WorkspaceError):
        locate.working_root(registry, unrelated, "maatlog")


def test_route_rejects_forwarding_a_help_option_as_a_key(workspace: Workspace) -> None:
    tool_root = Path(__file__).resolve().parents[3]
    script = tool_root / ".agents/scripts/workspace_ops.py"

    result = subprocess.run(
        [sys.executable, str(script), "route", "--registry", str(workspace.registry), "show", "--", "--help"],
        cwd=tool_root,
        capture_output=True,
    )

    assert result.returncode == 2
    assert not result.stdout


def test_route_rejects_an_overridden_git_checkout(
    workspace: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool_root = Path(__file__).resolve().parents[3]
    script = tool_root / ".agents/scripts/workspace_ops.py"
    target = tmp_path / "unrelated"
    target.mkdir()
    monkeypatch.setenv("GIT_DIR", str(workspace.root / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(target))

    result = subprocess.run(
        [sys.executable, str(script), "route", "--registry", str(workspace.registry), "which", str(target)],
        cwd=tool_root,
        capture_output=True,
    )

    assert result.returncode == 2
    assert not result.stdout


def test_which_resolves_origin_from_checkout_config(
    workspace: Workspace, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "remote.origin.url")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "file:///example-mirror")

    code, payload, _ = run(capsys, "--registry", str(workspace.registry), "which", str(workspace.root))

    assert code == 0
    assert payload["repo"] == WORKSPACE_REPO


def test_which_reads_origin_from_a_local_include(workspace: Workspace, capsys: pytest.CaptureFixture[str]) -> None:
    included = workspace.root / ".git" / "included origin"
    _git(
        workspace.root, "config", "--file", str(included), "remote.origin.url", f"https://github.com/{WORKSPACE_REPO}"
    )
    _git(workspace.root, "config", "--local", "--unset", "remote.origin.url")
    _git(workspace.root, "config", "--local", "include.path", str(included))

    code, payload, _ = run(capsys, "--registry", str(workspace.registry), "which", str(workspace.root))

    assert code == 0
    assert payload["repo"] == WORKSPACE_REPO


def test_which_uses_the_origin_configured_for_the_linked_worktree(
    workspace: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    worktree = workspace.root / "worktree"
    _git(workspace.root, "config", "--local", "extensions.worktreeConfig", "true")
    _git(workspace.root, "config", "--local", "--unset", "remote.origin.url")
    _git(workspace.root, "worktree", "add", "-q", "--detach", str(worktree))
    app_repo = workspace.projects["maatlog"].repo
    _git(worktree, "config", "--worktree", "remote.origin.url", f"https://github.com/{app_repo}")

    code, payload, _ = run(capsys, "--registry", str(workspace.registry), "which", str(worktree))

    assert code == 0
    assert payload["repo"] == app_repo


def test_which_rejects_conflicting_checkout_origins(workspace: Workspace, capsys: pytest.CaptureFixture[str]) -> None:
    worktree = workspace.root / "worktree"
    _git(workspace.root, "config", "--local", "extensions.worktreeConfig", "true")
    _git(workspace.root, "worktree", "add", "-q", "--detach", str(worktree))
    app_repo = workspace.projects["maatlog"].repo
    _git(worktree, "config", "--worktree", "remote.origin.url", f"https://github.com/{app_repo}")

    code, _, _ = run(capsys, "--registry", str(workspace.registry), "which", str(worktree))

    assert code == 2
