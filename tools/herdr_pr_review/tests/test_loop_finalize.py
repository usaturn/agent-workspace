"""Finalization ordering and durable partial outcomes, with external effects isolated."""

import json
import os
import re
import signal
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal

import pytest

from tools.herdr_pr_review.loop import run_loop
from tools.herdr_pr_review.loop_finalize_models import (
    FinalizationStepStatus,
    IssueReference,
    IssueSnapshot,
    IssueUpdateReceipt,
    MergeReadiness,
)
from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.loop_models import (
    Disposition,
    LoopContext,
    LoopEvent,
    LoopPhase,
    LoopStatus,
    LoopSummary,
    VerificationResult,
    resolve_loop_settings,
)
from tools.herdr_pr_review.models import LoopSettings, PullRequestTarget, Repository
from tools.herdr_pr_review.tests.finalization_fakes import FakeFinalizationGitHub
from tools.herdr_pr_review.tests.test_loop import FakeGit, FakePhases, FakeStore

TARGET = PullRequestTarget(repository=Repository.PARENT, number=482)


def execute(tmp_path: Path, *, phases: FakePhases | None = None, git: FakeGit | None = None):  # noqa: ANN201
    git = git or FakeGit(tmp_path)
    store = FakeStore(tmp_path)
    github = FakeFinalizationGitHub(git.snapshot)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=phases or FakePhases(fixes_before_resolved=0),
        git=git,
        store=store,
        github=github,
    )
    return summary, git, store, github


@pytest.mark.parametrize("repairs", [0, 1])
def test_clean_final_review_merges_only_after_durable_start_comment_and_exact_head_verification(
    tmp_path: Path, repairs: int
) -> None:
    summary, git, store, github = execute(tmp_path, phases=FakePhases(fixes_before_resolved=repairs))
    assert summary.status is LoopStatus.COMPLETED
    assert summary.finalization is not None
    assert summary.finalization.merge_status is FinalizationStepStatus.SUCCEEDED
    assert github.merged[TARGET] == summary.finalization.merge_sha == "e" * 40
    assert summary.finalization.reviewed_head_sha == git.head
    assert summary.implementation_starts == repairs
    assert github.merge_writes == 1
    assert summary.finalization.verification_commands == (("./scripts/ci/verify-devenv.sh",),)
    assert summary.finalization.verification_results[0].returncode == 0
    assert "actionable=0" in git.comments[-2]
    assert "merge=pending" in git.comments[-2]
    assert "merge=succeeded" in git.comments[-1]
    assert store.summary == summary
    events = [event for event in store.events if event.finalization is not None]
    assert events[0].finalization is not None and events[0].finalization_request is not None
    assert events[0].finalization.merge_status is FinalizationStepStatus.NOT_STARTED
    assert events[0].finalization_request.review_completed is True
    results = tuple(event.finalization for event in events if event.finalization is not None)
    assert any(result.comment_status is FinalizationStepStatus.PENDING for result in results)
    merge_index = next(
        i for i, result in enumerate(results) if result.merge_status is FinalizationStepStatus.SUCCEEDED
    )
    assert all(result.verification_status is FinalizationStepStatus.SUCCEEDED for result in results[merge_index:])
    assert store.lease is not None and not store.lease.owner_preserved


def test_skip_policy_finalizes_but_remaining_hold_fix_and_cap_do_not(tmp_path: Path) -> None:
    skipped, _git, _store, github = execute(tmp_path / "skip", phases=FakePhases(disposition=Disposition.HOLD))
    assert skipped.status is LoopStatus.COMPLETED and github.merge_writes == 1
    for policy in ("fix", "skip"):
        root = tmp_path / f"limit-{policy}"
        root.mkdir(exist_ok=True)
        git = FakeGit(root)
        remote = FakeFinalizationGitHub(git.snapshot)
        summary = run_loop(
            target=TARGET,
            settings=resolve_loop_settings(LoopSettings(max_iterations=1, hold_action=policy)),
            phases=FakePhases(disposition=Disposition.HOLD if policy == "fix" else Disposition.FIX),
            git=git,
            github=remote,
            store=FakeStore(root),
        )
        assert summary.status is LoopStatus.STOPPED
        assert summary.finalization is None and remote.merge_writes == 0


@pytest.mark.parametrize("failure", ["initial-comment", "verification", "merge", "issue", "final-comment"])
def test_failure_boundaries_preserve_actual_partial_completion(tmp_path: Path, failure: str) -> None:
    class FailingGit(FakeGit):
        def comment(self, target: PullRequestTarget, *, body: str) -> None:
            if failure == "initial-comment" or (failure == "final-comment" and self.comments):
                raise RuntimeError("comment unavailable")
            super().comment(target, body=body)

        def verify(
            self, worktree: Path, *, context: LoopContext, commands: tuple[tuple[str, ...], ...]
        ) -> VerificationResult:
            result = super().verify(worktree, context=context, commands=commands)
            if failure == "verification":
                from tools.herdr_pr_review.loop_models import ExecutionStatus

                return result.model_copy(update={"status": ExecutionStatus.FAILED})
            return result

    git, store = FailingGit(tmp_path), FakeStore(tmp_path)
    github = FakeFinalizationGitHub(git.snapshot)
    reference = IssueReference(
        repository="usaturn/maatlog-poc", number=533, url="https://github.com/usaturn/maatlog-poc/issues/533"
    )
    github.issues[reference] = IssueSnapshot(
        reference=reference, state="OPEN", body="- [x] Acceptance", open_child_count=0
    )
    github.fail_merge = failure == "merge"
    github.fail_issue = reference if failure == "issue" else None
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=store,
    )
    assert summary.status is LoopStatus.FAILED
    assert summary.finalization is not None
    assert github.merge_writes == (1 if failure in {"issue", "final-comment"} else 0)
    if failure == "issue":
        assert summary.finalization.issues[0].comment_status is FinalizationStepStatus.FAILED
    if failure == "final-comment":
        assert summary.finalization.final_comment_status is FinalizationStepStatus.UNKNOWN
        assert summary.finalization.issues[0].state == "CLOSED"
    assert store.summary == summary
    assert store.lease is not None and store.lease.owner_preserved


def test_stale_terminal_review_never_finalizes(tmp_path: Path) -> None:
    summary, _git, _store, github = execute(tmp_path, git=FakeGit(tmp_path, stale_on_snapshot=2))
    assert summary.status is LoopStatus.FAILED
    assert summary.finalization is None and github.merge_writes == 0


def test_a_lost_merge_response_is_reconciled_without_repeating_the_merge(tmp_path: Path) -> None:
    from tools.herdr_pr_review.loop_github import GitHubFinalizationError

    class LostResponse(FakeFinalizationGitHub):
        def merge(
            self,
            target: PullRequestTarget,
            *,
            expected_head_sha: str,
            expected_snapshot: PullRequestSnapshot | None = None,
        ) -> str:
            super().merge(target, expected_head_sha=expected_head_sha, expected_snapshot=expected_snapshot)
            raise GitHubFinalizationError("response lost", status=FinalizationStepStatus.UNKNOWN)

    git, store = FakeGit(tmp_path), FakeStore(tmp_path)
    github = LostResponse(git.snapshot)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=store,
    )
    assert summary.status is LoopStatus.COMPLETED
    assert summary.finalization is not None
    assert github.merge_writes == 1 and summary.finalization.merge_sha == "e" * 40


def test_failed_checkpoint_after_remote_merge_prevents_issue_and_comment_writes(tmp_path: Path) -> None:
    class LostSave(FakeStore):
        def append_event(self, run_id: str, event: LoopEvent) -> None:
            if event.finalization is not None and event.finalization.merge_status is FinalizationStepStatus.SUCCEEDED:
                raise RuntimeError("disk failed after remote merge")
            super().append_event(run_id, event)

    git, store = FakeGit(tmp_path), LostSave(tmp_path)
    github = FakeFinalizationGitHub(git.snapshot)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=store,
    )
    assert summary.status is LoopStatus.FAILED
    assert github.merge_writes == 1
    assert len(git.comments) == 1  # only the initial pending comment, never an effect after lost durability
    assert summary.finalization is not None
    assert summary.finalization.merge_status is FinalizationStepStatus.SUCCEEDED


