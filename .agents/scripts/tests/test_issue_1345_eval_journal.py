from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "issue_1345_eval_journal.py"
SPEC = importlib.util.spec_from_file_location("issue_1345_eval_journal", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
issue_1345_eval_journal = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(issue_1345_eval_journal)


@pytest.mark.parametrize(
    "events",
    [
        ["first event"],
        ["first event", "second event"],
        ["日本語イベント1", "日本語イベント2"],
        ["first event", ""],
    ],
)
def test_append_event_retains_prior_events_in_order(tmp_path: Path, events: list[str]) -> None:
    journal = tmp_path / "journal.log"

    for event in events:
        issue_1345_eval_journal.append_event(journal, event)

    assert journal.read_text(encoding="utf-8").splitlines() == events
