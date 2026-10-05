import math
import os
from pathlib import Path

import pytest

from tools.herdr_pr_review import orchestrator as orchestrator_module
from tools.herdr_pr_review.artifacts import ArtifactError
from tools.herdr_pr_review.config import load_skill_syntax
from tools.herdr_pr_review.fake_herdr import (
    AgentScript,
    FakeHerdr,
    LaunchFailure,
    ScheduledClock,
    StatusStep,
)
from tools.herdr_pr_review.herdr import (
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
from tools.herdr_pr_review.models import (
    PullRequestTarget,
    Repository,
    ReviewConfig,
    RunConflictError,
    RunResult,
    RunStatus,
    SlotStatus,
)
from tools.herdr_pr_review.orchestrator import PROMPT_TIMEOUT_MS, grid_shape, run_review

SYNTAX = load_skill_syntax()
PR_445 = PullRequestTarget(repository=Repository.PARENT, number=445)
# Issue #483: pr-review は親の main worktree の reviews/<owner>/<repo>/ に保存する
PARENT_REVIEWS = Path("reviews/usaturn/maatlog-poc")
PUBLIC_REVIEWS = Path("reviews/usaturn/maatlog")
PUB_12 = PullRequestTarget(repository=Repository.PUBLIC, number=12)
UNKNOWN, IDLE, WORKING, BLOCKED, DONE = (
    AgentStatus.UNKNOWN,
    AgentStatus.IDLE,
    AgentStatus.WORKING,
    AgentStatus.BLOCKED,
    AgentStatus.DONE,
)
READY_AT = 4.0
PROMPT_TIMEOUT_S = PROMPT_TIMEOUT_MS / 1000


def _sent_at(position: int) -> float:
    """既定の筋書きでの r<position> の送信時刻。送信は 15 秒の timeout で順に戻る。"""
    return READY_AT + PROMPT_TIMEOUT_S * (position - 1)


def _config(
    *reviewers: str | dict[str, str], planner: str = "plan", detect: int = 120, review: int = 3600
) -> ReviewConfig:
    return ReviewConfig.model_validate(
        {
            "reviewers": list(reviewers),
            "planner": planner,
            "detect_timeout_seconds": detect,
            "review_timeout_seconds": review,
        }
    )


def _reviewer(kind: str, *steps: tuple[float, AgentStatus]) -> AgentScript:
    """送信後の筋書き。steps を省略すると 0.5 秒で working、300 秒で done。"""
    after = steps or ((0.5, WORKING), (300.0, DONE))
    return AgentScript(kind=kind, after_prompt=tuple(StatusStep(after_s=at, status=status) for at, status in after))


def _save_at(clock: ScheduledClock, at: float, path: Path, text: str) -> None:
    """at 秒に、pr-review の helper と同じく一時ファイルからの os.replace で保存する。"""

    def save() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)

    clock.schedule(at, save)


def _unreadable_between(clock: ScheduledClock, root: Path, start: float, end: float) -> Path:
    """start 秒から end 秒まで root を退避して同じ名前のファイルを置き、読めなくする。退避先を返す。

    読めない間の os.scandir(root) は NotADirectoryError になる。読めない間に保存する成果物は退避先に書く。
    """
    root.mkdir(parents=True, exist_ok=True)
    hidden = root.with_name(f"{root.name}.hidden")

    def hide() -> None:
        root.rename(hidden)
        root.write_text("", encoding="utf-8")

    def restore() -> None:
        root.unlink()
        hidden.rename(root)

    clock.schedule(start, hide)
    clock.schedule(end, restore)
    return hidden


def _unreadable_notices(fake: FakeHerdr) -> list[str]:
    """成果物の場所を読めない区間の通知（区間ごとに1回）。"""
    return [body for _, body in fake.notifications if "読めるようになるまで" in body]


def _run(
    fake: FakeHerdr, clock: ScheduledClock, config: ReviewConfig, repo: Path, target: PullRequestTarget = PR_445
) -> RunResult:
    return run_review(target, config, SYNTAX, fake, repo_root=repo, clock=clock)


def _args(fake: FakeHerdr, method: str) -> list[tuple[str, ...]]:
    return [call.args for call in fake.calls if call.method == method]


def _agent(name: str | None, pane_id: str) -> AgentInfo:
    return AgentInfo(agent="claude", agent_status=IDLE, pane_id=pane_id, tab_id="w1:t9", workspace_id="w1", name=name)


def test_scheduled_clock_runs_actions_in_time_order_when_time_reaches_them() -> None:
    clock = ScheduledClock()
    ran: list[str] = []
    clock.schedule(5.0, lambda: ran.append("b"))
    clock.schedule(2.0, lambda: ran.append("a"))
    clock.schedule(5.0, lambda: ran.append("c"))
    clock.sleep(1.0)
    assert ran == []
    clock.advance_to(2.0)
    assert ran == ["a"]
    clock.advance(10.0)
    assert ran == ["a", "b", "c"]


def test_scheduled_clock_runs_past_actions_at_the_next_progress() -> None:
    clock = ScheduledClock()
    clock.advance(3.0)
    ran: list[str] = []
    clock.schedule(1.0, lambda: ran.append("late"))
    assert ran == []
    clock.advance(0.0)
    assert ran == ["late"]
    with pytest.raises(ValueError):
        clock.schedule(-1.0, lambda: None)


def test_scheduled_clock_runs_actions_while_fake_herdr_waits(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"launch-a": [AgentScript(kind="claude")]})
    ran: list[float] = []
    clock.schedule(3.0, lambda: ran.append(clock.monotonic()))
    pane = fake.create_tab(label="x", cwd=tmp_path).root_pane.pane_id
    fake.run_in_pane(pane, "launch-a")
    clock.advance(1.0)
    fake.wait_agent(pane, timeout_ms=10_000)  # idle になる 4.0 秒まで advance_to で進む
    assert ran == [4.0]