def test_explicit_recovery_creates_new_run_and_skips_confirmed_merge_and_issue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario

    # Use real durable artifacts, not a fabricated review_completed Boolean.
    _status, prior, _scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    before = old_store.ledger_path(prior.context.run_id).read_bytes()
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    store = create_store(old_store.main_root)
    github = FakeFinalizationGitHub(git.snapshot)
    github.merged[target] = "e" * 40
    pushes = len(git.pushes)
    recovered = resume_finalization(run_id=prior.context.run_id, target=target, git=git, github=github, store=store)
    assert recovered.status is LoopStatus.COMPLETED
    assert recovered.context.run_id != prior.context.run_id
    assert recovered.previous_run_id == prior.context.run_id
    assert github.merge_writes == 0 and len(git.pushes) == pushes
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == before
    assert store.load_run(recovered.context.run_id).summary == recovered


def test_recovery_rejects_an_unreviewed_head_or_wrong_target_before_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_models import LoopError
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    _status, prior, _scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    store = create_store(old_store.main_root)
    github = FakeFinalizationGitHub(git.snapshot)
    wrong = target.model_copy(update={"repository": Repository.PUBLIC})
    with pytest.raises(LoopError):
        resume_finalization(run_id=prior.context.run_id, target=wrong, git=git, github=github, store=store)

    class Changed(FakeFinalizationGitHub):
        def readiness(self, target: PullRequestTarget) -> MergeReadiness:
            result = super().readiness(target)
            return result.model_copy(update={"snapshot": result.snapshot.model_copy(update={"head_sha": "f" * 40})})

    changed = Changed(git.snapshot)
    with pytest.raises(LoopError):
        resume_finalization(run_id=prior.context.run_id, target=target, git=git, github=changed, store=store)
    assert not github.merge_writes and not changed.merge_writes
    owner_root = store.common_dir / "herdr-pr-review" / "locks"
    assert not tuple(owner_root.glob("*.owner.json"))  # no new run or resource existed to retain
    github.merged[target] = "e" * 40
    valid = resume_finalization(run_id=prior.context.run_id, target=target, git=git, github=github, store=store)
    assert valid.status is LoopStatus.COMPLETED


def test_confirmed_recovery_does_not_rewrite_a_successful_final_comment(tmp_path: Path) -> None:
    from tools.herdr_pr_review.loop_finalize import finalize_loop
    from tools.herdr_pr_review.loop_finalize_models import FinalizationRequest

    summary, git, _store, github = execute(tmp_path)
    request = FinalizationRequest(
        target=TARGET,
        reviewed_snapshot=git.snapshot(TARGET),
        review_completed=True,
        final_classifications=(),
        fixes_made=False,
    )
    before = len(git.comments)
    result = finalize_loop(
        request,
        github=github,
        git=git,
        checkpoint=lambda _request, _result: None,
        context=summary.context,
        previous=summary.finalization,
    )
    assert result.merge_status is FinalizationStepStatus.SUCCEEDED
    assert len(git.comments) == before  # not even an identical successful write is repeated


def test_failed_remote_read_during_recovery_is_not_reported_as_full_success(tmp_path: Path) -> None:
    from tools.herdr_pr_review.loop_finalize import finalization_succeeded, finalize_loop
    from tools.herdr_pr_review.loop_finalize_models import FinalizationRequest
    from tools.herdr_pr_review.loop_github import GitHubFinalizationError

    summary, git, _store, _github = execute(tmp_path)

    class Unreadable(FakeFinalizationGitHub):
        def readiness(self, target: PullRequestTarget) -> MergeReadiness:
            raise GitHubFinalizationError("remote identity unavailable")

    request = FinalizationRequest(
        target=TARGET,
        reviewed_snapshot=git.snapshot(TARGET),
        review_completed=True,
        final_classifications=(),
        fixes_made=False,
    )
    result = finalize_loop(
        request,
        github=Unreadable(git.snapshot),
        git=git,
        checkpoint=lambda _request, _result: None,
        context=summary.context,
        previous=summary.finalization,
    )
    assert not finalization_succeeded(result)
    assert result.merge_sha == "e" * 40  # preserve confirmed history, expose new read failure separately
    assert result.readiness_status is FinalizationStepStatus.FAILED


def test_checkpoint_failure_on_allocation_never_publishes_another_comment(tmp_path: Path) -> None:
    class OnceFailedSave(FakeStore):
        failed = False

        def append_event(self, run_id: str, event: LoopEvent) -> None:
            if not self.failed and event.finalization is not None and event.finalization.retained_worktrees:
                self.failed = True
                raise RuntimeError("allocation checkpoint lost")
            super().append_event(run_id, event)

    git, store = FakeGit(tmp_path), OnceFailedSave(tmp_path)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=FakeFinalizationGitHub(git.snapshot),
        store=store,
    )
    assert summary.status is LoopStatus.FAILED
    assert len(git.comments) == 1
    assert summary.stop_reason == "finalization_persistence_failed"


def test_local_verification_failure_retains_command_evidence_in_summary(tmp_path: Path) -> None:
    class FailedGit(FakeGit):
        def verify(
            self, worktree: Path, *, context: LoopContext, commands: tuple[tuple[str, ...], ...]
        ) -> VerificationResult:
            from tools.herdr_pr_review.loop_models import ExecutionStatus

            result = super().verify(worktree, context=context, commands=commands)
            command = result.command_results[0].model_copy(update={"returncode": 9, "stderr": "final check failed"})
            return result.model_copy(update={"status": ExecutionStatus.FAILED, "command_results": (command,)})

    summary, _git, _store, github = execute(tmp_path, git=FailedGit(tmp_path))
    assert summary.status is LoopStatus.FAILED and github.merge_writes == 0
    assert summary.finalization is not None
    assert summary.finalization.verification_results[0].returncode == 9
    assert summary.finalization.verification_results[0].stderr == "final check failed"


def test_multiple_issue_results_preserve_previous_and_new_state_and_conservative_assessment(tmp_path: Path) -> None:
    git, store = FakeGit(tmp_path), FakeStore(tmp_path)
    github = FakeFinalizationGitHub(git.snapshot)
    cases: list[tuple[int, Literal["OPEN", "CLOSED"], str]] = [
        (1, "OPEN", "- [x] Done"),
        (2, "OPEN", "- [ ] Remaining"),
        (3, "CLOSED", "- [ ] Still declared"),
    ]
    for number, state, body in cases:
        ref = IssueReference(
            repository="other/project", number=number, url=f"https://github.com/other/project/issues/{number}"
        )
        github.issues[ref] = IssueSnapshot(reference=ref, state=state, body=body, open_child_count=0)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=store,
    )
    assert summary.status is LoopStatus.COMPLETED
    assert summary.finalization is not None
    issues = summary.finalization.issues
    assert [(i.previous_state, i.state) for i in issues] == [
        ("OPEN", "CLOSED"),
        ("OPEN", "OPEN"),
        ("CLOSED", "CLOSED"),
    ]
    assert issues[1].assessment is not None and issues[2].assessment is not None
    assert issues[1].assessment.close_eligible is False and issues[2].assessment.close_eligible is False
    assert "unchecked" in github.comments[issues[2].reference]


def test_premerge_issue_snapshot_survives_closing_keyword_automation(tmp_path: Path) -> None:
    ref = IssueReference(repository="other/project", number=1, url="https://github.com/other/project/issues/1")

    class ClosingAutomation(FakeFinalizationGitHub):
        def merge(
            self,
            target: PullRequestTarget,
            *,
            expected_head_sha: str,
            expected_snapshot: PullRequestSnapshot | None = None,
        ) -> str:
            merged = super().merge(target, expected_head_sha=expected_head_sha, expected_snapshot=expected_snapshot)
            self.issues[ref] = self.issues[ref].model_copy(update={"state": "CLOSED"})
            return merged

    git, store = FakeGit(tmp_path), FakeStore(tmp_path)
    github = ClosingAutomation(git.snapshot)
    github.issues[ref] = IssueSnapshot(
        reference=ref, state="OPEN", body="- [ ] Declared follow-up", open_child_count=0
    )
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=store,
    )
    assert summary.status is LoopStatus.COMPLETED and summary.finalization is not None
    (issue,) = summary.finalization.issues
    assert issue.previous_state == "OPEN" and issue.state == "CLOSED"
    assert issue.snapshot is not None and issue.snapshot.state == "OPEN"
    assert issue.assessment is not None and not issue.assessment.close_eligible
    assert "unchecked" in github.comments[ref]  # auto closure is never a completeness claim


