"""Issue #1199: studio worktree の外や state が欠けた状態では、run が ResoLoop を起動しない。"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

from tools.test_support.repos import create_workspace

SCRIPT = Path(__file__).resolve().parents[1] / "studio_worktree.py"
CLEANUP_SCRIPT = Path(__file__).resolve().parents[3] / ".devcontainer" / "cleanup-workspace.bash"
SPEC = importlib.util.spec_from_file_location("studio_worktree", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
studio_worktree = importlib.util.module_from_spec(SPEC)
sys.modules["studio_worktree"] = studio_worktree
SPEC.loader.exec_module(studio_worktree)

FAKE_RESOLOOP = """#!/bin/sh
# 起動されたことを残し、渡された --state のパスに state を書く
printf '%s\\n' "$*" >> "$FAKE_RESOLOOP_LOG"
if [ "$1" = "diff" ] && [ "$FAKE_DIFF_WRITES" != "1" ]; then exit 0; fi
state=""
prev=""
for arg in "$@"; do
    if [ "$prev" = "--state" ]; then state="$arg"; fi
    prev="$arg"
done
[ -n "$state" ] || exit 9
mkdir -p "$(dirname "$state")"
printf '{"ownershipKey": "world-main", "slots": {}}\\n' > "$state"
"""


def _helper(registry: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--registry", str(registry), *args],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


def _fake_resoloop(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    fake = tmp_path / "fake-resoloop"
    fake.write_text(FAKE_RESOLOOP, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "fake-resoloop.log"
    env = {**os.environ, "FAKE_RESOLOOP_LOG": str(log)}
    return fake, log, env


def _write_declaration(worktree: Path) -> Path:
    declaration = worktree / "world" / "main.apply.json"
    declaration.parent.mkdir(parents=True, exist_ok=True)
    declaration.write_text(
        json.dumps({"schemaVersion": "1", "ownership": {"key": "world-main"}, "slot": {"key": "root"}}),
        encoding="utf-8",
    )
    return declaration


def _launches(log: Path) -> int:
    return len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0


def test_run_stops_before_resoloop_when_recorded_state_is_missing(tmp_path: Path) -> None:
    ws = create_workspace(tmp_path / "ws", projects=("world",))
    fake, log, env = _fake_resoloop(tmp_path)

    created = _helper(ws.registry, "create", "world", "--branch", "studio/first", env=env)
    assert created.returncode == 0, created.stderr
    studio = Path(json.loads(created.stdout)["worktree"])
    declaration = _write_declaration(studio)
    common = ["--path", str(studio), "--apply-file", str(declaration)]

    assert _helper(ws.registry, "bind-state", "--initial", *common, env=env).returncode == 0
    first = _helper(ws.registry, "run", "--mode", "apply", *common, "--resoloop", str(fake), env=env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert _launches(log) == 1
    assert _helper(ws.registry, "check", *common, env=env).returncode == 0

    (studio / ".resoloop" / "state" / "world-main.json").unlink()
    second = _helper(ws.registry, "run", "--mode", "apply", *common, "--resoloop", str(fake), env=env)

    assert second.returncode == 1
    assert _launches(log) == 1


def test_run_rejects_case_variant_state_option(tmp_path: Path) -> None:
    ws = create_workspace(tmp_path / "ws", projects=("world",))
    fake, log, env = _fake_resoloop(tmp_path)
    created = _helper(ws.registry, "create", "world", "--branch", "studio/first", env=env)
    assert created.returncode == 0, created.stdout + created.stderr
    studio = Path(json.loads(created.stdout)["worktree"])
    declaration = _write_declaration(studio)
    common = ["--path", str(studio), "--apply-file", str(declaration)]
    run = ["run", "--mode", "apply", *common, "--resoloop", str(fake)]

    assert _helper(ws.registry, "bind-state", "--initial", *common, env=env).returncode == 0
    first = _helper(ws.registry, *run, env=env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert _launches(log) == 1

    second = _helper(ws.registry, *run, "--", "--State", str(tmp_path / "alt.json"), env=env)
    assert second.returncode == 2, second.stdout + second.stderr
    assert _launches(log) == 1


def test_diff_that_changes_state_does_not_unlock_apply(tmp_path: Path) -> None:
    ws = create_workspace(tmp_path / "ws", projects=("world",))
    fake, log, env = _fake_resoloop(tmp_path)
    created = _helper(ws.registry, "create", "world", "--branch", "studio/first", env=env)
    assert created.returncode == 0, created.stdout + created.stderr
    studio = Path(json.loads(created.stdout)["worktree"])
    declaration = _write_declaration(studio)
    common = ["--path", str(studio), "--apply-file", str(declaration)]

    assert _helper(ws.registry, "bind-state", "--initial", *common, env=env).returncode == 0
    diff = _helper(
        ws.registry, "run", "--mode", "diff", *common, "--resoloop", str(fake), env={**env, "FAKE_DIFF_WRITES": "1"}
    )
    assert diff.returncode == 1, diff.stdout + diff.stderr
    assert _launches(log) == 1

    apply = _helper(ws.registry, "run", "--mode", "apply", *common, "--resoloop", str(fake), env=env)
    assert apply.returncode == 1, apply.stdout + apply.stderr
    assert _launches(log) == 1


def test_run_stops_before_resoloop_outside_a_studio_worktree(tmp_path: Path) -> None:
    ws = create_workspace(tmp_path / "ws", projects=("world",))
    fake, log, env = _fake_resoloop(tmp_path)
    clone = ws.projects["world"].path
    issue_worktree = ws.root / ".claude" / "worktrees" / "issue-1-docs"
    subprocess.run(
        ["git", "-C", str(clone), "worktree", "add", "-b", "fix/issue-1-docs", str(issue_worktree), "origin/main"],
        check=True,
        capture_output=True,
    )
    declaration = _write_declaration(issue_worktree)

    result = _helper(
        ws.registry,
        "run",
        "--mode",
        "apply",
        "--path",
        str(issue_worktree),
        "--apply-file",
        str(declaration),
        "--resoloop",
        str(fake),
        env=env,
    )

    assert result.returncode == 1
    assert _launches(log) == 0


def test_cleanup_keeps_studio_worktree_and_ignored_assets_even_when_unlocked(tmp_path: Path) -> None:
    ws = create_workspace(tmp_path / "ws", projects=("world",))
    clone = ws.projects["world"].path
    tmp_root = tmp_path / "tmp-root"
    debris = tmp_root / "review-fix-planning.abc123"
    debris.mkdir(parents=True)
    studio = studio_worktree.make_studio_worktree(
        clone, debris / "studio", "studio/first", repository="usaturn/world", project="world"
    )
    subprocess.run(["git", "-C", str(clone), "worktree", "unlock", str(studio)], check=True, capture_output=True)
    common_dir = Path(
        subprocess.run(
            ["git", "-C", str(studio), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    )
    with (common_dir / "info" / "exclude").open("a", encoding="utf-8") as exclude:
        exclude.write("/assets/\n")
    asset = studio / "assets" / "model.blend"
    asset.parent.mkdir()
    asset.write_bytes(b"model")
    status = subprocess.run(
        ["git", "-C", str(studio), "status", "--porcelain"], check=True, capture_output=True, text=True
    )
    assert status.stdout == ""

    env = {
        **os.environ,
        "AGENT_WORKSPACE_CLEANUP_TMP_ROOT": str(tmp_root),
        "AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS": "0",
        "AGENT_WORKSPACE_CLEANUP_YARN_CACHE_DIR": str(tmp_path / "no-yarn-cache"),
    }
    env.pop("AGENT_WORKSPACE_CLEANUP_DRY_RUN", None)
    subprocess.run(["bash", str(CLEANUP_SCRIPT)], check=False, capture_output=True, text=True, env=env)

    assert asset.read_bytes() == b"model"
    listed = subprocess.run(
        ["git", "-C", str(clone), "worktree", "list", "--porcelain"], check=True, capture_output=True, text=True
    )
    assert f"worktree {studio}" in listed.stdout
