import json
from pathlib import Path
from typing import Any

import pytest

from tools.herdr_pr_review.fake_herdr import (
    AgentScript,
    FakeClock,
    FakeHerdr,
    FakeScenarioError,
    LaunchFailure,
    StatusStep,
)
from tools.herdr_pr_review.herdr import (
    AgentInfo,
    AgentStatus,
    HerdrClient,
    HerdrError,
    HerdrErrorCode,
    SplitDirection,
    TabInfo,
)
from tools.herdr_pr_review.models import Clock

REPO = Path("/workspaces/maatlog")
HERDR_FIXTURES = Path(__file__).parent / "fixtures" / "herdr"


def _client(fake: FakeHerdr) -> HerdrClient:
    """FakeHerdr が HerdrClient を満たすことを pyright に確かめさせる。"""
    return fake


def _launch(fake: FakeHerdr, command: str) -> str:
    created = fake.create_tab(label="pr#445", cwd=REPO)
    fake.run_in_pane(created.root_pane.pane_id, command)
    return created.root_pane.pane_id


def test_fake_clock_is_a_clock() -> None:
    fake_clock = FakeClock()
    clock: Clock = fake_clock
    assert clock.monotonic() == 0.0
    clock.sleep(2.5)
    assert clock.monotonic() == 2.5
    fake_clock.advance_to(1.0)
    assert clock.monotonic() == 2.5
    fake_clock.advance_to(3.25)
    assert clock.monotonic() == 3.25
    with pytest.raises(ValueError):
        clock.sleep(-1)


def test_scripts_validate_step_order() -> None:
    with pytest.raises(ValueError):
        AgentScript(
            kind="claude",
            startup=(
                StatusStep(after_s=4.0, status=AgentStatus.IDLE),
                StatusStep(after_s=1.0, status=AgentStatus.UNKNOWN),
            ),
        )
    with pytest.raises(ValueError):
        AgentScript(kind="claude", startup=())


def test_startup_progresses_through_detection_to_idle() -> None:
    clock = FakeClock()
    fake = FakeHerdr(clock, {"launch-a": [AgentScript(kind="claude")]})
    client = _client(fake)
    pane = _launch(fake, "launch-a")
    with pytest.raises(HerdrError) as not_found:
        client.get_agent(pane)
    assert not_found.value.code == HerdrErrorCode.AGENT_NOT_FOUND
    with pytest.raises(HerdrError):
        client.wait_agent(pane, timeout_ms=180_000)
    assert clock.monotonic() == 0.0
    clock.advance(1.0)
    assert client.get_agent(pane).agent_status is AgentStatus.UNKNOWN
    info = client.wait_agent(pane, timeout_ms=180_000)
    assert (info.agent, info.agent_status, clock.monotonic()) == ("claude", AgentStatus.IDLE, 4.0)
    assert [agent.pane_id for agent in client.list_agents()] == [pane]


@pytest.mark.parametrize("kind", ["claude", "devin", "pi", "cursor"])
def test_fake_reproduces_probe_startup_timeline(kind: str) -> None:
    path = HERDR_FIXTURES / f"startup_timeline_{kind}.json"
    timeline: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    steps = tuple(
        StatusStep(after_s=sample["t_ms"] / 1000, status=AgentStatus(sample["agent_status"]))
        for sample in timeline["samples"]
        if sample["exit_code"] == 0
    )
    clock = FakeClock()
    fake = FakeHerdr(clock, {"launch": [AgentScript(kind=timeline["expected_kind"], startup=steps)]})
    pane = _launch(fake, "launch")
    after_launch, after_detect = timeline["waits"]
    assert after_launch["exit_code"] == 1
    with pytest.raises(HerdrError) as caught:
        fake.wait_agent(pane, timeout_ms=180_000)
    assert caught.value.code == HerdrErrorCode.AGENT_NOT_FOUND
    clock.advance_to(after_detect["started_t_ms"] / 1000)
    info = fake.wait_agent(pane, timeout_ms=180_000)
    assert (info.agent, info.agent_status) == (kind, AgentStatus.IDLE)
    assert clock.monotonic() == pytest.approx(after_detect["returned_t_ms"] / 1000)


def test_rename_prompt_and_completion() -> None:
    clock = FakeClock()
    fake = FakeHerdr(clock, {"launch-d": [AgentScript(kind="devin")]})
    pane = _launch(fake, "launch-d")
    clock.advance(4.0)
    assert fake.rename_agent(pane, "pr445-r1-devin").name == "pr445-r1-devin"
    info = fake.prompt_agent("pr445-r1-devin", "/devin:pr-review #445", timeout_ms=600_000)
    assert (info.agent_status, clock.monotonic()) == (AgentStatus.DONE, 34.0)
    assert fake.prompts == (("pr445-r1-devin", "/devin:pr-review #445"),)
    assert fake.get_agent(pane).name == "pr445-r1-devin"