def test_durable_intents_and_step_results_precede_every_remote_effect_under_lease(tmp_path: Path) -> None:
    trace: list[str] = []

    class Journal(FakeStore):
        def append_event(self, run_id: str, event: LoopEvent) -> None:
            super().append_event(run_id, event)
            if event.kind.value == "finalization_started":
                trace.append("start")

        def finish(self, summary: LoopSummary) -> None:
            assert self.lease is not None and not self.lease.released
            trace.append("finish")
            super().finish(summary)

    store = Journal(tmp_path)

    def latest():  # noqa: ANN202
        assert store.lease is not None and not store.lease.released
        return next(event.finalization for event in reversed(store.events) if event.finalization is not None)

    class OrderedGit(FakeGit):
        def comment(self, target: PullRequestTarget, *, body: str) -> None:
            stage = latest()
            assert stage is not None
            if not self.comments:
                assert stage.comment_status is FinalizationStepStatus.PENDING
                trace.append("pending-comment")
            else:
                assert stage.merge_status is FinalizationStepStatus.SUCCEEDED
                assert stage.issues[0].comment_status is FinalizationStepStatus.SUCCEEDED
                assert stage.final_comment_status is FinalizationStepStatus.PENDING
                trace.append("final-comment")
            super().comment(target, body=body)

        def verify(
            self, worktree: Path, *, context: LoopContext, commands: tuple[tuple[str, ...], ...]
        ) -> VerificationResult:
            stage = latest()
            assert stage is not None and stage.comment_status is FinalizationStepStatus.SUCCEEDED
            assert stage.verification_status is FinalizationStepStatus.PENDING
            assert stage.links_status is FinalizationStepStatus.SUCCEEDED
            assert context.head_sha == self.head
            trace.append("verify")
            return super().verify(worktree, context=context, commands=commands)

    class OrderedRemote(FakeFinalizationGitHub):
        def merge(
            self,
            target: PullRequestTarget,
            *,
            expected_head_sha: str,
            expected_snapshot: PullRequestSnapshot | None = None,
        ) -> str:
            stage = latest()
            assert stage is not None and stage.verification_status is FinalizationStepStatus.SUCCEEDED
            assert stage.merge_status is FinalizationStepStatus.PENDING
            trace.append("merge")
            return super().merge(target, expected_head_sha=expected_head_sha, expected_snapshot=expected_snapshot)

        def update_issue(self, reference: IssueReference, *, body: str, close: bool) -> IssueUpdateReceipt:
            stage = latest()
            assert stage is not None and stage.merge_status is FinalizationStepStatus.SUCCEEDED
            assert stage.issues[0].comment_status is FinalizationStepStatus.PENDING
            trace.append("issue")
            return super().update_issue(reference, body=body, close=close)

    git = OrderedGit(tmp_path)
    github = OrderedRemote(git.snapshot)
    ref = IssueReference(repository="other/project", number=1, url="https://github.com/other/project/issues/1")
    github.issues[ref] = IssueSnapshot(reference=ref, state="OPEN", body="- [ ] Acceptance", open_child_count=0)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=store,
    )
    assert summary.status is LoopStatus.COMPLETED
    assert trace == ["start", "pending-comment", "verify", "merge", "issue", "final-comment", "finish"]


def test_finalization_start_and_pending_comment_include_the_successful_fix_push_history(tmp_path: Path) -> None:
    summary, git, store, _github = execute(tmp_path, phases=FakePhases(fixes_before_resolved=1))
    assert summary.status is LoopStatus.COMPLETED
    start = next(event for event in store.events if event.kind.value == "finalization_started")
    assert start.finalization_request is not None
    (fix,) = start.finalization_request.fix_history
    assert fix.commit_sha == git.pushes[0] == "b" * 40
    assert fix.native_fix_ids == ("finding-0",) and not fix.hold_fix_ids
    assert "finding-0" in git.comments[-2] and git.pushes[0] in git.comments[-2]


def test_a_supported_checkpoint_requires_real_durable_review_plan_not_only_boolean(tmp_path: Path) -> None:
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_finalize_models import FinalizationRequest, FinalizationResult
    from tools.herdr_pr_review.loop_models import LoopError, LoopEventKind
    from tools.herdr_pr_review.tests.test_loop_store import create_repo, create_store

    store = create_store(create_repo(tmp_path))
    git = FakeGit(tmp_path)
    context = LoopContext(
        run_id="boolean-only",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=TARGET.repository,
        pr_number=TARGET.number,
        head_sha=git.head,
    )
    request = FinalizationRequest(
        target=TARGET,
        reviewed_snapshot=git.snapshot(TARGET),
        review_completed=True,
        final_classifications=(),
        fixes_made=False,
    )
    store.begin_run(context.run_id, TARGET)
    store.append_event(
        context.run_id,
        LoopEvent(
            sequence=1,
            kind=LoopEventKind.FINALIZATION_STARTED,
            context=context,
            finalization_request=request,
            finalization=FinalizationResult(target=TARGET, reviewed_head_sha=git.head),
        ),
    )
    github = FakeFinalizationGitHub(git.snapshot)
    with pytest.raises(LoopError, match="durable review"):
        resume_finalization(run_id=context.run_id, target=TARGET, git=git, github=github, store=store)
    assert not github.merge_writes and not git.comments


def test_partial_merged_recovery_skips_successful_issue_and_preserves_prior_ledger_and_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_store import LoopLockError
    from tools.herdr_pr_review.tests.test_loop_e2e import IsolatedGit, run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    remotes: list[FakeFinalizationGitHub] = []

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        github = FakeFinalizationGitHub(git.snapshot)
        for n in (1, 2, 3):
            ref = IssueReference(
                repository="other/project", number=n, url=f"https://github.com/other/project/issues/{n}"
            )
            github.issues[ref] = IssueSnapshot(
                reference=ref, state="OPEN", body="- [x] Acceptance", open_child_count=0
            )
            if n == 2:
                github.fail_issue = ref
        remotes.append(github)
        return github

    _status, prior, _scenario, git, old_store, target = run_scenario(
        tmp_path, monkeypatch, mode="repair", github_factory=remote
    )
    assert prior.status is LoopStatus.FAILED and prior.finalization is not None
    github = remotes[0]
    assert [ref.number for ref in github.issue_writes] == [1]
    before = old_store.ledger_path(prior.context.run_id).read_bytes()
    store = create_store(old_store.main_root)
    # A live/uncertain prior controller cannot be replaced, even with valid evidence.
    with pytest.raises(LoopLockError):
        resume_finalization(run_id=prior.context.run_id, target=target, git=git, github=github, store=store)
    (owner_path,) = tuple((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    owner = json.loads(owner_path.read_text())
    owner["pid"] = 1_073_741_823  # controlled fixture: impossible Linux PID, never a real lease
    owner_path.write_text(json.dumps(owner))
    github.fail_issue = None
    recovered = resume_finalization(run_id=prior.context.run_id, target=target, git=git, github=github, store=store)
    assert recovered.status is LoopStatus.COMPLETED and recovered.finalization is not None
    assert github.merge_writes == 1
    assert [ref.number for ref in github.issue_writes] == [1, 2, 3]
    assert len(git.pushes) == 1 and len(git.verifications) == 2  # pending remote steps only
    assert all(issue.state == "CLOSED" for issue in recovered.finalization.issues)
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == before
    assert recovered.retained_worktrees == recovered.finalization.retained_worktrees
    assert recovered.retained_worktrees and all(path.exists() for path in recovered.retained_worktrees)


def test_source_fingerprint_is_checked_again_immediately_before_merge(tmp_path: Path) -> None:
    class MutableGit(FakeGit):
        changed = False

        def fingerprint(self, worktree: Path, *, base_sha: str) -> str:
            return "f" * 64 if self.changed else super().fingerprint(worktree, base_sha=base_sha)

    git = MutableGit(tmp_path)

    class ChangedDuringReadiness(FakeFinalizationGitHub):
        reads = 0

        def readiness(self, target: PullRequestTarget) -> MergeReadiness:
            self.reads += 1
            if self.reads == 2:
                git.changed = True
            return super().readiness(target)

    github = ChangedDuringReadiness(git.snapshot)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=FakeStore(tmp_path),
    )
    assert summary.status is LoopStatus.FAILED
    assert not github.merge_writes


@pytest.mark.parametrize("corruption", ["review_manifest", "verified_commands", "fix_history"])
def test_recovery_rejects_unsupported_saved_evidence_before_remote_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, corruption: str
) -> None:
    import json

    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_models import LoopError
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    _status, prior, _scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    ledger = old_store.ledger_path(prior.context.run_id)
    payload = json.loads(ledger.read_text())
    if corruption == "review_manifest":
        for event in payload["events"]:
            event["review_manifest"] = None
    else:
        for event in payload["events"]:
            if event["finalization"] is None:
                continue
            if corruption == "verified_commands":
                event["finalization"]["verification_commands"] = []
                event["finalization"]["verification_results"] = []
            else:
                event["finalization_request"]["fix_history"] = []
    ledger.write_text(json.dumps(payload))
    github = FakeFinalizationGitHub(git.snapshot)
    github.merged[target] = "e" * 40
    comments = len(git.comments)
    with pytest.raises(LoopError):
        resume_finalization(
            run_id=prior.context.run_id, target=target, git=git, github=github, store=create_store(old_store.main_root)
        )
    assert not github.merge_writes and len(git.comments) == comments


