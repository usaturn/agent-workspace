"""base_info.py: 指定した base の SHA から作った worktree に main にしか無い commit が入らないこと。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "base_info.py"


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False)


def make_diverged_origin(tmp_path: Path) -> tuple[Path, str, str]:
    """origin に main と dev（main と分岐）を作り、clone を返す。

    戻り値は (clone, main にしか無い commit, dev の tip)。
    """
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(origin), str(seed)], check=True)
    git(seed, "config", "user.email", "t@example.com")
    git(seed, "config", "user.name", "t")
    git(seed, "commit", "-q", "--allow-empty", "-m", "root")
    git(seed, "push", "-q", "origin", "HEAD:main")
    git(seed, "checkout", "-q", "-b", "dev")
    git(seed, "commit", "-q", "--allow-empty", "-m", "dev only")
    dev_tip = git(seed, "rev-parse", "HEAD")
    git(seed, "push", "-q", "origin", "dev")
    git(seed, "checkout", "-q", "main")
    git(seed, "commit", "-q", "--allow-empty", "-m", "main only")
    main_only = git(seed, "rev-parse", "HEAD")
    git(seed, "push", "-q", "origin", "main")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    git(clone, "fetch", "-q", "origin", "--prune")
    return clone, main_only, dev_tip


def test_worktree_from_diverged_base_excludes_main_only_commit(tmp_path: Path) -> None:
    clone, main_only, dev_tip = make_diverged_origin(tmp_path)
    info = tmp_path / "session" / "base.pending.json"
    info.parent.mkdir()
    resolved = run(
        "resolve",
        "--checkout",
        str(clone),
        "--branch",
        "dev",
        "--source",
        "option",
        "--issue",
        "7",
        "--output",
        str(info),
    )
    assert resolved.returncode == 0, resolved.stderr
    assert json.loads(info.read_text(encoding="utf-8"))["sha"] == dev_tip

    path = tmp_path / "wt"
    created = run(
        "worktree",
        "--base-info",
        str(info),
        "--checkout",
        str(clone),
        "--path",
        str(path),
        "--branch",
        "feat/issue-7-x",
    )
    assert created.returncode == 0, created.stderr

    assert git(path, "rev-parse", "HEAD") == dev_tip
    contains = subprocess.run(["git", "-C", str(path), "merge-base", "--is-ancestor", main_only, "HEAD"], check=False)
    assert contains.returncode == 1
    assert git(clone, "config", "--get", "branch.feat/issue-7-x.issueToPrBaseStart") == dev_tip
