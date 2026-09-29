"""Issue #333: コミットしないファイルの置き場所の規則を CLAUDE.md と各スキルが守っていること。"""

from __future__ import annotations

from pathlib import Path

import pytest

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


REPO_CLEANUP_SKILLS = [ROOT / f"{host}/skills/repo-cleanup-after-merge/SKILL.md" for host in (".agents", ".claude")]


@pytest.mark.parametrize("skill", REPO_CLEANUP_SKILLS)
def test_repo_cleanup_keeps_gate_a_output_in_agent_tmp(skill: Path) -> None:
    content = read(skill)
    gate_a = section(content, "### 6.", "### 7.")

    assert 'GATE_DIR="$(uv run --no-project python .agents/scripts/agent_tmp.py mkdir repo-cleanup-gate-a)"' in gate_a
    assert '> "$GATE_DIR/diff.out" 2> "$GATE_DIR/diff.err"' in gate_a
    assert 'rm -rf -- "$GATE_DIR"' in gate_a
    assert "/tmp/gate-a" not in content


@pytest.mark.parametrize("skill", REPO_CLEANUP_SKILLS)
def test_repo_cleanup_points_generators_at_agent_tmp(skill: Path) -> None:
    content = read(skill)
    step4 = section(content, "### 4.", "### 5.")

    assert "親の main worktree の `tmp/agents/`" in step4
    assert "scratchpad" not in content


@pytest.mark.parametrize(
    ("skill", "heading"),
    [(REPO_CLEANUP_SKILLS[0], "## ガードレール"), (REPO_CLEANUP_SKILLS[1], "## やらないこと")],
)
def test_repo_cleanup_reports_agent_tmp_and_deletes_only_on_confirmation(skill: Path, heading: str) -> None:
    content = read(skill)
    step11 = section(content, "### 11.", "\n## ")
    prohibitions = section(content, heading, "## 関連スキル")

    assert "uv run --no-project python .agents/scripts/agent_tmp.py root)/tmp/agents/" in step11
    assert "項目ごとに確認した場合だけ" in step11
    assert "`tmp/agents/`" in prohibitions
    assert "項目ごとに確認" in prohibitions
    # tmp/agents/ sits under the gitignored tmp/, so the gitignore prohibition must name its exceptions.
    assert "`$GATE_DIR`" in prohibitions


def test_claude_repo_cleanup_allows_agent_tmp_helper() -> None:
    frontmatter = read(REPO_CLEANUP_SKILLS[1]).split("---", 2)[1]

    assert "Bash(uv run --no-project python *agent_tmp.py *)" in frontmatter


VERSION_EXPORT = ROOT / ".claude/skills/version-export/SKILL.md"


def test_version_export_keeps_release_notes_in_agent_tmp() -> None:
    content = read(VERSION_EXPORT)

    assert 'PARENT_ROOT="$(git rev-parse --show-toplevel)"' in content
    assert (
        'NOTES_DIR="$(uv run --no-project python "$PARENT_ROOT/.agents/scripts/agent_tmp.py" mkdir '
        '"version-export-<version>")"'
    ) in content
    assert '"$NOTES_DIR/release-notes-<version>.md"' in content
    assert 'rm -rf -- "$NOTES_DIR"' in content
    assert "scratchpad" not in content


HANDOFF_DOCS = [
    ROOT / ".agents/skills/agent-handoff/SKILL.md",
    ROOT / ".claude/skills/agent-handoff/SKILL.md",
    ROOT / ".agents/skills/agent-handoff/references/handoff-schema.md",
    ROOT / ".agents/skills/planning-parallel-issues/references/session-workflow.md",
]
HANDOFF_LOOKUP = (
    'ls -t "$(uv run --no-project python .agents/scripts/agent_tmp.py root)/tmp/docs_draft/claude_handoffs/"'
    "*.handoff.md"
)


@pytest.mark.parametrize("doc", HANDOFF_DOCS)
def test_handoff_location_is_anchored_at_main_worktree(doc: Path) -> None:
    content = read(doc)

    assert "tmp/docs_draft/claude_handoffs" in content
    assert "uv run --no-project python .agents/scripts/agent_tmp.py root" in content


@pytest.mark.parametrize("doc", HANDOFF_DOCS[:2])
def test_handoff_lookup_uses_main_worktree(doc: Path) -> None:
    content = read(doc)

    assert HANDOFF_LOOKUP in content
    assert "ls -t tmp/docs_draft" not in content