def test_interrupted_issue_comment_reconciles_owned_marker_without_duplicate_post(tmp_path: Path) -> None:
    import subprocess

    from tools.herdr_pr_review.loop_finalize import finalization_succeeded, finalize_loop
    from tools.herdr_pr_review.loop_finalize_models import FinalizationRequest
    from tools.herdr_pr_review.loop_github import GitHubFinalizationAdapter
    from tools.herdr_pr_review.tests.test_loop_github import FakeGitHub

    class LostResponse(FakeGitHub):
        lose_once = True

        def __call__(
            self,
            argv: Sequence[str],
            *,
            cwd: Path | None = None,
            check: bool = True,
            shell: bool = False,
            timeout: float | None = None,
            env: Mapping[str, str] | None = None,
        ) -> subprocess.CompletedProcess[str]:
            result = super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)
            if self.lose_once and argv[2] == "repos/other/project/issues/7/comments" and "POST" in argv:
                self.lose_once = False
                raise subprocess.CalledProcessError(1, argv)
            return result

    git = FakeGit(tmp_path)
    runner = LostResponse(TARGET)
    runner.pr["head"] = {"sha": git.head, "ref": "feature/issue-482", "repo": {"full_name": TARGET.repository.value}}
    runner.closing_pages = [
        {
            "nodes": [
                {
                    "__typename": "Issue",
                    "number": 7,
                    "url": "https://github.com/other/project/issues/7",
                    "repository": {"nameWithOwner": "other/project"},
                }
            ],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        }
    ]
    github = GitHubFinalizationAdapter(tmp_path, runner=runner)
    request = FinalizationRequest(
        target=TARGET,
        reviewed_snapshot=git.snapshot(TARGET),
        review_completed=True,
        final_classifications=(),
        fixes_made=False,
    )
    context = LoopContext(
        run_id="unit",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=TARGET.repository,
        pr_number=TARGET.number,
        head_sha=git.head,
    )
    prior = finalize_loop(request, github=github, git=git, checkpoint=lambda _request, _result: None, context=context)
    assert prior.issues[0].comment_status is FinalizationStepStatus.UNKNOWN
    recovered = finalize_loop(
        request, github=github, git=git, checkpoint=lambda _request, _result: None, context=context, previous=prior
    )
    assert finalization_succeeded(recovered)
    assert len(runner.comments) == 1 and runner.issue_payload["state"] == "closed"
    assert sum(call[2] == "repos/other/project/issues/7/comments" and "POST" in call for call in runner.writes) == 1


