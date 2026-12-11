import hashlib
import json
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tools.review_triage.client import SystemOneClient
from tools.review_triage.issue_size_eval import (
    CallLedger,
    CollectError,
    FakeTransport,
    Item,
    LedgerError,
    build_state,
    collect,
    evaluate,
    main,
    send,
    size_levels,
)
from tools.review_triage.models import API_ENDPOINT, DEFAULT_MODEL_ID, HttpResponse, state_digest

if TYPE_CHECKING:
    from tools.review_triage.issue_size_eval import GhRunner

FIXTURES = Path(__file__).parent / "fixtures" / "issue_size_eval"
SINCE = datetime(2026, 10, 1, tzinfo=timezone.utc)
LEVELS = size_levels("usaturn/agent-workspace")


def make_collected(tmp_path: Path, count: int) -> Path:
    out = tmp_path / "out"
    (out / "bodies").mkdir(parents=True)
    body = "| 規模 | estimate |\nA Japanese issue 本文\n"
    state = build_state(body)
    assert state is not None
    items: list[str] = []
    for number in range(1, count + 1):
        item = Item(
            number=number,
            issue_created_at=SINCE,
            record_comment_created_at=SINCE,
            record_started_at=SINCE,
            label_at_run=f"size: {LEVELS[0]}",
            label_now=None,
            actual_size=LEVELS[0],
            origin="unedited",
            body_sha256=hashlib.sha256(body.encode()).hexdigest(),
            state_sha256=state_digest(state.sections)[0],
            removed=state.removed,
        )
        items.append(item.model_dump_json())
        (out / "bodies" / f"{number}.md").write_text(body, encoding="utf-8")
    (out / "items.jsonl").write_text("\n".join(items) + "\n", encoding="utf-8")
    (out / "excluded.jsonl").write_text("", encoding="utf-8")
    return out


def test_fake_send_evaluates_as_fake(tmp_path: Path) -> None:
    out = make_collected(tmp_path, 1)
    fake_path = tmp_path / "fake.json"
    fake_path.write_text(
        json.dumps(
            [
                {
                    "status": 200,
                    "body": {
                        "model": "fake",
                        "answers": {
                            "size": {"type": "score", "score": 0, "confidence": 0.5, "probabilities": {"0": 1.0}}
                        },
                        "usage": {"input_tokens": 1, "output_tokens": 1},
                    },
                }
            ]
        ),
        encoding="utf-8",
    )
    report_dir = tmp_path / "report"
    assert (
        main(
            [
                "send",
                "--out-dir",
                str(out),
                "--ledger",
                str(tmp_path / "calls.jsonl"),
                "--fake-responses",
                str(fake_path),
            ]
        )
        == 0
    )
    assert main(["evaluate", "--out-dir", str(out), "--report-dir", str(report_dir)]) == 0
    report = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert report["mode"] == "fake"
    assert report["counts"]["success"] == 1


