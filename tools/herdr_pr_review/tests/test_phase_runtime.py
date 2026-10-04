import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from tools.herdr_pr_review.fake_herdr import AgentScript, FakeClock, FakeHerdr, StatusStep
from tools.herdr_pr_review.herdr import (
    AgentInfo,
    AgentStatus,
    CommandResult,
    HerdrError,
    HerdrErrorCode,
    SplitDirection,
)
from tools.herdr_pr_review.herdr_cli import CliHerdrClient
from tools.herdr_pr_review.phase_runtime import StartupOutcome, StartupRequest, launch_and_wait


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


class StartupRunner:
    def __init__(
        self,
        clock: FakeClock,
        *,
        kind: str = "claude",
        ready_at: float | None = 0,
        explanation_changes: dict[str, object] | None = None,
        explanation_error: bool = False,
        changing_identity: bool = False,
        observation_delay: float = 0,
    ) -> None:
        self.clock = clock
        self.kind = kind
        self.ready_at = ready_at
        self.explanation_changes = explanation_changes or {}
        self.explanation_error = explanation_error
        self.changing_identity = changing_identity
        self.observation_delay = observation_delay
        self.get_calls = 0
        self.calls: list[tuple[tuple[str, ...], float, float | None]] = []

    def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
        self.calls.append((tuple(argv), self.clock.monotonic(), timeout_s))
        action = argv[1:3]
        if tuple(action) == ("pane", "run"):
            return CommandResult(argv=tuple(argv), exit_code=0, stdout="", stderr="")
        self.clock.advance(min(self.observation_delay, timeout_s or self.observation_delay))
        if timeout_s is not None and self.observation_delay >= timeout_s:
            raise subprocess.TimeoutExpired(argv, timeout_s)
        if tuple(action) == ("agent", "get"):
            self.get_calls += 1
            agent = {
                "agent": self.kind,
                "agent_status": "idle",
                "pane_id": "w1:p1",
                "tab_id": "w1:t1",
                "workspace_id": "w1",
                "name": None,
                "cwd": "/tmp",
                "terminal_id": "terminal-1",
                "agent_session": f"session-{self.get_calls}" if self.changing_identity else "session-1",
            }
            stdout = json.dumps({"result": {"type": "agent_info", "agent": agent}})
            return CommandResult(argv=tuple(argv), exit_code=0, stdout=stdout, stderr="")
        assert tuple(argv[1:]) == ("agent", "explain", "w1:p1", "--json")
        if self.explanation_error:
            return CommandResult(
                argv=tuple(argv),
                exit_code=1,
                stdout="",
                stderr='{"error":{"code":"agent_explain_unavailable","message":"no screen evidence"}}',
            )
        ready = self.ready_at is not None and self.clock.monotonic() >= self.ready_at
        explanation: dict[str, object] = {
            "agent": self.kind,
            "state": "idle",
            "matched_rule": (
                {"id": "live_prompt_box", "state": "idle", "region": "prompt_box_body", "priority": 950}
                if ready
                else None
            ),
            "visible_idle": ready,
            "visible_blocker": False,
            "visible_working": False,
            "screen_detection_skipped": False,
            "skip_state_update": False,
            "fallback_reason": None if ready else "default_known_agent_idle_fallback",
            "manifest_version": "2026.09.11.1",
            "evaluated_rules": [],
        }
        explanation.update(self.explanation_changes)
        return CommandResult(argv=tuple(argv), exit_code=0, stdout=json.dumps(explanation), stderr="")


def _startup(runner: StartupRunner, timeout_s: float = 3) -> StartupOutcome:
    return launch_and_wait(
        CliHerdrClient(workspace_id="w1", runner=runner),
        runner.clock,
        (StartupRequest("w1:p1", "ccdo"),),
        timeout_s=timeout_s,
    )[0]


def test_claude_startup_waits_for_the_real_prompt_box_after_fallback_idle() -> None:
    clock = FakeClock()
    outcome = _startup(StartupRunner(clock, ready_at=2))

    assert outcome.ready
    assert clock.monotonic() == 2
    assert outcome.last_error is None


