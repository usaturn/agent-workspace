from __future__ import annotations

import json
import os
import random
import re
import shlex
import shutil
import string
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tools.test_support.repos import Workspace, create_owned_worktree, create_workspace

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
    log_opts = next(arg for arg in record["args"] if arg.startswith("--log-opts="))
    assert f"{base}..{sha}" in log_opts.removeprefix("--log-opts=").split()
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


def secret_like_token() -> str:
    # The shape Gitleaks' default github-pat rule matches; built at run time so the repository holds no literal.
    rng = random.Random(687)
    return "ghp_" + "".join(rng.choice(string.ascii_letters + string.digits) for _ in range(36))


def prepare_merge(workspace: Workspace, tmp_path: Path, *, resolution: str, added: str | None) -> Path:
    """Merge a conflicting origin/main into an unpushed commit, putting the given content in the merge commit."""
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
    if added is not None:
        (working / "merged.txt").write_text(added)
        git(working, "add", "merged.txt")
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


@pytest.mark.parametrize("diff_merges", [None, "off"])
@pytest.mark.parametrize("entry", ["conflict", "added"])
def test_pre_push_scan_detects_secret_introduced_by_merge(
    workspace: Workspace, tmp_path: Path, entry: str, diff_merges: str | None
) -> None:
    token = secret_like_token()
    if entry == "conflict":
        working = prepare_merge(workspace, tmp_path, resolution=f'line = "{token}"\n', added=None)
    else:
        working = prepare_merge(workspace, tmp_path, resolution='line = "resolved"\n', added=f'token = "{token}"\n')
    result = run(workspace, working, "scan_before_push wabun-rst-ulint", real_gitleaks_env(diff_merges))
    assert result.returncode != 0
    assert result.stdout.strip() == ""
    found = re.search(r"leaks found: (\d+)", result.stderr)
    assert found is not None and int(found.group(1)) >= 1, result.stderr
    assert token not in result.stderr


def test_pre_push_scan_accepts_merge_without_secret(workspace: Workspace, tmp_path: Path) -> None:
    working = prepare_merge(workspace, tmp_path, resolution='line = "resolved"\n', added=None)
    result = run(workspace, working, "scan_before_push wabun-rst-ulint", real_gitleaks_env(None))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == git(working, "rev-parse", "HEAD")


def prepare_secret(workspace: Workspace, tmp_path: Path, token: str, *, attributes: str | None = None) -> Path:
    """Put the base rules on origin/main and add an unpushed commit with the token in secret.txt."""
    clone = workspace.projects["wabun-rst-ulint"].path
    working = create_owned_worktree(clone, tmp_path / "working")
    (working / ".gitleaks.toml").write_text("[extend]\nuseDefault = true\n")
    git(working, "add", ".gitleaks.toml")
    git(working, "commit", "-m", "base rules")
    git(working, "push", "origin", "HEAD:refs/heads/main")
    git(working, "fetch", "origin", "main")
    (working / "secret.txt").write_text(f'token = "{token}"\n')
    git(working, "add", "secret.txt")
    if attributes is not None:
        (working / ".gitattributes").write_text(attributes)
        git(working, "add", ".gitattributes")
    git(working, "commit", "-m", "add secret")
    return working


# Each setting drops the added lines from `git log -p` (or makes them unparsable) in the working tree only.
@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize(
    "case",
    [
        "committed-attributes",
        "uncommitted-attributes",
        "info-attributes",
        "textconv",
        "big-file-threshold",
        "color-diff",
    ],
)
def test_pre_push_scan_detects_secret_despite_local_git_settings(
    workspace: Workspace, tmp_path: Path, case: str, shell: str
) -> None:
    token = secret_like_token()
    env = real_gitleaks_env(None)
    working = prepare_secret(
        workspace, tmp_path, token, attributes="secret.txt -diff\n" if case == "committed-attributes" else None
    )
    if case == "uncommitted-attributes":
        (working / ".gitattributes").write_text("secret.txt binary\n")
    elif case == "info-attributes":
        info_attributes = Path(git(working, "rev-parse", "--path-format=absolute", "--git-path", "info/attributes"))
        info_attributes.parent.mkdir(parents=True, exist_ok=True)
        info_attributes.write_text("secret.txt -diff\n")
    elif case == "textconv":
        (working / ".gitattributes").write_text("secret.txt diff=hide\n")
        git(working, "config", "diff.hide.textconv", "sh -c 'echo hidden'")
    elif case == "big-file-threshold":
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.bigFileThreshold", GIT_CONFIG_VALUE_0="1")
    else:
        git(working, "config", "color.diff", "always")
    result = run(workspace, working, "scan_before_push wabun-rst-ulint", env, shell=shell)
    assert result.returncode != 0
    assert result.stdout.strip() == ""
    found = re.search(r"leaks found: (\d+)", result.stderr)
    assert found is not None and int(found.group(1)) >= 1, result.stderr
    assert token not in result.stderr


