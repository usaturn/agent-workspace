from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_SKILL = REPO_ROOT / ".agents/skills/review-fix-planning/SKILL.md"
CLAUDE_SKILL = REPO_ROOT / ".claude/skills/review-fix-planning/SKILL.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def assert_shared_landing_contract(content: str) -> None:
    """Landing recipe both runtimes must state, after an approved implementation."""
    lowered = content.lower()
    assert "commit" in lowered
    assert "push" in lowered
    assert "./scripts/ci/verify.sh full" in content
    assert "finishing-a-development-branch" in content


def assert_english_landing_contract(content: str) -> None:
    assert_shared_landing_contract(content)
    lowered = content.lower()
    assert "tests related to the implementation" in lowered
    assert "existing pr" in lowered
    assert "do not open a new pr" in lowered
    assert "stop for approval" in lowered


def assert_japanese_landing_contract(content: str) -> None:
    assert_shared_landing_contract(content)
    assert "実装に関連したテスト" in content
    assert "既存 PR" in content
    assert "新しい PR を開かない" in content
    assert "承認を得て停止する" in content


def test_agents_skill_lands_on_existing_pr_after_related_tests() -> None:
    assert_english_landing_contract(read(AGENTS_SKILL))


def test_claude_skill_lands_on_existing_pr_after_related_tests() -> None:
    assert_japanese_landing_contract(read(CLAUDE_SKILL))
