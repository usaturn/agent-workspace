from __future__ import annotations

import os
import random
import re
import shlex
import shutil
import string
import subprocess
import sys
import textwrap
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from tools.test_support.repos import Workspace, create_owned_worktree

ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / ".agents/skills/repository-ownership/SKILL.md"
BLOG_RULES = ROOT / ".agents/projects/blog.md"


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
def workspace(tool_workspace: Callable[[Sequence[str]], Workspace]) -> Workspace:
    return tool_workspace(("maatlog", "wabun-rst-ulint"))


def run(
    workspace: Workspace, cwd: Path, invocation: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    # The agent's Bash tool runs without set -e, so the documented `&&` chains are what stop it.
    return subprocess.run(
        ["bash", "-c", f"TOOL_ROOT={shlex.quote(str(workspace.root))}\n{block()}\n{invocation}"],
        cwd=cwd,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        check=False,
    )


def scan_commit(
    workspace: Workspace, working: Path, env: dict[str, str], branch: str = "main"
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            ".agents/scripts/secret_scan.py",
            "commit-scan",
            "--cwd",
            str(working),
            "--name",
            "wabun-rst-ulint",
            "--remote",
            "origin",
            "--branch",
            branch,
            "--policy",
            "base-config",
        ],
        cwd=workspace.root,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_route_show_rejects_help_without_returning_a_route(workspace: Workspace) -> None:
    result = run(workspace, workspace.root, "route_show --help")
    assert result.returncode != 0
    assert not result.stdout


def prepare_scan(workspace: Workspace, tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Put the base rules on origin/main, add an unpushed commit, and put an approve-all scanner on PATH."""
    clone = workspace.projects["wabun-rst-ulint"].path
    working = create_owned_worktree(clone, tmp_path / "working")
    (working / ".gitleaks.toml").write_text("[extend]\nuseDefault = true\n")
    git(working, "add", ".gitleaks.toml")
    git(working, "commit", "-m", "base rules")
    git(working, "push", "origin", "HEAD:refs/heads/main")
    git(working, "fetch", "origin", "main")
    (working / "app.txt").write_text("candidate\n")
    git(working, "add", "app.txt")
    git(working, "commit", "-m", "candidate")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    scanner = bin_dir / "gitleaks"
    scanner.write_text(
        f"#!{sys.executable}\n"
        "import os, subprocess, sys\n"
        "if os.environ.get('SCAN_THEN_COMMIT'):\n"
        "    subprocess.run(['git', 'commit', '--allow-empty', '-qm', 'after scan'], check=True)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    scanner.chmod(0o755)
    return working, {"PATH": f"{bin_dir}:{os.environ['PATH']}"}


# The scanner approves everything, so only scan_before_push's own checks can stop these.
@pytest.mark.parametrize("case", ["ignore-file", "missing-config"])
def test_pre_push_scan_does_not_approve_unsafe_input(workspace: Workspace, tmp_path: Path, case: str) -> None:
    working, env = prepare_scan(workspace, tmp_path)
    if case == "ignore-file":
        (working / ".gitleaksignore").write_text("ignored-fingerprint\n")
    else:
        # Keep the trusted remote on the commit before the config was added.
        git(working, "update-ref", "refs/remotes/origin/main", "origin/main~1")
        git(workspace.projects["wabun-rst-ulint"].origin, "update-ref", "refs/heads/main", "main~1")
    result = scan_commit(workspace, working, env)
    assert result.returncode != 0
    assert result.stdout.strip() == ""


def secret_like_token() -> str:
    # The shape Gitleaks' default github-pat rule matches; built at run time so the repository holds no literal.
    rng = random.Random(687)
    return "ghp_" + "".join(rng.choice(string.ascii_letters + string.digits) for _ in range(36))


def prepare_merge(workspace: Workspace, tmp_path: Path, *, resolution: str) -> Path:
    """Merge a conflicting origin/main into an unpushed commit, resolving the conflict with the given content."""
    clone = workspace.projects["wabun-rst-ulint"].path
    working = create_owned_worktree(clone, tmp_path / "working")
    (working / ".gitleaks.toml").write_text("[extend]\nuseDefault = true\n")
    (working / "app.txt").write_text('line = "base"\n')
    git(working, "add", ".gitleaks.toml", "app.txt")
    git(working, "commit", "-m", "base rules")
    git(working, "push", "origin", "HEAD:refs/heads/main")
    fork = git(working, "rev-parse", "HEAD")
    (working / "app.txt").write_text('line = "main"\n')
    git(working, "commit", "-am", "main side")
    git(working, "push", "origin", "HEAD:refs/heads/main")
    git(working, "checkout", "--detach", fork)
    (working / "app.txt").write_text('line = "feature"\n')
    git(working, "commit", "-am", "feature side")
    git(working, "fetch", "origin", "main")
    merge = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "merge", "--no-edit", "origin/main"],
        cwd=working,
        capture_output=True,
        text=True,
        check=False,
    )
    assert merge.returncode != 0, "the fixture must produce a conflict to resolve"
    (working / "app.txt").write_text(resolution)
    git(working, "add", "app.txt")
    git(working, "commit", "--no-edit")
    assert len(git(working, "rev-list", "--parents", "-n", "1", "HEAD").split()) == 3
    return working


def real_gitleaks_env(diff_merges: str | None) -> dict[str, str]:
    if shutil.which("gitleaks") is None:
        pytest.fail("the Dev Container installs the approved Gitleaks pin; this test needs it on PATH")
    if diff_merges is None:
        return {}
    # The user's git configuration decides what `git log -m` prints for a merge commit.
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "log.diffMerges", "GIT_CONFIG_VALUE_0": diff_merges}


def test_pre_push_scan_detects_secret_introduced_by_merge(workspace: Workspace, tmp_path: Path) -> None:
    working = prepare_merge(workspace, tmp_path, resolution=f'line = "{secret_like_token()}"\n')
    # With log.diffMerges=off, `git log -m` prints no diff for the merge commit.
    result = scan_commit(workspace, working, real_gitleaks_env("off"))
    assert result.returncode != 0
    assert result.stdout.strip() == ""


def prepare_secret(
    workspace: Workspace,
    tmp_path: Path,
    token: str,
    *,
    line: str | None = None,
    attributes: str | None = None,
    branch_rules: str | None = None,
) -> Path:
    """Put the base rules on origin/main and add an unpushed commit with the token in secret.txt."""
    clone = workspace.projects["wabun-rst-ulint"].path
    working = create_owned_worktree(clone, tmp_path / "working")
    (working / ".gitleaks.toml").write_text("[extend]\nuseDefault = true\n")
    git(working, "add", ".gitleaks.toml")
    git(working, "commit", "-m", "base rules")
    git(working, "push", "origin", "HEAD:refs/heads/main")
    git(working, "fetch", "origin", "main")
    (working / "secret.txt").write_text(line if line is not None else f'token = "{token}"\n')
    git(working, "add", "secret.txt")
    if attributes is not None:
        (working / ".gitattributes").write_text(attributes)
        git(working, "add", ".gitattributes")
    if branch_rules is not None:
        (working / ".gitleaks.toml").write_text(branch_rules)
        git(working, "add", ".gitleaks.toml")
    git(working, "commit", "-m", "add secret")
    return working


def test_pre_push_scan_detects_secret_despite_weakening(workspace: Workspace, tmp_path: Path) -> None:
    token = secret_like_token()
    # Each of these alone hides the secret from Gitleaks unless scan_before_push neutralizes it: the branch's
    # own rules, an inline allow, a diff driver that marks the file binary and converts it, and colored diffs.
    working = prepare_secret(
        workspace,
        tmp_path,
        token,
        line=f'token = "{token}"  # gitleaks:allow\n',
        attributes="secret.txt diff=hide\n",
        branch_rules='title = "weakened"\n',
    )
    git(working, "config", "diff.hide.binary", "true")
    git(working, "config", "diff.hide.textconv", "sh -c 'echo hidden'")
    git(working, "config", "color.diff", "always")
    # A later commit removes the secret, but pushing the branch still publishes the commit that added it,
    # so every unpushed commit from the base must be scanned, not only the latest one.
    git(working, "rm", "-q", "secret.txt")
    git(working, "commit", "-m", "remove secret")
    result = scan_commit(workspace, working, real_gitleaks_env(None))
    assert result.returncode != 0
    assert result.stdout.strip() == ""


# Gitleaks reports no leaks, exit 0, when the git log it runs writes anything to stderr.
def test_pre_push_scan_stops_when_git_log_writes_to_stderr(workspace: Workspace, tmp_path: Path) -> None:
    working = prepare_secret(workspace, tmp_path, secret_like_token())
    env = {**real_gitleaks_env(None), "GIT_TRACE": "1"}
    result = scan_commit(workspace, working, env)
    assert result.returncode != 0
    assert result.stdout.strip() == ""


# A local ref named origin/main once emptied the scan range, and a caller's IFS once broke the
# --log-opts Gitleaks splits on spaces; either way nothing was scanned and the scan passed.
@pytest.mark.parametrize("case", ["local-branch", "ifs-colon"])
def test_pre_push_scan_detects_secret_despite_caller_state(workspace: Workspace, tmp_path: Path, case: str) -> None:
    working = prepare_secret(workspace, tmp_path, secret_like_token())
    invocation = "scan_before_push wabun-rst-ulint"
    if case == "local-branch":
        git(working, "branch", "origin/main", "HEAD")
    else:
        invocation = f"IFS=:\n{invocation}"
    result = run(workspace, working, invocation, real_gitleaks_env(None))
    assert result.returncode != 0
    assert result.stdout.strip() == ""


# A base other than main decides both the range and the rules. main holds rules that detect nothing, and the
# dev-only commit holds a secret: scanning with main's rules, or over main's range, passes or fails for the
# wrong reason.
def test_pre_push_scan_uses_the_given_base(workspace: Workspace, tmp_path: Path) -> None:
    working = create_owned_worktree(workspace.projects["wabun-rst-ulint"].path, tmp_path / "working")
    (working / ".gitleaks.toml").write_text("[extend]\nuseDefault = true\n")
    git(working, "add", ".gitleaks.toml")
    git(working, "commit", "-m", "base rules")
    git(working, "push", "origin", "HEAD:refs/heads/main")
    fork = git(working, "rev-parse", "HEAD")

    (working / "dev.txt").write_text(f'token = "{secret_like_token()}"\n')
    git(working, "add", "dev.txt")
    git(working, "commit", "-m", "dev side")
    git(working, "push", "origin", "HEAD:refs/heads/dev")
    dev = git(working, "rev-parse", "HEAD")

    git(working, "checkout", "--detach", fork)
    (working / ".gitleaks.toml").write_text('title = "weakened"\n')
    git(working, "commit", "-am", "weaken main rules")
    git(working, "push", "origin", "HEAD:refs/heads/main")

    git(working, "checkout", "--detach", dev)
    (working / "app.txt").write_text("candidate\n")
    git(working, "add", "app.txt")
    git(working, "commit", "-m", "candidate")
    clean = scan_commit(workspace, working, real_gitleaks_env(None), branch="dev")
    assert clean.returncode == 0, clean.stderr
    assert clean.stdout.strip() == git(working, "rev-parse", "HEAD")

    (working / "secret.txt").write_text(f'token = "{secret_like_token()}"\n')
    git(working, "add", "secret.txt")
    git(working, "commit", "-m", "add secret")
    leaked = scan_commit(workspace, working, real_gitleaks_env(None), branch="dev")
    assert leaked.returncode != 0
    assert leaked.stdout.strip() == ""


def blog_scan_block() -> str:
    match = re.search(r"```bash\n(# blog の公開前の秘密検査.*?)\n```", BLOG_RULES.read_text(), re.DOTALL)
    assert match is not None
    return match.group(1)


# blog-site has no .gitleaks.toml, so its own function resolves the base and scans with the default rules
# through scan_commit_range. Each of these alone hides the secret unless the function neutralizes it.
def test_blog_pre_push_scan_uses_the_shared_range_scan(
    tmp_path: Path, tool_workspace: Callable[[Sequence[str]], Workspace]
) -> None:
    workspace = tool_workspace(("blog",))
    working = create_owned_worktree(workspace.projects["blog"].path, tmp_path / "working")
    invocation = f"{blog_scan_block()}\nscan_before_push_blog"
    clean = run(workspace, working, invocation, real_gitleaks_env(None))
    assert clean.returncode == 0, clean.stderr
    assert clean.stdout == git(working, "rev-parse", "HEAD") + "\n"
    token = secret_like_token()
    (working / ".gitattributes").write_text("secret.txt -diff\n")
    (working / "secret.txt").write_text(f'token = "{token}"\n')
    git(working, "add", ".gitattributes", "secret.txt")
    git(working, "commit", "-m", "secret")
    # The secret stays in the unpushed commit that added it; blog must pass its own base, not the latest commit.
    git(working, "rm", "-q", "secret.txt")
    git(working, "commit", "-m", "remove secret")
    git(working, "tag", "origin/main", "HEAD")
    weakened = tmp_path / "weakened.toml"
    weakened.write_text('title = "weakened"\n')
    env = {**real_gitleaks_env(None), "GITLEAKS_CONFIG": str(weakened), "GITLEAKS_CONFIG_TOML": weakened.read_text()}
    result = run(workspace, working, invocation, env)
    assert result.returncode != 0
    assert result.stdout.strip() == ""


def scanned_push(branch: str, verified_sha: str) -> str:
    invocation = (
        block("scanned push")
        .replace("<name>", "wabun-rst-ulint")
        .replace("<base-remote>", "origin")
        .replace("<base-branch>", "main")
        .replace("<branch>", branch)
    )
    return f"VERIFIED_SHA={shlex.quote(verified_sha)}\n{invocation}"


def pushed(workspace: Workspace, branch: str) -> str | None:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=workspace.projects["wabun-rst-ulint"].origin,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() or None


def test_scanned_push_ignores_head_moved_after_scan(workspace: Workspace, tmp_path: Path) -> None:
    working, env = prepare_scan(workspace, tmp_path)
    sha = git(working, "rev-parse", "HEAD")
    env["SCAN_THEN_COMMIT"] = "1"
    result = run(workspace, working, scanned_push("feature/scanned", sha), env)
    assert result.returncode == 0, result.stderr
    assert git(working, "rev-parse", "HEAD") != sha
    assert pushed(workspace, "feature/scanned") == sha


def test_scanned_push_does_not_push_without_a_scanned_commit(workspace: Workspace, tmp_path: Path) -> None:
    working = create_owned_worktree(workspace.projects["wabun-rst-ulint"].path, tmp_path / "working")
    # An empty refspec source would delete a branch pushed earlier, so it must stay where it was.
    before = git(working, "rev-parse", "HEAD")
    git(working, "push", "origin", f"{before}:refs/heads/feature/scanned")
    result = run(workspace, working, f"scan_before_push() {{ :; }}\n{scanned_push('feature/scanned', before)}")
    assert result.returncode != 0
    assert pushed(workspace, "feature/scanned") == before
