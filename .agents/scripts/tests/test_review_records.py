"""Issue #494: review-records v1 の検査・照合・集約・描画・取り出しと、文書の記入例。"""

from __future__ import annotations

import copy
import importlib.util
import io
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "review_records.py"
SPEC = importlib.util.spec_from_file_location("review_records", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
review_records = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review_records)

HEAD_1 = "25e76f6c513f8083cb229077cde193047be4cf24"
HEAD_2 = "a78ab78d6b329b647864d4c850dc03e612a0f057"
COMMIT_2 = "63c4d79d5298e2d709d6b76b78189f012914612d"
SHA256_HEAD = "0123456789abcdef" * 4
UNSYNCED = "000000000000"


def provenance(agent: str = "self", role: str = "decide") -> dict[str, Any]:
    return {
        "agent_id": agent,
        "role": role,
        "provider": "example-provider",
        "effort": "high",
        "session_id": "example-session",
        "cli_version": "1.2.3",
        "run_id": "example-run",
        "request_id": "example-request",
        "skills": [{"path": ".agents/skills/example/SKILL.md", "sha256": SHA256_HEAD}],
    }


def round_v2() -> dict[str, Any]:
    value = round_one()
    value["schema"] = "review-records/v2"
    value["planner"]["provenance"] = provenance()
    for entry in value["seats"]:
        entry["provenance"] = provenance(entry["model"], "find")
    return value


def seat(name: str, file_head: str, *, rerun: bool = True) -> dict[str, Any]:
    return {
        "review_file": name,
        "model": name,
        "runtime": "codex",
        "file_head": file_head,
        "mode": "Initial",
        "rerun": rerun,
        "merge_recommendation": "Approve",
    }


def decision(decision_id: str, state: str, *, change: str = "new", **extra: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "id": decision_id,
        "sources": [decision_id.split("/")[0]],
        "summary": f"{decision_id} の要約",
        "locations": ["tools/example.py:1"],
        "state": state,
        "change": change,
        "severity": "Medium",
        "pr_relation": "introduced",
        "reason": "理由",
    }
    if state == "skip":
        value["revisit_when"] = "新しい根拠が出たとき"
    if state == "unverified":
        value["unverified_reason"] = "足りない確認"
    value.update(extra)
    return value


def round_one() -> dict[str, Any]:
    return {
        "schema": "review-records/v1",
        "pr": {"repository": "usaturn/maatlog-poc", "number": 484},
        "round": 1,
        "reviewed_head": HEAD_1,
        "recorded_at": "2026-10-01T01:40:13Z",
        "planner": {"model": "claude-opus-5-5", "runtime": "claude-code", "agent_id": "claude-opus-5-5"},
        "seats": [seat("Grok-4.7", "25e76f6c513f"), seat("qwen3.8-max", "25e76f6c513f")],
        "decisions": [
            decision("Grok-4.7#M-1@25e76f6c513f", "fix"),
            decision("Grok-4.7#M-2@25e76f6c513f", "skip"),
            decision("Grok-4.7#L-1@25e76f6c513f/b", "skip", severity="Low"),
        ],
        "outcome": "fixes_pushed",
        "commit": HEAD_2,
    }


def round_two() -> dict[str, Any]:
    d1 = {
        "reproduced_by": "claude-opus-5-5#M-1@a78ab78d6b32",
        "usage_path": "herdr-pr-review <公開側 PR> --loop の検証",
        "result_kind": "stop",
    }
    return {
        "schema": "review-records/v1",
        "pr": {"repository": "usaturn/maatlog-poc", "number": 484},
        "round": 2,
        "reviewed_head": HEAD_2,
        "recorded_at": "2026-10-01T02:25:26Z",
        "planner": {"model": "claude-opus-5-5", "runtime": "claude-code", "agent_id": "claude-opus-5-5"},
        "seats": [seat("claude-opus-5-5", "a78ab78d6b32"), seat("qwen3.8-max", "25e76f6c513f", rerun=False)],
        "decisions": [
            decision("claude-opus-5-5#M-1@a78ab78d6b32", "fix", d1=d1),
            decision("Grok-4.7#M-1@25e76f6c513f", "resolved", change="changed", previous_state="fix"),
            decision("Grok-4.7#M-2@25e76f6c513f", "skip", change="inherited"),
        ],
        "outcome": "fixes_pushed",
        "commit": COMMIT_2,
    }


def finished_round() -> dict[str, Any]:
    """修正不要で終える 1 巡目の記録（finalize.py がマージに進む形）。"""
    record = round_one()
    record["decisions"][0]["state"] = "resolved"
    record["outcome"] = "no_fix_needed"
    del record["commit"]
    return record


