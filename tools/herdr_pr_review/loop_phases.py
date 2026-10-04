"""Herdr-backed LoopPhaseDriver with durable worker requests and owned-resource cleanup."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypeVar, cast

from tools.herdr_pr_review.herdr import (
    INPUT_READY_STATUSES,
    AgentInfo,
    AgentStatus,
    CreatedTab,
    HerdrClient,
    HerdrError,
    PaneInfo,
    SplitDirection,
    TabInfo,
)
from tools.herdr_pr_review.instructions import (
    PR_REVIEW_SKILL,
    REVIEW_FIX_PLANNING_SKILL,
    InstructionError,
    build_instruction,
    pr_review_args,
    tab_label,
)
from tools.herdr_pr_review.loop import LoopPhaseDriver
from tools.herdr_pr_review.loop_artifacts import (
    ArtifactError,
    ArtifactReference,
    build_review_manifest,
    load_result,
    save_result,
    sha256_file,
)
from tools.herdr_pr_review.loop_models import (
    CleanupStatus,
    EffectiveLoopSettings,
    ExecutionStatus,
    ImplementationResult,
    LoopContext,
    LoopError,
    LoopPhase,
    LoopPlan,
    ReviewManifest,
    ReviewStatus,
    validate_plan,
)
from tools.herdr_pr_review.loop_store import LoopStore
from tools.herdr_pr_review.loop_worker import (
    ReviewWorkerResult,
    WorkerFailure,
    WorkerRequest,
)
from tools.herdr_pr_review.models import (
    AgentEntry,
    Clock,
    PullRequestTarget,
    ReviewConfig,
    SkillSyntax,
    StrictModel,
)
from tools.herdr_pr_review.pane_layout import create_grid
from tools.herdr_pr_review.phase_runtime import StartupRequest, launch_and_wait

RESULT_POLL_INTERVAL_SECONDS = 1.0
PANE_LOG_LINES = 80
_LOOP_SKILL = "pr-review-fix-loop"
_WORKER_STOP = (
    "続行すると安全条件を満たせない場合は成果を作らず、次で停止理由を一行で一度だけ記録して終了する: {command}"
)
_INPUT_WRITE_ONCE = (
    "input-write は完全な JSON で一度だけ実行する。既存の入力は上書きできないため、拒否されたら再実行せず停止する。"
)
_ResultT = TypeVar("_ResultT")


@dataclass
class _OwnedPane:
    pane_id: str
    slot_id: str
    agent_name: str | None = None
    agent_kind: str | None = None
    closed: bool = False


def _owned_panes() -> list[_OwnedPane]:
    return []


def _close_reasons() -> list[str]:
    return []


def _creation_attempts() -> list[dict[str, str | None]]:
    return []


@dataclass(frozen=True)
class _PlanEvidence:
    plan_reference: ArtifactReference
    manifest_reference: ArtifactReference
    manifest: ReviewManifest
    settings: EffectiveLoopSettings


@dataclass
class _PhaseResources:
    context: LoopContext
    tab: TabInfo | None = None
    panes: list[_OwnedPane] = field(default_factory=_owned_panes)
    creation_attempts: list[dict[str, str | None]] = field(default_factory=_creation_attempts)
    close_allowed: bool = False
    close_attempted: bool = False
    tab_closed: bool = False
    close_reasons: list[str] = field(default_factory=_close_reasons)
    close_failures: list[str] = field(default_factory=_close_reasons)
    retained_foreign_resources: list[str] = field(default_factory=_close_reasons)


class HerdrLoopPhases(LoopPhaseDriver):
    """Launch loop workers through Herdr and close only validated, controller-owned panes."""

    def __init__(
        self,
        *,
        herdr: HerdrClient,
        clock: Clock,
        config: ReviewConfig,
        syntax: SkillSyntax,
        code_root: Path,
        main_root: Path,
        store: LoopStore,
        detect_timeout_seconds: int | None = None,
        phase_timeout_seconds: int | None = None,
    ) -> None:
        self.herdr = herdr
        self.clock = clock
        self.config = config
        self.syntax = syntax
        self.code_root = code_root.resolve(strict=True)
        self.main_root = main_root.resolve(strict=True)
        self.store = store
        self.detect_timeout_seconds = (
            config.detect_timeout_seconds if detect_timeout_seconds is None else detect_timeout_seconds
        )
        self.phase_timeout_seconds = (
            config.review_timeout_seconds if phase_timeout_seconds is None else phase_timeout_seconds
        )
        if self.main_root != store.main_root:
            raise ValueError("main_root must match LoopStore.main_root")
        if self.detect_timeout_seconds < 1 or self.phase_timeout_seconds < 1:
            raise ValueError("phase timeouts must be positive")
        self._resources: dict[tuple[str, int, LoopPhase], _PhaseResources] = {}
        self._plan_evidence: dict[tuple[str, int, str], _PlanEvidence] = {}

    def review(self, context: LoopContext) -> ReviewManifest:
        self._require_phase(context, LoopPhase.REVIEW)
        phase_deadline = self.clock.monotonic() + self.phase_timeout_seconds
        target = context.target
        repository_root = self._repository_root(context)
        entries = self.config.reviewers
        resources = self._create_resources(context, len(entries))
        requests = tuple(
            self._make_request(
                context=context,
                slot_id=f"reviewer-{position}",
                role="reviewer",
                repository_root=repository_root,
            )
            for position in range(1, len(entries) + 1)
        )
        self._register_requests(requests)
        outcomes = launch_and_wait(
            self.herdr,
            self.clock,
            tuple(
                StartupRequest(pane_id=pane.pane_id, command=entry.command)
                for pane, entry in zip(resources.panes, entries, strict=True)
            ),
            timeout_s=self.detect_timeout_seconds,
        )
        failures: dict[str, str] = {}
        pending: dict[str, tuple[_OwnedPane, WorkerRequest, AgentInfo]] = {}
        for position, (pane, entry, request, outcome) in enumerate(
            zip(resources.panes, entries, requests, outcomes, strict=True), start=1
        ):
            pane.slot_id = request.slot_id
            self._persist_resources(resources)
            if outcome.launch_error is not None:
                failures[request.slot_id] = f"launch failed: {outcome.launch_error}"
                continue
            if not outcome.ready or outcome.agent is None:
                failures[request.slot_id] = (
                    f"agent did not become input-ready before the startup timeout: "
                    f"status={outcome.last_status}, evidence={outcome.last_error}"
                )
                continue
            name = _agent_name(target, context, position, outcome.agent.agent)
            try:
                instruction = build_instruction(
                    entry,
                    kind=outcome.agent.agent,
                    skill=PR_REVIEW_SKILL,
                    args=self._review_instruction_args(context, request),
                    syntax=self.syntax,
                )
            except InstructionError as error:
                # Nothing was sent, so there is no uncertain delivery to wait for.
                failures[request.slot_id] = f"instruction could not be built (not sent): {error}"
                continue
            try:
                self.herdr.rename_agent(pane.pane_id, name)
                pane.agent_name, pane.agent_kind = name, outcome.agent.agent
                self._persist_resources(resources)
                self.herdr.prompt_agent(pane.pane_id, instruction, timeout_ms=15_000)
            except HerdrError as error:
                # Timeout/stall is uncertain delivery; never resend a prompt.
                failures[request.slot_id] = f"review prompt failed or stalled (not resent): {error}"
                if pane.agent_name is None:
                    try:
                        current = self.herdr.get_agent(pane.pane_id)
                    except HerdrError:
                        pass
                    else:
                        pane.agent_name, pane.agent_kind = current.name, current.agent
                        self._persist_resources(resources)
                if pane.agent_name is not None:
                    pending[request.slot_id] = (pane, request, outcome.agent)
                continue
            pending[request.slot_id] = (pane, request, outcome.agent)

        completed: dict[str, ReviewWorkerResult] = {}
        deadlines = {slot: phase_deadline for slot in pending}
        while pending:
            for slot_id, (pane, request, started_agent) in tuple(pending.items()):
                current_agent = self._current_agent(pane, resources.tab, require_ready=False)
                if current_agent is None:
                    failures[slot_id] = "current agent identity or Herdr state could not be verified"
                    pending.pop(slot_id)
                    continue
                if current_agent.agent_status is AgentStatus.BLOCKED:
                    failures[slot_id] = "current agent is blocked after the completion request"
                    pending.pop(slot_id)
                    continue
                try:
                    result = self._load_worker_result(request, ReviewWorkerResult)
                except LoopError as error:
                    failures[slot_id] = str(error)
                    pending.pop(slot_id)
                    continue
                if isinstance(result, WorkerFailure):
                    failures[slot_id] = result.detail
                    pending.pop(slot_id)
                    continue
                if result is not None:
                    error = self._validate_review_result(result, request, pane, started_agent)
                    if error is not None:
                        failures[slot_id] = error
                        pending.pop(slot_id)
                        continue
                    if current_agent.agent_status in INPUT_READY_STATUSES:
                        if self.clock.monotonic() >= deadlines[slot_id]:
                            failures[slot_id] = "no current typed review receipt before the phase timeout"
                            pending.pop(slot_id)
                            continue
                        completed[slot_id] = result
                        failures.pop(slot_id, None)
                        pending.pop(slot_id)
                        continue
                if self.clock.monotonic() >= deadlines[slot_id]:
                    failures.setdefault(slot_id, "no current typed review receipt before the phase timeout")
                    pending.pop(slot_id)
            if pending:
                now = self.clock.monotonic()
                next_deadline = min(deadlines[slot] for slot in pending)
                self.clock.sleep(min(RESULT_POLL_INTERVAL_SECONDS, max(0.0, next_deadline - now)))

        models = [result.receipt.model_id for result in completed.values() if result.receipt is not None]
        if len(models) != len(set(models)):
            failures["review-models"] = "reviewer model IDs are not distinct"
        receipt_items = [
            result.receipt
            for request in requests
            if (result := completed.get(request.slot_id)) is not None and result.receipt is not None
        ]
        receipts = tuple(receipt_items)
        findings = tuple(
            finding
            for request in requests
            if request.slot_id in completed
            for finding in completed[request.slot_id].findings
        )
        status = ReviewStatus.COMPLETED if not failures and len(receipts) == len(requests) else ReviewStatus.FAILED
        failure_detail = ""
        if status is ReviewStatus.FAILED:
            failure_detail = "; ".join(f"{slot_id}: {reason}" for slot_id, reason in failures.items()) or (
                "not every reviewer returned a current typed receipt"
            )
        manifest = build_review_manifest(
            context=context,
            status=status,
            reviews=receipts,
            findings=findings,
            failure_detail=failure_detail,
        )
        manifest_path = self.store.session_dir / "results" / f"review-{context.run_id}-r{context.round_number}.json"
        self._save_logs(resources)
        save_result(
            manifest,
            manifest_path.relative_to(self.store.session_dir),
            root=self.store.session_dir,
        )
        resources.close_allowed = status is ReviewStatus.COMPLETED
        self._persist_resources(resources)
        if status is ReviewStatus.COMPLETED:
            self._invalidate_requests(context.run_id)
        return manifest

    def plan(self, context: LoopContext, manifest: ReviewManifest, settings: EffectiveLoopSettings) -> LoopPlan:
        self._require_phase(context, LoopPhase.PLAN)
        if manifest.status is not ReviewStatus.COMPLETED or not manifest.context.same_iteration(context):
            raise LoopError("planning request does not match a completed current review manifest")
        resources = self._create_resources(context, 1)
        request = self._make_request(
            context=context,
            slot_id="planner",
            role="planner",
            repository_root=self._repository_root(context),
            settings=settings,
            manifest=manifest,
        )
        self._register_requests((request,))
        try:
            result = self._run_single_worker(
                resources,
                request,
                self.config.planner,
                skill=REVIEW_FIX_PLANNING_SKILL,
                extra_instruction=self._plan_instruction_args(context, request, manifest, settings),
                result_type=LoopPlan,
            )
        except (ArtifactError, HerdrError, InstructionError, LoopError, OSError, ValueError) as error:
            self._preserve_failure_logs(resources, error)
            raise
        try:
            plan = LoopPlan.model_validate(result.model_dump())
            validate_plan(plan, context=context, settings=settings, manifest=manifest)
            self.store.validate_plan(plan, context=context, settings=settings, manifest=manifest)
        except Exception as error:
            self._preserve_failure_logs(resources, error)
            raise LoopError("planner result or its canonical Spec failed validation") from error
        reference = ArtifactReference(
            path=request.result_path,
            sha256=sha256_file(self.store.session_dir / request.result_path),
        )
        if request.manifest_reference is None:
            raise LoopError("planner request lost its current manifest reference")
        self._plan_evidence[(context.run_id, context.round_number, context.head_sha)] = _PlanEvidence(
            plan_reference=reference,
            manifest_reference=request.manifest_reference,
            manifest=manifest,
            settings=settings,
        )
        self._save_logs(resources)
        resources.close_allowed = True
        self._persist_resources(resources)
        self._invalidate_requests(context.run_id)
        return plan

    def implement(self, context: LoopContext, plan: LoopPlan, worktree: Path) -> ImplementationResult:
        self._require_phase(context, LoopPhase.IMPLEMENT)
        plan_context = context.model_copy(update={"phase": LoopPhase.PLAN})
        evidence = self._plan_evidence.get((context.run_id, context.round_number, context.head_sha))
        if evidence is None:
            raise LoopError("executor has no current controller-owned plan result")
        try:
            plan = LoopPlan.model_validate(plan.model_dump())
            stored_plan = load_result(
                evidence.plan_reference,
                root=self.store.session_dir,
                model_type=LoopPlan,
                expected_context=plan_context,
            )
            manifest = load_result(
                evidence.manifest_reference,
                root=self.store.session_dir,
                model_type=ReviewManifest,
            )
            if plan != stored_plan or manifest != evidence.manifest:
                raise ValueError("executor inputs differ from the controller-owned plan")
            self.store.validate_plan(
                stored_plan,
                context=plan_context,
                settings=evidence.settings,
                manifest=manifest,
            )
            fixes = tuple(finding for finding in stored_plan.findings if finding.final_disposition.value == "fix")
            if not fixes:
                raise ValueError("plan has no adopted Fix findings")
        except Exception as error:
            raise LoopError("executor plan or its review inputs are malformed") from error
        resources = self._create_resources(context, 1)
        # The executor inherits only the launch command; planner-specific instruction overrides are not reused.
        executor_entry = AgentEntry(command=self.config.planner.command)
        request = self._make_request(
            context=context,
            slot_id="executor",
            role="executor",
            repository_root=self._repository_root(context),
            adopted_finding_ids=tuple(finding.id for finding in fixes),
            worktree=worktree,
            plan_reference=evidence.plan_reference,
            manifest_reference=evidence.manifest_reference,
            settings=evidence.settings,
        )
        self._register_requests((request,))
        try:
            result = self._run_single_worker(
                resources,
                request,
                executor_entry,
                skill=_LOOP_SKILL,
                extra_instruction=self._implementation_instruction_args(context, request, plan),
                result_type=ImplementationResult,
            )
        except (ArtifactError, HerdrError, InstructionError, LoopError, OSError, ValueError) as error:
            self._preserve_failure_logs(resources, error)
            raise
        try:
            implementation = checked_implementation_result(
                result, context=context, worktree=worktree, adopted_finding_ids=request.adopted_finding_ids
            )
        except LoopError as error:
            self._preserve_failure_logs(resources, error)
            raise
        self._save_logs(resources)
        resources.close_allowed = True
        self._persist_resources(resources)
        self._invalidate_requests(context.run_id)
        return implementation

    def close_phase(self, context: LoopContext, phase: LoopPhase) -> None:
        """Close exact owned panes; raise on uncertain owned cleanup, but retain foreign additions safely."""
        resources = self._resources.get((context.run_id, context.round_number, phase))
        if resources is None or resources.context != context:
            return
        uncertain_creations = [
            attempt for attempt in resources.creation_attempts if attempt.get("status") in {"attempted", "unknown"}
        ]
        if uncertain_creations:
            details = "; ".join(
                f"{attempt.get('operation')} ({attempt.get('reason') or 'effect not verified'})"
                for attempt in uncertain_creations
            )
            self._close_note(resources, f"resource creation effect remains unknown: {details}")
            raise LoopError("resource creation effect remains unknown; owned resource closure is unsafe")
        if resources.close_attempted:
            if resources.close_failures:
                raise LoopError("owned Herdr resource closure failed: " + "; ".join(resources.close_failures))
            return
        if not resources.close_allowed:
            return
        resources.close_attempted = True
        self._persist_resources(resources)
        if resources.tab is None:
            self._close_note(resources, "owned tab ID is unavailable")
            raise LoopError("owned Herdr tab closure could not be verified")

        closed: set[str] = set()
        for owned in resources.panes:
            try:
                tabs = self.herdr.list_tabs()
                panes = self.herdr.list_panes()
                agents = self.herdr.list_agents()
            except HerdrError as error:
                self._close_note(resources, f"ownership recheck failed for owned pane {owned.pane_id}: {error}")
                continue
            tab = next((item for item in tabs if item.tab_id == resources.tab.tab_id), None)
            pane = next((item for item in panes if item.pane_id == owned.pane_id), None)
            if pane is None:
                if not any(agent.pane_id == owned.pane_id for agent in agents):
                    owned.closed = True
                    closed.add(owned.pane_id)
                    self._persist_resources(resources)
                else:
                    self._close_note(resources, f"agent remains after owned pane {owned.pane_id} disappeared")
                continue
            if (
                tab is None
                or tab.workspace_id != resources.tab.workspace_id
                or tab.label != resources.tab.label
                or pane.tab_id != resources.tab.tab_id
                or pane.workspace_id != resources.tab.workspace_id
            ):
                self._close_note(resources, f"owned pane {owned.pane_id} moved or its owned tab was replaced")
                continue
            matching = [agent for agent in agents if agent.pane_id == owned.pane_id]
            if (
                len(matching) != 1
                or owned.agent_name is None
                or matching[0].name != owned.agent_name
                or matching[0].agent != owned.agent_kind
                or matching[0].tab_id != resources.tab.tab_id
                or matching[0].workspace_id != resources.tab.workspace_id
                or matching[0].agent_status not in INPUT_READY_STATUSES
            ):
                self._close_note(resources, f"current agent identity or status changed for owned pane {owned.pane_id}")
                continue
            rpc_failed = False
            try:
                self.herdr.close_pane(owned.pane_id)
            except HerdrError as error:
                rpc_failed = True
                self._close_note(resources, f"close RPC failed for owned pane {owned.pane_id}: {error}")
            try:
                panes_after = self.herdr.list_panes()
                agents_after = self.herdr.list_agents()
            except HerdrError as error:
                self._close_note(
                    resources,
                    f"owned pane disappearance could not be verified for {owned.pane_id}: {error}",
                )
                continue
            remains = any(item.pane_id == owned.pane_id for item in panes_after) or any(
                item.pane_id == owned.pane_id for item in agents_after
            )
            if remains:
                if not rpc_failed:
                    self._close_note(resources, f"owned pane {owned.pane_id} remained after close")
            else:
                owned.closed = True
                closed.add(owned.pane_id)
                self._persist_resources(resources)

        try:
            tabs_after_panes = self.herdr.list_tabs()
            panes_after_panes = self.herdr.list_panes()
        except HerdrError as error:
            self._close_note(resources, f"owned tab close preflight failed: {error}")
            raise LoopError("owned Herdr tab closure could not be verified") from error
        current_tab = next((item for item in tabs_after_panes if item.tab_id == resources.tab.tab_id), None)
        for foreign_tab in tabs_after_panes:
            if foreign_tab.workspace_id == resources.tab.workspace_id and foreign_tab.tab_id != resources.tab.tab_id:
                self._close_note(
                    resources,
                    f"retained foreign tab {foreign_tab.tab_id} in workspace {resources.tab.workspace_id}",
                    failure=False,
                )
        if current_tab is None:
            resources.tab_closed = True
            self._persist_resources(resources)
            if resources.close_failures:
                raise LoopError("owned pane cleanup failed before its tab disappeared")
            return
        if current_tab.workspace_id != resources.tab.workspace_id or current_tab.label != resources.tab.label:
            self._close_note(resources, f"owned tab {resources.tab.tab_id} was replaced")
        owned_ids = {pane.pane_id for pane in resources.panes}
        foreign = [
            pane for pane in panes_after_panes if pane.tab_id == resources.tab.tab_id and pane.pane_id not in owned_ids
        ]
        for pane in foreign:
            self._close_note(
                resources,
                f"retained foreign pane {pane.pane_id} in owned tab {resources.tab.tab_id}",
                failure=False,
            )
        unconfirmed = owned_ids - closed
        if foreign and not unconfirmed and not resources.close_failures:
            return
        if unconfirmed:
            self._close_note(
                resources,
                f"owned tab {resources.tab.tab_id} retains unconfirmed owned panes: {', '.join(sorted(unconfirmed))}",
            )
        elif not foreign and any(pane.tab_id == resources.tab.tab_id for pane in panes_after_panes):
            self._close_note(resources, f"owned tab {resources.tab.tab_id} still contains an unclassified pane")
        elif closed != owned_ids:
            self._close_note(resources, f"owned pane closure set is incomplete for tab {resources.tab.tab_id}")

        if not foreign and not unconfirmed and closed == owned_ids and not resources.close_failures:
            try:
                self.herdr.close_tab(resources.tab.tab_id)
            except HerdrError as error:
                self._close_note(resources, f"close RPC failed for owned tab {resources.tab.tab_id}: {error}")
            try:
                final_tabs = self.herdr.list_tabs()
            except HerdrError as error:
                self._close_note(resources, f"owned tab disappearance could not be verified: {error}")
            else:
                if any(item.tab_id == resources.tab.tab_id for item in final_tabs):
                    self._close_note(resources, f"owned tab {resources.tab.tab_id} remained after close")
                else:
                    resources.tab_closed = True
                    self._persist_resources(resources)
        if resources.close_failures:
            raise LoopError("owned Herdr resource closure failed: " + "; ".join(resources.close_failures))

    def _make_request(
        self,
        *,
        context: LoopContext,
        slot_id: str,
        role: Literal["reviewer", "planner", "executor"],
        repository_root: Path,
        settings: EffectiveLoopSettings | None = None,
        manifest: ReviewManifest | None = None,
        manifest_reference: ArtifactReference | None = None,
        adopted_finding_ids: tuple[str, ...] = (),
        worktree: Path | None = None,
        plan_reference: ArtifactReference | None = None,
    ) -> WorkerRequest:
        request_id = uuid.uuid4().hex
        if manifest is not None:
            if manifest_reference is not None:
                raise ValueError("provide either a review manifest or its reference, not both")
            manifest_path = Path("inputs") / f"manifest-{request_id}.json"
            manifest_reference = save_result(manifest, manifest_path, root=self.store.session_dir)
        return WorkerRequest(
            request_id=request_id,
            slot_id=slot_id,
            role=role,
            context=context,
            source_root=self.code_root,
            main_root=self.main_root,
            repository_root=repository_root,
            result_path=Path("results") / f"{request_id}.json",
            input_path=Path("incoming") / f"{request_id}.json",
            manifest_reference=manifest_reference,
            plan_reference=plan_reference,
            settings=settings,
            adopted_finding_ids=adopted_finding_ids,
            worktree=worktree,
        )

    def _register_requests(self, requests: tuple[WorkerRequest, ...]) -> None:
        registrations: list[tuple[str, str, LoopPhase, LoopContext, Path, str]] = []
        for request in requests:
            relative = Path("requests") / f"{request.request_id}.json"
            reference = save_result(request, relative, root=self.store.session_dir)
            registrations.append(
                (
                    request.request_id,
                    request.slot_id,
                    request.context.phase,
                    request.context,
                    reference.path,
                    reference.sha256,
                )
            )
        if requests:
            self.store.record_worker_requests(requests[0].context.run_id, tuple(registrations))

    def _create_resources(self, context: LoopContext, count: int) -> _PhaseResources:
        resources = _PhaseResources(context=context)
        self._resources[(context.run_id, context.round_number, context.phase)] = resources
        self._persist_resources(resources)
        label = f"{tab_label(context.target)}-loop-r{context.round_number}-{context.phase.value}"
        # Reuse the canonical workspace; a fresh code checkout can still be initializing when prompted.
        # Helpers run from code_root and executor edits remain bound to the request's owned worktree.
        tab_attempt: dict[str, str | None] = {
            "operation": "create_tab",
            "status": "attempted",
            "label": label,
            "cwd": str(self.main_root),
            "tab_id": None,
            "parent_pane_id": None,
            "pane_id": None,
            "reported_tab_id": None,
            "reported_pane_id": None,
            "reason": None,
        }
        resources.creation_attempts.append(tab_attempt)
        self._persist_resources(resources)
        try:
            created_value = cast(object, self.herdr.create_tab(label=label, cwd=self.main_root))
            if not isinstance(created_value, CreatedTab):
                raise ValueError("Herdr create_tab returned an unparseable response")
            tab_attempt.update(
                reported_tab_id=created_value.tab.tab_id,
                reported_pane_id=created_value.root_pane.pane_id,
            )
            created = CreatedTab.model_validate(created_value.model_dump())
            if (
                not created.tab.tab_id
                or not created.tab.workspace_id
                or not created.root_pane.pane_id
                or created.root_pane.tab_id != created.tab.tab_id
                or created.root_pane.workspace_id != created.tab.workspace_id
            ):
                raise ValueError("Herdr create_tab response IDs do not identify one tab and its root pane")
        except Exception as error:
            tab_attempt.update(status="unknown", reason=f"create_tab effect unknown: {error}")
            self._persist_resources(resources)
            self._preserve_creation_logs(resources, error)
            raise LoopError(f"Herdr create_tab effect is unknown: {error}") from error
        resources.tab = created.tab
        resources.panes.append(_OwnedPane(pane_id=created.root_pane.pane_id, slot_id="slot-1"))
        tab_attempt.update(status="created", tab_id=created.tab.tab_id, pane_id=created.root_pane.pane_id)
        self._persist_resources(resources)

        def split_pane(parent_pane_id: str, direction: SplitDirection) -> str:
            split_attempt: dict[str, str | None] = {
                "operation": "split_pane",
                "status": "attempted",
                "label": None,
                "cwd": str(self.main_root),
                "tab_id": created.tab.tab_id,
                "parent_pane_id": parent_pane_id,
                "pane_id": None,
                "reported_tab_id": created.tab.tab_id,
                "reported_pane_id": None,
                "reason": None,
            }
            resources.creation_attempts.append(split_attempt)
            self._persist_resources(resources)
            try:
                pane_value = cast(
                    object,
                    self.herdr.split_pane(parent_pane_id, direction=direction, cwd=self.main_root),
                )
                if not isinstance(pane_value, PaneInfo):
                    raise ValueError("Herdr split_pane returned an unparseable response")
                split_attempt["reported_pane_id"] = pane_value.pane_id
                pane = PaneInfo.model_validate(pane_value.model_dump())
                if (
                    not pane.pane_id
                    or pane.tab_id != created.tab.tab_id
                    or pane.workspace_id != created.tab.workspace_id
                ):
                    raise ValueError("Herdr split_pane response does not identify a pane in the owned tab")
            except Exception as error:
                split_attempt.update(status="unknown", reason=f"split_pane effect unknown: {error}")
                self._persist_resources(resources)
                self._preserve_creation_logs(resources, error)
                raise LoopError(f"Herdr split_pane effect is unknown: {error}") from error
            resources.panes.append(_OwnedPane(pane_id=pane.pane_id, slot_id=f"slot-{len(resources.panes) + 1}"))
            split_attempt.update(status="created", pane_id=pane.pane_id)
            self._persist_resources(resources)
            return pane.pane_id

        # Each split is recorded before continuing; reorder only after every pane was created successfully.
        pane_ids = create_grid(created.root_pane.pane_id, count, split_pane=split_pane)
        owned_by_id = {pane.pane_id: pane for pane in resources.panes}
        resources.panes = [owned_by_id[pane_id] for pane_id in pane_ids]
        for position, owned in enumerate(resources.panes, start=1):
            owned.slot_id = f"slot-{position}"
        self._persist_resources(resources)
        return resources

    def _run_single_worker(
        self,
        resources: _PhaseResources,
        request: WorkerRequest,
        entry: AgentEntry,
        *,
        skill: str,
        extra_instruction: str,
        result_type: type[_ResultT],
    ) -> _ResultT:
        deadline = self.clock.monotonic() + self.phase_timeout_seconds
        pane = resources.panes[0]
        pane.slot_id = request.slot_id
        self._persist_resources(resources)
        (outcome,) = launch_and_wait(
            self.herdr,
            self.clock,
            (StartupRequest(pane.pane_id, entry.command),),
            timeout_s=self.detect_timeout_seconds,
        )
        if outcome.launch_error is not None or not outcome.ready or outcome.agent is None:
            raise LoopError(
                f"{request.role} worker failed to become input-ready: "
                f"status={outcome.last_status}, evidence={outcome.launch_error or outcome.last_error}"
            )
        pane.agent_kind = outcome.agent.agent
        pane.agent_name = _agent_name(request.context.target, request.context, 1, outcome.agent.agent)
        try:
            prompt = build_instruction(
                entry, kind=outcome.agent.agent, skill=skill, args=extra_instruction, syntax=self.syntax
            )
        except InstructionError as error:
            raise LoopError(f"{request.role} instruction could not be built (not sent): {error}") from error
        try:
            self.herdr.rename_agent(pane.pane_id, pane.agent_name)
            self.herdr.prompt_agent(pane.pane_id, prompt, timeout_ms=15_000)
        except HerdrError as error:
            # Prompts may have been delivered despite timeout. Never resend.
            delivery_error = f"worker prompt failed or stalled (not resent): {error}"
        else:
            delivery_error = ""
        result = self._wait_one_result(resources, pane, request, result_type, deadline=deadline)
        if delivery_error and result is None:
            raise LoopError(delivery_error)
        if result is None:
            raise LoopError("worker completed without a current typed result")
        if isinstance(result, WorkerFailure):
            raise LoopError(result.detail)
        return result

    def _wait_one_result(
        self,
        resources: _PhaseResources,
        pane: _OwnedPane,
        request: WorkerRequest,
        result_type: type[_ResultT],
        *,
        deadline: float,
    ) -> _ResultT | WorkerFailure | None:
        while True:
            current = self._current_agent(pane, resources.tab, require_ready=False)
            if current is None:
                raise LoopError("worker identity or Herdr state could not be verified")
            if current.agent_status is AgentStatus.BLOCKED:
                raise LoopError("worker became blocked before its current result settled")
            result = self._load_worker_result(request, result_type)
            if isinstance(result, WorkerFailure):
                return result
            now = self.clock.monotonic()
            if result is not None and current.agent_status in INPUT_READY_STATUSES:
                if now >= deadline:
                    return None
                return result
            if now >= deadline:
                return None
            self.clock.sleep(min(RESULT_POLL_INTERVAL_SECONDS, deadline - now))

    def _load_worker_result(
        self, request: WorkerRequest, result_type: type[_ResultT]
    ) -> _ResultT | WorkerFailure | None:
        path = self.store.session_dir / request.result_path
        if not path.exists():
            return None
        if path.is_symlink() or not path.is_file():
            raise LoopError("worker result path is not a regular file")
        reference = ArtifactReference(path=request.result_path, sha256=sha256_file(path))
        try:
            return load_result(
                reference,
                root=self.store.session_dir,
                model_type=result_type,  # type: ignore[arg-type]
                expected_context=request.context,
            )
        except ArtifactError as result_error:
            try:
                return load_result(
                    reference,
                    root=self.store.session_dir,
                    model_type=WorkerFailure,
                    expected_context=request.context,
                )
            except ArtifactError as failure_error:
                raise LoopError(
                    f"worker result is malformed or belongs to another request: {failure_error}"
                ) from result_error

    def _validate_review_result(
        self,
        result: ReviewWorkerResult,
        request: WorkerRequest,
        pane: _OwnedPane,
        started_agent: AgentInfo,
    ) -> str | None:
        if (
            result.request_id != request.request_id
            or result.slot_id != request.slot_id
            or result.context != request.context
            or result.status is not ReviewStatus.COMPLETED
            or result.receipt is None
            or result.receipt.review_id != request.request_id
            or result.receipt.cleanup_status is not CleanupStatus.SUCCEEDED
        ):
            return "review receipt is incomplete, uncleaned, or belongs to another slot"
        if result.receipt.model_id.strip() == "" or result.receipt.slot_id != request.slot_id:
            return "review receipt has no current model or slot identity"
        session_relative = self.store.session_dir.relative_to(self.main_root)
        if result.raw_findings_path is None or result.raw_findings_sha256 is None:
            return "review raw findings sidecar is missing"
        raw_expected = session_relative / "raw-findings"
        if result.raw_findings_path.parts[: len(raw_expected.parts)] != raw_expected.parts:
            return "review raw findings sidecar is outside this worker session"
        raw_body = self._read_session_artifact(result.raw_findings_path, result.raw_findings_sha256)
        if raw_body is None:
            return "review raw findings sidecar hash or path does not match"
        try:
            raw_value: object = json.loads(raw_body)
        except ValueError:
            return "review raw findings sidecar is invalid JSON"
        if not isinstance(raw_value, dict):
            return "review raw findings sidecar has an unsupported schema"
        raw_mapping = cast(dict[str, object], raw_value)
        if raw_mapping.get("schema_version") != 1:
            return "review raw findings sidecar has an unsupported schema"
        raw_items: object = raw_mapping.get("findings")
        if not isinstance(raw_items, list):
            return "review raw findings sidecar does not contain a findings array"
        expected_items: list[dict[str, str]] = []
        prefix = f"{request.slot_id}:"
        for finding in result.findings:
            if finding.source != request.request_id or not finding.id.startswith(prefix):
                return "review findings do not identify this request and slot"
            expected_items.append({"id": finding.id.removeprefix(prefix), "content": finding.content})
        if raw_items != expected_items:
            return "review result findings do not match the preserved raw findings sidecar"
        receipt_expected = session_relative / "reviews"
        if result.receipt.path.parts[: len(receipt_expected.parts)] != receipt_expected.parts:
            return "saved review copy is outside this worker session"
        if self._read_session_artifact(result.receipt.path, result.receipt.sha256) is None:
            return "saved review copy hash or path does not match its typed receipt"
        current = self._current_agent(
            pane,
            self._resources[(request.context.run_id, request.context.round_number, request.context.phase)].tab,
            require_ready=False,
        )
        if current is None or current.name != pane.agent_name or current.agent != started_agent.agent:
            return "current Herdr agent identity does not match the review slot"
        return None

    def _read_session_artifact(self, relative: Path, expected_sha256: str) -> bytes | None:
        if relative.is_absolute() or not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
            return None
        root = self.main_root.resolve(strict=True)
        path = root
        for part in relative.parts:
            path = path / part
            if path.is_symlink():
                return None
        try:
            resolved = path.resolve(strict=True)
            resolved.relative_to(root)
            if not resolved.is_file():
                return None
            contents = resolved.read_bytes()
        except OSError, ValueError:
            return None
        return contents if hashlib.sha256(contents).hexdigest() == expected_sha256 else None

    def _current_agent(self, pane: _OwnedPane, tab: TabInfo | None, *, require_ready: bool = True) -> AgentInfo | None:
        if tab is None or pane.agent_name is None or pane.agent_kind is None:
            return None
        try:
            tabs = self.herdr.list_tabs()
            panes = self.herdr.list_panes()
            agents = self.herdr.list_agents()
        except HerdrError:
            return None
        if not any(
            item.tab_id == tab.tab_id and item.workspace_id == tab.workspace_id and item.label == tab.label
            for item in tabs
        ):
            return None
        if not any(
            item.pane_id == pane.pane_id and item.tab_id == tab.tab_id and item.workspace_id == tab.workspace_id
            for item in panes
        ):
            return None
        matches = [item for item in agents if item.pane_id == pane.pane_id]
        if len(matches) != 1:
            return None
        agent = matches[0]
        if (
            agent.name != pane.agent_name
            or agent.agent != pane.agent_kind
            or agent.tab_id != tab.tab_id
            or agent.workspace_id != tab.workspace_id
            or (require_ready and agent.agent_status not in INPUT_READY_STATUSES)
        ):
            return None
        return agent

    def _preserve_failure_logs(self, resources: _PhaseResources, original_error: Exception) -> None:
        try:
            self._save_logs(resources)
            self._persist_resources(resources)
        except (LoopError, OSError, ValueError) as log_error:
            original_error.add_note(f"phase logs or resource state could not be preserved: {log_error}")

    def _resource_state_path(self, resources: _PhaseResources) -> Path:
        context = resources.context
        return (
            self.store.session_dir
            / "resources"
            / context.run_id
            / f"round-{context.round_number}"
            / f"{context.phase.value}.json"
        )

    def _persist_resources(self, resources: _PhaseResources) -> None:
        path = self._resource_state_path(resources)
        temporary: Path | None = None
        try:
            self._ensure_session_parent(path.parent)
            if path.is_symlink():
                raise ValueError("resource state path is a symlink")
            tab = resources.tab
            payload = {
                "schema_version": 1,
                "context": resources.context.model_dump(mode="json"),
                "tab": None
                if tab is None
                else {
                    "tab_id": tab.tab_id,
                    "workspace_id": tab.workspace_id,
                    "label": tab.label,
                },
                "creation_attempts": resources.creation_attempts,
                "panes": [
                    {
                        "pane_id": pane.pane_id,
                        "slot_id": pane.slot_id,
                        "agent_name": pane.agent_name,
                        "agent_kind": pane.agent_kind,
                        "closed": pane.closed,
                    }
                    for pane in resources.panes
                ],
                "close_allowed": resources.close_allowed,
                "close_attempted": resources.close_attempted,
                "tab_closed": resources.tab_closed,
                "close_reasons": resources.close_reasons,
                "close_failures": resources.close_failures,
                "retained_foreign_resources": resources.retained_foreign_resources,
            }
            temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            temporary = None
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except (OSError, ValueError) as error:
            raise LoopError("owned Herdr resource state could not be persisted safely") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _ensure_session_parent(self, parent: Path) -> None:
        session = self.store.session_dir.resolve(strict=True)
        try:
            relative = parent.relative_to(session)
            current = session
            for part in relative.parts:
                current = current / part
                if current.is_symlink():
                    raise ValueError("symlink in session artifact parent")
                if current.exists():
                    if not current.is_dir():
                        raise ValueError("session artifact parent is not a directory")
                else:
                    current.mkdir()
                current.resolve(strict=True).relative_to(session)
        except (OSError, ValueError) as error:
            raise LoopError("session artifact parent is unsafe") from error

    def _close_note(self, resources: _PhaseResources, detail: str, *, failure: bool = True) -> None:
        resources.close_reasons.append(detail)
        if failure:
            resources.close_failures.append(detail)
        else:
            resources.retained_foreign_resources.append(detail)
        self._persist_resources(resources)

    def _preserve_creation_logs(self, resources: _PhaseResources, original_error: Exception) -> None:
        if resources.tab is None or not resources.panes:
            return
        try:
            self._save_logs(resources)
        except (LoopError, OSError, ValueError) as log_error:
            original_error.add_note(f"known pane logs could not be preserved after a creation failure: {log_error}")

    def _save_logs(self, resources: _PhaseResources) -> None:
        if resources.tab is None:
            raise LoopError("cannot save phase logs without the owned tab")
        for pane in resources.panes:
            try:
                text = self.herdr.read_pane(pane.pane_id, lines=PANE_LOG_LINES)
            except HerdrError as error:
                text = f"pane log could not be read: {error}"
            relative = (
                Path("logs")
                / resources.context.run_id
                / f"round-{resources.context.round_number}"
                / resources.context.phase.value
                / f"{pane.slot_id}.log"
            )
            path = self.store.session_dir / relative
            if path.exists() or path.is_symlink():
                raise LoopError("phase log path already exists; refusing to overwrite")
            self._ensure_session_parent(path.parent)
            try:
                descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    stream.write(text)
                    stream.flush()
                    os.fsync(stream.fileno())
            except (OSError, ValueError) as error:
                raise LoopError("phase log could not be saved safely") from error

    def _invalidate_requests(self, run_id: str) -> None:
        self.store.record_worker_requests(run_id, ())

    def _review_instruction_args(self, context: LoopContext, request: WorkerRequest) -> str:
        inspect = self._worker_command(request, "request-inspect", ())
        input_write = self._worker_command(request, "input-write", ())
        prepare = self._worker_command(
            request,
            "review-prepare",
            ("--model-name", "__ACTIVE_MODEL_ID__"),
        )
        complete = self._worker_command(
            request,
            "review-complete",
            ("--state", "<STATE_FILE>", "--findings", str(self.store.session_dir / request.input_path)),
        )
        input_example = input_write + " <<< " + shlex.quote('{"schema_version":1,"findings":[]}')
        return (
            f"{pr_review_args(context.target)}; {self._context_text(context, request)}; "
            f"作業前に current request を検証して scope を確認する: {inspect}; "
            "返却された role/context/head が指示と一致しなければ停止する。"
            "レビュー開始前に __ACTIVE_MODEL_ID__ をこの実行モデルの正確な識別子に置き換えて次を実行し、"
            f"返された fresh state_file/worktree/draft/destination を使う: {prepare}; "
            "レビュー本文は draft に保存する。finding sidecar は controller の request-bound input-write command に "
            "quoted shell here-string で標準入力に渡し、incoming path へ直接 Write/Edit しない。 "
            "JSON body は完全な current finding 集合に置き換える。 "
            f"入力例: {input_example}; {_INPUT_WRITE_ONCE}"
            f"各 finding は id と content のみ。成功後、state_file に prepare の出力を指定して完了する: {complete}; "
            + _WORKER_STOP.format(command=self._stop_command(request))
        )

    def _plan_instruction_args(
        self,
        context: LoopContext,
        request: WorkerRequest,
        manifest: ReviewManifest,
        settings: EffectiveLoopSettings,
    ) -> str:
        inspect = self._worker_command(request, "request-inspect", ())
        input_write = self._worker_command(request, "input-write", ())
        command = self._worker_command(
            request,
            "plan-complete",
            ("--findings", str(self.store.session_dir / request.input_path)),
        )
        manifest_reference = request.manifest_reference
        if manifest_reference is None:
            raise LoopError("planner request lost its current manifest reference")
        input_example = input_write + " <<< " + shlex.quote('{"schema_version":1,"findings":[]}')
        return (
            f"{self._context_text(context, request)}; current request を検証して scope を確認する: {inspect}; "
            "返却された role/context/head が指示と一致しなければ停止する。"
            f"今回の manifest ファイルは {self.store.session_dir / manifest_reference.path}"
            "（request-inspect の manifest_path と同じ）。request-inspect の manifest_sha256 は"
            f"このファイルの sha256（{manifest_reference.sha256}）を返す。ファイル内の manifest_sha256"
            f" フィールド（{manifest.manifest_sha256}）は manifest 内容の hash であり、別の値; "
            f"有効 Hold 方針は {settings.hold_action}（指定元: {settings.hold_action_provenance.value}）; "
            "すべての元指摘 ID を順序どおり分類し、original_disposition と reason を保持し、"
            "採否の理由を decision_reason に書く。 "
            "Fix または hold_action=fix で Fix になる Hold は、安全で具体的な fix_approach、change_targets、"
            "verification、"
            "verification_argv が全て必要。不足・不安全な対象または検証は作り上げず停止する。 "
            "verification_argv は controller が owned worktree の root を cwd にし、venv の無い状態から実行する。"
            "uv run に --no-sync を付けない（plan-complete が拒否する）。 "
            "Hold の最終変換と Spec 描画は helper が行う。incoming path へ直接 Write/Edit せず、"
            "次の request-bound helper へ完全な現在の入力集合を quoted shell here-string で stdin に渡す: "
            f"{input_example}; {_INPUT_WRITE_ONCE}"
            f"入力保存成功後にだけ plan-complete を一度実行する: {command}; "
            + _WORKER_STOP.format(command=self._stop_command(request))
        )

    def _implementation_instruction_args(self, context: LoopContext, request: WorkerRequest, plan: LoopPlan) -> str:
        inspect = self._worker_command(request, "request-inspect", ())
        input_write = self._worker_command(request, "input-write", ())
        command = self._worker_command(
            request,
            "implementation-complete",
            ("--result-json", str(self.store.session_dir / request.input_path)),
        )
        result_example = json.dumps(
            {
                "schema_version": 1,
                "result": {
                    "status": "completed",
                    "adopted_finding_ids": [],
                    "changed_files": [],
                    "detail": "",
                },
            },
            separators=(",", ":"),
        )
        input_example = input_write + " <<< " + shlex.quote(result_example)
        return (
            f"{self._context_text(context, request)}; Spec: {self.main_root / plan.spec_path}; "
            f"作業場所（owned worktree）: {request.worktree}。"
            "change_targets はこの worktree からの相対パスであり、cwd や repository_root を基準に編集しない。"
            f"変更できる指摘 ID: {', '.join(request.adopted_finding_ids)}。"
            f"編集前に必ずこの current request を検証して scope を確認する: {inspect}; "
            "返却された context/head/worktree/adopted_finding_ids がこの指示と一致しなければ編集せず停止する。"
            "指定 worktree のコードだけを変更し、commit/push しない。"
            "result JSON は schema_version 1 と adopted_finding_ids/changed_files/detail/status を持つ "
            "result object にする。incoming path へ直接 Write/Edit せず、次の request-bound stdin helper を使う: "
            f"{input_example}; {_INPUT_WRITE_ONCE}"
            f"JSON body を完全な実装結果に置き換えて保存後、完了コマンドを実行する: {command}; "
            + _WORKER_STOP.format(command=self._stop_command(request))
        )

    def _stop_command(self, request: WorkerRequest) -> str:
        return self._worker_command(request, "fail", ("--reason", "<一行の停止理由>"))

    def _context_text(self, context: LoopContext, request: WorkerRequest) -> str:
        payload = {
            "schema_version": context.schema_version,
            "run_id": context.run_id,
            "round_number": context.round_number,
            "phase": context.phase.value,
            "repository": context.repository.value,
            "pr_number": context.pr_number,
            "head_sha": context.head_sha,
        }
        request_path = self.store.session_dir / "requests" / f"{request.request_id}.json"
        return (
            "LOOP_CONTEXT_V1="
            + json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            + f"; Controller request: {shlex.quote(str(request_path))}"
            + f"; Canonical parent main root: {shlex.quote(str(self.main_root))}"
        )

    def _worker_command(self, request: WorkerRequest, command: str, extra: tuple[str, ...]) -> str:
        argv = (
            "uv",
            "run",
            "--directory",
            str(self.code_root),
            "--project",
            str(self.code_root / "tools" / "devenv"),
            "--no-sync",
            "python",
            "-m",
            "tools.herdr_pr_review.loop_worker",
            command,
            "--request",
            str(self.store.session_dir / "requests" / f"{request.request_id}.json"),
            "--main-root",
            str(self.main_root),
            *extra,
        )
        return shlex.join(argv)

    def _repository_root(self, context: LoopContext) -> Path:
        root = self.main_root if context.repository.value == "usaturn/maatlog-poc" else self.main_root / "public"
        if not root.is_dir():
            raise LoopError("target repository checkout is missing from the canonical parent main root")
        return root

    def _require_phase(self, context: LoopContext, phase: LoopPhase) -> None:
        if context.phase is not phase:
            raise LoopError(f"phase context must identify {phase.value}")


def checked_implementation_result(
    result: object,
    *,
    context: LoopContext,
    worktree: Path,
    adopted_finding_ids: tuple[str, ...],
) -> ImplementationResult:
    """Accept only a completed pre-commit result for the fixed request; keep the executor's own failure reason."""
    try:
        implementation = ImplementationResult.model_validate(cast(StrictModel, result).model_dump())
    except (AttributeError, TypeError, ValueError) as error:
        raise LoopError("implementation result did not match the fixed current request") from error
    if implementation.context == context and implementation.status is not ExecutionStatus.COMPLETED:
        raise LoopError(f"executor reported failure: {implementation.detail or 'no detail'}")
    if (
        implementation.context != context
        or implementation.worktree.resolve() != worktree.resolve()
        or implementation.adopted_finding_ids != adopted_finding_ids
        or implementation.commit_sha is not None
    ):
        raise LoopError("implementation result did not match the fixed current request")
    return implementation


def _agent_name(target: PullRequestTarget, context: LoopContext, position: int, kind: str) -> str:
    prefix = "pr" if target.repository.value == "usaturn/maatlog-poc" else "pub"
    normalized_kind = "".join(char for char in kind.lower() if char.isalnum() or char in "-_") or "agent"
    run_tag = "".join(char.lower() for char in context.run_id if char.isalnum())[:4] or "run"
    name = f"{prefix}{target.number}-l{run_tag}r{position}-{normalized_kind}"
    return name[:32].rstrip("-_")
