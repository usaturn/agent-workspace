from __future__ import annotations

import os
import re
import shlex
import shutil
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
    return subprocess.run(
        ["bash", "-c", f"set -euo pipefail\n{snippet}"],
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


@pytest.mark.parametrize("name", ["maatlog", "wabun-rst-ulint", "usaturn/wabun-rst-ulint"])
def test_release_routes_from_registry(workspace: Workspace, name: str) -> None:
    expected = name.split("/")[-1]
    result = routing(workspace, name)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        workspace.projects[expected].repo,
        str(workspace.projects[expected].path),
        str(workspace.root / ".agents/projects" / f"{expected}.md"),
    ]


@pytest.mark.parametrize(
    "case", ["disabled", "workspace", "unknown", "missing-rules", "missing-section", "missing-clone"]
)
def test_release_route_refuses_incomplete_or_disabled_target(workspace: Workspace, case: str) -> None:
    name = "wabun-rst-ulint"
    rules = workspace.root / ".agents/projects/wabun-rst-ulint.md"
    if case == "disabled":
        write_registry(
            workspace.registry,
            workspace_repo="usaturn/maatlog-poc",
            projects={
                registered_name: {
                    "repo": clone.repo,
                    "verify": "./scripts/ci/verify.sh",
                    "release": registered_name != name,
                }
                for registered_name, clone in workspace.projects.items()
            },
        )
    elif case == "workspace":
        name = "maatlog-poc"
    elif case == "unknown":
        name = "unregistered"
    elif case == "missing-rules":
        rules.unlink()
    elif case == "missing-section":
        rules.write_text("# No release rules\n")
    else:
        git(
            workspace.projects[name].path,
            "remote",
            "set-url",
            "origin",
            "https://github.com/example/wrong.git",
        )
    result = routing(workspace, name)
    assert result.returncode != 0
    assert result.stdout == ""


@pytest.mark.parametrize("repo", ["usaturn/maatlog", "usaturn/wabun-rst-ulint"])
@pytest.mark.parametrize(("watch_exit", "json_exit"), [(0, 0), (1, 0), (0, 1)])
def test_ci_gate_queries_the_selected_repository(tmp_path: Path, repo: str, watch_exit: int, json_exit: int) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "gh.log"
    stub = bin_dir / "gh"
    stub.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$*" >> {shlex.quote(str(log))}\n'
        f'case "$*" in *--watch*) exit {watch_exit};; *--json*) exit {json_exit};; esac\n'
        "exit 0\n"
    )
    stub.chmod(0o755)
    result = run(
        tmp_path,
        extract_block(SKILL, "# version-export public CI gate"),
        {"PATH": f"{bin_dir}:{os.environ['PATH']}", "PR_NUMBER": "12", "REPO": repo},
    )
    assert result.returncode == (watch_exit or json_exit), result.stderr
    calls = log.read_text().splitlines()
    assert calls == [f"pr checks 12 --repo {repo} --watch"] + (
        [f"pr checks 12 --repo {repo} --json name,bucket,workflow"] if watch_exit == 0 else []
    )


@pytest.mark.parametrize("name", ["maatlog", "wabun-rst-ulint"])
@pytest.mark.parametrize(
    "case", ["unchanged", "tag-exists", "main-moved", "main-moved-behind-local-branch", "fetch-fails", "list-fails"]
)
def test_tag_guard_protects_the_selected_project(workspace: Workspace, tmp_path: Path, name: str, case: str) -> None:
    clone = workspace.projects[name]
    working = create_owned_worktree(clone.path, tmp_path / "working")
    sha = git(working, "rev-parse", "origin/main")
    env = {"VERSION": "9.9.9", "RELEASE_SHA": sha, "WORK_ROOT": str(working)}
    if case == "tag-exists":
        git(clone.origin, "tag", "v9.9.9", "main")
    elif case.startswith("main-moved"):
        (working / "README.md").write_text("main moved\n")
        git(working, "add", "README.md")
        git(working, "commit", "-m", "main moved")
        git(working, "push", "origin", "HEAD:refs/heads/main")
        if case == "main-moved-behind-local-branch":
            # A local branch named origin/main resolves before the remote-tracking ref and would hide the move.
            git(working, "branch", "origin/main", sha)
    elif case == "fetch-fails":
        git(working, "remote", "set-url", "origin", str(tmp_path / "no-remote.git"))
    elif case == "list-fails":
        real_git = shutil.which("git")
        assert real_git is not None
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "git"
        stub.write_text(f'#!/bin/sh\ncase "$*" in *" ls-remote "*) exit 1;; esac\nexec {shlex.quote(real_git)} "$@"\n')
        stub.chmod(0o755)
        env["PATH"] = f"{bin_dir}:{os.environ['PATH']}"
    result = run(
        working,
        extract_block(SKILL, "# version-export tag guard"),
        env,
    )
    if case == "unchanged":
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0
    assert git(working, "tag", "--list") == ""
