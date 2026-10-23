from __future__ import annotations

import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.test_support.repos import create_owned_worktree, create_workspace

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL = REPO_ROOT / ".agents/skills/repository-ownership/SKILL.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def extract_route_check(skill_text: str) -> str:
    """Extract the canonical route-check bash block from the skill document."""
    pattern = re.compile(
        r"```bash\n(# repository-ownership route check\n.*?)\n```",
        re.DOTALL,
    )
    match = pattern.search(skill_text)
    assert match is not None, "route-check bash block not found in skill"
    block = match.group(1)
    lines = block.splitlines()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    common = min(indents) if indents else 0
    return "\n".join(line[common:] for line in lines) + "\n"


def extract_block(skill_text: str, marker: str) -> str:
    """Extract a fenced bash block whose first line is the marker comment.

    The block may be indented inside a list item; leading whitespace before
    the marker and the closing fence is tolerated and removed by the dedent.
    """
    pattern = re.compile(r"```bash\n([ \t]*" + re.escape(marker) + r"\n.*?)\n[ \t]*```", re.DOTALL)
    match = pattern.search(skill_text)
    assert match is not None, f"{marker!r} bash block not found in skill"
    block = match.group(1)
    lines = block.splitlines()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    common = min(indents) if indents else 0
    return "\n".join(line[common:] for line in lines) + "\n"


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=test", *args],
        cwd=cwd,
        check=check,
        text=True,
        capture_output=True,
    )


@dataclass(frozen=True)
class Ownership:
    root: Path
    registry: Path


@pytest.fixture
def ownership_fixture(tmp_path: Path) -> Ownership:
    # ワークスペースと、一覧に登録した projects/maatlog の clone（tools.test_support の実環境の形）。
    workspace = create_workspace(tmp_path / "repos")
    return Ownership(workspace.root, workspace.registry)


def clone_of(fixture: Ownership) -> Path:
    return fixture.root / "projects" / "maatlog"


def harness(fixture: Ownership, snippet: str, invocation: str) -> str:
    override = (
        "workspace_cli() {\n"
        f"    PYTHONPATH={shlex.quote(str(REPO_ROOT))} {shlex.quote(sys.executable)} -m tools.workspace "
        f'--registry {shlex.quote(str(fixture.registry))} "$@"\n'
        "}\n"
    )
    return f"TOOL_ROOT={shlex.quote(str(fixture.root))}\n{snippet}\n{override}{invocation}\n"


def run_snippet(fixture: Ownership, snippet: str, invocation: str) -> subprocess.CompletedProcess[str]:
    """Run the skill's route-check block plus one invocation in the fixture."""
    return subprocess.run(
        ["bash", "-c", f"set -uo pipefail\n{harness(fixture, snippet, invocation)}"],
        cwd=fixture.root,
        text=True,
        capture_output=True,
        check=False,
    )


def test_route_of_routes_a_project_worktree_under_the_workspace(ownership_fixture: Ownership) -> None:
    """route_of reports the project of the given path, and of the current directory without one.

    The project worktree sits under the workspace's .claude/worktrees/, where the app worktree block puts it,
    so a check that looked at the containing path instead of the origin would call it the workspace.
    """
    worktree = create_owned_worktree(
        clone_of(ownership_fixture), ownership_fixture.root / ".claude" / "worktrees", name="maatlog-topic"
    )
    snippet = extract_route_check(read(SKILL))
    target = shlex.quote(str(worktree))
    result = run_snippet(
        ownership_fixture, snippet, f"route_of {target} | jq -r .name\ncd -- {target} && route_of | jq -r .name"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["maatlog", "maatlog"]


def test_app_worktree_path_stays_outside_the_registered_clone(ownership_fixture: Ownership) -> None:
    """The documented app worktree must not land inside the registered clone."""
    content = read(SKILL)
    snippet = extract_route_check(content)
    block = extract_block(content, "# repository-ownership app worktree")
    driver = block.replace("<name>", "maatlog").replace("<topic>", "app-work").replace("<branch>", "feature-app")
    result = run_snippet(ownership_fixture, snippet, driver)
    assert result.returncode == 0, result.stderr
    clone = clone_of(ownership_fixture)
    listed = _git(clone, "worktree", "list", "--porcelain").stdout.splitlines()
    assert len([line for line in listed if line.startswith("worktree ")]) == 2  # the block added one to the clone
    assert _git(clone, "status", "--porcelain").stdout.strip() == ""
    assert _git(ownership_fixture.root, "status", "--porcelain").stdout.strip() == ""


def test_project_clone_refuses_a_checkout_of_another_repository(ownership_fixture: Ownership) -> None:
    """A checkout of another registered repository (the workspace) at the clone's path is not the project's clone."""
    workspace_url = _git(ownership_fixture.root, "config", "--get", "remote.origin.url").stdout.strip()
    _git(clone_of(ownership_fixture), "remote", "set-url", "origin", workspace_url)
    snippet = extract_route_check(read(SKILL))
    result = run_snippet(ownership_fixture, snippet, "project_clone maatlog")
    assert result.returncode != 0
    assert result.stdout.strip() == ""