def test_claude_fallback_idle_times_out_without_becoming_input_ready() -> None:
    clock = FakeClock()
    outcome = _startup(StartupRunner(clock, ready_at=None), timeout_s=1.25)

    assert not outcome.ready
    assert clock.monotonic() == 1.25
    assert outcome.last_error is not None
    assert "default_known_agent_idle_fallback" in outcome.last_error.message


@pytest.mark.parametrize(
    ("timeout_s", "ready_at", "last_action"),
    [
        pytest.param(1.0, None, "get", id="get-timeout"),
        pytest.param(1.25, None, "explain", id="explain-timeout"),
        pytest.param(1.4, 1.2, "get", id="identity-recheck-timeout"),
    ],
)
def test_deadline_limited_observations_preserve_the_last_detection_reason(
    timeout_s: float, ready_at: float | None, last_action: str
) -> None:
    clock = FakeClock()
    runner = StartupRunner(clock, ready_at=ready_at, observation_delay=0.2)
    outcome = _startup(runner, timeout_s=timeout_s)

    assert not outcome.ready
    assert clock.monotonic() == pytest.approx(timeout_s)
    assert runner.calls[-1][0][1:3] == ("agent", last_action)
    assert outcome.last_error is not None
    assert outcome.last_error.code == "agent_not_ready"
    if ready_at is None:
        assert "default_known_agent_idle_fallback" in outcome.last_error.message
    else:
        assert "default_known_agent_idle_fallback" not in outcome.last_error.message
        assert outcome.last_error.message == (
            "Claude input box confirmed, but agent identity recheck did not finish before the startup deadline"
        )
        cause = outcome.last_error.__cause__
        assert isinstance(cause, HerdrError)
        assert cause.code == HerdrErrorCode.TIMEOUT
        assert outcome.last_error.argv == cause.argv == ("herdr", "agent", "get", "w1:p1")
        assert outcome.last_error.exit_code is cause.exit_code is None


@pytest.mark.parametrize("finishing_action", ["get", "explain"])
def test_deadline_expiring_between_observations_preserves_the_last_detection_reason(finishing_action: str) -> None:
    clock = FakeClock()
    deadline = 1.4

    class FinishingAtDeadlineRunner(StartupRunner):
        def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
            result = super().__call__(argv, timeout_s=timeout_s)
            if tuple(argv[1:3]) == ("agent", finishing_action) and self.clock.monotonic() > 1:
                self.clock.advance(deadline - self.clock.monotonic())
            return result

    runner = FinishingAtDeadlineRunner(clock, ready_at=1.2, observation_delay=0.2)
    outcome = _startup(runner, timeout_s=deadline)

    assert not outcome.ready
    assert clock.monotonic() == deadline
    assert runner.calls[-1][0][1:3] == ("agent", finishing_action)
    assert outcome.last_error is not None
    assert outcome.last_error.code == "agent_not_ready"
    if finishing_action == "get":
        assert "default_known_agent_idle_fallback" in outcome.last_error.message
    else:
        assert "default_known_agent_idle_fallback" not in outcome.last_error.message
        assert outcome.last_error.message == (
            "Claude input box confirmed, but agent identity recheck did not finish before the startup deadline"
        )
        cause = outcome.last_error.__cause__
        assert isinstance(cause, HerdrError)
        assert cause.code == HerdrErrorCode.TIMEOUT
        assert outcome.last_error.argv == cause.argv == ()
        assert outcome.last_error.exit_code is cause.exit_code is None


