import os
from pathlib import Path

import pytest

from tools.review_triage import inputs
from tools.review_triage.inputs import ReviewInputError, load_reviews
from tools.review_triage.models import FindingStatus, Marker, ReviewBatch, Severity

REVIEWED_HEAD = "a" * 40
HEADER_LINE = "- 対象: PR #999 / head `aaaaaaaaaaaa` / 2026-09-22"
MINIMAL = HEADER_LINE + (
    "\n"
    "\n"
    "## Low\n"
    "\n"
    "### L-1: 最小の指摘\n"
    "\n"
    "- 位置: `a.py:1`\n"
    "- 検出時 HEAD: `aaaaaaaaaaaa`\n"
    "- 内容: 合成データ。\n"
    "- 根拠: 合成データ。\n"
    "- 推奨対応: なし。\n"
)
FIXTURES = Path(__file__).parent / "fixtures" / "input"
SYNTHETIC = FIXTURES / "pr-901-synthetic"
ODD = FIXTURES / "pr-902-odd"


def _review_dir(tmp_path: Path, files: dict[str, str], name: str = "pr-999-runtime") -> Path:
    directory = tmp_path / name
    directory.mkdir(parents=True)
    for file_name, text in files.items():
        (directory / file_name).write_text(text, encoding="utf-8")
    return directory


def _load(directory: Path) -> ReviewBatch:
    return load_reviews(directory, repository="usaturn/maatlog-poc", reviewed_head=REVIEWED_HEAD)


def _line_no_by_prefix(path: Path, prefix: str, occurrence: int = 1) -> int:
    """fixture ``path`` の中で ``prefix`` で始まる（前方一致）``occurrence`` 番目の行の行番号（1 始まり）。

    行番号を手で数えないため。
    """
    seen = 0
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
        if line.startswith(prefix):
            seen += 1
            if seen == occurrence:
                return number
    raise AssertionError(f"{prefix!r} (occurrence {occurrence}) not found in {path.name}")


def _line_no_exact(text: str, line: str) -> int:
    """実行時に組み立てた本文 ``text`` の中で ``line`` と完全一致する最初の行の行番号（1 始まり）。"""
    return text.split("\n").index(line) + 1


def _codes(batch: ReviewBatch) -> list[str]:
    return [finding.code for finding in batch.findings]


def _unparsed_lines(batch: ReviewBatch) -> set[int]:
    """unparsed のブロックが覆う行番号（1 始まり）。ブロックの分け方と理由の文言には依らない。"""
    return {number for block in batch.unparsed for number in range(block.line_start, block.line_end + 1)}


# --- review_dir の外を読まない -------------------------------------------------------


def _swap_for_symlink(directory: Path, target: Path) -> Path:
    """``directory`` を横へ移し、元の場所に ``target`` への symlink を置く。移した先を返す。"""
    moved = directory.rename(directory.with_name(directory.name + "-moved-away"))
    directory.symlink_to(target, target_is_directory=True)
    return moved


def _report_entry_stat(monkeypatch: pytest.MonkeyPatch, name: str, reported: os.stat_result) -> list[str]:
    """review_dir の記述子からの lstat で ``name`` だけ ``reported`` を返す。

    対象は ``os.stat(name, dir_fd=..., follow_symlinks=False)`` の呼び出しだけで、それ以外は本物に任せる。
    lstat の後で項目が差し替えられた状況を再現する。偽の値を返すたびに ``name`` を記録したリストを返す。
    """
    real_stat = os.stat
    hits: list[str] = []

    def fake_stat(
        path: str | os.PathLike[str] | int, *, dir_fd: int | None = None, follow_symlinks: bool = True
    ) -> os.stat_result:
        if dir_fd is not None and not follow_symlinks and path == name:
            hits.append(name)
            return reported
        return real_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(os, "stat", fake_stat)
    return hits