def problems_of(call: Callable[[], object]) -> tuple[str, ...]:
    try:
        call()
    except review_records.RecordError as error:
        return tuple(error.problems)
    raise AssertionError("RecordError was not raised")


def where(problems: tuple[str, ...]) -> set[str]:
    """問題の場所（': ' の前）の集合。文言は照合しない。"""
    return {problem.split(": ", 1)[0] for problem in problems}


# --- v2 の実行識別情報（stats の採用の照合が読む） ---------------------------------------------------------


def test_v2_record_rejects_a_seat_without_a_session_id() -> None:
    value = round_v2()
    del value["seats"][0]["provenance"]["session_id"]
    assert where(problems_of(lambda: review_records.validate_record(value))) == {"seats[0].provenance.session_id"}


@pytest.mark.parametrize("bad", [None, ""], ids=["null", "blank"])
def test_v2_record_rejects_unusable_session_identity(bad: object) -> None:
    value = round_v2()
    value["seats"][0]["provenance"]["session_id"] = bad
    assert where(problems_of(lambda: review_records.validate_record(value))) == {"seats[0].provenance.session_id"}


def test_v2_record_rejects_duplicate_skill_paths() -> None:
    value = round_v2()
    skills = value["seats"][0]["provenance"]["skills"]
    skills.append(copy.deepcopy(skills[0]))
    assert where(problems_of(lambda: review_records.validate_record(value))) == {"seats[0].provenance.skills[1].path"}


# --- no_fix_needed で finalize.py がマージに進む前の検査 ----------------------------------------------------


def test_finished_round_needs_a_reviewer_seat() -> None:
    record = finished_round()
    record["seats"] = []
    assert where(problems_of(lambda: review_records.validate_record(record))) == {"seats"}


def test_finished_round_needs_a_review_of_the_reviewed_head() -> None:
    record = finished_round()
    for entry in record["seats"]:
        entry["file_head"] = UNSYNCED
        entry["rerun"] = False
    assert where(problems_of(lambda: review_records.validate_record(record))) == {"seats"}


def test_finished_round_rejects_a_stale_review_claimed_as_rerun() -> None:
    record = finished_round()
    for entry in record["seats"]:
        entry["file_head"] = UNSYNCED
    assert where(problems_of(lambda: review_records.validate_record(record))) == {"seats[0].rerun", "seats[1].rerun"}


def test_finished_round_rejects_a_misspelled_state() -> None:
    record = finished_round()
    record["decisions"][0]["state"] = "Fix"
    assert where(problems_of(lambda: review_records.validate_record(record))) == {"decisions[0].state"}


def test_duplicate_decision_ids_are_rejected() -> None:
    record = round_one()
    record["decisions"].append(copy.deepcopy(record["decisions"][2]))
    assert where(problems_of(lambda: review_records.validate_record(record))) == {"decisions"}


# --- fold -----------------------------------------------------------------------------------------------


def prior_after_round_one() -> dict[str, Any]:
    return review_records.fold([(101, review_records.validate_record(round_one()))])


def test_fold_keeps_the_latest_state_merged_sources_and_planner_models() -> None:
    first = review_records.validate_record(round_one())
    second_record = round_two()
    second_record["planner"] = {"model": "gpt-6-sol", "runtime": "codex", "agent_id": "gpt-6-sol"}
    second_record["decisions"][2]["sources"] = ["Grok-4.7#M-2@25e76f6c513f", "SWE-2-Max#M-3@a78ab78d6b32"]
    second = review_records.validate_record(second_record)
    state = review_records.fold([(202, second), (101, first)])
    decisions = {entry["id"]: entry for entry in state["decisions"]}
    assert [entry["id"] for entry in state["decisions"]] == [
        "Grok-4.7#M-1@25e76f6c513f",
        "Grok-4.7#M-2@25e76f6c513f",
        "Grok-4.7#L-1@25e76f6c513f/b",
        "claude-opus-5-5#M-1@a78ab78d6b32",
    ]
    assert decisions["Grok-4.7#M-1@25e76f6c513f"]["state"] == "resolved"
    assert decisions["Grok-4.7#M-2@25e76f6c513f"]["sources"] == [
        "Grok-4.7#M-2@25e76f6c513f",
        "SWE-2-Max#M-3@a78ab78d6b32",
    ]
    history = decisions["Grok-4.7#M-2@25e76f6c513f"]["history"]
    assert [(item["planner_model"], item["outcome"]) for item in history] == [
        ("claude-opus-5-5", "fixes_pushed"),
        ("gpt-6-sol", "fixes_pushed"),
    ]
    assert decisions["Grok-4.7#L-1@25e76f6c513f/b"]["history"][0]["comment_id"] == 101
    assert [(entry["round"], entry["comment_id"], entry["commit"]) for entry in state["rounds"]] == [
        (1, 101, HEAD_2),
        (2, 202, COMMIT_2),
    ]
    assert state["pr"] == round_one()["pr"]


