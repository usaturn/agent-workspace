"""Fail-closed review/plan/implement/publish state machine."""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, TypeVar

from tools.herdr_pr_review.loop_finalize import FinalizationGitHubPort, finalization_succeeded, finalize_loop
from tools.herdr_pr_review.loop_finalize_models import FinalizationFixRecord, FinalizationRequest, FinalizationResult
from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.loop_models import (
    Disposition,
    DispositionCount,
    EffectiveLoopSettings,
    ExecutionStatus,
    FindingClassification,
    ImplementationResult,
    LoopContext,
    LoopError,
    LoopEvent,
    LoopEventKind,
    LoopPhase,
    LoopPlan,
    LoopRoundSummary,
    LoopStatus,
    LoopSummary,
    PlanStatus,
    ReviewManifest,
    ReviewStatus,
    VerificationCommandResult,
    VerificationResult,
    one_line_detail,
)
from tools.herdr_pr_review.models import Clock, PullRequestTarget, SystemClock

if TYPE_CHECKING:
    from tools.herdr_pr_review.loop_store import FinalizationRecoveryEvidence


class LoopPhaseDriver(Protocol):
    """Injectable review, planning, implementation, and phase cleanup operations."""

    def review(self, context: LoopContext) -> ReviewManifest:
        """Run this round's reviews and return their saved, typed manifest."""
        ...

    def plan(self, context: LoopContext, manifest: ReviewManifest, settings: EffectiveLoopSettings) -> LoopPlan:
        """Classify every input finding and save a complete canonical plan."""
        ...

    def implement(self, context: LoopContext, plan: LoopPlan, worktree: Path) -> ImplementationResult:
        """Apply only adopted Fix findings in the supplied isolated worktree."""
        ...

    def close_phase(self, context: LoopContext, phase: LoopPhase) -> None:
        """Close only resources created for this loop phase."""
        ...


class GitPrPort(Protocol):
    """Git/PR operations used by the state machine; production adapter is argv-only."""

    def snapshot(self, target: PullRequestTarget) -> PullRequestSnapshot: ...

    @staticmethod
    def assert_snapshot_unchanged(expected: PullRequestSnapshot, actual: PullRequestSnapshot) -> None: ...

    def create_worktree(
        self, snapshot: PullRequestSnapshot, *, on_allocated: Callable[[Path], None] | None = None
    ) -> Path: ...

    def changed_files(self, worktree: Path, *, base_sha: str) -> tuple[str, ...]: ...

    def fingerprint(self, worktree: Path, *, base_sha: str) -> str: ...

    def verify(
        self,
        worktree: Path,
        *,
        context: LoopContext,
        commands: tuple[tuple[str, ...], ...],
    ) -> VerificationResult: ...

    def commit(
        self,
        worktree: Path,
        *,
        base_sha: str,
        changed_files: tuple[str, ...],
        message: str,
        verified_fingerprint: str,
    ) -> str: ...

    def push(self, snapshot: PullRequestSnapshot, *, commit_sha: str) -> None: ...

    def comment(self, target: PullRequestTarget, *, body: str) -> None: ...

    def remove_worktree(self, worktree: Path) -> None: ...

    def finalization_commands(self, snapshot: PullRequestSnapshot) -> tuple[tuple[str, ...], ...]: ...

    def assert_verification_head(self, worktree: Path, snapshot: PullRequestSnapshot) -> None: ...


class LoopStorePort(Protocol):
    """Durable run/PR lock interface consumed by the state machine."""

    main_root: Path

    def acquire(self, target: PullRequestTarget) -> AbstractContextManager[object]: ...

    def begin_run(self, run_id: str, target: PullRequestTarget) -> None: ...

    def append_event(self, run_id: str, event: LoopEvent) -> None: ...

    def finish(self, summary: LoopSummary) -> None: ...

    def validate_manifest(self, manifest: ReviewManifest) -> None: ...

    def validate_plan(
        self,
        plan: LoopPlan,
        *,
        context: LoopContext,
        settings: EffectiveLoopSettings,
        manifest: ReviewManifest,
    ) -> LoopPlan: ...


class FinalizationRecoveryLeasePort(Protocol):
    def activate(self, run_id: str) -> None: ...
    def preserve_owner(self) -> None: ...
    def release(self) -> None: ...


class FinalizationRecoveryStorePort(LoopStorePort, Protocol):
    def load_finalization(self, run_id: str, target: PullRequestTarget) -> FinalizationRecoveryEvidence: ...
    def acquire_recovery(
        self, target: PullRequestTarget, run_id: str
    ) -> AbstractContextManager[FinalizationRecoveryLeasePort]: ...


class _LoopFailure(Exception):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


@dataclass
class _RoundState:
    number: int
    head_sha: str
    classifications: tuple[FindingClassification, ...] = ()
    verification_commands: tuple[tuple[str, ...], ...] = ()
    verification_results: tuple[VerificationCommandResult, ...] = ()
    verified_tree_fingerprint: str | None = None
    spec_path: Path | None = None
    native_fix_ids: tuple[str, ...] = ()
    hold_fix_ids: tuple[str, ...] = ()
    native_fix_result: Literal["not_run", "none", "applied", "failed"] = "not_run"
    hold_fix_result: Literal["not_run", "none", "applied", "failed"] = "not_run"
    implementation_started: bool = False
    commit_sha: str | None = None
    push_succeeded: bool = False
    head_sha_after: str | None = None
    stop_reason: str | None = None


def _new_round_records() -> list[LoopRoundSummary]:
    return []


def _new_worktrees() -> list[Path]:
    return []


def _new_fingerprints() -> set[str]:
    return set()


def _new_disposition_totals() -> Counter[Disposition]:
    return Counter()


def _new_paths() -> list[Path]:
    return []


