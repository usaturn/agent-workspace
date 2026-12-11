"""追加修正が無いPRを、検証・状況投稿・マージ・関連Issue確認まで最終化する。

形式だけの検証記録を実検証の代わりにしない。司令塔が実際のコマンドとHEADを記録する。
終了コード0だけがno_fix_needed。それ以外はstoppedと具体的な未完了箇所を返す。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, TypedDict, cast
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("planning_final_post", SCRIPT_DIR / "upsert_pr_comment.py")
assert SPEC is not None and SPEC.loader is not None
poster: Any = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(poster)

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import (  # noqa: E402
    Entry,
    Registry,
    WorkspaceError,
    evaluate_required_checks,
    load_registry,
    local_verify_argv,
)
from tools.workspace.checks import classify_check  # noqa: E402

FIELDS = (
    "url",
    "number",
    "headRefOid",
    "state",
    "isDraft",
    "mergeable",
    "mergedAt",
    "statusCheckRollup",
    "closingIssuesReferences",
    "baseRefName",
    "mergeCommit",
)
MERGE_TARGET_FILE = "merge-target.json"
_SECRET_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}"),
)
_DETAIL_LIMIT = 500


def _detail(text: str) -> str:
    """gh の失敗の内容を、秘密を除いた 1 行（500 文字以内）にする。"""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    # 改行・タブなどの制御文字は空白にし、連続する空白は 1 つにまとめる。
    text = " ".join("".join(" " if unicodedata.category(char).startswith("C") else char for char in text).split())
    if len(text) > _DETAIL_LIMIT:
        text = text[: _DETAIL_LIMIT - 1] + "…"
    return text


_Op = Literal[
    "wait",
    "head_moved",
    "base_conflict",
    "ci_failed",
    "ci_unknown",
    "ci_no_success",
    "required_checks",
    "merged_head_mismatch",
    "base_mismatch",
    "merge_not_in_base",
    "not_open",
    "draft",
    "not_mergeable",
    "closing_issue",
    "merge_unconfirmed",
    "record_changed",
    "record_unconfirmed",
    "attempt_save",
    "merged_record_mismatch",
    "evidence",
    "evidence_head",
    "evidence_failed",
    "record",
    "against_history",
    "history",
    "duplicate_round",
    "post_unknown",
    "patch_unknown",
    "read_failed",
    "issue",
    "not_finalizable",
    "registry",
    "unclassified",
    "cli_input",
    "cli_save",
]
_RoundCheck = Literal["duplicate_round", "history", "against_history"]


class Stop(Exception):
    """秘密を含まない、具体的な障害。

    wait_for は、待てば解消する状態（ci: 公開CIの実行中・待機中、mergeable: GitHubがマージ可否を計算中）。
    予算があれば同じ工程で待ち、打ち切ったときは司令塔が結果を見て再実行を判断する。
    blocked_by は、待っても解消しない停止の原因。
    detail は gh の失敗の内容など、原因を後から調べるための補足（結果の stop_detail）。
    errors は検査で見つかった問題、observed は検証済みの対象と食い違った PR の観測値。
    ops は次に取れる操作（_NEXT_OPERATIONS のキー）。止まる箇所が必ず宣言し、後から推測しない。
    報告して止まるだけの停止も、その操作として宣言する。
    kind・cause は状況コメントの投稿 helper が返した書き込みの区分。
    """

    def __init__(
        self,
        reason: str,
        *,
        ops: Sequence[_Op],
        kind: str | None = None,
        cause: str | None = None,
        wait_for: str | None = None,
        blocked_by: str | None = None,
        detail: str | None = None,
        errors: list[dict[str, Any]] | None = None,
        observed: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(reason)
        if not ops:
            raise ValueError("a stop must declare its next operations")
        self.ops = tuple(ops)
        self.kind = kind
        self.cause = cause
        self.wait_for = wait_for
        self.blocked_by = blocked_by
        self.detail = detail
        self.errors = errors
        self.observed = observed


class AttemptSaveError(Exception):
    """試行の記録を保存できない。この保存の失敗の時点では新しい書き込み（POST・マージの要求）は送っていない。"""


_ATTEMPT_SCHEMA = 1


class _Attempts:
    """結果ファイルの隣の試行の記録。同じ PR・round・HEAD の記録だけを使う。"""

    def __init__(self, path: Path | None, checked: Mapping[str, Any], now: Callable[[], float]) -> None:
        self.path = path
        self.now = now
        pr = cast(Mapping[str, Any], checked["pr"])
        self.key: dict[str, Any] = {
            "repository": pr["repository"],
            "pr": pr["number"],
            "round": checked["round"],
            "reviewed_head": checked["reviewed_head"],
        }
        self.post: dict[str, Any] | None = None
        self.merge: dict[str, Any] | None = None
        if path is None or not path.exists():
            return
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            value = None
        saved = cast(dict[str, Any], value) if isinstance(value, dict) else {}
        if saved.get("schema_version") != _ATTEMPT_SCHEMA:
            raise Stop(
                "external: 前回の書き込みの試行の記録を読めない",
                ops=("record_unconfirmed",),
                blocked_by="record_unconfirmed",
                kind="post_unknown",
                cause="read_failed",
                detail=str(path),
            )
        if any(saved.get(key) != expected for key, expected in self.key.items()):
            return  # 別の判断の記録。次に書くときに置き換える
        self.post = saved.get("post") if isinstance(saved.get("post"), dict) else None
        self.merge = saved.get("merge") if isinstance(saved.get("merge"), dict) else None

    def _save(self, post: dict[str, Any] | None, merge: dict[str, Any] | None) -> None:
        if self.path is None:
            return
        value = {"schema_version": _ATTEMPT_SCHEMA, **self.key, "post": post, "merge": merge}
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, prefix=".finalize-attempts-", delete=False
            ) as stream:
                temporary = Path(stream.name)
                stream.write(json.dumps(value, ensure_ascii=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError as error:
            raise AttemptSaveError(str(error)) from error

    def record_post(self, body: str) -> None:
        # 保存に成功してから記憶上の記録を進める。失敗した呼び出しを「送ったかもしれない」にしない。
        new_post: dict[str, Any] = {
            "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "at": self.now(),
        }
        self._save(new_post, self.merge)
        self.post = new_post

    def record_merge(self, *, requested: bool) -> None:
        new_merge: dict[str, Any] = {"at": self.now(), "requested": requested}
        self._save(self.post, new_merge)
        self.merge = new_merge


def _attempts_present(path: Path | None) -> bool:
    """結果パスの隣に試行の記録のファイルがある。中身が今の記録と一致するかは問わない（scope の判定だけに使う）。"""
    return path is not None and path.exists()


def _observed_value(value: object) -> str | int | bool | None:
    # 不正な object や配列を診断に丸ごと写さない。
    if isinstance(value, str):
        return _detail(value)
    if value is None or isinstance(value, (int, bool)):
        return value
    return type(value).__name__


def check_evidence(checks: Mapping[str, Any], head: str, entry: Entry | None = None) -> None:
    errors: list[dict[str, Any]] = []
    required = entry is not None and bool(entry.required_checks)

    def add(location: str, message: str, **values: Any) -> None:
        errors.append({"check": "evidence", "location": location, "message": message, **values})

    missing = "environment: 同じHEADの正式検証の実行記録が無い"
    extra = checks.keys() - {"head", "commands"}
    if extra:
        add("checks", missing, expected=["head", "commands"], actual=sorted(_detail(key) for key in checks))
    if checks.get("head") != head:
        add("head", missing, expected=head, actual=_observed_value(checks.get("head")))
    commands = checks.get("commands")
    # 必須チェックで検証する登録先はローカルの記録を空にできる（キーは必須）。
    if not isinstance(commands, list) or (not commands and not required):
        add("commands", missing)
    else:
        for index, command in enumerate(cast(list[Any], commands)):
            location = f"commands[{index}]"
            invalid = "environment: 検証コマンドの実行記録が不正"
            if not isinstance(command, dict):
                add(location, invalid, expected="object", actual=type(command).__name__)
                continue
            command = cast(dict[str, Any], command)
            if set(command) != {"argv", "exit_code"}:
                add(location, invalid, expected=["argv", "exit_code"], actual=sorted(_detail(key) for key in command))
            if "argv" in command:
                argv = command["argv"]
                if (
                    not isinstance(argv, list)
                    or not argv
                    or any(
                        not isinstance(arg, str) or not arg.strip() or "\x00" in arg for arg in cast(list[Any], argv)
                    )
                ):
                    add(f"{location}.argv", "environment: 検証コマンドの引数が不正")
            if "exit_code" in command:
                code = command["exit_code"]
                if type(code) is not int or code != 0:
                    add(
                        f"{location}.exit_code",
                        "environment: 正式検証が成功していない",
                        expected=0,
                        actual=code if type(code) is int else type(code).__name__,
                    )
        if required and entry is not None and entry.local_verify is not None:
            expected = local_verify_argv(entry.local_verify)
            if not any(
                isinstance(command, dict)
                and cast(dict[str, Any], command).get("argv") == expected
                and type(cast(dict[str, Any], command).get("exit_code")) is int
                and cast(dict[str, Any], command)["exit_code"] == 0
                for command in cast(list[Any], commands)
            ):
                add("commands", "environment: local_verify の同じ HEAD の成功記録が無い", expected=expected)
    if errors:
        if any(type(item.get("actual")) is int and item["location"].endswith(".exit_code") for item in errors):
            ops: tuple[_Op, ...] = ("evidence_failed",)
        elif any(item["location"] == "head" for item in errors):
            ops = ("evidence", "evidence_head")
        else:
            ops = ("evidence",)
        raise Stop(errors[0]["message"], ops=ops, errors=errors)


_CI_FAILED = "external: 公開PRのCIに失敗した検査がある"
_CI_NOT_GREEN = "external: 公開PRのCI状態が成功ではない"
_CI_PENDING = "external: 公開PRのCIが完了していない（実行中・待機中）"
_CI_NO_SUCCESS = "external: 公開PRのCIに成功した検査が無い"
_REQUIRED_FAILED = "external: 登録の必須チェックが成功していない（失敗・SKIPPED・NEUTRAL・不明）"
_REQUIRED_WAITING = "external: 登録の必須チェックが完了していない、または一覧に現れていない"


_CI_CATEGORY = {
    "success": "success",
    "pending": "pending",
    "failed": "ci_failed",
    "skipped": "ci_no_success",
    "neutral": "ci_no_success",
    "unknown": "ci_unknown",
}


def _ci_item(check: Mapping[str, Any]) -> tuple[str, str, Any]:
    """結果の区分・診断・観測値。分類は tools.workspace.checks.classify_check が行う。"""
    result = classify_check(check)
    category = _CI_CATEGORY[result.kind]
    check_run = check.get("__typename") == "CheckRun"
    if category == "success":
        message = ""
    elif category == "pending":
        message = _CI_PENDING
    elif category == "ci_no_success":
        message = _CI_NO_SUCCESS
    elif category == "ci_failed":
        message = _CI_FAILED if check_run else _CI_NOT_GREEN
    else:
        message = _CI_FAILED if check_run and check.get("status") == "COMPLETED" else _CI_NOT_GREEN
    return category, message, result.observed


def check_ci(view: Mapping[str, Any], repo: str, registry: Registry, head: str) -> None:
    # CI免除は projects.toml で ci_required = false の登録先だけ。一覧に無いリポジトリは CI を必須とする。
    if not registry.ci_required(repo):
        return
    required = registry.required_checks(repo)
    checks = view.get("statusCheckRollup")
    # 必須チェックがある場合、空の一覧はチェックがまだ現れていないものとして待つ。
    if not isinstance(checks, list) or (not checks and not required):
        message = "external: 公開PRのCI結果が無い"
        raise Stop(
            message,
            ops=("ci_unknown",),
            blocked_by="ci_unknown",
            errors=[
                {
                    "check": "ci",
                    "location": "statusCheckRollup",
                    "message": message,
                    "actual": [] if isinstance(checks, list) else _observed_value(checks),
                }
            ],
        )
    passed = False
    errors: dict[str, list[dict[str, Any]]] = {
        key: [] for key in ("ci_failed", "ci_unknown", "pending", "ci_no_success")
    }
    rollup = cast(list[object], checks)
    for index, check in enumerate(rollup):
        location = f"statusCheckRollup[{index}]"
        if isinstance(check, dict):
            check = cast(dict[str, Any], check)
            category, message, actual = _ci_item(check)
            if category == "success":
                passed = True
                continue
            name = check.get("context" if check.get("__typename") == "StatusContext" else "name")
            if isinstance(name, str) and (name := _detail(name)):
                location = name
        else:
            category, message, actual = "ci_unknown", "external: CI結果の形式が不明", type(check).__name__
        errors[category].append(
            {"check": "ci", "location": location, "message": message, "actual": _observed_value(actual)}
        )
    required_state: str | None = None
    required_errors: list[dict[str, Any]] = []
    if required:
        result = evaluate_required_checks(rollup, required, head=head, observed_head=view.get("headRefOid"))
        required_state = result.state
        if result.state in ("head_mismatch", "invalid"):
            # 通常は先に HEAD と一覧の形を検査するが、判定できなければここでも止める。
            errors["ci_unknown"].append(
                {
                    "check": "required_checks",
                    "location": "statusCheckRollup",
                    "message": _CI_NOT_GREEN,
                    "actual": result.state,
                }
            )
        for item in result.checks:
            if item.state != "success":
                required_errors.append(
                    {
                        "check": "required_checks",
                        "location": _detail(item.name),
                        "message": _REQUIRED_FAILED if item.state == "failed" else _REQUIRED_WAITING,
                        "actual": item.state,
                        "observed": [_observed_value(value) for value in item.observed],
                    }
                )
    if errors["ci_failed"] or errors["ci_unknown"]:
        category = "ci_failed" if errors["ci_failed"] else "ci_unknown"
        failures = errors["ci_failed"] + errors["ci_unknown"] + errors["pending"] + required_errors
        raise Stop(failures[0]["message"], ops=(category,), blocked_by=category, errors=failures)
    if required_state == "failed":
        raise Stop(
            _REQUIRED_FAILED,
            ops=("required_checks",),
            blocked_by="required_checks",
            errors=required_errors + errors["pending"],
        )
    if errors["pending"] or required_state == "waiting":
        failures = errors["pending"] + required_errors
        raise Stop(failures[0]["message"], ops=("wait",), wait_for="ci", errors=failures)
    if not passed:
        raise Stop(_CI_NO_SUCCESS, ops=("ci_no_success",), blocked_by="ci_no_success", errors=errors["ci_no_success"])


def _base_mismatch(view: Mapping[str, Any], base: str) -> Stop:
    message = "external: PRのbaseが照合先（merge-target.json）のbaseと一致しない"
    actual = _observed_value(view.get("baseRefName"))
    return Stop(
        message,
        ops=("base_mismatch",),
        blocked_by="base_mismatch",
        errors=[{"check": "base", "location": "baseRefName", "message": message, "expected": base, "actual": actual}],
        observed={"state": _observed_value(view.get("state")), "baseRefName": actual},
    )


def check_view(view: Mapping[str, Any], head: str, *, allow_merged: bool = False, base: str | None = None) -> None:
    state, actual_head = view.get("state"), view.get("headRefOid")
    if base is not None and view.get("baseRefName") != base:
        raise _base_mismatch(view, base)
    moved = "external: PRのHEADが検証済みHEADから変わった"
    if allow_merged and state == "MERGED":
        if actual_head != head:
            raise Stop(
                moved,
                ops=("merged_head_mismatch",),
                blocked_by="merged_head_mismatch",
                observed={"state": state, "headRefOid": _observed_value(actual_head)},
            )
        if view.get("mergedAt"):
            return
    if state != "OPEN":
        raise Stop("external: PRがOPENではない", ops=("not_open",), blocked_by="not_open")
    if actual_head != head:
        raise Stop(moved, ops=("head_moved",), blocked_by="head_moved")
    if view.get("isDraft") is not False:
        raise Stop("external: PRがdraftになっている", ops=("draft",), blocked_by="draft")
    if view.get("mergeable") == "UNKNOWN":
        # GitHubはbaseが動くとmergeableを非同期に計算し直し、計算前の問い合わせにはUNKNOWNを返す。
        raise Stop("external: GitHubがマージ可否を計算中（mergeable=UNKNOWN）", ops=("wait",), wait_for="mergeable")
    if view.get("mergeable") == "CONFLICTING":
        # 競合は待っても解消しない。司令塔は同じ記録で再実行せず、base取り込みの手順に進む。
        raise Stop(
            "external: PRがbaseと競合している（mergeable=CONFLICTING）",
            ops=("base_conflict",),
            blocked_by="base_conflict",
        )
    if view.get("mergeable") != "MERGEABLE":
        raise Stop("external: PRがマージ可能ではない", ops=("not_mergeable",))


def closing_issues(view: Mapping[str, Any], repo: str) -> list[int]:
    references = view.get("closingIssuesReferences")
    if not isinstance(references, list):
        raise Stop("external: 関連Issueの閉鎖指定を取得できない", ops=("closing_issue",))
    numbers: list[int] = []
    for issue in cast(list[Any], references):
        if not isinstance(issue, dict):
            raise Stop("external: 関連Issueの番号を確認できない", ops=("closing_issue",))
        issue = cast(dict[str, Any], issue)
        if type(number := issue.get("number")) is not int or number < 1:
            raise Stop("external: 関連Issueの番号を確認できない", ops=("closing_issue",))
        if issue.get("url") != f"https://github.com/{repo}/issues/{number}":
            raise Stop("external: 関連Issueが別repositoryか、URLと番号が不一致", ops=("closing_issue",))
        if number not in numbers:
            numbers.append(number)
    return numbers


def _problem_errors(check: str, problems: Sequence[str]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for problem in problems:
        location, separator, message = problem.partition(": ")
        if not separator or check == "duplicate_round":
            location, message = check, problem
        if check == "history":
            location = location.removeprefix("comment ")
        errors.append({"check": check, "location": _detail(location), "message": _detail(message)})
    return errors


def _round_stop(check: _RoundCheck, problems: Sequence[str], additional: Sequence[str] = ()) -> Stop:
    # 問題の文にはマーカーが入りうる。stopped の記録に写す stop_reason には判断IDだけを添える。
    ids = sorted({match.group(0) for match in poster.records.DECISION_ID.finditer("\n".join(problems))})
    detail = f"（判断: {', '.join(ids)}）" if ids else ""
    return Stop(
        f"environment: PR上の過去の記録と照合できない{detail}",
        ops=(check,),
        errors=_problem_errors(check, [*problems, *additional]),
    )


def _find_round_target(checked: Mapping[str, Any], comments: Sequence[Mapping[str, Any]]) -> int | None:
    try:
        return cast(int | None, poster.find_round_comment_id(comments, checked))
    except poster.CommentError as error:
        raise _round_stop("duplicate_round", [str(error)]) from None


def _check_round_history(
    checked: Mapping[str, Any], comments: Sequence[Mapping[str, Any]], existing: int | None
) -> None:
    excluded = () if existing is None else (existing,)
    try:
        prior = poster.records.read_state(comments, expected_pr=checked["pr"], exclude_comment_ids=excluded)
    except poster.records.RecordError as error:
        raise _round_stop("history", error.problems) from None

    against: list[str] = []
    try:
        poster.records.check_against(checked, prior)
    except poster.records.RecordError as error:
        against = error.problems
    try:
        poster.records.check_input_basis(checked, prior, existing=posted_record(comments, existing))
    except poster.records.RecordError as error:
        if against:
            raise _round_stop("against_history", against, error.problems) from None
        raise _round_stop("against_history", error.problems) from None
    if against:
        raise _round_stop("against_history", against)


def round_target(checked: Mapping[str, Any], comments: Sequence[Mapping[str, Any]]) -> int | None:
    """このサイクルの自分のコメントIDを返し、更新対象以外の記録と照合する。"""
    existing = _find_round_target(checked, comments)
    _check_round_history(checked, comments, existing)
    return existing


def posted_record(comments: Sequence[Mapping[str, Any]], comment_id: int | None) -> dict[str, Any] | None:
    """このサイクルの自分の状況コメントに載っている記録。無い・取り出せないならNone。"""
    for comment in comments:
        if comment["id"] == comment_id:
            try:
                return cast(dict[str, Any], poster.records.extract_record(comment["body"]))
            except poster.records.RecordError:
                return None
    return None


def view_issue(runner: Any, repo: str, number: int) -> dict[str, Any]:
    value = poster.load_json(
        poster.run_gh(["issue", "view", str(number), "--repo", repo, "--json", "url,number,state"], runner=runner),
        "issue view",
    )
    if not isinstance(value, dict):
        raise Stop("external: 関連Issueの取得形式が不正", ops=("issue",))
    issue = cast(dict[str, Any], value)
    if issue.get("url") != f"https://github.com/{repo}/issues/{number}" or issue.get("number") != number:
        raise Stop("external: 関連Issueの対象が一致しない", ops=("issue",))
    return issue


class _WaitInfo(TypedDict):
    limit_seconds: int
    elapsed_seconds: float
    checks: int
    history: list[str]
    exhausted: bool


def _empty_wait(limit: int) -> _WaitInfo:
    return {"limit_seconds": limit, "elapsed_seconds": 0.0, "checks": 0, "history": [], "exhausted": False}


class _RecoveryEvent(TypedDict):
    signature: str
    means: str
    result: str
    at: float


class _Recovery:
    def __init__(
        self,
        limit: int,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.wait = _empty_wait(limit)
        self.sleep = sleep
        self.clock = clock
        self.now = now
        self.start = clock()
        self.history: list[_RecoveryEvent] = []

    def elapsed(self) -> float:
        return self.clock() - self.start

    def note(self, signature: str, means: str, *, resolved: bool) -> None:
        self.history.append(
            {"signature": signature, "means": means, "result": "resolved" if resolved else "stopped", "at": self.now()}
        )


def _await_ready(
    read_view: Callable[[], dict[str, object]],
    *,
    head: str,
    repo: str,
    registry: Registry,
    recovery: _Recovery,
    base: str | None = None,
) -> dict[str, object]:
    """投稿もマージも行わず、その工程の状態だけを照合し直す。"""
    wait = recovery.wait
    # 最初の観測と待機後の再照合を数える。工程間の通常の確認は再照合に含めない。
    wait["checks"] = max(1, wait["checks"])
    waiting_for: str | None = None
    ready = False
    try:
        while True:
            try:
                view = read_view()
                check_view(view, head, allow_merged=True, base=base)
                if view["state"] != "MERGED":
                    check_ci(view, repo, registry, head)
            except Stop as error:
                reason = error.wait_for
                if reason is None or error.blocked_by is not None:
                    raise
                if waiting_for is not None and waiting_for != reason:
                    # mergeable から CI へ進んだ場合だけ、前の検査が通ったと分かる。
                    recovery.note(
                        f"wait:{waiting_for}", "wait", resolved=waiting_for == "mergeable" and reason == "ci"
                    )
                    waiting_for = None
                remaining = wait["limit_seconds"] - recovery.elapsed()
                if remaining <= 0:
                    wait["exhausted"] = wait["limit_seconds"] > 0
                    raise
                waiting_for = reason
                wait["history"].append(reason)
                recovery.sleep(min(10 if reason == "mergeable" else 30, remaining))
                wait["checks"] += 1
            else:
                ready = True
                return view
    finally:
        wait["elapsed_seconds"] = recovery.elapsed()
        if waiting_for is not None:
            recovery.note(f"wait:{waiting_for}", "wait", resolved=ready)


def _reconcile_record(check: Callable[[], int | None], *, missing: Stop, recovery: _Recovery) -> int:
    """記録が一覧に無い場合だけ、間をおいて読み直す。"""
    found = check()
    if found is not None:
        return found
    try:
        for delay in (5, 10):
            recovery.sleep(delay)
            found = check()
            if found is not None:
                return found
        raise missing
    finally:
        recovery.note("reconcile:record", "reconcile", resolved=found is not None)


def _post_stop(error: Any) -> Stop:
    """投稿 helper の失敗のうち、読めた内容が食い違う patch_unknown・duplicate だけ終端の停止にする。"""
    ops: tuple[_Op, ...] = ("patch_unknown",) if error.kind == "patch_unknown" else ("duplicate_round",)
    return Stop(
        "external: status posting の取得・検査・書込みに失敗した",
        ops=ops,
        kind=error.kind,
        cause=error.cause,
        detail=str(error),
    )


def _reconcile_attempted_post(
    pr: int, repo: str, checked: Mapping[str, Any], markdown: str, *, runner: Any, recovery: _Recovery
) -> dict[str, Any]:
    """前回の POST の試行を、投稿せずに一覧で照合する。"""

    def check() -> int | None:
        try:
            found = poster.reconcile(pr, repo, checked["planner"]["model"], markdown, runner=runner, record=checked)
        except poster.CommentError as error:
            if error.kind == "post_unknown" and error.cause == "not_found":
                return None
            raise
        return cast(int, found["comment_id"])

    comment_id = _reconcile_record(
        check,
        missing=Stop(
            "external: 前回の投稿の試行を一覧で確認できない（投稿は重ねない）",
            ops=("record_unconfirmed",),
            blocked_by="record_unconfirmed",
            kind="post_unknown",
            cause="not_found",
        ),
        recovery=recovery,
    )
    return poster._reconciled_result("created", repo, pr, comment_id)


def _check_posted_record(
    checked: Mapping[str, Any],
    read_comments: Callable[[], Sequence[Mapping[str, Any]]],
    comment_id: int,
    *,
    recovery: _Recovery,
) -> None:
    message = "external: PR上の記録を投稿時の内容と照合できない"

    def check() -> int | None:
        comments = read_comments()
        try:
            current = _find_round_target(checked, comments)
            # 一覧が未反映なら過去のサイクルも欠けうる。別 ID の記録や同じ ID の変更とは区別する。
            if current is None and not any(comment["id"] == comment_id for comment in comments):
                return None
            _check_round_history(checked, comments, current)
        except Stop as error:
            raise Stop(
                message,
                ops=("record_changed",),
                blocked_by="record_changed",
                detail=f"comment {comment_id}: {error}",
                errors=error.errors,
            ) from None
        changed: str | None = None
        if current != comment_id:
            changed = f"comment ID: expected {comment_id}, found {current}"
        elif posted_record(comments, current) != checked:
            changed = f"comment {current}: 記録の内容が一致しない"
        if changed is not None:
            raise Stop(message, ops=("record_changed",), blocked_by="record_changed", detail=changed)
        return comment_id

    _reconcile_record(
        check,
        missing=Stop(
            message,
            ops=("record_unconfirmed",),
            blocked_by="record_unconfirmed",
            detail=f"comment {comment_id}: 一覧で確認できない",
        ),
        recovery=recovery,
    )


def _check_merged_record(
    checked: Mapping[str, Any], read_comments: Callable[[], Sequence[Mapping[str, Any]]], *, recovery: _Recovery
) -> int:
    # マージ後は投稿helperが拒否し、記録を足せない。PR上の記録と食い違う結果を返さない。
    mismatch = Stop(
        "external: PR上の記録が渡したno_fix_needed記録と一致しない（無いを含む）ままマージされた",
        ops=("merged_record_mismatch",),
    )

    def check() -> int | None:
        comments = read_comments()
        existing = _find_round_target(checked, comments)
        if existing is None:
            return None
        _check_round_history(checked, comments, existing)
        if posted_record(comments, existing) != checked:
            raise mismatch
        return existing

    return _reconcile_record(check, missing=mismatch, recovery=recovery)


def _merge_commit(view: Mapping[str, Any]) -> str | None:
    """PR の merge commit の oid（40 桁か 64 桁の小文字 16 進数）。まだ無い・形が不正なら None。"""
    merge_commit = view.get("mergeCommit")
    if not isinstance(merge_commit, dict):
        return None
    oid = cast(dict[str, Any], merge_commit).get("oid")
    if isinstance(oid, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid):
        return oid
    return None


def _merged_at_head(view: Mapping[str, Any], head: str, base: str | None) -> bool:
    # 照合先のある run は、merge commit の oid が付くまでマージ済みと確かめない（付くまで読み直す）。
    return (
        view.get("state") == "MERGED"
        and bool(view.get("mergedAt"))
        and view.get("headRefOid") == head
        and (base is None or _merge_commit(view) is not None)
    )


def _confirm_merged(
    read_view: Callable[[], dict[str, object]],
    head: str,
    *,
    recovery: _Recovery,
    delays: tuple[int, ...],
    detail: str | None,
    base: str | None = None,
) -> dict[str, object]:
    """同じ HEAD のマージを読み取りだけで確かめる。確かめられなければ待ち（merge_unconfirmed）で止まる。"""
    for delay in delays:
        if delay:
            recovery.sleep(delay)
        try:
            view = read_view()
        except (poster.CommentError, OSError, ValueError) as error:
            if detail is None:
                detail = str(error)
        else:
            if _merged_at_head(view, head, base):
                if delay:
                    recovery.note("reconcile:merge", "reconcile", resolved=True)
                return view
    recovery.note("reconcile:merge", "reconcile", resolved=False)
    raise Stop(
        "external: 同じ HEAD のマージ済みを確認できない",
        ops=("merge_unconfirmed",),
        blocked_by="merge_unconfirmed",
        detail=detail,
    )


def _request_merge(
    repo: str,
    pr: int,
    head: str,
    *,
    runner: Any,
    read_view: Callable[[], dict[str, object]],
    recovery: _Recovery,
    attempts: _Attempts,
    base: str | None = None,
) -> dict[str, object]:
    """マージ済みと確認した PR を返す。間をおいて復帰した場合は履歴に残す。"""
    detail: str | None = None
    delays: tuple[int, ...] = (0, 5, 10)
    attempts.record_merge(requested=True)  # AttemptSaveError なら要求しない
    try:
        # loopの最終化と同じmerge commit。squashは祖先関係によるマージ済みの判定で未取り込みに見える。
        poster.run_gh(["pr", "merge", str(pr), "--repo", repo, "--merge", "--match-head-commit", head], runner=runner)
    except (poster.CommentError, OSError, ValueError) as error:
        detail = str(error)
        delays = (5, 10)
    # 要求が失敗してもマージ済みのことがある。以降は PR を読むだけで、要求を再送しない。
    return _confirm_merged(read_view, head, recovery=recovery, delays=delays, detail=detail, base=base)


def _read_object_payload(text: str, what: str) -> dict[str, Any]:
    value = poster.load_json(text, what)
    if not isinstance(value, dict):
        raise poster.CommentError(f"unexpected {what} payload")
    return cast(dict[str, Any], value)


def _base_tip(runner: Any, repo: str, base: str) -> str:
    """base の branch の先端の commit。"""
    endpoint = f"repos/{repo}/git/ref/heads/{quote(base, safe='/')}"
    payload = _read_object_payload(poster.run_gh(["api", endpoint], runner=runner), "base tip")
    target = payload.get("object")
    sha = cast(dict[str, Any], target).get("sha") if isinstance(target, dict) else None
    if not isinstance(sha, str) or not sha:
        raise poster.CommentError("unexpected base tip payload")
    return sha


def _compare_status(runner: Any, repo: str, commit: str, tip: str) -> str | None:
    """merge commit から base の先端への compare の `status`（`identical`・`ahead` なら先端から辿れる）。"""
    payload = _read_object_payload(
        poster.run_gh(["api", f"repos/{repo}/compare/{commit}...{tip}"], runner=runner), "merge in base"
    )
    status = payload.get("status")
    return status if isinstance(status, str) else None


class _ErrorInfo(TypedDict, total=False):
    target: dict[str, Any]
    pr_target: dict[str, Any]
    step: str
    errors: list[dict[str, Any]]
    observed: dict[str, Any]
    kind: str
    cause: str | None
    uncertain: bool


_NEXT_OPERATIONS: dict[_Op, tuple[str, str, str]] = {
    "wait": (
        "同じ入力で `finalize.py --wait-seconds <N>`",
        "実行予算の残りがあり、`gh pr checks` の状態が前回から進んだ（CI）／間をおいた（mergeable）",
        "待ってから同じ工程の照合をやり直す",
    ),
    "head_moved": ("新しい HEAD でサイクルをやり直す", "常に", "新しい HEAD のレビューに戻る"),
    "base_conflict": (
        "`pr-review-fix-loop/references/base-conflict.md` の手順",
        "ループから呼ばれた",
        "base を取り込んで新しい run を始める",
    ),
    "ci_failed": (
        "失敗した検査を直し、新しい commit をレビューに回す",
        "失敗の原因がこの PR の変更にある",
        "新しい HEAD のレビューに戻る",
    ),
    "merge_unconfirmed": (
        "gh pr view <PR> --repo <repo> --json state,mergedAt,headRefOid,mergeCommit",
        "間をおいて（読み取りだけ）",
        "同じ HEAD で `MERGED`（`merge-target.json` がある run では `mergeCommit.oid` もある）なら、"
        "同じ入力で `finalize.py` を再実行する"
        "（マージ済みの経路で Issue だけを更新し、マージを再送しない）。それ以外は止まる",
    ),
    "attempt_save": (
        "空き容量・権限を直し、同じ入力・同じ `--result-file` で `finalize.py` を再実行する",
        "常に（この保存の失敗の時点では新しい投稿・マージの要求は送っていない。"
        "結果に `comment` があれば、それより前の投稿は済んでいる）。"
        "`merged: true` なら、再実行の前に `gh pr view` で同じ HEAD の MERGED を確かめる",
        "最初からやり直す",
    ),
    "record_unconfirmed": (
        "間をおいて同じ入力・同じ `--result-file` で `finalize.py` を再実行する",
        "書き込みを送った後・送ったかもしれない記録がある・マージ済みを確かめた後の gh の読み取り"
        "（PR・コメント一覧・関連 Issue）の失敗、または投稿の成否が不明"
        "（60 秒以上おいて再実行。試行の記録があるので投稿せず照合だけを行う。読み直しは 2 回まで）。"
        "読み直しで、同じ round・HEAD の自分の記録（結果に `comment` があればそのコメント ID）が記録と一致し、"
        "マージ済みの経路では同じ HEAD のマージも確認できた場合に 1 回だけ",
        "照合できれば投稿済みとして続ける。マージ済みの経路では記録と履歴を照合し、Issue の更新だけを行う。"
        "投稿・マージは重ねない。上限に達したら止まる（条件 3）",
    ),
    "evidence": (
        "検証のログから実証ファイルを作り直し、同じ入力で再実行",
        "ログが記録の `reviewed_head`・終了コード 0 を示す",
        "検査をやり直す",
    ),
    "evidence_head": (
        "記録の `reviewed_head` で正式な検証を実行し直し、実証ファイルを作り直す",
        "ログが同じ HEAD を示さない",
        "新しい実証で再実行",
    ),
    "evidence_failed": (
        "一時的な環境の失敗なら同じ HEAD で正式な検証を実行し直す。"
        "コード・テストの失敗なら直して新しい commit にし、新しい HEAD のレビューに戻る",
        "常に（`exit_code` を書き換えない）",
        "再検証の後、新しい実証で再実行",
    ),
    "record": ("記録・本文を直し、`review_records.py validate` を通して再実行", "常に", "検査をやり直す"),
    "against_history": (
        "`fold` で最新の履歴を読み直し、今回の記録を作り直して "
        "`review_records.py validate --comments-file` で照合し直す",
        "問題が今回の記録の欄を指す",
        "照合をやり直す。問題がほかのエージェントの記録・番号の大きいサイクルを指すなら止まる（条件 3）",
    ),
    "history": (
        "壊れた記録を保全し、利用者に直す・消すことを求める",
        "常に",
        "止まる（条件 2）。自分の入力の作り直しでは解消しない。"
        "`finalize.py`・`upsert` には除外する ID を渡す経路が無い"
        "（読まない ID の指定は入口の `fold`・`validate` だけで使える）",
    ),
    "duplicate_round": ("上書きせず、コメント ID を示して報告", "常に", "止まる（条件 3）"),
    "post_unknown": (
        "60 秒以上おいて `upsert_pr_comment.py --reconcile-only`（読み直しは 2 回まで）",
        "記録付きの投稿",
        "見つかれば投稿済みとして同じ入力で `finalize.py` を再実行（更新になる）。"
        "`not_found` が 2 回続けば未実施として同じ入力で 1 回だけ再実行。"
        "`read_failed` のまま上限なら止まる（3.4）",
    ),
    "patch_unknown": ("上書きせず、コメント ID と観測を報告", "常に", "止まる（条件 3）"),
    "read_failed": (
        "間をおいて同じ入力で `finalize.py` を再実行する",
        "書き込み前の読み取りの一時的な失敗（再実行は 1 回まで）",
        "検査をやり直す",
    ),
    "issue": ("同じ入力で再実行", "マージ済み（`merged: true`）", "マージ済みの経路で Issue の更新だけを行う"),
    "ci_unknown": (
        "`gh pr checks` で CI の登録と検査の形・結果を確かめて報告する",
        "常に",
        "止まる。結果が無くても待たない",
    ),
    "ci_no_success": (
        "`gh pr checks` で CI の登録と検査の形・結果を確かめて報告する",
        "常に",
        "止まる。結果が無くても待たない",
    ),
    "required_checks": (
        "`gh pr checks` で必須チェックの名前と結果を確かめる。"
        "この PR の変更が原因なら直して新しい commit をレビューに回す",
        "常に",
        "止まる。登録の名前の誤りは projects.toml を直す別の変更にする",
    ),
    "merged_head_mismatch": (
        "`rejection.target.observed` の `state`・`headRefOid` を報告する",
        "常に",
        "止まる。この run の成功にせず、再マージしない",
    ),
    "base_mismatch": (
        "PR の `baseRefName` と照合先（`merge-target.json` の `base`）を報告する",
        "常に",
        "止まる。PR の base を書き換えず、別の base へマージしない。"
        "`merged: true` ならマージ済みと食い違いを分けて報告する",
    ),
    "merge_not_in_base": (
        "merge commit・base の先端・compare の `status` を報告する",
        "常に",
        "止まる。マージを再送せず、Issue を更新しない",
    ),
    "not_open": ("PR を開き直さず、閉じられた事実を報告する", "常に", "止まる（条件 4）"),
    "draft": ("ready に戻さず、draft であることを報告する", "常に", "止まる（条件 4）"),
    "not_mergeable": ("PR の `mergeable` の観測値を報告する", "常に", "止まる"),
    "closing_issue": (
        "PR の関連 Issue の閉鎖指定（`closingIssuesReferences`）の観測を報告する",
        "常に",
        "止まる。別のリポジトリや形の不正な指定の Issue は閉じない",
    ),
    "record_changed": (
        "上書きせず、保持したコメント ID と PR 上の記録の食い違いを報告する",
        "常に",
        "止まる（条件 3）。投稿・マージ・Issue の更新を重ねない",
    ),
    "merged_record_mismatch": (
        "PR 上の記録と渡した記録の食い違い（無いを含む）を報告する",
        "常に",
        "止まる。マージ後は記録を足せない",
    ),
    "not_finalizable": (
        "`no_fix_needed` 以外の記録は `upsert_pr_comment.py` で投稿する",
        "常に",
        "最終化しない",
    ),
    "registry": ("`projects.toml` を読める状態に直し、同じ入力で再実行する", "常に", "最初からやり直す"),
    "unclassified": ("停止の原因と観測を報告する", "常に", "止まる。同じ入力を機械的に再実行しない"),
    "cli_input": (
        "ファイルを作り直す。結果パスの置き場所を直し、同じ `--result-file` で再実行する"
        "（隣の `<result-file>.attempts.json` を引き継ぐため、試行の記録がある間は別のパスにしない）",
        "常に",
        "最初からやり直す",
    ),
    "cli_save": (
        "stdout の結果を別の通常ファイルに保存し直し、その結果の `blocked_by`・`stop_reason` に従う。"
        "`finalize.py` を再実行するときは同じ `--result-file` を使う（隣の試行の記録を引き継ぐため）",
        "常に",
        "`merge_requested` が真なら finalize を再実行せず `merge_unconfirmed` の照合に従う",
    ),
}


def _pr_target(record: Mapping[str, Any]) -> dict[str, Any]:
    target: dict[str, Any] = {"kind": "pull_request"}
    pr = record.get("pr")
    if isinstance(pr, Mapping):
        pr = cast(Mapping[str, Any], pr)
        if isinstance(repo := pr.get("repository"), str):
            target["repository"] = _detail(repo)
        if type(number := pr.get("number")) is int:
            target["number"] = number
    if isinstance(head := record.get("reviewed_head"), str):
        target["revision"] = _detail(head)
    return target


def build_rejection(
    result: Mapping[str, Any],
    error_info: _ErrorInfo,
    ops: Sequence[_Op],
    *,
    history: Sequence[_RecoveryEvent] = (),
) -> dict[str, Any]:
    target: dict[str, Any] = dict(error_info.get("target", {"kind": "pull_request"}))
    pr_target = error_info.get("pr_target", target)
    if "observed" in error_info:
        target["observed"] = error_info["observed"]
    prior = result.get("rejection", {})
    kind = error_info.get("kind", prior.get("kind"))
    recovery = (
        "comment" in result
        or bool(result.get("merge_requested"))
        or kind in ("post_unknown", "patch_unknown")
        or bool(error_info.get("uncertain"))
    )
    preserved: list[dict[str, Any]] = []
    if "comment" in result:
        comment = result["comment"]
        comment_id = comment["comment_id"]
        ref = comment.get("url") or (
            f"https://github.com/{pr_target['repository']}/pull/{pr_target['number']}#issuecomment-{comment_id}"
        )
        preserved.append({"kind": "pr_comment", "ref": _detail(ref), "id": comment_id})
    if result.get("merged"):
        preserved.append({"kind": "merge", "commit": pr_target["revision"]})
    step = error_info.get("step", "input")
    errors = error_info.get("errors")
    if errors is None:
        reason = result["stop_reason"]
        if detail := result.get("stop_detail"):
            reason = f"{reason}: {detail}"
        errors = [{"check": step, "location": step, "message": reason}]
    rejection: dict[str, Any] = {
        "scope": "recovery_required" if recovery else "operation",
        "target": target,
        "errors": [{**item, "message": _detail(item["message"])} for item in errors],
        "preserved": preserved,
        "next_operations": [
            dict(zip(("operation", "when", "effect"), _NEXT_OPERATIONS[key], strict=True)) for key in ops
        ],
        "history": list(history),
    }
    if kind is not None:
        rejection.update(kind=kind, cause=error_info.get("cause", prior.get("cause")))
    return rejection


def finalize(
    record: Mapping[str, Any],
    markdown: str,
    checks: Mapping[str, Any],
    *,
    runner: Any = None,
    registry_path: Path | None = None,
    wait_seconds: int = 0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], float] = time.time,
    attempts_path: Path | None = None,
    base: str | None = None,
) -> dict[str, Any]:
    """検証済みの PR を最終化し、状態の照合が必要な場合は指定の上限まで待つ。"""
    return _finalize(
        record,
        markdown,
        checks,
        runner=runner,
        registry_path=registry_path,
        recovery=_Recovery(wait_seconds, sleep, clock, now),
        attempts_path=attempts_path,
        base=base,
    )


def _finalize(
    record: Mapping[str, Any],
    markdown: str,
    checks: Mapping[str, Any],
    *,
    runner: Any = None,
    registry_path: Path | None = None,
    recovery: _Recovery,
    attempts_path: Path | None = None,
    base: str | None = None,
) -> dict[str, Any]:
    active = poster.GhRunner() if runner is None else runner
    merged = False
    step = "input"
    result: dict[str, Any] = {"outcome": "stopped", "merged": False, "issues": [], "wait": recovery.wait}
    error_info: _ErrorInfo = {"target": _pr_target(record)}
    ops: Sequence[_Op] = ("unclassified",)
    attempts: _Attempts | None = None

    def uncertain() -> bool:
        """書き込みを送った・送ったかもしれない・マージ済みを確かめた、のどれかなら真。"""
        return (
            merged
            or "comment" in result
            or (attempts is not None and (attempts.post is not None or attempts.merge is not None))
        )

    def gh_stop(label: str, error: Exception) -> Stop:
        """gh の呼び出しの失敗を停止にする。不確かなら待ち（record_unconfirmed）、書き込み前なら read_failed。"""
        detail: str | None
        if isinstance(error, poster.CommentError):
            reason = f"external: {label} の取得・検査・書込みに失敗した"
            detail = str(error)
        else:
            reason = f"environment: {label} の実行に必要な入力・コマンドを利用できない"
            detail = None
        if uncertain():
            return Stop(reason, ops=("record_unconfirmed",), blocked_by="record_unconfirmed", detail=detail)
        return Stop(reason, ops=("read_failed",), detail=detail)

    def note_merged() -> None:
        """マージ済みの観測を記録する。記録は消さない。保存できなければ attempt_save で止まる。"""
        if attempts is not None and attempts.merge is None:
            try:
                attempts.record_merge(requested=False)
            except AttemptSaveError as error:
                raise Stop(
                    "environment: マージ済みの観測の記録を保存できない",
                    ops=("attempt_save",),
                    detail=str(error),
                ) from None

    def note_stop(error: Stop) -> None:
        nonlocal ops
        result["stop_reason"] = str(error)
        if error.detail is not None:
            result["stop_detail"] = _detail(error.detail)
        if error.wait_for is not None:
            result["wait_for"] = error.wait_for
        if error.blocked_by is not None:
            result["blocked_by"] = error.blocked_by
        if error.errors is not None:
            error_info["errors"] = error.errors
        if error.observed is not None:
            error_info["observed"] = error.observed
        if error.kind is not None:
            error_info.update(kind=error.kind, cause=error.cause)
        ops = error.ops

    def call[T](label: str, action: Callable[[], T]) -> T:
        """gh を呼ぶ工程。失敗は gh_stop が不確かさで待ちか read_failed を決める。"""
        nonlocal step
        step = label
        try:
            return action()
        except (poster.CommentError, OSError, ValueError) as error:
            raise gh_stop(label, error) from None

    try:
        checked = poster.records.validate_record(dict(record))
        result["round"] = checked["round"]
        error_info["target"] = _pr_target(checked)
        try:
            checked, body = poster._checked_record(checked, checked["planner"]["model"], markdown)
        except poster.CommentError as error:
            cause = error.__cause__
            problems = cause.problems if isinstance(cause, poster.records.RecordError) else [str(error)]
            raise Stop(
                "environment: 状況本文が投稿の条件を満たさない（空・マーカー・上限超過など）",
                ops=("record",),
                errors=_problem_errors("body", problems),
            ) from None
        if checked["outcome"] != "no_fix_needed":
            raise Stop(
                "permission: Fix/Hold/Unverifiedの無いno_fix_needed記録だけを最終化できる", ops=("not_finalizable",)
            )
        head = checked["reviewed_head"]
        repo, pr = checked["pr"]["repository"], checked["pr"]["number"]
        attempts = _Attempts(attempts_path, checked, recovery.now)
        try:
            registry = load_registry(registry_path)
        except WorkspaceError as exc:
            raise Stop(f"environment: projects.toml を読めない（{exc}）", ops=("registry",)) from None
        check_evidence(checks, head, registry.find_repo(repo))

        def read_view() -> dict[str, object]:
            return cast(dict[str, object], poster.view_pr(pr, repo, active, FIELDS))

        def view_at(label: str) -> Callable[[], dict[str, object]]:
            return lambda: call(label, read_view)

        def list_at(label: str) -> list[dict[str, Any]]:
            return call(label, lambda: cast(list[dict[str, Any]], poster.list_comments(repo, pr, active)))

        posted_comment_id: int | None = None
        if attempts.merge is not None:
            # 前回マージを要求した、またはマージ済みを観測した。古い OPEN に見えても投稿・マージを送らない。
            step = "post-merge confirmation"
        view = (
            _confirm_merged(read_view, head, recovery=recovery, delays=(0, 5, 10), detail=None, base=base)
            if attempts.merge is not None
            else _await_ready(
                view_at("PR state/HEAD"), head=head, repo=repo, registry=registry, recovery=recovery, base=base
            )
        )
        merged = view["state"] == "MERGED"
        closing_issues(view, repo)
        if merged:
            note_merged()
            existing = _check_merged_record(checked, lambda: list_at("round history"), recovery=recovery)
            result["comment"] = {"comment_id": existing}
        else:
            round_target(checked, list_at("round history"))
            step = "status posting"
            try:
                if attempts.post is not None:
                    # 前回の呼び出しが POST を試みた。一覧に反映されていなくても重ねて投稿しない。
                    comment = _reconcile_attempted_post(pr, repo, checked, markdown, runner=active, recovery=recovery)
                else:
                    comment = poster.upsert(
                        pr,
                        repo,
                        checked["planner"]["model"],
                        markdown,
                        runner=active,
                        record=checked,
                        before_post=lambda: attempts.record_post(body),
                    )
            except AttemptSaveError as error:
                raise Stop(
                    "environment: 投稿の試行の記録を保存できない（投稿していない）",
                    ops=("attempt_save",),
                    detail=str(error),
                ) from None
            except poster.CommentError as error:
                if error.kind == "patch_unknown" or error.cause == "duplicate":
                    raise _post_stop(error) from None
                stop = gh_stop(step, error)
                stop.kind, stop.cause = error.kind, error.cause
                raise stop from None
            except (OSError, ValueError) as error:
                # 記録は消さない。送ったかもしれない POST はやり直しで照合だけになる。
                stop = gh_stop(step, error)
                if attempts.post is not None:
                    # POST の結果を読めていない。成否不明の書き込みとして kind・cause を残す。
                    stop.kind, stop.cause = "post_unknown", "read_failed"
                raise stop from None
            result["comment"] = comment
            posted_comment_id = cast(int, comment["comment_id"])
            while True:
                _check_posted_record(
                    checked, lambda: list_at("posted round history"), posted_comment_id, recovery=recovery
                )
                # 記録の読み直し後は最新の PR を確認し、PR を待った後は記録の照合に戻る。
                checks_before_wait = recovery.wait["checks"]
                view = _await_ready(
                    view_at("pre-merge HEAD/CI"),
                    head=head,
                    repo=repo,
                    registry=registry,
                    recovery=recovery,
                    base=base,
                )
                merged = view["state"] == "MERGED"
                if merged:
                    # 投稿後にマージを観測した。最後の読み直しが失敗しても、やり直しでマージを再送しない。
                    note_merged()
                if merged or recovery.wait["checks"] == checks_before_wait:
                    break
            if not merged:
                step = "pre-merge closing issues"
                closing_issues(view, repo)
                step = "merge"
                result["merge_requested"] = True
                try:
                    view = _request_merge(
                        repo,
                        pr,
                        head,
                        runner=active,
                        read_view=read_view,
                        recovery=recovery,
                        attempts=attempts,
                        base=base,
                    )
                except AttemptSaveError as error:
                    result.pop("merge_requested")
                    raise Stop(
                        "environment: マージの試行の記録を保存できない（マージを要求していない）",
                        ops=("attempt_save",),
                        detail=str(error),
                    ) from None
        if not result.get("merge_requested"):
            step = "post-merge confirmation"
            view = _confirm_merged(read_view, head, recovery=recovery, delays=(0, 5, 10), detail=None, base=base)
        merged = True
        result["merged"] = True
        merge: dict[str, str] | None = None
        if base is not None:
            # マージ済みの PR が照合先の base に入ったことを確かめる。違えば Issue を更新せず止まる。
            step = "post-merge base"
            if view.get("baseRefName") != base:
                raise _base_mismatch(view, base)
            commit = _merge_commit(view)
            assert commit is not None  # _confirm_merged が mergeCommit.oid を確かめている
            tip = call("base tip", lambda: _base_tip(active, repo, base))
            status = call("merge in base", lambda: _compare_status(active, repo, commit, tip))
            if status not in ("identical", "ahead"):
                raise Stop(
                    "external: merge commit が base の先端から辿れない",
                    ops=("merge_not_in_base",),
                    blocked_by="merge_not_in_base",
                    observed={
                        "state": _observed_value(view.get("state")),
                        "baseRefName": _observed_value(view.get("baseRefName")),
                        "mergeCommit": commit,
                        "baseTip": _observed_value(tip),
                        "compareStatus": _observed_value(status),
                    },
                )
            merge = {"base": base, "commit": commit}
        if posted_comment_id is not None:
            step = "post-merge round history"
            _check_posted_record(
                checked, lambda: list_at("post-merge round history"), posted_comment_id, recovery=recovery
            )
        if merge is not None:
            result["merge"] = merge
        step = "post-merge closing issues"
        # 照合先がある run（issue-to-pr の --merge）の対象 Issue は、
        # 書き込みの直前に claim を照合する終端が記録して閉じる。
        if base is None:
            for number in closing_issues(view, repo):
                issue = call(f"Issue #{number} state", lambda number=number: view_issue(active, repo, number))
                if issue.get("state") == "OPEN":
                    issue = call(f"Issue #{number} close", lambda number=number: _close_issue(active, repo, number))
                if issue.get("state") != "CLOSED":
                    raise Stop("external: 関連IssueがCLOSEDになったことを確認できない", ops=("issue",))
                result["issues"].append(number)
        result["outcome"] = "no_fix_needed"
    except Stop as error:
        note_stop(error)
    except poster.records.RecordError as error:
        result["stop_reason"] = "environment: 状況記録が不正で最終化を開始できない"
        error_info["errors"] = _problem_errors("record", error.problems)
        ops = ("record",)
    except (poster.CommentError, OSError, ValueError) as error:
        # call が止めなかった gh の失敗も、不確かさで待ちか read_failed を決める。
        note_stop(gh_stop(step, error))
    result["merged"] = merged
    if result["outcome"] == "stopped":
        error_info["step"] = step
        error_info["uncertain"] = uncertain() or _attempts_present(attempts_path)
        result["rejection"] = build_rejection(result, error_info, ops, history=recovery.history)
    return result


def _close_issue(runner: Any, repo: str, number: int) -> dict[str, Any]:
    try:
        poster.run_gh(["issue", "close", str(number), "--repo", repo], runner=runner)
    except poster.CommentError as close_error:
        # GitHub の自動 close との競合。1 回だけ読み直し、CLOSED なら更新済みとして続ける。
        try:
            issue = view_issue(runner, repo, number)
        except poster.CommentError as reread_error:
            raise poster.CommentError(f"close: {close_error} / reread: {reread_error}") from None
        if issue.get("state") != "CLOSED":
            # close の失敗を送出し直して call に任せる。マージ済みなら不確かさで待ちになる。
            raise close_error
        return issue
    return view_issue(runner, repo, number)


def read_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise ValueError("invalid JSON") from None
    if not isinstance(value, dict):
        raise ValueError("JSON must be an object")
    return cast(dict[str, Any], value)


def load_merge_target(result_file: Path, record: Mapping[str, Any]) -> str | None:
    """結果ファイルの隣の照合先の記録（merge-target.json）を読み、マージ先の base を返す。無ければ None。

    記録があるのに symlink・通常ファイルでない・形式が不正・記録の PR と別の PR のものなら ValueError。
    """
    path = result_file.parent / MERGE_TARGET_FILE
    if path.is_symlink():
        raise ValueError("merge target must be a regular file, not a symlink")
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError("merge target must be a regular file")
    target = read_object(path)
    if set(target) != {"schema_version", "repository", "pr", "base"}:
        raise ValueError("merge target must have exactly schema_version, repository, pr and base")
    number, base = target["pr"], target["base"]
    if (
        type(target["schema_version"]) is not int
        or target["schema_version"] != 1
        or not isinstance(target["repository"], str)
        or type(number) is not int
        or number < 1
        or not isinstance(base, str)
        or not base
    ):
        raise ValueError("merge target has an invalid value")
    pr = record.get("pr")
    if not isinstance(pr, Mapping) or (
        cast(Mapping[str, Any], pr).get("repository"),
        cast(Mapping[str, Any], pr).get("number"),
    ) != (target["repository"], number):
        raise ValueError("merge target is for a different pull request")
    return base


def collect_result(record: Mapping[str, Any], record_file: Path, result_file: Path, result: Mapping[str, Any]) -> None:
    """保存した最終化の結果を私有の保存先へ写す（Issue #835）。結果・終了コード・出力を変えず、例外を出さない。

    判断の記録を投稿したとき（結果に comment がある）は、その記録も upsert_pr_comment の収集と同じ仮想パスで取る。
    """
    try:
        from tools.review_eval.capture import VirtualRecord, collect

        pr = cast(Mapping[str, Any], record["pr"])
        head = record["reviewed_head"]
        if not isinstance(head, str) or re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head) is None:
            return
        records = [VirtualRecord(f"@finalize/{head[:12]}/result.json", result_file.read_bytes())]
        round_number = record.get("round")
        if result.get("comment") and isinstance(round_number, int) and not isinstance(round_number, bool):
            records.append(VirtualRecord(f"@pr-comment/round-{round_number}/record.json", record_file.read_bytes()))
        collect(
            route="review-fix-planning",
            event="finalize",
            review_dir=None,
            records=records,
            repository=str(pr["repository"]),
            pr=int(pr["number"]),
            context={"outcome": result.get("outcome"), "merged": result.get("merged")},
        )
    except Exception:  # noqa: BLE001 - 収集の失敗で最終化の結果を変えない
        return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record-file", required=True, type=Path)
    parser.add_argument("--body-file", required=True, type=Path)
    parser.add_argument("--checks-file", required=True, type=Path)
    parser.add_argument("--result-file", required=True, type=Path)
    parser.add_argument("--registry", type=Path, default=None)
    parser.add_argument("--wait-seconds", type=int, default=0)
    args = parser.parse_args(argv)
    if args.wait_seconds < 0:
        parser.error("--wait-seconds must be non-negative")
    result: dict[str, Any] = {
        "outcome": "stopped",
        "merged": False,
        "issues": [],
        "wait": _empty_wait(args.wait_seconds),
    }
    history: Sequence[_RecoveryEvent] = ()
    temporary: Path | None = None
    pr_target: dict[str, Any] = {}
    stage = "入力読取り"
    file_kind, path = "record_file", args.record_file
    try:
        record = read_object(path)
        file_kind, path = "body_file", args.body_file
        markdown = path.read_text(encoding="utf-8")
        file_kind, path = "checks_file", args.checks_file
        checks = read_object(path)
        stage = "照合先の読み取り"
        file_kind, path = "merge_target_file", args.result_file.parent / MERGE_TARGET_FILE
        base = load_merge_target(args.result_file, record)
        stage = "結果保存先の準備"
        file_kind, path = "result_file", args.result_file
        destination = path
        if destination.is_symlink() or destination.exists() and not destination.is_file():
            raise ValueError("result must be a regular file, not a symlink")
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=destination.parent,
            prefix=".finalize-result-",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            # 結果の保存に失敗しても、その呼び出しの復旧履歴を stdout に残す。
            recovery = _Recovery(args.wait_seconds)
            result = _finalize(
                record,
                markdown,
                checks,
                registry_path=args.registry,
                recovery=recovery,
                attempts_path=args.result_file.with_name(args.result_file.name + ".attempts.json"),
                base=base,
            )
            history = recovery.history
            pr_target = _pr_target(record)
            stage = "最終化結果の保存"
            stream.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        temporary = None
    except (OSError, ValueError) as error:
        reason = f"environment: {stage}を完了できない"
        result.update(outcome="stopped", stop_reason=reason)
        error_info: _ErrorInfo = {
            "target": {"kind": file_kind, "path": str(path)},
            "errors": [{"check": file_kind, "location": _detail(str(path)), "message": f"{reason}: {error}"}],
        }
        prior_scope = result.get("rejection", {}).get("scope")
        attempts_path = args.result_file.with_name(args.result_file.name + ".attempts.json")
        error_info["uncertain"] = prior_scope == "recovery_required" or _attempts_present(attempts_path)
        if stage == "最終化結果の保存":
            error_info["pr_target"] = pr_target
        cli_op: _Op = "cli_save" if stage == "最終化結果の保存" else "cli_input"
        result["rejection"] = build_rejection(result, error_info, (cli_op,), history=history)
        print(json.dumps(result, ensure_ascii=False))
        print("finalize: environment: input/result file unavailable or invalid", file=sys.stderr)
        return 2
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                print(f"finalize: temporary result remains at {temporary}", file=sys.stderr)
    collect_result(record, args.record_file, destination, result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["outcome"] == "no_fix_needed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