# Gitleaks reports no leaks, exit 0, when the git log it runs writes anything to stderr.
@pytest.mark.parametrize("case", ["trace", "deprecated-config"])
def test_pre_push_scan_stops_when_git_log_writes_to_stderr(workspace: Workspace, tmp_path: Path, case: str) -> None:
    token = secret_like_token()
    env = real_gitleaks_env(None)
    working = prepare_secret(workspace, tmp_path, token)
    if case == "trace":
        env["GIT_TRACE"] = "1"
    else:
        git(working, "config", "core.fsyncObjectFiles", "true")
    result = run(workspace, working, "scan_before_push wabun-rst-ulint", env)
    assert result.returncode != 0
    assert result.stdout.strip() == ""
    assert token not in result.stderr


# A local ref named origin/main once emptied the scan range, and a caller's IFS once broke the
# --log-opts Gitleaks splits on spaces; either way nothing was scanned and the scan passed.
@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize("case", ["local-branch", "local-tag", "ifs-colon", "ifs-newline"])
def test_pre_push_scan_detects_secret_despite_caller_state(
    workspace: Workspace, tmp_path: Path, case: str, shell: str
) -> None:
    token = secret_like_token()
    working = prepare_secret(workspace, tmp_path, token)
    invocation = "scan_before_push wabun-rst-ulint"
    if case == "local-branch":
        git(working, "branch", "origin/main", "HEAD")
    elif case == "local-tag":
        git(working, "tag", "origin/main", "HEAD")
    else:
        ifs = "IFS=:" if case == "ifs-colon" else "IFS=$'\\n'"
        invocation = f"{ifs}\n{invocation}"
    result = run(workspace, working, invocation, real_gitleaks_env(None), shell=shell)
    assert result.returncode != 0
    assert result.stdout.strip() == ""
    found = re.search(r"leaks found: (\d+)", result.stderr)
    assert found is not None and int(found.group(1)) >= 1, result.stderr
    assert token not in result.stderr


def blog_scan_block() -> str:
    match = re.search(r"```bash\n(# blog の公開前の秘密検査.*?)\n```", BLOG_RULES.read_text(), re.DOTALL)
    assert match is not None
    return match.group(1)


# blog-site has no .gitleaks.toml, so its own function scans with the default rules through scan_commit_range.
@pytest.mark.parametrize("case", ["clean", "secret-behind-attributes", "secret-behind-local-tag"])
def test_blog_pre_push_scan_uses_the_shared_range_scan(tmp_path: Path, case: str) -> None:
    workspace = create_workspace(tmp_path / "repos", projects=("blog",))
    working = create_owned_worktree(workspace.projects["blog"].path, tmp_path / "working")
    token = secret_like_token()
    if case == "clean":
        (working / "app.txt").write_text('line = "no secret"\n')
        git(working, "add", "app.txt")
    elif case == "secret-behind-attributes":
        (working / ".gitattributes").write_text("secret.txt -diff\n")
        (working / "secret.txt").write_text(f'token = "{token}"\n')
        git(working, "add", ".gitattributes", "secret.txt")
    else:
        (working / "secret.txt").write_text(f'token = "{token}"\n')
        git(working, "add", "secret.txt")
    git(working, "commit", "-m", case)
    if case == "secret-behind-local-tag":
        # blog resolves its base on its own, so a tag named origin/main must not empty its scan range either.
        git(working, "tag", "origin/main", "HEAD")
    result = run(workspace, working, f"{blog_scan_block()}\nscan_before_push_blog", real_gitleaks_env(None))
    if case == "clean":
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == git(working, "rev-parse", "HEAD")
        return
    assert result.returncode != 0
    assert result.stdout.strip() == ""
    found = re.search(r"leaks found: (\d+)", result.stderr)
    assert found is not None and int(found.group(1)) >= 1, result.stderr
    assert token not in result.stderr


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