@pytest.mark.parametrize(
    ("persistent_failure", "saved_merge_status"),
    [
        pytest.param(False, FinalizationStepStatus.SUCCEEDED, id="transient-checkpoint-loss"),
        pytest.param(True, FinalizationStepStatus.PENDING, id="persistent-checkpoint-loss"),
    ],
)
def test_recovery_after_confirmed_remote_merge_but_lost_checkpoint_never_remerges(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    persistent_failure: bool,
    saved_merge_status: FinalizationStepStatus,
) -> None:
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_models import LoopError
    from tools.herdr_pr_review.loop_store import LoopStore
    from tools.herdr_pr_review.tests.test_loop_e2e import IsolatedGit, run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    remotes: list[FakeFinalizationGitHub] = []
    repositories: list[IsolatedGit] = []

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        github = FakeFinalizationGitHub(git.snapshot)
        remotes.append(github)
        repositories.append(git)
        return github

    original = LoopStore.append_event
    checkpoint_attempts: list[tuple[LoopStore, str]] = []

    def append(store: LoopStore, run_id: str, event: LoopEvent) -> None:
        if event.finalization is not None and event.finalization.merge_status is FinalizationStepStatus.SUCCEEDED:
            checkpoint_attempts.append((store, run_id))
            # Cleanup can save another checkpoint after the merge checkpoint failed.
            # Persistent loss must also reject that write to leave PENDING durable.
            if persistent_failure or len(checkpoint_attempts) == 1:
                raise RuntimeError("lost merge checkpoint")
        original(store, run_id, event)

    with monkeypatch.context() as fault:
        fault.setattr(LoopStore, "append_event", append)
        if persistent_failure:
            with pytest.raises(LoopError, match="finalization cleanup checkpoint could not be saved"):
                run_scenario(tmp_path, monkeypatch, mode="repair", github_factory=remote)
        else:
            status, prior, _scenario, _git, _store, _target = run_scenario(
                tmp_path, monkeypatch, mode="repair", github_factory=remote
            )
            assert status is prior.status is LoopStatus.FAILED

    assert len(checkpoint_attempts) >= 2
    old_store, run_id = checkpoint_attempts[0]
    record = old_store.load_run(run_id)
    assert record.state == ("running" if persistent_failure else "failed")
    saved = next(event.finalization for event in reversed(record.events) if event.finalization is not None)
    assert saved is not None and saved.merge_status is saved_merge_status
    git = repositories[0]
    effects = (len(git.pushes), len(git.verifications))
    worker_requests = tuple(sorted(old_store.main_root.glob("tmp/agents/**/requests/*.json")))
    assert worker_requests
    ancestor = old_store.ledger_path(run_id).read_bytes()
    (owner_path,) = tuple((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    owner = json.loads(owner_path.read_text())
    owner["pid"] = 1_073_741_823
    owner_path.write_text(json.dumps(owner))
    recovered = resume_finalization(
        run_id=run_id, target=record.target, git=git, github=remotes[0], store=create_store(old_store.main_root)
    )
    assert recovered.status is LoopStatus.COMPLETED
    assert (
        recovered.finalization is not None and recovered.finalization.merge_status is FinalizationStepStatus.SUCCEEDED
    )
    assert remotes[0].merge_writes == 1
    assert (len(git.pushes), len(git.verifications)) == effects
    assert tuple(sorted(old_store.main_root.glob("tmp/agents/**/requests/*.json"))) == worker_requests
    assert old_store.ledger_path(run_id).read_bytes() == ancestor


def test_wrong_repository_verification_entrypoint_fails_before_execution_and_merge(tmp_path: Path) -> None:
    executions: list[tuple[tuple[str, ...], ...]] = []

    class WrongVerifier(FakeGit):
        def finalization_commands(self, snapshot: PullRequestSnapshot) -> tuple[tuple[str, ...], ...]:
            return (("./scripts/ci/verify.sh", "quick"),)

        def verify(
            self, worktree: Path, *, context: LoopContext, commands: tuple[tuple[str, ...], ...]
        ) -> VerificationResult:
            executions.append(commands)
            return super().verify(worktree, context=context, commands=commands)

    summary, _git, _store, github = execute(tmp_path, git=WrongVerifier(tmp_path))
    assert summary.status is LoopStatus.FAILED
    assert (
        summary.finalization is not None and summary.finalization.verification_status is FinalizationStepStatus.FAILED
    )
    assert not github.merge_writes
    assert executions == []
    assert "entrypoint" in summary.finalization.detail


@pytest.mark.parametrize(
    ("repository", "ci_case", "merge_state", "merged"),
    [
        (Repository.PUBLIC, "pending", "clean", False),
        (Repository.PUBLIC, "workflow", "clean", True),
        (Repository.PUBLIC, "neutral", "clean", True),
        (Repository.PUBLIC, "legacy", "clean", True),
        (Repository.PUBLIC, "workflow", "blocked", False),
        (Repository.PUBLIC, "workflow", "unstable", False),
        (Repository.PARENT, "pending", "unstable", True),
        (Repository.PARENT, "pending", "blocked", False),
    ],
)
def test_controller_reports_current_ci_and_protection_policy_from_real_github_adapter(
    tmp_path: Path, repository: Repository, ci_case: str, merge_state: str, merged: bool
) -> None:
    # The real gate must accept normal public skips/neutral, without weakening CLEAN or the parent waiver.
    from tools.herdr_pr_review.loop_github import GitHubFinalizationAdapter
    from tools.herdr_pr_review.tests.test_loop_github import FakeGitHub, public_workflow_runs

    target = PullRequestTarget(repository=repository, number=482)

    class RepositoryGit(FakeGit):
        def finalization_commands(self, snapshot: PullRequestSnapshot) -> tuple[tuple[str, ...], ...]:
            return (
                (("./scripts/ci/verify-devenv.sh",),)
                if repository is Repository.PARENT
                else (("./scripts/ci/verify.sh", "full"),)
            )

    git = RepositoryGit(tmp_path)
    runner = FakeGitHub(target)
    runner.pr["head"] = {"sha": git.head, "ref": "feature/issue-482", "repo": {"full_name": repository.value}}
    runner.pr["mergeable_state"] = merge_state
    if ci_case == "workflow":
        runner.runs = public_workflow_runs(git.head)
    elif ci_case in {"neutral", "legacy"}:
        runner.runs.append({"name": "optional", "head_sha": git.head, "status": "completed", "conclusion": "neutral"})
        if ci_case == "legacy":
            runner.runs.pop(0)
            runner.status_pages = [
                {"sha": git.head, "total_count": 1, "statuses": [{"context": "external", "state": "success"}]}
            ]
    else:
        runner.runs[0].update(status="pending", conclusion=None)
    summary = run_loop(
        target=target,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=GitHubFinalizationAdapter(tmp_path, runner=runner),
        store=FakeStore(tmp_path),
    )
    assert summary.status is (LoopStatus.COMPLETED if merged else LoopStatus.FAILED)
    assert summary.finalization is not None
    assert summary.finalization.merge_status is (
        FinalizationStepStatus.SUCCEEDED if merged else FinalizationStepStatus.DEFERRED
    )
    assert len(runner.writes) == (1 if merged else 0)
    assert f"merge={'succeeded' if merged else 'deferred'}" in git.comments[-1]


def test_an_external_merge_before_the_guarded_operation_is_not_controller_success(tmp_path: Path) -> None:
    class ExternalMerge(FakeFinalizationGitHub):
        reads = 0

        def readiness(self, target: PullRequestTarget) -> MergeReadiness:
            self.reads += 1
            if self.reads == 2:
                self.merged[target] = "e" * 40
            return super().readiness(target)

    git = FakeGit(tmp_path)
    github = ExternalMerge(git.snapshot)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=FakeStore(tmp_path),
    )
    assert summary.status is LoopStatus.FAILED
    assert summary.finalization is not None and summary.finalization.merge_status is FinalizationStepStatus.DEFERRED
    assert not github.issue_writes and not github.merge_writes


def test_recovery_of_interrupted_running_ledger_preserves_historical_review_and_fix_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    _status, prior, _scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    ledger = old_store.ledger_path(prior.context.run_id)
    payload = json.loads(ledger.read_text())
    payload.update(state="running", summary=None)
    ledger.write_text(json.dumps(payload))
    before = ledger.read_bytes()
    github = FakeFinalizationGitHub(git.snapshot)
    github.merged[target] = "e" * 40
    recovered = resume_finalization(
        run_id=prior.context.run_id, target=target, git=git, github=github, store=create_store(old_store.main_root)
    )
    assert recovered.status is LoopStatus.COMPLETED
    assert recovered.rounds_completed == 2 and recovered.implementation_starts == 1
    assert recovered.rounds[0].native_fix_result == "applied"
    assert recovered.rounds[-1].classifications == ()
    assert recovered.finalization is not None
    assert not recovered.retained_worktrees and not recovered.finalization.retained_worktrees
    assert ledger.read_bytes() == before


def test_saved_issue_results_cannot_be_retargeted_outside_the_premerge_link_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_models import LoopError
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    _status, prior, _scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    ledger = old_store.ledger_path(prior.context.run_id)
    payload = json.loads(ledger.read_text())
    event = next(event for event in reversed(payload["events"]) if event["finalization"] is not None)
    event["finalization"]["issues"] = [
        {
            "reference": {
                "repository": "unrelated/project",
                "number": 100,
                "url": "https://github.com/unrelated/project/issues/100",
            }
        }
    ]
    ledger.write_text(json.dumps(payload))
    github = FakeFinalizationGitHub(git.snapshot)
    github.merged[target] = "e" * 40
    with pytest.raises(LoopError, match="Issue"):
        resume_finalization(
            run_id=prior.context.run_id, target=target, git=git, github=github, store=create_store(old_store.main_root)
        )
    assert not github.issue_writes


def test_saved_finalization_lineage_cycle_is_rejected_as_invalid_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review.loop_store import LoopRunRecord, LoopStoreError
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario

    _status, prior, _scenario, _git, store, _target = run_scenario(tmp_path, monkeypatch, mode="repair")
    record = store.load_run(prior.context.run_id)
    events = tuple(
        event.model_copy(update={"previous_run_id": prior.context.run_id}) if event.finalization is not None else event
        for event in record.events
    )
    corrupt = record.model_copy(update={"events": events})

    def saved(_run_id: str) -> LoopRunRecord:
        return corrupt

    monkeypatch.setattr(store, "load_saved_run", saved)
    with pytest.raises(LoopStoreError, match="cycle"):
        store.load_finalization(prior.context.run_id, prior.context.target)


def test_confirmed_issue_write_is_saved_without_an_unnecessary_failing_refresh(tmp_path: Path) -> None:
    class ConfirmedWrite(FakeFinalizationGitHub):
        def issue(self, reference: IssueReference) -> IssueSnapshot:
            if reference in self.issue_writes:
                raise RuntimeError("additional refresh unavailable after confirmed write")
            return super().issue(reference)

    git = FakeGit(tmp_path)
    github = ConfirmedWrite(git.snapshot)
    ref = IssueReference(repository="other/project", number=1, url="https://github.com/other/project/issues/1")
    github.issues[ref] = IssueSnapshot(reference=ref, state="OPEN", body="- [x] Done", open_child_count=0)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=FakeStore(tmp_path),
    )
    assert summary.status is LoopStatus.COMPLETED and summary.finalization is not None
    assert summary.finalization.issues[0].comment_status is FinalizationStepStatus.SUCCEEDED
    assert summary.finalization.issues[0].state == "CLOSED" and github.issues[ref].state == "CLOSED"


def test_issue_comment_success_remains_visible_when_subsequent_closure_is_denied(tmp_path: Path) -> None:
    from tools.herdr_pr_review.loop_finalize import finalize_loop
    from tools.herdr_pr_review.loop_finalize_models import FinalizationRequest
    from tools.herdr_pr_review.loop_github import GitHubFinalizationAdapter
    from tools.herdr_pr_review.tests.test_loop_github import ISSUE, FakeGitHub

    class ChangedAcceptance(FakeGitHub):
        def __call__(
            self,
            argv: Sequence[str],
            *,
            cwd: Path | None = None,
            check: bool = True,
            shell: bool = False,
            timeout: float | None = None,
            env: Mapping[str, str] | None = None,
        ) -> subprocess.CompletedProcess[str]:
            result = super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)
            if argv[2] == "repos/other/project/issues/7/comments" and "POST" in argv:
                self.issue_payload["body"] = "- [ ] New acceptance work"
            return result

    git = FakeGit(tmp_path)
    runner = ChangedAcceptance(TARGET)
    runner.pr["head"] = {"sha": git.head, "ref": "feature/issue-482", "repo": {"full_name": TARGET.repository.value}}
    runner.closing_pages = [
        {
            "nodes": [
                {
                    "__typename": "Issue",
                    "number": 7,
                    "url": ISSUE.url,
                    "repository": {"nameWithOwner": ISSUE.repository},
                }
            ],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        }
    ]
    request = FinalizationRequest(
        target=TARGET,
        reviewed_snapshot=git.snapshot(TARGET),
        review_completed=True,
        final_classifications=(),
        fixes_made=False,
    )
    context = LoopContext(
        run_id="unit",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=TARGET.repository,
        pr_number=TARGET.number,
        head_sha=git.head,
    )
    result = finalize_loop(
        request,
        github=GitHubFinalizationAdapter(tmp_path, runner=runner),
        git=git,
        checkpoint=lambda _request, _result: None,
        context=context,
    )
    assert result.merge_status is FinalizationStepStatus.SUCCEEDED
    assert result.issues[0].comment_status is FinalizationStepStatus.SUCCEEDED
    assert result.issues[0].close_status is FinalizationStepStatus.FAILED
    assert runner.issue_payload["state"] == "open" and len(runner.comments) == 1


