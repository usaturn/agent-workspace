from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.test_support.repos import create_workspace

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


def remove_clone(fixture: Ownership) -> None:
    shutil.rmtree(clone_of(fixture))


def harness(fixture: Ownership, snippet: str, invocation: str) -> str:
    override = (
        "workspace_cli() {\n"
        f"    PYTHONPATH={shlex.quote(str(REPO_ROOT))} {shlex.quote(sys.executable)} -m tools.workspace "
        f'--registry {shlex.quote(str(fixture.registry))} "$@"\n'
        "}\n"
    )
    return f"TOOL_ROOT={shlex.quote(str(fixture.root))}\n{snippet}\n{override}{invocation}\n"


def run_snippet(
    fixture: Ownership, snippet: str, invocation: str, shell: str = "bash"
) -> subprocess.CompletedProcess[str]:
    """Run the skill's route-check block plus one invocation in the fixture."""
    return subprocess.run(
        [shell, "-c", f"set -uo pipefail\n{harness(fixture, snippet, invocation)}"],
        cwd=fixture.root,
        text=True,
        capture_output=True,
        check=False,
    )


def test_routes_workspace_and_project(ownership_fixture: Ownership, tmp_path: Path) -> None:
    snippet = extract_route_check(read(SKILL))
    root = ownership_fixture.root
    workspace = run_snippet(ownership_fixture, snippet, "route_of | jq -r '.kind, .path'")
    assert workspace.returncode == 0, workspace.stderr
    assert workspace.stdout.split() == ["workspace", str(root)]

    clone = run_snippet(ownership_fixture, snippet, "project_clone maatlog")
    assert clone.returncode == 0, clone.stderr
    assert Path(clone.stdout.strip().splitlines()[-1]) == clone_of(ownership_fixture)

    # The documented app worktree must base on the registered clone's origin/main,
    # never on the parent's origin/main.
    worktree = tmp_path / "app-work"
    driver = (
        'APP_ROOT="$(project_clone maatlog)"\n'
        'git -C "$APP_ROOT" fetch origin main\n'
        f'git -C "$APP_ROOT" worktree add "{worktree}" -b feature-app origin/main\n'
    )
    result = subprocess.run(
        ["bash", "-c", f"set -euo pipefail\n{harness(ownership_fixture, snippet, driver)}"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    app_head = _git(worktree, "rev-parse", "HEAD").stdout.strip()
    clone_main = _git(clone_of(ownership_fixture), "rev-parse", "origin/main").stdout.strip()
    parent_head = _git(root, "rev-parse", "HEAD").stdout.strip()
    assert app_head == clone_main
    assert app_head != parent_head
    routed = run_snippet(ownership_fixture, snippet, f"route_of {shlex.quote(str(worktree))} | jq -r .name")
    assert routed.stdout.strip() == "maatlog"


def test_app_worktree_path_stays_outside_the_registered_clone(ownership_fixture: Ownership) -> None:
    """The documented app worktree must not land inside the registered clone."""
    content = read(SKILL)
    snippet = extract_route_check(content)
    block = extract_block(content, "# repository-ownership app worktree")
    driver = block.replace("<name>", "maatlog").replace("<topic>", "app-work").replace("<branch>", "feature-app")
    root = ownership_fixture.root
    result = subprocess.run(
        ["bash", "-c", f"set -euo pipefail\n{harness(ownership_fixture, snippet, driver)}"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert _git(clone_of(ownership_fixture), "status", "--porcelain").stdout.strip() == ""
    assert _git(root, "status", "--porcelain").stdout.strip() == ""  # projects/ と .claude/worktrees/ は ignore
    worktree = root / ".claude" / "worktrees" / "maatlog-app-work"
    assert worktree.is_dir()
    assert not worktree.is_relative_to(clone_of(ownership_fixture))


def test_unregistered_origin_stops(ownership_fixture: Ownership) -> None:
    _git(clone_of(ownership_fixture), "remote", "set-url", "origin", "https://github.com/example/unrelated.git")
    snippet = extract_route_check(read(SKILL))
    routed = run_snippet(ownership_fixture, snippet, "route_of projects/maatlog")
    assert routed.returncode != 0
    assert "登録されていない" in routed.stderr
    clone = run_snippet(ownership_fixture, snippet, "project_clone maatlog")
    assert clone.returncode != 0
    assert "repository-ownership:" in clone.stderr


def test_missing_registered_clone_stops_and_points_at_prepare(ownership_fixture: Ownership) -> None:
    remove_clone(ownership_fixture)
    snippet = extract_route_check(read(SKILL))
    result = run_snippet(ownership_fixture, snippet, "project_clone maatlog")
    assert result.returncode != 0
    assert result.stdout.strip() == ""
    assert "repository-ownership:" in result.stderr
    assert "tools.workspace prepare maatlog" in result.stderr


def test_project_clone_is_not_confused_by_stderr_of_the_cli(ownership_fixture: Ownership) -> None:
    """uv の VIRTUAL_ENV の警告のように、CLI が標準エラーに何かを出しても project_clone は JSON だけを読む。"""
    snippet = extract_route_check(read(SKILL))
    noisy = (
        "workspace_cli() {\n"
        "    printf 'warning: VIRTUAL_ENV=/elsewhere does not match the project environment path\\n' >&2\n"
        f"    PYTHONPATH={shlex.quote(str(REPO_ROOT))} {shlex.quote(sys.executable)} -m tools.workspace "
        f'--registry {shlex.quote(str(ownership_fixture.registry))} "$@"\n'
        "}\n"
    )
    result = run_snippet(ownership_fixture, snippet, f"{noisy}project_clone maatlog")
    assert result.returncode == 0, result.stderr
    assert Path(result.stdout.strip().splitlines()[-1]) == clone_of(ownership_fixture)


@pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh is not installed")
def test_route_check_works_in_zsh(ownership_fixture: Ownership) -> None:
    """Claude Code's Bash tool is zsh, where `path` and `status` are special variables.

    A `local path` empties PATH inside the function, so `project_clone` must not use such names.
    """
    snippet = extract_route_check(read(SKILL))
    routed = run_snippet(ownership_fixture, snippet, "route_of | jq -r .kind", shell="zsh")
    assert routed.returncode == 0, routed.stderr
    assert routed.stdout.strip() == "workspace"
    clone = run_snippet(ownership_fixture, snippet, "project_clone maatlog", shell="zsh")
    assert clone.returncode == 0, clone.stderr
    assert Path(clone.stdout.strip().splitlines()[-1]) == clone_of(ownership_fixture)


def test_empty_cli_output_stops_project_clone(ownership_fixture: Ownership) -> None:
    snippet = extract_route_check(read(SKILL))
    result = run_snippet(ownership_fixture, snippet, "workspace_cli() { return 0; }\nproject_clone maatlog")
    assert result.returncode != 0
    assert result.stdout.strip() == ""


def test_app_worktree_block_stops_without_errexit(ownership_fixture: Ownership) -> None:
    """agent の bash は set -e ではない。clone が無ければ、親に branch も worktree も作らずに止まる。"""
    root = ownership_fixture.root
    remove_clone(ownership_fixture)
    content = read(SKILL)
    snippet = extract_route_check(content)
    block = extract_block(content, "# repository-ownership app worktree")
    driver = block.replace("<name>", "maatlog").replace("<topic>", "app-work").replace("<branch>", "feature-app")
    result = run_snippet(ownership_fixture, snippet, driver)
    assert result.returncode != 0
    assert not (root / ".claude" / "worktrees" / "maatlog-app-work").exists()
    assert _git(root, "branch", "--list", "feature-app").stdout.strip() == ""


def test_missing_tool_root_stops(ownership_fixture: Ownership) -> None:
    snippet = extract_route_check(read(SKILL))
    result = subprocess.run(
        ["bash", "-c", f"set -uo pipefail\nunset TOOL_ROOT\n{snippet}\nroute_of\n"],
        cwd=ownership_fixture.root,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "TOOL_ROOT" in result.stderr
