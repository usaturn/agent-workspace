"""Issue #167: review-fix-planning スキルが公式 mktemp を検証後に自分で外す仕様。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
AGENTS_SKILL = ROOT / ".agents/skills/review-fix-planning/SKILL.md"
CLAUDE_SKILL = ROOT / ".claude/skills/review-fix-planning/SKILL.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL])
def test_review_fix_planning_skills_tear_down_repro_worktree(skill: Path) -> None:
    content = _read(skill)
    assert 'REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"' in content
    assert 'git -C "$TARGET_REPO_ROOT" worktree remove --force "$WT"' in content
    assert 'rm -rf -- "$REPRO_ROOT"' in content
    assert 'git -C "$TARGET_REPO_ROOT" worktree remove --force "$WT" && rm -rf -- "$REPRO_ROOT"' in content
    assert "review-fix-planning-wt" in content


def test_claude_review_fix_planning_skill_allows_rm() -> None:
    content = _read(CLAUDE_SKILL)
    assert "Bash(rm *)" in content


@pytest.mark.parametrize(
    ("skill", "spec_rule"),
    [
        (AGENTS_SKILL, "Anything you still need after teardown goes into the Spec"),
        (CLAUDE_SKILL, "teardown 後も参照する証跡は Spec に転記し"),
    ],
)
def test_review_fix_planning_keeps_repro_root_disposable(skill: Path, spec_rule: str) -> None:
    content = _read(skill)
    assert "コミットしないファイルの置き場所" in content
    assert spec_rule in content
