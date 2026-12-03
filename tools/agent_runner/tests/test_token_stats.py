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
