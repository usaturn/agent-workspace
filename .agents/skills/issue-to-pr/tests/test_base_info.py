"""base_info.py: worktree の起点と前回の run の base との照合を確かめる。"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "base_info.py"
ISSUE_FORMAT = ROOT / ".agents" / "scripts" / "issue_format.py"

SPEC = importlib.util.spec_from_file_location("issue_format_base_info_test", ISSUE_FORMAT)
assert SPEC is not None and SPEC.loader is not None
fmt: Any = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = fmt
SPEC.loader.exec_module(fmt)

FAKE_GH = r"""#!/usr/bin/env python3
import json
import os
import pathlib
import sys

config = json.loads(pathlib.Path(os.environ["FAKE_GH_CONFIG"]).read_text(encoding="utf-8"))
args = sys.argv[1:]
if args[:2] == ["pr", "list"]:
    if "--head" in args:
        branch = args[args.index("--head") + 1]
        prs = config.get("prs", {}).get(branch, [])
    else:
        prs = config.get("open_prs", [])
    sys.stdout.write(json.dumps(prs, ensure_ascii=False))
    raise SystemExit(0)
endpoint = next((arg for arg in args if arg.startswith("repos/")), "")
if endpoint.endswith("/comments"):
    sys.stdout.write(json.dumps(config.get("comment_pages", []), ensure_ascii=False))
    raise SystemExit(0)
if endpoint.startswith("repos/"):
    sys.stdout.write(json.dumps(config["issue"], ensure_ascii=False))
    raise SystemExit(0)
sys.stderr.write("unexpected fake gh invocation\n")
raise SystemExit(2)
"""


def stopped_record(repository: str, number: int) -> Any:
    return fmt.RunRecord(
        issue=fmt.IssueRef(repository=repository, number=number),
        skill="issue-to-pr",
        session="session-1",
        runtime="test-runtime",
        model="test-model",
        started_at=datetime(2026, 1, 2, 3, 0, tzinfo=timezone.utc),
        ended_at=datetime(2026, 1, 2, 3, 10, tzinfo=timezone.utc),
        outcome="stopped",
        active_minutes=10.0,
        user_wait_minutes=0.0,
        tasks=(),
        actual_size="XS",
        stops=(fmt.Stop(reason="利用者の返答待ち", kind="expected"),),
        resumes=0,
        review_cycles=None,
        pr=None,
    )


def stopped_comment(repository: str, number: int, comment_url: str) -> dict[str, str]:
    return {
        "author_association": "OWNER",
        "body": fmt.render_block(stopped_record(repository, number)),
        "html_url": comment_url,
    }


def fake_gh_env(tmp_path: Path, issue_url: str, comments: list[dict[str, str]]) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_gh = bin_dir / "gh"
    fake_gh.write_text(FAKE_GH, encoding="utf-8")
    fake_gh.chmod(fake_gh.stat().st_mode | stat.S_IXUSR)
    config = tmp_path / "gh.json"
    config.write_text(
        json.dumps(
            {
                "issue": {
                    "html_url": issue_url,
                    "number": int(issue_url.rsplit("/", 1)[-1]),
                    "state": "open",
                    "body": "",
                },
                "comment_pages": [comments],
                "prs": {},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_CONFIG": str(config)}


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


def test_adopt_refuses_base_that_differs_from_previous_stopped_run(tmp_path: Path) -> None:
    repository = "usaturn/agent-workspace"
    issue_url = f"https://github.com/{repository}/issues/7"
    comment_url = f"{issue_url}#issuecomment-1"
    state_root = tmp_path / "agents"
    previous = state_root / "issue-7-run-record.prev"
    attempt = previous / "record" / "attempt-1"
    attempt.mkdir(parents=True)
    (attempt / "result.json").write_text(
        json.dumps(
            {
                "status": "posted",
                "outcome": "stopped",
                "url": comment_url,
                "error": None,
                "paths": {
                    "record": str(attempt / "record.json"),
                    "comment": str(attempt / "comment.md"),
                    "result": str(attempt / "result.json"),
                },
            }
        ),
        encoding="utf-8",
    )
    sha = "1" * 40

    def info(branch: str) -> str:
        return json.dumps(
            {
                "schema_version": 1,
                "remote": "origin",
                "branch": branch,
                "ref": f"refs/heads/{branch}",
                "sha": sha,
                "source": "option",
                "resolved_at": 1,
            }
        )

    (previous / "base.json").write_text(info("main"), encoding="utf-8")
    current = state_root / "issue-7-run-record.now"
    current.mkdir()
    (current / "base.pending.json").write_text(info("dev"), encoding="utf-8")
    env = fake_gh_env(tmp_path, issue_url, [stopped_comment(repository, 7, comment_url)])

    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "adopt",
            "--session",
            str(current),
            "--repo",
            repository,
            "--issue",
            "7",
            "--checkout",
            str(tmp_path),
            "--state-root",
            str(state_root),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 1, completed.stderr
    assert json.loads(completed.stdout)["state"] == "mismatch"
    assert not (current / "base.json").exists()
    assert (current / "base.pending.json").exists()


def test_adopt_refuses_when_session_missing_and_issue_branch_remains(tmp_path: Path) -> None:
    clone, _, _ = make_diverged_origin(tmp_path)
    branch = "feat/issue-7-existing"
    git(clone, "branch", branch, "origin/main")
    repository = "usaturn/agent-workspace"
    issue_url = f"https://github.com/{repository}/issues/7"
    env = fake_gh_env(tmp_path, issue_url, [stopped_comment(repository, 7, f"{issue_url}#issuecomment-1")])
    state_root = tmp_path / "agents"
    current = state_root / "issue-7-run-record.now"
    current.mkdir(parents=True)
    pending = current / "base.pending.json"
    resolved = run(
        "resolve",
        "--checkout",
        str(clone),
        "--branch",
        "main",
        "--source",
        "default",
        "--issue",
        "7",
        "--output",
        str(pending),
    )
    assert resolved.returncode == 0, resolved.stderr

    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "adopt",
            "--session",
            str(current),
            "--repo",
            repository,
            "--issue",
            "7",
            "--checkout",
            str(clone),
            "--state-root",
            str(state_root),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 1, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["state"] == "unknown"
    assert branch in payload["evidence"]["checked_resources"]["local_branches"]
    assert not (current / "base.json").exists()
    assert pending.exists()


def test_worktree_attempt_record_refuses_reuse_when_binding_points_to_other_base(tmp_path: Path) -> None:
    clone, _main_only, _dev_tip = make_diverged_origin(tmp_path)
    session = tmp_path / "session"
    session.mkdir()
    base_info = session / "base.json"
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
        str(base_info),
    )
    assert resolved.returncode == 0, resolved.stderr
    path = tmp_path / "wt"
    record = session / "worktree-attempt.json"
    args = (
        "worktree",
        "--base-info",
        str(base_info),
        "--checkout",
        str(clone),
        "--path",
        str(path),
        "--branch",
        "feat/x",
        "--attempt-record",
        str(record),
    )
    first = run(*args)
    assert first.returncode == 0, first.stderr
    # 結び付けを別の base に書き換え、同じ引数でやり直す。
    git(clone, "config", "branch.feat/x.issueToPrBaseRef", "refs/heads/main")

    second = run(*args)

    assert second.returncode == 2
    assert json.loads(second.stdout)["state"] == "error"
    assert git(clone, "config", "--get", "branch.feat/x.issueToPrBaseRef") == "refs/heads/main"
