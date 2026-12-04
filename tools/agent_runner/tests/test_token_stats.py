import json
from pathlib import Path

import pytest

from tools.agent_runner import token_stats


@pytest.mark.parametrize(
    "record",
    [
        {
            "planning": None,
            "review": {
                "mode": "run",
                "output_dir": "/x",
                "started_at": "2026-12-03T00:00:00Z",
                "batch": None,
            },
        },
        {
            "state": "planning",
            "planning": None,
            "review": {"mode": "reuse", "output_dir": None, "started_at": None, "batch": None},
        },
    ],
    ids=["missing-review-batch", "interrupted-planning"],
)
def test_a_cycle_with_unknown_attempts_stops_the_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], record: dict[str, object]
) -> None:
    path = tmp_path / "cycle-1.json"
    path.write_text(json.dumps(record), encoding="utf-8")

    assert token_stats.main(["--stage", "loop", str(path)]) == 2
    assert capsys.readouterr().out == ""


def test_a_review_closed_before_launch_counts_no_attempts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    closed = tmp_path / "closed" / "review.json"
    closed.parent.mkdir()
    closed.write_text(json.dumps({"mode": "external", "batch": None}), encoding="utf-8")
    close = closed.with_name("close.json")
    close.write_text(json.dumps({"check": {"evidence": "not_launched"}}), encoding="utf-8")

    measured = tmp_path / "measured" / "review.json"
    measured.parent.mkdir()
    usage = {"input_tokens": 17, "output_tokens": 5}
    batch = {
        "run_id": "measured",
        "state": "success",
        "assignments": {"review": ["a"]},
        "results": [
            {
                "request_id": "review-1",
                "role": "review",
                "requested_agent": "a",
                "actual_agent": "a",
                "state": "success",
                "attempts": [
                    {
                        "agent_id": "a",
                        "state": "success",
                        "elapsed_seconds": 1,
                        "stop_confirmed": True,
                        "token_usage": usage,
                    }
                ],
            }
        ],
        "outside_changes": [],
        "elapsed_seconds": 1,
        "artifact_dir": str(measured.parent),
    }
    measured.write_text(json.dumps({"mode": "external", "batch": batch}), encoding="utf-8")
    args = ["--stage", "review", str(closed), str(measured)]

    assert token_stats.main(args) == 0
    stage = json.loads(capsys.readouterr().out)["stages"][0]
    assert stage["attempts"] == 1
    assert stage["input_tokens"]["sum"] == usage["input_tokens"]

    close.write_text(json.dumps({"check": {"evidence": "boot_changed"}}), encoding="utf-8")
    assert token_stats.main(args) == 2
