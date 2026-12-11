"""PR のチェック一覧（gh pr view の statusCheckRollup）の項目の分類と、登録の必須チェックの判定。

GitHub には問い合わせない。取得は呼ぶ側（finalize.py など）が行う。
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict

GREEN_CONCLUSIONS = ("SUCCESS", "NEUTRAL", "SKIPPED")
FAILED_CONCLUSIONS = ("FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE")
PENDING_CHECK_STATUSES = ("QUEUED", "IN_PROGRESS", "PENDING", "REQUESTED", "WAITING")
PENDING_STATUSES = ("PENDING", "EXPECTED")

CheckKind = Literal["success", "pending", "failed", "skipped", "neutral", "unknown"]
NameState = Literal["success", "pending", "failed", "missing"]
OverallState = Literal["success", "waiting", "failed", "head_mismatch", "invalid"]


@dataclass(frozen=True, slots=True)
class CheckClass:
    """1 項目の区分と、診断に使う観測値（check run の status か conclusion、commit status の state など）。"""

    kind: CheckKind
    observed: object


def classify_check(item: Mapping[str, Any]) -> CheckClass:
    """項目を分類する。未完了の check run の結論は null または空文字列になりうる。"""
    kind = item.get("__typename")
    if kind == "CheckRun":
        status, conclusion = item.get("status"), item.get("conclusion")
        if conclusion in FAILED_CONCLUSIONS:
            return CheckClass("failed", conclusion)
        if (
            status in PENDING_CHECK_STATUSES
            and "conclusion" in item
            and (conclusion in (None, "") or conclusion in GREEN_CONCLUSIONS)
        ):
            return CheckClass("pending", status)
        if status == "COMPLETED":
            if conclusion == "SUCCESS":
                return CheckClass("success", conclusion)
            if conclusion == "SKIPPED":
                return CheckClass("skipped", conclusion)
            if conclusion == "NEUTRAL":
                return CheckClass("neutral", conclusion)
            return CheckClass("unknown", conclusion)
        return CheckClass("unknown", status if status not in PENDING_CHECK_STATUSES else conclusion)
    if kind == "StatusContext":
        state = item.get("state")
        if state == "SUCCESS":
            return CheckClass("success", state)
        if state in PENDING_STATUSES:
            return CheckClass("pending", state)
        if state in ("FAILURE", "ERROR"):
            return CheckClass("failed", state)
        return CheckClass("unknown", state)
    return CheckClass("unknown", kind)


def check_name(item: Mapping[str, Any]) -> str | None:
    """check run は name、commit status は context。文字列でなければ None。"""
    value = item.get("context" if item.get("__typename") == "StatusContext" else "name")
    return value if isinstance(value, str) else None


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class RequiredCheck(_Frozen):
    name: str
    state: NameState
    # 同じ名前の全項目の観測値。文字列と None 以外は型の名前にする。
    observed: tuple[str | None, ...]


class RequiredChecks(_Frozen):
    state: OverallState
    checks: tuple[RequiredCheck, ...]


# 必須チェックには成功だけを認める。SKIPPED・NEUTRAL・形の不明も失敗として扱う。
_NAME_STATE: dict[CheckKind, NameState] = {
    "success": "success",
    "pending": "pending",
    "failed": "failed",
    "skipped": "failed",
    "neutral": "failed",
    "unknown": "failed",
}
_RANK: dict[NameState, int] = {"success": 0, "pending": 1, "failed": 2}


def _observed(value: object) -> str | None:
    return value if value is None or isinstance(value, str) else type(value).__name__


def evaluate_required_checks(
    rollup: object, required: Sequence[str], *, head: str, observed_head: object
) -> RequiredChecks:
    """ある HEAD で、登録の必須チェックがすべて成功しているか。

    名前は完全一致で照合し、同じ名前の項目はすべてを見て最も悪い状態を採る。一覧に無い名前は missing
    （その時点で未観測）で、全体は waiting になる（呼ぶ側が待機の上限まで読み直す）。
    """
    if not required:
        raise ValueError("required には 1 件以上の名前を渡す")
    if observed_head != head:
        return RequiredChecks(state="head_mismatch", checks=())
    if not isinstance(rollup, list):
        return RequiredChecks(state="invalid", checks=())
    items = [cast(Mapping[str, Any], item) for item in cast(list[object], rollup) if isinstance(item, Mapping)]
    results: list[RequiredCheck] = []
    for name in required:
        classes = [classify_check(item) for item in items if check_name(item) == name]
        if not classes:
            results.append(RequiredCheck(name=name, state="missing", observed=()))
            continue
        worst = max(classes, key=lambda c: _RANK[_NAME_STATE[c.kind]])
        state = _NAME_STATE[worst.kind]
        results.append(RequiredCheck(name=name, state=state, observed=tuple(_observed(c.observed) for c in classes)))
    states = {result.state for result in results}
    overall: OverallState = (
        "failed" if "failed" in states else "waiting" if states & {"pending", "missing"} else "success"
    )
    return RequiredChecks(state=overall, checks=tuple(results))


def local_verify_argv(command: str) -> list[str]:
    """local_verify を実行・記録・照合する argv。継承した BASH_ENV の起動ファイルで検証が省かれないように外す。"""
    return ["env", "-u", "BASH_ENV", "bash", "-c", command]
