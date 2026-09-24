from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
SKILLS = [
    ROOT / f"{host}/skills/repo-cleanup-after-merge/SKILL.md"
    for host in (".agents", ".claude")
]


@pytest.mark.parametrize("skill", SKILLS)
def test_missing_or_invalid_helper_evidence_is_reported_and_nonblocking(skill: Path) -> None:
    content = skill.read_text(encoding="utf-8")
    cleanup_step = content.split("### 6.", maxsplit=1)[1].split("### 7.", maxsplit=1)[0]

    assert "review-backup/ 欠落" in cleanup_step
    assert "対象外・保留" in cleanup_step
    assert "報告して保持し、削除しない" in cleanup_step
    assert "独立して安全に確認できる操作を続行する" in cleanup_step
    assert "session.json" in cleanup_step
    assert "state_file" in cleanup_step
    assert "worktree" in cleanup_step
    assert "draft" in cleanup_step
    assert "正しいリポジトリの `reviews/` 配下" in cleanup_step
    assert cleanup_step.index("対象外・保留") < cleanup_step.index("diff -rq")


@pytest.mark.parametrize("skill", SKILLS)
def test_valid_helper_debris_keeps_diff_rq_gate(skill: Path) -> None:
    content = skill.read_text(encoding="utf-8")
    cleanup_step = content.split("### 6.", maxsplit=1)[1].split("### 7.", maxsplit=1)[0]

    assert "diff -rq" in cleanup_step
    assert "Files ... differ" in cleanup_step
    assert "stderr" in cleanup_step
    assert "previous-review.md" in cleanup_step
