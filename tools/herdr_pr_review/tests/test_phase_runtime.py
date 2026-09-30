from pathlib import Path

from tools.herdr_pr_review.fake_herdr import AgentScript, FakeClock, FakeHerdr, StatusStep
from tools.herdr_pr_review.herdr import AgentStatus, SplitDirection
from tools.herdr_pr_review.phase_runtime import StartupRequest, launch_and_wait


def test_shared_startup_launches_all_workers_before_waiting_and_returns_ready_agents() -> None:
    clock = FakeClock()
    herdr = FakeHerdr(
        clock,
        {
            "review-a": [AgentScript(kind="claude")],
            "review-b": [AgentScript(kind="pi")],
        },
    )

    first = herdr.create_tab(label="runtime", cwd=Path("/tmp")).root_pane.pane_id
    second = herdr.split_pane(first, direction=SplitDirection.RIGHT, cwd=Path("/tmp")).pane_id
    outcomes = launch_and_wait(
        herdr,
        clock,
        (StartupRequest(first, "review-a"), StartupRequest(second, "review-b")),
        timeout_s=10,
    )

    methods = [call.method for call in herdr.calls]
    assert methods.index("run_in_pane") < methods.index("get_agent")
    assert methods.count("run_in_pane") == 2
    assert [outcome.agent.agent if outcome.agent else None for outcome in outcomes] == ["claude", "pi"]
    assert all(outcome.ready for outcome in outcomes)


def test_shared_startup_timeout_preserves_last_agent_identity_and_status() -> None:
    clock = FakeClock()
    herdr = FakeHerdr(
        clock,
        {"stuck": [AgentScript(kind="claude", startup=(StatusStep(after_s=0, status=AgentStatus.WORKING),))]},
    )

    pane = herdr.create_tab(label="runtime", cwd=Path("/tmp")).root_pane.pane_id
    (outcome,) = launch_and_wait(
        herdr,
        clock,
        (StartupRequest(pane, "stuck"),),
        timeout_s=1,
    )

    assert not outcome.ready
    assert outcome.agent is not None and outcome.agent.agent == "claude"
    assert outcome.last_status is AgentStatus.WORKING
    assert outcome.launch_error is None
