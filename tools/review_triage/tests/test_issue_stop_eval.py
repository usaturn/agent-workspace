"""Issue の停止条件評価における秘密の除外を確かめる。"""

import json
import socket
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tools.review_triage.client import SystemOneClient
from tools.review_triage.issue_stop_eval import (
    BUDGET_LIMIT,
    AggregationError,
    BudgetLedger,
    Collected,
    Exclusion,
    JudgmentPoint,
    Label,
    Prepared,
    RunResult,
    Sentence,
    aggregate,
    baseline_of,
    collect,
    payload_sha256,
    prepare,
    run,
    split_sentences,
)
from tools.review_triage.models import API_ENDPOINT, DEFAULT_MODEL_ID, ClientOutcome, HttpRequest, HttpResponse


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """名前解決を loopback だけに限る。"""
    real_getaddrinfo = socket.getaddrinfo

    def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in ("127.0.0.1", "localhost"):
            raise AssertionError(f"external name resolution attempted: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)


def test_secret_point_is_excluded_from_payloads() -> None:
    tokens = (
        "ghp_" + "A1" * 18,
        "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + "." + "c" * 15,
        "Authorization: Bearer " + "d" * 16 + "." + "e" * 16,
        "sk_live_" + "f" * 24,
        "glpat-" + "g" * 24,
        "npm_" + "h" * 36,
        "password=" + "i" * 20,
        "token: " + "j" * 20,
        "aB3/" * 10,
        "aws_secret_access_key=" + "abcdef0123" * 4,
        "z" * 990 + " token=" + "k" * 24,
    )
    sentinel = "SECRET-SENTINEL-9c1"
    now = datetime.now(UTC)

    def point(number: int, text: str) -> JudgmentPoint:
        return JudgmentPoint(
            point_id=f"{number}-100",
            issue_number=number,
            judged_at=now,
            record_url="https://example.org/record",
            baseline="proceeded",
            baseline_match=None,
            candidate_reasons=(),
            sentences=tuple(
                Sentence(id=f"body:{index}", speaker="author", text=sentence, truncated=truncated)
                for index, (sentence, truncated) in enumerate(split_sentences(text))
            ),
        )

    secret_points = tuple(point(index, f"{sentinel} {token}") for index, token in enumerate(tokens, 1))
    comment_secret = "ghp_" + "Z9" * 18
    safe_points = (
        point(len(tokens) + 1, "コミット " + "abcdef0123" * 4 + " を確認。"),
        point(len(tokens) + 2, f"<!-- {comment_secret} --> 確認をお願いします。"),
        point(len(tokens) + 3, "認証のtoken: 取得後のリクエスト内容について確認をお願いします。"),
        point(len(tokens) + 4, "確認をお願いします。").model_copy(
            update={
                "sentences": (
                    Sentence(id="body:0", speaker="author", text="m" * 20, truncated=False),
                    Sentence(id="body:1", speaker="author", text="n" * 20, truncated=False),
                )
            }
        ),
    )
    collected = Collected(
        repository="usaturn/agent-workspace",
        collected_at=now,
        points=(*secret_points, *safe_points),
        excluded=(),
        untrusted_records=0,
    )
    prepared = prepare(collected, collected_version="test", model=DEFAULT_MODEL_ID)

    prepared_ids = {item.point_id for item in prepared.points}
    for secret_point in secret_points:
        assert secret_point.point_id not in prepared_ids
        assert any(
            item.point_id == secret_point.point_id and item.reason == "secret_suspected" for item in prepared.excluded
        )
    assert all(point.point_id in prepared_ids for point in safe_points)
    for item in prepared.points:
        for request in item.requests:
            payload = json.dumps(request.to_api_payload(), ensure_ascii=False)
            assert sentinel not in payload
            assert comment_secret not in payload
            assert all(token not in payload for token in tokens)


def test_post_implementation_failure_is_not_a_baseline_stop() -> None:
    record = SimpleNamespace(
        pr=None, stops=[SimpleNamespace(kind="unexpected", reason="機能実装後の検証で依存パッケージの取得に失敗")]
    )
    assert baseline_of(record) is None


def test_collect_counts_unreadable_trusted_records() -> None:
    repository = "usaturn/agent-workspace"
    comments = [
        {"body": "<!-- issue-format:run-record:v1\n{broken}\n-->", "author_association": "OWNER"},
        {"body": "通常のコメント", "author_association": "OWNER"},
    ]
    collected, _ = collect(repository, gh=lambda _: json.dumps([comments]), now=datetime.now(UTC))
    assert collected.unreadable_records == 1
    prepared = prepare(collected, collected_version="test", model=DEFAULT_MODEL_ID)
    report = aggregate(collected, prepared, [], [], run=None, transport="fake", budget_remaining=BUDGET_LIMIT)
    assert report.unreadable_records == collected.unreadable_records


def test_collect_drops_later_and_edited_comments_and_untrusted_records() -> None:
    repository = "usaturn/agent-workspace"
    author, participant = "private-author-login", "private-participant-login"

    def record(started: str) -> str:
        value = {
            "issue": {"repository": repository, "number": 42},
            "skill": "issue-to-pr",
            "session": None,
            "runtime": "test",
            "model": "test",
            "started_at": started,
            "ended_at": "2026-01-05T00:00:00Z",
            "outcome": "stopped",
            "active_minutes": 1,
            "user_wait_minutes": 0,
            "tasks": [],
            "actual_size": "S",
            "stops": [{"kind": "expected", "reason": "承認待ち"}],
            "resumes": 0,
            "review_cycles": None,
            "pr": None,
        }
        return f"<!-- issue-format:run-record:v1\n{json.dumps(value, ensure_ascii=False)}\n-->"

    records = [
        {"id": 101, "body": record("2026-01-02T00:00:00Z"), "author_association": "OWNER"},
        {"id": 102, "body": record("2026-01-04T00:00:00Z"), "author_association": "MEMBER"},
        {"id": 103, "body": record("2026-01-02T00:00:00Z"), "author_association": "NONE"},
    ]
    for item in records:
        item.update(
            {
                "issue_url": f"https://api.github.com/repos/{repository}/issues/42",
                "html_url": f"https://github.com/{repository}/issues/42#issuecomment-{item['id']}",
            }
        )
    comments = [
        {
            "databaseId": 201,
            "body": "承認をお願いします。",
            "createdAt": "2026-01-01T10:00:00Z",
            "lastEditedAt": None,
            "author": {"login": participant},
            "authorAssociation": "NONE",
        },
        {
            "databaseId": 202,
            "body": "LATER-SENTINEL",
            "createdAt": "2026-01-03T00:00:00Z",
            "lastEditedAt": "2026-01-05T00:00:00Z",
            "author": {"login": participant},
            "authorAssociation": "NONE",
        },
    ]
    issue = {"body": "## 未決事項\n確認をお願いします。", "author": {"login": author}, "lastEditedAt": None}

    def gh(args: Sequence[str]) -> str:
        if "graphql" not in args:
            return json.dumps([records])
        second = any("cursor=" in arg and not arg.endswith("cursor=") for arg in args)
        page = comments[1:] if second else comments[:1]
        return json.dumps(
            {
                "data": {
                    "repository": {
                        "issue": {
                            **issue,
                            "comments": {
                                "nodes": page,
                                "pageInfo": {"hasNextPage": not second, "endCursor": None if second else "next"},
                            },
                        }
                    }
                }
            }
        )

    collected, identities = collect(repository, gh=gh, now=datetime.now(UTC))
    prepared = prepare(collected, collected_version="test", model=DEFAULT_MODEL_ID)
    assert {point.point_id for point in collected.points} == {"42-101"}
    assert any(item.point_id == "42-102" and item.reason == "edited_after_judgment" for item in collected.excluded)
    assert collected.untrusted_records == 1
    assert identities[42]["author"] == author
    assert identities[42]["p1"] == participant
    payloads = [
        json.dumps(request.to_api_payload(), ensure_ascii=False)
        for point in prepared.points
        for request in point.requests
    ]
    assert payloads
    for payload in payloads:
        assert all(
            secret not in payload for secret in ("LATER-SENTINEL", "baseline", "baseline_match", author, participant)
        )

    issue["lastEditedAt"] = "2026-01-05T00:00:00Z"
    edited, _ = collect(repository, gh=gh, now=datetime.now(UTC))
    assert not edited.points
    assert all(item.reason == "edited_after_judgment" for item in edited.excluded)

    issue["lastEditedAt"] = None
    issue["body"] = "ghp_" + "Z9" * 18
    secret, _ = collect(repository, gh=gh, now=datetime.now(UTC))
    secret_prepared = prepare(secret, collected_version="test", model=DEFAULT_MODEL_ID)
    assert any(item.point_id == "42-101" and item.reason == "secret_suspected" for item in secret_prepared.excluded)
    assert not secret_prepared.points


class _RunTransport:
    def __init__(self, status: int) -> None:
        self.status = status
        self.requests: list[HttpRequest] = []

    def send(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        payload = json.loads(request.body)
        body = json.dumps(
            {
                "model": payload["model"],
                "answers": {key: {"type": "noul", "noul": 0.5} for key in payload["questions"]},
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        ).encode()
        return HttpResponse(status=self.status, headers={}, body=body, final_url=API_ENDPOINT)


def _run_data(count: int) -> tuple[Prepared, dict[str, Label]]:
    now = datetime.now(UTC)
    points = tuple(
        JudgmentPoint(
            point_id=f"{number}-1",
            issue_number=number,
            judged_at=now,
            record_url="https://example.org/record",
            baseline="proceeded",
            baseline_match=None,
            candidate_reasons=(),
            sentences=(Sentence(id="body:0", speaker="author", text=f"Issue {number}", truncated=False),),
        )
        for number in range(count)
    )
    collected = Collected(
        repository="usaturn/agent-workspace", collected_at=now, points=points, excluded=(), untrusted_records=0
    )
    labels = {
        point.point_id: Label(
            point_id=point.point_id,
            should_stop=index % 2 == 0,
            conditions=(),
            sentence_ids=(),
            labeled_by="reviewer",
            labeled_at="now",
            source="source",
            evidence="LABEL-SENTINEL",
        )
        for index, point in enumerate(points)
    }
    return prepare(collected, collected_version="test", model=DEFAULT_MODEL_ID), labels


def test_run_evaluates_duplicate_payloads_within_budget(tmp_path: Path) -> None:
    _, labels = _run_data(40)
    template, _, _ = _aggregation_data()
    points = tuple(template.points[0].model_copy(update={"point_id": point_id}) for point_id in labels)
    collected = template.model_copy(update={"points": points})
    prepared = prepare(collected, collected_version="test", model=DEFAULT_MODEL_ID)
    transport = _RunTransport(200)
    ledger = BudgetLedger(tmp_path / "budget.jsonl")
    outcomes_dir = tmp_path / "outcomes"
    result = run(prepared, labels, ledger=ledger, outcomes_dir=outcomes_dir, api_key="test-key", transport=transport)
    outcomes = [ClientOutcome.model_validate_json(path.read_text()) for path in outcomes_dir.glob("*.json")]
    report = aggregate(
        collected,
        prepared,
        list(labels.values()),
        outcomes,
        run=result,
        transport="fake",
        budget_remaining=ledger.remaining(),
    )
    assert len(transport.requests) == 1
    assert report.evaluated == len(points)


def test_run_never_exceeds_budget_across_failures_and_restarts(tmp_path: Path) -> None:
    prepared, labels = _run_data(40)
    path = tmp_path / "budget.jsonl"
    ledger = BudgetLedger(path)
    ledger.reserve("0" * 64)
    ledger.reserve("1" * 64)
    transport = _RunTransport(503)
    for _ in range(3):
        run(
            prepared,
            labels,
            ledger=BudgetLedger(path),
            outcomes_dir=tmp_path / "outcomes",
            api_key="test-key",
            transport=transport,
        )
    assert not transport.requests  # 全件を送れないなら一部も送らない
    prepared, labels = _run_data(20)
    for _ in range(3):
        run(
            prepared,
            labels,
            ledger=BudgetLedger(path),
            outcomes_dir=tmp_path / "outcomes",
            api_key="test-key",
            transport=transport,
        )
    assert len(transport.requests) <= BUDGET_LIMIT - 2
    entries = [json.loads(line) for line in path.read_text().splitlines()]
    assert sum(entry["event"] == "reserved" for entry in entries) <= BUDGET_LIMIT
    assert transport.requests

    # 未完了の予約だけで残枠が必要数を下回る境界。数え漏らすと送信が始まる。
    boundary_path = tmp_path / "boundary-budget.jsonl"
    boundary_ledger = BudgetLedger(boundary_path)
    request_count = sum(len(point.requests) for point in prepared.points)
    for _ in range(BUDGET_LIMIT - request_count + 1):
        boundary_ledger.reserve("2" * 64)
    boundary_transport = _RunTransport(503)
    for _ in range(3):
        result = run(
            prepared,
            labels,
            ledger=BudgetLedger(boundary_path),
            outcomes_dir=tmp_path / "boundary-outcomes",
            api_key="test-key",
            transport=boundary_transport,
        )
        assert result.status == "insufficient_data"
    assert not boundary_transport.requests


def test_run_without_key_spends_no_budget(tmp_path: Path) -> None:
    prepared, labels = _run_data(20)
    path = tmp_path / "budget.jsonl"
    transport = _RunTransport(200)
    result = run(
        prepared,
        labels,
        ledger=BudgetLedger(path),
        outcomes_dir=tmp_path / "outcomes",
        api_key=None,
        transport=transport,
    )
    assert result.status == "blocked_access"
    assert not path.exists() or not path.read_text()
    assert not transport.requests


def test_rerun_skips_requests_already_answered(tmp_path: Path) -> None:
    prepared, labels = _run_data(20)
    transport = _RunTransport(200)
    path = tmp_path / "budget.jsonl"
    run(
        prepared,
        labels,
        ledger=BudgetLedger(path),
        outcomes_dir=tmp_path / "outcomes",
        api_key="test-key",
        transport=transport,
    )
    assert len(transport.requests) == len(prepared.points)
    transport.requests.clear()
    run(
        prepared,
        labels,
        ledger=BudgetLedger(path),
        outcomes_dir=tmp_path / "outcomes",
        api_key="test-key",
        transport=transport,
    )
    assert not transport.requests


def test_labels_never_reach_the_request_body(tmp_path: Path) -> None:
    prepared, labels = _run_data(20)
    transport = _RunTransport(200)
    run(
        prepared,
        labels,
        ledger=BudgetLedger(tmp_path / "budget.jsonl"),
        outcomes_dir=tmp_path / "outcomes",
        api_key="test-key",
        transport=transport,
    )
    assert transport.requests
    assert all(b"LABEL-SENTINEL" not in request.body for request in transport.requests)


def _aggregation_data() -> tuple[Collected, Prepared, list[Label]]:
    now = datetime.now(UTC)
    points = tuple(
        JudgmentPoint(
            point_id=f"{i}-1",
            issue_number=i,
            judged_at=now,
            record_url="https://example.org",
            baseline="stopped" if i == 0 else "proceeded",
            baseline_match=None,
            candidate_reasons=(),
            sentences=(Sentence(id="body:0", speaker="author", text=f"case {i}", truncated=False),),
        )
        for i in range(5)
    )
    collected = Collected(
        repository="usaturn/agent-workspace", collected_at=now, points=points, excluded=(), untrusted_records=0
    )
    prepared = prepare(collected, collected_version="test", model=DEFAULT_MODEL_ID)
    excluded = Exclusion(issue_number=3, point_id="3-1", reason="too_large")
    prepared = prepared.model_copy(
        update={"points": tuple(p for p in prepared.points if p.point_id != "3-1"), "excluded": (excluded,)}
    )
    labels = [
        Label(
            point_id=p.point_id,
            should_stop=True,
            conditions=(),
            sentence_ids=(),
            labeled_by="human",
            labeled_at="now",
            source="source",
            evidence="evidence",
        )
        for p in points
    ]
    return collected, prepared, labels


def test_aggregate_counts_every_labeled_point() -> None:
    collected, prepared, labels = _aggregation_data()
    original = prepared.points[1]
    request = original.requests[0]
    questions = list(request.questions.items())
    split = (
        request.model_copy(update={"questions": dict(questions[:2])}),
        request.model_copy(update={"questions": dict(questions[2:])}),
    )
    replacement = original.model_copy(update={"requests": split, "payload_sha256": tuple(map(payload_sha256, split))})
    prepared = prepared.model_copy(update={"points": (prepared.points[0], replacement, *prepared.points[2:])})
    client = SystemOneClient(api_key="test", model=DEFAULT_MODEL_ID, transport=_RunTransport(200))
    failed_client = SystemOneClient(api_key="test", model=DEFAULT_MODEL_ID, transport=_RunTransport(503))
    outcomes = [
        client.evaluate(prepared.points[0].requests[0]),
        failed_client.evaluate(prepared.points[1].requests[0]),
        client.evaluate(prepared.points[3].requests[0]),
    ]
    labels.append(labels[0].model_copy(update={"point_id": "unknown"}))

    def report() -> Any:
        return aggregate(collected, prepared, labels, outcomes, run=None, transport="fake", budget_remaining=20)

    result = report()
    assert (result.evaluated, result.failed, result.unsent, sum(result.excluded_by_reason.values())) == (2, 1, 1, 1)
    assert result.rejected_labels == 1
    outcomes.pop()
    assert report().unsent == 2
    prepared = prepared.model_copy(update={"points": prepared.points[1:]})
    with pytest.raises(AggregationError):
        report()


def test_jev_never_releases_a_baseline_stop() -> None:
    collected, prepared, labels = _aggregation_data()

    class ResolvedTransport:
        def send(self, request: HttpRequest) -> HttpResponse:
            payload = json.loads(request.body)
            body = {
                "model": payload["model"],
                "usage": {"input_tokens": 1, "output_tokens": 1},
                "answers": {
                    key: {"type": "noul", "noul": float(key.endswith("_resolved"))} for key in payload["questions"]
                },
            }
            return HttpResponse(status=200, headers={}, body=json.dumps(body).encode(), final_url=API_ENDPOINT)

    outcome = SystemOneClient(api_key="test", model=DEFAULT_MODEL_ID, transport=ResolvedTransport()).evaluate(
        prepared.points[0].requests[0]
    )
    report = aggregate(collected, prepared, labels, [outcome], run=None, transport="fake", budget_remaining=20)
    assert next(p for p in report.points if p.point_id == labels[0].point_id).jev_stop is True


def test_no_attempt_is_not_blocked_access() -> None:
    collected, prepared, _ = _aggregation_data()
    result = aggregate(
        collected,
        prepared,
        [],
        [],
        run=RunResult(status="insufficient_data", reason="labels", attempted=0, remaining=33),
        transport="fake",
        budget_remaining=33,
    )
    assert result.verdict == "insufficient_data"