def test_symlinked_entry_is_not_read(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text(MINIMAL.replace("最小の指摘", "outside-only-title"), encoding="utf-8")
    directory = _review_dir(tmp_path, {"ok.md": MINIMAL})
    (directory / "link.md").symlink_to(outside)
    batch = _load(directory)
    assert [review_file.source_file for review_file in batch.files] == ["ok.md"]
    assert "outside-only-title" not in batch.model_dump_json()


def test_review_dir_that_becomes_a_symlink_before_it_is_opened_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = _review_dir(tmp_path, {"ok.md": MINIMAL})
    outside = _review_dir(tmp_path, {"outside.md": MINIMAL}, name="outside")
    real_open = os.open
    swapped: list[Path] = []

    def swap_then_open(
        path: str | os.PathLike[str], flags: int, mode: int = 0o777, *, dir_fd: int | None = None
    ) -> int:
        # 引数の検査の後、review_dir を開く直前に symlink へ差し替える
        if dir_fd is None and os.fspath(path) == os.fspath(directory) and not swapped:
            swapped.append(_swap_for_symlink(directory, outside))
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", swap_then_open)
    with pytest.raises(ReviewInputError):
        _load(directory)
    monkeypatch.undo()
    assert swapped == [tmp_path / "pr-999-runtime-moved-away"]


def test_review_dir_swapped_for_a_symlink_after_it_is_opened_is_not_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = _review_dir(tmp_path, {"ok.md": MINIMAL})
    outside = _review_dir(
        tmp_path, {"outside.md": MINIMAL.replace("最小の指摘", "outside-only-title")}, name="outside"
    )
    real_open = os.open
    swapped: list[Path] = []

    def open_then_swap(
        path: str | os.PathLike[str], flags: int, mode: int = 0o777, *, dir_fd: int | None = None
    ) -> int:
        descriptor = real_open(path, flags, mode, dir_fd=dir_fd)
        # review_dir を開いた直後に、元の場所を review_dir の外を指す symlink へ差し替える
        if dir_fd is None and os.fspath(path) == os.fspath(directory) and not swapped:
            swapped.append(_swap_for_symlink(directory, outside))
        return descriptor

    monkeypatch.setattr(os, "open", open_then_swap)
    batch = _load(directory)
    monkeypatch.undo()
    assert swapped == [tmp_path / "pr-999-runtime-moved-away"]
    # 開いた記述子が元のディレクトリを固定するので、差し替え後のリンク先は読まない
    assert [review_file.source_file for review_file in batch.files] == ["ok.md"]
    assert "outside-only-title" not in batch.model_dump_json()


def test_entry_swapped_to_a_symlink_after_lstat_is_not_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text(MINIMAL.replace("最小の指摘", "outside-only-title"), encoding="utf-8")
    directory = _review_dir(tmp_path, {})
    (directory / "swap.md").symlink_to(outside)
    # lstat は review_dir の外にある通常ファイルの情報を返すが、open は O_NOFOLLOW でリンクをたどらない
    hits = _report_entry_stat(monkeypatch, "swap.md", os.lstat(outside))
    batch = _load(directory)
    monkeypatch.undo()
    assert hits == ["swap.md"]
    assert (batch.files, batch.findings) == ((), ())
    assert "outside-only-title" not in batch.model_dump_json()


# --- 節と状態・重大度 ---------------------------------------------------------------


def test_parses_active_resolved_and_pending_findings() -> None:
    batch = _load(SYNTHETIC)
    assert [(finding.source_file, finding.code, finding.status) for finding in batch.findings] == [
        ("alpha-model.md", "L-1", FindingStatus.ACTIVE),
        ("alpha-model.md", "I-1", FindingStatus.ACTIVE),
        ("alpha-model.md", "I-2", FindingStatus.ACTIVE),
        ("alpha-model.md", "I-1", FindingStatus.RESOLVED),
        ("beta-model.md", "M-1", FindingStatus.ACTIVE),
        ("beta-model.md", "L-1", FindingStatus.ACTIVE),
        ("beta-model.md", "L-1", FindingStatus.ACTIVE),
        ("beta-model.md", "M-2", FindingStatus.ACTIVE),
        ("beta-model.md", "I-3", FindingStatus.PENDING),
    ]


def test_review_records_v1_sections_are_neither_active_nor_dropped() -> None:
    batch = _load(FIXTURES / "pr-903-review-records-v1")
    assert [(finding.code, finding.status) for finding in batch.findings] == [
        ("U-1", FindingStatus.UNVERIFIED),
        ("M-2", FindingStatus.DECIDED),
    ]


def test_active_severity_comes_from_the_section(tmp_path: Path) -> None:
    # code の英字が軽くても、Critical・High の節の指摘は節の重大度にする（重大な指摘の保護を外さない）
    text = "\n".join(
        [HEADER_LINE, "", "## Critical", "", "### L-1: 重大な節の指摘", "", "## High", "", "### I-1: 高い節の指摘", ""]
    )
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    assert [(finding.code, finding.severity) for finding in batch.findings] == [
        ("L-1", Severity.CRITICAL),
        ("I-1", Severity.HIGH),
    ]


def test_marker_is_split_at_the_first_opening_after_the_last_inner_closing(tmp_path: Path) -> None:
    # 末尾の 】 と、その手前にある最後の 】 より後で最初の 【 との間をマーカとする。題名の中の 【】 で切らない
    cases = [("a】【検証済み】", Marker.VERIFIED), ("a【b】【要設計判断】", Marker.DESIGN_JUDGMENT)]
    headings = [f"### L-{number}: {rest}" for number, (rest, _) in enumerate(cases, start=1)]
    text = "\n\n".join([HEADER_LINE, "## Low", *headings]) + "\n"
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    assert [finding.marker for finding in batch.findings] == [marker for _, marker in cases]


# --- 解釈できないブロックを捨てない -------------------------------------------------------


def test_keeps_unrecognised_blocks_as_unparsed() -> None:
    # 節の外の見出し・題名のない見出し・形式外の見出し・見出しのない段落（散文・箇条・指摘コードを含む「なし（…）」）・
    # 閉じないフェンスの段落を unparsed に残し、閉じないフェンスの後の指摘は読む
    batch = _load(ODD)
    path = ODD / "delta-model.md"
    prefixes = (
        "### L-5:",
        "### L-2:",
        "### L-3 ",
        "実行可能な新規指摘",
        "- `widget.py`",
        "なし（前回 active",
        "```text",
        "### L-1(a):",
        "### PR #7 M-1:",
    )
    assert {_line_no_by_prefix(path, prefix) for prefix in prefixes} <= _unparsed_lines(batch)
    assert [(finding.code, finding.status) for finding in batch.findings] == [("I-4", FindingStatus.ACTIVE)]


def test_heading_with_only_a_marker_has_no_title(tmp_path: Path) -> None:
    # 題名を書き忘れてマーカだけになった見出しは、マーカのない指摘として送らずに unparsed に残す
    text = MINIMAL.replace("### L-1: 最小の指摘", "### L-1: 【検証済み】")
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    assert batch.findings == ()
    assert _line_no_exact(text, "### L-1: 【検証済み】") in _unparsed_lines(batch)


@pytest.mark.parametrize("section", ["Resolved findings", "Pending previous findings"])
def test_existing_finding_sections_still_flag_text_without_headings(tmp_path: Path, section: str) -> None:
    text = f"{HEADER_LINE}\n\n## {section}\n\n見出しのない指摘の本文。\n"
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    assert _unparsed_lines(batch) == {_line_no_exact(text, "見出しのない指摘の本文。")}


_OVER_LIMIT = "（" + "あ" * (inputs._NO_FINDINGS_MAX_CHARS - 3) + "省略）"  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    "statement",
    [
        "なし\n（前回と同じ）",
        "`save()` に排他制御がありません",
        "（`--dest` の検証なし）",
        "該当なし（`skip` の判断が無い）",
        _OVER_LIMIT,
    ],
    ids=["two-lines", "text-before", "code-in-parentheses", "code-after-statement", "over-limit"],
)
def test_text_resembling_a_no_findings_statement_is_unparsed(tmp_path: Path, statement: str) -> None:
    # 「指摘なし」の定型に似ていても、定型そのものでない段落は指摘の可能性があるので unparsed に残す
    text = f"{HEADER_LINE}\n\n## Info\n\n{statement}\n\n### I-1: 後続の指摘\n"
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    first = _line_no_exact(text, statement.split("\n")[0])
    assert _unparsed_lines(batch) == set(range(first, first + statement.count("\n") + 1))


