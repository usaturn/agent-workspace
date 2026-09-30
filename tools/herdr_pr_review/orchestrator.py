"""run_review: herdr のタブにレビュアーを起動し、全員の完了後に review-fix-planning を起動する。

1. 同じ PR のタブ・エージェントがあれば RunConflictError を、成果物の場所（reviews/ と public/reviews/）を
   読めなければ ArtifactError を、何も作らずに送出する
2. タブを作り、レビュアーの数のペインを格子状に分割する
3. 全ペインで起動コマンドを実行し、検出と入力可能（idle・done）を待つ
4. 種別から指示を組み立て、名前を付けて送る。timeout・stalled になった送信は再送しない
5. herdr の状態と、送信後の成果物の書き込み（artifacts.py）で完了を判定する。
   成果物の場所を読めない間は記録を止めて待機を続け、読めるようになった後にその間の書き込みを検出する
6. 全員が完了したら、同じタブの新しいペインで planner を起動して review-fix-planning を送る。
   planner のペインを作れなければ、例外にせず planner を launch_failed として planning_failed を返す

作ったタブとペインは閉じない。待機はすべて Clock で行う。
署名の定義元は interfaces.rst、判定の規則は #450 と #464 の Spec。
"""

import contextlib
import enum
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from tools.herdr_pr_review.artifacts import (
    ArtifactError,
    ArtifactWatcher,
    EvidenceLedger,
    planning_review_dir,
    review_dirs_for_number,
)
from tools.herdr_pr_review.herdr import (
    INPUT_READY_STATUSES,
    AgentStatus,
    HerdrClient,
    HerdrError,
    HerdrErrorCode,
    SplitDirection,
)
from tools.herdr_pr_review.instructions import (
    PR_REVIEW_SKILL,
    REVIEW_FIX_PLANNING_SKILL,
    InstructionError,
    NamingError,
    agent_name_prefix,
    build_instruction,
    planner_agent_name,
    pr_review_args,
    review_fix_planning_args,
    reviewer_agent_name,
    tab_label,
)
from tools.herdr_pr_review.models import (
    AgentEntry,
    Clock,
    PullRequestTarget,
    ReviewConfig,
    RunConflictError,
    RunResult,
    RunStatus,
    SkillSyntax,
    SlotResult,
    SlotRole,
    SlotStatus,
)
from tools.herdr_pr_review.phase_runtime import StartupRequest, launch_and_wait

REVIEW_POLL_INTERVAL_SECONDS = 5.0
PROMPT_TIMEOUT_MS = 15_000
SETTLE_CONFIRMATIONS = 2
EVIDENCE_GRACE_SECONDS = 120.0
PANE_TAIL_LINES = 20
NOTIFICATION_TITLE_PREFIX = "herdr-pr-review"
_STALLED_MESSAGE = (
    "指示を送った後 5 秒以内に turn の開始を確認できませんでした。二重送信を避けるため再送しません。"
    "ペインを確認し、入力欄に指示が残っていれば Enter で送信してください"
)