def test_prompt_timeout_means_turn_may_be_running() -> None:
    clock = FakeClock()
    fake = FakeHerdr(clock, {"launch-a": [AgentScript(kind="claude")]})
    pane = _launch(fake, "launch-a")
    clock.advance(4.0)
    with pytest.raises(HerdrError) as caught:
        fake.prompt_agent(pane, "/pr-review #445", timeout_ms=15_000)
    assert caught.value.code == HerdrErrorCode.TIMEOUT
    assert clock.monotonic() == 19.0
    assert fake.prompts == ((pane, "/pr-review #445"),)
    assert fake.get_agent(pane).agent_status is AgentStatus.WORKING
    info = fake.wait_agent(pane, timeout_ms=3_600_000)
    assert (info.agent_status, clock.monotonic()) == (AgentStatus.DONE, 34.0)


def test_prompt_without_activity_is_stalled() -> None:
    clock = FakeClock()
    fake = FakeHerdr(clock, {"launch-a": [AgentScript(kind="claude", after_prompt=())]})
    pane = _launch(fake, "launch-a")
    clock.advance(4.0)
    with pytest.raises(HerdrError) as stalled:
        fake.prompt_agent(pane, "/help", timeout_ms=30_000)
    assert stalled.value.code == HerdrErrorCode.AGENT_PROMPT_STALLED
    assert "current status is idle" in stalled.value.message
    assert clock.monotonic() == 9.0
    with pytest.raises(HerdrError) as short:
        fake.prompt_agent(pane, "/help", timeout_ms=3_000)
    assert short.value.code == HerdrErrorCode.TIMEOUT
    assert clock.monotonic() == 12.0
    assert len(fake.prompts) == 2


def test_blocked_agent_is_reported_and_rejects_prompts() -> None:
    clock = FakeClock()
    script = AgentScript(
        kind="cursor",
        after_prompt=(
            StatusStep(after_s=1.0, status=AgentStatus.WORKING),
            StatusStep(after_s=10.0, status=AgentStatus.BLOCKED),
            StatusStep(after_s=100.0, status=AgentStatus.WORKING),
            StatusStep(after_s=200.0, status=AgentStatus.DONE),
        ),
    )
    fake = FakeHerdr(clock, {"launch-c": [script]})
    pane = _launch(fake, "launch-c")
    clock.advance(4.0)
    info = fake.prompt_agent(pane, "/pr-review #445", timeout_ms=600_000)
    assert (info.agent_status, clock.monotonic()) == (AgentStatus.BLOCKED, 14.0)
    with pytest.raises(HerdrError) as caught:
        fake.prompt_agent(pane, "y", timeout_ms=10_000)
    assert caught.value.code == HerdrErrorCode.AGENT_BLOCKED
    assert len(fake.prompts) == 1
    done = fake.wait_agent(pane, timeout_ms=600_000, until=AgentStatus.DONE)
    assert (done.agent_status, clock.monotonic()) == (AgentStatus.DONE, 204.0)


def test_wait_timeout_advances_clock_to_deadline() -> None:
    clock = FakeClock()
    script = AgentScript(kind="pi", after_prompt=(StatusStep(after_s=0.5, status=AgentStatus.WORKING),))
    fake = FakeHerdr(clock, {"launch-p": [script]})
    pane = _launch(fake, "launch-p")
    clock.advance(4.0)
    with pytest.raises(HerdrError):
        fake.prompt_agent(pane, "/skill:pr-review #445", timeout_ms=10_000)
    with pytest.raises(HerdrError) as caught:
        fake.wait_agent(pane, timeout_ms=3_600_000)
    assert caught.value.code == HerdrErrorCode.TIMEOUT
    assert clock.monotonic() == 14.0 + 3600.0


def test_launch_failure_is_never_detected_and_output_is_readable() -> None:
    clock = FakeClock()
    output = "\n".join(["prompt", "[launcher] ERROR: key is not set.", "", "export the key and retry", "prompt"])
    fake = FakeHerdr(clock, {"launch-p": [LaunchFailure(output=output)]})
    pane = _launch(fake, "launch-p")
    clock.advance(120.0)
    with pytest.raises(HerdrError) as caught:
        fake.get_agent(pane)
    assert caught.value.code == HerdrErrorCode.AGENT_NOT_FOUND
    assert fake.list_agents() == ()
    assert fake.read_pane(pane, lines=3) == "\nexport the key and retry\nprompt"


@pytest.mark.parametrize("kind", ["unknown", "gemini"])
def test_unresolved_kinds_are_reported_as_detected(kind: str) -> None:
    clock = FakeClock()
    fake = FakeHerdr(clock, {"launch-g": [AgentScript(kind=kind)]})
    pane = _launch(fake, "launch-g")
    clock.advance(4.0)
    assert fake.get_agent(pane).agent == kind


