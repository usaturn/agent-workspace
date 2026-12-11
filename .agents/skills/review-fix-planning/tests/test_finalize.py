"""PR最終化の順序と未完了判定。GitHubへの書込みはfake ghだけで行う。"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest

from tools.test_support.registry import write_registry
from tools.workspace import Registry, load_registry

HELPER = Path(__file__).resolve().parents[1] / "scripts/finalize.py"
SPEC = importlib.util.spec_from_file_location("planning_finalize", HELPER)
assert SPEC is not None and SPEC.loader is not None
mod: Any = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

REPO = "usaturn/maatlog-poc"
HEAD = "1" * 40
PR = 900


def record() -> dict[str, Any]:
    return {
        "schema": "review-records/v1",
        "pr": {"repository": REPO, "number": PR},
        "round": 1,
        "reviewed_head": HEAD,
        "recorded_at": "2026-10-08T06:00:00Z",
        "planner": {"model": "fixture", "runtime": "pi", "agent_id": "fixture"},
        "seats": [
            {
                "review_file": "fixture",
                "model": "fixture",
                "runtime": "pi",
                "file_head": HEAD[:12],
                "mode": "Initial",
                "rerun": True,
                "merge_recommendation": "Approve",
            }
        ],
        "decisions": [],
        "outcome": "no_fix_needed",
    }


def checks() -> dict[str, Any]:
    return {"head": HEAD, "commands": [{"argv": ["./scripts/ci/verify-devenv.sh"], "exit_code": 0}]}


PUBLIC = "usaturn/maatlog"
GREEN = {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}
FAILED = {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "FAILURE"}
RUNNING = {"__typename": "CheckRun", "status": "IN_PROGRESS", "conclusion": None}


def public_record() -> dict[str, Any]:
    value = record()
    value["pr"]["repository"] = PUBLIC
    return value


def status_comment(value: dict[str, Any]) -> dict[str, Any]:
    """helperが投稿するのと同じ形の、このサイクルの状況コメント。"""
    body = mod.poster.records.compose_comment(value, "状況")
    return {"id": 99, "body": body, "author_association": "OWNER", "user": {"login": "usaturn"}}


class FakeGh:
    def __init__(self, *, state: str = "OPEN", repo: str = REPO) -> None:
        self.repo = repo
        self.view: dict[str, Any] = {
            "url": f"https://github.com/{repo}/pull/{PR}",
            "number": PR,
            "headRefOid": HEAD,
            "state": state,
            "isDraft": False,
            "mergeable": "MERGEABLE",
            "mergedAt": "2026-10-08T06:05:00Z" if state == "MERGED" else None,
            "statusCheckRollup": [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}],
            "closingIssuesReferences": [{"number": 901, "url": f"https://github.com/{repo}/issues/901"}],
        }
        self.calls: list[tuple[str, ...]] = []
        self.comments: list[dict[str, Any]] = []
        self.issue_state = "OPEN"
        self.post_fails = False
        self.unknown_after_post = False
        self.issue_fails = False
        self.close_races_auto_close = False
        self.merge_stays_open = False
        self.list_fails = False
        self.list_fail_once = False

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> CompletedProcess[str]:
        argv = tuple(args)
        self.calls.append(argv)
        value: Any = None
        code = 0
        if argv[1:3] == ("pr", "view"):
            value = self.view
        elif argv[1:4] == ("api", "--paginate", "--slurp"):
            code = 1 if self.list_fails or self.list_fail_once else 0
            self.list_fail_once = False
            value = self.comments
        elif argv[1:3] == ("api", "--method"):
            if self.post_fails:
                code = 1
            else:
                assert input_text is not None
                body = json.loads(input_text)["body"]
                self.comments = [{"id": 99, "body": body, "author_association": "OWNER", "user": {"login": "usaturn"}}]
                value = {"id": 99, "html_url": self.view["url"] + "#issuecomment-99"}
                if self.unknown_after_post:
                    self.view["mergeable"] = "UNKNOWN"
        elif argv[1] == "api" and argv[2].startswith(f"repos/{self.repo}/git/ref/heads/"):
            value = {"object": {"sha": "3" * 40}}
        elif argv[1] == "api" and argv[2].startswith(f"repos/{self.repo}/compare/"):
            value = {"status": "identical"}
        elif argv[1:3] == ("pr", "merge"):
            if not self.merge_stays_open:
                self.view.update(state="MERGED", mergedAt="2026-10-08T06:05:00Z", mergeCommit={"oid": "2" * 40})
            value = {}
        elif argv[1:3] == ("issue", "view"):
            value = {"url": f"https://github.com/{self.repo}/issues/901", "number": 901, "state": self.issue_state}
        elif argv[1:3] == ("issue", "close"):
            if self.close_races_auto_close:
                # GitHub の自動 close が先に入り、close の要求自体は失敗した状態。
                self.issue_state = "CLOSED"
                code = 1
            elif self.issue_fails:
                code = 1
            else:
                self.issue_state = "CLOSED"
            value = {}
        else:
            raise AssertionError(argv)
        return CompletedProcess(list(args), code, json.dumps(copy.deepcopy(value)), "fake failure" if code else "")

    def writes(self) -> list[tuple[str, ...]]:
        return [
            call for call in self.calls if "--method" in call or call[1:3] in (("pr", "merge"), ("issue", "close"))
        ]


def test_no_fix_result_requires_post_merge_confirmation_and_issue_update() -> None:
    gh = FakeGh()
    result = mod.finalize(record(), "## マージ前の状況\n検証済み。追加修正なし。最終化を開始。", checks(), runner=gh)
    assert result["outcome"] == "no_fix_needed" and result["issues"] == [901]
    post, merge, issue = gh.writes()
    assert "POST" in post
    assert merge[merge.index("--match-head-commit") + 1] == HEAD
    assert not {"--admin", "--auto", "--delete-branch"} & set(merge)
    assert issue[1:3] == ("issue", "close")
    assert gh.calls[-1][1:3] == ("issue", "view")


def test_close_failure_after_concurrent_auto_close_completes() -> None:
    gh = FakeGh()
    gh.close_races_auto_close = True
    result = mod.finalize(record(), "## マージ前の状況\n検証済み。追加修正なし。最終化を開始。", checks(), runner=gh)

    assert result["outcome"] == "no_fix_needed"
    assert result["merged"] is True
    assert result["issues"] == [901]
    assert "stop_reason" not in result
    assert gh.calls[-1][1:3] == ("issue", "view")


@pytest.mark.parametrize("mutation", ["head", "missing", "failed"])
def test_missing_or_wrong_verification_stops_before_network(mutation: str) -> None:
    evidence = checks()
    if mutation == "head":
        evidence["head"] = "2" * 40
    elif mutation == "missing":
        evidence["commands"] = []
    else:
        evidence["commands"][0]["exit_code"] = 1
    gh = FakeGh()
    result = mod.finalize(record(), "状況", evidence, runner=gh)
    assert result["outcome"] == "stopped" and gh.calls == []


@pytest.mark.parametrize(
    ("key", "value", "blocked_by"),
    [("isDraft", True, "draft"), ("mergeable", "CONFLICTING", "base_conflict")],
)
def test_invalid_pr_state_does_not_post_or_merge(key: str, value: object, blocked_by: str) -> None:
    gh = FakeGh()
    gh.view[key] = value
    result = mod.finalize(record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped" and "wait_for" not in result
    assert result["blocked_by"] == blocked_by
    assert gh.writes() == []


@pytest.mark.parametrize(
    "rollup",
    [
        [RUNNING],
        [{"__typename": "StatusContext", "state": "PENDING"}],
        [GREEN, RUNNING],
    ],
)
def test_public_ci_still_running_waits_and_the_rerun_finalizes(rollup: list[Any]) -> None:
    gh = FakeGh(repo=PUBLIC)
    gh.view["statusCheckRollup"] = rollup
    first = mod.finalize(public_record(), "状況", checks(), runner=gh)
    assert first["outcome"] == "stopped" and first["wait_for"] == "ci"
    assert first["stop_reason"].startswith("external:") and gh.writes() == []
    gh.view["statusCheckRollup"] = [GREEN]
    second = mod.finalize(public_record(), "状況", checks(), runner=gh)
    assert second["outcome"] == "no_fix_needed" and "wait_for" not in second
    assert [call[1:3] for call in gh.writes()] == [("api", "--method"), ("pr", "merge"), ("issue", "close")]


@pytest.mark.parametrize(
    "rollup",
    [
        [],
        [RUNNING, FAILED],
        [{"__typename": "StatusContext", "state": "ERROR"}],
    ],
)
def test_public_ci_failure_or_absence_stops_without_waiting(rollup: list[Any]) -> None:
    gh = FakeGh(repo=PUBLIC)
    gh.view["statusCheckRollup"] = rollup
    result = mod.finalize(public_record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped" and "wait_for" not in result
    assert gh.writes() == []


def test_wait_limit_before_merge_stops_without_merging() -> None:
    gh = FakeGh()
    gh.unknown_after_post = True
    elapsed = [0.0]

    def sleep(seconds: float) -> None:
        elapsed[0] += seconds

    result = mod.finalize(
        record(), "状況", checks(), runner=gh, wait_seconds=60, sleep=sleep, clock=lambda: elapsed[0], now=lambda: 0.0
    )
    assert result["outcome"] == "stopped" and result["wait_for"] == "mergeable"
    assert result["wait"]["exhausted"] is True and result["comment"]["comment_id"] == 99
    assert all(call[1:3] != ("pr", "merge") for call in gh.calls)
    assert sum(1 for call in gh.calls if "--method" in call) == 1


def test_posted_record_changed_during_wait_stops_before_merge() -> None:
    gh = FakeGh()
    gh.unknown_after_post = True
    value = record()
    changed = {**value, "outcome": "stopped", "stop_reason": "external: 別の判断を記録した"}
    elapsed = 0.0

    def sleep(seconds: float) -> None:
        nonlocal elapsed
        elapsed += seconds
        gh.comments[0]["body"] = status_comment(changed)["body"]
        gh.view["mergeable"] = "MERGEABLE"

    result = mod.finalize(value, "状況", checks(), runner=gh, wait_seconds=60, sleep=sleep, clock=lambda: elapsed)

    assert [call[1:4] for call in gh.writes()] == [("api", "--method", "POST")]
    assert result["outcome"] == "stopped" and result["merged"] is False
    assert result["blocked_by"] == "record_changed"


def test_foreign_closing_issue_after_wait_stops_before_merge() -> None:
    gh = FakeGh()
    gh.unknown_after_post = True
    elapsed = 0.0

    def sleep(seconds: float) -> None:
        nonlocal elapsed
        elapsed += seconds
        gh.view["mergeable"] = "MERGEABLE"
        gh.view["closingIssuesReferences"] = [{"number": 901, "url": "https://github.com/other/repo/issues/901"}]

    result = mod.finalize(record(), "状況", checks(), runner=gh, wait_seconds=60, sleep=sleep, clock=lambda: elapsed)

    assert [call[1:4] for call in gh.writes()] == [("api", "--method", "POST")]
    assert result["outcome"] == "stopped" and result["merged"] is False
    assert result["comment"]["comment_id"] == gh.comments[0]["id"]


def test_comment_rejection_cannot_be_bypassed_with_manual_post() -> None:
    gh = FakeGh()
    gh.post_fails = True
    result = mod.finalize(record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped"
    assert len(gh.writes()) == 1


def test_lost_post_response_with_conflicting_round_does_not_merge() -> None:
    value = record()
    conflicting = record()
    conflicting.update(outcome="stopped", stop_reason="external: 別の判断を記録した")

    class LostPostResponse(FakeGh):
        def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> CompletedProcess[str]:
            response = super().__call__(args, input_text=input_text)
            if tuple(args[1:4]) == ("api", "--method", "POST"):
                self.comments.append({**status_comment(conflicting), "id": 100})
                return CompletedProcess(response.args, 1, "", "lost POST response")
            return response

    gh = LostPostResponse()
    result = mod.finalize(value, "状況", checks(), runner=gh)

    assert [call[1:4] for call in gh.writes()] == [("api", "--method", "POST")]
    assert result["outcome"] == "stopped"


def no_sleep(_seconds: float) -> None:
    """待機を実時間で行わない。"""


class LaggingListGh(FakeGh):
    """POST は届くが応答のデコードに失敗し、一覧には反映されない（GitHub の反映の遅れ）。"""

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> CompletedProcess[str]:
        argv = tuple(args)
        if argv[1:4] == ("api", "--method", "POST"):
            self.calls.append(argv)
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        return super().__call__(args, input_text=input_text)


def test_retry_after_a_lost_post_with_a_lagging_list_does_not_post_twice(tmp_path: Path) -> None:
    attempts = tmp_path / "cycle-1.finalize.json.attempts.json"
    markdown = "### 状況\n最終化の確認\n改行を含む日本語の本文"
    gh = LaggingListGh()

    first = mod.finalize(record(), markdown, checks(), runner=gh, sleep=no_sleep, attempts_path=attempts)
    second = mod.finalize(record(), markdown, checks(), runner=gh, sleep=no_sleep, attempts_path=attempts)

    assert first["rejection"]["scope"] == "recovery_required"
    posts = [call for call in gh.calls if call[1:4] == ("api", "--method", "POST")]
    assert len(posts) == 1
    for result in (first, second):
        assert result["outcome"] == "stopped"
        assert result["blocked_by"] == "record_unconfirmed"
    assert [call for call in gh.writes() if call[1:3] == ("pr", "merge")] == []


class MergedAfterPostGh(FakeGh):
    """投稿の後に外部でマージされ、以降の pr view が失敗する。やり直しでは古い OPEN を返す。"""

    def __init__(self) -> None:
        super().__init__()
        self.posted = False
        self.merge_observed = False
        self.stale_open = False

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> CompletedProcess[str]:
        argv = tuple(args)
        if argv[1:3] == ("pr", "view") and self.posted:
            self.calls.append(argv)
            if self.stale_open:
                view = {**self.view, "state": "OPEN", "mergedAt": None}
            elif not self.merge_observed:
                self.merge_observed = True
                self.view.update(state="MERGED", mergedAt="2026-10-08T06:05:00Z")
                view = self.view
            else:
                return CompletedProcess(list(args), 1, "", "fake read failure")
            return CompletedProcess(list(args), 0, json.dumps(copy.deepcopy(view)), "")
        response = super().__call__(args, input_text=input_text)
        if argv[1:4] == ("api", "--method", "POST"):
            self.posted = True
        return response


def test_retry_after_observed_merge_with_stale_open_sends_no_write(tmp_path: Path) -> None:
    attempts = tmp_path / "cycle-1.finalize.json.attempts.json"
    markdown = "### 状況\n最終化の確認\n改行を含む日本語の本文"
    gh = MergedAfterPostGh()

    first = mod.finalize(record(), markdown, checks(), runner=gh, sleep=no_sleep, attempts_path=attempts)
    assert first["outcome"] == "stopped" and first["blocked_by"] == "merge_unconfirmed"
    assert first["merged"] is True

    gh.stale_open = True
    gh.calls.clear()
    mod.finalize(record(), markdown, checks(), runner=gh, sleep=no_sleep, attempts_path=attempts)

    assert gh.writes() == []


def test_attempt_save_failure_stops_as_operation_without_writes(tmp_path: Path) -> None:
    # 試行の記録を保存できない停止は、投稿・マージを送っていないので不確かさ（recovery_required）にしない。
    attempts = tmp_path / "missing" / "result.json.attempts.json"
    gh = FakeGh()
    result = mod.finalize(record(), "状況", checks(), runner=gh, attempts_path=attempts)
    assert result["outcome"] == "stopped"
    assert gh.writes() == []
    assert result["rejection"]["scope"] == "operation"


def test_empty_body_stop_with_attempts_file_is_recovery_required(tmp_path: Path) -> None:
    # この呼び出しが書き込む前の停止（本文が空）でも、結果パスの隣に試行の記録のファイルがあれば不確かさとして扱う。
    attempts = tmp_path / "result.json.attempts.json"
    attempts.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "repository": REPO,
                "pr": PR,
                "round": 1,
                "reviewed_head": HEAD,
                "post": {"body_sha256": "0" * 64, "at": 0},
                "merge": None,
            }
        ),
        encoding="utf-8",
    )
    gh = FakeGh()
    result = mod.finalize(record(), "", checks(), runner=gh, attempts_path=attempts)
    assert result["outcome"] == "stopped"
    assert gh.writes() == []
    assert result["rejection"]["scope"] == "recovery_required"


class FaultyGh(FakeGh):
    """指定した番号の gh 呼び出しを 1 回だけ失敗させる。lose_response なら操作は届き、応答だけが失われる。"""

    fail_at = -1
    lose_response = False

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> CompletedProcess[str]:
        argv = tuple(args)
        if len(self.calls) == self.fail_at:
            if self.lose_response:
                super().__call__(args, input_text=input_text)
            else:
                self.calls.append(argv)
            return CompletedProcess(list(args), 1, "", "fake failure")
        if argv[1:3] == ("pr", "merge"):
            assert self.view["state"] == "OPEN", "マージ済みの PR にマージを重ねた"
        return super().__call__(args, input_text=input_text)


def test_transient_failure_at_any_gh_call_names_a_next_operation_and_the_rerun_completes_once() -> None:
    healthy = FakeGh()
    assert mod.finalize(record(), "状況", checks(), runner=healthy)["outcome"] == "no_fix_needed"
    for index in range(len(healthy.calls)):
        for lose_response in (False, True):
            gh = FaultyGh()
            gh.fail_at, gh.lose_response = index, lose_response
            where = (index, healthy.calls[index][1:3], lose_response)
            result = mod.finalize(record(), "状況", checks(), runner=gh, sleep=no_sleep)
            if result["outcome"] == "stopped":
                assert result["rejection"]["next_operations"], where
                if gh.writes() or result["merged"]:
                    assert (
                        result.get("blocked_by") in ("record_unconfirmed", "merge_unconfirmed") or "wait_for" in result
                    ), where
                gh.fail_at = -1
                result = mod.finalize(record(), "状況", checks(), runner=gh, sleep=no_sleep)
            assert result["outcome"] == "no_fix_needed", where
            assert (gh.view["state"], gh.issue_state, len(gh.comments)) == ("MERGED", "CLOSED", 1), where


class ChangingGh(FakeGh):
    """指定した番号の gh 呼び出し以降、外部からの変更が PR に残り続ける。記録の変更は投稿の後にだけ起こす。"""

    change_at = -1
    change = ""
    posted = False

    def apply(self) -> None:
        if self.change == "head_moved":
            self.view["headRefOid"] = "2" * 40
        elif self.change == "foreign_issue":
            self.view["closingIssuesReferences"] = [{"number": 7, "url": "https://github.com/other/repo/issues/7"}]
        elif not self.posted:
            return
        elif self.change == "record_edited":
            other = record()
            other["recorded_at"] = "2026-10-08T05:59:00Z"
            self.comments = [status_comment(other)]
        elif self.change == "record_deleted":
            self.comments = []
        elif self.change == "second_record" and len(self.comments) == 1:
            self.comments = [*self.comments, {**status_comment(record()), "id": 100}]

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> CompletedProcess[str]:
        changing = len(self.calls) >= self.change_at
        if changing:
            self.apply()
        result = super().__call__(args, input_text=input_text)
        self.posted = self.posted or tuple(args)[1:3] == ("api", "--method")
        if changing:
            self.apply()
        return result


def test_external_change_two_calls_before_a_write_never_reaches_merge_or_issue_close() -> None:
    """外部の変更が、マージの要求より 2 回以上前の gh 呼び出しの時点からあれば、マージを要求しない。

    守れないのは、最後の照会からマージの要求までの間に起きた変更だけ。Issue の close も、記録の変更に対して同じ。
    """
    record_changes = ("record_edited", "record_deleted", "second_record")
    for change in ("head_moved", "foreign_issue", *record_changes):
        for waits in (False, True):
            for change_at in range(14):
                gh = ChangingGh()
                gh.change_at, gh.change, gh.unknown_after_post = change_at, change, waits
                elapsed = [0.0]

                def sleep(seconds: float, gh: ChangingGh = gh, elapsed: list[float] = elapsed) -> None:
                    elapsed[0] += seconds
                    gh.view["mergeable"] = "MERGEABLE"

                def clock(elapsed: list[float] = elapsed) -> float:
                    return elapsed[0]

                mod.finalize(record(), "状況", checks(), runner=gh, wait_seconds=60, sleep=sleep, clock=clock)
                kinds = [call[1:3] for call in gh.calls]
                start = change_at
                guarded = [("pr", "merge")]
                if change in record_changes:
                    start = (
                        max(change_at, kinds.index(("api", "--method")) + 1) if ("api", "--method") in kinds else 99
                    )
                    guarded.append(("issue", "close"))
                late = [kind for index, kind in enumerate(kinds) if kind in guarded and index - start >= 2]
                assert not late, (change, waits, change_at, kinds)


def test_merge_command_success_without_merged_state_is_not_completion() -> None:
    gh = FakeGh()
    gh.merge_stays_open = True
    delays: list[float] = []
    result = mod.finalize(record(), "状況", checks(), runner=gh, sleep=delays.append)
    assert result["outcome"] == "stopped" and result["blocked_by"] == "merge_unconfirmed"
    assert all(call[1:3] != ("issue", "close") for call in gh.calls)


@pytest.mark.parametrize("posted", ["none", "different"])
def test_merged_without_this_no_fix_record_is_stopped_but_merged(posted: str) -> None:
    gh = FakeGh(state="MERGED")
    if posted == "different":
        # 記録ファイルを作り直した等で、PR上のno_fix_needed記録と内容が違う。
        other = record()
        other["recorded_at"] = "2026-10-08T05:59:00Z"
        gh.comments = [status_comment(other)]
    result = mod.finalize(record(), "状況", checks(), runner=gh, sleep=no_sleep)
    assert result["outcome"] == "stopped" and result["merged"] is True and result["issues"] == []
    assert result["stop_reason"].startswith("external:") and "wait_for" not in result
    assert gh.writes() == []


def test_merged_retry_preserves_verified_comment_for_recovery() -> None:
    gh = FakeGh()
    value, evidence = record(), checks()
    gh.issue_fails = True
    first = mod.finalize(value, "状況", evidence, runner=gh)
    assert first["outcome"] == "stopped" and first["merged"] is True
    assert "external:" in first["stop_reason"]
    posted = copy.deepcopy(gh.comments)

    gh.issue_fails = False
    gh.calls.clear()
    resumed = mod.finalize(value, "状況", evidence, runner=gh)

    assert resumed["outcome"] == "no_fix_needed" and resumed["merged"] is True
    assert resumed["comment"]["comment_id"] == first["comment"]["comment_id"] == posted[0]["id"]
    assert resumed["issues"] == [901] and gh.issue_state == "CLOSED"
    assert gh.comments == posted
    assert [call[1:3] for call in gh.writes()] == [("issue", "close")]
    assert gh.calls[-1][1:3] == ("issue", "view")


def cli_args(tmp_path: Path, result: Path) -> list[str]:
    record_file = tmp_path / "record.json"
    record_file.write_text(json.dumps(record()))
    body_file = tmp_path / "body.md"
    body_file.write_text("マージ前の状況")
    checks_file = tmp_path / "checks.json"
    checks_file.write_text(json.dumps(checks()))
    return [
        "--record-file",
        str(record_file),
        "--body-file",
        str(body_file),
        "--checks-file",
        str(checks_file),
        "--result-file",
        str(result),
    ]


def test_unusable_result_path_stops_before_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = tmp_path / "result.json"
    result.mkdir()
    gh = FakeGh()
    monkeypatch.setattr(mod.poster, "GhRunner", lambda: gh)
    assert mod.main(cli_args(tmp_path, result)) == 2
    assert gh.calls == []


class BaseChangesAfterPost(FakeGh):
    """状況コメントの POST の後に PR の向き先が変わる（マージの直前の照合だけが止められる）。"""

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> CompletedProcess[str]:
        result = super().__call__(args, input_text=input_text)
        if tuple(args)[1:3] == ("api", "--method"):
            self.view["baseRefName"] = "main"
        return result


def test_merge_target_base_changed_before_merge_stops_without_merging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "merge-target.json").write_text(
        json.dumps({"schema_version": 1, "repository": REPO, "pr": PR, "base": "dev"})
    )
    gh = BaseChangesAfterPost()
    gh.view["baseRefName"] = "dev"
    monkeypatch.setattr(mod.poster, "GhRunner", lambda: gh)
    result = tmp_path / "cycle-1.finalize.json"

    assert mod.main(cli_args(tmp_path, result)) == 1
    saved = json.loads(result.read_text())
    assert saved["blocked_by"] == "base_mismatch" and saved["merged"] is False
    assert any(call[1:3] == ("api", "--method") for call in gh.calls)
    assert not any(call[1:3] == ("pr", "merge") for call in gh.calls)


def test_merge_target_run_does_not_close_linked_issue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 照合先がある run の対象 Issue の close は、claim を照合する issue-to-pr の終端が行う。finalize は書き込まない。
    (tmp_path / "merge-target.json").write_text(
        json.dumps({"schema_version": 1, "repository": REPO, "pr": PR, "base": "dev"})
    )
    gh = FakeGh()
    gh.view["baseRefName"] = "dev"
    monkeypatch.setattr(mod.poster, "GhRunner", lambda: gh)
    result = tmp_path / "cycle-1.finalize.json"

    assert mod.main(cli_args(tmp_path, result)) == 0
    saved = json.loads(result.read_text())
    assert saved["outcome"] == "no_fix_needed" and saved["merge"]["base"] == "dev" and saved["issues"] == []
    assert gh.view["closingIssuesReferences"] and gh.issue_state == "OPEN"
    assert not any(call[1:3] == ("issue", "close") for call in gh.calls)


def test_post_operation_save_failure_preserves_observed_effects_in_stdout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = tmp_path / "result.json"
    result.write_text("prior result")
    gh = FakeGh()
    monkeypatch.setattr(mod.poster, "GhRunner", lambda: gh)

    real_replace = os.replace

    def failed_replace(source: Any, destination: Any) -> None:
        # 結果の保存だけを失敗させる。試行の記録の保存は別の操作なので成功させる。
        if Path(destination) == result:
            raise OSError("simulated result persistence failure")
        real_replace(source, destination)

    monkeypatch.setattr("os.replace", failed_replace)
    assert mod.main(cli_args(tmp_path, result)) == 2
    actual = json.loads(capsys.readouterr().out)
    assert actual["outcome"] == "stopped" and actual["merged"] is True and actual["issues"] == [901]
    assert actual["stop_reason"].startswith("environment:")
    assert result.read_text() == "prior result"


def test_known_manual_merge_is_not_lost_on_later_read_failure() -> None:
    gh = FakeGh(state="MERGED")
    gh.list_fails = True
    actual = mod.finalize(record(), "状況", checks(), runner=gh)
    assert actual["outcome"] == "stopped" and actual["merged"] is True
    assert actual["stop_reason"].startswith("external:")
    assert gh.writes() == []


def test_recorded_merge_comment_read_failure_waits_for_reread(tmp_path: Path) -> None:
    # マージを要求した記録があるやり直しで、コメント一覧が一時的に読めなくても終端の停止にせず待ちにする。
    attempts = tmp_path / "result.json.attempts.json"
    attempts.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "repository": REPO,
                "pr": PR,
                "round": 1,
                "reviewed_head": HEAD,
                "post": None,
                "merge": {"at": 0, "requested": True},
            }
        ),
        encoding="utf-8",
    )
    gh = FakeGh(state="MERGED")
    gh.list_fail_once = True
    actual = mod.finalize(record(), "状況", checks(), runner=gh, attempts_path=attempts)
    assert actual["outcome"] == "stopped"
    assert actual["merged"] is True
    assert actual["blocked_by"] == "record_unconfirmed"
    assert actual["rejection"]["scope"] == "recovery_required"
    assert gh.writes() == []


def test_foreign_or_malformed_closing_issue_is_never_closed() -> None:
    gh = FakeGh()
    gh.view["closingIssuesReferences"] = [{"number": 901, "url": "https://github.com/other/repo/issues/901"}]
    result = mod.finalize(record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped"
    assert all(call[1:3] != ("issue", "close") for call in gh.calls)


@pytest.fixture(autouse=True)
def fixture_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "registry-repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    # maatlog は ci_required を書かない。既定の CI 必須を、公開 CI を待つ・止まるテストがこの登録先で確かめる
    path = write_registry(
        root / "projects.toml",
        workspace_repo=REPO,
        projects={"maatlog": {"repo": PUBLIC, "path": "public", "verify": "./scripts/ci/verify.sh"}},
    )
    registry = load_registry(path)

    def fake_load(path: Path | None = None) -> Registry:
        return registry

    monkeypatch.setattr(mod, "load_registry", fake_load)


def test_unregistered_repository_requires_ci() -> None:
    gh = FakeGh(repo="other/repo")
    gh.view["statusCheckRollup"] = []
    value = record()
    value["pr"]["repository"] = "other/repo"
    result = mod.finalize(value, "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped"
    assert result["stop_reason"].startswith("external:")
    assert gh.writes() == []


def use_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project_fields: str) -> None:
    """maatlog に項目を足した登録で finalize を動かす。"""
    # tools/test_support は文字列の配列を書けないので TOML を直接書く。
    root = tmp_path / "required-checks-registry"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    path = root / "projects.toml"
    path.write_text(
        "schema_version = 1\n\n[workspace]\n"
        f'repo = "{REPO}"\nverify = "./scripts/ci/verify-devenv.sh"\nci_required = false\n\n'
        f'[projects.maatlog]\nrepo = "{PUBLIC}"\npath = "public"\nverify = "./scripts/ci/verify.sh"\n'
        + project_fields,
        encoding="utf-8",
    )
    registry = load_registry(path)

    def fake_load(path: Path | None = None) -> Registry:
        return registry

    monkeypatch.setattr(mod, "load_registry", fake_load)


def test_skipped_required_check_does_not_merge_even_if_other_checks_succeed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_registry(tmp_path, monkeypatch, 'required_checks = ["verify (full)"]\n')
    gh = FakeGh(repo=PUBLIC)
    gh.view["statusCheckRollup"] = [
        {"__typename": "CheckRun", "name": "verify (full)", "status": "COMPLETED", "conclusion": "SKIPPED"},
        {"__typename": "CheckRun", "name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS"},
    ]
    result = mod.finalize(public_record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped" and result["blocked_by"] == "required_checks"
    assert gh.writes() == []


def test_local_verify_without_its_success_record_does_not_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_registry(
        tmp_path,
        monkeypatch,
        'required_checks = ["verify (full)"]\nlocal_verify = "./scripts/ci/verify.sh lint"\n',
    )
    gh = FakeGh(repo=PUBLIC)
    gh.view["statusCheckRollup"] = [
        {"__typename": "CheckRun", "name": "verify (full)", "status": "COMPLETED", "conclusion": "SUCCESS"}
    ]
    # local_verify と異なる argv の成功記録。commands が空だと従来の判定でも止まる。
    result = mod.finalize(public_record(), "状況", checks(), runner=gh)
    assert result["outcome"] == "stopped"
    assert [op["operation"] for op in result["rejection"]["next_operations"]] == [mod._NEXT_OPERATIONS["evidence"][0]]
    assert gh.calls == []
