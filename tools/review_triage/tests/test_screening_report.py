"""screening_report の集計を、合成の保存結果で実行して確かめる（通信しない）。"""

import json
from pathlib import Path
from typing import Any

import pytest

from tools.review_triage.screening import (
    CandidateDefinition,
    Case,
    CaseSource,
    CaseTruth,
    JevAnswer,
    PhaseTime,
    ProcessState,
    Reason,
    ResultRecord,
    Timings,
    Truth,
    append_record,
    case_sha256,
    definition_ref,
    judge_eligibility,
)

_MISSING = PhaseTime(missing_reason="テストでは計測しない")


def _definition() -> CandidateDefinition:
    return CandidateDefinition.model_validate(
        {
            "format_version": 1,
            "candidate_id": "fix_check_doc",
            "candidate_version": 2,
            "question": {"instructions": "この差分を読む必要がありますか。"},
            "skipped_work": "修正の確認で、文書だけの差分を LLM が読む作業",
            "truth_source": "existing_records",
            "required": {
                "calibration": {"positive": 0, "negative": 0},
                "held_out": {"positive": 0, "negative": 0},
            },
            "threshold": 0.5,
            "evaluation": "件数を数える",
            "acceptance": "見逃し 0 件",
        }
    )


def _write_lines(path: Path, items: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items), encoding="utf-8")


def _output_dir(
    tmp_path: Path,
    rows: list[tuple[str, Truth, ProcessState, float | None]],
    *,
    freeze: bool = True,
    repositories: list[str] | None = None,
) -> Path:
    """held_out だけの出力ディレクトリ。rows は (case_id, 正解, 処理状態, noul)。"""
    definition = _definition()
    ref = definition_ref(definition)
    out = tmp_path / "out"
    out.mkdir()
    if repositories is None:
        repositories = ["usaturn/agent-workspace"] * len(rows)
    cases = [
        Case(
            case_id=case_id,
            definition=ref,
            source=CaseSource(repository=repository, pr=1, sha="a" * 40, source_candidate_id=case_id),
            source_group=f"{repository}#1",
            state={"diff": f"差分 {case_id}"},
            question=definition.question,
        )
        for (case_id, _, _, _), repository in zip(rows, repositories, strict=True)
    ]
    (out / "prepare.json").write_text(
        json.dumps({"version": 1, "definition": ref.model_dump(mode="json"), "prepare_ms": {}}), encoding="utf-8"
    )
    (out / "split.json").write_text(json.dumps({"version": 1, "groups": {}}), encoding="utf-8")
    _write_lines(out / "cases.jsonl", [{"split": "held_out", "case": c.model_dump(mode="json")} for c in cases])
    _write_lines(
        out / "truths.jsonl",
        [
            {"split": "held_out", "truth": CaseTruth(case_id=case_id, truth=truth, reason="正解\nの理由").model_dump()}
            for case_id, truth, _, _ in rows
        ],
    )
    (out / "unconverted.jsonl").write_text("", encoding="utf-8")
    eligibility = judge_eligibility(definition, None).model_dump_json()
    (out / "eligibility-prepare.json").write_text(eligibility, encoding="utf-8")
    (out / "eligibility-held_out.json").write_text(eligibility, encoding="utf-8")
    if freeze:
        (out / "freeze.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "definition": ref.model_dump(mode="json"),
                    "definition_content": definition.model_dump(mode="json"),
                }
            ),
            encoding="utf-8",
        )
    for case, (_, truth, state, noul) in zip(cases, rows, strict=True):
        sent = state is ProcessState.SENT
        code = "truth_unknown" if state is ProcessState.NOT_SENT and truth is Truth.UNKNOWN else f"{state}_code"
        append_record(
            out / "results-held_out.jsonl",
            ResultRecord(
                definition=ref,
                run_id="held_out-test",
                case_id=case.case_id,
                source=case.source,
                source_group=case.source_group,
                case_sha256=case_sha256(case),
                request_sha256=None,
                state=state,
                reason=None if sent else Reason(code=code, detail="失敗の\n理由"),
                answer=JevAnswer(noul=noul) if sent and noul is not None else None,
                timings=Timings(prepare=_MISSING, check=_MISSING, transport=_MISSING),
            ),
        )
    return out


def _report(out: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    from tools.review_triage.screening_report import main

    assert main(["--output-dir", str(out)]) == 0
    return json.loads(capsys.readouterr().out)


def test_failed_and_unknown_are_not_counted_as_reduction_or_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _output_dir(
        tmp_path,
        [
            ("c1", Truth.NOT_NEEDED, ProcessState.SENT, 0.1),  # 省く・不要 → 削減
            ("c2", Truth.NEEDED, ProcessState.SENT, 0.9),  # 読む
            ("c3", Truth.NOT_NEEDED, ProcessState.FAILED, None),
            ("c4", Truth.UNKNOWN, ProcessState.NOT_SENT, None),
            ("c5", Truth.NOT_NEEDED, ProcessState.RESPONSE_UNKNOWN, None),
        ],
    )
    held_out = _report(out, capsys)["splits"]["held_out"]

    assert held_out["threshold"] == 0.5  # 閾値が当たらない経路で空振りしない
    assert held_out["judged"] == 2
    assert held_out["not_judged"]["total"] == 3
    assert {(item["state"], item["count"]) for item in held_out["not_judged"]["by_reason"]} == {
        ("failed", 1),
        ("not_sent", 1),
        ("response_unknown", 1),
    }
    assert held_out["cases"] == held_out["judged"] + held_out["not_judged"]["total"]
    reduction = held_out["reduction_rate"]
    assert (reduction["numerator"], reduction["denominator"]) == (1, 5)
    assert reduction["value"] == pytest.approx(0.2)


def test_miss_rate_is_unevaluated_when_nothing_is_predicted_skip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _output_dir(
        tmp_path,
        [
            ("c1", Truth.NEEDED, ProcessState.SENT, 0.9),
            ("c2", Truth.NOT_NEEDED, ProcessState.SENT, 0.8),
        ],
    )
    held_out = _report(out, capsys)["splits"]["held_out"]

    assert held_out["threshold"] == 0.5
    assert (held_out["predicted_skip"], held_out["predicted_read"]) == (0, 2)
    miss = held_out["miss_rate"]
    assert miss["value"] is None
    assert miss["denominator"] == 0
    assert miss["unevaluated_reason"]


def test_counts_add_up_without_threshold_and_groups_ignore_case(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _output_dir(
        tmp_path,
        [
            ("c1", Truth.NOT_NEEDED, ProcessState.SENT, 0.1),
            ("c2", Truth.UNKNOWN, ProcessState.NOT_SENT, None),
        ],
        freeze=False,
        repositories=["Usaturn/Agent-Workspace", "usaturn/agent-workspace"],
    )
    held_out = _report(out, capsys)["splits"]["held_out"]

    assert held_out["source_groups"] == 1
    assert held_out["threshold"] is None
    assert held_out["cases"] == held_out["judged"] + held_out["not_judged"]["total"]
    reduction = held_out["reduction_rate"]
    assert reduction["denominator"] == held_out["cases"]
    assert reduction["value"] is None
