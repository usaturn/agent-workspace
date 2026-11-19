"""Exercise implement_task.py: which agent check selects, and how allowed_files entries match paths."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "implement_task.py"

AGENTS = """
schema_version = 1

[agents.claude-opus]
runtime = "claude-code"
command = ["fake-claude"]
model = "claude-model"

[agents.codex]
runtime = "codex"
command = ["fake-codex"]
model = "codex-model"

[agents.pi-deepseek]
runtime = "pi"
command = ["fake-pi"]
model = "pi-model"
"""

IMPLEMENT_ROLE = """
[roles.implement]
writes = true
deadline_seconds = 60
result_shape = "json"
"""


def template(tmp_path: Path, assignment: str) -> Path:
    path = tmp_path / "agent-runner.toml"
    path.write_text(AGENTS + IMPLEMENT_ROLE + assignment, encoding="utf-8")
    return path


def check(template_path: Path, *args: str) -> tuple[int, Any]:
    """helper を実際に起動する。"""
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "check", "--template", str(template_path), *args],
        capture_output=True,
        text=True,
    )
    return result.returncode, json.loads(result.stdout) if result.stdout else result.stderr


def test_check_implement_replaces_primary(tmp_path: Path) -> None:
    path = template(
        tmp_path, '\n[workflows.issue.assignments.implement]\nagents = ["codex"]\nfallback = ["pi-deepseek"]\n'
    )

    code, payload = check(path, "--implement", "claude-opus")

    assert code == 0, payload
    assert payload["assignment"]["agents"] == ["claude-opus"]
    assert payload["self"] is False


# --- allowed_files の照合 ------------------------------------------------------------------------------------------

SPEC = importlib.util.spec_from_file_location("issue_implement_task", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
mod: Any = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)


def test_directory_entry_matches_by_path_segment() -> None:
    assert mod.allowed("tests/a.py", ["tests/"])
    assert not mod.allowed("tests_other/x", ["tests/"])
    assert mod.allowed("a.py", ["a.py"])
    assert not mod.allowed("a.pyc", ["a.py"])
