"""Issue #433: pr-review の pinned ref refs/pr-review/<PR> の後片付けの仕様。

pr-review は PR head をローカル専用 ref `refs/pr-review/<PR番号>` に pin するが、
正常終了時の cleanup がこの ref を削除せず、repo-cleanup-after-merge の対象からも
外れていたため、マージ後も ref が残り続けた。本テストは次を固定する。

- pr-review の helper が cleanup 内で pinned ref を削除する（生成側の所有権）
- 失敗・省略時は ref の完全名を報告する規定が全ランタイムの SKILL.md にある
- repo-cleanup-after-merge が残存 refs/pr-review/* の扱いを明記している
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
AGENTS_PR_REVIEW = ROOT / ".agents/skills/pr-review/SKILL.md"
CLAUDE_PR_REVIEW = ROOT / ".claude/skills/pr-review/SKILL.md"
DEVIN_PR_REVIEW = ROOT / ".devin/skills/pr-review/SKILL.md"
AGENTS_CLEANUP = ROOT / ".agents/skills/repo-cleanup-after-merge/SKILL.md"
CLAUDE_CLEANUP = ROOT / ".claude/skills/repo-cleanup-after-merge/SKILL.md"
HELPER = ROOT / ".agents/skills/pr-review/scripts/pr_review_workspace.py"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("skill", [AGENTS_PR_REVIEW, CLAUDE_PR_REVIEW, DEVIN_PR_REVIEW])
def test_pr_review_skills_make_cleanup_own_the_pinned_ref(skill: Path) -> None:
    content = _read(skill)
    # The ref is created by the helper's fetch inside create (Issue #483); its deletion must be
    # owned by the helper cleanup, not by an extra manual command the agent can skip.
    assert "create・save 後に手順 9 の `cleanup` がこの ref を削除する" in content
    assert "create が fetch の後に失敗した場合は ref が残り" in content
    assert "worktree・セッションディレクトリ・`refs/pr-review/<PR_NUMBER>` を削除する" in content


@pytest.mark.parametrize("skill", [AGENTS_PR_REVIEW, CLAUDE_PR_REVIEW, DEVIN_PR_REVIEW])
def test_pr_review_skills_report_leftover_ref_by_full_name(skill: Path) -> None:
    content = _read(skill)
    assert "`refs/pr-review/<PR_NUMBER>` が残っている場合はその完全名も報告" in content
    assert "`refs/pr-review/<PR_NUMBER>` の完全名を報告" in content
    assert "`pr_ref_status` が `repinned`" in content
    assert "当該 PR 以外の `refs/pr-review/*` を変更しない" in content


@pytest.mark.parametrize("skill", [AGENTS_CLEANUP, CLAUDE_CLEANUP])
def test_repo_cleanup_sweeps_reachable_pr_review_refs(skill: Path) -> None:
    content = _read(skill)
    # Leftover refs are part of the survey; reachable pins are deleted without
    # user confirmation (local-only ref, outside gate B); unreachable ones are
    # kept and reported.
    assert "git for-each-ref refs/pr-review" in content
    assert "merge-base --is-ancestor" in content
    assert "update-ref -d refs/pr-review/" in content
    assert "ゲート B の対象外" in content
    assert "到達不能な ref は削除しない" in content


@pytest.mark.parametrize("skill", [AGENTS_CLEANUP, CLAUDE_CLEANUP])
def test_repo_cleanup_keeps_open_pr_refs(skill: Path) -> None:
    content = _read(skill)
    assert "オープン PR の番号に対応する `refs/pr-review/<PR番号>`" in content
    assert "refs/pr-review/*" in content
    step_nine = content.split("### 9. pr-review の pinned ref を削除する", 1)[1].split("### 10.", 1)[0]
    exclusion = "オープン PR の番号に対応する ref は到達可能でも削除しない"
    assert exclusion in step_nine
    assert step_nine.index(exclusion) < step_nine.index("git update-ref -d refs/pr-review/<PR番号>")


def test_helper_deletes_pinned_ref_inside_cleanup() -> None:
    source = _read(HELPER)
    assert "refs/pr-review/" in source
    assert "update-ref" in source
    assert "for-each-ref" in source
