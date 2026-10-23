"""Issue #333: スキルの指示文書が `/tmp` 直下に固定名のファイルを作らせないこと。

AGENTS.md「コミットしないファイルの置き場所」の安全規則（`/tmp` 直下に固定名のファイルを作らない。
`/tmp` を使う場合も一意のディレクトリを作り、その中に置く）を、すべてのスキルの `SKILL.md` と
`references/*.md` に課す。特定の文や場所の名前を固定するのではなく、指示文書に現れる `/tmp/...` の
パスの直後の要素が一意の名前（mktemp のテンプレート・glob・置き換えの印）であることを確かめる。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILL_ROOTS = (ROOT / ".agents/skills", ROOT / ".claude/skills", ROOT / ".devin/skills")
# `/tmp` の直前が ASCII の識別子・`.`・`)`・`}`・`]`・`-` なら別のパスの一部とみなす
# （例: `"$(... root)/tmp/agents/"`）。
# `\w` は日本語にも一致するので使わない。日本語の直後の `/tmp/...` は検査対象にする。
TMP_PATH = re.compile(r"(?<![A-Za-z0-9_.)}\]-])(?:\$\{TMPDIR:-/tmp\}|/?/tmp)(?P<rest>/[^\s`\"')]*)?")
# `/tmp` の直後の要素を一意にする書き方: mktemp のテンプレート（`XXXXXX`）、glob の `*`、
# 実行ごとに置き換える値の印（`<ランダム値>` など）。
UNIQUE_NAME = re.compile(r"X{3,}|\*|<[^>]+>")


def instruction_files() -> list[Path]:
    """エージェントが従う指示文書（各スキルの SKILL.md と references/*.md）。"""
    files: set[Path] = set()
    for skill_root in SKILL_ROOTS:
        for path in skill_root.rglob("*.md"):
            if path.name == "SKILL.md" or path.parent.name == "references":
                files.add(path.resolve())
    return sorted(files)


def disallowed_tmp_paths(text: str) -> list[str]:
    """直後の要素が一意の名前でない `/tmp/...` のパスを、出現順に返す。"""
    found: list[str] = []
    for match in TMP_PATH.finditer(text):
        rest = match.group("rest")
        if rest is None or UNIQUE_NAME.search(rest.split("/")[1]):
            continue
        found.append(match.group(0))
    return found


def test_scan_rejects_fixed_name_tmp_paths() -> None:
    # `${TMPDIR:-/tmp}` の下の固定名と、日本語の直後の `/tmp/...` の両方を見逃さない
    text = 'ログは/tmp/foo.log に、出力は "${TMPDIR:-/tmp}/gate-a.out" に置く'
    assert disallowed_tmp_paths(text) == ["/tmp/foo.log", "${TMPDIR:-/tmp}/gate-a.out"]


def test_scan_covers_every_skill_file() -> None:
    # symlink のスキル（`.claude/skills/<name>` → `.agents/skills/<name>`）も実体で数える。
    skills = {path.resolve() for skill_root in SKILL_ROOTS for path in skill_root.glob("*/SKILL.md")}

    assert skills
    assert skills <= set(instruction_files())


def test_skill_instructions_use_only_unique_tmp_names() -> None:
    violations = {
        path.relative_to(ROOT).as_posix(): found
        for path in instruction_files()
        if (found := disallowed_tmp_paths(path.read_text(encoding="utf-8")))
    }

    assert violations == {}