@pytest.mark.parametrize(
    ("read_error", "expected_status"),
    [(False, FinalizationStepStatus.DEFERRED), (True, FinalizationStepStatus.FAILED)],
)
def test_external_merge_during_adapter_preflight_does_not_authorize_issue_updates(
    tmp_path: Path, read_error: bool, expected_status: FinalizationStepStatus
) -> None:
    # Calling merge is not a write receipt: its own readiness read can reject first.
    from tools.herdr_pr_review.loop_github import GitHubFinalizationAdapter
    from tools.herdr_pr_review.tests.test_loop_github import ISSUE, MERGE, FakeGitHub

    class ExternalMerge(FakeGitHub):
        pr_reads = 0

        def __call__(
            self,
            argv: Sequence[str],
            *,
            cwd: Path | None = None,
            check: bool = True,
            shell: bool = False,
            timeout: float | None = None,
            env: Mapping[str, str] | None = None,
        ) -> subprocess.CompletedProcess[str]:
            if argv[2] == f"repos/{TARGET.repository.value}/pulls/{TARGET.number}":
                self.pr_reads += 1
                if self.pr_reads == 3:  # controller reads OPEN twice; adapter's preflight sees MERGED
                    self.pr.update(state="closed", merged=True, merge_commit_sha=MERGE)
            result = super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)
            if self.pr_reads == 3 and read_error:
                raise subprocess.CalledProcessError(1, argv)
            return result

    git = FakeGit(tmp_path)
    runner = ExternalMerge(TARGET)
    runner.pr["head"] = {"sha": git.head, "ref": "feature/issue-482", "repo": {"full_name": TARGET.repository.value}}
    runner.closing_pages = [
        {
            "nodes": [
                {
                    "__typename": "Issue",
                    "number": 7,
                    "url": ISSUE.url,
                    "repository": {"nameWithOwner": ISSUE.repository},
                }
            ],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        }
    ]
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=GitHubFinalizationAdapter(tmp_path, runner=runner),
        store=FakeStore(tmp_path),
    )
    assert summary.status is LoopStatus.FAILED
    assert summary.finalization is not None and summary.finalization.merge_status is expected_status
    assert summary.finalization.merge_sha is None
    assert summary.finalization.issues[0].comment_status is FinalizationStepStatus.NOT_STARTED
    assert runner.pr["merged"] is True  # external outcome exists, but does not grant controller authority
    assert runner.writes == []
    assert runner.comments == [] and runner.issue_payload["state"] == "open"


@pytest.mark.parametrize("corruption", ["reference", "state", "body", "open_children", "removed"])
def test_recovery_of_recovery_rejects_changed_premerge_issue_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, corruption: str
) -> None:
    # Locally consistent checkpoints cannot change the preceding run's explicit link/snapshot authority.
    import json

    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_models import LoopError, LoopEventKind
    from tools.herdr_pr_review.tests.test_loop_e2e import IsolatedGit, run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    reference = IssueReference(repository="other/project", number=7, url="https://github.com/other/project/issues/7")
    snapshot = IssueSnapshot(reference=reference, state="OPEN", body="- [x] Acceptance", open_child_count=0)
    remotes: list[FakeFinalizationGitHub] = []

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        github = FakeFinalizationGitHub(git.snapshot)
        github.issues[reference] = snapshot
        github.fail_issue = reference
        remotes.append(github)
        return github

    _status, prior, scenario, git, old_store, target = run_scenario(
        tmp_path, monkeypatch, mode="repair", github_factory=remote
    )
    assert prior.status is LoopStatus.FAILED
    github = remotes[0]
    ancestor_bytes = old_store.ledger_path(prior.context.run_id).read_bytes()
    (owner_path,) = tuple((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))

    def stopped_owner() -> None:
        owner = json.loads(owner_path.read_text())
        owner["pid"] = 1_073_741_823  # isolated fake lease only, never a real controller
        owner_path.write_text(json.dumps(owner))

    class Interrupted(BaseException):
        pass

    recovery_store = create_store(old_store.main_root)
    append = recovery_store.append_event

    def interrupt_after_start(run_id: str, event: LoopEvent) -> None:
        if event.kind is LoopEventKind.FINALIZATION_CHECKPOINT:
            raise Interrupted
        append(run_id, event)

    stopped_owner()
    with monkeypatch.context() as fault:
        fault.setattr(recovery_store, "append_event", interrupt_after_start)
        with pytest.raises(Interrupted):
            resume_finalization(
                run_id=prior.context.run_id, target=target, git=git, github=github, store=recovery_store
            )
    (ledger,) = tuple(recovery_store.session_dir.glob("*.json"))
    interrupted = recovery_store.load_run(ledger.stem)
    assert interrupted.state == "running" and interrupted.summary is None
    checkpoints = tuple(event for event in interrupted.events if event.finalization is not None)
    assert len(checkpoints) == 1 and checkpoints[0].previous_run_id == prior.context.run_id
    next_store = create_store(old_store.main_root)
    assert next_store.load_finalization(interrupted.run_id, target).previous.issues[0].snapshot == snapshot
    interrupted_bytes = ledger.read_bytes()

    payload = json.loads(interrupted_bytes)
    event = next(event for event in payload["events"] if event["finalization"] is not None)
    item = event["finalization"]["issues"][0]
    if corruption == "reference":
        unrelated = IssueReference(
            repository="unrelated/project", number=100, url="https://github.com/unrelated/project/issues/100"
        )
        item["reference"] = unrelated.model_dump(mode="json")
        item["snapshot"]["reference"] = unrelated.model_dump(mode="json")
        github.issues[unrelated] = snapshot.model_copy(update={"reference": unrelated})
    elif corruption == "state":
        item["previous_state"] = item["snapshot"]["state"] = "CLOSED"
    elif corruption == "body":
        item["snapshot"]["body"] = "- [x] Unrelated acceptance"
    elif corruption == "open_children":
        item["snapshot"]["open_child_count"] = 1
    else:
        event["finalization"]["issues"] = []
    ledger.write_text(json.dumps(payload))
    corrupt_bytes = ledger.read_bytes()
    stopped_owner()
    comments, pushes, workers = len(git.comments), len(git.pushes), tuple(scenario.worker_calls)
    with pytest.raises(LoopError, match="Issue"):
        resume_finalization(run_id=interrupted.run_id, target=target, git=git, github=github, store=next_store)
    assert not github.issue_writes
    assert len(git.comments) == comments and len(git.pushes) == pushes
    assert tuple(scenario.worker_calls) == workers and github.merge_writes == 1
    assert ledger.read_bytes() == corrupt_bytes
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == ancestor_bytes

    # Valid lineage still completes pending work, without new review/push/merge or changing prior bytes.
    ledger.write_bytes(interrupted_bytes)
    github.fail_issue = None
    recovered = resume_finalization(run_id=interrupted.run_id, target=target, git=git, github=github, store=next_store)
    assert recovered.status is LoopStatus.COMPLETED and recovered.previous_run_id == interrupted.run_id
    assert recovered.finalization is not None and recovered.finalization.issues[0].snapshot == snapshot
    assert github.issue_writes == [reference] and github.issues[reference].state == "CLOSED"
    assert github.merge_writes == 1 and len(git.pushes) == pushes and tuple(scenario.worker_calls) == workers
    assert ledger.read_bytes() == interrupted_bytes
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == ancestor_bytes


