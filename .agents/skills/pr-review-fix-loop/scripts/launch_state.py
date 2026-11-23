"""起動（launch）ごとの有効なレビューの通算と、必須の Fix（H・D1）の連続・初回調査の状態を扱う。

loop.py が起動の記録（run.json の launch）として保存する。モデルは pydantic v2 で、余分なキーを拒否する。
数える判断・必須の Fix・回の識別（review_key）・連続の回数（required_streak）の規則は Spec の 5 節に従う。
この module はモデルと decide の計算・tally/cycle-end の更新の補助に加え、調査の状態の遷移
（investigation --mark の mark_* 関数）と構造修正の push の照合を提供する。

loop.py の _load は sys.modules に登録しないので、from __future__ import annotations を使わない
（diagnostics.py と同じ。pydantic が実行時に型を解決できるようにする）。
"""

import hashlib
import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

# 発火の連続の回数と、1 つの調査の試行の上限
TRIGGER_STREAK = 3
MAX_ATTEMPTS = 2
ACTIVE_STATES = ("pending", "launching", "running")
TERMINAL_STATES = ("completed", "launch_failed", "failed", "timed_out")


class LaunchStateError(Exception):
    """起動の記録の検査の失敗。``check`` は拒否した検査の名前。"""

    def __init__(self, check: str, message: str) -> None:
        super().__init__(message)
        self.check = check


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LaunchReview(_Strict):
    """採否を終えた 1 回の有効なレビュー。同じ review_key の項目は置き換える。"""

    run_id: str
    cycle: int
    head: str
    review_key: str
    input_stems: list[str]
    required: list[str]
    decisions_sha256: str
    source: Literal["tally", "cycle_end"]
    corrected: bool = False
    recorded_at: str


class Trigger(_Strict):
    """調査を発火した回。pending の合わせ直しで末尾の回に結び付け直す。"""

    run_id: str
    cycle: int
    head: str
    review_key: str
    decisions_sha256: str


class Attempt(_Strict):
    """調査の担当の 1 回の起動の試行。消さずに履歴に残す。"""

    number: int
    lookup: str
    request_sha256: str
    launching_at: str
    outcome: Literal["launched", "reset"] | None = None
    evidence: str | None = None
    marked_at: str | None = None
    relaunch_evidence: str | None = None


class InvestigationResult(_Strict):
    """調査の担当の結果の要約（result.json から）。"""

    status: Literal["completed", "launch_failed", "failed", "timed_out"]
    status_reason: str | None
    stop_confirmed: bool
    recommendation: Literal["fix_structure", "clarify_scope", "continue_current"] | None
    result_file: str
    result_sha256: str


class InvestigationVerdict(_Strict):
    """司令塔の裁定（verdict.json から）。"""

    decision: Literal["adopt", "partially_adopt", "reject", "not_applicable"]
    applies_to_head: str
    applies: Literal["yes", "partial", "no", "unknown"]
    verdict_file: str
    verdict_sha256: str


class Investigation(_Strict):
    """1 つの調査。kind は常に initial で、role（initial・additional）で区別する。"""

    kind: Literal["initial"] = "initial"
    n: int
    role: Literal["initial", "additional"]
    state: Literal["pending", "launching", "running", "completed", "launch_failed", "failed", "timed_out", "cancelled"]
    head: str
    trigger: Trigger
    request_dir: str
    reason: str | None = None
    cancel_reason: str | None = None
    created_at: str
    ended_at: str | None = None
    attempts: list[Attempt] = Field(default_factory=list[Attempt])
    result: InvestigationResult | None = None
    verdict: InvestigationVerdict | None = None

    @property
    def name(self) -> str:
        return f"{self.kind}-{self.n}"


class StructuralPush(_Strict):
    """構造修正を push したサイクルの記録。確認表と調査の記録の対応だけを照合する。

    sha は push した SHA、commit は構造修正の commit の SHA（確認表の名前・本文の照合の基準）。
    """

    sha: str
    commit: str
    run_id: str
    cycle: int
    investigation: str
    checks_file: str
    checks_sha256: str


# --- 数える関数 ---------------------------------------------------------------------------------------------------