def test_top_level_heading_ends_the_section_and_the_finding_block(tmp_path: Path) -> None:
    text = MINIMAL + "\n".join(["", "# 付録", "", "付録の本文。", "", "### L-2: 付録の見出し", ""])
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    # `# ` は節の境界であり、指摘のブロックの終わりでもある
    [finding] = batch.findings
    assert "付録" not in finding.body
    assert _unparsed_lines(batch) == {_line_no_exact(text, "### L-2: 付録の見出し")}


# --- 本文の範囲とフェンス --------------------------------------------------------------


def test_finding_body_is_the_heading_block_including_fenced_examples() -> None:
    batch = _load(SYNTHETIC)
    path = SYNTHETIC / "alpha-model.md"
    [finding] = [
        finding
        for finding in batch.findings
        if (finding.source_file, finding.code, finding.status) == ("alpha-model.md", "L-1", FindingStatus.ACTIVE)
    ]
    lines = path.read_text(encoding="utf-8").split("\n")
    start = _line_no_by_prefix(path, "### L-1:")
    end = _line_no_by_prefix(path, "```", occurrence=2)
    # フェンス内の見出しで切らず、次の節の見出しの前で終わる（末尾の空行の扱いは問わない）
    assert finding.body.rstrip() == "\n".join(lines[start - 1 : end])


