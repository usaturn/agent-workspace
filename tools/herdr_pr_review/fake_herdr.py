"""HerdrClient を満たす fake と、待機で進む FakeClock。

起動コマンドごとの筋書き（AgentScript / LaunchFailure）に従って、エージェントの検出と状態が進む。
wait_agent と prompt_agent は、待つべき時刻まで FakeClock を進めてから返る。
逐次の呼び出しを前提にし、スレッド安全ではない。
編集の規則は interfaces.rst の「変更手順」に従う。
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator

from tools.herdr_pr_review.herdr import (
    AGENT_NAME_PATTERN,
    SETTLED_STATUSES,
    AgentExplanation,
    AgentInfo,
    AgentStatus,
    CreatedTab,
    HerdrError,
    HerdrErrorCode,
    PaneInfo,
    SplitDirection,
    TabInfo,
)
from tools.herdr_pr_review.models import StrictModel

PROMPT_ACTIVITY_WINDOW_S = 5.0
_ACTIVITY_STATUSES = frozenset({AgentStatus.WORKING, AgentStatus.BLOCKED})
_TIMEOUT_MESSAGE = "timed out waiting for agent status"
_INVALID_NAME_MESSAGE = (
    "agent name must start with a lowercase letter and contain only lowercase letters, digits, '-' or '_' "
    "(1-32 characters)"
)


class FakeClock:
    """Clock を満たす時計。sleep・advance・advance_to でだけ進む。"""

    def __init__(self) -> None:
        self._elapsed = 0.0

    def monotonic(self) -> float:
        return self._elapsed

    def sleep(self, seconds: float) -> None:
        self.advance(seconds)

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError(f"seconds must not be negative: {seconds}")
        self._elapsed += seconds

    def advance_to(self, instant: float) -> None:
        """monotonic() をちょうど instant にする。過去の値なら何もしない。"""
        self._elapsed = max(self._elapsed, instant)


class ScheduledClock(FakeClock):
    """予定した時刻に処理を実行する FakeClock（#450 で追加）。

    成果物の書き込みのように、エージェントの外で時間に沿って起きる変化を試験で再現する。
    monotonic() が予定の時刻以上になった進め方（sleep・advance・advance_to）の直後に、
    時刻の順（同じ時刻は登録順）に実行する。すでに過ぎた時刻の予定は、次に時計が進んだときに実行する。
    """

    def __init__(self) -> None:
        super().__init__()
        self._scheduled: list[tuple[float, int, Callable[[], None]]] = []
        self._sequence = 0

    def schedule(self, instant: float, action: Callable[[], None]) -> None:
        if instant < 0:
            raise ValueError(f"instant must not be negative: {instant}")
        self._scheduled.append((instant, self._sequence, action))
        self._sequence += 1
        self._scheduled.sort(key=lambda item: (item[0], item[1]))

    def advance(self, seconds: float) -> None:
        super().advance(seconds)
        self._run_due()

    def advance_to(self, instant: float) -> None:
        super().advance_to(instant)
        self._run_due()

    def _run_due(self) -> None:
        while self._scheduled and self._scheduled[0][0] <= self.monotonic():
            _, _, action = self._scheduled.pop(0)
            action()


class StatusStep(StrictModel):
    """基準時刻から after_s 秒後に status になる。"""

    after_s: float = Field(ge=0)
    status: AgentStatus


def _check_ordered(steps: tuple[StatusStep, ...]) -> None:
    if any(later.after_s < earlier.after_s for earlier, later in pairwise(steps)):
        raise ValueError("steps must be ordered by after_s")


class AgentScript(StrictModel):
    """起動に成功するエージェントの筋書き。startup は起動から、after_prompt は最後の送信からの経過。"""

    kind: str = Field(min_length=1)
    startup: tuple[StatusStep, ...] = Field(
        default=(
            StatusStep(after_s=1.0, status=AgentStatus.UNKNOWN),
            StatusStep(after_s=4.0, status=AgentStatus.IDLE),
        ),
        min_length=1,
    )
    after_prompt: tuple[StatusStep, ...] = (
        StatusStep(after_s=0.5, status=AgentStatus.WORKING),
        StatusStep(after_s=30.0, status=AgentStatus.DONE),
    )
    output: str = ""
    input_ready_after_s: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _check_steps(self) -> Self:
        _check_ordered(self.startup)
        _check_ordered(self.after_prompt)
        return self


class LaunchFailure(StrictModel):
    """起動に失敗し、エージェントとして検出されない筋書き。output は read_pane が返す端末の出力。"""

    output: str


class FakeCall(StrictModel):
    """FakeHerdr が受けた呼び出し。引数は文字列にして記録する。"""

    method: str
    args: tuple[str, ...]


class FakeScenarioError(AssertionError):
    """筋書きに無い操作。テストの書き誤り、または操作してはいけない対象への操作を表す。"""


@dataclass
class _Pane:
    pane_id: str
    tab_id: str
    cwd: Path
    script: AgentScript | LaunchFailure | None = None
    launched_at: float | None = None
    prompted_at: float | None = None
    status_before_prompt: AgentStatus | None = None
    name: str | None = None


def _status_at(steps: tuple[StatusStep, ...], base: float, now: float) -> AgentStatus | None:
    status: AgentStatus | None = None
    for step in steps:
        if base + step.after_s > now:
            break
        status = step.status
    return status


def _check_timeout(timeout_ms: int) -> None:
    if timeout_ms < 1:
        raise ValueError(f"timeout_ms must be 1 or greater: {timeout_ms}")


class FakeHerdr:
    """HerdrClient を満たす fake。existing_tabs と existing_agents は読み取り専用の既存の状態。"""

    def __init__(
        self,
        clock: FakeClock,
        launches: Mapping[str, Sequence[AgentScript | LaunchFailure]],
        *,
        workspace_id: str = "w1",
        existing_tabs: Sequence[TabInfo] = (),
        existing_agents: Sequence[AgentInfo] = (),
    ) -> None:
        self._clock = clock
        self._launches = {command: list(scripts) for command, scripts in launches.items()}
        self._workspace_id = workspace_id
        self._existing_tabs = tuple(existing_tabs)
        self._existing_agents = tuple(existing_agents)
        self._tabs: list[TabInfo] = []
        self._panes: dict[str, _Pane] = {}
        self._calls: list[FakeCall] = []
        self._prompts: list[tuple[str, str]] = []
        self._notifications: list[tuple[str, str]] = []

    @property
    def calls(self) -> tuple[FakeCall, ...]:
        return tuple(self._calls)

    @property
    def prompts(self) -> tuple[tuple[str, str], ...]:
        """送信した (送信先, 本文)。timeout・stalled になった送信も含む。"""
        return tuple(self._prompts)

    @property
    def notifications(self) -> tuple[tuple[str, str], ...]:
        return tuple(self._notifications)

    def remaining_launches(self) -> dict[str, int]:
        """まだ使われていない筋書きの数（起動コマンドごと）。"""
        return {command: len(scripts) for command, scripts in self._launches.items() if scripts}

    def create_tab(self, *, label: str, cwd: Path) -> CreatedTab:
        self._record("create_tab", label, str(cwd))
        tab = TabInfo(tab_id=self._new_id("t"), workspace_id=self._workspace_id, label=label)
        self._tabs.append(tab)
        return CreatedTab(tab=tab, root_pane=self._add_pane(tab.tab_id, cwd))

    def list_tabs(self) -> tuple[TabInfo, ...]:
        self._record("list_tabs")
        existing = tuple(tab for tab in self._existing_tabs if tab.workspace_id == self._workspace_id)
        return existing + tuple(self._tabs)

    def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
        self._record("split_pane", pane_id, direction.value, str(cwd))
        return self._add_pane(self._pane(pane_id).tab_id, cwd)

    def list_panes(self) -> tuple[PaneInfo, ...]:
        self._record("list_panes")
        return tuple(
            PaneInfo(pane_id=pane.pane_id, tab_id=pane.tab_id, workspace_id=self._workspace_id)
            for pane in self._panes.values()
        )

    def close_pane(self, pane_id: str) -> None:
        self._record("close_pane", pane_id)
        if pane_id not in self._panes:
            raise HerdrError(HerdrErrorCode.PANE_NOT_FOUND, f"pane {pane_id} not found")
        del self._panes[pane_id]

    def close_tab(self, tab_id: str) -> None:
        self._record("close_tab", tab_id)
        if any(pane.tab_id == tab_id for pane in self._panes.values()):
            raise FakeScenarioError(f"tab {tab_id} still has panes")
        if not any(tab.tab_id == tab_id for tab in self._tabs):
            raise HerdrError(HerdrErrorCode.PANE_NOT_FOUND, f"tab {tab_id} not found")
        self._tabs = [tab for tab in self._tabs if tab.tab_id != tab_id]

    def move_pane_for_test(self, pane_id: str, *, tab_id: str) -> None:
        """Simulate a user moving an existing pane after resource ownership was recorded."""
        self._pane(pane_id).tab_id = tab_id

    def run_in_pane(self, pane_id: str, command: str) -> None:
        self._record("run_in_pane", pane_id, command)
        pane = self._pane(pane_id)
        if isinstance(pane.script, AgentScript):
            raise FakeScenarioError(f"pane {pane_id} already runs an agent")
        scripts = self._launches.get(command)
        if not scripts:
            raise FakeScenarioError(f"no launch script left for command {command!r}")
        pane.script = scripts.pop(0)
        pane.launched_at = self._clock.monotonic()
        pane.prompted_at = None
        pane.status_before_prompt = None
        pane.name = None

    def read_pane(self, pane_id: str, *, lines: int) -> str:
        self._record("read_pane", pane_id, str(lines))
        if lines < 1:
            raise ValueError(f"lines must be 1 or greater: {lines}")
        script = self._pane(pane_id).script
        output = "" if script is None else script.output
        return "\n".join(output.splitlines()[-lines:])

    def list_agents(self) -> tuple[AgentInfo, ...]:
        self._record("list_agents")
        return self._live_agents()

    def get_agent(self, target: str, *, timeout_s: float | None = None) -> AgentInfo:
        if timeout_s is not None and (not math.isfinite(timeout_s) or timeout_s <= 0):
            raise ValueError("timeout_s must be finite and positive")
        self._record("get_agent", target)
        for agent in self._existing_agents:
            if target in (agent.pane_id, agent.name):
                return agent
        return self._info(self._resolve(target))

    def explain_agent(self, target: str, *, timeout_s: float | None = None) -> AgentExplanation:
        if timeout_s is not None and (not math.isfinite(timeout_s) or timeout_s <= 0):
            raise ValueError("timeout_s must be finite and positive")
        self._record("explain_agent", target)
        pane = self._resolve(target)
        agent = self._info(pane)
        script = pane.script
        assert isinstance(script, AgentScript) and pane.launched_at is not None
        visible_idle = (
            agent.agent == "claude"
            and agent.agent_status in {AgentStatus.IDLE, AgentStatus.DONE}
            and self._clock.monotonic() - pane.launched_at >= script.input_ready_after_s
        )
        return AgentExplanation.model_validate(
            {
                "agent": agent.agent,
                "state": "idle" if agent.agent_status is AgentStatus.DONE else agent.agent_status,
                "matched_rule": (
                    {"id": "live_prompt_box", "state": "idle", "region": "prompt_box_body"} if visible_idle else None
                ),
                "visible_idle": visible_idle,
                "screen_detection_skipped": False,
                "skip_state_update": False,
                "fallback_reason": None if visible_idle else "default_known_agent_idle_fallback",
            }
        )

    def wait_agent(self, target: str, *, timeout_ms: int, until: AgentStatus | None = None) -> AgentInfo:
        self._record("wait_agent", target, str(timeout_ms), "" if until is None else until.value)
        _check_timeout(timeout_ms)
        pane = self._resolve_own(target)
        wanted = SETTLED_STATUSES if until is None else frozenset({until})
        return self._wait_for(pane, wanted, deadline=self._clock.monotonic() + timeout_ms / 1000)

    def rename_agent(self, target: str, name: str) -> AgentInfo:
        self._record("rename_agent", target, name)
        pane = self._resolve_own(target)
        if not AGENT_NAME_PATTERN.fullmatch(name):
            raise HerdrError(HerdrErrorCode.INVALID_AGENT_NAME, _INVALID_NAME_MESSAGE)
        if any(agent.name == name and agent.pane_id != pane.pane_id for agent in self._live_agents()):
            raise HerdrError(HerdrErrorCode.AGENT_NAME_TAKEN, f"agent name {name} is already used")
        pane.name = name
        return self._info(pane)

    def prompt_agent(self, target: str, text: str, *, timeout_ms: int) -> AgentInfo:
        self._record("prompt_agent", target, text, str(timeout_ms))
        _check_timeout(timeout_ms)
        pane = self._resolve_own(target)
        current = self._status(pane)
        if current is AgentStatus.BLOCKED:
            raise HerdrError(HerdrErrorCode.AGENT_BLOCKED, f"agent {target} is blocked")
        script = pane.script
        if not isinstance(script, AgentScript) or current is None:
            raise FakeScenarioError(f"pane {pane.pane_id} has no detected agent")
        self._prompts.append((target, text))
        start = self._clock.monotonic()
        pane.prompted_at = start
        pane.status_before_prompt = current
        deadline = start + timeout_ms / 1000
        activity = next(
            (
                start + step.after_s
                for step in script.after_prompt
                if step.status in _ACTIVITY_STATUSES and step.after_s <= PROMPT_ACTIVITY_WINDOW_S
            ),
            None,
        )
        if activity is None:
            window_end = start + PROMPT_ACTIVITY_WINDOW_S
            if deadline <= window_end:
                self._clock.advance_to(deadline)
                raise HerdrError(HerdrErrorCode.TIMEOUT, _TIMEOUT_MESSAGE)
            self._clock.advance_to(window_end)
            raise HerdrError(
                HerdrErrorCode.AGENT_PROMPT_STALLED,
                "agent prompt produced no observed working or blocked state within 5000 ms; "
                f"current status is {self._status(pane)}",
            )
        if activity > deadline:
            self._clock.advance_to(deadline)
            raise HerdrError(HerdrErrorCode.TIMEOUT, _TIMEOUT_MESSAGE)
        self._clock.advance_to(activity)
        return self._wait_for(pane, SETTLED_STATUSES, deadline=deadline)

    def notify(self, title: str, *, body: str) -> None:
        self._record("notify", title, body)
        self._notifications.append((title, body))

    def _record(self, method: str, *args: str) -> None:
        self._calls.append(FakeCall(method=method, args=args))

    def _new_id(self, kind: str) -> str:
        taken = {tab.tab_id for tab in (*self._existing_tabs, *self._tabs)} | set(self._panes)
        taken |= {agent.pane_id for agent in self._existing_agents} | {agent.tab_id for agent in self._existing_agents}
        number = 1
        while f"{self._workspace_id}:{kind}{number}" in taken:
            number += 1
        return f"{self._workspace_id}:{kind}{number}"

    def _add_pane(self, tab_id: str, cwd: Path) -> PaneInfo:
        pane = _Pane(pane_id=self._new_id("p"), tab_id=tab_id, cwd=cwd)
        self._panes[pane.pane_id] = pane
        return PaneInfo(pane_id=pane.pane_id, tab_id=tab_id, workspace_id=self._workspace_id)

    def _pane(self, pane_id: str) -> _Pane:
        pane = self._panes.get(pane_id)
        if pane is None:
            raise HerdrError(HerdrErrorCode.PANE_NOT_FOUND, f"pane {pane_id} not found")
        return pane

    def _status(self, pane: _Pane) -> AgentStatus | None:
        """現在時刻の状態。エージェントが検出されていなければ None。"""
        script = pane.script
        if not isinstance(script, AgentScript) or pane.launched_at is None:
            return None
        now = self._clock.monotonic()
        if pane.prompted_at is None or pane.status_before_prompt is None:
            return _status_at(script.startup, pane.launched_at, now)
        return _status_at(script.after_prompt, pane.prompted_at, now) or pane.status_before_prompt

    def _instants(self, pane: _Pane) -> list[float]:
        script = pane.script
        if not isinstance(script, AgentScript) or pane.launched_at is None:
            return []
        if pane.prompted_at is None:
            return [pane.launched_at + step.after_s for step in script.startup]
        return [pane.prompted_at + step.after_s for step in script.after_prompt]

    def _info(self, pane: _Pane) -> AgentInfo:
        status = self._status(pane)
        if not isinstance(pane.script, AgentScript) or status is None:
            raise FakeScenarioError(f"pane {pane.pane_id} has no detected agent")
        return AgentInfo(
            agent=pane.script.kind,
            agent_status=status,
            pane_id=pane.pane_id,
            tab_id=pane.tab_id,
            workspace_id=self._workspace_id,
            name=pane.name,
            cwd=str(pane.cwd),
        )

    def _live_agents(self) -> tuple[AgentInfo, ...]:
        own = tuple(self._info(pane) for pane in self._panes.values() if self._status(pane) is not None)
        return self._existing_agents + own

    def _resolve(self, target: str) -> _Pane:
        for pane in self._panes.values():
            if self._status(pane) is not None and target in (pane.pane_id, pane.name):
                return pane
        raise HerdrError(HerdrErrorCode.AGENT_NOT_FOUND, f"agent target {target} not found")

    def _resolve_own(self, target: str) -> _Pane:
        if any(target in (agent.pane_id, agent.name) for agent in self._existing_agents):
            raise FakeScenarioError(f"agent {target} was not launched by this fake and is read-only")
        return self._resolve(target)

    def _wait_for(self, pane: _Pane, wanted: frozenset[AgentStatus], *, deadline: float) -> AgentInfo:
        if self._status(pane) in wanted:
            return self._info(pane)
        now = self._clock.monotonic()
        for instant in sorted({instant for instant in self._instants(pane) if now < instant <= deadline}):
            self._clock.advance_to(instant)
            if self._status(pane) in wanted:
                return self._info(pane)
        self._clock.advance_to(deadline)
        raise HerdrError(HerdrErrorCode.TIMEOUT, _TIMEOUT_MESSAGE)
