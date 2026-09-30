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
            try:
                agent = herdr.get_agent(pane_id)
            except HerdrError as error:
                errors[pane_id] = error
                statuses[pane_id] = None
                observed = None
            else:
                agents[pane_id] = agent
                errors[pane_id] = None
                statuses[pane_id] = agent.agent_status
                observed = agent.agent_status
            if on_status is not None:
                on_status(pane_id, observed)
            if observed in INPUT_READY_STATUSES:
                ready.add(pane_id)
                pending.pop(pane_id)
            elif clock.monotonic() - started[pane_id] >= timeout_s:
                pending.pop(pane_id)
        if pending:
            clock.sleep(min(STARTUP_POLL_INTERVAL_SECONDS, timeout_s))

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