@pytest.mark.parametrize(
    ("error_code", "at_deadline"),
    [
        pytest.param("timeout", False, id="timeout-before-deadline"),
        pytest.param("timeout", True, id="timeout-at-deadline"),
        pytest.param("invalid_response", False, id="other-error-before-deadline"),
        pytest.param("invalid_response", True, id="other-error-at-deadline"),
    ],
)
def test_identity_recheck_errors_preserve_original_information(error_code: str, at_deadline: bool) -> None:
    clock = FakeClock()
    deadline = 1.0
    recheck_errors: list[HerdrError] = []

    class FailingIdentityRecheckRunner(StartupRunner):
        def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
            result = super().__call__(argv, timeout_s=timeout_s)
            if tuple(argv[1:3]) != ("agent", "get") or self.get_calls % 2 != 0:
                return result
            if at_deadline:
                self.clock.advance(deadline - self.clock.monotonic())
            error = HerdrError(error_code, "identity recheck failed", argv=argv, exit_code=1)
            recheck_errors.append(error)
            raise error

    outcome = _startup(FailingIdentityRecheckRunner(clock), timeout_s=deadline)

    assert not outcome.ready
    assert clock.monotonic() == deadline
    assert outcome.last_error is not None
    assert outcome.last_error.argv == ("herdr", "agent", "get", "w1:p1")
    assert outcome.last_error.exit_code == 1
    assert "default_known_agent_idle_fallback" not in outcome.last_error.message
    if error_code == HerdrErrorCode.TIMEOUT and at_deadline:
        assert outcome.last_error.code == "agent_not_ready"
        assert outcome.last_error.message == (
            "Claude input box confirmed, but agent identity recheck did not finish before the startup deadline"
        )
        assert outcome.last_error.__cause__ is recheck_errors[-1]
    else:
        assert outcome.last_error is recheck_errors[-1]


@pytest.mark.parametrize(
    ("error_code", "at_deadline"),
    [
        pytest.param("timeout", False, id="timeout-before-deadline"),
        pytest.param("invalid_response", False, id="other-error-before-deadline"),
        pytest.param("invalid_response", True, id="other-error-at-deadline"),
    ],
)
def test_new_observation_errors_are_not_hidden_by_previous_detection_evidence(
    error_code: str, at_deadline: bool
) -> None:
    clock = FakeClock()
    deadline = 1.0

    class FailingSecondObservationRunner(StartupRunner):
        def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
            result = super().__call__(argv, timeout_s=timeout_s)
            if tuple(argv[1:3]) != ("agent", "get") or self.get_calls != 2:
                return result
            if at_deadline:
                self.clock.advance(deadline - self.clock.monotonic())
            if error_code == "timeout":
                assert timeout_s is not None
                raise subprocess.TimeoutExpired(argv, timeout_s)
            return CommandResult(
                argv=tuple(argv),
                exit_code=1,
                stdout="",
                stderr=json.dumps({"error": {"code": error_code, "message": "latest observation failed"}}),
            )

    runner = FailingSecondObservationRunner(clock, ready_at=None)
    outcome = _startup(runner, timeout_s=deadline)

    assert not outcome.ready
    assert clock.monotonic() == deadline
    assert runner.calls[-1][1] < deadline
    assert outcome.last_error is not None
    assert outcome.last_error.code == error_code
    assert "default_known_agent_idle_fallback" not in outcome.last_error.message


def test_prompt_box_confirmed_before_the_deadline_clears_previous_detection_evidence() -> None:
    clock = FakeClock()
    outcome = _startup(StartupRunner(clock, ready_at=1.2, observation_delay=0.2), timeout_s=1.6)

    assert outcome.ready
    assert clock.monotonic() == pytest.approx(1.5)
    assert outcome.last_error is None


@pytest.mark.parametrize(
    "changes",
    [
        {"matched_rule": {"id": "osc_title_idle", "state": "idle", "region": "osc_title"}},
        {"matched_rule": {"id": "live_prompt_box", "state": "idle", "region": "whole_recent"}},
        {"matched_rule": {"id": "live_prompt_box", "state": "working", "region": "prompt_box_body"}},
        {"matched_rule": None},
        {"visible_idle": False},
        {"visible_idle": "true"},
        {"screen_detection_skipped": True},
        {"skip_state_update": True},
        {"fallback_reason": "default_known_agent_idle_fallback"},
        {"state": "blocked", "visible_blocker": True},
        {"agent": "pi"},
    ],
)
def test_claude_startup_rejects_evidence_that_does_not_confirm_its_input_box(changes: dict[str, object]) -> None:
    clock = FakeClock()
    outcome = _startup(StartupRunner(clock, explanation_changes=changes), timeout_s=1)

    assert not outcome.ready
    assert clock.monotonic() == 1


