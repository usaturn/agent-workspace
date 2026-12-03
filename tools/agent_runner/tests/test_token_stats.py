import json
from pathlib import Path

import pytest

from tools.agent_runner import token_stats


def test_a_review_started_without_a_batch_stops_the_count(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "cycle-1.json"
    path.write_text(
        json.dumps(
            {
                "planning": None,
                "review": {
                    "mode": "run",
                    "output_dir": "/x",
                    "started_at": "2026-12-03T00:00:00Z",
                    "batch": None,
                },
            }
        ),
        encoding="utf-8",
    )

    assert token_stats.main(["--stage", "loop", str(path)]) == 2
    assert capsys.readouterr().out == ""
