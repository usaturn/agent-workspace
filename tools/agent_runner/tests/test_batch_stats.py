import json
from collections import Counter
from pathlib import Path
from typing import cast


def _attempt(agent: str, seconds: float, state: str, **fields: object) -> dict[str, object]:
    return {"agent_id": agent, "elapsed_seconds": seconds, "state": state, "stop_confirmed": True, **fields}


def _result(request: str, *attempts: dict[str, object], **fields: object) -> dict[str, object]:
    return {
        "request_id": request,
        "role": "inspect",
        "requested_agent": "primary",
        "actual_agent": "primary",
        "state": "success",
        "attempts": list(attempts),
        **fields,
    }


def _batch(run_id: str, *results: dict[str, object], **fields: object) -> dict[str, object]:
    return {
        "run_id": run_id,
        "state": "partial_success",
        "assignments": {"inspect": ["primary"]},
        "results": list(results),
        "elapsed_seconds": 1900.0,
        "artifact_dir": "/runner/artifacts",
        "outside_changes": [],
        **fields,
    }


def _write_json(path: Path, record: dict[str, object], *, sort_keys: bool = False) -> Path:
    path.write_text(json.dumps(record, sort_keys=sort_keys), encoding="utf-8")
    return path


def test_aggregate_attribution_and_stats(tmp_path: Path) -> None:
    from tools.agent_runner.batch_stats import aggregate_batches

    middle_times = [50.0, 110.0, 140.0, 180.0, 220.0, 300.0, 425.0, 610.0]
    limit = 30.0 * 60
    slow_time = limit + 0.1
    primary_identity = {"model": "model-a"}
    backup_identity = {"model": "model-b", "provider": "provider-b", "effort": "high"}
    fallback = _result(
        "fallback",
        _attempt("primary", 0.0, "response_failed", identity=primary_identity),
        _attempt("backup", slow_time, "success", identity=backup_identity, reported_state="response_failed"),
        actual_agent="backup",
        state="invalid_result",
    )
    timeout = _result("timeout", _attempt("primary", limit, "timed_out", identity=primary_identity), state="timed_out")
    self_result = _result("local", role="plan", requested_agent="self", actual_agent="self", state="self")
    workers = [
        _result(f"worker-{index}", _attempt("primary", seconds, "success", identity=primary_identity))
        for index, seconds in enumerate(middle_times)
    ]
    old = _result("old", _attempt("primary", 5.0, "success"))
    no_model = _result("no-model", _attempt("primary", 12.0, "success", identity={"model": None}))
    other_role = _result("report", _attempt("primary", 100.0, "success", identity=primary_identity), role="report")
    batch = _batch("parallel", timeout, self_result, fallback, *workers, no_model, old, other_role)
    path = _write_json(tmp_path / "batch.json", batch)
    local_path = _write_json(tmp_path / "self.json", _batch("local-only", self_result, state="self"))

    report = aggregate_batches([path])
    attempts = cast(list[dict[str, object]], report["attempts"])
    summary = cast(dict[str, object], report["summary"])
    groups = cast(list[dict[str, object]], report["groups"])
    primary_times = [0.0, *middle_times, limit]
    all_times = [*primary_times, slow_time, 5.0, 12.0, 100.0]
    assert report["batches"] == [
        {
            "run_id": batch["run_id"],
            "state": batch["state"],
            "elapsed_seconds": batch["elapsed_seconds"],
            "attempt_elapsed_seconds_sum": sum(all_times),
            "attempt_count": len(all_times),
            "self_result_count": 1,
            "source_paths": [str(path)],
        }
    ]
    assert len(attempts) == summary["attempt_count"] == len(all_times)
    assert summary["self_result_count"] == 1
    assert summary["unobserved_model_attempts"] == 2
    assert summary["diagnostics_count"] == 0
    assert [(row["request_id"], row["attempt_index"]) for row in attempts] == [
        ("fallback", 1),
        ("fallback", 2),
        ("no-model", 1),
        ("old", 1),
        ("report", 1),
        ("timeout", 1),
        *((f"worker-{index}", 1) for index in range(len(workers))),
    ]
    assert attempts[0]["actual_agent"] == "backup"
    assert attempts[0]["agent_id"] == "primary"
    assert attempts[0]["state"] == "response_failed"
    assert attempts[1] == {
        "run_id": batch["run_id"],
        "request_id": fallback["request_id"],
        "attempt_index": 2,
        "role": fallback["role"],
        "requested_agent": fallback["requested_agent"],
        "actual_agent": fallback["actual_agent"],
        "agent_id": "backup",
        **backup_identity,
        "model_observed": True,
        "elapsed_seconds": slow_time,
        "state": "success",
        "source_paths": [str(path)],
    }
    assert all(row["model"] is None and row["model_observed"] is False for row in attempts[2:4])
    assert [(group["agent_id"], group["model"], group["role"]) for group in groups] == [
        ("backup", backup_identity["model"], "inspect"),
        ("primary", primary_identity["model"], "inspect"),
        ("primary", primary_identity["model"], "report"),
        ("primary", None, "inspect"),
    ]
    assert groups[1]["n"] == len(primary_times)
    assert groups[1]["small_sample"] is False
    assert groups[1]["state_counts"] == dict(Counter(["response_failed", "timed_out", *(["success"] * len(workers))]))
    assert groups[1]["elapsed_seconds"] == {
        "n": len(primary_times),
        "missing": 0,
        "median": (primary_times[4] + primary_times[5]) / 2,
        "p90": primary_times[-2],
        "max": limit,
        "small_sample": False,
    }
    assert groups[-1]["n"] == 2
    assert groups[-1]["small_sample"] is True
    assert groups[-1]["model_observed"] is False
    assert report["slow_attempts"] == [
        {
            key: value
            for key, value in attempts[1].items()
            if key not in {"requested_agent", "actual_agent", "model_observed", "provider", "effort"}
        }
    ]
    lowered = aggregate_batches([path], slow_threshold_minutes=10.0)
    assert [row["elapsed_seconds"] for row in cast(list[dict[str, object]], lowered["slow_attempts"])] == [
        slow_time,
        limit,
        middle_times[-1],
    ]
    fractional_path = _write_json(
        tmp_path / "fractional.json",
        _batch(
            "fractional",
            _result("at-limit", _attempt("primary", 61.5, "success")),
            _result("over-limit", _attempt("primary", 61.6, "success")),
        ),
    )
    fractional = aggregate_batches([fractional_path], slow_threshold_minutes=1.025)
    assert [row["request_id"] for row in cast(list[dict[str, object]], fractional["slow_attempts"])] == ["over-limit"]
    local = cast(dict[str, object], aggregate_batches([local_path])["summary"])
    assert local["batches_valid"] == local["self_result_count"] == 1
    assert local["elapsed_seconds"] == {
        "n": 0,
        "missing": 0,
        "median": None,
        "p90": None,
        "max": None,
        "small_sample": True,
    }


