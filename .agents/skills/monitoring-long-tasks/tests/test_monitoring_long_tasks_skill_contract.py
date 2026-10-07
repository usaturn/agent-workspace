from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SKILL = REPO_ROOT / ".agents/skills/monitoring-long-tasks/SKILL.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_skill_remains_runtime_neutral_for_issue_237() -> None:
    content = read(SKILL)
    for runtime_term in ("Monitor", "run_in_background", "BashOutput", "AwaitShell"):
        assert runtime_term not in content
