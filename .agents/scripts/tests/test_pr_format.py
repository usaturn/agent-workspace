"""PR の往復・更新・公開前検査で、誤集計や証拠の取り違えを防ぐ。"""

from __future__ import annotations

import html
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures" / "pr_format"
for name in ("issue_format", "pr_format_models", "pr_format"):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
fmt = sys.modules["pr_format"]


def examples() -> list[dict[str, Any]]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(FIXTURES.glob("*.json"), reverse=True)]


def test_round_trip_keeps_one_record_per_pr_and_issue_evidence() -> None:
    inputs = examples()
    snapshots = [
        dict(
            repository=item["input"]["repository"],
            number=item["number"],
            body=fmt.render(fmt.PRInput.model_validate(item["input"])),
            current_head=item["input"]["current_head"],
        )
        for item in inputs
    ]
    records = fmt.extract_snapshots(snapshots)
    assert len(records) == len(inputs)
    assert len({(record["repository"], record["number"]) for record in records}) == len(inputs)
    for source, snapshot, record in zip(inputs, snapshots, records, strict=True):
        data = source["input"]
        assert fmt.check_body(snapshot["body"]).model_dump() == data
        assert record["issues"] == data["issues"]
        assert record["details"] == data["details"]
        assert record["remaining"] == data["remaining"]
        assert [
            {key: value for key, value in check.items() if key != "freshness"} for check in record["checks"]
        ] == data["checks"]
        # 担当情報は折り畳みの中、対象・証拠はその外に出る。
        visible, details = html.unescape(snapshot["body"].replace("<br>\n", "\n")).split("<details>", 1)
        for check in data["checks"]:
            assert check["target"] in visible
            for field in ("result", "evidence", "head"):
                if check[field] is not None:
                    assert check[field] in visible
            if check["status"] == "not_run":
                assert check["reason"] in visible and check["next_step"] in visible
        for remaining in data["remaining"]:
            assert remaining["description"] in visible
            if remaining["next_step"] is not None:
                assert remaining["next_step"] in visible
        assert data["details"] not in visible
        assert data["details"] in details


def test_update_preserves_manual_text_and_stays_idempotent() -> None:
    data = examples()[0]["input"]
    original = fmt.render(fmt.PRInput.model_validate(data))
    # 本文そのものをコード例にしても、本物の境界や見出しにならない。
    tricky = f'日本語・引用 " & --> --!>\n```md\n{original}\n```\n<details>\n## 偽の見出し'
    data["summary"] = tricky
    data["details"] = tricky
    model = fmt.PRInput.model_validate(data)
    body = fmt.render(model).replace("\n", "\r\n")
    prefix = (
        "人の前書き\r\n\r\n<!--\r\n~~~\r\n## 非表示\r\n-->\r\n"
        "場所: ``reviews/<owner>/<repo>/``\r\n\r\n```md\n" + original + "```\n\n"
    )
    middle = "\r\n人の中間追記・記号 & <>\r\n<!--\n```\n-->\r\n"
    suffix = "人の末尾追記（JSONの後）\r\n最後の行には改行が無い"
    json_start = body.index(fmt.JSON_START)
    existing = prefix + body[:json_start] + middle + body[json_start:] + suffix
    with pytest.raises(fmt.FormatError):
        fmt.check_body(existing)
    updated = fmt.render(model, existing=existing)
    fmt.check_body(updated)
    assert updated.startswith(prefix)
    assert middle + suffix in updated
    assert updated.index(middle) < updated.index(suffix) < updated.rindex(fmt.JSON_START)
    assert fmt.render(model, existing=updated) == updated
    assert fmt.check_body(updated).summary == tricky
    records = fmt.extract_snapshots([dict(repository=data["repository"], number=1, body=updated)])
    assert records[0]["summary"] == tricky


