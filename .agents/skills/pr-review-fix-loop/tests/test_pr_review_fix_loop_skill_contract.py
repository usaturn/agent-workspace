"""PR 修正ループの Claude 版 executor が、確認なしで実行できる範囲を確かめる。"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
CLAUDE_LOOP = REPO_ROOT / ".claude/skills/pr-review-fix-loop/SKILL.md"
# executor は commit・push・PR 操作をしない（controller が行う）。確認なしで実行できるのは、読み取りと、
# 所有する worktree の中の編集と、request に縛られた loop_worker の helper だけにする。
READ_ONLY_TOOLS = frozenset({"Read", "Grep", "Glob"})
OWNED_WORKTREE_EDIT = re.compile(r"(?:Edit|Write)\(//tmp/maatlog-pr-loop-\*/worktree/\*\*\)")
PRIVATE_HELPER = re.compile(r"Bash\(uv run \*loop_worker [a-z-]+ \*\)")


def allowed_tools(skill: Path) -> list[str]:
    frontmatter = skill.read_text(encoding="utf-8").split("---", 2)[1]
    lines = [line for line in frontmatter.splitlines() if line.startswith("allowed-tools:")]
    assert len(lines) <= 1, lines
    return [item.strip() for line in lines for item in line.removeprefix("allowed-tools:").split(",")]


def test_claude_executor_preapproves_only_reads_owned_worktree_edits_and_private_helpers() -> None:
    for tool in allowed_tools(CLAUDE_LOOP):
        assert tool in READ_ONLY_TOOLS or OWNED_WORKTREE_EDIT.fullmatch(tool) or PRIVATE_HELPER.fullmatch(tool), tool