def test_fold_keeps_split_decisions_apart() -> None:
    record = round_one()
    record["decisions"].append(decision("Grok-4.7#L-1@25e76f6c513f/a", "resolved", severity="Low"))
    state = review_records.fold([(101, review_records.validate_record(record))])
    decisions = {entry["id"]: entry for entry in state["decisions"]}
    assert decisions["Grok-4.7#L-1@25e76f6c513f/a"]["state"] == "resolved"
    assert decisions["Grok-4.7#L-1@25e76f6c513f/b"]["state"] == "skip"
    assert decisions["Grok-4.7#L-1@25e76f6c513f/a"]["sources"] == ["Grok-4.7#L-1@25e76f6c513f"]


# --- check_against ----------------------------------------------------------------------------------------


def test_check_against_keeps_the_earlier_state_of_an_inherited_decision() -> None:
    record = round_two()
    record["decisions"][1] = decision("Grok-4.7#M-1@25e76f6c513f", "skip", change="inherited")
    checked = review_records.validate_record(record)
    assert where(problems_of(lambda: review_records.check_against(checked, prior_after_round_one()))) == {
        "decisions[1].state"
    }


def test_check_against_rejects_finishing_with_an_earlier_hold() -> None:
    first = round_one()
    first["decisions"][1]["state"] = "hold"
    del first["decisions"][1]["revisit_when"]
    prior = review_records.fold([(101, review_records.validate_record(first))])
    record = round_two()
    record["decisions"] = [decision("Grok-4.7#M-1@25e76f6c513f", "resolved", change="changed", previous_state="fix")]
    record["outcome"] = "no_fix_needed"
    del record["commit"]
    checked = review_records.validate_record(record)
    assert where(problems_of(lambda: review_records.check_against(checked, prior))) == {"outcome"}


# --- 状況コメント -------------------------------------------------------------------------------------------


HUMAN_PART = "\n".join(["## review-fix-planning（claude-opus-5-5）", "", "### レビュー状況", "", "- 分類: 例"])
LOOP_COMMENT = "<!-- review-fix-planning:agent:maatlog-pr-review-loop -->\nPR review fix loop: round 1"


def status_body(record: dict[str, Any]) -> str:
    return review_records.compose_comment(record, HUMAN_PART)


def comment(comment_id: int, body: str, *, association: str = "OWNER") -> dict[str, Any]:
    return {"id": comment_id, "body": body, "author": "usaturn", "author_association": association}


def api_comment(comment_id: int, body: str, *, association: str = "OWNER") -> dict[str, Any]:
    return {"id": comment_id, "body": body, "user": {"login": "usaturn"}, "author_association": association}


@pytest.mark.parametrize("marker", [review_records.BLOCK_START, review_records.BLOCK_END], ids=["start", "end"])
def test_compose_comment_rejects_a_records_block_marker_in_the_body(marker: str) -> None:
    # 投稿の後で、このコメントを読むたびに extract_record が 2 つ目の目印で止まる
    with pytest.raises(review_records.RecordError):
        review_records.compose_comment(round_one(), HUMAN_PART + "\n" + marker)


def test_collect_records_reads_trusted_round_status_comments_only() -> None:
    first = review_records.validate_record(round_one())
    second = review_records.validate_record(round_two())
    forged = round_two()
    forged["decisions"][0] = decision("claude-opus-5-5#M-1@a78ab78d6b32", "skip")
    forged["outcome"] = "no_fix_needed"
    del forged["commit"]
    comments = [
        comment(101, status_body(first)),
        comment(150, "普通のコメント"),
        comment(160, f"文書の例を引用する: {review_records.BLOCK_START}"),
        comment(170, LOOP_COMMENT),
        comment(180, status_body(review_records.validate_record(forged)), association="NONE"),
        comment(202, status_body(second)),
    ]
    records, ignored = review_records.collect_records(comments)
    assert records == [(101, first), (202, second)]
    assert [entry["comment_id"] for entry in ignored] == [160, 180]
    assert review_records.collect_records(comments, exclude_comment_ids=[202])[0] == [(101, first)]