def grid_shape(count: int) -> tuple[int, int]:
    """count 件のペインを並べる格子の (行数, 列数)。列数は ceil(sqrt(count))。"""
    if count < 1:
        raise ValueError(f"count must be 1 or greater: {count}")
    columns = math.isqrt(count - 1) + 1
    return -(-count // columns), columns


class _Delivery(enum.Enum):
    STARTED = "started"
    STALLED = "stalled"


@dataclass
class _Slot:
    """1つのペインのエージェントの作業状態。status が None の間は未確定。"""

    role: SlotRole
    position: int | None
    entry: AgentEntry
    pane_id: str
    status: SlotStatus | None = None
    detail: str = ""
    kind: str | None = None
    agent_name: str | None = None
    artifact: Path | None = None
    launched_at: float = 0.0
    sent_at: float = 0.0
    last_status: AgentStatus | None = None
    last_error: HerdrError | None = None
    stalled: bool = False
    seen_active: bool = False
    writable_before: bool = False
    settled_streak: int = 0
    settled_since: float | None = None
    blocked_notified: bool = False
    error_notified: bool = False
    evidence_notified: bool = False

    def describe(self) -> str:
        label = "planner" if self.position is None else f"r{self.position}"
        name = "" if self.agent_name is None else f"、{self.agent_name}"
        return f"{label}（{self.entry.command}、ペイン {self.pane_id}{name}）"

    def result(self) -> SlotResult:
        if self.status is None:
            raise RuntimeError(f"slot is not finished: {self.describe()}")
        return SlotResult(
            role=self.role,
            position=self.position,
            command=self.entry.command,
            status=self.status,
            pane_id=self.pane_id,
            agent_name=self.agent_name,
            kind=self.kind,
            artifact=self.artifact,
            detail=self.detail,
        )


class _Notifier:
    """利用者への通知。通知の失敗で制御を止めない（結果は RunResult に残る）。"""

    def __init__(self, herdr: HerdrClient, target: PullRequestTarget) -> None:
        self._herdr = herdr
        self._title = f"{NOTIFICATION_TITLE_PREFIX} {tab_label(target)}"

    def send(self, body: str) -> None:
        try:
            self._herdr.notify(self._title, body=body)
        except HerdrError:
            return


@dataclass
class _ArtifactPoller:
    """成果物の書き込みを ledger へ記録する。

    成果物の場所を読めない観測では記録せず、その間に帰属の候補になったレビュアーを回復後の最初の記録まで保持する。
    watcher は読めない間も前回読めた状態を基準に保つため、読めない間の書き込みは回復後に検出される。
    """

    watcher: ArtifactWatcher
    ledger: EvidenceLedger
    notifier: _Notifier
    error: ArtifactError | None = None  # 最後の観測で読めなければ、そのエラー
    held: set[int] = field(default_factory=set[int])

    def poll(self, now: float, candidates: set[int], *, unfinished: set[int]) -> None:
        try:
            writes = self.watcher.poll(now)
        except ArtifactError as error:
            if self.error is None:  # 読めない区間ごとに1回通知する
                self.notifier.send(f"{error}。読めるようになるまで、レビュー待ちの上限まで待機を続けます")
            self.error = error
            self.held |= candidates
            return
        self.ledger.record(writes, candidates=candidates | (self.held & unfinished))
        self.error = None
        self.held.clear()


def run_review(
    target: PullRequestTarget,
    config: ReviewConfig,
    syntax: SkillSyntax,
    herdr: HerdrClient,
    *,
    repo_root: Path,
    clock: Clock,
) -> RunResult:
    """レビュアーを起動して完了を待ち、全員が完了したら planner を起動する。"""
    if not repo_root.is_absolute():
        raise ValueError(f"repo_root must be an absolute path: {repo_root}")
    _check_conflicts(herdr, target)
    # 何も作る前に、後の段階が読む成果物の場所をすべて読めることを確かめる。watcher の状態は基準の初期値になる
    watcher = ArtifactWatcher(target, repo_root)
    review_dirs_for_number(target, repo_root)
    notifier = _Notifier(herdr, target)
    created = herdr.create_tab(label=tab_label(target), cwd=repo_root)
    panes = _create_grid(herdr, created.root_pane.pane_id, len(config.reviewers), cwd=repo_root)
    reviewers = [
        _Slot(role=SlotRole.REVIEWER, position=position, entry=entry, pane_id=pane)
        for position, (entry, pane) in enumerate(zip(config.reviewers, panes, strict=True), start=1)
    ]
    _launch(herdr, clock, reviewers, timeout_s=config.detect_timeout_seconds, notifier=notifier)
    with contextlib.suppress(ArtifactError):  # 読めなければ事前確認の基準を残す（前回読めた状態を基準に保つ）
        watcher.rebase()
    _instruct_reviewers(herdr, clock, target, syntax, reviewers, notifier=notifier)
    _await_reviews(herdr, clock, reviewers, watcher, timeout_s=config.review_timeout_seconds, notifier=notifier)
    results = tuple(slot.result() for slot in reviewers)
    tab_id = created.tab.tab_id
    failed = [slot for slot in reviewers if slot.status is not SlotStatus.COMPLETED]
    if failed:
        lines = "\n".join(f"- {slot.describe()}: {slot.status}" for slot in failed)
        notifier.send(
            "完了しなかったレビュアーがあるため、review-fix-planning を起動しませんでした"
            f"（{len(failed)}/{len(reviewers)} 件）\n{lines}"
        )
        return RunResult(target=target, tab_id=tab_id, status=RunStatus.REVIEW_FAILED, reviewers=results)
    planner = _run_planner(herdr, clock, target, config, syntax, reviewers, repo_root=repo_root, notifier=notifier)
    if planner.status is SlotStatus.COMPLETED:
        status = RunStatus.PLANNING_STARTED
        notifier.send(
            f"全レビュアー（{len(reviewers)} 件）の完了を確認し、"
            f"review-fix-planning を起動しました（ペイン {planner.pane_id}）"
        )
    else:
        status = RunStatus.PLANNING_FAILED
        notifier.send(
            f"全レビュアーの完了は確認しましたが、review-fix-planning を起動できませんでした（{planner.status}）"
        )
    return RunResult(target=target, tab_id=tab_id, status=status, reviewers=results, planner=planner)


def _check_conflicts(herdr: HerdrClient, target: PullRequestTarget) -> None:
    """同じ PR のタブ（label）とエージェント（名前の接頭辞）があれば、何も作らずに停止する。"""
    label = tab_label(target)
    prefix = agent_name_prefix(target)
    tab_taken = any(tab.label == label for tab in herdr.list_tabs())
    names = sorted(
        {agent.name for agent in herdr.list_agents() if agent.name is not None and agent.name.startswith(prefix)}
    )
    if tab_taken or names:
        raise RunConflictError(tab_label=label if tab_taken else None, agent_names=names)


def _create_grid(herdr: HerdrClient, root_pane: str, count: int, *, cwd: Path) -> list[str]:
    """行優先（左上から右へ、次の行へ）の並び順でペイン ID を返す。最後の行は左の列から埋める。"""
    rows, columns = grid_shape(count)
    last_row = count - (rows - 1) * columns
    tops = [root_pane]
    for _ in range(1, columns):
        tops.append(herdr.split_pane(tops[-1], direction=SplitDirection.RIGHT, cwd=cwd).pane_id)
    grid: list[list[str]] = []
    for column, top in enumerate(tops):
        cells = [top]
        for _ in range(1, rows if column < last_row else rows - 1):
            cells.append(herdr.split_pane(cells[-1], direction=SplitDirection.DOWN, cwd=cwd).pane_id)
        grid.append(cells)
    return [grid[column][row] for row in range(rows) for column in range(columns) if row < len(grid[column])]


def _fail(slot: _Slot, status: SlotStatus, detail: str, notifier: _Notifier) -> None:
    slot.status = status
    slot.detail = detail
    notifier.send(f"{slot.describe()}: {detail}")


def _observe(herdr: HerdrClient, slot: _Slot) -> AgentStatus | None:
    """エージェントの状態を観測して記録する。取得できなければ None。"""
    try:
        info = herdr.get_agent(slot.pane_id)
    except HerdrError as error:
        slot.last_error = error
        slot.last_status = None
        return None
    slot.last_error = None
    slot.last_status = info.agent_status
    slot.kind = info.agent
    return info.agent_status


def _notify_blocked(slot: _Slot, status: AgentStatus | None, notifier: _Notifier, *, phase: str) -> None:
    """blocked に入るたびに1回通知する。応答はしない。"""
    if status is not AgentStatus.BLOCKED:
        slot.blocked_notified = False
        return
    if not slot.blocked_notified:
        slot.blocked_notified = True
        notifier.send(
            f"{slot.describe()}: {phase}に承認・質問の画面で止まっています。"
            "自動では応答しません。ペインで対応してください（待機は続けます）"
        )


def _pane_tail(herdr: HerdrClient, pane_id: str) -> str:
    try:
        text = herdr.read_pane(pane_id, lines=PANE_TAIL_LINES)
    except HerdrError as error:
        return f"（ペインの出力を読めませんでした: {error}）"
    return f"ペインの出力の末尾:\n{text}"


def _launch(herdr: HerdrClient, clock: Clock, slots: Sequence[_Slot], *, timeout_s: int, notifier: _Notifier) -> None:
    """共通 runtime で全ペインを起動・検出し、旧 run の SlotResult 表現へ変換する。"""
    by_pane = {slot.pane_id: slot for slot in slots}

    def report_status(pane_id: str, status: AgentStatus | None) -> None:
        _notify_blocked(by_pane[pane_id], status, notifier, phase="起動後")

    outcomes = launch_and_wait(
        herdr,
        clock,
        tuple(StartupRequest(pane_id=slot.pane_id, command=slot.entry.command) for slot in slots),
        timeout_s=timeout_s,
        on_status=report_status,
    )
    for slot, outcome in zip(slots, outcomes, strict=True):
        slot.launched_at = outcome.started_at or 0.0
        slot.last_status = outcome.last_status
        slot.last_error = outcome.last_error
        if outcome.agent is not None:
            slot.kind = outcome.agent.agent
        if outcome.launch_error is not None:
            _fail(
                slot, SlotStatus.LAUNCH_FAILED, f"起動コマンドを実行できませんでした: {outcome.launch_error}", notifier
            )
        elif not outcome.ready:
            _fail_startup(herdr, slot, timeout_s, notifier)


def _last_observation(slot: _Slot) -> str:
    if slot.last_status is not None:
        return f"最後の状態: {slot.last_status}"
    return f"最後の観測では状態を取得できませんでした。最後の herdr の応答: {slot.last_error}"


def _fail_startup(herdr: HerdrClient, slot: _Slot, timeout_s: int, notifier: _Notifier) -> None:
    limit = f"検出待ちの上限（{timeout_s} 秒）"
    if slot.last_status is AgentStatus.BLOCKED:
        status, reason = SlotStatus.BLOCKED, f"承認・質問の画面で止まったまま、{limit}を超えました"
    elif slot.kind is None:  # get_agent が一度も成功していない
        error = "" if slot.last_error is None else f"（最後の herdr の応答: {slot.last_error}）"
        status, reason = SlotStatus.LAUNCH_FAILED, f"{limit}までにエージェントを検出できませんでした{error}"
    else:
        status, reason = (
            SlotStatus.LAUNCH_FAILED,
            f"エージェント（種別 {slot.kind}）を検出しましたが、{limit}までに入力を受け付ける状態（idle・done）に"
            f"なりませんでした（{_last_observation(slot)}）",
        )
    _fail(slot, status, f"{reason}\n{_pane_tail(herdr, slot.pane_id)}", notifier)


def _deliver(
    herdr: HerdrClient,
    clock: Clock,
    slot: _Slot,
    *,
    skill: str,
    args: str,
    syntax: SkillSyntax,
    name_for: Callable[[str], str],
    notifier: _Notifier,
) -> _Delivery | None:
    """指示を組み立て、名前を付けて送る。送れなければスロットを確定して None を返す。"""
    kind = slot.kind or ""
    try:
        text = build_instruction(slot.entry, kind=kind, skill=skill, args=args, syntax=syntax)
        name = name_for(kind)
    except (InstructionError, NamingError) as error:
        _fail(slot, SlotStatus.KIND_UNRESOLVED, str(error), notifier)
        return None
    try:
        herdr.rename_agent(slot.pane_id, name)
    except HerdrError as error:
        detail = f"エージェントに名前 {name} を付けられなかったため、指示を送っていません: {error}"
        _fail(slot, SlotStatus.PROMPT_FAILED, detail, notifier)
        return None
    slot.agent_name = name
    slot.sent_at = clock.monotonic()
    try:
        herdr.prompt_agent(slot.pane_id, text, timeout_ms=PROMPT_TIMEOUT_MS)
    except HerdrError as error:
        if error.code == HerdrErrorCode.TIMEOUT:
            return _Delivery.STARTED  # 活動を観測した後の timeout。turn は進行中で、再送しない
        if error.code == HerdrErrorCode.AGENT_PROMPT_STALLED:
            return _Delivery.STALLED
        _fail(slot, SlotStatus.PROMPT_FAILED, f"指示を送れませんでした: {error}", notifier)
        return None
    return _Delivery.STARTED


def _instruct_reviewers(
    herdr: HerdrClient,
    clock: Clock,
    target: PullRequestTarget,
    syntax: SkillSyntax,
    reviewers: Sequence[_Slot],
    *,
    notifier: _Notifier,
) -> None:
    """入力可能になったレビュアーへ、並び順に pr-review の指示を送る。"""
    args = pr_review_args(target)
    for position, slot in enumerate(reviewers, start=1):
        if slot.status is not None:
            continue
        name_for = partial(reviewer_agent_name, target, position)
        delivery = _deliver(
            herdr, clock, slot, skill=PR_REVIEW_SKILL, args=args, syntax=syntax, name_for=name_for, notifier=notifier
        )
        if delivery is _Delivery.STARTED:
            slot.seen_active = True
            slot.writable_before = True
        elif delivery is _Delivery.STALLED:
            slot.stalled = True
            notifier.send(f"{slot.describe()}: {_STALLED_MESSAGE}。完了の監視は続けます")


def _track_settled(slot: _Slot, status: AgentStatus | None, now: float) -> None:
    """idle・done が続いた観測の回数と、落ち着いた時刻を記録する。"""
    if status in INPUT_READY_STATUSES:
        slot.settled_streak += 1
        if slot.settled_since is None:
            slot.settled_since = now
    else:
        slot.settled_streak = 0
        slot.settled_since = None


def _notify_error(slot: _Slot, notifier: _Notifier) -> None:
    """状態を取得できなくなったときに1回通知する。"""
    if slot.last_error is None:
        slot.error_notified = False
        return
    if not slot.error_notified:
        slot.error_notified = True
        notifier.send(
            f"{slot.describe()}: エージェントの状態を取得できません（{slot.last_error}）。"
            "レビュー待ちの上限まで待機を続けます"
        )


def _notify_missing_evidence(slot: _Slot, now: float, notifier: _Notifier) -> None:
    """落ち着いたまま成果物を受け取れない状態が続いたら1回通知する。"""
    if slot.evidence_notified or slot.settled_streak < SETTLE_CONFIRMATIONS or slot.settled_since is None:
        return
    if slot.stalled and not slot.seen_active:
        return  # stalled の通知で足りる
    if now - slot.settled_since < EVIDENCE_GRACE_SECONDS:
        return
    slot.evidence_notified = True
    notifier.send(
        f"{slot.describe()}: herdr の状態は idle・done ですが、送信後のレビュー成果物の作成・更新を確認できません。"
        "レビュー待ちの上限まで待機を続けます"
    )


def _review_timeout(slot: _Slot, timeout_s: int, *, unreadable: ArtifactError | None) -> tuple[SlotStatus, str]:
    """レビュー待ちの上限を超えたレビュアーの状態と理由（#450 の Spec §5.7.2、#464 の Spec §4.3）。"""
    limit = f"レビュー待ちの上限（{timeout_s} 秒）"
    if slot.last_status is AgentStatus.BLOCKED:
        return SlotStatus.BLOCKED, f"承認・質問の画面で止まったまま、{limit}を超えました"
    if slot.stalled and not slot.seen_active:
        return (
            SlotStatus.PROMPT_FAILED,
            f"送信後に turn の開始を確認できず（agent_prompt_stalled）、{limit}までに完了も確認できませんでした",
        )
    if unreadable is not None:  # 成果物は保存されているかもしれず、欠落とは言い切れない
        return (
            SlotStatus.TIMED_OUT,
            f"{limit}まで成果物の場所を読めず、完了を確認できませんでした（{unreadable}）。{_last_observation(slot)}",
        )
    if slot.last_status in INPUT_READY_STATUSES:
        return (
            SlotStatus.TIMED_OUT,
            f"herdr の状態は {slot.last_status} ですが、送信後のレビュー成果物の作成・更新を"
            f"このレビュアーに対応付けられないまま、{limit}を超えました（成果物の欠落）",
        )
    if slot.last_error is not None:
        return (
            SlotStatus.TIMED_OUT,
            f"{limit}までにエージェントの状態を取得できませんでした（最後のエラー: {slot.last_error}）",
        )
    return SlotStatus.TIMED_OUT, f"{limit}までに完了しませんでした（最後の状態: {slot.last_status}）"


def _await_reviews(
    herdr: HerdrClient,
    clock: Clock,
    reviewers: Sequence[_Slot],
    watcher: ArtifactWatcher,
    *,
    timeout_s: int,
    notifier: _Notifier,
) -> None:
    """送信済みのレビュアーの完了を、herdr の状態と成果物の書き込みの帰属で判定する（#450 の Spec §5.7）。"""
    ledger = EvidenceLedger()
    poller = _ArtifactPoller(watcher=watcher, ledger=ledger, notifier=notifier)
    pending = [(position, slot) for position, slot in enumerate(reviewers, start=1) if slot.status is None]
    while pending:
        now = clock.monotonic()
        active_now: dict[int, bool] = {}
        writable_now: dict[int, bool] = {}
        for position, slot in pending:
            observed = _observe(herdr, slot)
            active_now[position] = observed is not None and observed not in INPUT_READY_STATUSES
            # 状態を取得できなかった観測では書いていないと言い切れないため、帰属の候補には残す
            writable_now[position] = observed not in INPUT_READY_STATUSES
            _track_settled(slot, observed, now)
            _notify_blocked(slot, observed, notifier, phase="レビュー中")
            _notify_error(slot, notifier)
        candidates = {position for position, slot in pending if slot.writable_before or writable_now[position]}
        poller.poll(now, candidates, unfinished={position for position, _ in pending})
        for position, slot in pending:
            slot.writable_before = writable_now[position]
            if active_now[position]:
                slot.seen_active = True
                slot.evidence_notified = False
        confirmed = sorted(
            ((position, slot) for position, slot in pending if slot.settled_streak >= SETTLE_CONFIRMATIONS),
            key=lambda item: (item[1].settled_since or 0.0, item[0]),
        )
        for position, slot in confirmed:
            write = ledger.claim(position)
            if write is not None:
                slot.status = SlotStatus.COMPLETED
                slot.artifact = write.path
        for position, slot in pending:
            if slot.status is not None:
                continue
            if now - slot.sent_at >= timeout_s:
                final_status, detail = _review_timeout(slot, timeout_s, unreadable=poller.error)
                _fail(slot, final_status, detail, notifier)
                ledger.retire(position)
            else:
                _notify_missing_evidence(slot, now, notifier)
        pending = [(position, slot) for position, slot in pending if slot.status is None]
        if pending:
            clock.sleep(REVIEW_POLL_INTERVAL_SECONDS)


def _planner_not_started(config: ReviewConfig, status: SlotStatus, detail: str, notifier: _Notifier) -> SlotResult:
    """ペインで起動する前に planner を確定させる。通知して、ペインの無い結果を返す。"""
    notifier.send(f"planner（{config.planner.command}）: {detail}")
    return SlotResult(role=SlotRole.PLANNER, command=config.planner.command, status=status, detail=detail)


def _run_planner(
    herdr: HerdrClient,
    clock: Clock,
    target: PullRequestTarget,
    config: ReviewConfig,
    syntax: SkillSyntax,
    reviewers: Sequence[_Slot],
    *,
    repo_root: Path,
    notifier: _Notifier,
) -> SlotResult:
    """最後のレビュアーのペインを分割した新しいペインで planner を起動し、review-fix-planning を送る。

    args を組み立てられない場合とペインを作れない場合は、例外にせずに planner を確定させる。
    """
    artifacts = [slot.artifact for slot in reviewers if slot.artifact is not None]
    try:
        args = review_fix_planning_args(target, review_dir=planning_review_dir(target, repo_root, artifacts))
    except (ValueError, ArtifactError) as error:
        detail = f"review-fix-planning の args を組み立てられませんでした: {error}"
        return _planner_not_started(config, SlotStatus.PROMPT_FAILED, detail, notifier)
    try:
        pane = herdr.split_pane(reviewers[-1].pane_id, direction=SplitDirection.DOWN, cwd=repo_root).pane_id
    except HerdrError as error:  # 全レビュアーの結果を RunResult で返すため、送出しない
        detail = f"planner のペインを作れませんでした: {error}"
        return _planner_not_started(config, SlotStatus.LAUNCH_FAILED, detail, notifier)
    slot = _Slot(role=SlotRole.PLANNER, position=None, entry=config.planner, pane_id=pane)
    _launch(herdr, clock, [slot], timeout_s=config.detect_timeout_seconds, notifier=notifier)
    if slot.status is None:
        name_for = partial(planner_agent_name, target)
        delivery = _deliver(
            herdr,
            clock,
            slot,
            skill=REVIEW_FIX_PLANNING_SKILL,
            args=args,
            syntax=syntax,
            name_for=name_for,
            notifier=notifier,
        )
        if delivery is _Delivery.STARTED:
            slot.status = SlotStatus.COMPLETED
        elif delivery is _Delivery.STALLED:
            _fail(slot, SlotStatus.PROMPT_FAILED, _STALLED_MESSAGE, notifier)
    return slot.result()
