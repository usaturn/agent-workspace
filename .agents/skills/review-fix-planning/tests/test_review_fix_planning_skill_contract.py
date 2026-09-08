from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_SKILL = REPO_ROOT / ".agents/skills/review-fix-planning/SKILL.md"
CLAUDE_SKILL = REPO_ROOT / ".claude/skills/review-fix-planning/SKILL.md"
AGENTS_HELPER = REPO_ROOT / ".agents/skills/review-fix-planning/scripts/upsert_pr_comment.py"
CLAUDE_HELPER = REPO_ROOT / ".claude/skills/review-fix-planning/scripts/upsert_pr_comment.py"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def assert_shared_landing_contract(content: str) -> None:
    """Landing recipe both runtimes must state, after an approved implementation."""
    lowered = content.lower()
    assert "commit" in lowered
    assert "push" in lowered
    assert "./scripts/ci/verify.sh full" in content
    assert "finishing-a-development-branch" in content
    assert "upsert_pr_comment.py" in content
    assert "<!-- review-fix-planning:agent:" in content
    assert "### レビュー状況" in content
    assert "### 作業判断" in content
    assert "### 作業結果" in content
    assert "--edit-last" in content
    assert_status_comment_snippet(content)


def assert_status_comment_snippet(content: str) -> None:
    """The posting snippet is run verbatim, so it must survive an unquoted heredoc."""
    # Bare backticks inside <<EOF would run the branch name as a command.
    assert "\\`$HEAD_BRANCH\\`" in content
    assert "\\`$HEAD_SHA\\`" in content
    assert "（`$HEAD_BRANCH`）" not in content
    assert ": `$HEAD_SHA`" not in content
    # The repository is passed explicitly; a PR number alone is ambiguous.
    assert '--repo "$PR_REPO"' in content


def assert_english_landing_contract(content: str) -> None:
    assert_shared_landing_contract(content)
    lowered = content.lower()
    assert "tests related to the implementation" in lowered
    assert "existing pr" in lowered
    assert "do not open a new pr" in lowered
    assert "stop for approval" in lowered
    assert "pr status comment before finishing" in lowered


def assert_japanese_landing_contract(content: str) -> None:
    assert_shared_landing_contract(content)
    assert "実装に関連したテスト" in content
    assert "既存 PR" in content
    assert "新しい PR を開かない" in content
    assert "承認を得て停止する" in content
    assert "作業終了前の PR 投稿" in content


def test_agents_skill_lands_on_existing_pr_after_related_tests() -> None:
    assert_english_landing_contract(read(AGENTS_SKILL))


def test_claude_skill_lands_on_existing_pr_after_related_tests() -> None:
    assert_japanese_landing_contract(read(CLAUDE_SKILL))


def test_claude_helper_is_symlink_to_agents_helper() -> None:
    assert AGENTS_HELPER.is_file()
    assert CLAUDE_HELPER.is_symlink()
    assert CLAUDE_HELPER.resolve() == AGENTS_HELPER.resolve()