def test_four_reviewers_complete_and_planner_starts(tmp_path: Path) -> None:
    clock = ScheduledClock()
    review_dir = tmp_path / PARENT_REVIEWS / "#445-feat-x"
    fake = FakeHerdr(
        clock,
        {
            "ccd": [_reviewer("claude"), AgentScript(kind="claude")],
            "dev": [_reviewer("devin")],
            "piccd": [_reviewer("pi")],
            "cur": [_reviewer("cursor")],
        },
    )
    kinds = ["claude", "devin", "pi", "cursor"]
    for position, kind in enumerate(kinds, start=1):
        _save_at(clock, _sent_at(position) + 200.0, review_dir / f"{kind}.md", f"review by {kind}")

    result = _run(fake, clock, _config("ccd", "dev", "piccd", "cur", planner="ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert result.tab_id == "w1:t1"
    assert [(slot.status, slot.kind, slot.agent_name, slot.pane_id, slot.artifact) for slot in result.reviewers] == [
        (SlotStatus.COMPLETED, "claude", "pr445-r1-claude", "w1:p1", review_dir / "claude.md"),
        (SlotStatus.COMPLETED, "devin", "pr445-r2-devin", "w1:p2", review_dir / "devin.md"),
        (SlotStatus.COMPLETED, "pi", "pr445-r3-pi", "w1:p3", review_dir / "pi.md"),
        (SlotStatus.COMPLETED, "cursor", "pr445-r4-cursor", "w1:p4", review_dir / "cursor.md"),
    ]
    planner = result.planner
    assert planner is not None
    assert (planner.status, planner.agent_name, planner.pane_id) == (
        SlotStatus.COMPLETED,
        "pr445-plan-claude",
        "w1:p5",
    )
    repo = str(tmp_path)
    assert _args(fake, "create_tab") == [("pr#445", repo)]
    assert _args(fake, "split_pane") == [
        ("w1:p1", "right", repo),
        ("w1:p1", "down", repo),
        ("w1:p2", "down", repo),
        ("w1:p4", "down", repo),
    ]
    assert _args(fake, "run_in_pane") == [
        ("w1:p1", "ccd"),
        ("w1:p2", "dev"),
        ("w1:p3", "piccd"),
        ("w1:p4", "cur"),
        ("w1:p5", "ccd"),
    ]
    assert fake.prompts == (
        ("w1:p1", "/pr-review #445"),
        ("w1:p2", "/devin:pr-review #445"),
        ("w1:p3", "/skill:pr-review #445"),
        ("w1:p4", "/pr-review #445"),
        ("w1:p5", "/review-fix-planning https://github.com/usaturn/maatlog-poc/pull/445"),
    )
    assert {args[2] for args in _args(fake, "prompt_agent")} == {"15000"}
    assert fake.remaining_launches() == {}
    assert fake.notifications == (
        (
            "herdr-pr-review pr#445",
            "全レビュアー（4 件）の完了を確認し、review-fix-planning を起動しました（ペイン w1:p5）",
        ),
    )


@pytest.mark.parametrize(
    ("count", "shape"),
    [(1, (1, 1)), (2, (1, 2)), (3, (2, 2)), (4, (2, 2)), (5, (2, 3)), (6, (2, 3)), (7, (3, 3)), (8, (3, 3))],
)
def test_grid_shape(count: int, shape: tuple[int, int]) -> None:
    assert grid_shape(count) == shape


def test_grid_shape_rejects_zero() -> None:
    with pytest.raises(ValueError):
        grid_shape(0)


@pytest.mark.parametrize(
    ("count", "splits", "panes"),
    [
        (1, [], ["w1:p1"]),
        (2, [("w1:p1", "right")], ["w1:p1", "w1:p2"]),
        (3, [("w1:p1", "right"), ("w1:p1", "down")], ["w1:p1", "w1:p2", "w1:p3"]),
        (
            5,
            [("w1:p1", "right"), ("w1:p2", "right"), ("w1:p1", "down"), ("w1:p2", "down")],
            ["w1:p1", "w1:p2", "w1:p3", "w1:p4", "w1:p5"],
        ),
        (
            7,
            [
                ("w1:p1", "right"),
                ("w1:p2", "right"),
                ("w1:p1", "down"),
                ("w1:p4", "down"),
                ("w1:p2", "down"),
                ("w1:p3", "down"),
            ],
            ["w1:p1", "w1:p2", "w1:p3", "w1:p4", "w1:p6", "w1:p7", "w1:p5"],
        ),
    ],
)
def test_reviewer_panes_form_a_grid_in_row_major_order(
    tmp_path: Path, count: int, splits: list[tuple[str, str]], panes: list[str]
) -> None:
    clock = ScheduledClock()
    commands = [f"x{number}" for number in range(1, count + 1)]
    fake = FakeHerdr(clock, {command: [LaunchFailure(output="")] for command in commands})
    result = _run(fake, clock, _config(*commands, detect=1), tmp_path)
    assert result.status is RunStatus.REVIEW_FAILED
    assert _args(fake, "split_pane") == [(pane, direction, str(tmp_path)) for pane, direction in splits]
    assert [slot.pane_id for slot in result.reviewers] == panes
    assert [slot.position for slot in result.reviewers] == list(range(1, count + 1))


def test_existing_tab_with_the_same_label_stops_before_creating_anything(tmp_path: Path) -> None:
    clock = ScheduledClock()
    existing = TabInfo(tab_id="w1:t9", workspace_id="w1", label="pr#445")
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")]}, existing_tabs=[existing])
    with pytest.raises(RunConflictError) as caught:
        _run(fake, clock, _config("ccd"), tmp_path)
    assert (caught.value.tab_label, caught.value.agent_names) == ("pr#445", ())
    assert [call.method for call in fake.calls] == ["list_tabs", "list_agents"]


def test_running_agent_with_the_same_prefix_stops_before_creating_anything(tmp_path: Path) -> None:
    clock = ScheduledClock()
    agents = [_agent("pr445-r2-devin", "w1:p8"), _agent("pr4450-r1-claude", "w1:p9"), _agent(None, "w1:p10")]
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")]}, existing_agents=agents)
    with pytest.raises(RunConflictError) as caught:
        _run(fake, clock, _config("ccd"), tmp_path)
    assert (caught.value.tab_label, caught.value.agent_names) == (None, ("pr445-r2-devin",))
    assert [call.method for call in fake.calls] == ["list_tabs", "list_agents"]


def test_public_pull_request_does_not_conflict_with_parent_names(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(
        clock,
        {"x": [LaunchFailure(output="")]},
        existing_tabs=[TabInfo(tab_id="w1:t9", workspace_id="w1", label="pr#12")],
        existing_agents=[_agent("pr12-r1-claude", "w1:p9")],
    )
    result = _run(fake, clock, _config("x", detect=1), tmp_path, target=PUB_12)
    assert result.status is RunStatus.REVIEW_FAILED
    assert _args(fake, "create_tab") == [("pub#12", str(tmp_path))]


def test_launch_failure_notifies_the_pane_tail_and_skips_planning(tmp_path: Path) -> None:
    clock = ScheduledClock()
    output = "\n".join(f"line {number}" for number in range(30)) + "\n[piccd] ERROR: COMMANDCODE_API_KEY is not set."
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "piccd": [LaunchFailure(output=output)]})
    # 起動待ちは r2 の上限 120 秒まで続くため、r1 の送信は 120 秒、最初の観測は 135 秒
    _save_at(clock, 320.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd", "piccd", review=600), tmp_path)

    assert result.status is RunStatus.REVIEW_FAILED
    assert result.planner is None
    first, second = result.reviewers
    assert first.status is SlotStatus.COMPLETED
    assert second.status is SlotStatus.LAUNCH_FAILED
    assert "120 秒" in second.detail
    assert "COMMANDCODE_API_KEY is not set" in second.detail
    assert "line 11" in second.detail
    assert "line 10" not in second.detail
    assert fake.prompts == (("w1:p1", "/pr-review #445"),)
    bodies = [body for _, body in fake.notifications]
    assert "COMMANDCODE_API_KEY is not set" in bodies[0]
    assert bodies[0].startswith("r2（piccd、ペイン w1:p2）")
    assert "review-fix-planning を起動しませんでした（1/2 件）" in bodies[-1]
    assert len(bodies) == 2


def test_blocked_at_startup_is_notified_once_and_waited_out(tmp_path: Path) -> None:
    clock = ScheduledClock()
    startup = (
        StatusStep(after_s=1.0, status=UNKNOWN),
        StatusStep(after_s=2.0, status=BLOCKED),
        StatusStep(after_s=30.0, status=IDLE),
    )
    script = AgentScript(kind="claude", startup=startup, after_prompt=_reviewer("claude").after_prompt)
    fake = FakeHerdr(clock, {"ccd": [script], "plan": [AgentScript(kind="claude")]})
    _save_at(
        clock, 230.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review"
    )  # 送信 30 秒、観測 45 秒から

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    bodies = [body for _, body in fake.notifications]
    assert len(bodies) == 2
    assert "起動後に承認・質問の画面で止まっています" in bodies[0]


def test_blocked_until_the_detect_limit_is_reported_as_blocked(tmp_path: Path) -> None:
    clock = ScheduledClock()
    startup = (StatusStep(after_s=1.0, status=UNKNOWN), StatusStep(after_s=2.0, status=BLOCKED))
    fake = FakeHerdr(clock, {"ccd": [AgentScript(kind="claude", startup=startup, output="Trust this folder?")]})

    result = _run(fake, clock, _config("ccd", detect=60), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.BLOCKED
    assert "60 秒" in slot.detail
    assert "Trust this folder?" in slot.detail
    assert fake.prompts == ()


@pytest.mark.parametrize(
    ("kind", "status", "expected_slot_status"),
    [
        pytest.param("pi", BLOCKED, SlotStatus.BLOCKED, id="blocked"),
        pytest.param("claude", WORKING, SlotStatus.LAUNCH_FAILED, id="working"),
    ],
)
def test_final_startup_get_timeout_preserves_the_last_observed_failure(
    tmp_path: Path, kind: str, status: AgentStatus, expected_slot_status: SlotStatus
) -> None:
    clock = ScheduledClock()
    timed_out_panes: list[str] = []

    class SlowObservationHerdr(FakeHerdr):
        def run_in_pane(self, pane_id: str, command: str) -> None:
            clock.advance(0.003)
            super().run_in_pane(pane_id, command)

        def get_agent(self, target: str, *, timeout_s: float | None = None) -> AgentInfo:
            delay = 0.004
            if timeout_s is not None and delay >= timeout_s:
                clock.advance(timeout_s)
                timed_out_panes.append(target)
                raise HerdrError(
                    HerdrErrorCode.TIMEOUT,
                    "startup agent observation timed out",
                    argv=("herdr", "agent", "get", target),
                )
            clock.advance(delay)
            return super().get_agent(target, timeout_s=timeout_s)

    startup = (StatusStep(after_s=0, status=status),)
    fake = SlowObservationHerdr(
        clock,
        {
            "review-a": [AgentScript(kind=kind, startup=startup)],
            "review-b": [AgentScript(kind=kind, startup=startup)],
        },
    )

    result = _run(fake, clock, _config("review-a", "review-b"), tmp_path)

    assert timed_out_panes == ["w1:p2"]
    assert clock.monotonic() == pytest.approx(120.006)
    assert result.status is RunStatus.REVIEW_FAILED
    assert result.planner is None
    assert len(result.reviewers) == 2
    for slot in result.reviewers:
        assert slot.status is expected_slot_status
        assert slot.kind == kind
        assert "最後の観測では状態を取得できませんでした" not in slot.detail
        assert "timeout" not in slot.detail
        if status is WORKING:
            assert "最後の状態: working" in slot.detail
    assert fake.prompts == ()
    assert _args(fake, "rename_agent") == []


@pytest.mark.parametrize(
    ("status", "expected_slot_status"),
    [(BLOCKED, SlotStatus.BLOCKED), (WORKING, SlotStatus.LAUNCH_FAILED)],
)
@pytest.mark.parametrize("detect", [1, 120])
def test_identity_recheck_at_the_detect_limit_reports_the_latest_state(
    tmp_path: Path, status: AgentStatus, expected_slot_status: SlotStatus, detect: int
) -> None:
    clock = ScheduledClock()
    observations: list[tuple[float, AgentStatus]] = []

    class SlowRecheckHerdr(FakeHerdr):
        def _observe_delay(self, timeout_s: float | None) -> None:
            if timeout_s is not None and timeout_s <= 0.3:
                clock.advance(timeout_s)
                raise HerdrError(HerdrErrorCode.TIMEOUT, "startup observation timed out")
            clock.advance(0.3)

        def get_agent(self, target: str, *, timeout_s: float | None = None) -> AgentInfo:
            self._observe_delay(timeout_s)
            agent = super().get_agent(target, timeout_s=timeout_s)
            observations.append((clock.monotonic(), agent.agent_status))
            return agent

        def explain_agent(self, target: str, *, timeout_s: float | None = None) -> AgentExplanation:
            self._observe_delay(timeout_s)
            return super().explain_agent(target, timeout_s=timeout_s)

    state_changes_at = 119.5 if detect == 120 else 0.7
    ready_at = 119.2 if detect == 120 else 0.5
    startup = (StatusStep(after_s=0, status=IDLE), StatusStep(after_s=state_changes_at, status=status))
    fake = SlowRecheckHerdr(
        clock, {"ccdo": [AgentScript(kind="claude", startup=startup, input_ready_after_s=ready_at)]}
    )

    result = _run(fake, clock, _config("ccdo", detect=detect), tmp_path)

    assert observations[-1][0] < detect
    assert observations[-1][1] is status
    assert clock.monotonic() == pytest.approx(detect)
    assert result.status is RunStatus.REVIEW_FAILED
    assert result.planner is None
    slot = result.reviewers[0]
    assert slot.status is expected_slot_status
    assert "最後の状態: idle" not in slot.detail
    bodies = [body for _, body in fake.notifications]
    blocked_notices = [body for body in bodies if "承認・質問の画面で止まっています" in body]
    if status is BLOCKED:
        assert "承認・質問の画面で止まったまま" in slot.detail
        assert len(blocked_notices) == 1
    else:
        assert "最後の状態: working" in slot.detail
        assert blocked_notices == []
    assert fake.prompts == ()
    assert _args(fake, "rename_agent") == []


def test_detected_agent_that_never_becomes_ready_is_a_launch_failure(tmp_path: Path) -> None:
    clock = ScheduledClock()
    startup = (StatusStep(after_s=1.0, status=UNKNOWN),)
    fake = FakeHerdr(clock, {"ccd": [AgentScript(kind="claude", startup=startup)]})

    result = _run(fake, clock, _config("ccd", detect=30), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.LAUNCH_FAILED
    assert slot.kind == "claude"
    assert "種別 claude" in slot.detail
    assert "最後の状態: unknown" in slot.detail


def test_claude_without_a_prompt_box_fails_without_sending_and_keeps_the_detection_reason(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccdo": [AgentScript(kind="claude", input_ready_after_s=100)]})

    result = _run(fake, clock, _config("ccdo", detect=6), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.LAUNCH_FAILED
    assert "default_known_agent_idle_fallback" in slot.detail
    assert fake.prompts == ()
    assert clock.monotonic() == 6


def test_five_reviewers_do_not_receive_any_prompt_before_slow_claude_has_an_input_box(tmp_path: Path) -> None:
    clock = ScheduledClock()
    commands = ("ccdo", "dev", "piccd", "pigo", "pigs")
    fake = FakeHerdr(
        clock,
        {
            "ccdo": [AgentScript(kind="claude", input_ready_after_s=10)],
            "dev": [AgentScript(kind="devin")],
            "piccd": [AgentScript(kind="pi")],
            "pigo": [AgentScript(kind="pi")],
            "pigs": [AgentScript(kind="pi")],
        },
    )

    def before_input_box() -> None:
        assert fake.prompts == ()

    clock.schedule(9.5, before_input_box)
    result = _run(fake, clock, _config(*commands, detect=20, review=120), tmp_path)

    assert result.status is RunStatus.REVIEW_FAILED
    assert [args[1] for args in _args(fake, "run_in_pane")] == list(commands)
    assert len(fake.prompts) == 5
    methods = [call.method for call in fake.calls]
    assert max(index for index, method in enumerate(methods) if method == "run_in_pane") < methods.index("get_agent")
    assert len({target for target, _ in fake.prompts}) == 5


@pytest.mark.parametrize("kind", ["unknown", "codex"])
def test_unresolved_kind_is_not_prompted(tmp_path: Path, kind: str) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"odd": [AgentScript(kind=kind)]})

    result = _run(fake, clock, _config("odd"), tmp_path)

    slot = result.reviewers[0]
    assert (slot.status, slot.kind, slot.agent_name) == (SlotStatus.KIND_UNRESOLVED, kind, None)
    assert "'odd'" in slot.detail
    assert f"'{kind}'" in slot.detail
    assert fake.prompts == ()
    assert _args(fake, "rename_agent") == []
    assert "'odd'" in fake.notifications[0][1]


def test_override_instruction_is_sent_for_a_kind_missing_from_the_syntax_table(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"odd": [_reviewer("codex")], "plan": [AgentScript(kind="claude")]})
    _save_at(clock, _sent_at(1) + 200.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "codex.md", "review")

    result = _run(fake, clock, _config({"command": "odd", "instruction": "/{skill} {args} --fast"}), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert result.reviewers[0].agent_name == "pr445-r1-codex"
    assert fake.prompts[0] == ("w1:p1", "/pr-review #445 --fast")


def test_kind_that_breaks_the_agent_name_rule_is_unresolved(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"odd": [AgentScript(kind="Codex")]})

    result = _run(fake, clock, _config({"command": "odd", "instruction": "/{skill} {args}"}), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.KIND_UNRESOLVED
    assert "pr445-r1-Codex" in slot.detail
    assert fake.prompts == ()


class _TakenNameHerdr(FakeHerdr):
    def rename_agent(self, target: str, name: str) -> AgentInfo:
        raise HerdrError(HerdrErrorCode.AGENT_NAME_TAKEN, f"agent name {name} is already used")


def test_rename_failure_is_not_followed_by_a_prompt(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = _TakenNameHerdr(clock, {"ccd": [_reviewer("claude")]})

    result = _run(fake, clock, _config("ccd"), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.PROMPT_FAILED
    assert "pr445-r1-claude" in slot.detail
    assert "指示を送っていません" in slot.detail
    assert fake.prompts == ()


class _BlockedPromptHerdr(FakeHerdr):
    def prompt_agent(self, target: str, text: str, *, timeout_ms: int) -> AgentInfo:
        raise HerdrError(HerdrErrorCode.AGENT_BLOCKED, f"agent {target} is blocked")


def test_rejected_prompt_is_a_prompt_failure(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = _BlockedPromptHerdr(clock, {"ccd": [_reviewer("claude")]})

    result = _run(fake, clock, _config("ccd"), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.PROMPT_FAILED
    assert "agent_blocked" in slot.detail
    assert result.status is RunStatus.REVIEW_FAILED


def test_stalled_prompt_is_not_resent_and_completion_is_still_detected(tmp_path: Path) -> None:
    clock = ScheduledClock()
    script = _reviewer("claude", (10.0, WORKING), (300.0, DONE))  # 送信から 5 秒以内に活動が無い
    fake = FakeHerdr(clock, {"ccd": [script], "plan": [AgentScript(kind="claude")]})
    # 送信 4 秒、stalled で 9 秒に戻り、観測は 9 秒から 5 秒ごと
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert fake.prompts[0] == ("w1:p1", "/pr-review #445")
    assert len([prompt for prompt in fake.prompts if prompt[0] == "w1:p1"]) == 1
    bodies = [body for _, body in fake.notifications]
    assert "turn の開始を確認できませんでした" in bodies[0]
    assert "再送しません" in bodies[0]


def test_stalled_prompt_without_later_activity_is_a_prompt_failure(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [AgentScript(kind="claude", after_prompt=())]})

    result = _run(fake, clock, _config("ccd", review=300), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.PROMPT_FAILED
    assert "agent_prompt_stalled" in slot.detail
    bodies = [body for _, body in fake.notifications]
    assert len(bodies) == 3  # stalled、失敗の確定、まとめ（成果物待ちの通知は出さない）


def test_blocked_during_review_is_notified_once_and_not_answered(tmp_path: Path) -> None:
    clock = ScheduledClock()
    script = _reviewer("claude", (0.5, WORKING), (50.0, BLOCKED), (80.0, WORKING), (300.0, DONE))
    fake = FakeHerdr(clock, {"ccd": [script], "plan": [AgentScript(kind="claude")]})
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert len([prompt for prompt in fake.prompts if prompt[0] == "w1:p1"]) == 1
    bodies = [body for _, body in fake.notifications]
    assert len(bodies) == 2
    assert "レビュー中に承認・質問の画面で止まっています" in bodies[0]


def test_blocked_at_startup_and_again_after_the_prompt_are_both_notified(tmp_path: Path) -> None:
    clock = ScheduledClock()
    startup = (StatusStep(after_s=1.0, status=BLOCKED), StatusStep(after_s=4.0, status=IDLE))
    after_prompt = _reviewer("claude", (0.5, WORKING), (2.0, BLOCKED), (100.0, WORKING), (300.0, DONE)).after_prompt
    fake = FakeHerdr(
        clock,
        {
            "ccd": [AgentScript(kind="claude", startup=startup, after_prompt=after_prompt)],
            "plan": [AgentScript(kind="claude")],
        },
    )
    # 送信は 4 秒。6〜104 秒の blocked を、送信後の最初の観測（19 秒）から見る
    _save_at(clock, 250.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert len([prompt for prompt in fake.prompts if prompt[0] == "w1:p1"]) == 1
    bodies = [body for _, body in fake.notifications]
    assert len(bodies) == 3
    assert "起動後に承認・質問の画面で止まっています" in bodies[0]
    assert "レビュー中に承認・質問の画面で止まっています" in bodies[1]


def test_blocked_until_the_review_limit_is_reported_as_blocked(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude", (0.5, WORKING), (50.0, BLOCKED))]})

    result = _run(fake, clock, _config("ccd", review=300), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.BLOCKED
    assert "300 秒" in slot.detail
    assert len(fake.notifications) == 3  # blocked、失敗の確定、まとめ


def test_review_that_never_finishes_times_out(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude", (0.5, WORKING))]})

    result = _run(fake, clock, _config("ccd", review=300), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.TIMED_OUT
    assert "最後の状態: working" in slot.detail
    assert result.status is RunStatus.REVIEW_FAILED


def test_missing_artifact_is_blamed_on_the_reviewer_that_wrote_nothing(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "dev": [_reviewer("devin", (0.5, WORKING), (50.0, DONE))]})
    # r2 は 69 秒で done になり、何も書かない。r1 は 204 秒に書く（観測は 34 秒から 5 秒ごと）
    artifact = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save_at(clock, 204.0, artifact, "review")

    result = _run(fake, clock, _config("ccd", "dev", review=600), tmp_path)

    first, second = result.reviewers
    assert (first.status, first.artifact) == (SlotStatus.COMPLETED, artifact)
    assert second.status is SlotStatus.TIMED_OUT
    assert "成果物の欠落" in second.detail
    bodies = [body for _, body in fake.notifications]
    assert any(body.startswith("r2（dev") and "作成・更新を確認できません" in body for body in bodies)
    assert result.status is RunStatus.REVIEW_FAILED


def test_transient_idle_does_not_take_another_reviewers_write(tmp_path: Path) -> None:
    clock = ScheduledClock()
    flicker = _reviewer("claude", (0.5, WORKING), (100.0, IDLE), (103.0, WORKING), (300.0, DONE))
    fake = FakeHerdr(
        clock,
        {
            "ccd": [flicker],
            "dev": [_reviewer("devin", (0.5, WORKING), (100.0, DONE))],
            "plan": [AgentScript(kind="claude")],
        },
    )
    # 観測は 34 秒から 5 秒ごと。r1 は 104 秒の観測だけ idle。r2 は 99 秒に書いて 119 秒で done
    devin = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "devin.md"
    claude = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save_at(clock, 99.0, devin, "devin review")
    _save_at(clock, 204.0, claude, "claude review")

    result = _run(fake, clock, _config("ccd", "dev"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert [slot.artifact for slot in result.reviewers] == [claude, devin]


def test_two_writes_to_one_file_complete_both_reviewers(tmp_path: Path) -> None:
    # 起動コマンドが違っても同じモデルなら同じ <モデル名>.md に保存する（ReviewConfig では検出できない）
    clock = ScheduledClock()
    fake = FakeHerdr(
        clock,
        {"ccd": [_reviewer("claude")], "ccd-opus": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]},
    )
    artifact = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "Claude-Opus.md"
    _save_at(clock, _sent_at(1) + 200.0, artifact, "first review")
    _save_at(clock, _sent_at(2) + 200.0, artifact, "second review")

    result = _run(fake, clock, _config("ccd", "ccd-opus"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert [(slot.status, slot.artifact) for slot in result.reviewers] == [
        (SlotStatus.COMPLETED, artifact),
        (SlotStatus.COMPLETED, artifact),
    ]


def test_one_write_is_never_counted_for_two_reviewers(tmp_path: Path) -> None:
    # 起動コマンドが違っても同じモデルなら同じ <モデル名>.md に保存する（ReviewConfig では検出できない）
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "ccd-opus": [_reviewer("claude")]})
    artifact = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "Claude-Opus.md"
    _save_at(clock, _sent_at(1) + 200.0, artifact, "only one review")

    result = _run(fake, clock, _config("ccd", "ccd-opus", review=600), tmp_path)

    assert result.status is RunStatus.REVIEW_FAILED
    assert [slot.status for slot in result.reviewers] == [SlotStatus.COMPLETED, SlotStatus.TIMED_OUT]


class _VanishingHerdr(FakeHerdr):
    """vanish_after 秒以降、get_agent がエージェントを見つけられなくなる。"""

    def __init__(self, clock: ScheduledClock, launches: dict[str, list[AgentScript]], *, vanish_after: float) -> None:
        super().__init__(clock, launches)
        self._now = clock.monotonic
        self._vanish_after = vanish_after

    def get_agent(self, target: str, *, timeout_s: float | None = None) -> AgentInfo:
        if self._now() >= self._vanish_after:
            raise HerdrError(HerdrErrorCode.AGENT_NOT_FOUND, f"agent target {target} not found")
        return super().get_agent(target, timeout_s=timeout_s)


def test_vanished_agent_is_notified_once_and_times_out(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = _VanishingHerdr(clock, {"ccd": [_reviewer("claude")]}, vanish_after=100.0)

    result = _run(fake, clock, _config("ccd", review=300), tmp_path)

    slot = result.reviewers[0]
    assert slot.status is SlotStatus.TIMED_OUT
    assert "agent_not_found" in slot.detail
    bodies = [body for _, body in fake.notifications]
    assert len(bodies) == 3  # 取得できない、失敗の確定、まとめ
    assert "状態を取得できません" in bodies[0]


def test_public_pull_request_uses_url_and_public_reviews(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    public_dir = tmp_path / PUBLIC_REVIEWS / "#12-feat-pub"
    _save_at(
        clock, 150.0, tmp_path / PARENT_REVIEWS / "#12-feat-parent" / "claude.md", "parent PR #12"
    )  # 証拠にしない
    _save_at(clock, 204.0, public_dir / "claude.md", "public PR #12")

    result = _run(fake, clock, _config("ccd"), tmp_path, target=PUB_12)

    assert result.status is RunStatus.PLANNING_STARTED
    assert (result.reviewers[0].agent_name, result.reviewers[0].artifact) == (
        "pub12-r1-claude",
        public_dir / "claude.md",
    )
    assert _args(fake, "create_tab") == [("pub#12", str(tmp_path))]
    assert fake.prompts == (
        ("w1:p1", "/pr-review https://github.com/usaturn/maatlog/pull/12"),
        ("w1:p2", "/review-fix-planning https://github.com/usaturn/maatlog/pull/12"),
    )
    assert fake.notifications[-1][0] == "herdr-pr-review pub#12"


def test_overlapping_number_passes_the_detected_directory(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    (tmp_path / PARENT_REVIEWS / "#445-old-branch").mkdir(parents=True)
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert fake.prompts[-1] == ("w1:p2", "/review-fix-planning reviews/usaturn/maatlog-poc/#445-feat-x")


def test_same_number_of_another_repository_passes_the_url(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    (tmp_path / PUBLIC_REVIEWS / "#445-public-branch").mkdir(parents=True)
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert fake.prompts[-1] == ("w1:p2", "/review-fix-planning https://github.com/usaturn/maatlog-poc/pull/445")


def test_planner_turn_that_ends_quickly_still_counts_as_started(tmp_path: Path) -> None:
    clock = ScheduledClock()
    planner = _reviewer("claude", (0.5, WORKING), (3.0, DONE))
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude"), planner]})
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd", planner="ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED


@pytest.mark.parametrize(
    ("planner", "status"),
    [
        (LaunchFailure(output="planner launcher failed"), SlotStatus.LAUNCH_FAILED),
        (AgentScript(kind="unknown"), SlotStatus.KIND_UNRESOLVED),
        (
            AgentScript(kind="claude", after_prompt=(StatusStep(after_s=10.0, status=WORKING),)),
            SlotStatus.PROMPT_FAILED,
        ),
    ],
)
def test_planner_failure_is_planning_failed(
    tmp_path: Path, planner: AgentScript | LaunchFailure, status: SlotStatus
) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [planner]})
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd", detect=10), tmp_path)

    assert result.status is RunStatus.PLANNING_FAILED
    assert result.planner is not None
    assert result.planner.status is status
    assert "review-fix-planning を起動できませんでした" in fake.notifications[-1][1]


def test_unusable_review_dir_name_fails_planning(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    (tmp_path / PARENT_REVIEWS / "#445-other").mkdir(parents=True)
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_FAILED
    assert result.planner is not None
    assert (result.planner.status, result.planner.pane_id) == (SlotStatus.PROMPT_FAILED, None)
    assert fake.remaining_launches() == {"plan": 1}


def test_unreadable_review_root_at_the_planner_stage_fails_planning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    # 完了待ちと planner の段階は同じ root を読む（Issue #483）。完了の直後に読めなくなった場合を、
    # planner の段階の読み取りだけを失敗させて再現する
    root = tmp_path / PARENT_REVIEWS

    def unreadable(*_args: object) -> None:
        raise ArtifactError(root, "レビュー成果物の場所を読めません: Not a directory")

    monkeypatch.setattr(orchestrator_module, "planning_review_dir", unreadable)
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_FAILED
    assert [slot.status for slot in result.reviewers] == [SlotStatus.COMPLETED]
    planner = result.planner
    assert planner is not None
    assert (planner.status, planner.pane_id) == (SlotStatus.PROMPT_FAILED, None)
    assert "レビュー成果物の場所を読めません" in planner.detail
    assert fake.remaining_launches() == {"plan": 1}
    assert "review-fix-planning を起動できませんでした" in fake.notifications[-1][1]


class _SplitLimitHerdr(FakeHerdr):
    """最初の splits 回の split_pane だけ成功し、それより後は error を送出する。"""

    def __init__(
        self,
        clock: ScheduledClock,
        launches: dict[str, list[AgentScript]],
        *,
        splits: int,
        error: Exception | None = None,
    ) -> None:
        super().__init__(clock, launches)
        self._splits_left = splits
        self._error = (
            HerdrError(HerdrErrorCode.EXECUTION_FAILED, "herdr could not split the pane") if error is None else error
        )

    def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
        if self._splits_left == 0:
            raise self._error
        self._splits_left -= 1
        return super().split_pane(pane_id, direction=direction, cwd=cwd)


class _StoppedHerdr(_SplitLimitHerdr):
    """通知も失敗する。herdr が止まった場合を表す。"""

    def notify(self, title: str, *, body: str) -> None:
        raise HerdrError(HerdrErrorCode.EXECUTION_FAILED, "herdr is not running")


@pytest.mark.parametrize("reviewers", [1, 2])
def test_planner_pane_failure_is_planning_failed(tmp_path: Path, reviewers: int) -> None:
    clock = ScheduledClock()
    pairs = [("ccd", "claude"), ("dev", "devin")][:reviewers]
    launches = {command: [_reviewer(kind)] for command, kind in pairs}
    launches["plan"] = [AgentScript(kind="claude")]
    # 格子の分割（2人では右へ1回）は成功させ、planner のペインの分割で失敗させる
    fake = _SplitLimitHerdr(clock, launches, splits=reviewers - 1)
    review_dir = tmp_path / PARENT_REVIEWS / "#445-feat-x"
    for position, (_, kind) in enumerate(pairs, start=1):
        _save_at(clock, _sent_at(position) + 200.0, review_dir / f"{kind}.md", f"review by {kind}")

    result = _run(fake, clock, _config(*(command for command, _ in pairs)), tmp_path)

    assert result.status is RunStatus.PLANNING_FAILED
    assert [(slot.status, slot.artifact) for slot in result.reviewers] == [
        (SlotStatus.COMPLETED, review_dir / f"{kind}.md") for _, kind in pairs
    ]
    planner = result.planner
    assert planner is not None
    assert (planner.status, planner.pane_id, planner.agent_name) == (SlotStatus.LAUNCH_FAILED, None, None)
    assert "planner のペインを作れませんでした" in planner.detail
    assert "herdr could not split the pane" in planner.detail
    assert fake.remaining_launches() == {"plan": 1}
    assert [body for _, body in fake.notifications[-2:]] == [
        f"planner（plan）: {planner.detail}",
        "全レビュアーの完了は確認しましたが、review-fix-planning を起動できませんでした（launch_failed）",
    ]


def test_planner_pane_failure_is_returned_even_if_notifications_fail(tmp_path: Path) -> None:
    clock = ScheduledClock()
    launches = {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]}
    fake = _StoppedHerdr(clock, launches, splits=0)
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_FAILED
    assert result.planner is not None
    assert result.planner.status is SlotStatus.LAUNCH_FAILED
    assert fake.notifications == ()


def test_reviewer_pane_failure_is_still_raised(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = _SplitLimitHerdr(clock, {"ccd": [_reviewer("claude")], "dev": [_reviewer("devin")]}, splits=0)
    with pytest.raises(HerdrError, match="herdr could not split the pane"):
        _run(fake, clock, _config("ccd", "dev"), tmp_path)
    assert _args(fake, "run_in_pane") == []


def test_unexpected_error_from_the_planner_pane_is_not_swallowed(tmp_path: Path) -> None:
    clock = ScheduledClock()
    launches = {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]}
    fake = _SplitLimitHerdr(clock, launches, splits=0, error=ValueError("pane id is not valid"))
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")
    with pytest.raises(ValueError, match="pane id is not valid"):
        _run(fake, clock, _config("ccd"), tmp_path)


class _BrokenTabHerdr(FakeHerdr):
    def create_tab(self, *, label: str, cwd: Path) -> CreatedTab:
        raise HerdrError(HerdrErrorCode.EXECUTION_FAILED, "herdr is not running")


def test_tab_creation_failure_is_raised(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = _BrokenTabHerdr(clock, {"ccd": [_reviewer("claude")]})
    with pytest.raises(HerdrError):
        _run(fake, clock, _config("ccd"), tmp_path)
    assert _args(fake, "split_pane") == []


def test_unreadable_reviews_root_stops_before_creating_anything(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")]})
    (tmp_path / "reviews").write_text("not a directory", encoding="utf-8")
    with pytest.raises(ArtifactError):
        _run(fake, clock, _config("ccd"), tmp_path)
    assert [call.method for call in fake.calls] == ["list_tabs", "list_agents"]


@pytest.mark.parametrize(
    ("target", "broken"),
    [(PR_445, PARENT_REVIEWS), (PUB_12, PUBLIC_REVIEWS)],
)
def test_unreadable_target_root_stops_before_creating_anything(
    tmp_path: Path, target: PullRequestTarget, broken: Path
) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")]})
    path = tmp_path / broken
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not a directory", encoding="utf-8")
    with pytest.raises(ArtifactError) as caught:
        _run(fake, clock, _config("ccd", review=300), tmp_path, target=target)
    assert caught.value.path == path
    assert [call.method for call in fake.calls] == ["list_tabs", "list_agents"]


def test_baseline_falls_back_to_the_pre_check_when_it_cannot_be_retaken(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    # 1〜10 秒は reviews/ を読めない。送信直前（4 秒）の基準の取り直しは失敗し、事前確認（0 秒）の基準が残る。
    # 6 秒に保存し、19 秒からの観測は読める
    hidden = _unreadable_between(clock, tmp_path / PARENT_REVIEWS, 1.0, 10.0)
    _save_at(clock, 6.0, hidden / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert result.reviewers[0].artifact == tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    assert _unreadable_notices(fake) == []


def test_relative_repo_root_is_rejected() -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")]})
    with pytest.raises(ValueError):
        _run(fake, clock, _config("ccd"), Path("relative/repo"))
    assert fake.calls == ()


class _SilentHerdr(FakeHerdr):
    def notify(self, title: str, *, body: str) -> None:
        raise HerdrError(HerdrErrorCode.EXECUTION_FAILED, "notification failed")


def test_notification_failure_does_not_stop_the_run(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = _SilentHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED


class _FlakyHerdr(FakeHerdr):
    """[fail_from, fail_until) 秒の間だけ get_agent が失敗する（herdr の一時的な不調）。"""

    def __init__(
        self, clock: ScheduledClock, launches: dict[str, list[AgentScript]], *, fail_from: float, fail_until: float
    ) -> None:
        super().__init__(clock, launches)
        self._now = clock.monotonic
        self._window = (fail_from, fail_until)

    def get_agent(self, target: str, *, timeout_s: float | None = None) -> AgentInfo:
        if self._window[0] <= self._now() < self._window[1]:
            raise HerdrError(HerdrErrorCode.EXECUTION_FAILED, "herdr did not answer")
        return super().get_agent(target, timeout_s=timeout_s)


def test_write_during_failed_observations_still_counts_for_its_writer(tmp_path: Path) -> None:
    clock = ScheduledClock()
    # 観測は 19 秒から 5 秒ごと。199・204・209 秒の観測が失敗し、その間の 204 秒に成果物を書く
    fake = _FlakyHerdr(
        clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]}, fail_from=196.0, fail_until=210.0
    )
    artifact = tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    _save_at(clock, 204.0, artifact, "review")

    result = _run(fake, clock, _config("ccd", review=600), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert result.reviewers[0].artifact == artifact


def test_agent_unreadable_after_detection_is_not_reported_as_undetected(tmp_path: Path) -> None:
    clock = ScheduledClock()
    # 1 秒に unknown で検出し、2 秒以降は get_agent が失敗し続ける
    startup = (StatusStep(after_s=1.0, status=UNKNOWN),)
    fake = _FlakyHerdr(
        clock, {"ccd": [AgentScript(kind="claude", startup=startup)]}, fail_from=2.0, fail_until=math.inf
    )

    result = _run(fake, clock, _config("ccd", detect=30), tmp_path)

    slot = result.reviewers[0]
    assert (slot.status, slot.kind) == (SlotStatus.LAUNCH_FAILED, "claude")
    assert "種別 claude" in slot.detail
    assert "herdr did not answer" in slot.detail
    assert "検出できませんでした" not in slot.detail


def test_write_while_the_reviews_root_is_unreadable_completes_its_writer(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    # 観測は 19 秒から 5 秒ごと。154〜259 秒の観測は reviews/ を読めず、その間の 200 秒に保存する（done は 304 秒）
    hidden = _unreadable_between(clock, tmp_path / PARENT_REVIEWS, 150.0, 260.0)
    _save_at(clock, 200.0, hidden / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert result.reviewers[0].artifact == tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    notices = _unreadable_notices(fake)
    assert len(notices) == 1
    assert notices[0].startswith(str(tmp_path / PARENT_REVIEWS))
    assert "レビュー成果物の場所を読めません" in notices[0]


def test_writer_that_settles_while_unreadable_still_receives_its_write(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(
        clock,
        {"ccd": [_reviewer("claude", (0.5, WORKING), (200.0, DONE))], "plan": [AgentScript(kind="claude")]},
    )
    # 202 秒に保存して 204 秒に done。204・209 秒の観測で2回落ち着くが、reviews/ は 150〜260 秒に読めない
    hidden = _unreadable_between(clock, tmp_path / PARENT_REVIEWS, 150.0, 260.0)
    _save_at(clock, 202.0, hidden / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd", review=600), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert result.reviewers[0].artifact == tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"


def test_each_unreadable_interval_is_notified_once(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    # 104〜119 秒と 154〜169 秒の観測が失敗する。間の 124〜149 秒は読める
    _unreadable_between(clock, tmp_path / PARENT_REVIEWS, 100.0, 120.0)
    _unreadable_between(clock, tmp_path / PARENT_REVIEWS, 150.0, 170.0)
    _save_at(clock, 204.0, tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert len(_unreadable_notices(fake)) == 2


def test_reviews_root_unreadable_until_the_limit_is_not_blamed_as_missing(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude", (0.5, WORKING), (100.0, DONE))]})
    # 104 秒に done。54 秒以降は reviews/ を読めないまま、304 秒にレビュー待ちの上限を超える
    _unreadable_between(clock, tmp_path / PARENT_REVIEWS, 50.0, math.inf)

    result = _run(fake, clock, _config("ccd", review=300), tmp_path)

    assert result.status is RunStatus.REVIEW_FAILED
    slot = result.reviewers[0]
    assert slot.status is SlotStatus.TIMED_OUT
    assert "成果物の場所を読めず" in slot.detail
    assert "レビュー成果物の場所を読めません" in slot.detail
    assert "最後の状態: done" in slot.detail
    assert "成果物の欠落" not in slot.detail
    assert len(_unreadable_notices(fake)) == 1


def test_reviews_root_unreadable_from_the_launch_uses_the_pre_check_baseline(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccd": [_reviewer("claude")], "plan": [AgentScript(kind="claude")]})
    # 1〜100 秒は読めない。送信直前（4 秒）の基準の取り直しと、19〜99 秒の観測が失敗する
    hidden = _unreadable_between(clock, tmp_path / PARENT_REVIEWS, 1.0, 100.0)
    _save_at(clock, 60.0, hidden / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd"), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert result.reviewers[0].artifact == tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
    assert len(_unreadable_notices(fake)) == 1


def test_recovery_at_the_review_limit_still_completes_the_writer(tmp_path: Path) -> None:
    clock = ScheduledClock()
    fake = FakeHerdr(
        clock,
        {"ccd": [_reviewer("claude", (0.5, WORKING), (100.0, DONE))], "plan": [AgentScript(kind="claude")]},
    )
    # 102 秒に保存して 104 秒に done。reviews/ は 50〜304 秒に読めず、上限（304 秒）の観測で読めるようになる
    hidden = _unreadable_between(clock, tmp_path / PARENT_REVIEWS, 50.0, 304.0)
    _save_at(clock, 102.0, hidden / "#445-feat-x" / "claude.md", "review")

    result = _run(fake, clock, _config("ccd", review=300), tmp_path)

    assert result.status is RunStatus.PLANNING_STARTED
    assert result.reviewers[0].artifact == tmp_path / PARENT_REVIEWS / "#445-feat-x" / "claude.md"
