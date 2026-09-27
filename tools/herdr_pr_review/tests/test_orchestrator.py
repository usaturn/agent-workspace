import os
from pathlib import Path

import pytest

from tools.herdr_pr_review.config import load_skill_syntax
from tools.herdr_pr_review.fake_herdr import (
    AgentScript,
    FakeHerdr,
    LaunchFailure,
    ScheduledClock,
    StatusStep,
)
from tools.herdr_pr_review.herdr import AgentInfo, AgentStatus, TabInfo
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
    review_dir = tmp_path / "reviews" / "#445-feat-x"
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
        ("w1:p5", "/review-fix-planning #445"),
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
    fake = FakeHerdr(clock, {"x": [LaunchFailure(output="")] * count})
    result = _run(fake, clock, _config(*["x"] * count, detect=1), tmp_path)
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