def test_claude_startup_does_not_accept_failed_explanation_as_readiness() -> None:
    clock = FakeClock()
    outcome = _startup(StartupRunner(clock, explanation_error=True), timeout_s=1)

    assert not outcome.ready
    assert outcome.last_error is not None
    assert outcome.last_error.code == "agent_explain_unavailable"


def test_claude_startup_rechecks_identity_around_the_prompt_box_observation() -> None:
    clock = FakeClock()
    runner = StartupRunner(clock, changing_identity=True)
    outcome = _startup(runner, timeout_s=1)

    assert not outcome.ready
    assert outcome.last_error is not None
    assert "identity" in outcome.last_error.message
    assert outcome.agent is not None
    assert outcome.agent.model_extra is not None
    assert outcome.agent.model_extra["agent_session"] == f"session-{runner.get_calls - 1}"


@pytest.mark.parametrize("status", [AgentStatus.IDLE, AgentStatus.DONE, AgentStatus.BLOCKED, AgentStatus.WORKING])
@pytest.mark.parametrize("timeout_s", [1, 120])
def test_claude_startup_records_the_identity_checked_observation_before_the_deadline(
    status: AgentStatus, timeout_s: int
) -> None:
    clock = FakeClock()
    state_changes_at = 119.5 if timeout_s == 120 else 0.7
    ready_at = 119.2 if timeout_s == 120 else 0.5
    notifications: list[tuple[str, AgentStatus | None]] = []

    class ChangingStatusRunner(StartupRunner):
        last_agent: AgentInfo | None = None

        def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
            result = super().__call__(argv, timeout_s=timeout_s)
            if tuple(argv[1:3]) != ("agent", "get"):
                return result
            agent: dict[str, object] = json.loads(result.stdout)["result"]["agent"]
            agent["agent_session"] = {"agent": "claude", "kind": "id", "value": "日本語 session = 1"}
            agent["revision"] = self.get_calls
            if clock.monotonic() >= state_changes_at:
                agent["agent_status"] = status
            self.last_agent = AgentInfo.model_validate(agent)
            return result.model_copy(update={"stdout": json.dumps({"result": {"type": "agent_info", "agent": agent}})})

    runner = ChangingStatusRunner(clock, ready_at=ready_at, observation_delay=0.3)
    (outcome,) = launch_and_wait(
        CliHerdrClient(workspace_id="w1", runner=runner),
        clock,
        (StartupRequest("w1:p1", "ccdo"),),
        timeout_s=timeout_s,
        on_status=lambda pane_id, observed: notifications.append((pane_id, observed)),
    )

    assert outcome.last_status is status
    assert outcome.agent == runner.last_agent
    assert notifications[-1] == ("w1:p1", status)
    assert outcome.last_error is None
    assert outcome.launch_error is None
    expected_ready = status in {AgentStatus.IDLE, AgentStatus.DONE}
    assert outcome.ready is expected_ready
    rechecked_at = 119.7 if timeout_s == 120 else 0.9
    assert clock.monotonic() == pytest.approx(rechecked_at if expected_ready else timeout_s)
    assert not any(argv[1:3] == ("agent", "prompt") for argv, _, _ in runner.calls)


def test_readiness_at_the_startup_deadline_is_not_accepted() -> None:
    clock = FakeClock()
    outcome = _startup(StartupRunner(clock, ready_at=1), timeout_s=1)

    assert not outcome.ready
    assert clock.monotonic() == 1