@dataclass
class _RunState:
    run_id: str
    target: PullRequestTarget
    snapshot: PullRequestSnapshot
    context: LoopContext
    implementation_starts: int = 0
    rounds_completed: int = 0
    final_review_completed: bool = False
    stop_reason: str | None = None
    status: LoopStatus = LoopStatus.FAILED
    detail: str = ""
    event_sequence: int = 0
    round_records: list[LoopRoundSummary] = field(default_factory=_new_round_records)
    worktrees: list[Path] = field(default_factory=_new_worktrees)
    allocated_worktrees: list[Path] = field(default_factory=_new_worktrees)
    reflected_worktrees: list[Path] = field(default_factory=_new_worktrees)
    removed_worktrees: list[Path] = field(default_factory=_new_worktrees)
    spec_paths: list[Path] = field(default_factory=_new_paths)
    log_paths: list[Path] = field(default_factory=_new_paths)
    final_head_sha: str | None = None
    last_reviewed_head_sha: str | None = None
    cleanup_failed: bool = False
    tree_fingerprints: set[str] = field(default_factory=_new_fingerprints)
    disposition_totals: Counter[Disposition] = field(default_factory=_new_disposition_totals)
    current_round: _RoundState | None = None
    finalization: FinalizationResult | None = None
    finalization_request: FinalizationRequest | None = None
    previous_run_id: str | None = None


_ResultT = TypeVar("_ResultT")


def _phase_call(
    callback: Callable[[], _ResultT],
) -> _ResultT:
    """Run a phase without closing its resource before its result is validated."""
    return callback()


def _close_phase(phases: LoopPhaseDriver, context: LoopContext, phase: LoopPhase) -> None:
    phases.close_phase(context, phase)


def _validated_snapshot(git: GitPrPort, target: PullRequestTarget) -> PullRequestSnapshot:
    snapshot = git.snapshot(target)
    try:
        return PullRequestSnapshot.model_validate(snapshot.model_dump())
    except (AttributeError, TypeError, ValueError) as error:
        raise LoopError("Git adapter returned a malformed PR snapshot") from error


_PUSHED_HEAD_CONFIRM_TIMEOUT_SECONDS = 15.0
_PUSHED_HEAD_CONFIRM_INTERVAL_SECONDS = 0.5


def _confirmed_pushed_snapshot(
    git: GitPrPort,
    target: PullRequestTarget,
    *,
    previous: PullRequestSnapshot,
    clock: Clock,
) -> PullRequestSnapshot:
    """Return a PR snapshot after a push, waiting out GitHub's stale headRefOid.

    Right after a push the API may keep answering the replaced head for a short window.
    Poll while the snapshot is identical to the pre-push one; return on any deviation —
    convergence to the pushed commit or a real external change, both of which the caller
    validates. A still-stale read at the deadline is returned for normal rejection.
    """
    deadline = clock.monotonic() + _PUSHED_HEAD_CONFIRM_TIMEOUT_SECONDS
    snapshot = _validated_snapshot(git, target)
    while snapshot == previous and clock.monotonic() < deadline:
        clock.sleep(_PUSHED_HEAD_CONFIRM_INTERVAL_SECONDS)
        snapshot = _validated_snapshot(git, target)
    return snapshot


def _context(
    run_id: str, target: PullRequestTarget, round_number: int, head_sha: str, phase: LoopPhase
) -> LoopContext:
    return LoopContext(
        run_id=run_id,
        round_number=round_number,
        phase=phase,
        repository=target.repository,
        pr_number=target.number,
        head_sha=head_sha,
    )


def _record_event(
    state: _RunState,
    store: LoopStorePort,
    kind: LoopEventKind,
    context: LoopContext,
    **values: object,
) -> None:
    detail = values.get("detail")
    if isinstance(detail, str):
        values["detail"] = one_line_detail(detail)
    payload: dict[str, object] = {
        "sequence": state.event_sequence + 1,
        "kind": kind,
        "context": context,
        **values,
    }
    event = LoopEvent.model_validate(payload)
    store.append_event(state.run_id, event)
    state.event_sequence += 1


def _classifications(plan: LoopPlan) -> tuple[FindingClassification, ...]:
    return tuple(
        FindingClassification(
            finding_id=finding.id,
            original_disposition=finding.original_disposition,
            original_reason=finding.reason,
            final_disposition=finding.final_disposition,
            decision_reason=finding.decision_reason,
        )
        for finding in plan.findings
    )


def _fix_findings(plan: LoopPlan):  # noqa: ANN202
    return tuple(finding for finding in plan.findings if finding.final_disposition is Disposition.FIX)


def _targeted_paths(paths: tuple[str, ...], targets: tuple[str, ...]) -> bool:
    for path in paths:
        if not any(path == target or path.startswith(target.rstrip("/") + "/") for target in targets):
            return False
    return True


def _append_round(state: _RunState, round_state: _RoundState, settings: EffectiveLoopSettings) -> None:
    state.round_records.append(
        LoopRoundSummary(
            round_number=round_state.number,
            head_sha=round_state.head_sha,
            classifications=round_state.classifications,
            hold_action=settings.hold_action,
            policy_source=settings.hold_action_provenance,
            max_iterations=settings.max_iterations,
            max_iterations_source=settings.max_iterations_provenance,
            native_fix_ids=round_state.native_fix_ids,
            hold_fix_ids=round_state.hold_fix_ids,
            native_fix_result=round_state.native_fix_result,
            hold_fix_result=round_state.hold_fix_result,
            implementation_started=round_state.implementation_started,
            verification_commands=round_state.verification_commands,
            verification_results=round_state.verification_results,
            verified_tree_fingerprint=round_state.verified_tree_fingerprint,
            spec_path=round_state.spec_path,
            commit_sha=round_state.commit_sha,
            push_succeeded=round_state.push_succeeded,
            head_sha_after=round_state.head_sha_after,
            stop_reason=round_state.stop_reason,
        )
    )


def _retained_worktrees(state: _RunState) -> tuple[Path, ...]:
    """Use one ordered outstanding-resource list for checkpoints and summaries."""
    paths = (*state.allocated_worktrees, *(state.finalization.retained_worktrees if state.finalization else ()))
    return tuple(
        path
        for path in dict.fromkeys(paths)
        if path not in state.removed_worktrees and (path.exists() or path.parent.exists())
    )


