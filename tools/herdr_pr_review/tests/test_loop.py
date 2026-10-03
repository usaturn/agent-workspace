from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Literal, cast

import pytest

from tools.herdr_pr_review.fake_herdr import FakeClock
from tools.herdr_pr_review.loop import GitPrPort, LoopPhaseDriver, LoopStorePort, run_loop
from tools.herdr_pr_review.loop_artifacts import build_review_manifest
from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.loop_models import (
    CleanupStatus,
    Disposition,
    EffectiveLoopSettings,
    ExecutionStatus,
    ImplementationResult,
    LoopContext,
    LoopError,
    LoopEvent,
    LoopPhase,
    LoopPlan,
    LoopStatus,
    LoopSummary,
    PlanFinding,
    PlanStatus,
    ReviewFinding,
    ReviewManifest,
    ReviewReceipt,
    ReviewStatus,
    SettingProvenance,
    VerificationCommandResult,
    VerificationResult,
)
from tools.herdr_pr_review.models import Clock, PullRequestTarget, Repository
from tools.herdr_pr_review.tests.finalization_fakes import FakeFinalizationGitHub

HEAD = "a" * 40


def _manifest(context: LoopContext, *, has_finding: bool) -> ReviewManifest:
    review_context = context.model_copy(update={"phase": LoopPhase.REVIEW})
    receipt = ReviewReceipt(
        review_id=f"review-{context.round_number}",
        slot_id="reviewer-1",
        model_id="model-a",
        status=ReviewStatus.COMPLETED,
        saved=True,
        cleanup_status=CleanupStatus.SUCCEEDED,
        context=review_context,
        path=Path(f"reviews/{context.round_number}.md"),
        sha256="b" * 64,
    )
    findings = (
        (
            ReviewFinding(
                id=f"finding-{context.round_number}",
                content="A reproducible issue",
                source=receipt.review_id,
            ),
        )
        if has_finding
        else ()
    )
    return build_review_manifest(
        context=review_context,
        status=ReviewStatus.COMPLETED,
        reviews=(receipt,),
        findings=findings,
    )


def _plan(
    context: LoopContext,
    manifest: ReviewManifest,
    *,
    settings: EffectiveLoopSettings,
    disposition: Disposition = Disposition.FIX,
) -> LoopPlan:
    findings: tuple[PlanFinding, ...] = ()
    if manifest.findings:
        original = disposition
        final = (
            Disposition.FIX
            if disposition is Disposition.HOLD and settings.hold_action == "fix"
            else Disposition.SKIP
            if disposition is Disposition.HOLD
            else disposition
        )
        is_fix = final is Disposition.FIX
        finding = manifest.findings[0]
        findings = (
            PlanFinding(
                id=finding.id,
                content=finding.content,
                source=finding.source,
                original_disposition=original,
                reason="Confirmed by source review",
                final_disposition=final,
                decision_reason="Apply configured policy",
                fix_approach="Correct the issue" if is_fix else None,
                change_targets=("src/module.py",) if is_fix else (),
                verification="Run focused tests" if is_fix else None,
                verification_argv=(("uv", "run", "pytest", "tests/test_module.py"),) if is_fix else (),
            ),
        )
    return LoopPlan(
        context=context.model_copy(update={"phase": LoopPhase.PLAN}),
        status=PlanStatus.COMPLETED,
        manifest_sha256=manifest.manifest_sha256,
        reviewed_review_ids=tuple(receipt.review_id for receipt in manifest.reviews),
        fixed_policy=cast(Literal["skip", "fix"], settings.hold_action),
        policy_source=settings.hold_action_provenance,
        spec_path=Path("docs_draft/superpowers/plan.md"),
        spec_sha256="c" * 64,
        findings=findings,
        cleanup_status=CleanupStatus.SUCCEEDED,
    )


