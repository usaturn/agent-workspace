"""Exercise the implement_task.py configuration checks against temporary agent-runner TOML files."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "implement_task.py"
REAL_TEMPLATE = Path(__file__).resolve().parents[4] / ".devcontainer" / "agent-runner.toml"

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


def template(tmp_path: Path, assignment: str, *, role: str = IMPLEMENT_ROLE) -> Path:
    path = tmp_path / "agent-runner.toml"
    path.write_text(AGENTS + role + assignment, encoding="utf-8")
    return path


def check(tmp_path: Path, template_path: Path, *args: str, personal: Path | None = None) -> tuple[int, Any]:
    """helper を実際に起動する。個人設定は一時パスに向け、利用者の設定を読まない。"""
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "check", "--template", str(template_path), *args],
        capture_output=True,
        text=True,
        env={**os.environ, "AGENT_RUNNER_CONFIG": str(personal or tmp_path / "no-personal.toml")},
    )
    return result.returncode, json.loads(result.stdout) if result.stdout else result.stderr


SELF = '\n[workflows.issue.assignments.implement]\nagents = ["self"]\n'


def test_check_accepts_template_default_self(tmp_path: Path) -> None:
    code, payload = check(tmp_path, template(tmp_path, SELF))

    assert code == 0, payload
    assert payload["status"] == "ok"
    assert payload["assignment"] == {"agents": ["self"], "fallback": []}
    assert payload["self"] is True


def test_check_implement_replaces_primary_and_keeps_fallback(tmp_path: Path) -> None:
    path = template(
        tmp_path, '\n[workflows.issue.assignments.implement]\nagents = ["codex"]\nfallback = ["pi-deepseek"]\n'
    )

    code, payload = check(tmp_path, path, "--implement", "claude-opus")
    assert code == 0, payload
    assert payload["assignment"] == {"agents": ["claude-opus"], "fallback": ["pi-deepseek"]}
    assert payload["self"] is False

    code, payload = check(tmp_path, path, "--implement", "self")
    assert code == 0, payload
    assert payload["assignment"]["agents"] == ["self"]
    assert payload["self"] is True


def test_check_personal_config_overrides_template(tmp_path: Path) -> None:
    personal = tmp_path / "personal.toml"
    personal.write_text('[workflows.issue.assignments.implement]\nagents = ["codex"]\n', encoding="utf-8")

    code, payload = check(tmp_path, template(tmp_path, SELF), personal=personal)

    assert code == 0, payload
    assert payload["assignment"]["agents"] == ["codex"]
    assert payload["self"] is False


@pytest.mark.parametrize(
    ("assignment", "role", "personal", "args"),
    [
        pytest.param(SELF, IMPLEMENT_ROLE, None, ["--implement", "nobody"], id="unknown-agent"),
        pytest.param(
            SELF,
            IMPLEMENT_ROLE,
            '[workflows.issue.assignments.implement]\nagents = ["codex", "claude-opus"]\n',
            [],
            id="two-primaries",
        ),
        pytest.param(SELF, IMPLEMENT_ROLE, "[roles.implement]\nwrites = false\n", [], id="writes-false"),
        pytest.param(SELF, IMPLEMENT_ROLE, '[roles.implement]\nresult_shape = "text"\n', [], id="text-result"),
        pytest.param(
            '\n[workflows.fix.assignments.implement]\nagents = ["codex"]\n', IMPLEMENT_ROLE, None, [], id="no-issue"
        ),
        pytest.param(SELF, "", None, [], id="no-implement-role"),
    ],
)
def test_check_rejects_invalid_assignment(
    tmp_path: Path, assignment: str, role: str, personal: str | None, args: list[str]
) -> None:
    personal_path = None
    if personal is not None:
        personal_path = tmp_path / "personal.toml"
        personal_path.write_text(personal, encoding="utf-8")

    code, payload = check(tmp_path, template(tmp_path, assignment, role=role), *args, personal=personal_path)

    assert code == 2
    assert payload["status"] == "error"
    assert payload["reason"]


def test_check_reads_the_real_template(tmp_path: Path) -> None:
    code, payload = check(tmp_path, REAL_TEMPLATE)

    assert code == 0, payload
    assert payload["self"] is True