def test_indented_fences_inside_a_bullet_hide_headings(tmp_path: Path) -> None:
    hidden = ["## Critical", "### C-1: x"]
    text = "\n".join(
        [
            HEADER_LINE,
            "",
            "## Low",
            "",
            "### L-1: 字下げしたフェンスを含む指摘",
            "",
            "- 位置: `a.py:1`",
            "- 内容: 次の抜粋を参照する。",
            "",
            "  ```md",
            *hidden,
            "  ```",
            "",
            "    ~~~",
            *hidden,
            "    ~~~",
            "",
            "\t```",
            *hidden,
            "\t```",
            "- 根拠: 合成データ。",
            "- 推奨対応: なし。",
            "- 検出時 HEAD: `aaaaaaaaaaaa`",
            "",
        ]
    )
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    [finding] = batch.findings
    assert finding.code == "L-1"
    assert finding.body.count("### C-1: x") == 3


def test_column_zero_fences_outside_finding_blocks_hide_structure(tmp_path: Path) -> None:
    hidden = "```md\n## Critical\n### C-1: x\n```\n"
    # 最初の節の前と ## Summary の中にある、字下げのないフェンス
    text = MINIMAL.replace("\n## Low\n", "\n" + hidden + "\n## Summary\n\n" + hidden + "\n## Low\n")
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    assert _codes(batch) == ["L-1"]
    assert batch.unparsed == ()


def test_fenced_bullet_is_not_a_field(tmp_path: Path) -> None:
    fenced = "```text\n- 位置: `fake.py:1`\n```\n\n"
    text = MINIMAL.replace("### L-1: 最小の指摘\n\n", "### L-1: 最小の指摘\n\n" + fenced)
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    [finding] = batch.findings
    assert finding.location == "`a.py:1`"


def test_two_backticks_do_not_open_a_fence(tmp_path: Path) -> None:
    summary = "``md\n## Critical\n\n### C-1: 見出しとして読む\n``"
    text = f"{HEADER_LINE}\n\n## Summary\n\n{summary}\n\n## High\n\n### H-1: フェンスの後の指摘\n"
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    assert _codes(batch) == ["C-1", "H-1"]


def test_inline_code_at_line_start_does_not_open_a_fence(tmp_path: Path) -> None:
    # CommonMark と同じく、バッククォートのフェンスは info 文字列にバッククォートを含む行では開かない。
    # 開くとみなすと、後ろの本物のフェンスの終了行までが隠れ、L-2 が L-1 の本文に吸収される
    low = "### L-1: 一つ目\n\n```x``` で始まる段落。\n\n### L-2: 二つ目\n\n```text\nfenced\n```\n\n### L-3: 三つ目\n"
    batch = _load(_review_dir(tmp_path, {"m.md": f"{HEADER_LINE}\n\n## Low\n\n{low}"}))
    assert _codes(batch) == ["L-1", "L-2", "L-3"]


def test_lines_are_split_only_on_newline(tmp_path: Path) -> None:
    # splitlines() だけが区切りとみなす文字は行を分けない。分けると偽の見出しができる
    odd = "前半\x0b## Critical\x0c### C-9: 偽の見出し\x1c中間\x85### C-8: 偽\u2028後半\u2029終わり"
    text = MINIMAL.replace("- 内容: 合成データ。", f"- 内容: {odd}") + "\n### L-2: 次の指摘\n"
    batch = _load(_review_dir(tmp_path, {"m.md": text}))
    assert _codes(batch) == ["L-1", "L-2"]
