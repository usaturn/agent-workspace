import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from tools.review_triage.issue_label_eval import (
    FAMILIES,
    Family,
    IssueRecord,
    ScanUnavailable,
    SendLedger,
    aggregate,
    build_questions,
    build_record,
    prepare,
    run,
)
from tools.review_triage.models import (
    ChoiceAnswer,
    ClientError,
    ClientOutcome,
    ErrorKind,
    NoulAnswer,
    Question,
    ScoreAnswer,
    SystemOneRequest,
    SystemOneResponse,
    Usage,
    state_digest,
)

FIXTURES = Path(__file__).parent / "fixtures" / "issue_label_eval"


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def oldest_diff(node: dict[str, Any]) -> str:
    return min(node["userContentEdits"]["nodes"], key=lambda edit: edit["editedAt"])["diff"]


def with_latest_diff(node: dict[str, Any], diff: str) -> dict[str, Any]:
    result = copy.deepcopy(node)
    latest = max(result["userContentEdits"]["nodes"], key=lambda edit: edit["editedAt"])
    latest["diff"] = diff
    return result


def test_edited_issue_whose_latest_diff_differs_from_body_is_not_trusted() -> None:
    node = load_fixture("edited_issue_node.json")
    trusted = build_record(node)
    assert trusted.original_body == oldest_diff(node)

    record = build_record(with_latest_diff(node, "途中で切れた本文"))
    assert record.original_body is None
    assert record.exclusion == "original_body_unavailable"


def record_with_body(body: str, *, number: int = 1) -> IssueRecord:
    labels: dict[Family, str | None] = {"type": "feature", "priority": "P2", "source": "planned"}
    return IssueRecord(
        number=number,
        created_at="2026-01-01T00:00:00Z",
        original_body=body,
        exclusion=None,
        filing_labels=labels,
        final_labels=labels,
        corrected=dict.fromkeys(FAMILIES, False),
        added_later=dict.fromkeys(FAMILIES, False),
    )


def sample_questions() -> dict[str, Question]:
    definitions: dict[Family, dict[str, str]] = {
        "type": {"bug": "不具合", "feature": "新機能"},
        "source": {"usage": "利用中", "planned": "計画"},
        "priority": {"P0": "緊急", "P1": "高", "P2": "中", "P3": "低"},
    }
    return build_questions(definitions)


def test_state_keeps_body_but_not_labels_summary_table_or_metadata(tmp_path: Path) -> None:
    body = (FIXTURES / "formatted_body.md").read_text(encoding="utf-8")
    body += """
## 概要
表以外の説明。
| 項目 | 内容 |
|-|-|
| 種別 | feature |

| 優先度 | P2 |
| 起票の契機 | planned |
| 項目 | 内容 |
|--|--|
| 優先度 | P2 |
| 項目 | 内容 |
|:---|:---:|
| 種別 | feature |
項目 | 内容
---|---
優先度 | P2
| 項目 | 内容 |
| --- | --- |
| 種別 | feature |
```
code | remains
```
## 詳細
| 基準 | 値 |
|---|---|
| A | B |
type: `feature`、priority : P2、priority：P2、source: `planned`
`type`: `feature`、`priority`: `P2`、`source`: `planned`
type: **feature**、priority: **P2**、source: **planned**
priority: 'P2'、priority:　P2、ラベルはpriority: P2
優先度: P3、resource: x、datatype: int
"""
    record = record_with_body(body)
    prepared = prepare(record, sample_questions(), scan=lambda _text: False)
    assert prepared.request is not None
    state = prepared.request.state
    assert list(state) == ["body"]
    body = state["body"]
    assert "issue-format:metadata" not in body
    assert "type: feature" not in body and "priority: P2" not in body and "source: planned" not in body
    assert "| 種別 |" not in body and "| 優先度 |" not in body
    assert "機能追加（" not in body and "計画して着手" not in body
    assert "概要の説明は残す" in body and "問題の詳細" in body
    assert "非公開の注記" not in body
    assert "```" in body
    assert "feature" not in body and "P2" not in body and "planned" not in body
    assert "表以外の説明。" in body and "code | remains" in body and "| A | B |" in body
    assert "優先度: P3" in body and "resource: x" in body and "datatype: int" in body
    assert prepared.request.state_sha256 == state_digest(state)[0]

    class CapturingEvaluator(FakeEvaluator):
        def evaluate(self, request: SystemOneRequest) -> ClientOutcome:
            assert request.state == state
            return super().evaluate(request)

    leaking = record_with_body("", number=2)
    leaking = leaking.model_copy(
        update={
            "original_body": (
                f"## 詳細\n| 項目 | 値 |\n|---|---|\n| 優先度 | 新機能（`{leaking.filing_labels['type']}`） |\n"
            )
        }
    )
    rejected = prepare(leaking, sample_questions(), scan=lambda _text: False)
    assert rejected.request is None and rejected.exclusion == "leak_detected"

    evaluator = CapturingEvaluator()
    summary = run(
        [record, leaking], SendLedger(tmp_path, cap=2), evaluator, sample_questions(), scan=lambda _text: False
    )
    assert evaluator.calls == 1 and summary.evaluated == [record.number]


