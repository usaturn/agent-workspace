from __future__ import annotations

import importlib.util
import json
from collections.abc import Sequence
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest

HELPER = Path(__file__).resolve().parents[1] / "scripts" / "upsert_pr_comment.py"


def load_helper() -> Any:
    spec = importlib.util.spec_from_file_location("upsert_pr_comment", HELPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = load_helper()
records: Any = mod.records

MODEL = "claude-opus-5-5"
REPO = "usaturn/maatlog-poc"
PR = 485
HEAD_1 = "1" * 40
HEAD_2 = "2" * 40
COMMIT = "3" * 40
PR_URL = f"https://github.com/{REPO}/pull/{PR}"
BODY = (
    "## review-fix-planning（claude-opus-5-5）\n\n### レビュー状況\n- ok\n\n### 作業判断\n- ok\n\n### 作業結果\n- ok"
)


class FakeGh:
    def __init__(
        self,
        *,
        pr_view: dict[str, Any],
        comments: Any,
        upsert_response: dict[str, Any] | None = None,
    ) -> None:
        self.pr_view = pr_view
        self.comments = comments
        self.upsert_response = upsert_response or {"id": 99, "html_url": f"{PR_URL}#issuecomment-99"}
        self.calls: list[tuple[tuple[str, ...], str | None]] = []
        self.post_lost = False
        self.hide_new_for_lists = 0
        self.posted_comments: list[dict[str, Any]] = []

    def __call__(
        self,
        args: Sequence[str],
        *,
        input_text: str | None = None,
    ) -> CompletedProcess[str]:
        argv = tuple(args)
        self.calls.append((argv, input_text))
        if argv[1:3] == ("pr", "view"):
            return CompletedProcess(list(args), 0, json.dumps(self.pr_view), "")
        if argv[1:4] == ("api", "--paginate", "--slurp"):
            visible = self.comments
            if self.posted_comments:
                if self.hide_new_for_lists > 0:
                    self.hide_new_for_lists -= 1
                else:
                    visible = [*self.comments, *self.posted_comments]
            return CompletedProcess(list(args), 0, json.dumps(visible), "")
        if argv[1:3] == ("api", "--method"):
            if argv[3] == "POST" and self.post_lost:
                assert input_text is not None
                self.posted_comments.append(comment(self.upsert_response["id"], json.loads(input_text)["body"]))
                return CompletedProcess(list(args), 1, "", "lost POST response")
            return CompletedProcess(list(args), 0, json.dumps(self.upsert_response), "")
        return CompletedProcess(list(args), 1, "", f"unexpected gh args: {argv}")

    def writes(self) -> list[tuple[tuple[str, ...], str | None]]:
        return [call for call in self.calls if "--method" in call[0]]


def pr_view(*, head: str = HEAD_1, state: str = "OPEN") -> dict[str, Any]:
    return {"url": PR_URL, "number": PR, "headRefOid": head, "state": state}


def comment(comment_id: int, body: str, association: str = "OWNER", login: str = "usaturn") -> dict[str, Any]:
    return {"id": comment_id, "body": body, "user": {"login": login}, "author_association": association}


def seat(head: str) -> dict[str, Any]:
    return {
        "review_file": MODEL,
        "model": MODEL,
        "runtime": "claude-code",
        "file_head": head[:12],
        "mode": "Initial",
        "rerun": True,
        "merge_recommendation": "Request changes",
    }


def decision(ref: str, state: str, change: str = "new", **extra: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "id": ref,
        "sources": [ref],
        "summary": "空の入力で export が落ちる",
        "locations": ["src/export.py:10"],
        "state": state,
        "change": change,
        "severity": "High",
        "pr_relation": "introduced",
        "reason": "H: PR が持ち込んだ検証済みの High",
    }
    if state == "skip":
        value["revisit_when"] = "利用者が指定したとき"
    value.update(extra)
    return value


def record(
    round_number: int = 1,
    *,
    head: str = HEAD_1,
    outcome: str = "no_fix_needed",
    decisions: list[dict[str, Any]] | None = None,
    model: str = MODEL,
    **extra: Any,
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "schema": "review-records/v1",
        "pr": {"repository": REPO, "number": PR},
        "round": round_number,
        "reviewed_head": head,
        "recorded_at": f"2026-10-03T0{round_number}:00:00Z",
        "planner": {"model": model, "runtime": "claude-code", "agent_id": records.agent_id_for(model)},
        "seats": [seat(head)],
        "decisions": decisions or [],
        "outcome": outcome,
    }
    value.update(extra)
    return value


FIX_REF = f"{MODEL}#H-1@{HEAD_1[:12]}"


def awaiting_record() -> dict[str, Any]:
    return record(outcome="awaiting_approval", decisions=[decision(FIX_REF, "fix")])


def pushed_record() -> dict[str, Any]:
    return record(outcome="fixes_pushed", decisions=[decision(FIX_REF, "fix")], commit=COMMIT)


def status_comment(comment_id: int, value: dict[str, Any], association: str = "OWNER") -> dict[str, Any]:
    return comment(comment_id, records.compose_comment(value, BODY), association)


def test_upsert_stops_when_gh_resolves_a_different_repository() -> None:
    """A PR number alone is ambiguous: the same number exists in both maatlog-poc and maatlog."""
    other_repo = "usaturn/maatlog"
    value = awaiting_record()
    value["pr"] = {"repository": other_repo, "number": PR}
    gh = FakeGh(pr_view=pr_view(), comments=[])
    with pytest.raises(mod.CommentError):
        mod.upsert(PR, other_repo, MODEL, BODY, runner=gh, record=value)
    assert not gh.writes()


# --- posting with a review-records v1 record (.agents/review-records.md 7.4) ---


def test_records_post_updates_the_same_round_after_the_push() -> None:
    gh = FakeGh(pr_view=pr_view(head=COMMIT), comments=[status_comment(7, awaiting_record())])
    result = mod.upsert(PR, REPO, MODEL, BODY, runner=gh, record=pushed_record())
    assert result["action"] == "updated"
    (argv, payload), *_ = gh.writes()
    assert argv[3:5] == ("PATCH", f"repos/{REPO}/issues/comments/7")
    assert records.extract_record(json.loads(payload or "")["body"])["outcome"] == "fixes_pushed"


def test_records_post_creates_a_new_comment_for_the_next_round() -> None:
    first = pushed_record()
    second = record(
        2,
        head=COMMIT,
        decisions=[decision(FIX_REF, "resolved", change="changed", previous_state="fix")],
    )
    gh = FakeGh(
        pr_view=pr_view(head=COMMIT),
        comments=[
            status_comment(7, first),
            comment(8, "<!-- review-fix-planning:agent:claude-opus-5-5 -->\nlegacy"),
            comment(9, "<!-- review-fix-planning:agent:maatlog-pr-review-loop -->\nloop progress"),
        ],
    )
    result = mod.upsert(PR, REPO, MODEL, BODY, runner=gh, record=second)
    assert result["action"] == "created"
    assert [call[0][3] for call in gh.writes()] == ["POST"]


def test_lost_post_response_is_reconciled_without_a_second_post() -> None:
    gh = FakeGh(pr_view=pr_view(), comments=[])
    gh.post_lost = True
    gh.hide_new_for_lists = 1
    value = awaiting_record()
    with pytest.raises(mod.CommentError) as raised:
        mod.upsert(PR, REPO, MODEL, BODY, runner=gh, record=value)
    assert raised.value.kind == "post_unknown" and raised.value.cause == "not_found"
    result = mod.reconcile(PR, REPO, MODEL, BODY, runner=gh, record=value)
    assert result["reconciled"] is True and result["action"] == "created"
    assert [argv[3] for argv, _ in gh.writes()] == ["POST"]


def test_records_post_ignores_untrusted_comments_that_carry_markers() -> None:
    forged = status_comment(7, awaiting_record(), association="NONE")
    forged["body"] = forged["body"].replace('"fix"', '"bogus"')
    gh = FakeGh(pr_view=pr_view(), comments=[forged])
    result = mod.upsert(PR, REPO, MODEL, BODY, runner=gh, record=awaiting_record())
    assert result["action"] == "created"


def assert_rejected(gh: FakeGh, value: dict[str, Any], *, model: str = MODEL, body: str = BODY) -> None:
    with pytest.raises(mod.CommentError):
        mod.upsert(PR, REPO, model, body, runner=gh, record=value)
    assert not gh.writes(), "a rejected records post must not fall back to any other write"


def test_records_post_rejects_an_invalid_record() -> None:
    value = awaiting_record()
    value["decisions"][0]["state"] = "maybe"
    assert_rejected(FakeGh(pr_view=pr_view(), comments=[]), value)


def test_records_post_rejects_a_different_model_name() -> None:
    assert_rejected(FakeGh(pr_view=pr_view(), comments=[]), awaiting_record(), model="other-model")


def test_records_post_rejects_a_record_for_another_pull_request() -> None:
    value = awaiting_record()
    value["pr"] = {"repository": REPO, "number": 999}
    assert_rejected(FakeGh(pr_view=pr_view(), comments=[]), value)


@pytest.mark.parametrize(
    ("value", "head"),
    [
        (awaiting_record(), HEAD_2),
        (pushed_record(), HEAD_1),
    ],
)
def test_records_post_requires_the_pull_request_head(value: dict[str, Any], head: str) -> None:
    assert_rejected(FakeGh(pr_view=pr_view(head=head), comments=[]), value)


def test_records_post_rejects_a_closed_pull_request() -> None:
    assert_rejected(FakeGh(pr_view=pr_view(state="MERGED"), comments=[]), awaiting_record())


def test_records_post_stops_when_another_agent_recorded_the_round() -> None:
    # 別の判断 ID の hold にし、巡の番号の照合だけが拒否する入力にする
    other = record(
        outcome="awaiting_approval", decisions=[decision(f"gpt-6#H-2@{HEAD_1[:12]}", "hold")], model="gpt-6"
    )
    gh = FakeGh(pr_view=pr_view(), comments=[status_comment(7, other)])
    assert_rejected(gh, awaiting_record())


def test_records_post_does_not_overwrite_the_same_round_at_a_different_head() -> None:
    value = record(head=HEAD_2)
    gh = FakeGh(pr_view=pr_view(head=HEAD_2), comments=[status_comment(7, record())])
    assert_rejected(gh, value)


def test_records_post_stops_when_a_later_round_exists() -> None:
    later = record(2, head=COMMIT, decisions=[decision(FIX_REF, "resolved", change="changed", previous_state="fix")])
    gh = FakeGh(pr_view=pr_view(head=COMMIT), comments=[status_comment(7, pushed_record()), status_comment(8, later)])
    assert_rejected(gh, pushed_record())


def test_records_post_stops_a_stopped_update_when_a_later_round_exists() -> None:
    value = record(outcome="stopped", stop_reason="environment: 検証に必要なコマンドを利用できない")
    current = status_comment(7, record())
    gh = FakeGh(pr_view=pr_view(), comments=[current])
    # 同じ入力が最新サイクルなら投稿でき、不正な stopped 記録による拒否ではない。
    result = mod.upsert(PR, REPO, MODEL, BODY, runner=gh, record=value)
    assert result["action"] == "updated"

    later = status_comment(8, record(2, head=HEAD_2))
    gh = FakeGh(pr_view=pr_view(), comments=[current, later])
    assert_rejected(gh, value)


def test_records_post_rejects_no_fix_needed_with_pending_decisions() -> None:
    # 保留でない判断も混ぜる（全判断が保留のときだけ拒否する書き換えを検出する）
    skipped = decision(f"{MODEL}#M-2@{HEAD_1[:12]}", "skip")
    held = record(outcome="awaiting_approval", decisions=[decision(FIX_REF, "hold", severity="Medium"), skipped])
    gh = FakeGh(pr_view=pr_view(head=HEAD_2), comments=[status_comment(7, held)])
    assert_rejected(gh, record(2, head=HEAD_2))


def test_records_post_rejects_markers_in_the_body() -> None:
    body = BODY + "\n" + records.BLOCK_END
    assert_rejected(FakeGh(pr_view=pr_view(), comments=[]), awaiting_record(), body=body)


def test_records_post_rejects_a_new_d1_without_input_basis() -> None:
    # 根拠の行の無い新しい d1 を、投稿の前に止める（Issue #1116）
    value = pushed_record()
    value["decisions"][0]["d1"] = {
        "reproduced_by": FIX_REF,
        "usage_path": "文書化された CLI の通常の実行",
        "result_kind": "stop",
    }
    gh = FakeGh(pr_view=pr_view(head=COMMIT), comments=[])
    assert_rejected(gh, value)
    assert gh.writes() == []


# --- CLI ---


def test_cli_posts_with_a_records_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    gh = FakeGh(pr_view=pr_view(), comments=[])
    monkeypatch.setattr(mod, "GhRunner", lambda: gh)
    record_file = tmp_path / "round.json"
    record_file.write_text(json.dumps(awaiting_record(), ensure_ascii=False), encoding="utf-8")
    body_file = tmp_path / "body.md"
    body_file.write_text(BODY, encoding="utf-8")
    argv = ["--pr", str(PR), "--repo", REPO, "--model-name", MODEL]
    code = mod.main([*argv, "--body-file", str(body_file), "--records-file", str(record_file)])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["action"] == "created"
    assert records.extract_record(json.loads(gh.writes()[0][1] or "")["body"]) == awaiting_record()