class FakePhases:
    def __init__(
        self,
        *,
        disposition: Disposition = Disposition.FIX,
        fixes_before_resolved: int | None = None,
        fail_implementation: bool = False,
    ) -> None:
        self.disposition = disposition
        self.fixes_before_resolved = fixes_before_resolved
        self.fail_implementation = fail_implementation
        self.reviewed: list[int] = []
        self.started: list[Path] = []
        self.closed: list[LoopPhase] = []

    def review(self, context: LoopContext) -> ReviewManifest:
        self.reviewed.append(context.round_number)
        has_finding = self.fixes_before_resolved is None or len(self.started) < self.fixes_before_resolved
        return _manifest(context, has_finding=has_finding)

    def plan(self, context: LoopContext, manifest: ReviewManifest, settings: EffectiveLoopSettings) -> LoopPlan:
        return _plan(context, manifest, settings=settings, disposition=self.disposition)

    def implement(self, context: LoopContext, plan: LoopPlan, worktree: Path) -> ImplementationResult:
        self.started.append(worktree)
        adopted = tuple(finding.id for finding in plan.findings if finding.final_disposition is Disposition.FIX)
        return ImplementationResult(
            context=context,
            start_context=context,
            status=ExecutionStatus.FAILED if self.fail_implementation else ExecutionStatus.COMPLETED,
            worktree=worktree,
            adopted_finding_ids=adopted,
            changed_files=() if self.fail_implementation else ("src/module.py",),
            detail="worker failed before changing files" if self.fail_implementation else "",
        )

    def close_phase(self, context: LoopContext, phase: LoopPhase) -> None:
        del context
        self.closed.append(phase)


class FakeGit:
    def __init__(
        self,
        tmp_path: Path,
        *,
        mutate_during_verify: bool = False,
        fail_push: bool = False,
        stale_on_snapshot: int | None = None,
        repeat_tree: bool = False,
    ) -> None:
        self.tmp_path = tmp_path
        self.head = HEAD
        self.snapshot_calls = 0
        self.mutate_during_verify = mutate_during_verify
        self.fail_push = fail_push
        self.stale_on_snapshot = stale_on_snapshot
        self.repeat_tree = repeat_tree
        self.commits: list[str] = []
        self.pushes: list[str] = []
        self.comments: list[str] = []
        self.removed: list[Path] = []
        self._fingerprints: dict[Path, str] = {}
        self._inspected: set[Path] = set()
        self._paths: dict[Path, tuple[str, ...]] = {}
        self.default_paths: tuple[str, ...] = ("src/module.py",)

    @staticmethod
    def assert_snapshot_unchanged(expected: PullRequestSnapshot, actual: PullRequestSnapshot) -> None:
        if actual != expected:
            raise RuntimeError("stale head")

    def snapshot(self, target: PullRequestTarget) -> PullRequestSnapshot:
        self.snapshot_calls += 1
        head = "f" * 40 if self.snapshot_calls == self.stale_on_snapshot else self.head
        return PullRequestSnapshot(
            target=target,
            head_repository=target.repository.value,
            base_branch="main",
            head_branch="feature/issue-482",
            head_sha=head,
            state="OPEN",
        )

    def create_worktree(
        self, snapshot: PullRequestSnapshot, *, on_allocated: Callable[[Path], None] | None = None
    ) -> Path:
        path = self.tmp_path / f"worktree-{len(self._paths) + 1}"
        if on_allocated is not None:
            on_allocated(path)
        path.mkdir(parents=True)
        self._paths[path] = self.default_paths
        self._fingerprints[path] = "d" * 64 if self.repeat_tree else format(len(self._paths) + 13, "064x")
        assert snapshot.head_sha == self.head
        return path

    def changed_files(self, worktree: Path, *, base_sha: str) -> tuple[str, ...]:
        assert base_sha == HEAD or base_sha in self.commits
        self._inspected.add(worktree)
        return self._paths[worktree]

    @staticmethod
    def base_fingerprint(base_sha: str) -> str:
        return hashlib.sha256(f"reviewed-tree:{base_sha}".encode()).hexdigest()

    def fingerprint(self, worktree: Path, *, base_sha: str) -> str:
        # A fresh worktree still has the reviewed tree until the implementation diff is inspected.
        if worktree not in self._inspected:
            return self.base_fingerprint(base_sha)
        return self._fingerprints[worktree]

    def verify(
        self,
        worktree: Path,
        *,
        context: LoopContext,
        commands: tuple[tuple[str, ...], ...],
    ) -> VerificationResult:
        before = self.fingerprint(worktree, base_sha=context.head_sha)
        if self.mutate_during_verify:
            self._fingerprints[worktree] = "f" * 64
        return VerificationResult(
            context=context,
            status=ExecutionStatus.COMPLETED,
            checked_head_sha=context.head_sha,
            commands=tuple(" ".join(command) for command in commands),
            detail="focused checks passed",
            tree_fingerprint=before,
            command_results=tuple(
                VerificationCommandResult(argv=argv, returncode=0, stdout="", stderr="") for argv in commands
            ),
        )

    def commit(
        self,
        worktree: Path,
        *,
        base_sha: str,
        changed_files: tuple[str, ...],
        message: str,
        verified_fingerprint: str,
    ) -> str:
        del message, verified_fingerprint
        assert self.changed_files(worktree, base_sha=base_sha) == changed_files
        sha = chr(ord("b") + len(self.commits)) * 40
        self.commits.append(sha)
        return sha

    def push(self, snapshot: PullRequestSnapshot, *, commit_sha: str) -> None:
        if self.fail_push:
            raise RuntimeError("push rejected")
        assert snapshot.head_sha == self.head
        self.pushes.append(commit_sha)
        self.head = commit_sha

    def comment(self, target: PullRequestTarget, *, body: str) -> None:
        del target
        self.comments.append(body)

    def remove_worktree(self, worktree: Path) -> None:
        self.removed.append(worktree)

    def finalization_commands(self, snapshot: PullRequestSnapshot) -> tuple[tuple[str, ...], ...]:
        assert snapshot.head_sha == self.head
        return (("./scripts/ci/verify-devenv.sh",),)

    def assert_verification_head(self, worktree: Path, snapshot: PullRequestSnapshot) -> None:
        assert worktree in self._paths and snapshot.head_sha == self.head


