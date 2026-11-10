"""停止未確認の試行を、新しい cleanup 入口が worktree・実ファイル・記録ごと残すことを確かめる。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

HELPER = Path(__file__).resolve().parents[1] / "scripts/cleanup_roles.py"
SPEC = importlib.util.spec_from_file_location("planning_cleanup_roles", HELPER)
assert SPEC is not None and SPEC.loader is not None
mod: Any = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def registered(repo: Path) -> set[Path]:
    output = git(repo, "worktree", "list", "--porcelain")
    return {Path(line.removeprefix("worktree ")) for line in output.splitlines() if line.startswith("worktree ")}


def test_cleanup_keeps_unstopped_worktree(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "fixture")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "commit", "-qm", "base", "--allow-empty")
    revision = git(repo, "rev-parse", "HEAD")
    run_dir = tmp_path / "output"
    run_dir.mkdir()
    request_id = "0123456789abcdef"
    work_dir = run_dir / request_id / "attempt-1" / "worktree"
    work_dir.parent.mkdir(parents=True)
    git(repo, "worktree", "add", "-q", "--detach", str(work_dir), revision)
    (work_dir / "kept.txt").write_text("keep\n", encoding="utf-8")
    roles = run_dir / "roles.json"
    roles.write_text(
        json.dumps(
            {
                "request": {
                    "repository": str(repo),
                    "source_head": revision,
                    "revision": revision,
                    "pr": {"repository": "usaturn/maatlog-poc", "number": 900},
                    "prompt": {"implement": "fixture: change nothing"},
                },
                "batch": {
                    "schema_version": 1,
                    "run_id": "fixture-run",
                    "state": "failed",
                    "assignments": {"implement": ["a"]},
                    "results": [
                        {
                            "request_id": request_id,
                            "role": "implement",
                            "requested_agent": "a",
                            "actual_agent": "a",
                            "state": "response_failed",
                            "attempts": [
                                {
                                    "agent_id": "a",
                                    "state": "response_failed",
                                    "elapsed_seconds": 1.0,
                                    "stop_confirmed": False,
                                    "work_dir": str(work_dir),
                                }
                            ],
                        }
                    ],
                    "outside_changes": [],
                    "elapsed_seconds": 1.0,
                    "artifact_dir": str(run_dir),
                },
                "self_prompts": {},
                "review_changes": None,
            }
        ),
        encoding="utf-8",
    )
    before = roles.read_bytes()

    code = mod.main(["--run-dir", str(run_dir)])

    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["removed_worktrees"] == []
    assert [item["path"] for item in payload["retained"]] == [str(work_dir.parent)]
    assert work_dir in registered(repo)
    assert (work_dir / "kept.txt").read_text(encoding="utf-8") == "keep\n"
    assert roles.read_bytes() == before
    assert run_dir.is_dir()
