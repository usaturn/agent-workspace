"""Shared Herdr agent startup and readiness polling for review and loop phases."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from tools.herdr_pr_review.herdr import (
    INPUT_READY_STATUSES,
    AgentInfo,
    AgentStatus,
    HerdrClient,
    HerdrError,
    HerdrErrorCode,
)
from tools.herdr_pr_review.models import Clock

STARTUP_POLL_INTERVAL_SECONDS = 0.5


@dataclass(frozen=True)
class StartupRequest:
    pane_id: str
    command: str


@dataclass(frozen=True)
class StartupOutcome:
    pane_id: str
    started_at: float | None
    agent: AgentInfo | None
    last_status: AgentStatus | None
    last_error: HerdrError | None
    launch_error: HerdrError | None = None
    ready: bool = False


def _remaining(clock: Clock, deadline: float) -> float:
    remaining = deadline - clock.monotonic()
    if remaining <= 0:
        raise HerdrError(HerdrErrorCode.TIMEOUT, "startup observation deadline expired")
    return remaining


def _agent_identity(agent: AgentInfo) -> tuple[object, ...]:
    extra = agent.model_extra or {}
    return (
        agent.agent,
        agent.pane_id,
        agent.tab_id,
        agent.workspace_id,
        agent.name,
        extra.get("terminal_id"),
        extra.get("agent_session"),
    )


def _confirm_input_ready(
    herdr: HerdrClient, clock: Clock, agent: AgentInfo, *, deadline: float
) -> tuple[bool, AgentInfo]:
    if agent.agent_status not in INPUT_READY_STATUSES:
        return False, agent
    if agent.agent != "claude":
        return True, agent
    explanation = herdr.explain_agent(agent.pane_id, timeout_s=_remaining(clock, deadline))
    rule = explanation.matched_rule
    if not (
        explanation.agent == "claude"
        and explanation.state is AgentStatus.IDLE
        and explanation.visible_idle
        and not explanation.screen_detection_skipped
        and not explanation.skip_state_update
        and explanation.fallback_reason is None
        and rule is not None
        and rule.id == "live_prompt_box"
        and rule.state is AgentStatus.IDLE
        and rule.region == "prompt_box_body"
    ):
        raise HerdrError(
            "agent_not_ready",
            f"Claude input box not confirmed: state={explanation.state}, "
            f"rule={None if rule is None else rule.id}, fallback={explanation.fallback_reason}, "
            f"visible_idle={explanation.visible_idle}, skipped={explanation.screen_detection_skipped}, "
            f"skip_state_update={explanation.skip_state_update}",
        )
    try:
        current = herdr.get_agent(agent.pane_id, timeout_s=_remaining(clock, deadline))
    except HerdrError as error:
        if error.code == HerdrErrorCode.TIMEOUT and clock.monotonic() >= deadline:
            raise HerdrError(
                "agent_not_ready",
                "Claude input box confirmed, but agent identity recheck did not finish before the startup deadline",
                argv=error.argv,
                exit_code=error.exit_code,
            ) from error
        raise
    if _agent_identity(current) != _agent_identity(agent):
        raise HerdrError("agent_not_ready", "agent identity changed during Claude input box observation")
    return current.agent_status in INPUT_READY_STATUSES, current


def launch_and_wait(
    herdr: HerdrClient,
    clock: Clock,
    requests: Sequence[StartupRequest],
    *,
    timeout_s: float,
    on_status: Callable[[str, AgentStatus | None], None] | None = None,
) -> tuple[StartupOutcome, ...]:
    """Launch every pane first, then poll each until it accepts input or times out."""
    started: dict[str, float] = {}
    launch_errors: dict[str, HerdrError] = {}
    pending: dict[str, StartupRequest] = {}
    for request in requests:
        try:
            herdr.run_in_pane(request.pane_id, request.command)
        except HerdrError as error:
            launch_errors[request.pane_id] = error
        else:
            started[request.pane_id] = clock.monotonic()
            pending[request.pane_id] = request

    agents: dict[str, AgentInfo] = {}
    statuses: dict[str, AgentStatus | None] = {}
    errors: dict[str, HerdrError | None] = {}
    ready: set[str] = set()
    while pending:
        for pane_id in tuple(pending):
            deadline = started[pane_id] + timeout_s
            if clock.monotonic() >= deadline:
                pending.pop(pane_id)
                continue
            observed = None
            input_ready = False
            try:
                agent = herdr.get_agent(pane_id, timeout_s=_remaining(clock, deadline))
                agents[pane_id] = agent
                observed = agent.agent_status
                if agent.pane_id != pane_id:
                    raise HerdrError(HerdrErrorCode.INVALID_RESPONSE, "startup agent pane identity does not match")
                input_ready, current = _confirm_input_ready(herdr, clock, agent, deadline=deadline)
                agents[pane_id] = current
                observed = current.agent_status
            except HerdrError as error:
                if (
                    error.code == HerdrErrorCode.TIMEOUT
                    and clock.monotonic() >= deadline
                    and observed is None
                    and pane_id in statuses
                ):
                    pending.pop(pane_id)
                    continue
                # A deadline-limited query must not erase the preceding readiness evidence.
                if not (
                    error.code == HerdrErrorCode.TIMEOUT
                    and clock.monotonic() >= deadline
                    and errors.get(pane_id) is not None
                ):
                    errors[pane_id] = error
            else:
                errors[pane_id] = None
            statuses[pane_id] = observed
            if on_status is not None:
                on_status(pane_id, observed)
            if clock.monotonic() >= deadline:
                pending.pop(pane_id)
            elif input_ready:
                ready.add(pane_id)
                pending.pop(pane_id)
        if pending:
            remaining = min(started[pane_id] + timeout_s - clock.monotonic() for pane_id in pending)
            clock.sleep(min(STARTUP_POLL_INTERVAL_SECONDS, max(0.0, remaining)))

    return tuple(
        StartupOutcome(
            pane_id=request.pane_id,
            started_at=started.get(request.pane_id),
            agent=agents.get(request.pane_id),
            last_status=statuses.get(request.pane_id),
            last_error=errors.get(request.pane_id),
            launch_error=launch_errors.get(request.pane_id),
            ready=request.pane_id in ready,
        )
        for request in requests
    )