def test_dedup_conflict_and_order_invariance(tmp_path: Path) -> None:
    from tools.agent_runner.batch_stats import aggregate_batches
    from tools.agent_runner.models import BatchResult

    record = _batch("same", _result("request", _attempt("primary", 19.0, "success")))
    original = _write_json(tmp_path / "z.json", record)
    explicit = BatchResult.model_validate_json(json.dumps(record)).model_dump(mode="json")
    duplicate = _write_json(tmp_path / "a.json", {"batch": explicit, "other": "metadata"}, sort_keys=True)
    # Python equality would consider these payloads equal, but they are different JSON values.
    conflicts = [
        _write_json(
            tmp_path / f"conflict-{index}.json",
            _batch("contested", _result("request", _attempt("primary", 21.0, "success", payload={"flag": flag}))),
        )
        for index, flag in enumerate((True, 1))
    ]
    paths = [original, *conflicts, duplicate, f"{tmp_path}/./{original.name}"]
    report = aggregate_batches(paths)
    assert report == aggregate_batches(paths[::-1])
    summary = cast(dict[str, object], report["summary"])
    assert summary["input_files"] == len(paths)
    assert summary["unique_input_files"] == summary["valid_files"] == len(paths) - 1
    assert summary["invalid_files"] == 0
    assert summary["batches_valid"] == summary["attempt_count"] == 1
    assert summary["duplicate_records_collapsed"] == 1
    assert summary["conflicting_run_ids"] == summary["diagnostics_count"] == 1
    assert summary["conflicting_files"] == len(conflicts)
    for section in ("batches", "attempts"):
        rows = cast(list[dict[str, object]], report[section])
        assert [(row["run_id"], row["source_paths"]) for row in rows] == [("same", [str(duplicate), str(original)])]
    assert report["diagnostics"] == [
        {
            "category": "run_id_conflict",
            "paths": list(map(str, conflicts)),
            "run_id": "contested",
            "locations": ["run_id"],
        }
    ]


