"""スキルの置き場所の規則（AGENTS.md「スキルの置き場所」）を、Git が追跡しているすべてのスキルについて確かめる。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import cast

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
AGENTS_SKILLS = REPO_ROOT / ".agents/skills"
CLAUDE_SKILLS = REPO_ROOT / ".claude/skills"
# 写しを置かない、ランタイム専用の置き場所。
RUNTIME_SKILL_DIRS = tuple(
    REPO_ROOT / runtime / "skills" for runtime in (".devin", ".cognition", ".codex", ".cursor", ".pi")
)
# Muse Code は 262,144 bytes を超える SKILL.md を検証で拒否し、スキルを一覧に出さない。
# Muse Code 1.4.28 の read_skill は、結果（メタデータと、< と & を置き換えた本文）が
# 100,000 bytes を超えると、モデルには先頭だけを渡す。issue-to-pr は本文の末尾まで一度で渡るように、
# メタデータと置き換えの増分に 4,000 bytes を見込み、ファイル全体を 96,000 bytes に収める。
SKILL_MD_MAX_BYTES = 262_144
SKILL_MD_MAX_BYTES_BY_SKILL = {"issue-to-pr": 96_000}


def tracked_names(base: Path) -> set[str]:
    """base の直下で Git が追跡している項目の名前。Git で無視される取得物（XRift 公式スキル）を検査に入れない。"""
    relative = base.relative_to(REPO_ROOT)
    listed = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", relative.as_posix()],
        check=True,
        capture_output=True,
    ).stdout
    depth = len(relative.parts)
    return {Path(os.fsdecode(entry)).parts[depth] for entry in listed.split(b"\0") if entry}


def skill_names() -> list[str]:
    return sorted(tracked_names(AGENTS_SKILLS))


def frontmatter(skill_md: Path) -> dict[str, object]:
    # pi などのランタイムは frontmatter を YAML として読み、解析できないスキルを登録しない。
    # 行の照合では引用符の無い値に含まれる `: ` などの構文エラーを見逃すため、YAML として読む。
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---", f"{skill_md}: frontmatter が無い"
    try:
        meta = yaml.safe_load("\n".join(lines[1 : lines.index("---", 1)]))
    except yaml.YAMLError as error:
        pytest.fail(f"{skill_md}: frontmatter を YAML として解析できない: {error}")
    assert isinstance(meta, dict), f"{skill_md}: frontmatter がマッピングではない"
    return cast(dict[str, object], meta)


@pytest.mark.parametrize("name", skill_names())
def test_body_is_a_real_skill_directory(name: str) -> None:
    body = AGENTS_SKILLS / name
    assert not body.is_symlink(), f"{name}: 本体は .agents/skills に実体で置く"
    meta = frontmatter(body / "SKILL.md")
    assert meta.get("name") == name
    description = meta.get("description")
    assert isinstance(description, str) and description.strip(), f"{name}: description は空でない文字列にする"


def test_claude_skills_are_relative_links_to_every_body() -> None:
    # Claude Code は .claude/skills しか読まず、無いリンク・切れたリンクのスキルを黙って読まない。.claude にだけ置いた
    # スキルはほかのランタイムが読まない。絶対パスのリンクは、別の worktree から main worktree の版を黙って読む。
    def links_to_its_body(entry: Path) -> bool:
        return (
            entry.is_symlink()
            and not os.path.isabs(os.readlink(entry))
            and entry.resolve() == (AGENTS_SKILLS / entry.name).resolve()
        )

    tracked = tracked_names(CLAUDE_SKILLS)
    entries = {entry.name: links_to_its_body(entry) for entry in CLAUDE_SKILLS.iterdir() if entry.name in tracked}
    assert entries == dict.fromkeys(skill_names(), True)


def test_runtime_skill_directories_do_not_exist() -> None:
    # ランタイム専用の置き場所の写しは本体から黙ってずれ、ランタイムによってはどちらかが隠れる。
    assert [str(base) for base in RUNTIME_SKILL_DIRS if base.exists() or base.is_symlink()] == []


def test_skill_md_files_fit_the_size_limits() -> None:
    # ほかのランタイムでは読み込めるため、Muse Code でだけスキルが一覧から消えたり、
    # 本文の後半が読み込まれなかったりしても気付きにくい。
    oversized = []
    for name in skill_names():
        skill_md = AGENTS_SKILLS / name / "SKILL.md"
        size = skill_md.stat().st_size
        limit = SKILL_MD_MAX_BYTES_BY_SKILL.get(name, SKILL_MD_MAX_BYTES)
        if size > limit:
            oversized.append((skill_md.relative_to(REPO_ROOT).as_posix(), size, limit))
    assert oversized == []