def _recovery_retained_worktrees(evidence: FinalizationRecoveryEvidence) -> tuple[Path, ...]:
    """Report validated prior resources without adopting them for this run's cleanup."""
    paths: list[Path] = []
    cleaned: set[Path] = set()
    for record in (evidence.workflow_record, evidence.record):
        cleaned.update(Path(event.detail) for event in record.events if event.kind is LoopEventKind.WORKTREE_CLEANED)
        if record.summary is not None:
            paths.extend(record.summary.retained_worktrees)
        else:
            paths.extend(
                Path(event.detail) for event in record.events if event.kind is LoopEventKind.WORKTREE_ALLOCATED
            )
    paths.extend(evidence.previous.retained_worktrees)
    return tuple(
        path for path in dict.fromkeys(paths) if path not in cleaned and (path.exists() or path.parent.exists())
    )


def _summary(state: _RunState, settings: EffectiveLoopSettings) -> LoopSummary:
    counts = tuple(
        DispositionCount(disposition=disposition, count=state.disposition_totals[disposition])
        for disposition in Disposition
        if state.disposition_totals[disposition]
    )
    retained = _retained_worktrees(state)
    return LoopSummary(
        context=state.context,
        status=state.status,
        rounds_completed=state.rounds_completed,
        final_head_sha=state.final_head_sha,
        last_reviewed_head_sha=state.last_reviewed_head_sha,
        detail=state.detail,
        settings=settings,
        spec_paths=tuple(state.spec_paths),
        log_paths=tuple(state.log_paths),
        implementation_starts=state.implementation_starts,
        final_review_completed=state.final_review_completed,
        stop_reason=state.stop_reason,
        retained_worktrees=retained,
        rounds=tuple(state.round_records),
        disposition_counts=counts,
        finalization=state.finalization,
        previous_run_id=state.previous_run_id,
    )


def _verify_result(result: VerificationResult, expected: LoopContext) -> None:
    if result.context != expected:
        raise _LoopFailure("verification_context_mismatch", "verification result does not match this round and head")
    if result.status is not ExecutionStatus.COMPLETED:
        raise _LoopFailure("verification_failed", result.detail or "related verification failed")


def _cleanup_worktrees(
    state: _RunState,
    store: LoopStorePort,
    git: GitPrPort,
    worktrees: list[Path],
) -> bool:
    """Remove each owned worktree independently; failures are recorded, not fatal."""
    failed = False
    for worktree in worktrees:
        try:
            git.remove_worktree(worktree)
        except Exception as error:
            failed = True
            try:
                _record_event(
                    state,
                    store,
                    LoopEventKind.WORKTREE_CLEANUP_FAILED,
                    state.context,
                    detail=f"{worktree}: {error or type(error).__name__}",
                )
            except Exception as persistence_error:
                raise LoopError(
                    "worktree cleanup failed and its failure event could not be persisted"
                ) from persistence_error
            continue
        state.removed_worktrees.append(worktree)
        _record_event(
            state,
            store,
            LoopEventKind.WORKTREE_CLEANED,
            state.context,
            detail=str(worktree),
        )
    return failed


def _run_finalization(
    state: _RunState,
    store: LoopStorePort,
    git: GitPrPort,
    github: FinalizationGitHubPort,
    request: FinalizationRequest,
    previous: FinalizationResult | None = None,
) -> None:
    started = state.finalization_request is not None

    def checkpoint(request: FinalizationRequest, result: FinalizationResult) -> None:
        nonlocal started
        state.finalization = result
        state.finalization = result.model_copy(update={"retained_worktrees": _retained_worktrees(state)})
        state.finalization_request = request
        _record_event(
            state,
            store,
            LoopEventKind.FINALIZATION_CHECKPOINT if started else LoopEventKind.FINALIZATION_STARTED,
            state.context,
            finalization_request=request,
            finalization=state.finalization,
            previous_run_id=state.previous_run_id,
        )
        started = True

    def allocation(path: Path) -> None:
        state.allocated_worktrees.append(path)
        state.worktrees.append(path)
        _record_event(state, store, LoopEventKind.WORKTREE_ALLOCATED, state.context, detail=str(path))

    state.finalization = finalize_loop(
        request,
        github=github,
        git=git,
        checkpoint=checkpoint,
        context=state.context,
        previous=previous,
        on_allocated=allocation,
    )
    for result in state.finalization.verification_results:
        state.log_paths.extend(path for path in (result.stdout_log, result.stderr_log) if path is not None)
    if not finalization_succeeded(state.finalization):
        state.status = LoopStatus.FAILED
        state.stop_reason = "finalization_incomplete"
        state.detail = state.finalization.detail or "merge or linked-Issue finalization remains incomplete"


def _finalization_cleanup_checkpoint(state: _RunState, store: LoopStorePort) -> None:
    if state.finalization is None or state.finalization_request is None:
        return
    retained = _retained_worktrees(state)
    if retained == state.finalization.retained_worktrees:
        return
    state.finalization = state.finalization.model_copy(update={"retained_worktrees": retained})
    _record_event(
        state,
        store,
        LoopEventKind.FINALIZATION_CHECKPOINT,
        state.context,
        finalization_request=state.finalization_request,
        finalization=state.finalization,
        previous_run_id=state.previous_run_id,
    )