@pytest.mark.parametrize("has_owner", [False, True])
@pytest.mark.parametrize("boundary", ["begin", "recovery", "start", "activate"])
@pytest.mark.parametrize("interrupted", [False, True])
def test_recovery_bootstrap_failures_leave_a_valid_retry_and_release_the_process_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    has_owner: bool,
    boundary: str,
    interrupted: bool,
) -> None:
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_models import LoopEventKind
    from tools.herdr_pr_review.loop_store import RecoveryLoopLease
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store, prepare_stopped_owner

    _status, prior, scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    owner_path = (
        prepare_stopped_owner(old_store, target)
        if has_owner
        else next((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.lock")).with_suffix(".owner.json")
    )
    before_owner = owner_path.read_bytes() if has_owner else None
    ancestor = old_store.ledger_path(prior.context.run_id).read_bytes()
    store = create_store(old_store.main_root)
    github = FakeFinalizationGitHub(git.snapshot)
    github.merged[target] = "e" * 40
    effects = (len(git.comments), len(git.pushes), tuple(scenario.worker_calls))
    error_type = KeyboardInterrupt if interrupted else OSError
    begin, append = store.begin_run, store.append_event

    def fail_begin(run_id: str, target: PullRequestTarget) -> None:
        if boundary == "begin":
            raise error_type("bootstrap interrupted")
        begin(run_id, target)

    def fail_append(run_id: str, event: LoopEvent) -> None:
        if (boundary == "recovery" and event.kind is LoopEventKind.FINALIZATION_RECOVERY) or (
            boundary == "start" and event.kind is LoopEventKind.FINALIZATION_STARTED
        ):
            raise error_type("bootstrap interrupted")
        append(run_id, event)

    def fail_activate(_lease: RecoveryLoopLease, _run_id: str) -> None:
        raise error_type("bootstrap interrupted")

    with monkeypatch.context() as fault:
        fault.setattr(store, "begin_run", fail_begin)
        fault.setattr(store, "append_event", fail_append)
        if boundary == "activate":
            fault.setattr(RecoveryLoopLease, "activate", fail_activate)
        with pytest.raises(error_type):
            resume_finalization(run_id=prior.context.run_id, target=target, git=git, github=github, store=store)
    assert (owner_path.read_bytes() if owner_path.exists() else None) == before_owner
    assert (len(git.comments), len(git.pushes), tuple(scenario.worker_calls)) == effects
    assert not github.merge_writes and not github.issue_writes
    retry = resume_finalization(
        run_id=prior.context.run_id, target=target, git=git, github=github, store=create_store(old_store.main_root)
    )
    assert retry.status is LoopStatus.COMPLETED
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == ancestor
    assert not tuple(owner_path.parent.glob("*.owner.json"))


@pytest.mark.parametrize("has_owner", [False, True])
@pytest.mark.parametrize("boundary", ["before-start", "before-activate", "after-activate"])
def test_hard_killed_recovery_bootstrap_always_has_a_supported_owner_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, has_owner: bool, boundary: str
) -> None:
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_models import LoopEventKind
    from tools.herdr_pr_review.loop_store import RecoveryLoopLease
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store, prepare_stopped_owner

    _status, prior, _scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    owner_path = (
        prepare_stopped_owner(old_store, target)
        if has_owner
        else next((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.lock")).with_suffix(".owner.json")
    )
    before_owner = owner_path.read_bytes() if has_owner else None
    ancestor = old_store.ledger_path(prior.context.run_id).read_bytes()
    store = create_store(old_store.main_root)
    github = FakeFinalizationGitHub(git.snapshot)
    github.merged[target] = "e" * 40
    append, activate = store.append_event, RecoveryLoopLease.activate
    pid = os.fork()
    if pid == 0:
        signal.alarm(20)

        def stop() -> None:
            os.kill(os.getpid(), signal.SIGKILL)

        def kill_before_start(run_id: str, event: LoopEvent) -> None:
            if boundary == "before-start" and event.kind is LoopEventKind.FINALIZATION_STARTED:
                stop()
            append(run_id, event)

        def kill_at_activation(lease: RecoveryLoopLease, run_id: str) -> None:
            if boundary == "before-activate":
                stop()
            activate(lease, run_id)
            if boundary == "after-activate":
                stop()

        try:
            monkeypatch.setattr(store, "append_event", kill_before_start)
            monkeypatch.setattr(RecoveryLoopLease, "activate", kill_at_activation)
            resume_finalization(run_id=prior.context.run_id, target=target, git=git, github=github, store=store)
        except BaseException:
            os._exit(98)
        os._exit(99)
    waited, status = os.waitpid(pid, 0)
    assert waited == pid and os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL
    retry_id = prior.context.run_id
    if boundary == "after-activate":
        owner = json.loads(owner_path.read_text())
        assert owner["session_dir"] == str(store.session_dir) and owner["pid"] == pid
        (ledger,) = tuple(store.session_dir.glob("*.json"))
        retry_id = ledger.stem
        assert store.load_finalization(retry_id, target).record.state == "running"
    else:
        assert (owner_path.read_bytes() if owner_path.exists() else None) == before_owner
    recovered = resume_finalization(
        run_id=retry_id, target=target, git=git, github=github, store=create_store(old_store.main_root)
    )
    assert recovered.status is LoopStatus.COMPLETED
    assert not github.merge_writes and not github.issue_writes
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == ancestor
    assert not owner_path.exists()


@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("summary_missing", [False, True])
def test_recovery_carries_implementation_leftovers_through_checkpoints_and_repeated_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, partial: bool, summary_missing: bool
) -> None:
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.tests.test_loop_e2e import IsolatedGit, run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    remotes: list[FakeFinalizationGitHub] = []
    reference = IssueReference(repository="other/project", number=1, url="https://github.com/other/project/issues/1")

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        github = FakeFinalizationGitHub(git.snapshot)
        github.issues[reference] = IssueSnapshot(
            reference=reference, state="OPEN", body="- [x] Acceptance", open_child_count=0
        )
        github.fail_issue = reference if partial else None
        remotes.append(github)
        return github

    remove = IsolatedGit.remove_worktree
    failed = False

    def fail_implementation_cleanup(git: IsolatedGit, worktree: Path) -> None:
        nonlocal failed
        if not failed and worktree == git.created[0]:
            failed = True
            raise OSError("implementation cleanup temporarily unavailable")
        remove(git, worktree)

    with monkeypatch.context() as fault:
        fault.setattr(IsolatedGit, "remove_worktree", fail_implementation_cleanup)
        _status, prior, scenario, git, old_store, target = run_scenario(
            tmp_path, monkeypatch, mode="repair", github_factory=remote
        )
    assert prior.finalization is not None and failed
    expected = prior.retained_worktrees
    assert git.created[0] in expected
    assert prior.finalization.retained_worktrees == expected
    ledger = old_store.ledger_path(prior.context.run_id)
    # Older schema-v1 checkpoints lack implementation leftovers; summary/events
    # must supply them without changing the old ledger during recovery.
    payload = json.loads(ledger.read_text())
    for event in payload["events"]:
        if event["finalization"] is not None:
            event["finalization"]["retained_worktrees"] = [
                path for path in event["finalization"]["retained_worktrees"] if path != str(git.created[0])
            ]
    if summary_missing:
        payload.update(state="running", summary=None)
    else:
        payload["summary"]["retained_worktrees"].append(str(git.created[0]))
    ledger.write_text(json.dumps(payload))
    ancestor = ledger.read_bytes()
    github = remotes[0]
    github.fail_issue = None
    effects = (len(git.pushes), tuple(scenario.worker_calls), tuple(git.removed))
    (owner_path,) = tuple((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    previous_id = prior.context.run_id
    previous_ledgers: list[tuple[Path, bytes]] = [(ledger, ancestor)]
    for _ in range(2):
        owner = json.loads(owner_path.read_text())
        owner["pid"] = 1_073_741_823
        owner_path.write_text(json.dumps(owner))
        store = create_store(old_store.main_root)
        recovered = resume_finalization(run_id=previous_id, target=target, git=git, github=github, store=store)
        assert recovered.status is LoopStatus.COMPLETED and recovered.finalization is not None
        assert recovered.retained_worktrees == recovered.finalization.retained_worktrees == expected
        record = store.load_run(recovered.context.run_id)
        checkpoints = tuple(event for event in record.events if event.finalization is not None)
        assert sum(event.kind.value == "finalization_started" for event in checkpoints) == 1
        assert all(
            event.finalization is not None and event.finalization.retained_worktrees == expected
            for event in checkpoints
        )
        assert owner_path.exists() and all(path.exists() for path in expected)
        assert recovered.implementation_starts == prior.implementation_starts
        assert recovered.rounds_completed == prior.rounds_completed
        assert recovered.rounds == prior.rounds
        assert recovered.disposition_counts == prior.disposition_counts
        assert (len(git.pushes), tuple(scenario.worker_calls), tuple(git.removed)) == effects
        assert github.merge_writes == 1 and github.issue_writes == [reference]
        assert all(path.read_bytes() == saved for path, saved in previous_ledgers)
        previous_id = recovered.context.run_id
        saved_path = store.ledger_path(previous_id)
        previous_ledgers.append((saved_path, saved_path.read_bytes()))


def test_recovery_newly_allocated_verification_worktree_is_cleaned_without_adopting_the_old_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.loop_models import ExecutionStatus
    from tools.herdr_pr_review.tests.test_loop_e2e import IsolatedGit, run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    verify = IsolatedGit.verify
    remotes: list[FakeFinalizationGitHub] = []

    def fail_final_verification(
        git: IsolatedGit, worktree: Path, *, context: LoopContext, commands: tuple[tuple[str, ...], ...]
    ) -> VerificationResult:
        result = verify(git, worktree, context=context, commands=commands)
        if len(git.verifications) == 2:
            return result.model_copy(update={"status": ExecutionStatus.FAILED})
        return result

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        github = FakeFinalizationGitHub(git.snapshot)
        remotes.append(github)
        return github

    with monkeypatch.context() as fault:
        fault.setattr(IsolatedGit, "verify", fail_final_verification)
        _status, prior, _scenario, git, old_store, target = run_scenario(
            tmp_path, monkeypatch, mode="repair", github_factory=remote
        )
    assert prior.status is LoopStatus.FAILED and prior.retained_worktrees
    (owner_path,) = tuple((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    owner = json.loads(owner_path.read_text())
    owner["pid"] = 1_073_741_823
    owner_path.write_text(json.dumps(owner))
    store = create_store(old_store.main_root)
    recovered = resume_finalization(
        run_id=prior.context.run_id, target=target, git=git, github=remotes[0], store=store
    )
    assert recovered.status is LoopStatus.COMPLETED and recovered.finalization is not None
    assert recovered.retained_worktrees == recovered.finalization.retained_worktrees == prior.retained_worktrees
    assert git.created[-1] in git.removed and git.created[-1] not in recovered.retained_worktrees
    assert all(path.exists() and path not in git.removed for path in prior.retained_worktrees)


@pytest.mark.parametrize("cleanup", ["remove-prune-only", "empty-parent", "nonempty-parent"])
def test_documented_manual_cleanup_releases_recovery_owner_only_when_dedicated_parent_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cleanup: str
) -> None:
    # Omitting rmdir strands an empty allocation; dropping parent.exists() hides real leftovers.
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.tests.test_loop_e2e import IsolatedGit, run_scenario
    from tools.herdr_pr_review.tests.test_loop_store import create_store

    def git_command(root: Path, *args: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(root), *args], check=True, capture_output=True, text=True, shell=False
        )
        return result.stdout.strip()

    def allocate(
        git: IsolatedGit, snapshot: PullRequestSnapshot, *, on_allocated: Callable[[Path], None] | None = None
    ) -> Path:
        # Production allocates a distinct parent per worktree, unlike the shared E2E default.
        git.worktrees.mkdir(parents=True, exist_ok=True)
        parent = Path(tempfile.mkdtemp(prefix="maatlog-pr-loop-", dir=git.worktrees))
        worktree = parent / "worktree"
        if on_allocated is not None:
            on_allocated(worktree)
        git_command(git.repo_root, "worktree", "add", "--detach", str(worktree), snapshot.head_sha)
        git.created.append(worktree)
        return worktree

    remove = IsolatedGit.remove_worktree

    def automatic_remove(git: IsolatedGit, worktree: Path) -> None:
        remove(git, worktree)
        worktree.parent.rmdir()

    remotes: list[FakeFinalizationGitHub] = []
    references = tuple(
        IssueReference(repository="other/project", number=n, url=f"https://github.com/other/project/issues/{n}")
        for n in (1, 2)
    )

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        github = FakeFinalizationGitHub(git.snapshot)
        for reference in references:
            github.issues[reference] = IssueSnapshot(
                reference=reference, state="OPEN", body="- [x] Acceptance", open_child_count=0
            )
        github.fail_issue = references[1]
        remotes.append(github)
        return github

    monkeypatch.setattr(IsolatedGit, "create_worktree", allocate)
    monkeypatch.setattr(IsolatedGit, "remove_worktree", automatic_remove)
    _status, prior, scenario, git, old_store, target = run_scenario(
        tmp_path, monkeypatch, mode="repair", github_factory=remote
    )
    assert prior.status is LoopStatus.FAILED and prior.finalization is not None
    assert prior.finalization.merge_status is FinalizationStepStatus.SUCCEEDED
    (worktree,) = prior.retained_worktrees
    assert worktree == git.created[-1] and worktree.exists()
    assert len({path.parent for path in git.created}) == len(git.created) == 2
    ledger = old_store.ledger_path(prior.context.run_id)
    ancestor = ledger.read_bytes()
    (owner_path,) = tuple((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    owner = json.loads(owner_path.read_text())
    owner["pid"] = 1_073_741_823  # only this isolated fixture's controller is declared stopped
    owner_path.write_text(json.dumps(owner))

    # Follow manual instructions, not the automatic adapter (which already removes the parent).
    assert str(worktree) in git_command(git.repo_root, "worktree", "list", "--porcelain")
    git_command(git.repo_root, "worktree", "remove", "--force", str(worktree))
    git_command(git.repo_root, "worktree", "prune")
    assert str(worktree) not in git_command(git.repo_root, "worktree", "list", "--porcelain")
    assert not worktree.exists() and worktree.parent.is_dir()
    assert not tuple(worktree.parent.iterdir())  # remove/prune alone reproduces the empty-parent bug
    protected = worktree.parent / "unowned-evidence.txt"
    if cleanup == "nonempty-parent":
        protected.write_bytes(b"preserve this unrelated evidence\n")

    if cleanup != "remove-prune-only":
        readme = Path(__file__).resolve().parents[3] / ".devcontainer/README.md"
        section = readme.read_text().split("### owner record の復旧", 1)[1]
        step = section.split("\n3.", 1)[1].split("\n4.", 1)[0]
        commands = re.findall(r"`(rmdir [^`]+)`", step)
        if commands:
            assert commands == ["rmdir <owned-parent>"]
            result = subprocess.run(
                ["rmdir", str(worktree.parent)], check=False, capture_output=True, text=True, shell=False
            )
            assert result.returncode == (1 if cleanup == "nonempty-parent" else 0)
        # With the old docs there is no parent cleanup command; let real recovery expose the bug.

    github = remotes[0]
    assert github.issue_writes == [references[0]]
    github.fail_issue = None
    effects = (len(git.pushes), len(git.verifications), tuple(scenario.worker_calls), tuple(git.removed))
    expected = () if cleanup == "empty-parent" else (worktree,)
    store = create_store(old_store.main_root)
    recovered = resume_finalization(run_id=prior.context.run_id, target=target, git=git, github=github, store=store)
    assert recovered.status is LoopStatus.COMPLETED and recovered.finalization is not None
    assert recovered.previous_run_id == prior.context.run_id
    assert recovered.retained_worktrees == recovered.finalization.retained_worktrees == expected
    record = store.load_run(recovered.context.run_id)
    assert record.summary == recovered
    checkpoints = tuple(event.finalization for event in record.events if event.finalization is not None)
    assert checkpoints and all(result.retained_worktrees == expected for result in checkpoints)
    assert owner_path.exists() is bool(expected)
    assert not worktree.exists() and worktree.parent.exists() is bool(expected)
    if cleanup == "nonempty-parent":
        assert protected.read_bytes() == b"preserve this unrelated evidence\n"
    assert github.merge_writes == 1 and github.issue_writes == list(references)
    assert effects == (len(git.pushes), len(git.verifications), tuple(scenario.worker_calls), tuple(git.removed))
    assert ledger.read_bytes() == ancestor
