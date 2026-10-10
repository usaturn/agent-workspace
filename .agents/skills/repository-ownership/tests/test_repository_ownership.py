from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.test_support.registry import point_origin, write_registry
from tools.test_support.repos import SubmoduleState, create_parent_repo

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
    # 親の status に public が出ないことを確かめるテストがあるため、HEAD が gitlink と一致する PINNED にする。
    root = create_parent_repo(tmp_path / "repos", submodule_state=SubmoduleState.PINNED).root.resolve()
    point_origin(root, github_repo="usaturn/maatlog-poc")
    point_origin(root / "public", github_repo="usaturn/maatlog")
    # 一覧は親の root に置く（clone の場所は一覧を含むリポジトリの main worktree を基準に決まるため）。
    # 親の status に出る `?? projects.toml` は一覧のファイルで、public の gitlink とは関係が無い。
    registry = write_registry(
        root / "projects.toml",
        workspace_repo="usaturn/maatlog-poc",
        projects={"maatlog": {"repo": "usaturn/maatlog", "path": "public", "verify": "./scripts/ci/verify.sh"}},
    )
    return Ownership(root, registry)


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
    assert Path(clone.stdout.strip().splitlines()[-1]) == root / "public"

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
    public_main = _git(root / "public", "rev-parse", "origin/main").stdout.strip()
    parent_head = _git(root, "rev-parse", "HEAD").stdout.strip()
    assert app_head == public_main
    assert app_head != parent_head
    routed = run_snippet(ownership_fixture, snippet, f"route_of {shlex.quote(str(worktree))} | jq -r .name")
    assert routed.stdout.strip() == "maatlog"


def test_app_worktree_path_stays_outside_public(ownership_fixture: Ownership) -> None:
    """The documented app worktree must not land inside the public checkout."""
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
    assert _git(root / "public", "status", "--porcelain").stdout.strip() == ""
    for line in _git(root, "status", "--porcelain").stdout.splitlines():
        assert "public" not in line, line
    worktree = root / ".claude" / "worktrees" / "maatlog-app-work"
    assert worktree.is_dir()
    assert not worktree.is_relative_to(root / "public")


def test_unregistered_origin_stops(ownership_fixture: Ownership) -> None:
    root = ownership_fixture.root
    _git(root / "public", "remote", "set-url", "origin", "https://github.com/example/unrelated.git")
    snippet = extract_route_check(read(SKILL))
    routed = run_snippet(ownership_fixture, snippet, "route_of public")
    assert routed.returncode != 0
    assert "登録されていない" in routed.stderr
    clone = run_snippet(ownership_fixture, snippet, "project_clone maatlog")
    assert clone.returncode != 0
    assert "repository-ownership:" in clone.stderr


def test_missing_registered_clone_stops(ownership_fixture: Ownership) -> None:
    dotgit = ownership_fixture.root / "public" / ".git"
    if dotgit.is_dir() and not dotgit.is_symlink():
        shutil.rmtree(dotgit)
    else:
        dotgit.unlink()
    snippet = extract_route_check(read(SKILL))
    result = run_snippet(ownership_fixture, snippet, "project_clone maatlog")
    assert result.returncode != 0
    assert "repository-ownership:" in result.stderr
    assert "cause:" in result.stderr


@pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh is not installed")
def test_route_check_works_in_zsh(ownership_fixture: Ownership) -> None:
    """Claude Code's Bash tool is zsh, where `path` and `status` are special variables.

    A `local path` empties PATH inside the function, so `project_clone` must not use such names.
    """
    snippet = extract_route_check(read(SKILL))
    root = ownership_fixture.root
    routed = run_snippet(ownership_fixture, snippet, "route_of | jq -r .kind", shell="zsh")
    assert routed.returncode == 0, routed.stderr
    assert routed.stdout.strip() == "workspace"
    clone = run_snippet(ownership_fixture, snippet, "project_clone maatlog", shell="zsh")
    assert clone.returncode == 0, clone.stderr
    assert Path(clone.stdout.strip().splitlines()[-1]) == root / "public"


def test_empty_cli_output_stops_project_clone(ownership_fixture: Ownership) -> None:
    snippet = extract_route_check(read(SKILL))
    result = run_snippet(ownership_fixture, snippet, "workspace_cli() { return 0; }\nproject_clone maatlog")
    assert result.returncode != 0
    assert result.stdout.strip() == ""


def test_app_worktree_block_stops_without_errexit(ownership_fixture: Ownership) -> None:
    """agent の bash は set -e ではない。clone が無ければ、親に branch も worktree も作らずに止まる。"""
    root = ownership_fixture.root
    dotgit = root / "public" / ".git"
    if dotgit.is_dir() and not dotgit.is_symlink():
        shutil.rmtree(dotgit)
    else:
        dotgit.unlink()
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


def test_parent_staging_guard_rejects_gitlink(ownership_fixture: Ownership) -> None:
    snippet = extract_route_check(read(SKILL))
    root = ownership_fixture.root

    # A staged gitlink must trip the guard even alongside a legitimate file.
    # Advance the submodule HEAD first so `git add public` moves the gitlink.
    (root / "public" / "app.txt").write_text("app\n", encoding="utf-8")
    _git(root / "public", "add", "app.txt")
    _git(root / "public", "commit", "-m", "advance public")
    (root / "CLAUDE.md").write_text("# parent v2\n", encoding="utf-8")
    _git(root, "add", "CLAUDE.md", "public")
    staged = _git(root, "diff", "--cached", "--name-only").stdout
    assert "public" in staged.splitlines()
    blocked = run_snippet(ownership_fixture, snippet, "assert_no_gitlink_staged")
    assert blocked.returncode != 0
    assert "gitlink" in blocked.stderr

    _git(root, "reset", "-q", "--", "public")
    clean = run_snippet(ownership_fixture, snippet, "assert_no_gitlink_staged")
    assert clean.returncode == 0, clean.stderr