class LaggyHeadGit(FakeGit):
    """Post-push snapshots keep returning the replaced head for `lag_reads` reads."""

    def __init__(self, tmp_path: Path, *, lag_reads: int) -> None:
        super().__init__(tmp_path)
        self.lag_reads = lag_reads
        self.post_push_reads = 0
        self._replaced_head = ""
        self._pushed = False

    def push(self, snapshot: PullRequestSnapshot, *, commit_sha: str) -> None:
        assert snapshot.head_sha == self.head
        self.pushes.append(commit_sha)
        self._replaced_head = self.head
        self.head = commit_sha
        self._pushed = True

    def snapshot(self, target: PullRequestTarget) -> PullRequestSnapshot:
        snapshot = super().snapshot(target)
        if self._pushed and self.post_push_reads < self.lag_reads:
            self.post_push_reads += 1
            return snapshot.model_copy(update={"head_sha": self._replaced_head})
        return snapshot


class _Lease:
    def __init__(self) -> None:
        self.owner_preserved = False
        self.released = False

    def preserve_owner(self) -> None:
        self.owner_preserved = True

    def release(self) -> None:
        self.released = True

    def __enter__(self) -> _Lease:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class FakeStore:
    def __init__(self, tmp_path: Path) -> None:
        self.main_root = tmp_path
        self.events: list[LoopEvent] = []
        self.summary: LoopSummary | None = None
        self.ledger: tuple[str, PullRequestTarget] | None = None
        self.lease: _Lease | None = None

    def acquire(self, target: PullRequestTarget) -> _Lease:
        del target
        self.lease = _Lease()
        return self.lease

    def begin_run(self, run_id: str, target: PullRequestTarget) -> None:
        self.ledger = (run_id, target)

    def append_event(self, run_id: str, event: LoopEvent) -> None:
        assert self.ledger is not None and run_id == self.ledger[0]
        self.events.append(event)

    def finish(self, summary: LoopSummary) -> None:
        self.summary = summary

    def validate_manifest(self, manifest: ReviewManifest) -> None:
        assert manifest.status is ReviewStatus.COMPLETED

    def validate_plan(
        self,
        plan: LoopPlan,
        *,
        context: LoopContext,
        settings: EffectiveLoopSettings,
        manifest: ReviewManifest,
    ) -> LoopPlan:
        from tools.herdr_pr_review.loop_models import validate_plan

        return validate_plan(plan, context=context, settings=settings, manifest=manifest)


