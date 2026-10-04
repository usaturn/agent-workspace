"""Regression checks for finalization review findings, without remote writes."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from tools.herdr_pr_review.loop import resume_finalization, run_loop
from tools.herdr_pr_review.loop_finalize import finalization_succeeded, finalize_loop
from tools.herdr_pr_review.loop_finalize_models import (
    FinalizationStepStatus as Step,
)
from tools.herdr_pr_review.loop_finalize_models import IssueReference, IssueSnapshot, MergeReadiness
from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.loop_github import GitHubFinalizationAdapter, GitHubFinalizationError
from tools.herdr_pr_review.loop_models import LoopError, LoopStatus, LoopSummary, resolve_loop_settings
from tools.herdr_pr_review.models import LoopSettings, PullRequestTarget, Repository
from tools.herdr_pr_review.tests.finalization_fakes import FakeFinalizationGitHub
from tools.herdr_pr_review.tests.test_loop import FakeGit, FakePhases, FakeStore
from tools.herdr_pr_review.tests.test_loop_e2e import IsolatedGit, run_scenario
from tools.herdr_pr_review.tests.test_loop_github import FakeGitHub
from tools.herdr_pr_review.tests.test_loop_store import create_store

TARGET = PullRequestTarget(repository=Repository.PARENT, number=482)
ISSUE = IssueReference(repository="other/project", number=7, url="https://github.com/other/project/issues/7")


@pytest.mark.parametrize("failure", ["links", "verification"])
def test_final_comment_reports_unstarted_merge_after_failed_prerequisite(tmp_path: Path, failure: str) -> None:
    class FailureGit(FakeGit):
        def finalization_commands(self, snapshot: PullRequestSnapshot) -> tuple[tuple[str, ...], ...]:
            if failure == "verification":
                raise RuntimeError("verifier selection unavailable")
            return super().finalization_commands(snapshot)

    git = FailureGit(tmp_path)

    class FailureGitHub(FakeFinalizationGitHub):
        def linked_issues(self, target: PullRequestTarget) -> tuple[IssueReference, ...]:
            if failure == "links":
                raise RuntimeError("explicit links unavailable")
            return super().linked_issues(target)

    github = FailureGitHub(git.snapshot)
    result = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=FakeStore(tmp_path),
    )
    assert result.status is LoopStatus.FAILED and result.finalization is not None
    assert result.finalization.merge_status is Step.NOT_STARTED
    assert len(git.comments) == 2 and "merge=pending" in git.comments[0]
    assert "merge=not_started" in git.comments[-1]
    assert github.merge_writes == 0


@pytest.mark.parametrize("prior_status", [Step.NOT_STARTED, Step.FAILED, Step.DEFERRED])
def test_recovery_does_not_promote_rejected_merge_to_issue_write_authority(tmp_path: Path, prior_status: Step) -> None:
    git, store = FakeGit(tmp_path), FakeStore(tmp_path)
    github = FakeFinalizationGitHub(git.snapshot)
    github.fail_merge = True
    github.issues[ISSUE] = IssueSnapshot(reference=ISSUE, state="OPEN", body="- [x] Done", open_child_count=0)
    prior = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=github,
        store=store,
    )
    assert prior.finalization is not None and prior.finalization.verification_status is Step.SUCCEEDED
    request = next(event.finalization_request for event in store.events if event.finalization_request is not None)
    github.merged[TARGET] = "e" * 40  # External merge, not an owned controller write.
    result = finalize_loop(
        request,
        github=github,
        git=git,
        checkpoint=lambda _request, _result: None,
        context=prior.context,
        previous=prior.finalization.model_copy(update={"merge_status": prior_status}),
    )
    assert result.merge_status is prior_status and result.readiness_status is Step.DEFERRED
    assert not finalization_succeeded(result)
    assert github.merge_writes == 0 and github.issue_writes == []
    assert github.issues[ISSUE].state == "OPEN"


@pytest.mark.parametrize("rejection", [Step.DEFERRED, Step.FAILED])
def test_persisted_recovery_preserves_external_preflight_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rejection: Step
) -> None:
    remotes: list[FakeFinalizationGitHub] = []

    class ExternalMerge(FakeFinalizationGitHub):
        def merge(self, target: PullRequestTarget, **_kwargs: object) -> str:
            self.merged[target] = "e" * 40
            raise GitHubFinalizationError("external merge during preflight", status=rejection)

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        github = ExternalMerge(git.snapshot)
        github.issues[ISSUE] = IssueSnapshot(reference=ISSUE, state="OPEN", body="- [x] Done", open_child_count=0)
        remotes.append(github)
        return github

    _, prior, _, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair", github_factory=remote)
    assert prior.status is LoopStatus.FAILED and prior.finalization is not None
    assert prior.finalization.merge_status is rejection
    before = old_store.ledger_path(prior.context.run_id).read_bytes()
    store = create_store(old_store.main_root)
    assert store.load_finalization(prior.context.run_id, target).previous.merge_status is rejection
    (owner_path,) = tuple((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    owner = json.loads(owner_path.read_text())
    owner["pid"] = 1_073_741_823  # This owner belongs to the isolated fixture, never a real lease.
    owner_path.write_text(json.dumps(owner))
    recovered = resume_finalization(
        run_id=prior.context.run_id, target=target, git=git, github=remotes[0], store=store
    )
    assert recovered.status is LoopStatus.FAILED and recovered.finalization is not None
    assert recovered.finalization.merge_status is rejection
    assert remotes[0].merge_writes == 0 and remotes[0].issue_writes == []
    assert remotes[0].issues[ISSUE].state == "OPEN"
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == before


class RecoverableMerge(FakeFinalizationGitHub):
    """Rejects the first merge for a documented cause that the operator can resolve."""

    def __init__(self, snapshot: Callable[[PullRequestTarget], PullRequestSnapshot], *, status: Step) -> None:
        super().__init__(snapshot)
        self.status = status
        self.cause_resolved = False
        self.read_failure = False
        self.moved_head: str | None = None

    def readiness(self, target: PullRequestTarget) -> MergeReadiness:
        if self.read_failure:
            raise GitHubFinalizationError("GitHub operation failed: repos/x/pulls/482 (exit 1)")
        result = super().readiness(target)
        if self.moved_head is None:
            return result
        moved = result.snapshot.model_copy(update={"head_sha": self.moved_head})
        return result.model_copy(update={"snapshot": moved})

    def merge(self, target: PullRequestTarget, **kwargs: object) -> str:
        if not self.cause_resolved:
            raise GitHubFinalizationError("merge precondition is not met", status=self.status)
        return super().merge(target, **kwargs)  # type: ignore[arg-type]


def _recover_after_rejected_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rejection: Step
) -> tuple[LoopSummary, RecoverableMerge, IsolatedGit, PullRequestTarget, Path, str]:
    remotes: list[RecoverableMerge] = []

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        github = RecoverableMerge(git.snapshot, status=rejection)
        github.issues[ISSUE] = IssueSnapshot(reference=ISSUE, state="OPEN", body="- [x] Done", open_child_count=0)
        remotes.append(github)
        return github

    _, prior, _, git, store, target = run_scenario(tmp_path, monkeypatch, mode="repair", github_factory=remote)
    assert prior.status is LoopStatus.FAILED and prior.finalization is not None
    assert prior.finalization.merge_status is rejection
    assert remotes[0].merge_writes == 0 and remotes[0].issue_writes == []
    return prior, remotes[0], git, target, store.main_root, prior.context.run_id


def _recover(
    main_root: Path, run_id: str, target: PullRequestTarget, git: IsolatedGit, github: FakeFinalizationGitHub
) -> LoopSummary:
    store = create_store(main_root)
    (owner_path,) = tuple((store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    owner = json.loads(owner_path.read_text())
    owner["pid"] = 1_073_741_823  # This owner belongs to the isolated fixture, never a real lease.
    owner_path.write_text(json.dumps(owner))
    return resume_finalization(run_id=run_id, target=target, git=git, github=github, store=store)


def test_recovery_after_deferred_merge_completes_once_the_cause_is_resolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Documented procedure: do not merge by hand; rerun the latest summary's recovery command after the cause clears.
    _, github, git, target, main_root, run_id = _recover_after_rejected_merge(tmp_path, monkeypatch, Step.DEFERRED)
    comments_before = len(git.comments)
    early = _recover(main_root, run_id, target, git, github)  # CI is still pending
    assert early.status is LoopStatus.FAILED and early.finalization is not None
    assert early.finalization.merge_status is Step.DEFERRED
    assert early.context.run_id != run_id
    assert len(git.comments) == comments_before
    assert github.merge_writes == 0 and github.issue_writes == []
    github.cause_resolved = True
    recovered = _recover(main_root, early.context.run_id, target, git, github)  # the run the early recovery created
    assert recovered.status is LoopStatus.COMPLETED and recovered.finalization is not None
    assert recovered.finalization.merge_status is Step.SUCCEEDED
    assert github.merge_writes == 1 and github.issue_writes == [ISSUE]
    assert github.issues[ISSUE].state == "CLOSED"
    assert "merge=succeeded" in git.comments[-1]


def test_recovery_after_failed_merge_completes_once_the_cause_is_resolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, github, git, target, main_root, run_id = _recover_after_rejected_merge(tmp_path, monkeypatch, Step.FAILED)
    github.cause_resolved = True
    recovered = _recover(main_root, run_id, target, git, github)
    assert recovered.status is LoopStatus.COMPLETED and recovered.finalization is not None
    assert recovered.finalization.merge_status is Step.SUCCEEDED
    assert github.merge_writes == 1 and github.issue_writes == [ISSUE]
    assert github.issues[ISSUE].state == "CLOSED"


def _owner_session_dir(main_root: Path) -> object:
    store = create_store(main_root)
    (owner_path,) = tuple((store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    return json.loads(owner_path.read_text())["session_dir"]


def test_recovery_with_persisting_read_failure_is_refused_before_a_run_is_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, github, git, target, main_root, run_id = _recover_after_rejected_merge(tmp_path, monkeypatch, Step.FAILED)
    session_before, comments_before = _owner_session_dir(main_root), len(git.comments)
    github.read_failure = True
    with pytest.raises(GitHubFinalizationError):
        _recover(main_root, run_id, target, git, github)
    assert _owner_session_dir(main_root) == session_before  # no new run took over the owner record
    assert len(git.comments) == comments_before and github.merge_writes == 0 and github.issue_writes == []
    github.read_failure = False
    github.cause_resolved = True
    recovered = _recover(main_root, run_id, target, git, github)  # the original run ID still works
    assert recovered.status is LoopStatus.COMPLETED


def test_recovery_after_deferred_merge_is_refused_when_the_head_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A cause that needs a new commit (for example a CI fix) can never be recovered by this command.
    _, github, git, target, main_root, run_id = _recover_after_rejected_merge(tmp_path, monkeypatch, Step.DEFERRED)
    session_before = _owner_session_dir(main_root)
    github.cause_resolved = True
    github.moved_head = "f" * 40
    with pytest.raises(LoopError, match="does not match the current target/reviewed HEAD"):
        _recover(main_root, run_id, target, git, github)
    assert _owner_session_dir(main_root) == session_before
    assert github.merge_writes == 0 and github.issue_writes == []


def issue_state_scenario(
    tmp_path: Path, timing: str, *, fail_refresh: bool = False
) -> tuple[LoopSummary, FakeGit, FakeGitHub, FakeStore]:
    class AutoClose(FakeGitHub):
        issue_reads = 0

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
            endpoint = argv[2]
            method = argv[argv.index("--method") + 1] if "--method" in argv else "GET"
            if endpoint == "repos/other/project/issues/7" and method == "GET":
                self.issue_reads += 1
                if timing == "before-upsert" and self.issue_reads == 3:
                    self.issue_payload["state"] = "closed"
            response = super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)
            if endpoint.endswith("/merge") and method == "PUT" and timing == "at-merge":
                self.issue_payload["state"] = "closed"
            if endpoint == "repos/other/project/issues/7/comments" and method == "POST":
                if timing == "during-comment":
                    self.issue_payload["state"] = "closed"
                if fail_refresh:
                    self.fail_endpoint = "repos/other/project/issues/7"
            return response

    git, store = FakeGit(tmp_path), FakeStore(tmp_path)
    runner = AutoClose(TARGET)
    runner.pr["head"] = {"sha": git.head, "ref": "feature/issue-482", "repo": {"full_name": TARGET.repository.value}}
    runner.issue_payload["body"] = "- [ ] 残作業あり\n詳細は複数行で記載する。"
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
        store=store,
    )
    return summary, git, runner, store


@pytest.mark.parametrize(
    ("timing", "state", "close_status"),
    [
        ("none", "OPEN", Step.DEFERRED),
        ("at-merge", "CLOSED", Step.SUCCEEDED),
        ("before-upsert", "CLOSED", Step.SUCCEEDED),
        ("during-comment", "CLOSED", Step.SUCCEEDED),
    ],
)
def test_nonclose_progress_preserves_latest_observed_issue_state(
    tmp_path: Path, timing: str, state: str, close_status: Step
) -> None:
    summary, git, runner, store = issue_state_scenario(tmp_path, timing)
    assert summary.status is LoopStatus.COMPLETED and summary.finalization is not None
    (item,) = summary.finalization.issues
    assert item.state == state and item.close_status is close_status
    assert item.snapshot is not None and item.snapshot.state == "OPEN" and item.previous_state == "OPEN"
    assert item.assessment is not None and not item.assessment.close_eligible
    assert f"state={state}" in git.comments[-1]
    assert "Issue state observed before progress update:" in runner.comments[0]["body"]
    assert not any(call[2] == "repos/other/project/issues/7" for call in runner.writes)
    request = next(event.finalization_request for event in store.events if event.finalization_request is not None)
    writes = len(runner.writes)
    recovered = finalize_loop(
        request,
        github=GitHubFinalizationAdapter(tmp_path, runner=runner),
        git=git,
        checkpoint=lambda _request, _result: None,
        context=summary.context,
        previous=summary.finalization,
    )
    assert recovered.issues[0].state == state and len(runner.writes) == writes


def test_nonclose_state_refresh_failure_keeps_comment_receipt_and_is_retryable(tmp_path: Path) -> None:
    summary, git, runner, store = issue_state_scenario(tmp_path, "none", fail_refresh=True)
    assert summary.status is LoopStatus.FAILED and summary.finalization is not None
    (item,) = summary.finalization.issues
    assert item.comment_status is Step.SUCCEEDED and item.close_status is Step.UNKNOWN and item.state is None
    assert not finalization_succeeded(summary.finalization)
    assert len(runner.comments) == 1
    assert "state=unknown" in git.comments[-1]
    runner.fail_endpoint = None
    request = next(event.finalization_request for event in store.events if event.finalization_request is not None)
    writes = len(runner.writes)
    recovered = finalize_loop(
        request,
        github=GitHubFinalizationAdapter(tmp_path, runner=runner),
        git=git,
        checkpoint=lambda _request, _result: None,
        context=summary.context,
        previous=summary.finalization,
    )
    assert finalization_succeeded(recovered) and recovered.issues[0].state == "OPEN"
    assert len(runner.comments) == 1 and len(runner.writes) == writes


def test_unknown_issue_state_is_never_full_success(tmp_path: Path) -> None:
    summary, _, _, _ = issue_state_scenario(tmp_path, "none")
    assert summary.finalization is not None
    (item,) = summary.finalization.issues
    corrupted = summary.finalization.model_copy(update={"issues": (item.model_copy(update={"state": None}),)})
    assert not finalization_succeeded(corrupted)


@pytest.mark.parametrize(
    "document",
    [
        ".agents/skills/pr-review-fix-loop/SKILL.md",
        ".claude/skills/pr-review-fix-loop/SKILL.md",
        ".devcontainer/README.md",
        "tools/herdr_pr_review/interfaces.rst",
    ],
)
def test_issue_progress_docs_separate_observed_state_from_acceptance_completion(document: str) -> None:
    content = (Path(__file__).resolve().parents[3] / document).read_text()
    assert "GitHub 側の自動 close" in content
    assert "更新後に観測した state" in content
