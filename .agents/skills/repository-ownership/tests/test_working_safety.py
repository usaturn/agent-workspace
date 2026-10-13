from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tools.test_support.repos import Workspace, create_owned_worktree, create_workspace

ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / ".agents/skills/repository-ownership/SKILL.md"


def block(marker: str = "route check") -> str:
    # Blocks inside a list item are indented; the dedent turns them back into the commands an agent runs.
    match = re.search(
        rf"```bash\n([ \t]*# repository-ownership {re.escape(marker)}\n.*?)\n[ \t]*```",
        SKILL.read_text(),
        re.DOTALL,
    )
    assert match is not None
    return textwrap.dedent(match.group(1))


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
    return create_workspace(tmp_path / "repos", projects=("maatlog", "wabun-rst-ulint"))


def run(
    workspace: Workspace, cwd: Path, invocation: str, env: dict[str, str] | None = None, shell: str = "bash"
) -> subprocess.CompletedProcess[str]:
    override = (
        "workspace_cli() { "
        f"PYTHONPATH={shlex.quote(str(ROOT))} {shlex.quote(sys.executable)} -m tools.workspace "
        f'--registry {shlex.quote(str(workspace.registry))} "$@"; }}\n'
    )
    return subprocess.run(
        [
            shell,
            "-c",
            f"set -euo pipefail\nTOOL_ROOT={shlex.quote(str(workspace.root))}\n{block()}\n{override}{invocation}",
        ],
        cwd=cwd,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("name", ["maatlog", "wabun-rst-ulint", "maatlog-poc"])
def test_registered_linked_worktree_is_accepted(workspace: Workspace, tmp_path: Path, name: str) -> None:
    clone = workspace.root if name == "maatlog-poc" else workspace.projects[name].path
    working = create_owned_worktree(clone, tmp_path / "working", name=name)
    result = run(workspace, working, f"assert_working_root {name}")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("case", ["main", "clone", "subdirectory", "wrong-project", "unregistered"])
def test_unsafe_working_root_is_rejected(workspace: Workspace, tmp_path: Path, case: str) -> None:
    clone = workspace.projects["wabun-rst-ulint"].path
    working = create_owned_worktree(clone, tmp_path / "working")
    cwd = working
    if case == "main":
        cwd = workspace.root
    elif case == "clone":
        cwd = clone
    elif case == "subdirectory":
        cwd = working / "nested"
        cwd.mkdir()
    elif case == "unregistered":
        git(
            clone,
            "remote",
            "set-url",
            "origin",
            "https://github.com/example/unregistered.git",
        )
    name = "maatlog" if case == "wrong-project" else "wabun-rst-ulint"
    result = run(workspace, cwd, f"assert_working_root {name}")
    assert result.returncode != 0


def prepare_scan(workspace: Workspace, tmp_path: Path) -> tuple[Path, dict[str, str], Path]:
    clone = workspace.projects["wabun-rst-ulint"].path
    working = create_owned_worktree(clone, tmp_path / "working")
    # The CI-owned base configuration is deliberately different from the branch configuration.
    (working / ".gitleaks.toml").write_text('title = "trusted base"\n[extend]\nuseDefault = true\n')
    git(working, "add", ".gitleaks.toml")
    git(working, "commit", "-m", "base rules")
    git(working, "push", "origin", "HEAD:refs/heads/main")
    git(working, "fetch", "origin", "main")
    for index in range(2):
        (working / ".gitleaks.toml").write_text(f'title = "weakened branch {index}"\n')
        git(working, "add", ".gitleaks.toml")
        git(working, "commit", "-m", f"candidate {index}")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "scan.json"
    scanner = bin_dir / "gitleaks"
    scanner.write_text(
        f"#!{sys.executable}\n"
        "import json, os, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "config = pathlib.Path(args[args.index('--config') + 1])\n"
        "record = {'args': args, 'config': config.read_text(), 'path': str(config), "
        "'env': {key: os.environ.get(key) for key in ('GITLEAKS_CONFIG', 'GITLEAKS_CONFIG_TOML')}}\n"
        f"pathlib.Path({str(log)!r}).write_text(json.dumps(record))\n"
        "if os.environ.get('SCAN_THEN_COMMIT'):\n"
        "    import subprocess\n"
        "    subprocess.run(['git', 'commit', '--allow-empty', '-qm', 'after scan'], check=True)\n"
        "sys.exit(int(os.environ.get('SCAN_EXIT', '0')))\n",
        encoding="utf-8",
    )
    scanner.chmod(0o755)
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "GITLEAKS_CONFIG": str(working / ".gitleaks.toml"),
        "GITLEAKS_CONFIG_TOML": 'title="environment bypass"',
    }
    return working, env, log