def _run(
    tmp_path: Path,
    phases: FakePhases,
    *,
    max_iterations: int = 3,
    hold_action: str = "skip",
    git: FakeGit | None = None,
    clock: Clock | None = None,
) -> tuple[LoopSummary, FakePhases, FakeGit, FakeStore]:
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    settings = EffectiveLoopSettings(
        max_iterations=max_iterations,
        hold_action=hold_action,
        max_iterations_provenance=SettingProvenance.RUNTIME,
        hold_action_provenance=SettingProvenance.RUNTIME,
    )
    fake_git = git or FakeGit(tmp_path)
    store = FakeStore(tmp_path)
    summary = run_loop(
        target=target,
        settings=settings,
        phases=cast(LoopPhaseDriver, phases),
        git=cast(GitPrPort, fake_git),
        github=FakeFinalizationGitHub(fake_git.snapshot),
        store=cast(LoopStorePort, store),
        clock=clock,
    )
    return summary, phases, fake_git, store


def test_owned_phase_closure_failure_stops_the_loop_and_preserves_its_owner(tmp_path: Path) -> None:
    class ClosureFailurePhases(FakePhases):
        def close_phase(self, context: LoopContext, phase: LoopPhase) -> None:
            if phase is LoopPhase.REVIEW:
                raise LoopError("owned Herdr pane close failed")
            super().close_phase(context, phase)

    summary, phases, git, store = _run(tmp_path, ClosureFailurePhases())

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "operation_failed"
    assert phases.started == []
    assert git.commits == []
    assert store.lease is not None and store.lease.owner_preserved is True


def test_initial_review_with_no_fix_completes_without_starting_implementation(tmp_path: Path) -> None:
    summary, phases, git, _store = _run(tmp_path, FakePhases(fixes_before_resolved=0))

    assert summary.status is LoopStatus.COMPLETED
    assert summary.implementation_starts == 0
    assert summary.rounds_completed == 1
    assert phases.reviewed == [0]
    assert git.commits == []
    assert summary.final_review_completed is True


def test_hold_is_skipped_when_policy_says_skip(tmp_path: Path) -> None:
    summary, phases, git, _store = _run(tmp_path, FakePhases(disposition=Disposition.HOLD), hold_action="skip")

    assert summary.status is LoopStatus.COMPLETED
    assert summary.implementation_starts == 0
    assert phases.reviewed == [0]
    assert git.pushes == []
    assert summary.rounds[0].classifications[0].original_disposition is Disposition.HOLD
    assert summary.rounds[0].classifications[0].final_disposition is Disposition.SKIP


def test_hold_is_fixed_when_policy_says_fix(tmp_path: Path) -> None:
    summary, phases, git, _store = _run(
        tmp_path,
        FakePhases(disposition=Disposition.HOLD, fixes_before_resolved=1),
        hold_action="fix",
    )

    assert summary.status is LoopStatus.COMPLETED
    assert summary.implementation_starts == 1
    assert phases.reviewed == [0, 1]
    assert len(git.pushes) == 1
    assert summary.rounds[0].classifications[0].final_disposition is Disposition.FIX
    assert summary.rounds[0].native_fix_ids == ()
    assert summary.rounds[0].hold_fix_ids == ("finding-0",)
    assert summary.rounds[0].hold_fix_result == "applied"
    assert "holdFix: finding-0 (applied)" in git.comments[0]


@pytest.mark.parametrize(("maximum", "expected_reviews"), [(1, 2), (3, 4)])
def test_iteration_limit_counts_starts_and_still_runs_the_final_review(
    tmp_path: Path,
    maximum: int,
    expected_reviews: int,
) -> None:
    summary, phases, git, store = _run(tmp_path, FakePhases(), max_iterations=maximum)

    assert summary.status is LoopStatus.STOPPED
    assert summary.stop_reason == "max_iterations"
    assert summary.implementation_starts == maximum
    assert phases.reviewed == list(range(maximum + 1))
    assert len(git.pushes) == maximum
    assert summary.final_review_completed is True
    assert summary.rounds_completed == expected_reviews
    assert any(event.kind.value == "stopped" for event in store.events)


def test_implementation_start_is_counted_before_a_worker_failure(tmp_path: Path) -> None:
    summary, _phases, git, _store = _run(tmp_path, FakePhases(fail_implementation=True))

    assert summary.status is LoopStatus.FAILED
    assert summary.implementation_starts == 1
    assert git.commits == []
    assert git.pushes == []
    assert LoopPhase.IMPLEMENT not in _phases.closed