def test_collect_records_reads_a_status_comment_with_crlf_line_endings() -> None:
    # GitHub の画面で編集したコメントは CRLF で返る
    first = review_records.validate_record(round_one())
    records, _ = review_records.collect_records([comment(101, status_body(first).replace("\n", "\r\n"))])
    assert records == [(101, first)]


def test_collect_records_names_every_broken_comment() -> None:
    record = round_one()
    record["decisions"][0]["summary"] = "BROKEN-SUMMARY"
    body = status_body(review_records.validate_record(record))
    markers = body.split("\n")[:2]
    comments = [
        comment(7, body.replace("BROKEN-SUMMARY", " ")),
        comment(9, "\n".join([*markers, "本文だけで、記録のブロックが無い"])),
    ]
    problems = problems_of(lambda: review_records.collect_records(comments))
    assert where(problems) == {"comment 7", "comment 9"}


OTHER_PLANNER: dict[str, Any] = {"model": "gpt-6-sol", "runtime": "codex", "agent_id": "gpt-6-sol"}


@pytest.mark.parametrize(
    ("line", "marker"),
    [
        (0, status_body({**round_one(), "planner": OTHER_PLANNER}).split("\n")[0]),
        (1, review_records.round_marker(3, HEAD_1)),
        (1, review_records.round_marker(1, HEAD_2)),
    ],
    ids=["agent", "round", "head"],
)
def test_collect_records_rejects_markers_that_disagree_with_the_record(line: int, marker: str) -> None:
    lines = status_body(review_records.validate_record(round_one())).split("\n")
    lines[line] = marker
    problems = problems_of(lambda: review_records.collect_records([comment(7, "\n".join(lines))]))
    assert where(problems) == {"comment 7"}


def test_cli_fold_prints_the_current_state(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    body = status_body(review_records.validate_record(round_one()))
    pages = [[api_comment(101, body), api_comment(150, "普通のコメント")]]
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(pages, ensure_ascii=False)))
    assert review_records.main(["fold", "--repo", "usaturn/maatlog-poc", "--pr", "484"]) == 0
    state = json.loads(capsys.readouterr().out)
    assert [entry["id"] for entry in state["decisions"]] == [
        "Grok-4.7#M-1@25e76f6c513f",
        "Grok-4.7#M-2@25e76f6c513f",
        "Grok-4.7#L-1@25e76f6c513f/b",
    ]
    assert state["rounds"][0]["comment_id"] == 101


def test_cli_fold_reports_records_of_another_pull_request(monkeypatch: pytest.MonkeyPatch) -> None:
    body = status_body(review_records.validate_record(round_one()))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps([[api_comment(101, body)]], ensure_ascii=False)))
    assert review_records.main(["fold", "--repo", "usaturn/maatlog", "--pr", "484"]) == 65


# --- 形式の文書の記入例 -----------------------------------------------------------------------------------


DOCUMENT = Path(__file__).resolve().parents[2] / "review-records.md"
EXAMPLE = re.compile(
    r"<!-- review-records:example (?P<name>[a-z0-9-]+) -->\n"
    r"(?P<fence>`{3,})[a-z]*\n(?P<body>.*?)\n(?P=fence)\n",
    re.DOTALL,
)
FINDINGS_SPEC = importlib.util.spec_from_file_location("review_findings", SCRIPT.with_name("review_findings.py"))
assert FINDINGS_SPEC is not None and FINDINGS_SPEC.loader is not None
review_findings = importlib.util.module_from_spec(FINDINGS_SPEC)
FINDINGS_SPEC.loader.exec_module(review_findings)


def document_examples() -> dict[str, str]:
    text = DOCUMENT.read_text(encoding="utf-8")
    return {match["name"]: match["body"] for match in EXAMPLE.finditer(text)}


def test_document_finding_example_is_read_by_from_markdown() -> None:
    # 4.2 節の記入例を、レビューファイルの読み取り（review_findings.py from-markdown）にかける。
    # 重大度の節はレビューファイルにあり記入例には無いので、テストで足す。
    value = review_findings.candidates_from_markdown(
        "## Medium\n\n" + document_examples()["finding"] + "\n",
        review_file="claude-opus-5-5.md",
        repository="usaturn/maatlog-poc",
        number=900,
        model="claude-opus-5-5",
        runtime="claude-code",
    )
    (finding,) = value["findings"]
    assert "confidence" in finding
    assert finding["detected_head"] != "unknown"
    assert finding["locations"] != ["不明"]