def run_loop(
    *,
    target: PullRequestTarget,
    settings: EffectiveLoopSettings,
    phases: LoopPhaseDriver,
    git: GitPrPort,
    store: LoopStorePort,
    github: FinalizationGitHubPort,
    clock: Clock | None = None,
) -> LoopSummary:
    """Run review → plan → policy → implementation → verify → commit/push → final review.

    Iteration limits count implementation starts. A pushed implementation is always followed
    by another review and plan before the limit is applied. Operational failures return and
    durably record a FAILED summary; they never trigger a retry or force push.
    """
    try:
        target = PullRequestTarget.model_validate(target.model_dump())
        settings = EffectiveLoopSettings.model_validate(settings.model_dump())
    except (AttributeError, TypeError, ValueError) as error:
        raise LoopError("loop target or settings are malformed") from error
    clock = clock or SystemClock()
    run_id = uuid.uuid4().hex
    with store.acquire(target) as lease:
        try:
            initial_snapshot = _validated_snapshot(git, target)
            if initial_snapshot.target != target or initial_snapshot.state != "OPEN":
                raise LoopError("pull request is not the requested open target")
            initial_context = _context(run_id, target, 0, initial_snapshot.head_sha, LoopPhase.REVIEW)
            state = _RunState(
                run_id=run_id,
                target=target,
                snapshot=initial_snapshot,
                context=initial_context,
                final_head_sha=initial_snapshot.head_sha,
            )
            store.begin_run(run_id, target)
        except BaseException:
            # No ledger, worker, or owned resource exists yet, so a preserved owner would only block reruns.
            release = getattr(lease, "release", None)
            if release is not None:
                release()
            raise
        _record_event(
            state,
            store,
            LoopEventKind.RUN_STARTED,
            initial_context,
            hold_action=settings.hold_action,
            policy_source=settings.hold_action_provenance,
            effective_settings=settings,
            detail=(
                f"max_iterations={settings.max_iterations} ({settings.max_iterations_provenance.value}); "
                f"hold_action={settings.hold_action} ({settings.hold_action_provenance.value})"
            ),
        )

        try:
            while True:
                round_number = state.rounds_completed
                review_context = _context(run_id, target, round_number, state.snapshot.head_sha, LoopPhase.REVIEW)
                state.context = review_context
                round_state = _RoundState(number=round_number, head_sha=state.snapshot.head_sha)
                state.current_round = round_state

                manifest = _phase_call(partial(phases.review, review_context))
                try:
                    manifest = ReviewManifest.model_validate(manifest.model_dump())
                except (AttributeError, TypeError, ValueError) as error:
                    raise _LoopFailure("malformed_review", "review phase returned an invalid manifest") from error
                if manifest.context != review_context:
                    raise _LoopFailure("malformed_review", "review manifest belongs to a different round/head")
                if manifest.status is not ReviewStatus.COMPLETED:
                    raise _LoopFailure("review_failed", manifest.failure_detail or "review phase failed")
                store.validate_manifest(manifest)
                state.last_reviewed_head_sha = state.snapshot.head_sha
                _record_event(
                    state,
                    store,
                    LoopEventKind.REVIEW_COMPLETED,
                    review_context,
                    detail=f"saved_reviews={len(manifest.reviews)} findings={len(manifest.findings)}",
                    review_manifest=manifest,
                )
                _close_phase(phases, review_context, LoopPhase.REVIEW)

                plan_context = _context(run_id, target, round_number, state.snapshot.head_sha, LoopPhase.PLAN)
                plan = _phase_call(partial(phases.plan, plan_context, manifest, settings))
                try:
                    plan = LoopPlan.model_validate(plan.model_dump())
                    plan = store.validate_plan(
                        plan,
                        context=plan_context,
                        settings=settings,
                        manifest=manifest,
                    )
                    plan = LoopPlan.model_validate(plan.model_dump())
                except Exception as error:
                    raise _LoopFailure("malformed_plan", "plan or its artifacts failed validation") from error
                if plan.status is not PlanStatus.COMPLETED:
                    raise _LoopFailure("malformed_plan", "plan is not completed")
                full_spec_path = (store.main_root / plan.spec_path).resolve(strict=False)
                state.spec_paths.append(full_spec_path)
                round_state.spec_path = full_spec_path
                state.final_review_completed = True
                round_state.classifications = _classifications(plan)
                state.disposition_totals.update(item.final_disposition for item in round_state.classifications)
                state.rounds_completed += 1
                _record_event(
                    state,
                    store,
                    LoopEventKind.PLAN_COMPLETED,
                    plan_context,
                    detail=f"findings={len(plan.findings)} cleanup={plan.cleanup_status.value}",
                    classifications=round_state.classifications,
                    hold_action=settings.hold_action,
                    policy_source=settings.hold_action_provenance,
                    spec_path=full_spec_path,
                    validated_plan=plan,
                )
                _close_phase(phases, plan_context, LoopPhase.PLAN)

                fixes = _fix_findings(plan)
                round_state.native_fix_ids = tuple(
                    finding.id for finding in fixes if finding.original_disposition is Disposition.FIX
                )
                round_state.hold_fix_ids = tuple(
                    finding.id for finding in fixes if finding.original_disposition is Disposition.HOLD
                )
                if not fixes:
                    state.status = LoopStatus.COMPLETED
                    state.stop_reason = "no_actionable_fixes"
                    round_state.stop_reason = state.stop_reason
                    _append_round(state, round_state, settings)
                    break

                if state.implementation_starts >= settings.max_iterations:
                    state.status = LoopStatus.STOPPED
                    state.stop_reason = "max_iterations"
                    state.detail = f"implementation start limit reached ({settings.max_iterations}) after final review"
                    round_state.stop_reason = state.stop_reason
                    _record_event(
                        state,
                        store,
                        LoopEventKind.STOPPED,
                        plan_context,
                        detail=state.detail,
                        classifications=round_state.classifications,
                        hold_action=settings.hold_action,
                        policy_source=settings.hold_action_provenance,
                    )
                    _append_round(state, round_state, settings)
                    break

                before_implement = _validated_snapshot(git, target)
                try:
                    git.assert_snapshot_unchanged(state.snapshot, before_implement)
                except Exception as error:
                    raise _LoopFailure("stale_head", "PR head changed before implementation") from error

                implementation_context = _context(
                    run_id, target, round_number, state.snapshot.head_sha, LoopPhase.IMPLEMENT
                )

                def record_allocation(path: Path, allocation_context: LoopContext = implementation_context) -> None:
                    state.allocated_worktrees.append(path)
                    _record_event(
                        state,
                        store,
                        LoopEventKind.WORKTREE_ALLOCATED,
                        allocation_context,
                        detail=str(path),
                    )

                worktree = git.create_worktree(state.snapshot, on_allocated=record_allocation)
                state.worktrees.append(worktree)
                if worktree not in state.allocated_worktrees:
                    record_allocation(worktree)
                # The reviewed tree is a previous state too; returning to it is a revert, not progress.
                state.tree_fingerprints.add(git.fingerprint(worktree, base_sha=state.snapshot.head_sha))
                state.implementation_starts += 1
                round_state.implementation_started = True
                _record_event(
                    state,
                    store,
                    LoopEventKind.IMPLEMENTATION_STARTED,
                    implementation_context,
                    detail=f"start={state.implementation_starts} findings={len(fixes)}",
                    classifications=round_state.classifications,
                    hold_action=settings.hold_action,
                    policy_source=settings.hold_action_provenance,
                )
                implementation = _phase_call(partial(phases.implement, implementation_context, plan, worktree))
                try:
                    implementation = ImplementationResult.model_validate(implementation.model_dump())
                except (AttributeError, TypeError, ValueError) as error:
                    raise _LoopFailure(
                        "malformed_implementation", "implementation result failed schema validation"
                    ) from error
                if implementation.status is not ExecutionStatus.COMPLETED:
                    raise _LoopFailure("implementation_failed", implementation.detail or "implementation phase failed")
                expected_ids = tuple(finding.id for finding in fixes)
                if (
                    implementation.context != implementation_context
                    or implementation.start_context != implementation_context
                    or implementation.status is not ExecutionStatus.COMPLETED
                    or implementation.worktree.resolve() != worktree.resolve()
                    or implementation.adopted_finding_ids != expected_ids
                ):
                    raise _LoopFailure(
                        "implementation_result_mismatch",
                        "implementation result does not match the adopted findings, worktree, or starting head",
                    )
                actual_paths = git.changed_files(worktree, base_sha=state.snapshot.head_sha)
                reported_paths = implementation.changed_files
                if not actual_paths:
                    raise _LoopFailure(
                        "no_diff",
                        "implementation reported no actual source changes in the owned worktree; "
                        "check that no other checkout was edited",
                    )
                # ImplementationResult validation above already rejected unsafe and duplicate paths.
                if tuple(sorted(reported_paths)) != actual_paths:
                    raise _LoopFailure(
                        "changed_files_mismatch", "implementation changed_files differs from the actual diff"
                    )
                planned_targets = tuple(target for finding in fixes for target in finding.change_targets)
                if not _targeted_paths(actual_paths, planned_targets):
                    raise _LoopFailure("change_outside_plan", "implementation changed paths outside planned targets")
                before_verify = git.fingerprint(worktree, base_sha=state.snapshot.head_sha)
                if before_verify in state.tree_fingerprints:
                    raise _LoopFailure("cyclic_tree", "implementation returned to a previously verified source tree")
                state.tree_fingerprints.add(before_verify)
                round_state.verified_tree_fingerprint = before_verify
                _close_phase(phases, implementation_context, LoopPhase.IMPLEMENT)
                _record_event(
                    state,
                    store,
                    LoopEventKind.IMPLEMENTATION_COMPLETED,
                    implementation_context,
                    detail=f"changed_files={len(actual_paths)} adopted={len(expected_ids)}",
                    classifications=round_state.classifications,
                    verified_tree_fingerprint=before_verify,
                )

                commands = tuple(command for finding in fixes for command in finding.verification_argv)
                round_state.verification_commands = commands
                verification_context = _context(
                    run_id, target, round_number, state.snapshot.head_sha, LoopPhase.VERIFY
                )
                verification = git.verify(worktree, context=verification_context, commands=commands)
                try:
                    verification = VerificationResult.model_validate(verification.model_dump())
                except (TypeError, ValueError) as error:
                    raise _LoopFailure(
                        "malformed_verification", "verification result failed schema validation"
                    ) from error
                round_state.verification_results = verification.command_results
                round_state.verified_tree_fingerprint = verification.tree_fingerprint
                state.log_paths.extend(
                    path
                    for result in verification.command_results
                    for path in (result.stdout_log, result.stderr_log)
                    if path is not None
                )
                if verification.status is not ExecutionStatus.COMPLETED:
                    _record_event(
                        state,
                        store,
                        LoopEventKind.VERIFICATION_FAILED,
                        verification_context,
                        detail=verification.detail,
                        verification_commands=commands,
                        verification_results=verification.command_results,
                        verified_tree_fingerprint=verification.tree_fingerprint,
                    )
                _verify_result(verification, verification_context)
                if verification.tree_fingerprint is not None and verification.tree_fingerprint != before_verify:
                    raise _LoopFailure("verified_tree_mismatch", "test result is bound to a different source tree")
                after_verify = git.fingerprint(worktree, base_sha=state.snapshot.head_sha)
                if after_verify != before_verify:
                    raise _LoopFailure(
                        "source_tree_changed_after_verification",
                        "source files changed after related verification completed",
                    )
                round_state.verified_tree_fingerprint = before_verify
                _record_event(
                    state,
                    store,
                    LoopEventKind.VERIFICATION_COMPLETED,
                    verification_context,
                    detail=verification.detail,
                    verification_commands=commands,
                    verification_results=verification.command_results,
                    verified_tree_fingerprint=before_verify,
                )

                before_commit = _validated_snapshot(git, target)
                try:
                    git.assert_snapshot_unchanged(state.snapshot, before_commit)
                except Exception as error:
                    raise _LoopFailure("stale_head", "PR head changed after verification and before commit") from error
                immediately_before_commit = git.fingerprint(worktree, base_sha=state.snapshot.head_sha)
                if immediately_before_commit != before_verify:
                    raise _LoopFailure(
                        "source_tree_changed_before_commit",
                        "source files changed immediately before commit",
                    )
                commit_sha = git.commit(
                    worktree,
                    base_sha=state.snapshot.head_sha,
                    changed_files=actual_paths,
                    message="fix: address PR review findings",
                    verified_fingerprint=before_verify,
                )
                committed_fingerprint = git.fingerprint(worktree, base_sha=state.snapshot.head_sha)
                if committed_fingerprint != before_verify:
                    raise _LoopFailure(
                        "committed_tree_mismatch",
                        "committed source tree differs from the verified source tree",
                    )
                if len(commit_sha) not in {40, 64} or any(char not in "0123456789abcdef" for char in commit_sha):
                    raise _LoopFailure("invalid_commit", "Git adapter returned an invalid commit SHA")
                if commit_sha == state.snapshot.head_sha:
                    raise _LoopFailure("invalid_commit", "commit did not advance the fixed PR head")
                round_state.commit_sha = commit_sha
                _record_event(
                    state,
                    store,
                    LoopEventKind.COMMIT_CREATED,
                    implementation_context,
                    commit_sha=commit_sha,
                    detail=f"changed_files={len(actual_paths)}",
                )

                before_push = _validated_snapshot(git, target)
                try:
                    git.assert_snapshot_unchanged(state.snapshot, before_push)
                except Exception as error:
                    raise _LoopFailure("stale_head", "PR head changed before push") from error
                try:
                    git.push(state.snapshot, commit_sha=commit_sha)
                except Exception as error:
                    _record_event(
                        state,
                        store,
                        LoopEventKind.PUSH_FAILED,
                        implementation_context,
                        commit_sha=commit_sha,
                        push_succeeded=False,
                        detail=str(error) or type(error).__name__,
                    )
                    raise _LoopFailure("push_failed", "push was rejected; it will not be retried") from error
                round_state.push_succeeded = True
                _record_event(
                    state,
                    store,
                    LoopEventKind.PUSH_COMPLETED,
                    implementation_context,
                    commit_sha=commit_sha,
                    push_succeeded=True,
                    detail="push returned successfully",
                )

                state.final_review_completed = False
                pushed_snapshot = _confirmed_pushed_snapshot(git, target, previous=state.snapshot, clock=clock)
                state.final_head_sha = pushed_snapshot.head_sha
                round_state.head_sha_after = pushed_snapshot.head_sha
                if (
                    pushed_snapshot.target != target
                    or pushed_snapshot.state != "OPEN"
                    or pushed_snapshot.head_repository != state.snapshot.head_repository
                    or pushed_snapshot.head_branch != state.snapshot.head_branch
                    or state.snapshot.base_branch is None
                    or pushed_snapshot.base_branch != state.snapshot.base_branch
                    or pushed_snapshot.head_sha != commit_sha
                ):
                    _record_event(
                        state,
                        store,
                        LoopEventKind.HEAD_CONFIRMATION_FAILED,
                        implementation_context,
                        commit_sha=commit_sha,
                        detail="PR head does not match the pushed commit",
                    )
                    raise _LoopFailure("pushed_head_mismatch", "PR head does not match the pushed commit")
                state.snapshot = pushed_snapshot
                _record_event(
                    state,
                    store,
                    LoopEventKind.HEAD_CONFIRMED,
                    _context(run_id, target, round_number, pushed_snapshot.head_sha, LoopPhase.REVIEW),
                    commit_sha=commit_sha,
                    detail="GitHub PR head matches pushed commit",
                )
                round_state.native_fix_result = "applied" if round_state.native_fix_ids else "none"
                round_state.hold_fix_result = "applied" if round_state.hold_fix_ids else "none"
                comment_body = (
                    f"PR review fix loop: round {round_number}; commit `{commit_sha}`.\n\n"
                    f"- nativeFix: {', '.join(round_state.native_fix_ids) or 'none'} "
                    f"({round_state.native_fix_result})\n"
                    f"- holdFix: {', '.join(round_state.hold_fix_ids) or 'none'} "
                    f"({round_state.hold_fix_result})\n\n"
                    "A follow-up review will verify the result."
                )
                try:
                    git.comment(target, body=comment_body)
                except Exception as error:
                    _record_event(
                        state,
                        store,
                        LoopEventKind.COMMENT_FAILED,
                        _context(run_id, target, round_number, pushed_snapshot.head_sha, LoopPhase.REVIEW),
                        commit_sha=commit_sha,
                        push_succeeded=True,
                        detail=str(error) or type(error).__name__,
                    )
                    raise _LoopFailure(
                        "comment_failed",
                        "push succeeded but PR progress comment failed; the push will not be repeated",
                    ) from error
                _record_event(
                    state,
                    store,
                    LoopEventKind.COMMENT_UPDATED,
                    _context(run_id, target, round_number, pushed_snapshot.head_sha, LoopPhase.REVIEW),
                    commit_sha=commit_sha,
                    detail="round progress comment posted",
                )
                state.reflected_worktrees.append(worktree)
                _append_round(state, round_state, settings)
                state.current_round = None
                state.context = _context(run_id, target, round_number, pushed_snapshot.head_sha, LoopPhase.REVIEW)

        except _LoopFailure as error:
            state.status = LoopStatus.FAILED
            state.stop_reason = error.reason
            state.detail = error.detail
            if state.current_round is not None:
                state.current_round.stop_reason = error.reason
                if state.current_round.implementation_started:
                    if state.current_round.native_fix_ids and state.current_round.native_fix_result == "not_run":
                        state.current_round.native_fix_result = "failed"
                    if state.current_round.hold_fix_ids and state.current_round.hold_fix_result == "not_run":
                        state.current_round.hold_fix_result = "failed"
                _append_round(state, state.current_round, settings)
                state.current_round = None
        except Exception as error:
            state.status = LoopStatus.FAILED
            state.stop_reason = "operation_failed"
            state.detail = str(error) or type(error).__name__
            if state.current_round is not None:
                state.current_round.stop_reason = state.stop_reason
                if state.current_round.implementation_started:
                    if state.current_round.native_fix_ids and state.current_round.native_fix_result == "not_run":
                        state.current_round.native_fix_result = "failed"
                    if state.current_round.hold_fix_ids and state.current_round.hold_fix_result == "not_run":
                        state.current_round.hold_fix_result = "failed"
                _append_round(state, state.current_round, settings)
                state.current_round = None

        try:
            final_snapshot = _validated_snapshot(git, target)
        except Exception as error:
            state.final_head_sha = None
            if state.status is not LoopStatus.FAILED:
                state.status = LoopStatus.FAILED
                state.stop_reason = "final_head_unknown"
                state.detail = str(error) or "terminal PR head could not be observed"
                if state.current_round is not None:
                    state.current_round.stop_reason = state.stop_reason
                    if state.round_records and state.round_records[-1].round_number == state.current_round.number:
                        state.round_records[-1] = state.round_records[-1].model_copy(
                            update={"stop_reason": state.stop_reason}
                        )
        else:
            state.final_head_sha = final_snapshot.head_sha
            if final_snapshot.target != target or final_snapshot.state != "OPEN":
                if state.status is not LoopStatus.FAILED:
                    state.status = LoopStatus.FAILED
                    state.stop_reason = "pr_not_open_at_termination"
                    state.detail = "PR was not open at termination"
            reviewed_head = state.last_reviewed_head_sha
            if reviewed_head is not None and (
                final_snapshot.head_sha != reviewed_head
                or final_snapshot.head_repository != state.snapshot.head_repository
                or final_snapshot.head_branch != state.snapshot.head_branch
                or state.snapshot.base_branch is None
                or final_snapshot.base_branch != state.snapshot.base_branch
            ):
                if state.status is not LoopStatus.FAILED:
                    state.status = LoopStatus.FAILED
                    state.stop_reason = "stale_head"
                    state.detail = "PR head changed after the last reviewed snapshot"
                if state.current_round is not None:
                    state.current_round.stop_reason = state.stop_reason
                    if state.round_records and state.round_records[-1].round_number == state.current_round.number:
                        state.round_records[-1] = state.round_records[-1].model_copy(
                            update={"stop_reason": state.current_round.stop_reason}
                        )
                try:
                    _record_event(
                        state,
                        store,
                        LoopEventKind.HEAD_CONFIRMATION_FAILED,
                        state.context,
                        detail=(f"observed terminal PR head {final_snapshot.head_sha}; last reviewed {reviewed_head}"),
                    )
                except Exception as error:
                    state.status = LoopStatus.FAILED
                    state.stop_reason = "ledger_failed"
                    state.detail = str(error) or "terminal HEAD mismatch could not be saved"

        if state.status is LoopStatus.COMPLETED:
            request = FinalizationRequest(
                target=target,
                reviewed_snapshot=state.snapshot,
                review_completed=state.final_review_completed,
                final_classifications=state.round_records[-1].classifications,
                fixes_made=any(record.push_succeeded for record in state.round_records),
                fix_history=tuple(
                    FinalizationFixRecord(
                        round_number=record.round_number,
                        commit_sha=record.commit_sha,
                        native_fix_ids=record.native_fix_ids,
                        hold_fix_ids=record.hold_fix_ids,
                    )
                    for record in state.round_records
                    if record.push_succeeded and record.commit_sha is not None
                ),
            )
            try:
                _run_finalization(state, store, git, github, request)
            except Exception as error:
                state.status = LoopStatus.FAILED
                state.stop_reason = "finalization_persistence_failed"
                state.detail = str(error) or type(error).__name__

        if state.status is LoopStatus.FAILED:
            preserve_owner = getattr(lease, "preserve_owner", None)
            if preserve_owner is not None:
                preserve_owner()
            try:
                _record_event(
                    state,
                    store,
                    LoopEventKind.FAILED,
                    state.context,
                    detail=f"{state.stop_reason}: {state.detail}",
                    push_succeeded=(
                        state.current_round.push_succeeded
                        if state.current_round is not None
                        else (state.round_records[-1].push_succeeded if state.round_records else False)
                    ),
                )
            except Exception as error:
                raise LoopError("loop failed and its terminal failure event could not be persisted") from error
        elif state.status is LoopStatus.STOPPED:
            pass
        else:
            state.detail = (
                "all review findings were resolved or skipped; merge and linked-Issue finalization completed"
            )

        if state.status is LoopStatus.FAILED:
            # Rounds whose push, reflection and status comment all succeeded are finished work; keep the rest.
            _cleanup_worktrees(state, store, git, state.reflected_worktrees)
        else:
            # The result is already durable, so a removal failure is a recorded warning, not a
            # failed run: the owner record stays behind as the recovery handle for the leftovers.
            state.cleanup_failed = _cleanup_worktrees(state, store, git, state.worktrees) or state.cleanup_failed
            if state.cleanup_failed:
                preserve_owner = getattr(lease, "preserve_owner", None)
                if preserve_owner is not None:
                    preserve_owner()
                note = "worktree cleanup failed; retained worktrees and the owner record await manual recovery"
                state.detail = f"{state.detail} {note}".strip()

        if state.status is LoopStatus.FAILED:
            preserve_owner = getattr(lease, "preserve_owner", None)
            if preserve_owner is not None:
                preserve_owner()
        try:
            _finalization_cleanup_checkpoint(state, store)
        except Exception as error:
            preserve = getattr(lease, "preserve_owner", None)
            if preserve is not None:
                preserve()
            raise LoopError("finalization cleanup checkpoint could not be saved") from error
        summary = _summary(state, settings)
        try:
            store.finish(summary)
        except Exception as error:
            preserve_owner = getattr(lease, "preserve_owner", None)
            if preserve_owner is not None:
                preserve_owner()
            raise LoopError("terminal loop summary could not be saved") from error
        return summary


