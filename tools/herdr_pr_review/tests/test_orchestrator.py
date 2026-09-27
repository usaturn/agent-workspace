from pathlib import Path

import pytest

from tools.herdr_pr_review.fake_herdr import AgentScript, FakeHerdr, ScheduledClock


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
