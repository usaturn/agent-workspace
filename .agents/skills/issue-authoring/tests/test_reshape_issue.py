"""Issue #869: 整形の分割・合成・再検査で、管理対象と元本文を失わない。"""

import importlib.util
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reshape_issue.py"
REPO = "usaturn/agent-workspace"


@pytest.fixture(scope="module")
def reshape() -> Any:
    spec = importlib.util.spec_from_file_location("reshape_issue", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["reshape_issue"] = module
    spec.loader.exec_module(module)
    return module


def metadata(reshape: Any) -> Any:
    fmt = reshape.fmt
    return fmt.IssueMetadata.model_validate_json(
        '{"filed_on": "2026-11-09",'
        f'"bases": [{{"repository": "{REPO}", "branch": "main", "sha": "{"0" * 40}"}}],'
        '"estimate": {"hours_low": 1, "hours_high": 2, "confidence": "high", "uncertainties": []},'
        '"baselines": [], "targets": [], "discovery": {"links": [], "note": "整形の確認"}}'
    )


def fixture_body() -> str:
    lines = [
        "<!-- planning-parallel-issues board:reshape-demo child:helper parent:869 -->",
        "## 概要",
        "",
        "非ASCIIの本文と <span>HTML</span> を含む。",
        "",
        "<!-- 表示されないコメント: <!-- planning-parallel-issues:board:example:start --> -->",
        "",
        "```text",
        "<!-- planning-parallel-issues:ledger:start -->",
        "囲みの中の例は管理対象ではない。",
        "```issue-format-original",
        "@@ 位置の印 @@",
        "issue-format-original-managed-v1 @@",
        "<!-- planning-parallel-issues:ledger:end -->",
        "```",
        "",
        "開始マーカーは `<!--` で書く。",
        "",
        "## 問題と影響",
        "",
        "CRLF の改行を保つ。",
        "",
        "<!-- planning-parallel-issues:board:reshape-demo:start -->",
        "## 1. 成果と境界",
        "",
        "ボードの内容。",
        "",
        "<!-- planning-parallel-issues:ledger:start -->",
        "```json",
        '{ "child": "helper", "number": 780 }',
        "```",
        "<!-- planning-parallel-issues:ledger:end -->",
        "",
        "## 7. 開始指示",
        "",
        "この親から子を 1 つ始める。",
        "<!-- planning-parallel-issues:board:reshape-demo:end -->",
        "",
        "## 対象外",
        "",
        "該当なし（この確認だけを行う）。",
    ]
    return "\r\n".join(lines) + "\r\n"


def _without_managed(text: str, managed: Any) -> str:
    remaining = text
    for item in managed:
        index = remaining.find(item.text)
        assert index >= 0
        remaining = remaining[:index] + remaining[index + len(item.text) :]
    return remaining


def test_preserves_managed_content_and_original_through_final_draft(reshape: Any) -> None:
    fmt = reshape.fmt
    old_block = fmt.render_block(metadata(reshape)).replace("\n", "\r\n")
    original = fixture_body() + old_block + "\r\n"
    prepared = reshape.prepare_body(original)
    managed_text = prepared.managed_ranges[1].text

    assert prepared.segments[0] == ""
    assert prepared.segments[-1].startswith("\r\n## 対象外")
    assert [item.kind for item in prepared.managed_ranges] == ["child", "board"]
    assert managed_text.endswith(":end -->\r\n")
    assert old_block not in "".join(prepared.segments)
    assert "@@ 位置の印 @@" in original
    assert "```issue-format-original" in original

    edited = list(prepared.segments)
    edited[1] = edited[1].replace("CRLF の改行を保つ。", "CRLF の改行を保ち、編集した。")
    built = reshape.build_body(original, edited)
    built_view = reshape.prepare_body(built)
    final = fmt.write_metadata(built, metadata(reshape))
    report = reshape.verify_body(original, final)

    assert report.ok
    assert built_view.archive_body == original
    assert built_view.metadata is None
    assert old_block in built_view.archive_body
    assert old_block not in "".join(built_view.segments)
    assert managed_text not in (built_view.archive or "")
    assert [item.text for item in reshape.prepare_body(final).managed_ranges] == [
        item.text for item in prepared.managed_ranges
    ]
    assert reshape.prepare_body(final).segments[0] == ""

    hidden = list(prepared.segments)
    hidden[1] = hidden[1] + "<!-- 閉じていないコメント\r\n"
    with pytest.raises(reshape.ReshapeError):
        reshape.build_body(original, hidden)

    summary = "保持する要約"
    wrapped = fmt.wrap_original(original, summary=summary)
    archived = original + "\n\n" + wrapped
    prepared_archived = reshape.prepare_body(archived)
    edited_archived = list(prepared_archived.segments)
    edited_archived[1] = edited_archived[1].replace("CRLF の改行を保つ。", "既存のarchiveを保った。")
    rebuilt = reshape.build_body(archived, edited_archived)
    migrated = reshape.prepare_body(rebuilt)

    assert reshape.verify_body(archived, rebuilt).ok
    assert migrated.archive_body == original
    assert summary in (migrated.archive or "")
    assert managed_text not in (migrated.archive or "")
    assert migrated.archive != wrapped
    assert [item.text for item in migrated.managed_ranges] == [item.text for item in prepared.managed_ranges]

    past = original.replace("ボードの内容。", "過去のボードの内容。", 1)
    past_wrapped = fmt.wrap_original(past, summary="過去の要約")
    mismatched = original + "\n\n" + past_wrapped
    mismatched_prepared = reshape.prepare_body(mismatched)
    edited_mismatched = list(mismatched_prepared.segments)
    edited_mismatched[1] = edited_mismatched[1].replace("CRLF の改行を保つ。", "不一致は移行しない。")
    kept = reshape.build_body(mismatched, edited_mismatched)
    kept_view = reshape.prepare_body(kept)

    assert kept_view.archive == past_wrapped
    assert kept_view.archive_body == past
    assert "過去のボードの内容。" in (kept_view.archive_body or "")

    tweaked = wrapped.replace("\n</details>", "\n\n</details>", 1)
    assert tweaked != wrapped
    tweaked_body = original + "\n\n" + tweaked
    tweaked_prepared = reshape.prepare_body(tweaked_body)
    edited_tweaked = list(tweaked_prepared.segments)
    edited_tweaked[1] = edited_tweaked[1].replace("CRLF の改行を保つ。", "包みの改変は移行しない。")
    tweaked_built = reshape.build_body(tweaked_body, edited_tweaked)
    tweaked_view = reshape.prepare_body(tweaked_built)

    assert tweaked_view.archive == tweaked
    assert tweaked_view.archive_body == original

    reused_segments = list(built_view.segments)
    reused_segments[1] = reused_segments[1].replace("編集した。", "もう一度編集した。")
    reused = reshape.build_body(built, reused_segments)
    reused_view = reshape.prepare_body(reused)

    assert reused_view.archive == built_view.archive
    assert reused_view.archive_body == original
    assert managed_text not in (reused_view.archive or "")

    reused_new = (built_view.archive or "").replace("\n</details>", "\n\n</details>", 1)
    assert reused_new != built_view.archive
    reused_new_body = built.replace(built_view.archive or "", reused_new, 1)
    reused_new_prepared = reshape.prepare_body(reused_new_body)
    edited_new = list(reused_new_prepared.segments)
    edited_new[1] = edited_new[1].replace("編集した。", "新形式の包みは再利用する。")
    reused_new_built = reshape.build_body(reused_new_body, edited_new)
    reused_new_view = reshape.prepare_body(reused_new_built)
    assert reused_new_view.archive == reused_new
    assert reused_new_view.archive_body == original

    altered_archive = (built_view.archive or "").replace("非ASCIIの本文", "改変した本文", 1)
    assert altered_archive != built_view.archive
    altered_report = reshape.verify_body(original, built.replace(built_view.archive or "", altered_archive, 1))
    assert not altered_report.ok

    ordinary = _without_managed(original, prepared.managed_ranges)
    assert ordinary != original
    assert ordinary != built_view.archive_body
    payload = fmt.unwrap_original(built, info=fmt.MANAGED_ORIGINAL_INFO)
    assert payload is not None
    assert managed_text not in payload
    deleted_archive = fmt.wrap_original(ordinary, summary=reshape.ARCHIVE_SUMMARY, info=fmt.MANAGED_ORIGINAL_INFO)
    deleted_report = reshape.verify_body(original, built.replace(built_view.archive or "", deleted_archive, 1))
    assert not deleted_report.ok

    whole = (
        "<!-- planning-parallel-issues:board:eof:start -->\r\n"
        "全体が管理対象 α\r\n"
        "<!-- planning-parallel-issues:board:eof:end -->"
    )
    assert not whole.endswith(("\n", "\r"))
    whole_prepared = reshape.prepare_body(whole)
    assert len(whole_prepared.managed_ranges) == 1
    assert whole_prepared.managed_ranges[0].text == whole
    whole_built = reshape.build_body(whole, list(whole_prepared.segments))
    whole_view = reshape.prepare_body(whole_built)
    assert whole_view.archive_body == whole
    assert whole_view.managed_ranges[0].text == whole
    assert "".join(whole_view.segments) == ""
    assert whole not in (whole_view.archive or "")
    assert reshape.verify_body(whole, whole_built).ok
    whole_again = reshape.build_body(whole_built, list(whole_view.segments))
    whole_again_view = reshape.prepare_body(whole_again)
    assert whole_again_view.archive == whole_view.archive
    assert whole_again_view.archive_body == whole
    assert whole_again_view.managed_ranges[0].text == whole

    plain = "概要だけ。\r\n非ASCII α"
    assert not plain.endswith(("\n", "\r"))
    plain_built = reshape.build_body(plain, [plain + "。追記"])
    plain_view = reshape.prepare_body(plain_built)
    assert plain_view.managed_ranges == ()
    assert plain_view.archive_body == plain
    assert fmt.unwrap_original(plain_built) == plain

    plain_wrapped = fmt.wrap_original(plain, summary="管理対象は無い")
    plain_archived = plain + "\n\n" + plain_wrapped
    plain_kept = reshape.build_body(plain_archived, ["編集した概要。"])
    plain_kept_view = reshape.prepare_body(plain_kept)
    assert plain_kept_view.archive == plain_wrapped
    assert plain_kept_view.archive_body == plain

    preserved = (
        "<!-- planning-parallel-issues:board:keep-lf:start -->\n"
        "保護された終端 α\n"
        "<!-- planning-parallel-issues:board:keep-lf:end -->\n"
    )
    assert preserved.endswith("\n") and "\r" not in preserved
    kept_summary = "終端を保持"
    kept_wrapped = fmt.wrap_original(preserved, summary=kept_summary)
    adjacent = preserved + kept_wrapped
    adjacent_prepared = reshape.prepare_body(adjacent)
    assert adjacent_prepared.managed_ranges[0].text == preserved
    assert "".join(adjacent_prepared.segments) == ""
    adjacent_built = reshape.build_body(adjacent, list(adjacent_prepared.segments))
    adjacent_view = reshape.prepare_body(adjacent_built)
    assert reshape.verify_body(adjacent, adjacent_built).ok
    assert adjacent_view.archive_body == preserved
    assert kept_summary in (adjacent_view.archive or "")
    assert adjacent_view.archive != kept_wrapped
    assert adjacent_view.managed_ranges[0].text == preserved
    assert "".join(adjacent_view.segments) == ""

    archive = built_view.archive or ""
    first, sep, rest = archive.partition("\n")
    found = re.search(r"\d{4}-\d{2}-\d{2}", first)
    assert found is not None and sep
    recorded = (date.fromisoformat(found.group(0)) - timedelta(days=1)).isoformat()
    later_archive = first.replace(found.group(0), recorded, 1) + sep + rest
    assert later_archive != archive
    assert reshape.verify_body(original, built.replace(archive, later_archive, 1)).ok
    assert reshape.verify_body(original, final.replace(archive, later_archive, 1)).ok

    rules = fmt.load_rules(REPO)
    labels = [next(label.name for label in rules.labels if label.family == family) for family in fmt.REQUIRED_FAMILIES]
    required = [rule for rule in rules.sections if rule.required]
    chunks = [f"## {rule.heading}\n\n該当なし（節の包みを内容に数えない確認）" for rule in required[:-1]]
    chunks.append(f"## {required[-1].heading}\n")
    empty_tail = "\n\n".join(chunks) + "\n\n" + (built_view.archive or "")
    checked = fmt.check_issue(empty_tail, labels, rules)
    assert any(
        problem.code == "section_empty" and problem.where == f"section:{required[-1].heading}"
        for problem in checked.problems
    )


def test_managed_additions_restore_and_stop_boundaries(reshape: Any) -> None:
    """新形式 archive への管理対象の追加は復元に使わず許容し、削除・不一致・曖昧さは黙って通さない。"""
    fmt = reshape.fmt

    def board(name: str, text: str) -> str:
        return (
            f"<!-- planning-parallel-issues:board:{name}:start -->\r\n"
            f"{text}\r\n"
            f"<!-- planning-parallel-issues:board:{name}:end -->\r\n"
        )

    def restore_ok(body: str, expected_saved: str) -> tuple[Any, Any]:
        prepared = reshape.prepare_body(body)
        built = reshape.build_body(body, list(prepared.segments))
        view = reshape.prepare_body(built)
        assert reshape.verify_body(body, built).ok
        assert view.archive_body == expected_saved
        return built, view

    def restore_stops(body: str) -> None:
        with pytest.raises(reshape.ReshapeError):
            prepared = reshape.prepare_body(body)
            reshape.build_body(body, list(prepared.segments))

    addition = board("extra", "追加のボード β")

    # pad なし・CRLF・非 ASCII・子マーカー＋ボード＋ledger・metadata 併存
    old_block = fmt.render_block(metadata(reshape)).replace("\n", "\r\n")
    original = fixture_body() + old_block + "\r\n"
    prepared = reshape.prepare_body(original)
    built = reshape.build_body(original, list(prepared.segments))
    view = reshape.prepare_body(built)
    archive = view.archive
    assert archive is not None
    assert view.archive_body == original

    # 追加の成功: archive の後ろ（pad なし）
    added, added_view = restore_ok(built + "\r\n" + addition, original)
    assert ("board", "board:extra") in [(item.kind, item.name) for item in added_view.managed_ranges]
    payload = fmt.unwrap_original(added, info=fmt.MANAGED_ORIGINAL_INFO)
    assert payload is not None and addition not in payload
    for item in prepared.managed_ranges:
        assert item.text in [rng.text for rng in added_view.managed_ranges]
    assert added_view.segments[0] == ""
    assert old_block in (added_view.archive_body or "")
    assert old_block not in "".join(added_view.segments)

    # 追加の成功: archive の前（管理対象と archive の間）
    added, added_view = restore_ok(built.replace(archive, addition + "\r\n" + archive, 1), original)
    assert ("board", "board:extra") in [(item.kind, item.name) for item in added_view.managed_ranges]
    payload = fmt.unwrap_original(added, info=fmt.MANAGED_ORIGINAL_INFO)
    assert payload is not None and addition not in payload

    # pad 付き（本文全体がボード範囲・末尾 LF なし）
    whole = (
        "<!-- planning-parallel-issues:board:eof:start -->\r\n"
        "全体が管理対象 α\r\n"
        "<!-- planning-parallel-issues:board:eof:end -->"
    )
    assert not whole.endswith(("\n", "\r"))
    whole_prepared = reshape.prepare_body(whole)
    whole_built = reshape.build_body(whole, list(whole_prepared.segments))
    whole_view = reshape.prepare_body(whole_built)
    whole_archive = whole_view.archive
    assert whole_archive is not None

    # 追加の成功: pad 付き・archive の後ろ
    added, added_view = restore_ok(whole_built + "\r\n\r\n" + addition, whole)
    assert ("board", "board:extra") in [(item.kind, item.name) for item in added_view.managed_ranges]
    assert addition not in (fmt.unwrap_original(added, info=fmt.MANAGED_ORIGINAL_INFO) or "")

    # 追加の成功: pad 付き・本文の先頭側
    added, added_view = restore_ok(addition + "\r\n" + whole_built, whole)
    assert ("board", "board:extra") in [(item.kind, item.name) for item in added_view.managed_ranges]

    # 追加なしの pad 付き再利用は包みをバイト再利用する
    _, reused_view = restore_ok(whole_built, whole)
    assert reused_view.archive == whole_archive

    # 停止: 削除（archive のマーカーに対応する管理対象を live から除く）
    board_text = view.managed_ranges[1].text
    restore_stops(built.replace(board_text, "", 1))

    # 停止: kind/name の違い（live のボード名だけを変える）
    prefix = built[: built.index(archive)]
    renamed = prefix.replace("board:reshape-demo:start", "board:renamed:start").replace(
        "board:reshape-demo:end", "board:renamed:end"
    )
    restore_stops(renamed + built[built.index(archive) :])

    # 停止: 一意でない対応（archive のボードと同名のボードを live に追加）
    restore_stops(built.replace(archive, board_text + "\r\n" + archive, 1))

    # 停止: pad 付きで最後の archive 管理対象と包みの間への追加
    restore_stops(whole + "\r\n" + addition + whole_archive)

    # 停止: 区切りの混入（管理対象外の切り出しに区切りと同じ @ 並びを注入する）
    payload = fmt.unwrap_original(built, info=fmt.MANAGED_ORIGINAL_INFO)
    assert payload is not None
    delimiter, _pad, content = reshape._managed_header(payload)
    first = content.index(delimiter)
    injected = content[:first] + delimiter + "混入" + content[first:]
    new_payload = payload[: payload.index("\n") + 1] + injected
    new_archive = fmt.wrap_original(new_payload, summary=reshape._summary_of(archive), info=fmt.MANAGED_ORIGINAL_INFO)
    restore_stops(built.replace(archive, new_archive, 1))

    # 停止: 順序違い（ボード 2 件の live 順序を archive と逆にする）
    two = board("aaa", "ボード A α") + "\r\n" + board("bbb", "ボード B β")
    two_prepared = reshape.prepare_body(two)
    two_built = reshape.build_body(two, list(two_prepared.segments))
    two_view = reshape.prepare_body(two_built)
    first_board = two_view.managed_ranges[0].text
    second_board = two_view.managed_ranges[1].text
    restore_stops(two_built.replace(first_board + "\r\n" + second_board, second_board + "\r\n" + first_board, 1))