def resume_finalization(
    *,
    run_id: str,
    target: PullRequestTarget,
    git: GitPrPort,
    github: FinalizationGitHubPort,
    store: FinalizationRecoveryStorePort,
) -> LoopSummary:
    """Create a new lease-bound finalization-only run; never review, implement or push.

    Prior ledgers stay immutable. Recovery cannot authorize an altered target/HEAD,
    old schema-v1 Boolean-only evidence, or a live/uncertain previous controller.
    """
    evidence = store.load_finalization(run_id, target)
    request = evidence.request
    with store.acquire_recovery(target, run_id) as lease:
        # Validate before creating a run or any external writes. MERGED is allowed only
        # with the exact prior reviewed repository/ref/SHA and verification evidence.
        try:
            remote = github.readiness(target)
            snapshot = remote.snapshot
            expected = request.reviewed_snapshot
            if (
                expected.base_branch is None
                or (
                    snapshot.target,
                    snapshot.head_repository,
                    snapshot.head_branch,
                    snapshot.head_sha,
                    snapshot.base_branch,
                )
                != (
                    target,
                    expected.head_repository,
                    expected.head_branch,
                    expected.head_sha,
                    expected.base_branch,
                )
                or snapshot.state not in {"OPEN", "MERGED"}
            ):
                raise LoopError("saved finalization does not match the current target/reviewed HEAD")
        except BaseException:
            # Bootstrap has not replaced ownership. Release only the process lock;
            # the validated prior owner remains available for a later retry.
            lease.release()
            raise
        new_id = uuid.uuid4().hex
        context = _context(
            new_id, target, evidence.record.events[-1].context.round_number, expected.head_sha, LoopPhase.REVIEW
        )
        workflow_record = evidence.workflow_record
        prior_summary = workflow_record.summary
        state = _RunState(
            run_id=new_id,
            target=target,
            snapshot=expected,
            context=context,
            status=LoopStatus.COMPLETED,
            final_head_sha=expected.head_sha,
            last_reviewed_head_sha=expected.head_sha,
            final_review_completed=True,
            stop_reason="no_actionable_fixes",
            previous_run_id=run_id,
        )
        state.allocated_worktrees.extend(_recovery_retained_worktrees(evidence))
        state.cleanup_failed = bool(state.allocated_worktrees)
        if prior_summary is not None:
            state.round_records.extend(prior_summary.rounds)
            state.rounds_completed = prior_summary.rounds_completed
            state.implementation_starts = prior_summary.implementation_starts
            state.spec_paths.extend(prior_summary.spec_paths)
            state.disposition_totals.update(
                {item.disposition: item.count for item in prior_summary.disposition_counts}
            )
        else:
            # An interruption may have saved every checkpoint but no terminal summary.
            # The store already validated lineage to the workflow ancestor. Recovery
            # ledgers have no phase events: reconstruct from that ancestor only.
            settings = evidence.settings
            for event in workflow_record.events:
                if event.kind is not LoopEventKind.PLAN_COMPLETED:
                    continue
                related = tuple(item for item in workflow_record.events if item.context.same_iteration(event.context))
                implementation = any(item.kind is LoopEventKind.IMPLEMENTATION_STARTED for item in related)
                pushed = next((item for item in related if item.kind is LoopEventKind.PUSH_COMPLETED), None)
                verification = next(
                    (item for item in related if item.kind is LoopEventKind.VERIFICATION_COMPLETED), None
                )
                native = tuple(
                    item.finding_id
                    for item in event.classifications
                    if item.final_disposition is Disposition.FIX and item.original_disposition is Disposition.FIX
                )
                hold = tuple(
                    item.finding_id
                    for item in event.classifications
                    if item.final_disposition is Disposition.FIX and item.original_disposition is Disposition.HOLD
                )
                state.round_records.append(
                    LoopRoundSummary(
                        round_number=event.context.round_number,
                        head_sha=event.context.head_sha,
                        classifications=event.classifications,
                        hold_action=settings.hold_action,
                        policy_source=settings.hold_action_provenance,
                        max_iterations=settings.max_iterations,
                        max_iterations_source=settings.max_iterations_provenance,
                        native_fix_ids=native,
                        hold_fix_ids=hold,
                        native_fix_result=("applied" if native and pushed is not None else "none")
                        if implementation
                        else "not_run",
                        hold_fix_result=("applied" if hold and pushed is not None else "none")
                        if implementation
                        else "not_run",
                        implementation_started=implementation,
                        commit_sha=None if pushed is None else pushed.commit_sha,
                        push_succeeded=pushed is not None,
                        spec_path=event.spec_path,
                        verification_commands=() if verification is None else verification.verification_commands,
                        verification_results=() if verification is None else verification.verification_results,
                        verified_tree_fingerprint=None
                        if verification is None
                        else verification.verified_tree_fingerprint,
                        head_sha_after=None if pushed is None else pushed.commit_sha,
                        stop_reason="no_actionable_fixes" if not native and not hold else None,
                    )
                )
                state.rounds_completed += 1
                state.implementation_starts += int(implementation)
                state.disposition_totals.update(item.final_disposition for item in event.classifications)
                if event.spec_path is not None:
                    state.spec_paths.append(event.spec_path)
        state.finalization_request = request
        state.finalization = evidence.previous.model_copy(
            update={"retained_worktrees": tuple(state.allocated_worktrees)}
        )
        # Publish a supported recovery checkpoint before changing owner identity.
        # A hard stop before activation leaves the old run usable; after activation
        # the new owner points at evidence load_finalization can already validate.
        store.begin_run(new_id, target)
        _record_event(
            state,
            store,
            LoopEventKind.FINALIZATION_RECOVERY,
            context,
            previous_run_id=run_id,
            detail="finalization-only recovery; no review, implementation or push",
        )
        _record_event(
            state,
            store,
            LoopEventKind.FINALIZATION_STARTED,
            context,
            finalization_request=request,
            finalization=state.finalization,
            previous_run_id=run_id,
        )
        lease.activate(new_id)
        try:
            _run_finalization(state, store, git, github, request, previous=state.finalization)
        except Exception as error:
            state.status = LoopStatus.FAILED
            state.stop_reason = "finalization_persistence_failed"
            state.detail = str(error) or type(error).__name__
        if state.status is LoopStatus.FAILED:
            preserve = getattr(lease, "preserve_owner", None)
            if preserve is not None:
                preserve()
            _record_event(state, store, LoopEventKind.FAILED, context, detail=state.detail)
        else:
            state.detail = "merge and linked-Issue finalization completed (recovery only)"
            state.cleanup_failed = _cleanup_worktrees(state, store, git, state.worktrees) or state.cleanup_failed
            if state.cleanup_failed:
                preserve = getattr(lease, "preserve_owner", None)
                if preserve is not None:
                    preserve()
                state.detail += "; retained worktrees await manual cleanup; owner retained"
        try:
            _finalization_cleanup_checkpoint(state, store)
        except Exception as error:
            preserve = getattr(lease, "preserve_owner", None)
            if preserve is not None:
                preserve()
            raise LoopError("finalization cleanup checkpoint could not be saved") from error
        summary = _summary(state, evidence.settings)
        try:
            store.finish(summary)
        except Exception as error:
            preserve = getattr(lease, "preserve_owner", None)
            if preserve is not None:
                preserve()
            raise LoopError("terminal recovery summary could not be saved") from error
        return summary
