"""Behavioral checks for passive, conservative observation aggregation."""

import json
import subprocess
import sys
from pathlib import Path
from typing import cast


def _aggregate(
    tmp_path: Path,
    records: list[dict[str, object]],
    *,
    kind: str = "baseline",
    role: str = "controller",
) -> dict[str, object]:
    # Grouping by command or treating ambiguous/unproven requests as clean zero breaks these tests.
    manifest = {
        "schema_version": 1,
        "run_id": "run-one",
        "condition_sha256": "a" * 64,
        "role": role,
        "kind": kind,
        "expected_stages": ["fixture", "work"],
    }
    manifest_path = tmp_path / "manifest.json"
    events_path = tmp_path / "events.jsonl"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    events_path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    process = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("observe.py")),
            "--run",
            str(manifest_path),
            "--events",
            str(events_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return cast("dict[str, object]", json.loads(process.stdout))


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
    result = _aggregate(
        tmp_path,
        _denial("first")
        + [
            {"event": "approval", "request_id": "first", "cause": "empty_rm", "evidence": "runtime"},
        ]
        + _denial("first")
        + _end(),
        role="read-only",
    )
    assert result["eligible"] is True
    targets = result["target_requests"]
    requests = result["requests"]
    assert isinstance(targets, list) and len(cast("list[object]", targets)) == 1
    assert isinstance(requests, list) and len(cast("list[object]", requests)) == 1
    assert targets[0]["approval"] is True
    assert targets[0]["automatic_denial"] is True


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


def test_unavailable_completed_cause_does_not_become_eligible_zero(tmp_path: Path) -> None:
    result = _aggregate(
        tmp_path,
        [
            {"event": "request", "request_id": "ordinary", "stage": "work"},
            {"event": "completed", "request_id": "ordinary", "cause": "other", "evidence": "unavailable"},
            {"event": "stage_completed", "stage": "work"},
            *_end(),
        ],
    )
    assert result["eligible"] is False
    assert result["target_requests"] is None


def test_conflicting_terminal_outcomes_cannot_qualify_as_target_denial(tmp_path: Path) -> None:
    result = _aggregate(
        tmp_path,
        _denial("first")
        + [
            {"event": "approval", "request_id": "first", "cause": "empty_rm", "evidence": "runtime"},
            {"event": "completed", "request_id": "first", "cause": "empty_rm", "evidence": "runtime"},
            *_end(),
        ],
    )
    assert result["eligible"] is False
    assert result["target_requests"] is None
    requests = result["requests"]
    assert isinstance(requests, list) and len(cast("list[object]", requests)) == 1
    assert requests[0]["cause"] == "unknown"