def counted_decisions(decisions: Sequence[Mapping[str, Any]], input_stems: Collection[str]) -> list[Mapping[str, Any]]:
    """数える判断を求める。前のサイクルの判断の記録から続く判断（inherited・changed）か、出典のレビュー
    ファイル名が確認済みの一覧の入力にある判断（和集合）。7. で足した fix-check の new の Fix は数えない。"""
    stems = set(input_stems)
    counted: list[Mapping[str, Any]] = []
    for decision in decisions:
        if decision.get("change") in ("inherited", "changed"):
            counted.append(decision)
            continue
        sources = cast(list[Any], decision.get("sources") or [])
        if any(isinstance(ref, str) and ref.split("#", 1)[0] in stems for ref in sources):
            counted.append(decision)
    return counted


def required_fix_ids(decisions: Sequence[Mapping[str, Any]], input_stems: Collection[str]) -> list[str]:
    """数える判断のうち必須の Fix（state が fix で、d1 があるか reason が H: で始まる）の ID。元の順。"""
    required: list[str] = []
    for decision in counted_decisions(decisions, input_stems):
        if decision.get("state") != "fix":
            continue
        d1 = decision.get("d1")
        reason = decision.get("reason")
        if isinstance(d1, Mapping) or str(reason).startswith("H:"):
            required.append(str(decision["id"]))
    return required