def test_verification_mutation_is_rejected_before_commit(tmp_path: Path) -> None:
    git = FakeGit(tmp_path, mutate_during_verify=True)
    summary, _phases, _git, _store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "source_tree_changed_after_verification"
    assert git.commits == []
    assert git.pushes == []


def test_no_diff_stops_before_commit_or_push(tmp_path: Path) -> None:
    git = FakeGit(tmp_path)
    git.default_paths = ()
    summary, _phases, _git, _store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "no_diff"
    assert git.commits == []
    assert git.pushes == []


def test_push_failure_is_not_retried_and_failed_worktree_is_preserved(tmp_path: Path) -> None:
    git = FakeGit(tmp_path, fail_push=True)
    summary, phases, _git, store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "push_failed"
    assert not git.pushes
    assert git.commits
    assert git.removed == []
    assert len(phases.started) == 1
    assert summary.retained_worktrees == tuple(phases.started)
    assert summary.rounds[0].push_succeeded is False
    assert any(event.kind.value == "push_failed" for event in store.events)


def test_comment_failure_after_push_does_not_retry_push(tmp_path: Path) -> None:
    class CommentFailureGit(FakeGit):
        def comment(self, target: PullRequestTarget, *, body: str) -> None:
            del target, body
            raise RuntimeError("comment failed")

    git = CommentFailureGit(tmp_path)
    summary, _phases, _git, store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert len(git.pushes) == 1
    assert git.commits
    assert git.removed == []
    assert summary.stop_reason == "comment_failed"
    assert summary.final_head_sha == git.head
    assert summary.final_review_completed is False
    assert summary.rounds[0].push_succeeded is True
    assert any(event.kind.value == "comment_failed" for event in store.events)