def test_formats_old_records_mixed_errors_and_sanitized_diagnostics(tmp_path: Path) -> None:
    from tools.agent_runner.batch_stats import aggregate_batches, format_json

    attempt = _attempt("primary", 3.5, "success", work_dir="/runner/checkout", payload={"note": "PRIVATE_PAYLOAD"})
    legacy = _batch("legacy", _result("request", attempt))
    direct = _write_json(tmp_path / "direct.json", legacy)
    wrapped = _write_json(tmp_path / "wrapped.json", {"batch": legacy, "status": "DONE"})
    broken = tmp_path / "broken.json"
    broken.write_text('{\n "batch": PRIVATE_RAW_TEXT}', encoding="utf-8")
    null = _write_json(tmp_path / "null.json", {"batch": None})
    overflow = tmp_path / "overflow.json"
    overflow.write_text('{"batch":{"elapsed_seconds":1e999}}', encoding="utf-8")
    invalid_attempt = {
        **attempt,
        "identity": {"skill_versions": {"PRIVATE_SKILL_KEY": 8}},
        "PRIVATE_ATTEMPT_FIELD": "PRIVATE_ATTEMPT_VALUE",
    }
    invalid = _batch(
        "invalid",
        _result("request", invalid_attempt),
        assignments={"PRIVATE_ASSIGNMENT_KEY!": ["primary"], "model": 1234},
        PRIVATE_FIELD="PRIVATE_VALUE",
    )
    invalid_path = _write_json(tmp_path / "invalid-schema.json", {"batch": invalid})

    report = aggregate_batches([broken, direct, overflow, wrapped, null, invalid_path])
    summary = cast(dict[str, object], report["summary"])
    assert summary["valid_files"] == 2
    assert summary["invalid_files"] == summary["diagnostics_count"] == 4
    attempts = cast(list[dict[str, object]], report["attempts"])
    assert len(attempts) == summary["batches_valid"] == summary["unobserved_model_attempts"] == 1
    assert attempts[0]["elapsed_seconds"] == attempt["elapsed_seconds"]
    assert attempts[0]["source_paths"] == [str(direct), str(wrapped)]
    diagnostics = {
        tuple(cast(list[str], row["paths"])): row for row in cast(list[dict[str, object]], report["diagnostics"])
    }
    assert {paths: row["category"] for paths, row in diagnostics.items()} == {
        (str(broken),): "invalid_json",
        (str(overflow),): "invalid_json",
        (str(null),): "null_batch",
        (str(invalid_path),): "invalid_schema",
    }
    assert diagnostics[str(overflow),]["locations"] == ["batch"]
    assert {
        location.split(":", 1)[0] for location in cast(list[str], diagnostics[str(invalid_path),]["locations"])
    } == {
        "assignments.<key>",
        "results.0.attempts.0.identity.skill_versions.<key>",
        "results.0.attempts.0.<key>",
        "<key>",
    }
    serialized = format_json(report)
    assert json.loads(serialized) == report
    assert "PRIVATE_" not in serialized
