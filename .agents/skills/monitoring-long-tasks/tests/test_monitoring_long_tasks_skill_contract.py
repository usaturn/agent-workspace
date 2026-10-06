from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_SKILL = REPO_ROOT / ".agents/skills/monitoring-long-tasks/SKILL.md"
CLAUDE_SKILL = REPO_ROOT / ".claude/skills/monitoring-long-tasks/SKILL.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_runtime_skill_copies_are_byte_identical() -> None:
    assert AGENTS_SKILL.read_bytes() == CLAUDE_SKILL.read_bytes()


def test_controller_owns_the_wait_and_stall_polling() -> None:
    content = read(AGENTS_SKILL)
    assert "The controller owns this wait and stall polling" in content
    assert "keeps its turn until `report exists OR worker is not alive` resolves" in content
    assert "not permission to end the controller's turn while the worker is alive" in content


def test_completion_notification_has_a_narrow_scope() -> None:
    content = read(AGENTS_SKILL)
    assert "process-exit notification carrying an exit status" in content
    assert "not a report, artifact, or sub-agent result" in content


def test_skill_remains_runtime_neutral_for_issue_237() -> None:
    content = read(AGENTS_SKILL)
    # Contingency 2026-09-10: "Monitor" matches generic English already in
    # the skill ("Monitoring Long Tasks" title, "Monitor the log path" step 5)
    # as a substring, so the plan's raw substring check can never pass.
    # Neutralize those pre-existing generic uses; any new runtime facility
    # mention still fails. Contract meaning (no #237 runtime mapping) unchanged.
    neutralized = content.replace("Monitoring Long Tasks", "").replace("Monitor the log path", "the log path")
    for runtime_term in ("Monitor", "run_in_background", "BashOutput", "AwaitShell"):
        assert runtime_term not in neutralized


def test_review_deadline_exception_is_predeclared_and_narrow() -> None:
    content = read(AGENTS_SKILL)
    for required in (
        "## Predeclared PR review delegation deadlines",
        "read-only PR review delegation",
        "before dispatch",
        "target identity",
        "cancellation",
        "deadline",
        "does not apply to verification commands or implementation workers",
        "do not remove its worktree",
        "unconfirmed cancellation",
    ):
        assert required in content
