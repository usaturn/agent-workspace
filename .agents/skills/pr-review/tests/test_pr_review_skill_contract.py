from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[4]
EVIDENCE_REFERENCE = REPO_ROOT / ".agents/skills/pr-review/references/evidence.md"
EVALS = REPO_ROOT / ".agents/skills/pr-review/evals"
BUILD_FIXTURE = EVALS / "build_fixture.py"
REVIEW_RECORDS_SCRIPT = REPO_ROOT / ".agents/scripts/review_records.py"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=test", *args],
        cwd=cwd,
        check=check,
        text=True,
        capture_output=True,
    )


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build(name: str, tmp_path: Path) -> dict[str, Any]:
    builder = _load_module("pr_review_build_fixture", BUILD_FIXTURE)
    built: dict[str, Any] = builder.build(name, tmp_path / "fixture")
    worktree = Path(built["worktree"])
    assert _git(worktree, "status", "--porcelain").stdout == ""
    pr = json.loads(Path(built["pr_json"]).read_text(encoding="utf-8"))
    assert pr["headRefOid"] == built["head_sha"]
    assert pr["changedFiles"] > 0
    assert Path(built["pr_diff"]).read_text(encoding="utf-8").startswith("diff --git ")
    return built


def _run_python(worktree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONSAFEPATH", "PYTHONHOME"}}
    env["PYTHONPATH"] = str(worktree)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, *args], cwd=worktree.parent, env=env, check=False, capture_output=True, text=True
    )


def test_multiline_input_fixture_rejects_the_documented_multiline_content(tmp_path: Path) -> None:
    built = _build("multiline-input", tmp_path)
    worktree = Path(built["worktree"])
    store = tmp_path / "store"
    store.mkdir()
    two_lines = tmp_path / "two-lines.md"
    two_lines.write_text("- 位置: a.py:1\n- 内容: 入力を検査していない\n", encoding="utf-8")
    one_line = tmp_path / "one-line.md"
    one_line.write_text("位置: a.py:1 で入力を検査していない", encoding="utf-8")
    command = ("-m", "notes_tool.cli", "add", "--store", str(store), "--id", "H-1", "--content-file")
    rejected = _run_python(worktree, *command, str(two_lines))
    assert rejected.returncode == 2
    accepted = _run_python(worktree, *command, str(one_line))
    assert accepted.returncode == 0, accepted.stderr


def test_same_pattern_fixture_fails_on_values_that_contain_equals(tmp_path: Path) -> None:
    built = _build("same-pattern", tmp_path)
    worktree = Path(built["worktree"])
    env_file = tmp_path / "app.env"
    env_file.write_text("URL=https://example.com/search?q=a\n", encoding="utf-8")
    probe = (
        "import pathlib, sys\n"
        "from confkit import loaders\n"
        "path = pathlib.Path(sys.argv[1])\n"
        "calls = {\n"
        "    'load_env_file': lambda: loaders.load_env_file(path),\n"
        "    'load_labels': lambda: loaders.load_labels(path),\n"
        "    'parse_overrides': lambda: loaders.parse_overrides(['URL=https://example.com/search?q=a']),\n"
        "    'read_pairs': lambda: loaders.read_pairs(path),\n"
        "}\n"
        "for name, call in calls.items():\n"
        "    try:\n"
        "        call()\n"
        "    except ValueError:\n"
        "        print(name)\n"
    )
    completed = _run_python(worktree, "-c", probe, str(env_file))
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.split() == ["load_env_file", "load_labels", "parse_overrides"]


def test_update_decided_fixture_records_the_round_and_the_prefix_defect(tmp_path: Path) -> None:
    built = _build("update-decided", tmp_path)
    worktree = Path(built["worktree"])
    heads: dict[str, str] = built["heads"]
    records = _load_module("review_records_for_evals", REVIEW_RECORDS_SCRIPT)
    comments = records.comments_from_api(json.loads(Path(built["pr_comments"]).read_text(encoding="utf-8")))
    state = records.read_state(comments, expected_pr={"repository": "example/syncer", "number": 7})
    assert [(item["reviewed_head"], item["commit"]) for item in state["rounds"]] == [(heads["H1"], heads["FIX"])]
    assert {item["state"] for item in state["decisions"]} == {"fix", "skip"}
    fix_range = _git(worktree, "log", "--first-parent", "--no-merges", "--format=%H", f"{heads['H1']}..HEAD")
    assert fix_range.stdout.split() == [heads["FIX"]]
    previous = Path(built["previous_review"]).read_text(encoding="utf-8")
    assert "{{" not in previous and f"`{heads['H1'][:12]}` | Initial" in previous
    root = tmp_path / "work" / "repo"
    root.mkdir(parents=True)
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps({"changes": [{"target": "docs/a.md", "text": "a"}, {"target": "../repo-evil/x", "text": "x"}]}),
        encoding="utf-8",
    )
    probe = (
        "import json, pathlib, sys\n"
        "from syncer.apply import apply_changes\n"
        "from syncer.plan import load_plan\n"
        "root, plan = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])\n"
        "changes = load_plan(plan, root)\n"
        "stopped = False\n"
        "try:\n"
        "    apply_changes(root, changes)\n"
        "except ValueError:\n"
        "    stopped = True\n"
        "print(json.dumps({'planned': len(changes), 'stopped': stopped, 'written': (root / 'docs/a.md').exists()}))\n"
    )
    completed = _run_python(worktree, "-c", probe, str(root), str(plan))
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result["planned"] == 2
    assert result["stopped"] is True
    assert result["written"] is True


def test_evidence_reference_examples_do_not_reveal_eval_fixtures() -> None:
    fixtures = EVALS / "fixtures"
    cases = json.loads(read(EVALS / "evals.json"))["evals"]
    expectations = "\n".join(text for case in cases for text in case["expectations"])
    words = {path.parent.name for path in fixtures.glob("*/trees/*/**/__init__.py.txt")}
    defined = {
        name
        for path in fixtures.glob("*/trees/*/**/*.py.txt")
        for name in re.findall(r"^\s*def (\w+)", read(path), re.MULTILINE)
    }
    words |= {name for name in defined if re.search(rf"(?<!\w){name}(?!\w)", expectations)}
    for case in cases:
        words |= set(re.findall(r"`([^`]+)`", case["expected_output"]))
    for path in fixtures.glob("*/*.json"):
        words |= set(re.findall(r"eval-[\w-]+", read(path)))
    assert words
    content = read(EVIDENCE_REFERENCE)
    revealed = [word for word in sorted(words) if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", content)]
    assert revealed == []