def test_evaluate_counts_every_assigned_item(tmp_path: Path) -> None:
    out = make_collected(tmp_path, 30)
    (out / "excluded.jsonl").write_text(
        "\n".join(
            json.dumps({"number": n, "reason": reason})
            for n, reason in [(900, "origin_unavailable"), (901, "secret_suspected")]
        )
        + "\n",
        encoding="utf-8",
    )
    rows: list[str] = []
    for number in range(1, 24):
        response = {
            "model": "fake",
            "answers": {
                "size": {
                    "type": "score",
                    "score": 0,
                    "confidence": 0.8,
                    "probabilities": None if number == 23 else {"0": 1.0},
                }
            },
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
        rows.append(
            json.dumps(
                {
                    "ok": number not in (21, 22),
                    "response": response if number not in (21, 22) else None,
                    "error": {"kind": "invalid_request", "message": "failure", "retryable": False}
                    if number in (21, 22)
                    else None,
                    "model_requested": DEFAULT_MODEL_ID,
                    "request_sha256": "0" * 64,
                    "purpose": "finding",
                    "finding_ids": [f"issue-{number}"],
                    "calls_made": 1,
                }
            )
        )
    (out / "outcomes.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    report = evaluate(out, levels=LEVELS)
    c = report.counts
    assert c["candidates"] == c["excluded"] + c["unselected"] + c["calibration"] + c["heldout"] == 32
    assert c["calibration"] + c["heldout"] == c["success"] + c["failure"] + c["abstained"] + c["unsent"]
    assert (c["failure"], c["abstained"], c["unsent"]) == (2, 1, 7)
    assert report.heldout_combined.total == c["heldout"]


def test_evaluate_reports_blocked_access_after_no_key_stop(tmp_path: Path) -> None:
    out = make_collected(tmp_path, 3)
    client = SystemOneClient(api_key=None, model=DEFAULT_MODEL_ID, transport=FakeTransport([]), max_calls=1000)
    send(out, client=client, ledger=CallLedger(tmp_path / "calls.jsonl"), levels=LEVELS)
    report = evaluate(out, levels=LEVELS)
    assert report.verdict == "blocked_access"
    assert sum(item.unsent_reason == "stopped_by_access" for item in report.items) == 2


def fake_client(transport: FakeTransport) -> SystemOneClient:
    return SystemOneClient(api_key="fake-key", model=DEFAULT_MODEL_ID, transport=transport, max_calls=1000)


def test_send_never_exceeds_limit_across_retries_and_restart(tmp_path: Path) -> None:
    out = make_collected(tmp_path, 40)
    ledger_path = tmp_path / "calls.jsonl"
    flaky = FakeTransport([TimeoutError()] * 100)
    send(out, client=fake_client(flaky), ledger=CallLedger(ledger_path, limit=5), levels=LEVELS)
    restarted = FakeTransport([TimeoutError()] * 100)
    send(out, client=fake_client(restarted), ledger=CallLedger(ledger_path, limit=5), levels=LEVELS)
    assert flaky.calls + restarted.calls == 5
    assert CallLedger(ledger_path, limit=5).used() == 5


def test_send_stops_when_ledger_is_lost_after_sending(tmp_path: Path) -> None:
    out = make_collected(tmp_path, 2)
    path = tmp_path / "calls.jsonl"
    first = FakeTransport([TimeoutError()] * 4)
    send(out, client=fake_client(first), ledger=CallLedger(path, limit=2), levels=LEVELS)
    assert first.calls == 2
    original = path.read_text(encoding="utf-8")
    for damaged in (None, "", "\n".join(original.splitlines()[:2]) + "\n"):
        if damaged is None:
            path.unlink()
        else:
            path.write_text(damaged, encoding="utf-8")
        restarted = FakeTransport([TimeoutError()] * 4)
        with pytest.raises(LedgerError):
            send(out, client=fake_client(restarted), ledger=CallLedger(path, limit=2), levels=LEVELS)
        assert restarted.calls == 0


def test_send_refuses_when_ledger_is_unreadable(tmp_path: Path) -> None:
    out = make_collected(tmp_path, 1)
    path = tmp_path / "calls.jsonl"
    path.write_text('{"type":"reserved"', encoding="utf-8")
    transport = FakeTransport([TimeoutError()])
    with pytest.raises(LedgerError):
        send(out, client=fake_client(transport), ledger=CallLedger(path), levels=LEVELS)
    assert transport.calls == 0


def test_send_skips_items_with_ok_outcome(tmp_path: Path) -> None:
    out = make_collected(tmp_path, 1)
    response = {
        "model": "fake",
        "answers": {"size": {"type": "score", "score": 0, "confidence": 0.5}},
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    transport = FakeTransport(
        [HttpResponse(status=200, headers={}, body=json.dumps(response).encode(), final_url=API_ENDPOINT)]
    )
    path = tmp_path / "calls.jsonl"
    send(out, client=fake_client(transport), ledger=CallLedger(path), levels=LEVELS)
    send(out, client=fake_client(transport), ledger=CallLedger(path), levels=LEVELS)
    assert transport.calls == 1


def test_build_state_rejects_estimates_outside_the_standard_rows() -> None:
    metadata = "<!-- issue-format:metadata:v1 {} -->\n"
    for row in ("| 優先度・規模 | P2／M。能動時間 2〜5 時間 |", "｜ 規模 ｜ M ｜"):
        state = build_state(metadata + row + "\n大規模な変更\n")
        assert state is None or (row not in state.sections["issue"] and "能動時間 2" not in state.sections["issue"])
    standard = build_state(metadata + "| 規模 | M |\n大規模な変更\n")
    assert standard is not None and "大規模な変更" in standard.sections["issue"]
    assert build_state(metadata + "本文で能動時間 2〜5 時間を見込む\n") is None


def fake_gh(path: Path) -> GhRunner:
    responses = json.loads(path.read_text(encoding="utf-8"))

    def run(args: Sequence[str]) -> str:
        key = " ".join(args)
        if key not in responses:
            raise CollectError(f"unexpected gh request: {key}")
        return json.dumps(responses[key], ensure_ascii=False)

    return run


def test_collect_keeps_answers_and_later_text_out_of_state(tmp_path: Path) -> None:
    items, excluded = collect("usaturn/agent-workspace", SINCE, tmp_path / "out", gh=fake_gh(FIXTURES / "github.json"))
    assert {item.number for item in items} == {101, 102}
    assert {(e.number, e.reason) for e in excluded} >= {(103, "origin_unavailable"), (104, "no_size_label_at_run")}
    comments = json.loads((FIXTURES / "github.json").read_text(encoding="utf-8"))[
        "api --paginate --slurp repos/usaturn/agent-workspace/issues/101/comments"
    ][0]
    trusted_time = datetime.fromisoformat(
        next(c["created_at"] for c in comments if c["author_association"] == "OWNER")
    )
    assert next(item for item in items if item.number == 101).record_comment_created_at == trusted_time
    for item in items:
        body = (tmp_path / "out" / "bodies" / f"{item.number}.md").read_text(encoding="utf-8")
        state = build_state(body)
        assert state is not None
        payload = json.dumps(state.sections, ensure_ascii=False)
        for leaked in (
            "LATER-COMMENT-MARKER",
            "EDITED-BODY-MARKER",
            "issue-format:run-record",
            "issue-format:metadata",
            "| 規模 |",
            "| 次の操作 |",
            "actual_size",
        ):
            assert leaked not in payload
        assert state_digest(state.sections)[0] == item.state_sha256
