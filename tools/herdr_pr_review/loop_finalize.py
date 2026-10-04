"""Controller-only finalization: durable intent precedes every external effect."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from tools.herdr_pr_review.loop_finalize_models import (
    FinalizationRequest,
    FinalizationResult,
    IssueFinalizationResult,
    IssueReference,
    IssueSnapshot,
    IssueUpdateReceipt,
    MergeReadiness,
    PullRequestSnapshot,
    valid_finalization_commands,
)
from tools.herdr_pr_review.loop_finalize_models import (
    FinalizationStepStatus as Step,
)
from tools.herdr_pr_review.loop_github import GitHubFinalizationError, assess_issue_completion, issue_progress_marker
from tools.herdr_pr_review.loop_models import (
    Disposition,
    ExecutionStatus,
    LoopContext,
    LoopError,
    LoopPhase,
    VerificationResult,
)
from tools.herdr_pr_review.models import PullRequestTarget

if TYPE_CHECKING:
    from tools.herdr_pr_review.loop import GitPrPort


class FinalizationGitHubPort(Protocol):
    def readiness(self, target: PullRequestTarget) -> MergeReadiness: ...
    def linked_issues(self, target: PullRequestTarget) -> tuple[IssueReference, ...]: ...
    def issue(self, reference: IssueReference) -> IssueSnapshot: ...
    def merge(
        self,
        target: PullRequestTarget,
        *,
        expected_head_sha: str,
        expected_snapshot: PullRequestSnapshot | None = None,
    ) -> str: ...
    def update_issue(self, reference: IssueReference, *, body: str, close: bool) -> IssueUpdateReceipt: ...


class _JournalError(LoopError):
    """Lost durability: must escape all remote-effect error handlers."""


def finalization_succeeded(result: FinalizationResult) -> bool:
    return (
        result.readiness_status is Step.SUCCEEDED
        and result.comment_status is Step.SUCCEEDED
        and result.verification_status is Step.SUCCEEDED
        and result.links_status is Step.SUCCEEDED
        and result.merge_status is Step.SUCCEEDED
        and result.final_comment_status is Step.SUCCEEDED
        and all(
            issue.comment_status is Step.SUCCEEDED
            and issue.close_status in {Step.SUCCEEDED, Step.DEFERRED}
            and issue.state is not None
            for issue in result.issues
        )
    )


def _identity(request: FinalizationRequest, readiness: MergeReadiness) -> None:
    expected, actual = request.reviewed_snapshot, readiness.snapshot
    if expected.base_branch is None or (
        expected.target,
        expected.head_repository,
        expected.head_branch,
        expected.head_sha,
        expected.base_branch,
    ) != (
        actual.target,
        actual.head_repository,
        actual.head_branch,
        actual.head_sha,
        actual.base_branch,
    ):
        raise GitHubFinalizationError("PR identity, reviewed HEAD or base branch changed", status=Step.DEFERRED)
    if actual.state not in {"OPEN", "MERGED"}:
        raise GitHubFinalizationError("PR is neither open nor merged", status=Step.DEFERRED)


def _display_text(value: str) -> str:
    """Escape helper-reserved markup only at the untrusted display boundary."""
    for prefix in ("<!-- review-fix-planning:agent:", "<!-- review-fix-planning:round:", "<!-- review-records:v1:"):
        value = value.replace(prefix, "&lt;" + prefix[1:])
    return value


def _status_body(request: FinalizationRequest, result: FinalizationResult, *, initial: bool = False) -> str:
    merge = Step.PENDING if initial and result.merge_status is Step.NOT_STARTED else result.merge_status
    links = Step.PENDING if initial and result.links_status is Step.NOT_STARTED else result.links_status
    lines = [
        f"PR review fix loop: actionable=0; reviewed HEAD `{result.reviewed_head_sha}`.",
        f"Fixes made: {'yes' if request.fixes_made else 'no'}.",
        f"verification={result.verification_status.value}; merge={merge.value}; linked-Issues={links.value}.",
        f"Merge commit: {result.merge_sha or 'pending'}.",
    ]
    for fix in request.fix_history:
        lines.append(
            f"- fixed round {fix.round_number}: commit `{fix.commit_sha}` pushed; "
            f"nativeFix={', '.join(_display_text(item) for item in fix.native_fix_ids) or 'none'}; "
            f"holdFix={', '.join(_display_text(item) for item in fix.hold_fix_ids) or 'none'}"
        )
    for finding in request.final_classifications:
        lines.append(
            f"- {_display_text(finding.finding_id)}: {finding.original_disposition.value}"
            f" → {finding.final_disposition.value}"
            f"; original: {_display_text(finding.original_reason)}"
            f"; policy: {_display_text(finding.decision_reason)}"
        )
    if result.links_status is Step.SUCCEEDED and not result.issues:
        lines.append("No explicitly related Issues.")
    for issue in result.issues:
        lines.append(
            f"- {issue.reference.url}: comment={issue.comment_status.value}"
            f"; close={issue.close_status.value}"
            f"; state={issue.state or 'unknown'}; {_display_text(issue.detail)}"
        )
    if result.detail:
        lines.append(_display_text(result.detail))
    return "\n".join(lines)


def finalize_loop(
    request: FinalizationRequest,
    *,
    github: FinalizationGitHubPort,
    git: GitPrPort,
    checkpoint: Callable[[FinalizationRequest, FinalizationResult], None],
    context: LoopContext,
    previous: FinalizationResult | None = None,
    on_allocated: Callable[[Path], None] | None = None,
) -> FinalizationResult:
    """Finalize validated zero-Fix evidence, or reconcile only its pending steps.

    The controller supplies a journal callback under its target lease. Journal failures
    are deliberately not caught: no subsequent effect may run after lost durability.
    Remote operations use stable owned markers, so an interrupted write can be upserted
    without creating another comment. A confirmed merge/Issue update is never replayed.
    """
    request = FinalizationRequest.model_validate(request.model_dump())
    if not request.review_completed or any(
        f.final_disposition in {Disposition.FIX, Disposition.HOLD} for f in request.final_classifications
    ):
        raise LoopError("finalization requires completed validated zero-Fix review evidence")
    if context.target != request.target or context.head_sha != request.reviewed_snapshot.head_sha:
        raise LoopError("finalization context does not match review evidence")
    if previous is not None and (previous.target != request.target or previous.reviewed_head_sha != context.head_sha):
        raise LoopError("prior finalization identity does not match review evidence")
    result = previous or FinalizationResult(target=request.target, reviewed_head_sha=context.head_sha)

    def journal() -> None:
        try:
            checkpoint(request, result)
        except Exception as error:
            if isinstance(error, _JournalError):
                raise
            raise _JournalError("finalization checkpoint could not be persisted") from error

    def save(**changes: object) -> None:
        nonlocal result
        result = FinalizationResult.model_validate({**result.model_dump(), **changes})
        journal()

    def failure(error: Exception) -> Step:
        return error.status if isinstance(error, GitHubFinalizationError) else Step.FAILED

    journal()
    # Check identity before even the first remote write, including already-MERGED recovery.
    try:
        remote = github.readiness(request.target)
        _identity(request, remote)
        save(readiness_status=Step.SUCCEEDED, detail="")
        if remote.snapshot.state == "MERGED":
            if (
                previous is None
                or result.merge_status not in {Step.SUCCEEDED, Step.PENDING, Step.UNKNOWN}
                or result.verification_status is not Step.SUCCEEDED
                or remote.merge_commit_sha is None
                or (result.merge_sha is not None and result.merge_sha != remote.merge_commit_sha)
            ):
                raise GitHubFinalizationError(
                    "merged PR has no matching durable verification/merge evidence", status=Step.DEFERRED
                )
            save(merge_status=Step.SUCCEEDED, merge_sha=remote.merge_commit_sha)
        elif result.merge_status is Step.SUCCEEDED:
            raise GitHubFinalizationError("confirmed merge no longer matches remote state", status=Step.DEFERRED)
    except Exception as error:
        if isinstance(error, _JournalError):
            raise
        # Do not erase a previously confirmed merge when a later read fails.
        save(readiness_status=failure(error), detail=str(error))
        return result

    if result.comment_status is not Step.SUCCEEDED:
        save(comment_status=Step.PENDING)
        try:
            git.comment(request.target, body=_status_body(request, result, initial=True))
        except Exception as error:
            if isinstance(error, _JournalError):
                raise
            save(comment_status=Step.UNKNOWN, detail=str(error))
            return result
        save(comment_status=Step.SUCCEEDED)

    # Explicit link lookup is durable even for the empty set; never substitute () for failure.
    if result.links_status is not Step.SUCCEEDED:
        save(links_status=Step.PENDING)
        try:
            if remote.snapshot.state == "MERGED":
                raise GitHubFinalizationError("premerge linked-Issue snapshot is missing")
            references = github.linked_issues(request.target)
            snapshots = tuple(github.issue(reference) for reference in references)
            if any(snapshot.reference != reference for snapshot, reference in zip(snapshots, references, strict=True)):
                raise GitHubFinalizationError("premerge Issue identity changed")
            issues = tuple(
                IssueFinalizationResult(
                    reference=snapshot.reference,
                    snapshot=snapshot,
                    previous_state=snapshot.state,
                    state=snapshot.state,
                    assessment=assess_issue_completion(snapshot),
                )
                for snapshot in snapshots
            )
        except Exception as error:
            if isinstance(error, _JournalError):
                raise
            save(links_status=failure(error), detail=str(error))
        else:
            save(links_status=Step.SUCCEEDED, issues=issues)

    worktree: Path | None = None
    if result.links_status is Step.SUCCEEDED and result.verification_status is not Step.SUCCEEDED:
        save(verification_status=Step.PENDING)
        try:
            commands = git.finalization_commands(request.reviewed_snapshot)
            if not valid_finalization_commands(request.target, commands):
                raise GitHubFinalizationError("required repository verification entrypoint was not selected")
            allocated: list[Path] = []

            def allocation(path: Path) -> None:
                allocated.append(path)
                if on_allocated is not None:
                    try:
                        on_allocated(path)
                    except Exception as error:
                        raise _JournalError("worktree allocation could not be persisted") from error
                save(retained_worktrees=(*result.retained_worktrees, path))

            worktree = git.create_worktree(request.reviewed_snapshot, on_allocated=allocation)
            if worktree not in allocated:
                allocation(worktree)
            git.assert_verification_head(worktree, request.reviewed_snapshot)
            before = git.fingerprint(worktree, base_sha=context.head_sha)
            verification_context = context.model_copy(update={"phase": LoopPhase.VERIFY})
            verification = VerificationResult.model_validate(
                git.verify(worktree, context=verification_context, commands=commands).model_dump()
            )
            save(
                verification_commands=commands,
                verification_results=verification.command_results,
                verified_tree_fingerprint=verification.tree_fingerprint,
            )
            git.assert_verification_head(worktree, request.reviewed_snapshot)
            after = git.fingerprint(worktree, base_sha=context.head_sha)
            if (
                verification.context != verification_context
                or verification.status is not ExecutionStatus.COMPLETED
                or before != after
                or verification.tree_fingerprint != before
                or tuple(r.argv for r in verification.command_results) != commands
                or any(r.returncode != 0 for r in verification.command_results)
                or not commands
            ):
                raise GitHubFinalizationError("exact reviewed HEAD verification failed or source/HEAD changed")
        except Exception as error:
            if isinstance(error, _JournalError):
                raise
            save(verification_status=failure(error), detail=str(error))
        else:
            save(
                verification_status=Step.SUCCEEDED,
                verification_commands=commands,
                verification_results=verification.command_results,
                verified_tree_fingerprint=before,
            )

    if (
        result.links_status is Step.SUCCEEDED
        and result.verification_status is Step.SUCCEEDED
        and result.merge_status is not Step.SUCCEEDED
    ):
        save(merge_status=Step.PENDING)
        attempted_merge = False
        try:
            immediately_before = github.readiness(request.target)
            _identity(request, immediately_before)
            if immediately_before.snapshot.state != "OPEN":
                raise GitHubFinalizationError("PR changed state before guarded merge", status=Step.DEFERRED)
            if worktree is not None:
                git.assert_verification_head(worktree, request.reviewed_snapshot)
                if git.fingerprint(worktree, base_sha=context.head_sha) != result.verified_tree_fingerprint:
                    raise GitHubFinalizationError("verified worktree fingerprint changed immediately before merge")
            attempted_merge = True
            merge_sha = github.merge(
                request.target, expected_head_sha=context.head_sha, expected_snapshot=request.reviewed_snapshot
            )
        except Exception as error:
            if isinstance(error, _JournalError):
                raise
            # Only the adapter's uncertain write outcome can grant reconciliation
            # authority. Calling merge() can fail its preflight before any write.
            confirmed = None
            if attempted_merge and isinstance(error, GitHubFinalizationError) and error.status is Step.UNKNOWN:
                try:
                    confirmed = github.readiness(request.target)
                    _identity(request, confirmed)
                except Exception:
                    confirmed = None
            if (
                confirmed is not None
                and confirmed.snapshot.state == "MERGED"
                and confirmed.merge_commit_sha is not None
            ):
                save(merge_status=Step.SUCCEEDED, merge_sha=confirmed.merge_commit_sha)
            else:
                save(merge_status=failure(error), detail=str(error))
        else:
            save(merge_status=Step.SUCCEEDED, merge_sha=merge_sha)

    if result.merge_status is Step.SUCCEEDED:
        for index, prior in enumerate(result.issues):
            if (
                prior.comment_status is Step.SUCCEEDED
                and prior.close_status in {Step.SUCCEEDED, Step.DEFERRED}
                and prior.state is not None
            ):
                continue

            def issue_save(item: IssueFinalizationResult, index: int = index) -> None:
                items = list(result.issues)
                items[index] = item
                save(issues=tuple(items))

            item = prior
            try:
                snapshot = github.issue(item.reference)
                if snapshot.reference != item.reference:
                    raise GitHubFinalizationError("Issue snapshot identity changed")
                assessment = assess_issue_completion(snapshot)
                close = snapshot.state == "OPEN" and assessment.close_eligible
                item = item.model_copy(
                    update={
                        "assessment": assessment,
                        "state": snapshot.state,
                        "previous_state": item.previous_state or snapshot.state,
                        "comment_status": Step.PENDING,
                        "close_status": Step.PENDING if close else Step.DEFERRED,
                        "detail": assessment.reason,
                    }
                )
            except Exception as error:
                if isinstance(error, _JournalError):
                    raise
                issue_save(item.model_copy(update={"comment_status": failure(error), "detail": str(error)}))
                break
            issue_save(item)
            body = (
                f"{issue_progress_marker(request.target)}\nPR https://github.com/{request.target.repository.value}"
                f"/pull/{request.target.number} merged."
                f"\nReviewed HEAD: `{context.head_sha}`; merged range: `{context.head_sha}..{result.merge_sha}`."
                f"\nIssue state observed before progress update: {snapshot.state}; "
                f"assessment / remaining work: {assessment.reason}."
            )
            try:
                receipt = IssueUpdateReceipt.model_validate(
                    github.update_issue(item.reference, body=body, close=close).model_dump()
                )
                if receipt.reference != item.reference or (close and receipt.state != "CLOSED"):
                    raise GitHubFinalizationError(
                        "Issue update receipt does not confirm the requested identity/state",
                        status=Step.UNKNOWN,
                        comment_confirmed=receipt.reference == item.reference,
                    )
                # Save the confirmed comment and observed state before any further operation.
                updated_state = receipt.state
            except Exception as error:
                if isinstance(error, _JournalError):
                    raise
                issue_save(
                    item.model_copy(
                        update={
                            "comment_status": Step.SUCCEEDED
                            if isinstance(error, GitHubFinalizationError) and error.comment_confirmed
                            else failure(error),
                            "close_status": failure(error)
                            if close or (isinstance(error, GitHubFinalizationError) and error.comment_confirmed)
                            else Step.DEFERRED,
                            "state": None,
                            "detail": str(error),
                        }
                    )
                )
                break
            issue_save(
                item.model_copy(
                    update={
                        "comment_status": Step.SUCCEEDED,
                        "close_status": Step.SUCCEEDED if updated_state == "CLOSED" else Step.DEFERRED,
                        "state": updated_state,
                    }
                )
            )

    # A confirmed identical final status does not need another remote write.
    if (
        previous is not None
        and previous.final_comment_status is Step.SUCCEEDED
        and _status_body(request, previous) == _status_body(request, result)
    ):
        return result
    # Publish actual partial outcomes, not a premature success claim.
    save(final_comment_status=Step.PENDING)
    try:
        git.comment(request.target, body=_status_body(request, result))
    except Exception as error:
        save(final_comment_status=Step.UNKNOWN, detail=str(error))
    else:
        save(final_comment_status=Step.SUCCEEDED)
    return result