@pytest.mark.parametrize("observation_delay", [0.6, 1.0])
def test_startup_observations_use_only_the_remaining_deadline_budget(observation_delay: float) -> None:
    clock = FakeClock()
    runner = StartupRunner(clock, observation_delay=observation_delay)
    outcome = _startup(runner, timeout_s=1)

    assert not outcome.ready
    assert clock.monotonic() == 1
    assert outcome.last_error is not None
    assert outcome.last_error.code == HerdrErrorCode.TIMEOUT
    observations = [(started, limit) for argv, started, limit in runner.calls if argv[1] == "agent"]
    assert observations
    assert all(limit is not None and 0 < limit <= 1 - started for started, limit in observations)


@pytest.mark.parametrize("status", [AgentStatus.BLOCKED, AgentStatus.WORKING])
@pytest.mark.parametrize(
    ("pane_count", "run_delay", "get_delay", "timeout_s"),
    [
        pytest.param(2, 0.003, 0.004, 120.0, id="two-panes"),
        pytest.param(1, 0.0, 0.2, 0.8, id="one-pane"),
    ],
)
def test_deadline_timeout_without_a_new_agent_preserves_the_last_observation(
    status: AgentStatus, pane_count: int, run_delay: float, get_delay: float, timeout_s: float
) -> None:
    clock = FakeClock()
    kind = "pi" if status is AgentStatus.BLOCKED else "claude"
    last_agents: dict[str, AgentInfo] = {}
    successful_observations: list[tuple[str, AgentStatus | None]] = []
    timed_out_panes: list[str] = []
    notifications: list[tuple[str, AgentStatus | None]] = []

    def runner(argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
        if tuple(argv[1:3]) == ("pane", "run"):
            clock.advance(run_delay)
            return CommandResult(argv=tuple(argv), exit_code=0, stdout="", stderr="")
        assert tuple(argv[1:3]) == ("agent", "get")
        assert timeout_s is not None
        pane_id = argv[3]
        clock.advance(min(get_delay, timeout_s))
        if get_delay >= timeout_s:
            timed_out_panes.append(pane_id)
            raise subprocess.TimeoutExpired(argv, timeout_s)
        agent = AgentInfo.model_validate(
            {
                "agent": kind,
                "agent_status": status,
                "pane_id": pane_id,
                "tab_id": "w1:t1",
                "workspace_id": "w1",
                "agent_session": f"session-{len(successful_observations)}",
            }
        )
        last_agents[pane_id] = agent
        successful_observations.append((pane_id, status))
        stdout = json.dumps({"result": {"type": "agent_info", "agent": agent.model_dump(mode="json")}})
        return CommandResult(argv=tuple(argv), exit_code=0, stdout=stdout, stderr="")

    pane_ids = tuple(f"w1:p{number}" for number in range(1, pane_count + 1))
    outcomes = launch_and_wait(
        CliHerdrClient(workspace_id="w1", runner=runner),
        clock,
        tuple(StartupRequest(pane_id, "review") for pane_id in pane_ids),
        timeout_s=timeout_s,
        on_status=lambda pane_id, observed: notifications.append((pane_id, observed)),
    )

    assert timed_out_panes == [pane_ids[-1]]
    assert clock.monotonic() == pytest.approx(run_delay * pane_count + timeout_s)
    assert notifications == successful_observations
    for outcome in outcomes:
        assert not outcome.ready
        assert outcome.agent == last_agents[outcome.pane_id]
        assert outcome.last_status is status
        assert outcome.last_error is None
        assert outcome.launch_error is None


@pytest.mark.parametrize("kind", ["pi", "cursor", "devin"])
def test_non_claude_startup_keeps_its_existing_idle_readiness(kind: str) -> None:
    clock = FakeClock()
    runner = StartupRunner(clock, kind=kind, ready_at=None)
    outcome = _startup(runner)

    assert outcome.ready
    assert clock.monotonic() == 0
    assert not any(argv[2] == "explain" for argv, _, _ in runner.calls)
