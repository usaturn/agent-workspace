"""Issue #333: コミットしないファイルの置き場所の規則を CLAUDE.md と各スキルが守っていること。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CLAUDE_MD = ROOT / "CLAUDE.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def section(content: str, start: str, end: str) -> str:
    return content.split(start, maxsplit=1)[1].split(end, maxsplit=1)[0]


def test_claude_md_defines_placement_table() -> None:
    placement = section(read(CLAUDE_MD), "### コミットしないファイルの置き場所", "\n## ")

    for location in (
        "`tmp/agents/<topic>.XXXXXX/`",
        "`tmp/docs_draft/claude_handoffs/`",
        "`docs_draft/superpowers/`",
        "`reviews/#<PR>-<branch>/`",
        "`public/reviews/`",
        "Claude Code の scratchpad",
        "`.devcontainer/cleanup-workspace.bash`",
    ):
        assert location in placement, location
    assert "uv run --no-project python .agents/scripts/agent_tmp.py root" in placement
    assert "uv run --no-project python .agents/scripts/agent_tmp.py mkdir <topic>" in placement
    assert "`/tmp` 直下に固定名のファイルを作らない" in placement


def test_claude_md_does_not_anchor_drafts_at_main_root() -> None:
    content = read(CLAUDE_MD)

    assert "$MAIN_ROOT/docs_draft" not in content
    assert "親の main worktree の `docs_draft/superpowers/`" in content
