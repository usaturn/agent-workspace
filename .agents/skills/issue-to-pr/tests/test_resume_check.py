"""Exercise resume_check.py: a stopped run must not inherit a worktree that has commits."""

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

from tools.test_support.repos import WORKSPACE_REPO, create_workspace

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "resume_check.py"
ISSUE_FORMAT = ROOT / ".agents" / "scripts" / "issue_format.py"

SPEC = importlib.util.spec_from_file_location("issue_format_resume_check_test", ISSUE_FORMAT)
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
    branch = args[args.index("--head") + 1]
    sys.stdout.write(json.dumps(config.get("prs", {}).get(branch, []), ensure_ascii=False))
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


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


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


def snapshot(paths: list[Path]) -> tuple[dict[str, str], dict[str, str]]:
    return (
        {str(path): git(path, "rev-parse", "HEAD") for path in paths},
        {str(path): git(path, "status", "--porcelain") for path in paths},
    )


def test_stopped_record_does_not_inherit_worktree_with_commits(tmp_path: Path) -> None:
    workspace = create_workspace(tmp_path / "fixture", projects=())
    root = workspace.root
    worktrees = root / ".claude" / "worktrees"
    worktrees.mkdir(parents=True)
    clean = worktrees / "issue-944-a"
    ahead = worktrees / "issue-944-b"
    git(root, "worktree", "add", "-b", "feat/issue-944-a", str(clean), "origin/main")
    git(root, "worktree", "add", "-b", "feat/issue-944-b", str(ahead), "origin/main")
    (ahead / "note.txt").write_text("work in progress\n", encoding="utf-8")
    git(ahead, "add", "note.txt")
    git(ahead, "commit", "-qm", "work in progress")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_gh = bin_dir / "gh"
    fake_gh.write_text(FAKE_GH, encoding="utf-8")
    fake_gh.chmod(fake_gh.stat().st_mode | stat.S_IXUSR)
    issue_url = f"https://github.com/{WORKSPACE_REPO}/issues/944"
    config = tmp_path / "gh.json"
    config.write_text(
        json.dumps(
            {
                "issue": {"html_url": issue_url, "number": 944, "state": "open", "body": ""},
                "comment_pages": [
                    [
                        {
                            "author_association": "OWNER",
                            "body": fmt.render_block(stopped_record(WORKSPACE_REPO, 944)),
                            "html_url": f"{issue_url}#issuecomment-1",
                        }
                    ]
                ],
                "prs": {},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_GH_CONFIG": str(config),
    }

    heads_before, statuses_before = snapshot([clean, ahead])
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "check",
            "--repo",
            WORKSPACE_REPO,
            "--issue",
            "944",
            "--checkout",
            str(root),
            "--worktrees-root",
            str(worktrees),
            "--base",
            "main",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    heads_after, statuses_after = snapshot([clean, ahead])

    assert completed.returncode == 0, completed.stderr
    out = json.loads(completed.stdout)
    assert out["decision"] == "stop"
    assert out["selected"] is None
    assert out["record"]["state"] == "stopped"
    by_name = {
        Path(resource["name"]).name: resource for resource in out["resources"] if resource["kind"] == "worktree"
    }
    assert "ahead" in by_name["issue-944-b"]["problems"]
    assert by_name["issue-944-a"]["problems"] == []
    assert heads_after == heads_before and statuses_after == statuses_before


def test_previous_ledgers_exclude_sessions_of_other_repository(tmp_path: Path) -> None:
    workspace = create_workspace(tmp_path / "fixture", projects=())
    root = workspace.root
    worktrees = root / ".claude" / "worktrees"
    worktrees.mkdir(parents=True)
    state_root = tmp_path / "agents"
    other = state_root / "issue-944-run-record.other"
    resumed = state_root / "issue-944-run-record.resumed"
    other.mkdir(parents=True)
    resumed.mkdir()
    other_ledger = other / "budget.jsonl"
    resumed_ledger = resumed / "budget.jsonl"
    other_ledger.write_text("", encoding="utf-8")
    resumed_ledger.write_text("", encoding="utf-8")
    (other / "target.json").write_text(json.dumps({"repository": "usaturn/maatlog", "number": 944}), encoding="utf-8")
    (resumed / "request.json").write_text(
        json.dumps(
            {
                "target": str(resumed / "target.json"),
                "repository": WORKSPACE_REPO,
                "number": 944,
                "ledger": str(resumed_ledger),
                "runtime": "test-runtime",
                "model": "test-model",
                "session": "session-1",
                "outcome": "stopped",
                "tasks": [],
                "stops": [],
                "resumes": 0,
                "review_cycles": None,
                "pr": None,
            }
        ),
        encoding="utf-8",
    )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_gh = bin_dir / "gh"
    fake_gh.write_text(FAKE_GH, encoding="utf-8")
    fake_gh.chmod(fake_gh.stat().st_mode | stat.S_IXUSR)
    issue_url = f"https://github.com/{WORKSPACE_REPO}/issues/944"
    config = tmp_path / "gh.json"
    config.write_text(
        json.dumps(
            {
                "issue": {"html_url": issue_url, "number": 944, "state": "open", "body": ""},
                "comment_pages": [
                    [
                        {
                            "author_association": "OWNER",
                            "body": fmt.render_block(stopped_record(WORKSPACE_REPO, 944)),
                            "html_url": f"{issue_url}#issuecomment-1",
                        }
                    ]
                ],
                "prs": {},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_GH_CONFIG": str(config),
    }

    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "check",
            "--repo",
            WORKSPACE_REPO,
            "--issue",
            "944",
            "--checkout",
            str(root),
            "--worktrees-root",
            str(worktrees),
            "--base",
            "main",
            "--state-root",
            str(state_root),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    out = json.loads(completed.stdout)
    assert str(resumed_ledger.resolve()) in out["previous_ledgers"]
    assert str(other_ledger.resolve()) not in out["previous_ledgers"]
