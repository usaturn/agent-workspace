"""Issue #333: コミットしないファイルの置き場所の規則を CLAUDE.md と各スキルが守っていること。"""

from __future__ import annotations

import re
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
        # Issue #483: every PR's reviews live in the parent main worktree; the old layouts stay in place
        "`reviews/<owner>/<repo>/#<PR>-<branch>/`",
        "`reviews/#<PR>-<branch>/`",
        "`public/reviews/`",
        "Claude Code の scratchpad",
        "`.devcontainer/cleanup-workspace.bash`",
    ):
        assert location in placement, location
    assert "uv run --no-project python .agents/scripts/agent_tmp.py root" in placement
    assert "uv run --no-project python .agents/scripts/agent_tmp.py mkdir <topic>" in placement
    assert "`/tmp` 直下に固定名のファイルを作らない" in placement
    assert "PR 修正ループの所有 worktree `maatlog-pr-loop-*`" in placement


def test_claude_md_does_not_anchor_drafts_at_main_root() -> None:
    content = read(CLAUDE_MD)

    assert "$MAIN_ROOT/docs_draft" not in content
    assert "親の main worktree の `docs_draft/superpowers/`" in content


REPO_CLEANUP_SKILLS = [ROOT / f"{host}/skills/repo-cleanup-after-merge/SKILL.md" for host in (".agents", ".claude")]


@pytest.mark.parametrize("skill", REPO_CLEANUP_SKILLS)
def test_repo_cleanup_keeps_gate_a_output_in_agent_tmp(skill: Path) -> None:
    content = read(skill)
    gate_a = section(content, "### 6.", "### 7.")

    # Shell variables do not survive across Bash calls, so the path is printed and the removal fails when it is empty.
    assert (
        'GATE_DIR="$(uv run --no-project python .agents/scripts/agent_tmp.py mkdir repo-cleanup-gate-a)"'
        " && printf 'GATE_DIR=%s\\n' \"$GATE_DIR\""
    ) in gate_a
    assert "GATE_DIR=<表示された絶対パス>" in gate_a
    assert '> "${GATE_DIR:?}/diff-<n>.out" 2> "${GATE_DIR:?}/diff-<n>.err"' in gate_a
    assert 'cat "$GATE_DIR/diff-<n>.out"' in gate_a
    assert 'cat "$GATE_DIR/diff-<n>.err"' in gate_a
    assert 'rm -rf -- "${GATE_DIR:?}"' in gate_a
    assert 'rm -rf -- "$GATE_DIR"' not in content
    assert "/diff.out" not in content
    assert "/diff.err" not in content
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
    # PARENT_ROOT も呼び出しをまたいで残らない。リリース worktree で取り直すと公開側の root になるので、
    # 表示した値を NOTES_DIR の作成前に設定し直す。
    assert "printf 'PARENT_ROOT=%s\\n' \"$PARENT_ROOT\"" in content
    assert "PARENT_ROOT=<表示された親 checkout の root>" in content
    assert (
        'NOTES_DIR="$(uv run --no-project python "$PARENT_ROOT/.agents/scripts/agent_tmp.py" mkdir '
        '"version-export-<version>")" && printf \'NOTES_DIR=%s\\n\' "$NOTES_DIR"'
    ) in content
    assert '"$NOTES_DIR/release-notes-<version>.md"' in content
    assert "NOTES_DIR=<表示された絶対パス>" in content
    # --jq は出力の末尾に改行を足すため、保存済みの本文と同じファイルでも diff が一致しない。
    # --template '{{.body}}' は本文をそのまま出力する。
    assert (
        "gh release view \"v$VERSION\" --repo usaturn/maatlog --json body --template '{{.body}}' "
        '| diff - "<ノートファイル>" && rm -rf -- "${NOTES_DIR:?}"'
    ) in content
    assert "--jq .body | diff" not in content
    assert 'rm -rf -- "${NOTES_DIR:?}"' in content
    assert 'rm -rf -- "$NOTES_DIR"' not in content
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


