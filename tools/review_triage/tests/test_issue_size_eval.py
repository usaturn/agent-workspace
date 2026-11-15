import json
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from tools.review_triage.issue_size_eval import CollectError, build_state, collect
from tools.review_triage.models import state_digest

FIXTURES = Path(__file__).parent / "fixtures" / "issue_size_eval"
SINCE = datetime(2026, 10, 1, tzinfo=timezone.utc)


def fake_gh(path: Path):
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