def decisions_digest(decisions: Sequence[Mapping[str, Any]]) -> str:
    """採否の判断の列の SHA-256。キーを並べた JSON の UTF-8 から求める。"""
    text = json.dumps(list(decisions), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def review_key_of(inputs: Iterable[tuple[str, str, str | None, str | None]]) -> str:
    """回の識別。確認済みの入力の（レビューファイル・SHA-256・候補一覧・SHA-256）の行を並べ替えて
    連結した文字列の SHA-256。HEAD は対象の照合に使い、回の識別には使わない。"""
    lines = sorted(f"{rf}\t{rs}\t{ff or '-'}\t{fs or '-'}" for rf, rs, ff, fs in inputs)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def streak(reviews: Sequence[LaunchReview]) -> int:
    """末尾から、必須の Fix が 1 件以上ある項目が続く数。必須の Fix の無い項目で 0 に戻る。"""
    count = 0
    for review in reversed(reviews):
        if review.required:
            count += 1
        else:
            break
    return count


class Launch(_Strict):
    """起動の記録。valid_reviews・required_streak は reviews から決まる値で、読み込み時に一致を検証する。"""

    id: str
    origin: Literal["new", "continue_from", "launch_from"]
    previous_run_id: str | None = None
    runs: list[str]
    cycles_carried: int
    inv_dir: str
    reviews: list[LaunchReview] = Field(default_factory=list[LaunchReview])
    valid_reviews: int = 0
    required_streak: int = 0
    investigations: list[Investigation] = Field(default_factory=list[Investigation])
    structural_pushes: list[StructuralPush] = Field(default_factory=list[StructuralPush])

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.valid_reviews != len(self.reviews):
            raise ValueError("valid_reviews が reviews の件数と一致しない")
        if self.required_streak != streak(self.reviews):
            raise ValueError("required_streak が reviews から求める連続の回数と一致しない")
        return self


# --- 起動の値の組み立て -------------------------------------------------------------------------------------------


def _dump(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_dump(item) for item in cast(list[Any], value)]
    return value


def rebuilt(launch: Launch, **changes: Any) -> Launch:
    """changes を当てた後、valid_reviews・required_streak を計算し直して検証し直した新しい値。"""
    data = launch.model_dump(mode="json")
    data.update({key: _dump(value) for key, value in changes.items()})
    reviews = [LaunchReview.model_validate(item) for item in cast(list[Any], data["reviews"])]
    data["valid_reviews"] = len(reviews)
    data["required_streak"] = streak(reviews)
    return Launch.model_validate(data)


def new_launch(run_id: str, inv_dir: Path) -> Launch:
    """新しい起動。起動の ID はこの run の run_id。inv_dir は呼び出し側が決める（ディレクトリは作らない）。"""
    return Launch(
        id=run_id,
        origin="new",
        previous_run_id=None,
        runs=[run_id],
        cycles_carried=0,
        inv_dir=str(inv_dir),
    )


def inherited(
    previous: Launch,
    *,
    origin: Literal["continue_from", "launch_from"],
    previous_run_id: str,
    run_id: str,
    cycles_carried: int,
) -> Launch:
    """前の run の起動を引き継ぐ。id・inv_dir・reviews・investigations・structural_pushes はそのまま。"""
    return rebuilt(
        previous,
        origin=origin,
        previous_run_id=previous_run_id,
        runs=[*previous.runs, run_id],
        cycles_carried=cycles_carried,
    )


def restarted(
    *,
    origin: Literal["continue_from", "launch_from"],
    previous_run_id: str,
    run_id: str,
    inv_dir: Path,
    cycles_carried: int,
) -> Launch:
    """前の run に launch が無いとき。引き継げる記録が無いので新しい起動として始める。"""
    return Launch(
        id=run_id,
        origin=origin,
        previous_run_id=previous_run_id,
        runs=[run_id],
        cycles_carried=cycles_carried,
        inv_dir=str(inv_dir),
    )


def register(launch: Launch, entry: LaunchReview) -> Launch:
    """同じ review_key の項目があればその位置で置き換え、無ければ末尾に足す。"""
    reviews = list(launch.reviews)
    for index, existing in enumerate(reviews):
        if existing.review_key == entry.review_key:
            reviews[index] = entry
            break
    else:
        reviews.append(entry)
    return rebuilt(launch, reviews=reviews)


def review_of(launch: Launch, run_id: str, cycle: int) -> LaunchReview | None:
    for review in launch.reviews:
        if review.run_id == run_id and review.cycle == cycle:
            return review
    return None


def initial_of(launch: Launch) -> Investigation | None:
    """role が initial で cancelled でない最初の調査。"""
    for investigation in launch.investigations:
        if investigation.role == "initial" and investigation.state != "cancelled":
            return investigation
    return None


def active_of(launch: Launch) -> Investigation | None:
    """state が ACTIVE_STATES の最後の調査。"""
    active: Investigation | None = None
    for investigation in launch.investigations:
        if investigation.state in ACTIVE_STATES:
            active = investigation
    return active


def summary(launch: Launch, *, cycles_in_run: int) -> dict[str, Any]:
    """status・tally・cycle-end が返す launch。予算上の消費（cycles_consumed）を足す。"""
    data = launch.model_dump(mode="json")
    data["cycles_consumed"] = launch.cycles_carried + cycles_in_run
    return data


# --- 初回調査の判定 -----------------------------------------------------------------------------------------------


def _trigger_of(review: LaunchReview) -> Trigger:
    return Trigger(
        run_id=review.run_id,
        cycle=review.cycle,
        head=review.head,
        review_key=review.review_key,
        decisions_sha256=review.decisions_sha256,
    )


def _streak_after(launch: Launch, review_key: str) -> int:
    """ある review_key の項目より後の reviews だけの連続の回数。項目が無ければ 0。"""
    for index, review in enumerate(launch.reviews):
        if review.review_key == review_key:
            return streak(launch.reviews[index + 1 :])
    return 0


def _trigger_holds(launch: Launch, investigation: Investigation) -> bool:
    if investigation.role == "initial":
        return launch.required_streak >= TRIGGER_STREAK
    initial = initial_of(launch)
    if initial is None:
        return False
    return _streak_after(launch, initial.trigger.review_key) >= TRIGGER_STREAK


def _next_request_dir(launch: Launch) -> tuple[int, str]:
    """inv_dir/initial-<n> が存在せず、どの調査の request_dir でもない最小の n とそのパス。"""
    inv_dir = Path(launch.inv_dir)
    used = {investigation.request_dir for investigation in launch.investigations}
    n = 1
    while True:
        candidate = str(inv_dir / f"initial-{n}")
        if not Path(candidate).exists() and candidate not in used:
            return n, candidate
        n += 1


def _last_terminal(launch: Launch) -> Investigation | None:
    terminal: Investigation | None = None
    for investigation in launch.investigations:
        if investigation.state in TERMINAL_STATES:
            terminal = investigation
    return terminal


def _replace_investigation(launch: Launch, original: Investigation, updated: Investigation) -> Launch:
    """一覧の中の original と同じ位置の調査を置き換える。合わせ直しで n が変わっても、(kind, n) の
    一致では別の調査を指してしまうので、元の値との同一性で位置を決める。"""
    investigations = list(launch.investigations)
    for index, item in enumerate(investigations):
        if item is original:
            investigations[index] = updated
            return rebuilt(launch, investigations=investigations)
    raise LaunchStateError("investigation", "置き換える調査が起動の記録に無い")


def decide(launch: Launch, *, now: str) -> tuple[Launch, dict[str, Any]]:
    """Spec 5.3 節の表で次にすることを決める。戻り値は更新した起動と action の dict。"""

    def action_dict(action: str, investigation: Investigation | None, request_dir: str | None) -> dict[str, Any]:
        return {
            "action": action,
            "investigation": investigation.model_dump(mode="json") if investigation is not None else None,
            "inv_dir": launch.inv_dir,
            "request_dir": request_dir,
        }

    active = active_of(launch)
    if active is not None and active.state == "pending":
        launched = any(attempt.outcome == "launched" for attempt in active.attempts)
        if not launched:
            if _trigger_holds(launch, active):
                last = launch.reviews[-1]
                new_trigger = _trigger_of(last)
                n = active.n
                request_dir = active.request_dir
                # request_dir は依頼（HEAD・review_key・採否）ごとに決める。run_id・cycle だけが
                # 変わっても（作り直した run・同じ回の再判定）同じ依頼なら同じ request_dir で再開する
                same_request = (
                    new_trigger.head == active.trigger.head
                    and new_trigger.review_key == active.trigger.review_key
                    and new_trigger.decisions_sha256 == active.trigger.decisions_sha256
                )
                if not same_request and Path(active.request_dir).exists():
                    # 残った準備物を上書きしないよう新しい n と request_dir を一緒に取り替える
                    n, request_dir = _next_request_dir(launch)
                updated = active.model_copy(
                    update={"trigger": new_trigger, "head": last.head, "n": n, "request_dir": request_dir}
                )
                launch = _replace_investigation(launch, active, updated)
                action = "exhausted" if len(active.attempts) >= MAX_ATTEMPTS else "start"
                return launch, action_dict(action, updated, request_dir)
            reason = (
                f"必須の Fix の連続が {launch.required_streak} 回で、"
                f"発火の条件（{TRIGGER_STREAK} 回）を満たさなくなった"
            )
            cancelled = active.model_copy(update={"state": "cancelled", "cancel_reason": reason})
            launch = _replace_investigation(launch, active, cancelled)
            active = active_of(launch)
        else:
            action = "exhausted" if len(active.attempts) >= MAX_ATTEMPTS else "start"
            return launch, action_dict(action, active, active.request_dir)
    if active is not None:
        if active.state == "launching":
            return launch, action_dict("reconcile_launch", active, active.request_dir)
        if active.state == "running":
            return launch, action_dict("confirm", active, active.request_dir)
    terminal = _last_terminal(launch)
    if terminal is not None and terminal.result is not None and not terminal.result.stop_confirmed:
        return launch, action_dict("confirm", terminal, terminal.request_dir)
    if initial_of(launch) is None and launch.required_streak >= TRIGGER_STREAK and launch.reviews:
        n, request_dir = _next_request_dir(launch)
        last = launch.reviews[-1]
        investigation = Investigation(
            n=n,
            role="initial",
            state="pending",
            head=last.head,
            trigger=_trigger_of(last),
            request_dir=request_dir,
            created_at=now,
        )
        launch = rebuilt(launch, investigations=[*launch.investigations, investigation])
        return launch, action_dict("start", investigation, request_dir)
    initial = initial_of(launch)
    if (
        initial is not None
        and initial.state == "completed"
        and initial.result is not None
        and initial.result.stop_confirmed
        and not any(item.role == "additional" and item.state != "cancelled" for item in launch.investigations)
        and _streak_after(launch, initial.trigger.review_key) >= TRIGGER_STREAK
    ):
        return launch, action_dict("consider_additional", None, None)
    return launch, action_dict("none", None, None)


def cycle_end_update(launch: Launch, entry: LaunchReview, *, outcome: str) -> tuple[Launch, bool]:
    """cycle-end での照合。記録の値で補い・訂正し、launch_skipped に当たるかを返す。"""
    existing = review_of(launch, entry.run_id, entry.cycle)
    if existing is None:
        for review in launch.reviews:
            if review.review_key == entry.review_key:
                existing = review
                break
    if existing is not None and existing.required == entry.required:
        return launch, False
    corrected = entry.model_copy(
        update={
            "corrected": existing is not None,
            "source": existing.source if existing is not None else "cycle_end",
        }
    )
    updated = register(launch, corrected)
    skipped = outcome == "fixes_pushed" and initial_of(updated) is None and updated.required_streak >= TRIGGER_STREAK
    return updated, skipped


# --- 調査の状態の遷移（investigation --mark） ---------------------------------------------------------------------


def mark_launching(launch: Launch, *, lookup: str, request_sha256: str, inputs_head: str, now: str) -> Launch:
    """担当を起動する直前の試行の予約。pending で、準備した依頼が今の判定と一致し、試行が残るときだけ。

    起動した試行がある pending（relaunch の後）は、reviews の末尾が作り直した run や採否のやり直しで
    変わっていても、前の試行と同じ依頼（request.md の SHA-256・対象の HEAD）なら起動し直しを受け付ける。
    """
    active = active_of(launch)
    if active is None or active.state != "pending":
        state = active.state if active is not None else "無し"
        raise LaunchStateError("state", f"起動を待っている調査が無い（状態: {state}）")
    launched = [attempt for attempt in active.attempts if attempt.outcome == "launched"]
    if launched:
        # relaunch 後の起動し直し。reviews の末尾とではなく、起動した試行の依頼と同じことを照合する
        if request_sha256 != launched[-1].request_sha256:
            raise LaunchStateError(
                "request",
                "request.md の SHA-256 が起動した試行の依頼と違う。起動し直しは同じ request_dir の同じ依頼で行う",
            )
    else:
        if not _trigger_holds(launch, active):
            raise LaunchStateError("trigger", "発火の条件が崩れたので、この調査は起動できない")
        if not launch.reviews:
            raise LaunchStateError("request", "有効なレビューが無いので、準備した依頼を照合できない")
        last = launch.reviews[-1]
        if active.trigger.review_key != last.review_key or active.trigger.decisions_sha256 != last.decisions_sha256:
            raise LaunchStateError(
                "request", "準備した依頼の回・採否のハッシュが最新の有効なレビューと違う。今の採否で依頼を準備し直す"
            )
    if inputs_head != active.trigger.head:
        raise LaunchStateError(
            "request", f"inputs.json の target.head_sha が調査の対象の HEAD {active.trigger.head[:12]} と違う"
        )
    if len(active.attempts) >= MAX_ATTEMPTS:
        raise LaunchStateError(
            "attempts",
            f"調査の試行が上限（{MAX_ATTEMPTS} 回）に達している。"
            "launch_failed の result.json を書いて --mark ended にする",
        )
    attempt = Attempt(number=len(active.attempts) + 1, lookup=lookup, request_sha256=request_sha256, launching_at=now)
    updated = active.model_copy(update={"state": "launching", "attempts": [*active.attempts, attempt]})
    return _replace_investigation(launch, active, updated)


def mark_launched(launch: Launch, *, evidence: str, now: str) -> Launch:
    """起動の痕跡を記録して running にする。launching のときだけ。"""
    active = active_of(launch)
    if active is None or active.state != "launching" or not active.attempts:
        raise LaunchStateError("state", "起動を予約した調査（launching）が無い")
    attempt = active.attempts[-1].model_copy(update={"outcome": "launched", "evidence": evidence, "marked_at": now})
    updated = active.model_copy(update={"state": "running", "attempts": [*active.attempts[:-1], attempt]})
    return _replace_investigation(launch, active, updated)


def mark_reset(launch: Launch, *, evidence: str, now: str) -> tuple[Launch, dict[str, Any]]:
    """試行の処理も痕跡も無いと確かめたとき、pending に戻して判定し直す。試行は履歴に残す。"""
    active = active_of(launch)
    if active is None or active.state != "launching" or not active.attempts:
        raise LaunchStateError("state", "起動を予約した調査（launching）が無い")
    attempt = active.attempts[-1].model_copy(update={"outcome": "reset", "evidence": evidence, "marked_at": now})
    updated = active.model_copy(update={"state": "pending", "attempts": [*active.attempts[:-1], attempt]})
    return decide(_replace_investigation(launch, active, updated), now=now)


def mark_relaunch(launch: Launch, *, evidence: str, now: str) -> Launch:
    """起動した試行の停止を確かめた後の起動し直し。試行は launched のまま残し、根拠を足して pending に戻す。"""
    active = active_of(launch)
    if active is None or active.state != "running" or not active.attempts:
        raise LaunchStateError("state", "実行中の調査（running）が無い")
    if len(active.attempts) >= MAX_ATTEMPTS:
        raise LaunchStateError(
            "attempts",
            f"調査の試行が上限（{MAX_ATTEMPTS} 回）に達している。"
            "launch_failed の result.json を書いて --mark ended にする",
        )
    attempt = active.attempts[-1].model_copy(update={"relaunch_evidence": evidence})
    updated = active.model_copy(update={"state": "pending", "attempts": [*active.attempts[:-1], attempt]})
    return _replace_investigation(launch, active, updated)


def ended_target(launch: Launch) -> Investigation:
    """--mark ended の結果を記録する調査。running・pending の active か、無ければ停止未確認の最後の終端。

    pending から launch_failed だけを受け付ける制限は、結果を読んだ後の mark_ended が照合する。
    """
    active = active_of(launch)
    if active is not None:
        if active.state in ("running", "pending"):
            return active
        raise LaunchStateError("state", f"調査 {active.name} は {active.state}。先に起動の痕跡を確かめる")
    terminal = _last_terminal(launch)
    if terminal is not None and terminal.result is not None and not terminal.result.stop_confirmed:
        return terminal
    raise LaunchStateError("state", "結果を記録する調査が無い")


def mark_ended(
    launch: Launch, *, result: InvestigationResult, verdict: InvestigationVerdict | None, now: str
) -> Launch:
    """結果と裁定を記録して終端にする。終端の記録し直しは前の記録の停止未確認のときだけ。"""
    target = ended_target(launch)
    if target.state == "pending" and result.status != "launch_failed":
        raise LaunchStateError("state", "pending からは launch_failed（起動前に止めた場合）だけ記録できる")
    if result.status == "completed" and result.stop_confirmed and verdict is None:
        raise LaunchStateError("result", "completed で停止確認済みの調査には裁定（verdict.json）が要る")
    updated = target.model_copy(update={"state": result.status, "result": result, "verdict": verdict, "ended_at": now})
    return _replace_investigation(launch, target, updated)


def mark_additional(launch: Launch, *, reason: str, now: str) -> tuple[Launch, dict[str, Any]]:
    """decide が consider_additional を返すときだけ、追加の調査の pending を足して判定し直す。"""
    launch, action = decide(launch, now=now)
    if action["action"] != "consider_additional":
        raise LaunchStateError("trigger", f"追加の調査の条件が成立しない（今の判定: {action['action']}）")
    n, request_dir = _next_request_dir(launch)
    last = launch.reviews[-1]
    investigation = Investigation(
        n=n,
        role="additional",
        state="pending",
        head=last.head,
        trigger=_trigger_of(last),
        request_dir=request_dir,
        reason=reason,
        created_at=now,
    )
    launch = rebuilt(launch, investigations=[*launch.investigations, investigation])
    return decide(launch, now=now)


def structural_push(
    launch: Launch,
    *,
    sha: str,
    commit: str,
    run_id: str,
    cycle: int,
    checks_file: str,
    checks_text: str,
    checks_sha256: str,
) -> Launch:
    """構造修正の push の記録。差分からは推測せず、確認表と調査の記録の対応だけを照合する。

    sha は push した SHA、commit は構造修正の commit の SHA。確認表の本文には commit の完全な SHA が要る。
    確認表が複数の調査を参照する・どの調査も参照しないときは拒否し、参照できるのは初回調査
    （role: initial）だけとする（追加の調査は構造修正の push の根拠にしない）。
    """
    if commit not in checks_text:
        raise LaunchStateError("structural", f"確認表に構造修正の commit の SHA {commit[:12]} が無い")
    referenced = [
        investigation
        for investigation in launch.investigations
        if investigation.result is not None
        and investigation.verdict is not None
        and investigation.result.result_file in checks_text
        and investigation.verdict.verdict_file in checks_text
    ]
    if len(referenced) != 1:
        raise LaunchStateError(
            "structural",
            f"確認表が参照する調査（result.json・verdict.json の両方のパスがあるもの）が"
            f"{len(referenced)} 件。ちょうど 1 件が要る",
        )
    investigation = referenced[0]
    if investigation.role != "initial":
        raise LaunchStateError(
            "structural",
            f"確認表が参照する調査 {investigation.name} は追加の調査（role: additional）。"
            "構造修正の push の根拠にできるのは初回調査だけ",
        )
    if investigation.state != "completed" or investigation.result is None or not investigation.result.stop_confirmed:
        raise LaunchStateError(
            "structural", f"確認表が参照する調査 {investigation.name} が completed・停止確認済みでない"
        )
    if investigation.verdict is None or investigation.verdict.decision not in ("adopt", "partially_adopt"):
        raise LaunchStateError(
            "structural", f"確認表が参照する調査 {investigation.name} の裁定が adopt・partially_adopt でない"
        )
    push = StructuralPush(
        sha=sha,
        commit=commit,
        run_id=run_id,
        cycle=cycle,
        investigation=investigation.name,
        checks_file=checks_file,
        checks_sha256=checks_sha256,
    )
    return rebuilt(launch, structural_pushes=[*launch.structural_pushes, push])
