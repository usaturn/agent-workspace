"""Behavioral checks for passive, conservative observation aggregation."""

import importlib
import json
from pathlib import Path
from typing import cast


def _aggregate(tmp_path: Path, records: list[dict[str, object]], *, kind: str = "baseline") -> dict[str, object]:
    # Grouping by command or treating ambiguous/unproven requests as clean zero breaks these tests.
    manifest = {
        "schema_version": 1,
        "run_id": "run-one",
        "condition_sha256": "a" * 64,
        "role": "controller",
        "kind": kind,
        "expected_stages": ["fixture", "work"],
    }
    manifest_path = tmp_path / "manifest.json"
    events_path = tmp_path / "events.jsonl"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    events_path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    observe = importlib.import_module("E.observe")
    return observe.aggregate_files(manifest_path, events_path)


def _denial(request_id: str) -> list[dict[str, object]]:
    return [
        {"event": "request", "request_id": request_id, "stage": "work"},
        {
            "event": "automatic_denial",
            "request_id": request_id,
            "cause": "empty_rm",
            "evidence": "runtime",
        },
    ]


def _end() -> list[dict[str, object]]:
    return [{"event": "stage_completed", "stage": "fixture"}, {"event": "run_ended", "exit_code": 0}]


def test_repeated_reports_of_one_request_are_counted_once(tmp_path: Path) -> None:
    result = _aggregate(tmp_path, _denial("first") + _denial("first") + _end())
    assert result["eligible"] is True
    targets = result["target_requests"]
    requests = result["requests"]
    assert isinstance(targets, list) and len(cast("list[object]", targets)) == 1
    assert isinstance(requests, list) and len(cast("list[object]", requests)) == 1


def test_distinct_request_ids_remain_distinct(tmp_path: Path) -> None:
    result = _aggregate(tmp_path, _denial("first") + _denial("second") + _end())
    assert result["eligible"] is True
    targets = result["target_requests"]
    assert isinstance(targets, list) and len(cast("list[object]", targets)) == 2


def test_unobserved_reason_cannot_be_a_clean_zero(tmp_path: Path) -> None:
    result = _aggregate(
        tmp_path,
        [
            {"event": "request", "request_id": "first", "stage": "work"},
            {
                "event": "automatic_denial",
                "request_id": "first",
                "cause": "unknown",
                "evidence": "unavailable",
            },
            *_end(),
        ],
    )
    assert result["eligible"] is False
    assert result["target_requests"] is None


def test_success_without_fixture_stage_proof_cannot_be_a_clean_zero(tmp_path: Path) -> None:
    result = _aggregate(
        tmp_path,
        [
            {"event": "request", "request_id": "ordinary", "stage": "work"},
            {"event": "completed", "request_id": "ordinary", "cause": "other", "evidence": "runtime"},
            {"event": "run_ended", "exit_code": 0},
        ],
    )
    assert result["eligible"] is False
    assert result["target_requests"] is None


def test_comparison_requires_work_stage_even_with_target_denial(tmp_path: Path) -> None:
    result = _aggregate(tmp_path, _denial("first") + _end(), kind="comparison")
    assert result["eligible"] is False
    assert result["target_requests"] is None


def test_unavailable_approval_cause_does_not_become_eligible_zero(tmp_path: Path) -> None:
    result = _aggregate(
        tmp_path,
        [
            {"event": "request", "request_id": "first", "stage": "work"},
            {"event": "approval", "request_id": "first", "cause": "other", "evidence": "unavailable"},
            {"event": "stage_completed", "stage": "work"},
            *_end(),
        ],
    )
    assert result["eligible"] is False
    assert result["target_requests"] is None
