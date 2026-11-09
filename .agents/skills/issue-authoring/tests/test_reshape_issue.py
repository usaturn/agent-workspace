"""Issue #869: 整形の分割・合成・再検査で、管理対象と元本文を失わない。"""

import importlib.util
import sys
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


def test_preserves_managed_content_and_original_through_final_draft(reshape: Any) -> None:
    fmt = reshape.fmt
    original = fixture_body()
    prepared = reshape.prepare_body(original)

    assert prepared.segments[0] == ""
    assert prepared.segments[-1].startswith("\r\n## 対象外")
    assert [item.kind for item in prepared.managed_ranges] == ["child", "board"]
    assert prepared.managed_ranges[1].text.endswith(":end -->\r\n")

    edited = list(prepared.segments)
    edited[1] = edited[1].replace("CRLF の改行を保つ。", "CRLF の改行を保ち、編集した。")
    built = reshape.build_body(original, edited)
    final = fmt.write_metadata(built, metadata(reshape))
    report = reshape.verify_body(original, final)

    assert report.ok
    assert fmt.unwrap_original(final) == original
    assert [item.text for item in reshape.prepare_body(final).managed_ranges] == [
        item.text for item in prepared.managed_ranges
    ]

    hidden = list(prepared.segments)
    hidden[1] = hidden[1] + "<!-- 閉じていないコメント\r\n"
    with pytest.raises(reshape.ReshapeError):
        reshape.build_body(original, hidden)

    wrapped = fmt.wrap_original(original, summary="整形前の本文")
    archived = original + "\n\n" + wrapped
    prepared_archived = reshape.prepare_body(archived)
    edited_archived = list(prepared_archived.segments)
    edited_archived[1] = edited_archived[1].replace("CRLF の改行を保つ。", "既存のarchiveを保った。")
    rebuilt = reshape.build_body(archived, edited_archived)
    final_archived = fmt.write_metadata(rebuilt, metadata(reshape))
    archived_report = reshape.verify_body(archived, final_archived)

    assert archived_report.ok
    assert fmt.unwrap_original(final_archived) == original
    assert reshape.prepare_body(final_archived).archive == wrapped