def test_head_observation_does_not_relabel_old_results() -> None:
    data = examples()[0]["input"]
    data["issues"] = []
    data["remaining"] = []
    template = data["checks"][0]
    data["checks"] = [
        dict(template, id="links-ok", issues=[], status="passed", head=None, head_unknown_reason="記録にHEADが無い"),
        dict(template, id="links-broken", issues=[], status="failed"),
        dict(
            template,
            id="pytest",
            issues=[],
            status="not_run",
            result=None,
            evidence=None,
            head=None,
            reason="実行環境が無い",
            next_step="環境を作って実行する",
        ),
        dict(
            template,
            id="device",
            issues=[],
            status="not_applicable",
            result=None,
            evidence=None,
            head=None,
            reason="文書だけなので対象外",
            next_step=None,
        ),
        dict(template, id="short", issues=[], head=template["head"][:7]),
    ]
    data["current_head"] = template["head"]
    model = fmt.PRInput.model_validate(data)
    body = fmt.render(model)
    snapshots = [
        dict(repository=data["repository"], number=index + 1, body=body, **head)
        for index, head in enumerate(
            [
                {"current_head": template["head"]},
                {"current_head": "f" * 40},
                {},
            ]
        )
    ]
    records = fmt.extract_snapshots(snapshots)
    for record in records:
        assert [check["status"] for check in record["checks"]] == [check["status"] for check in data["checks"]]
        assert [check["head"] for check in record["checks"]] == [check["head"] for check in data["checks"]]
        assert record["body_current_head"] == data["current_head"]
    assert records[0]["checks"][1]["freshness"] == "current"
    assert records[1]["checks"][1]["freshness"] == "stale"
    assert all(check["freshness"] == "unknown" for check in records[-1]["checks"])
    assert all(record["checks"][-1]["freshness"] == "unknown" for record in records)
    with pytest.raises(fmt.FormatError):
        fmt.check_body(body, head="f" * 40)
    assert fmt.observation(fmt.check_body(body), None)["checks"][1]["freshness"] == "unknown"
    rerendered = fmt.render(model.model_copy(update={"current_head": "f" * 40}), existing=body)
    assert fmt.check_body(rerendered).checks == model.checks


def test_check_rejects_changed_generated_evidence_before_output(tmp_path: Path) -> None:
    data = examples()[0]["input"]
    model = fmt.PRInput.model_validate(data)
    body = fmt.render(model)
    evidence = model.checks[0].evidence
    assert evidence is not None
    broken = body.replace(evidence, "別の根拠へ手編集", 1)
    with pytest.raises(fmt.FormatError) as error:
        fmt.check_body(broken)
    assert error.value.code == "display_mismatch"
    start_line = body.splitlines(keepends=True)[0]
    for damaged in (
        start_line + body,
        body.replace(start_line, "", 1),
        "<!-- 隠す\n" + body,
        "<details>\n" + body,
        "> - ## 先行見出し\n\n" + body,
        "- 項目\n    ## 継続行の先行見出し\n\n" + body,
        "`先行見出し` <!-- 行をまたぐ注記\n内容\n-->\n---\n\n" + body,
    ):
        with pytest.raises(fmt.FormatError):
            fmt.check_body(damaged)
    output = tmp_path / "records.jsonl"
    output.write_bytes(b"previous output\r\n")
    source = tmp_path / "snapshots.jsonl"
    good = dict(repository=data["repository"], number=1, body=body)
    for invalid in (dict(good, number=2, body=broken), dict(good, number=2, repository="other/repo"), good):
        source.write_text("\n".join(json.dumps(item) for item in (good, invalid)), encoding="utf-8")
        assert fmt.main(["extract", "--input", str(source), "--output", str(output)]) != 0
        assert output.read_bytes() == b"previous output\r\n"
    # render も既存本文の手編集を黙って消さず、既存出力を保持する。
    source.write_text(json.dumps(data), encoding="utf-8")
    existing = tmp_path / "body.md"
    existing.write_text(broken, encoding="utf-8")
    assert fmt.main(["render", "--input", str(source), "--existing", str(existing), "--output", str(output)]) != 0
    assert output.read_bytes() == b"previous output\r\n"