def test_pre_push_scan_uses_base_rules_and_fixed_commit(workspace: Workspace, tmp_path: Path) -> None:
    working, env, log = prepare_scan(workspace, tmp_path)
    sha = git(working, "rev-parse", "HEAD")
    base = git(working, "rev-parse", "origin/main")
    result = run(workspace, working, "scan_before_push wabun-rst-ulint", env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == sha
    record = json.loads(log.read_text())
    assert record["config"] == 'title = "trusted base"\n[extend]\nuseDefault = true\n'
    assert record["env"] == {"GITLEAKS_CONFIG": None, "GITLEAKS_CONFIG_TOML": None}
    assert f"--log-opts={base}..{sha}" in record["args"]
    assert "--redact" in record["args"]
    assert "--ignore-gitleaks-allow" in record["args"]
    assert not Path(record["path"]).exists()


@pytest.mark.parametrize("case", ["failure", "ignore-file", "ignore-symlink", "missing-config"])
def test_pre_push_scan_does_not_approve_unsafe_input(workspace: Workspace, tmp_path: Path, case: str) -> None:
    working, env, log = prepare_scan(workspace, tmp_path)
    if case == "failure":
        env["SCAN_EXIT"] = "1"
    elif case == "ignore-file":
        (working / ".gitleaksignore").write_text("ignored-fingerprint\n")
    elif case == "ignore-symlink":
        (working / ".gitleaksignore").symlink_to("missing-ignore-file")
    else:
        git(working, "update-ref", "refs/remotes/origin/main", "origin/main~1")
        # Keep the trusted remote on the commit before the config was added.
        git(
            workspace.projects["wabun-rst-ulint"].origin,
            "update-ref",
            "refs/heads/main",
            "main~1",
        )
    result = run(workspace, working, "scan_before_push wabun-rst-ulint", env)
    assert result.returncode != 0
    assert result.stdout.strip() == ""
    if case != "failure":
        assert not log.exists()


def prepare_scanned_push(tmp_path: Path) -> tuple[Workspace, Path, dict[str, str]]:
    # Spaces and non-ASCII characters in the paths must not change what is scanned or pushed.
    base = tmp_path / "空白 と 日本語"
    workspace = create_workspace(base / "repos", projects=("wabun-rst-ulint",))
    working, env, _ = prepare_scan(workspace, base)
    return workspace, working, env


def scanned_push(branch: str) -> str:
    return block("scanned push").replace("<name>", "wabun-rst-ulint").replace("<branch>", branch)


def pushed(workspace: Workspace, branch: str) -> str | None:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=workspace.projects["wabun-rst-ulint"].origin,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() or None


# Claude Code's Bash tool runs zsh, where `$VAR:r` and the like are modifiers that would break the refspec.
@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize("branch", ["feature/scanned", "release/wabun-rst-ulint/0.1.1"])
def test_scanned_push_sends_the_scanned_commit(tmp_path: Path, shell: str, branch: str) -> None:
    workspace, working, env = prepare_scanned_push(tmp_path)
    sha = git(working, "rev-parse", "HEAD")
    result = run(workspace, working, scanned_push(branch), env, shell=shell)
    assert result.returncode == 0, result.stderr
    assert pushed(workspace, branch) == sha


@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_scanned_push_ignores_head_moved_after_scan(tmp_path: Path, shell: str) -> None:
    workspace, working, env = prepare_scanned_push(tmp_path)
    sha = git(working, "rev-parse", "HEAD")
    env["SCAN_THEN_COMMIT"] = "1"
    result = run(workspace, working, scanned_push("feature/scanned"), env, shell=shell)
    assert result.returncode == 0, result.stderr
    assert git(working, "rev-parse", "HEAD") != sha
    assert pushed(workspace, "feature/scanned") == sha


@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize("case", ["scan-failure", "empty-output"])
@pytest.mark.parametrize("existing", [False, True], ids=["new-branch", "existing-branch"])
def test_scanned_push_does_not_push_without_a_scanned_commit(
    tmp_path: Path, shell: str, case: str, existing: bool
) -> None:
    workspace, working, env = prepare_scanned_push(tmp_path)
    before = None
    if existing:
        # An empty refspec source would delete a branch pushed earlier, so it must stay where it was.
        before = git(working, "rev-parse", "origin/main")
        git(working, "push", "origin", f"{before}:refs/heads/feature/scanned")
    invocation = scanned_push("feature/scanned")
    if case == "scan-failure":
        env["SCAN_EXIT"] = "1"
    else:
        invocation = f"scan_before_push() {{ :; }}\n{invocation}"
    result = run(workspace, working, invocation, env, shell=shell)
    assert result.returncode != 0
    assert pushed(workspace, "feature/scanned") == before
