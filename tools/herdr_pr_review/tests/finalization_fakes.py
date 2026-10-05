"""Mutable remote finalization state: no real GitHub operations."""

from collections.abc import Callable

from tools.herdr_pr_review.loop_finalize_models import (
    CheckEvidence,
    IssueReference,
    IssueSnapshot,
    IssueUpdateReceipt,
    MergeReadiness,
)
from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.loop_github import GitHubFinalizationError
from tools.herdr_pr_review.models import PullRequestTarget


class FakeFinalizationGitHub:
    def __init__(self, snapshot: Callable[[PullRequestTarget], PullRequestSnapshot]) -> None:
        self.snapshot = snapshot
        self.merged: dict[PullRequestTarget, str] = {}
        self.merge_writes = 0
        self.issue_writes: list[IssueReference] = []
        self.issues: dict[IssueReference, IssueSnapshot] = {}
        self.comments: dict[IssueReference, str] = {}
        self.effects: list[str] = []
        self.fail_issue: IssueReference | None = None
        self.fail_merge = False

    def readiness(self, target: PullRequestTarget) -> MergeReadiness:
        snapshot = self.snapshot(target)
        if target in self.merged:
            snapshot = snapshot.model_copy(update={"state": "MERGED"})
        return MergeReadiness(
            snapshot=snapshot,
            is_draft=False,
            mergeable="MERGEABLE",
            merge_state_status="CLEAN",
            checks=(CheckEvidence(name="CI", head_sha=snapshot.head_sha, status="completed", conclusion="success"),),
            merge_commit_sha=self.merged.get(target),
        )

    def linked_issues(self, target: PullRequestTarget) -> tuple[IssueReference, ...]:
        assert target not in self.merged, "links must be snapshotted before merge"
        self.effects.append("links")
        return tuple(self.issues)

    def issue(self, reference: IssueReference) -> IssueSnapshot:
        return self.issues[reference]

    def merge(
        self,
        target: PullRequestTarget,
        *,
        expected_head_sha: str,
        expected_snapshot: PullRequestSnapshot | None = None,
    ) -> str:
        actual = self.snapshot(target)
        assert actual.head_sha == expected_head_sha
        assert expected_snapshot is None or actual == expected_snapshot
        assert target not in self.merged, "confirmed merges must never repeat"
        self.effects.append("merge")
        if self.fail_merge:
            raise GitHubFinalizationError("merge denied")
        self.merge_writes += 1
        self.merged[target] = "e" * 40
        return "e" * 40

    def update_issue(self, reference: IssueReference, *, body: str, close: bool) -> IssueUpdateReceipt:
        assert self.merged, "Issue updates must follow confirmed merge"
        self.effects.append(f"issue-{reference.number}")
        if reference == self.fail_issue:
            raise GitHubFinalizationError("Issue write failed")
        self.issue_writes.append(reference)
        self.comments[reference] = body
        if close:
            self.issues[reference] = self.issues[reference].model_copy(update={"state": "CLOSED"})
        return IssueUpdateReceipt(reference=reference, state=self.issues[reference].state)