def test_same_command_uses_scripts_in_order() -> None:
    clock = FakeClock()
    fake = FakeHerdr(clock, {"launch-a": [LaunchFailure(output="error"), AgentScript(kind="pi")]})
    pane = _launch(fake, "launch-a")
    fake.run_in_pane(pane, "launch-a")
    clock.advance(4.0)
    assert fake.get_agent(pane).agent == "pi"
    assert fake.remaining_launches() == {}
    with pytest.raises(FakeScenarioError):
        fake.run_in_pane(pane, "launch-a")
    other = fake.split_pane(pane, direction=SplitDirection.RIGHT, cwd=REPO)
    with pytest.raises(FakeScenarioError):
        fake.run_in_pane(other.pane_id, "launch-a")


def test_rename_rules_and_existing_agents_are_read_only() -> None:
    clock = FakeClock()
    existing = AgentInfo(
        agent="claude",
        agent_status=AgentStatus.IDLE,
        pane_id="w9:p1",
        tab_id="w9:t1",
        workspace_id="w9",
        name="pr445-r1-claude",
    )
    fake = FakeHerdr(clock, {"launch-a": [AgentScript(kind="claude")]}, existing_agents=[existing])
    pane = _launch(fake, "launch-a")
    clock.advance(4.0)
    with pytest.raises(HerdrError) as invalid:
        fake.rename_agent(pane, "Pr445-Upper")
    assert invalid.value.code == HerdrErrorCode.INVALID_AGENT_NAME
    with pytest.raises(HerdrError) as taken:
        fake.rename_agent(pane, "pr445-r1-claude")
    assert taken.value.code == HerdrErrorCode.AGENT_NAME_TAKEN
    assert fake.get_agent("pr445-r1-claude") == existing
    assert [agent.name for agent in fake.list_agents()] == ["pr445-r1-claude", None]
    with pytest.raises(FakeScenarioError):
        fake.prompt_agent("pr445-r1-claude", "hello", timeout_ms=10_000)
    with pytest.raises(FakeScenarioError):
        fake.wait_agent("w9:p1", timeout_ms=10_000)


def test_tabs_panes_notifications_and_calls() -> None:
    clock = FakeClock()
    existing_tab = TabInfo(tab_id="w1:t1", workspace_id="w1", label="pr#445")
    other_workspace_tab = TabInfo(tab_id="w2:t1", workspace_id="w2", label="elsewhere")
    fake = FakeHerdr(clock, {}, existing_tabs=[existing_tab, other_workspace_tab])
    created = fake.create_tab(label="pub#12", cwd=REPO)
    assert (created.tab.tab_id, created.root_pane.tab_id) == ("w1:t2", "w1:t2")
    right = fake.split_pane(created.root_pane.pane_id, direction=SplitDirection.RIGHT, cwd=REPO)
    down = fake.split_pane(right.pane_id, direction=SplitDirection.DOWN, cwd=REPO)
    assert len({created.root_pane.pane_id, right.pane_id, down.pane_id}) == 3
    assert [tab.label for tab in fake.list_tabs()] == ["pr#445", "pub#12"]
    with pytest.raises(HerdrError) as caught:
        fake.split_pane("w1:p999999", direction=SplitDirection.DOWN, cwd=REPO)
    assert caught.value.code == HerdrErrorCode.PANE_NOT_FOUND
    assert fake.read_pane(down.pane_id, lines=10) == ""
    fake.notify("pr#445", body="r2 is blocked")
    assert fake.notifications == (("pr#445", "r2 is blocked"),)
    assert [call.method for call in fake.calls] == [
        "create_tab",
        "split_pane",
        "split_pane",
        "list_tabs",
        "split_pane",
        "read_pane",
        "notify",
    ]
    assert fake.calls[0].args == ("pub#12", str(REPO))


def test_fake_herdr_lists_and_closes_owned_panes_and_tab_in_order() -> None:
    clock = FakeClock()
    fake = FakeHerdr(clock, {})
    tab = fake.create_tab(label="loop", cwd=REPO)
    root_pane = tab.root_pane.pane_id
    child_pane = fake.split_pane(root_pane, direction=SplitDirection.RIGHT, cwd=REPO).pane_id

    assert {pane.pane_id for pane in fake.list_panes()} == {root_pane, child_pane}
    with pytest.raises(FakeScenarioError, match="still has panes"):
        fake.close_tab(tab.tab.tab_id)

    fake.close_pane(root_pane)
    fake.close_pane(child_pane)
    fake.close_tab(tab.tab.tab_id)

    assert fake.list_panes() == ()
    assert not any(item.tab_id == tab.tab.tab_id for item in fake.list_tabs())
