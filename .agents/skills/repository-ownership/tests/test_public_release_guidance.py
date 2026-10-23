from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tools.test_support.registry import write_registry
from tools.test_support.repos import Workspace, create_owned_worktree, create_workspace

ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / ".agents/skills/version-export/SKILL.md"
OWNERSHIP = ROOT / ".agents/skills/repository-ownership/SKILL.md"


def extract_block(path: Path, marker: str) -> str:
    match = re.search(r"```bash\n(" + re.escape(marker) + r"\n.*?)\n```", path.read_text(), re.DOTALL)
    assert match is not None, f"executable block missing: {marker}"
    return match.group(1)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    fixture = create_workspace(tmp_path / "repos", projects=("maatlog", "wabun-rst-ulint"))
    write_registry(
        fixture.registry,
        workspace_repo="usaturn/maatlog-poc",
        projects={
            name: {
                "repo": clone.repo,
                "verify": "./scripts/ci/verify.sh",
                "release": True,
            }
            for name, clone in fixture.projects.items()
        },
    )
    rules = fixture.root / ".agents/projects"
    rules.mkdir(parents=True)
    for name in fixture.projects:
        (rules / f"{name}.md").write_text("# Rules\n\n## リリース\n\nProject-specific release rules.\n")
    return fixture


def run(cwd: Path, snippet: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    # The agent's Bash tool runs without set -e, so the documented `|| exit 1` and checks are what stop it.
    return subprocess.run(
        ["bash", "-c", snippet],
        cwd=cwd,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def routing(fixture: Workspace, name: str) -> subprocess.CompletedProcess[str]:
    helpers = extract_block(OWNERSHIP, "# repository-ownership route check")
    override = (
        "workspace_cli() { "
        f"PYTHONPATH={shlex.quote(str(ROOT))} {shlex.quote(sys.executable)} -m tools.workspace "
        f'--registry {shlex.quote(str(fixture.registry))} "$@"; }}\n'
    )
    snippet = (
        f"{helpers}\n{override}"
        f"{extract_block(SKILL, '# version-export release route')}\n"
        'printf "%s\\n" "$REPO" "$APP_ROOT" "$RULES"\n'
    )
    return run(fixture.root, snippet, {"TOOL_ROOT": str(fixture.root), "NAME": name})


def test_release_routes_from_registry(workspace: Workspace) -> None:
    project = workspace.projects["maatlog"]
    result = routing(workspace, "maatlog")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        project.repo,
        str(project.path),
        str(workspace.root / ".agents/projects/maatlog.md"),
    ]


@pytest.mark.parametrize("case", ["release-unset", "missing-section"])
def test_release_route_refuses_incomplete_or_disabled_target(workspace: Workspace, case: str) -> None:
    name = "wabun-rst-ulint"
    if case == "release-unset":
        # A project that does not write `release` is not release-enabled.
        write_registry(
            workspace.registry,
            workspace_repo="usaturn/maatlog-poc",
            projects={
                registered_name: {"repo": clone.repo, "verify": "./scripts/ci/verify.sh"}
                | ({} if registered_name == name else {"release": True})
                for registered_name, clone in workspace.projects.items()
            },
        )
    else:
        (workspace.root / ".agents/projects/wabun-rst-ulint.md").write_text("# No release rules\n")
    result = routing(workspace, name)
    assert result.returncode != 0
    assert result.stdout == ""


def test_ci_gate_queries_the_selected_repository(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "gh"
    # Only the selected repository's PR fails its checks; the same number resolved against another
    # repository (the cwd's origin, when --repo is missing) passes.
    stub.write_text(
        "#!/bin/sh\n"
        "selected=no; watch=no; prev=\n"
        'for arg in "$@"; do\n'
        '    if [ "$prev" = --repo ] && [ "$arg" = "$SELECTED_REPO" ]; then selected=yes; fi\n'
        '    if [ "$arg" = --watch ]; then watch=yes; fi\n'
        '    prev="$arg"\n'
        "done\n"
        'if [ "$selected" = yes ] && [ "$watch" = yes ]; then exit 1; fi\n'
        "exit 0\n"
    )
    stub.chmod(0o755)
    repo = "usaturn/maatlog"
    result = run(
        tmp_path,
        extract_block(SKILL, "# version-export public CI gate"),
        {"PATH": f"{bin_dir}:{os.environ['PATH']}", "PR_NUMBER": "12", "REPO": repo, "SELECTED_REPO": repo},
    )
    assert result.returncode != 0


def test_tag_guard_protects_the_selected_project(workspace: Workspace, tmp_path: Path) -> None:
    clone = workspace.projects["maatlog"]
    working = create_owned_worktree(clone.path, tmp_path / "working")
    sha = git(working, "rev-parse", "origin/main")
    # Someone else moves main; this worktree's origin/main stays at the release SHA until it fetches.
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(clone.origin), str(other))
    (other / "README.md").write_text("main moved\n")
    git(other, "add", "README.md")
    git(other, "commit", "-m", "main moved")
    git(other, "push", "origin", "HEAD:refs/heads/main")
    # A local branch named origin/main resolves before the remote-tracking ref and would hide the move.
    git(working, "branch", "origin/main", sha)
    env = {"VERSION": "9.9.9", "RELEASE_SHA": sha, "WORK_ROOT": str(working)}
    result = run(working, extract_block(SKILL, "# version-export tag guard"), env)
    assert result.returncode != 0
