from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_LOOP = REPO_ROOT / ".agents/skills/pr-review-fix-loop/SKILL.md"
CLAUDE_LOOP = REPO_ROOT / ".claude/skills/pr-review-fix-loop/SKILL.md"
AGENTS_REVIEW = REPO_ROOT / ".agents/skills/pr-review/SKILL.md"
CLAUDE_REVIEW = REPO_ROOT / ".claude/skills/pr-review/SKILL.md"
AGENTS_PLAN = REPO_ROOT / ".agents/skills/review-fix-planning/SKILL.md"
CLAUDE_PLAN = REPO_ROOT / ".claude/skills/review-fix-planning/SKILL.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_loop_skills_are_explicit_only_and_describe_the_cli_and_private_worker_boundary() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP):
        content = read(path)
        frontmatter = content.split("---", 2)[1]
        assert "name: pr-review-fix-loop" in frontmatter
        assert "disable-model-invocation: true" in frontmatter
        assert "herdr-pr-review <PR> --loop" in content
        assert "--max-iterations" in content
        assert "--hold-action" in content
        assert "request-inspect" in content
        assert "implementation-complete" in content
        assert "Controller" in content or "controller" in content
        assert "commit" in content and "push" in content
        assert "rebase" in content
        assert "承認" in content or "approval" in content


def test_existing_standalone_review_and_planning_gates_remain_and_loop_branches_are_conditional() -> None:
    for review_path, plan_path in ((AGENTS_REVIEW, AGENTS_PLAN), (CLAUDE_REVIEW, CLAUDE_PLAN)):
        review = read(review_path)
        planning = read(plan_path)
        assert "LOOP_CONTEXT_V1=" in review
        assert "request-inspect" in review
        assert "LOOP_CONTEXT_V1=" in planning
        assert "request-inspect" in planning
        assert "review-complete" in review
        assert "implementation-complete" not in review
        assert "plan-complete" in planning
        assert "Stop for approval" in planning or "明示的に「進めて」" in planning
        assert (
            "do not start implementing until the user explicitly says to proceed" in planning
            or "ユーザが明示的に「進めて」と言うまで実装に入らない" in planning
        )


def test_loop_worker_protocol_uses_real_cli_arguments_and_versioned_raw_findings_shape() -> None:
    for path in (AGENTS_LOOP, CLAUDE_LOOP):
        content = read(path)
        assert "python -m tools.herdr_pr_review.loop_worker request-inspect" in content
        assert '--request "$REQUEST"' in content
        assert '--main-root "$MAIN_ROOT"' in content
        assert '"schema_version":1' in content
        assert '"findings"' in content
        assert '"id"' in content
        assert '"content"' in content