def test_detected_secret_is_not_sent() -> None:
    prepared = prepare(record_with_body("本文"), sample_questions(), scan=lambda _text: True)
    assert prepared.request is None
    assert prepared.exclusion == "secret_suspected"


class SimulatedCrash(Exception):
    pass


class FakeEvaluator:
    def __init__(self, *, fail_first_with: ErrorKind | None = None, raise_on_call: int | None = None) -> None:
        self.fail_first_with = fail_first_with
        self.raise_on_call = raise_on_call
        self.issue_numbers: list[int] = []
        self.calls = 0

    def evaluate(self, request: SystemOneRequest) -> ClientOutcome:
        number = int(request.finding_ids[0].removeprefix("issue-"))
        self.calls += 1
        previous = number in self.issue_numbers
        self.issue_numbers.append(number)
        if self.calls == self.raise_on_call:
            raise SimulatedCrash
        digest = hashlib.sha256(
            json.dumps(request.to_api_payload(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        error = (
            ClientError(kind=self.fail_first_with, message="failure", retryable=True)
            if self.fail_first_with is not None and not previous
            else None
        )
        return ClientOutcome(
            ok=error is None,
            response=SystemOneResponse(model=request.model, answers={}, usage=Usage(input_tokens=0, output_tokens=0))
            if error is None
            else None,
            error=error,
            model_requested=request.model,
            request_sha256=digest,
            purpose=request.purpose,
            finding_ids=request.finding_ids,
            calls_made=1,
        )


def test_cap_holds_across_retries_and_restart(tmp_path: Path) -> None:
    records = [record_with_body(f"本文 {n}", number=n) for n in range(1, 41)]
    flaky = FakeEvaluator(fail_first_with=ErrorKind.TIMEOUT)
    run(records, SendLedger(tmp_path, cap=2), flaky, sample_questions(), scan=lambda _t: False)

    crash = FakeEvaluator(raise_on_call=1)
    with pytest.raises(SimulatedCrash):
        run(records, SendLedger(tmp_path, cap=4), crash, sample_questions(), scan=lambda _t: False)

    again = FakeEvaluator()
    run(records, SendLedger(tmp_path, cap=5), again, sample_questions(), scan=lambda _t: False)

    total_calls = flaky.calls + crash.calls + again.calls
    assert total_calls == 5
    lines = (tmp_path / "budget.jsonl").read_text(encoding="utf-8").splitlines()
    assert sum(json.loads(line)["event"] == "reserved" for line in lines) == total_calls
    runs = [set(flaky.issue_numbers), set(crash.issue_numbers), set(again.issue_numbers)]
    assert not (runs[0] & runs[1]) and not (runs[0] & runs[2]) and not (runs[1] & runs[2])


def test_contradictory_zero_calls_keeps_reservation_across_restart(tmp_path: Path) -> None:
    class ContradictoryEvaluator(FakeEvaluator):
        def evaluate(self, request: SystemOneRequest) -> ClientOutcome:
            return super().evaluate(request).model_copy(update={"calls_made": 0})

    records = [record_with_body("本文", number=n) for n in (1, 2)]
    sent = ContradictoryEvaluator()
    with pytest.raises(RuntimeError):
        run(records, SendLedger(tmp_path, cap=1), sent, sample_questions(), scan=lambda _t: False)

    again = FakeEvaluator()
    run(records, SendLedger(tmp_path, cap=1), again, sample_questions(), scan=lambda _t: False)
    assert sent.calls == 1
    assert again.calls == 0


def test_pre_send_rejection_does_not_consume_budget_or_block_restart(tmp_path: Path) -> None:
    class NoKeyEvaluator(FakeEvaluator):
        def evaluate(self, request: SystemOneRequest) -> ClientOutcome:
            outcome = super().evaluate(request)
            return outcome.model_copy(
                update={
                    "ok": False,
                    "response": None,
                    "error": ClientError(kind=ErrorKind.NO_KEY, message="no key", retryable=False),
                    "calls_made": 0,
                }
            )

    records = [record_with_body("本文", number=n) for n in (1, 2)]
    rejected = NoKeyEvaluator()
    first = run(records, SendLedger(tmp_path, cap=1), rejected, sample_questions(), scan=lambda _t: False)
    assert rejected.issue_numbers == [2]
    assert first.not_sent[1] == "stopped_access"

    rejected_again = NoKeyEvaluator()
    run(records, SendLedger(tmp_path, cap=1), rejected_again, sample_questions(), scan=lambda _t: False)
    assert rejected_again.issue_numbers == [2]

    again = FakeEvaluator()
    second = run(records, SendLedger(tmp_path, cap=1), again, sample_questions(), scan=lambda _t: False)
    assert again.issue_numbers == [2]
    assert second.evaluated == [2]
    assert second.not_sent[1] == "cap_reached"


def test_aggregate_accounts_for_every_selected_issue(tmp_path: Path) -> None:
    class MixedEvaluator(FakeEvaluator):
        def evaluate(self, request: SystemOneRequest) -> ClientOutcome:
            outcome = super().evaluate(request)
            number = int(request.finding_ids[0].removeprefix("issue-"))
            if number == 3:
                return outcome.model_copy(
                    update={
                        "ok": False,
                        "response": None,
                        "error": ClientError(kind=ErrorKind.SERVICE, message="failure", retryable=True),
                    }
                )
            assert outcome.response is not None
            answers = {
                "type": ChoiceAnswer(type="choice", choice="feature", confidence=0.95),
                "source": ChoiceAnswer(type="choice", choice="planned", confidence=0.7),
                "priority": ScoreAnswer(type="score", score=1, confidence=0.4 if number == 2 else 0.95),
                "none_fit": NoulAnswer(type="noul", noul=1 if number == 2 else 0),
            }
            return outcome.model_copy(update={"response": outcome.response.model_copy(update={"answers": answers})})

    records = [record_with_body("本文", number=n) for n in range(1, 6)]
    records[0] = records[0].model_copy(update={"corrected": {**records[0].corrected, "priority": True}})
    records[1] = records[1].model_copy(update={"final_labels": {**records[1].final_labels, "type": None}})
    records[4] = records[4].model_copy(update={"original_body": None, "exclusion": "original_body_unavailable"})
    summary = run(records, SendLedger(tmp_path, cap=33), MixedEvaluator(), sample_questions(), scan=lambda _t: False)
    report = aggregate(records, tmp_path)
    assert report.counts["selected"] == len(summary.selected)
    assert report.counts["excluded"] == 1
    assert report.counts["excluded:original_body_unavailable"] == 1
    assert records[4].number not in summary.selected
    assert records[4].number not in summary.not_sent
    assert (
        report.counts["selected"] == report.counts["evaluated"] + report.counts["failed"] + report.counts["not_sent"]
    )
    for family, fam in report.families.items():
        assert (
            sum(stat.count for stat in fam.bands.values()) + sum(fam.excluded.values()) == report.counts["evaluated"]
        ), family
    assert report.families["priority"].abstained == 1


def test_unavailable_scanner_stops_instead_of_sending() -> None:
    def broken(_text: str) -> bool:
        raise ScanUnavailable("gitleaks not found")

    with pytest.raises(ScanUnavailable):
        prepare(record_with_body("本文"), sample_questions(), scan=broken)
