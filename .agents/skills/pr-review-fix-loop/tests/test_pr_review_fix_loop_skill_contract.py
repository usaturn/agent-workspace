"""PR 修正ループのスキルが、明示的に起動したときだけ使われ、executor が確認なしで実行できる範囲を確かめる。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_LOOP = REPO_ROOT / ".agents/skills/pr-review-fix-loop/SKILL.md"
CLAUDE_LOOP = REPO_ROOT / ".claude/skills/pr-review-fix-loop/SKILL.md"
# executor は commit・push・PR 操作をしない（controller が行う）。確認なしで実行できるのは、読み取りと、
# 所有する worktree の中の編集と、request に縛られた loop_worker の helper だけにする。
READ_ONLY_TOOLS = frozenset({"Read", "Grep", "Glob"})
OWNED_WORKTREE_EDIT = re.compile(r"(?:Edit|Write)\(//tmp/maatlog-pr-loop-\*/worktree/\*\*\)")
PRIVATE_HELPER = re.compile(r"Bash\(uv run \*loop_worker [a-z-]+ \*\)")


def frontmatter_lines(skill: Path) -> list[str]:
    return skill.read_text(encoding="utf-8").split("---", 2)[1].splitlines()


def allowed_tools(skill: Path) -> list[str]:
    lines = [line for line in frontmatter_lines(skill) if line.startswith("allowed-tools:")]
    assert len(lines) <= 1, lines
    return [item.strip() for line in lines for item in line.removeprefix("allowed-tools:").split(",")]


# 修正ループは commit・push・merge まで進むので、通常のレビューや計画の依頼からモデルが自分で起動しないよう、
# 利用者が明示的に起動したときだけ使う設定にしている。値を変えるときは、このテストも合わせて更新する。
# 一本化（#570）までは `.claude` 版が別のファイルなので、版ごとに検査する。
@pytest.mark.parametrize("skill", [AGENTS_LOOP, CLAUDE_LOOP])
def test_loop_skill_runs_only_when_explicitly_invoked(skill: Path) -> None:
    assert "disable-model-invocation: true" in frontmatter_lines(skill)


def test_claude_executor_preapproves_only_reads_owned_worktree_edits_and_private_helpers() -> None:
    for tool in allowed_tools(CLAUDE_LOOP):
        assert tool in READ_ONLY_TOOLS or OWNED_WORKTREE_EDIT.fullmatch(tool) or PRIVATE_HELPER.fullmatch(tool), tool