def test_worker_must_adopt_exact_fix_ids_and_report_the_actual_worktree(tmp_path: Path) -> None:
    class WrongWorker(FakePhases):
        def implement(self, context: LoopContext, plan: LoopPlan, worktree: Path) -> ImplementationResult:
            self.started.append(worktree)
            return ImplementationResult(
                context=context,
                start_context=context,
                status=ExecutionStatus.COMPLETED,
                worktree=worktree / "elsewhere",
                adopted_finding_ids=("foreign-finding",),
                changed_files=("src/module.py",),
            )

    git = FakeGit(tmp_path)
    summary, _phases, _git, _store = _run(tmp_path, WrongWorker(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "implementation_result_mismatch"
    assert git.commits == []
    assert git.pushes == []
    assert LoopPhase.IMPLEMENT not in _phases.closed


@pytest.mark.parametrize(
    "changed",
    [
        pytest.param(("./src/module.py",), id="leading-dot-element"),
        pytest.param(("src//module.py",), id="empty-element"),
        pytest.param(("src/module.py/",), id="trailing-slash"),
        pytest.param((".git/config",), id="git-metadata"),
        pytest.param((".",), id="dot"),
        pytest.param(("src/module.py", "src/module.py"), id="duplicate"),
    ],
)
def test_reported_changed_files_outside_the_path_rule_stop_before_commit(
    tmp_path: Path, changed: tuple[str, ...]
) -> None:
    class UnvalidatedWorker(FakePhases):
        def implement(self, context: LoopContext, plan: LoopPlan, worktree: Path) -> ImplementationResult:
            self.started.append(worktree)
            # model_construct skips validation, as a faulty phase driver could; run_loop must validate again.
            return ImplementationResult.model_construct(
                context=context,
                start_context=context,
                status=ExecutionStatus.COMPLETED,
                worktree=worktree,
                adopted_finding_ids=tuple(
                    finding.id for finding in plan.findings if finding.final_disposition is Disposition.FIX
                ),
                changed_files=changed,
                detail="",
            )

    git = FakeGit(tmp_path)
    git.default_paths = changed
    summary, _phases, _git, _store = _run(tmp_path, UnvalidatedWorker(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "malformed_implementation"
    assert git.commits == []
    assert git.pushes == []


class DirectoryTargetPhases(FakePhases):
    """Plans each Fix finding against the src/ directory instead of a single file."""

    def plan(self, context: LoopContext, manifest: ReviewManifest, settings: EffectiveLoopSettings) -> LoopPlan:
        plan = super().plan(context, manifest, settings)
        findings = tuple(
            finding.model_copy(update={"change_targets": ("src/",)})
            if finding.final_disposition is Disposition.FIX
            else finding
            for finding in plan.findings
        )
        return plan.model_copy(update={"findings": findings})


def test_directory_change_target_admits_changes_beneath_it(tmp_path: Path) -> None:
    summary, _phases, git, _store = _run(tmp_path, DirectoryTargetPhases(fixes_before_resolved=1))

    assert summary.status is LoopStatus.COMPLETED
    assert summary.implementation_starts == 1
    assert len(git.commits) == 1
    assert len(git.pushes) == 1


def test_report_that_omits_an_actual_change_stops_as_changed_files_mismatch(tmp_path: Path) -> None:
    git = FakeGit(tmp_path)
    git.default_paths = ("src/module.py", "src/unreported.py")
    summary, _phases, _git, _store = _run(tmp_path, DirectoryTargetPhases(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "changed_files_mismatch"
    assert git.commits == []
    assert git.pushes == []


@pytest.mark.parametrize("stale_call", [2, 3])
def test_external_head_change_before_implementation_or_commit_stops_without_push(
    tmp_path: Path, stale_call: int
) -> None:
    git = FakeGit(tmp_path, stale_on_snapshot=stale_call)
    summary, phases, _git, _store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "stale_head"
    assert git.pushes == []
    assert summary.implementation_starts == (0 if stale_call == 2 else 1)
    assert git.commits == []
    assert len(phases.reviewed) == 1


def test_cyclic_source_tree_stops_before_a_second_commit(tmp_path: Path) -> None:
    git = FakeGit(tmp_path, repeat_tree=True)
    summary, phases, _git, _store = _run(tmp_path, FakePhases(), max_iterations=3, git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "cyclic_tree"
    assert summary.implementation_starts == 2
    assert len(phases.reviewed) == 2
    assert len(git.commits) == 1
    assert len(git.pushes) == 1
    assert len(summary.rounds) == 2


def test_malformed_plan_is_rejected_before_any_implementation(tmp_path: Path) -> None:
    class MalformedPlanPhases(FakePhases):
        def plan(self, context: LoopContext, manifest: ReviewManifest, settings: EffectiveLoopSettings) -> LoopPlan:
            plan = super().plan(context, manifest, settings)
            return plan.model_copy(update={"manifest_sha256": "0" * 64})

    summary, phases, git, _store = _run(tmp_path, MalformedPlanPhases())

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "malformed_plan"
    assert summary.implementation_starts == 0
    assert phases.started == []
    assert git.pushes == []
    assert LoopPhase.PLAN not in phases.closed


def test_terminal_no_fix_round_refreshes_pr_head_before_reporting_completion(tmp_path: Path) -> None:
    git = FakeGit(tmp_path, stale_on_snapshot=2)
    summary, _phases, _git, _store = _run(tmp_path, FakePhases(fixes_before_resolved=0), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "stale_head"
    assert summary.final_head_sha == "f" * 40


def test_partial_worktree_allocation_is_durable_when_creation_fails(tmp_path: Path) -> None:
    class PartialWorktreeGit(FakeGit):
        def create_worktree(
            self, snapshot: PullRequestSnapshot, *, on_allocated: Callable[[Path], None] | None = None
        ) -> Path:
            del snapshot
            path = self.tmp_path / "partial-worktree"
            path.mkdir(parents=True)
            if on_allocated is not None:
                on_allocated(path)
            raise RuntimeError("git worktree add failed after allocation")

    git = PartialWorktreeGit(tmp_path)
    phases = FakePhases(fixes_before_resolved=1)
    summary, _phases, _git, store = _run(tmp_path, phases, git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.retained_worktrees == (tmp_path / "partial-worktree",)
    allocation = [event for event in store.events if event.kind.value == "worktree_allocated"]
    assert len(allocation) == 1
    assert allocation[0].detail == str(tmp_path / "partial-worktree")


def test_postpush_head_mismatch_records_observed_sha_without_comment_or_retry(tmp_path: Path) -> None:
    class AdvancedAfterPushGit(FakeGit):
        def push(self, snapshot: PullRequestSnapshot, *, commit_sha: str) -> None:
            assert snapshot.head_sha == self.head
            self.pushes.append(commit_sha)
            self.head = "f" * 40

    git = AdvancedAfterPushGit(tmp_path)
    summary, _phases, _git, _store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "pushed_head_mismatch"
    assert summary.final_head_sha == "f" * 40
    assert summary.rounds[0].head_sha_after == "f" * 40
    assert git.comments == []
    assert len(git.pushes) == 1


def test_postpush_head_confirmation_retries_a_stale_read_until_the_push_is_visible(
    tmp_path: Path,
) -> None:
    git = LaggyHeadGit(tmp_path, lag_reads=2)
    clock = FakeClock()
    summary, _phases, _git, _store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git, clock=clock)

    assert summary.status is LoopStatus.COMPLETED
    assert len(git.pushes) == 1
    assert clock.monotonic() == 1.0


def test_postpush_head_confirmation_gives_up_when_the_head_stays_stale(tmp_path: Path) -> None:
    git = LaggyHeadGit(tmp_path, lag_reads=1_000_000)
    clock = FakeClock()
    summary, _phases, _git, _store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git, clock=clock)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "pushed_head_mismatch"
    assert summary.final_head_sha == HEAD
    assert summary.rounds[0].head_sha_after == HEAD
    assert len(git.pushes) == 1
    assert clock.monotonic() == 15.0


def test_limit_termination_refreshes_pr_head_after_final_review(tmp_path: Path) -> None:
    git = FakeGit(tmp_path, stale_on_snapshot=6)
    summary, phases, _git, _store = _run(tmp_path, FakePhases(), max_iterations=1, git=git)

    assert phases.reviewed == [0, 1]
    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "stale_head"
    assert summary.final_head_sha == "f" * 40


def test_worktree_cleanup_failure_keeps_the_result_and_preserves_the_owner(tmp_path: Path) -> None:
    class CleanupFailureGit(FakeGit):
        def remove_worktree(self, worktree: Path) -> None:
            del worktree
            raise RuntimeError("worktree still dirty")

    git = CleanupFailureGit(tmp_path)
    summary, _phases, _git, store = _run(tmp_path, FakePhases(fixes_before_resolved=1), git=git)

    assert summary.status is LoopStatus.COMPLETED
    assert summary.stop_reason == "no_actionable_fixes"
    assert summary.retained_worktrees == (tmp_path / "worktree-1", tmp_path / "worktree-2")
    assert "worktree cleanup failed" in summary.detail
    assert store.lease is not None and store.lease.owner_preserved is True
    cleanup_failures = [event for event in store.events if event.kind.value == "worktree_cleanup_failed"]
    assert len(cleanup_failures) == 2
    assert "worktree still dirty" in cleanup_failures[0].detail
    assert not any(event.kind.value == "failed" for event in store.events)


def test_worktree_cleanup_failure_is_isolated_per_worktree(tmp_path: Path) -> None:
    class PartialCleanupFailureGit(FakeGit):
        def remove_worktree(self, worktree: Path) -> None:
            if worktree.name == "worktree-1":
                raise RuntimeError("stuck")
            super().remove_worktree(worktree)

    git = PartialCleanupFailureGit(tmp_path)
    summary, _phases, git, store = _run(tmp_path, FakePhases(fixes_before_resolved=2), git=git)

    assert summary.status is LoopStatus.COMPLETED
    assert git.removed == [tmp_path / "worktree-2", tmp_path / "worktree-3"]
    assert summary.retained_worktrees == (tmp_path / "worktree-1",)
    assert sum(event.kind.value == "worktree_cleanup_failed" for event in store.events) == 1
    assert sum(event.kind.value == "worktree_cleaned" for event in store.events) == 2


def _settings(hold_action: str = "skip") -> EffectiveLoopSettings:
    return EffectiveLoopSettings(
        max_iterations=3,
        hold_action=hold_action,
        max_iterations_provenance=SettingProvenance.BUILTIN,
        hold_action_provenance=SettingProvenance.RUNTIME,
    )


def test_multiline_worker_error_is_persisted_as_one_failed_event_line(tmp_path: Path) -> None:
    class MultilineFailurePhases(FakePhases):
        def plan(self, context: LoopContext, manifest: ReviewManifest, settings: EffectiveLoopSettings) -> LoopPlan:
            raise LoopError("plan-complete rejected\n  Fix finding F1 has an incomplete implementation plan\x1b[0m")

    summary, _phases, _git, store = _run(tmp_path, MultilineFailurePhases())

    assert summary.status is LoopStatus.FAILED
    failed = [event for event in store.events if event.kind.value == "failed"]
    assert len(failed) == 1
    assert failed[0].detail.startswith("operation_failed: plan-complete rejected Fix finding F1")
    assert all(ord(char) >= 32 for char in failed[0].detail)


def test_failure_before_the_run_ledger_releases_the_owner_instead_of_preserving_it(tmp_path: Path) -> None:
    class UnavailableGit(FakeGit):
        def snapshot(self, target: PullRequestTarget) -> PullRequestSnapshot:
            raise RuntimeError("gh pr view failed transiently")

    store = FakeStore(tmp_path)
    with pytest.raises(RuntimeError, match="transiently"):
        run_loop(
            target=PullRequestTarget(repository=Repository.PARENT, number=482),
            settings=_settings(),
            phases=cast(LoopPhaseDriver, FakePhases()),
            git=cast(GitPrPort, UnavailableGit(tmp_path)),
            github=FakeFinalizationGitHub(UnavailableGit(tmp_path).snapshot),
            store=cast(LoopStorePort, store),
        )

    assert store.lease is not None
    assert store.lease.released is True
    assert store.lease.owner_preserved is False
    assert store.ledger is None


def test_run_start_records_effective_settings_and_provenance_in_the_ledger(tmp_path: Path) -> None:
    summary, _phases, _git, store = _run(tmp_path, FakePhases(fixes_before_resolved=0), hold_action="fix")

    assert summary.status is LoopStatus.COMPLETED
    started = store.events[0]
    assert started.kind.value == "run_started"
    assert started.hold_action == "fix"
    assert started.policy_source is SettingProvenance.RUNTIME
    assert "max_iterations=3 (runtime)" in started.detail
    assert "hold_action=fix (runtime)" in started.detail


def test_implementation_that_reverts_to_the_reviewed_round_zero_tree_is_cyclic(tmp_path: Path) -> None:
    class RevertingGit(FakeGit):
        def create_worktree(
            self, snapshot: PullRequestSnapshot, *, on_allocated: Callable[[Path], None] | None = None
        ) -> Path:
            path = super().create_worktree(snapshot, on_allocated=on_allocated)
            if len(self._paths) == 2:
                self._fingerprints[path] = self.base_fingerprint(HEAD)
            return path

    git = RevertingGit(tmp_path)
    summary, _phases, _git, _store = _run(tmp_path, FakePhases(), git=git)

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "cyclic_tree"
    assert len(git.pushes) == 1


def test_failed_review_manifest_stops_with_its_recorded_reason(tmp_path: Path) -> None:
    class FailedReviewPhases(FakePhases):
        def review(self, context: LoopContext) -> ReviewManifest:
            self.reviewed.append(context.round_number)
            return build_review_manifest(
                context=context,
                status=ReviewStatus.FAILED,
                reviews=(),
                findings=(),
                failure_detail="reviewer-2: reviewer model IDs are not distinct",
            )

    summary, _phases, _git, _store = _run(tmp_path, FailedReviewPhases())

    assert summary.status is LoopStatus.FAILED
    assert summary.stop_reason == "review_failed"
    assert "reviewer model IDs are not distinct" in summary.detail


def test_later_round_failure_removes_reflected_worktrees_and_keeps_only_the_failed_one(tmp_path: Path) -> None:
    class SecondPushFailsGit(FakeGit):
        def push(self, snapshot: PullRequestSnapshot, *, commit_sha: str) -> None:
            if self.pushes:
                raise RuntimeError("push rejected")
            super().push(snapshot, commit_sha=commit_sha)

    git = SecondPushFailsGit(tmp_path)
    summary, _phases, _git, _store = _run(tmp_path, FakePhases(), git=git)

    assert summary.status is LoopStatus.FAILED
    assert git.removed == [tmp_path / "worktree-1"]
    assert summary.retained_worktrees == (tmp_path / "worktree-2",)