SKILL_ROOTS = (ROOT / ".agents/skills", ROOT / ".claude/skills", ROOT / ".devin/skills")
# `/tmp` の直前が ASCII の識別子・`.`・`)`・`}`・`]`・`-` なら別のパスの一部とみなす
# （例: `"$(... root)/tmp/agents/"`）。
# `\w` は日本語にも一致するので使わない。日本語の直後の `/tmp/...` は検査対象にする。
TMP_PATH = re.compile(r"(?<![A-Za-z0-9_.)}\]-])(?:\$\{TMPDIR:-/tmp\}|/?/tmp)(?P<rest>/[^\s`\"')]*)?")
# 使い捨ての場所として CLAUDE.md の「コミットしないファイルの置き場所」が認めるもの。
ALLOWED_TMP_PREFIXES = ("/pr-review-", "/review-fix-planning.", "/maatlog-release-", "/maatlog-pr-loop-")
RETIRED_NAMES = ("maatlog-pr-review-scratch", "/tmp/gate-a")


def instruction_files() -> list[Path]:
    """エージェントが従う指示文書（各スキルの SKILL.md と references/*.md）。"""
    files: set[Path] = set()
    for skill_root in SKILL_ROOTS:
        for path in skill_root.rglob("*.md"):
            if path.name == "SKILL.md" or path.parent.name == "references":
                files.add(path.resolve())
    return sorted(files)


def disallowed_tmp_paths(text: str) -> list[str]:
    """許可リストに無い `/tmp/...` のパスを、出現順に返す。"""
    found: list[str] = []
    for match in TMP_PATH.finditer(text):
        rest = match.group("rest")
        if rest is None or rest.startswith(ALLOWED_TMP_PREFIXES):
            continue
        found.append(match.group(0))
    return found


@pytest.mark.parametrize(
    "text",
    [
        'mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX"',
        "`/tmp/pr-review-<PR_NUMBER>-<ランダム値>/worktree`",
        "Edit(//tmp/pr-review-*/review-backup/**)",
        "git -C public worktree add /tmp/maatlog-release-<version> -b release/<version> origin/main",
        "`TMPDIR` が `/tmp` 以外",
        "`${TMPDIR:-/tmp}` 直下へ",
        'ls -t "$(uv run --no-project python .agents/scripts/agent_tmp.py root)/tmp/docs_draft/claude_handoffs/"',
        '"$ROOT/tmp/agents/x"',
        "Edit(tmp/agents/pr-review-scratch-*/**)",
        "Edit(//tmp/maatlog-pr-loop-*/worktree/**)",
    ],
)
def test_scan_accepts_approved_tmp_usage(text: str) -> None:
    assert disallowed_tmp_paths(text) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("> /tmp/gate-a.out 2> /tmp/gate-a.err", ["/tmp/gate-a.out", "/tmp/gate-a.err"]),
        (
            'mktemp -d "${TMPDIR:-/tmp}/maatlog-pr-review-scratch-1-XXXXXXXX"',
            ["${TMPDIR:-/tmp}/maatlog-pr-review-scratch-1-XXXXXXXX"],
        ),
        ("Edit(//tmp/notes/**)", ["//tmp/notes/**"]),
        ("ログは/tmp/foo.log に置く", ["/tmp/foo.log"]),
        ('"/tmp/release-notes.md"', ["/tmp/release-notes.md"]),
    ],
)
def test_scan_rejects_unapproved_tmp_paths(text: str, expected: list[str]) -> None:
    assert disallowed_tmp_paths(text) == expected


def test_scan_covers_known_instruction_files() -> None:
    files = {path.relative_to(ROOT).as_posix() for path in instruction_files()}

    assert {
        ".agents/skills/pr-review/SKILL.md",
        ".claude/skills/pr-review/SKILL.md",
        ".devin/skills/pr-review/SKILL.md",
        ".claude/skills/version-export/SKILL.md",
        ".agents/skills/agent-handoff/references/handoff-schema.md",
    } <= files


def test_skill_instructions_use_only_approved_tmp_locations() -> None:
    violations = {
        path.relative_to(ROOT).as_posix(): found
        for path in instruction_files()
        if (found := disallowed_tmp_paths(read(path)))
    }

    assert violations == {}


def test_skill_instructions_drop_retired_scratch_names() -> None:
    for path in instruction_files():
        content = read(path)
        for name in RETIRED_NAMES:
            assert name not in content, f"{path}: {name}"


def test_agent_tmp_paths_are_created_through_helper() -> None:
    for path in instruction_files():
        content = read(path)
        if "tmp/agents/" in content:
            assert "agent_tmp.py" in content, path
