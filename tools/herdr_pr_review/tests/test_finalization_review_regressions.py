"""Final branch review regressions: branch authority, quoted markers and recovery history."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import pytest

from tools.herdr_pr_review.loop import resume_finalization, run_loop
from tools.herdr_pr_review.loop_finalize import finalize_loop
from tools.herdr_pr_review.loop_finalize_models import FinalizationRequest, FinalizationResult, FinalizationStepStatus
from tools.herdr_pr_review.loop_git import GitAdapterError, GitPrAdapter, PullRequestSnapshot
from tools.herdr_pr_review.loop_github import GitHubFinalizationAdapter, GitHubFinalizationError
from tools.herdr_pr_review.loop_models import (
    Disposition,
    FindingClassification,
    LoopContext,
    LoopError,
    LoopEvent,
    LoopEventKind,
    LoopPhase,
    LoopStatus,
    resolve_loop_settings,
)
from tools.herdr_pr_review.models import LoopSettings, PullRequestTarget, Repository
from tools.herdr_pr_review.tests.finalization_fakes import FakeFinalizationGitHub
from tools.herdr_pr_review.tests.test_loop import FakeGit, FakePhases, FakeStore
from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario
from tools.herdr_pr_review.tests.test_loop_github import MERGE, FakeGitHub
from tools.herdr_pr_review.tests.test_loop_store import create_repo, create_store

TARGET = PullRequestTarget(repository=Repository.PARENT, number=482)


@pytest.mark.parametrize("pr_read", [1, 2, 3, 4])
def test_same_head_base_retarget_cannot_authorize_finalization(tmp_path: Path, pr_read: int) -> None:
    # Omitting base identity at the controller or adapter preflight authorizes the wrong destination.
    class Retargeted(FakeGitHub):
        reads = 0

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
                self.reads += 1
                if self.reads == pr_read:
                    self.pr["base"] = {"ref": "release/other", "sha": "f" * 40}
            return super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)

    git = FakeGit(tmp_path)
    runner = Retargeted(TARGET)
    runner.pr["base"] = {"ref": "main", "sha": "b" * 40}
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
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=0),
        git=git,
        github=GitHubFinalizationAdapter(tmp_path, runner=runner),
        store=FakeStore(tmp_path),
    )
    assert summary.status is LoopStatus.FAILED
    assert summary.finalization is not None
    assert summary.finalization.merge_sha is None
    assert len(runner.writes) == (1 if pr_read == 4 else 0)
    assert runner.comments == [] and runner.issue_payload["state"] == "open"


@pytest.mark.parametrize("full_snapshot", [False, True])
def test_adapter_confirmation_rejects_same_head_base_retarget(tmp_path: Path, full_snapshot: bool) -> None:
    class RetargetAfterMerge(FakeGitHub):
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
            if argv[2].endswith("/merge"):
                self.pr["base"] = {"ref": "release/other", "sha": "c" * 40}
            return result

    runner = RetargetAfterMerge(TARGET)
    runner.pr["base"] = {"ref": "main", "sha": "b" * 40}
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    reviewed = adapter.readiness(TARGET).snapshot
    with pytest.raises(GitHubFinalizationError) as error:
        adapter.merge(
            TARGET, expected_head_sha=reviewed.head_sha, expected_snapshot=reviewed if full_snapshot else None
        )
    assert error.value.status is FinalizationStepStatus.UNKNOWN
    assert len(runner.writes) == 1


@pytest.mark.parametrize("merged", [False, True])
def test_recovery_rejects_same_head_changed_base_before_new_run_or_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    merged: bool,
) -> None:
    _status, prior, _scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    before = old_store.ledger_path(prior.context.run_id).read_bytes()
    runner = FakeGitHub(target)
    if merged:
        runner.pr.update(state="closed", merged=True, merge_commit_sha=MERGE)
    snapshot = git.snapshot(target)
    runner.pr["head"] = {
        "sha": snapshot.head_sha,
        "ref": snapshot.head_branch,
        "repo": {"full_name": snapshot.head_repository},
    }
    runner.pr["base"] = {"ref": "release/other", "sha": "c" * 40}
    runner.runs = []
    runner.status_pages = [{"sha": snapshot.head_sha, "total_count": 0, "statuses": []}]
    store = create_store(old_store.main_root)
    with pytest.raises(LoopError):
        resume_finalization(
            run_id=prior.context.run_id,
            target=target,
            git=git,
            github=GitHubFinalizationAdapter(old_store.main_root, runner=runner),
            store=store,
        )
    assert runner.writes == [] and not tuple(store.session_dir.glob("*.json"))
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == before


def test_legacy_missing_base_remains_readable_but_cannot_authorize_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _status, prior, _scenario, _git, store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    ledger = store.ledger_path(prior.context.run_id)
    payload = json.loads(ledger.read_text())
    for event in payload["events"]:
        if event["finalization_request"] is not None:
            event["finalization_request"]["reviewed_snapshot"].pop("base_branch", None)
    ledger.write_text(json.dumps(payload))
    before = ledger.read_bytes()
    assert store.load_run(prior.context.run_id).schema_version == 1
    with pytest.raises(LoopError, match="base"):
        store.load_finalization(prior.context.run_id, target)
    assert ledger.read_bytes() == before


@pytest.mark.parametrize("base", [None, {}, {"ref": ""}])
def test_missing_normal_base_identity_cannot_authorize_merge(tmp_path: Path, base: dict[str, str] | None) -> None:
    runner = FakeGitHub(TARGET)
    if base is None:
        runner.pr.pop("base", None)
    else:
        runner.pr["base"] = base
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).merge(TARGET, expected_head_sha=runner.pr["head"]["sha"])
    assert runner.writes == []


@pytest.mark.parametrize("base", ["release/reviewed", None])
def test_git_snapshot_requires_explicit_actual_base(tmp_path: Path, base: str | None) -> None:
    from tools.herdr_pr_review.tests.test_loop_git import FakeRunner

    root = create_repo(tmp_path)
    subprocess.run(
        ["git", "-C", str(root), "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git"], check=True
    )

    class BaseRunner(FakeRunner):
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
            if tuple(argv[:3]) == ("gh", "pr", "view"):
                payload = json.loads(result.stdout)
                if base is None:
                    payload.pop("baseRefName", None)
                else:
                    payload["baseRefName"] = base
                return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
            return result

    adapter = GitPrAdapter(root, runner=BaseRunner("a" * 40))
    if base is None:
        with pytest.raises(GitAdapterError):
            adapter.snapshot(TARGET)
    else:
        snapshot = adapter.snapshot(TARGET)
        assert snapshot.base_branch == "release/reviewed"


@pytest.mark.parametrize("field", ["finding_id", "original_reason", "decision_reason"])
@pytest.mark.parametrize(
    "marker",
    [
        "<!-- review-fix-planning:agent:another-agent -->",
        "<!-- review-fix-planning:agent:maatlog-pr-review-loop -->",
        "<!-- review-fix-planning:round:1:" + "a" * 40 + " -->",
        "<!-- review-records:v1:start --> <!-- review-records:v1:end -->",
    ],
)
def test_quoted_reserved_markers_render_through_real_helper_and_recover(
    tmp_path: Path,
    marker: str,
    field: Literal["finding_id", "original_reason", "decision_reason"],
) -> None:
    # Raw marker interpolation rejects valid plans; relaxing helper validation would overwrite unowned comments.
    root = create_repo(tmp_path)
    subprocess.run(
        ["git", "-C", str(root), "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git"], check=True
    )
    own = "<!-- review-fix-planning:agent:maatlog-pr-review-loop -->"
    user_comment: dict[str, Any] = {"id": 9, "body": own + "\nUser-owned text", "author_association": "NONE"}
    comments = [user_comment.copy()]
    reject_final = True

    def runner(
        args: Sequence[str],
        *,
        input_text: str | None = None,
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        assert cwd == root
        command = tuple(args)
        if command[:3] == ("gh", "pr", "view"):
            return subprocess.CompletedProcess(
                command, 0, json.dumps({"number": 482, "url": "https://github.com/usaturn/maatlog-poc/pull/482"}), ""
            )
        if "--paginate" in command:
            return subprocess.CompletedProcess(command, 0, json.dumps(comments), "")
        body = json.loads(input_text or "{}")["body"]
        if reject_final and "merge=succeeded" in body:
            return subprocess.CompletedProcess(command, 1, "", "temporary final comment failure")
        if "POST" in command:
            comments.append({"id": 12, "body": body, "author_association": "OWNER"})
        else:
            assert "PATCH" in command and "repos/usaturn/maatlog-poc/issues/comments/12" in command
            comments[1]["body"] = body
        return subprocess.CompletedProcess(
            command, 0, json.dumps({"id": 12, "html_url": "https://example.invalid/comment/12"}), ""
        )

    adapter = GitPrAdapter(root, comment_runner=runner)
    adapter.comment(TARGET, body="safe control")
    assert len(comments) == 2 and comments[0] == user_comment

    class CommentGit(FakeGit):
        def comment(self, target: PullRequestTarget, *, body: str) -> None:
            adapter.comment(target, body=body)

    git = CommentGit(tmp_path)
    quoted = "Quoted `" + marker + "` is documentation, not an owned marker."
    values = {"finding_id": "F1", "original_reason": "safe original", "decision_reason": "safe policy", field: quoted}
    classification = FindingClassification(
        **values,
        original_disposition=Disposition.SKIP,
        final_disposition=Disposition.SKIP,
    )
    request = FinalizationRequest(
        target=TARGET,
        reviewed_snapshot=git.snapshot(TARGET),
        review_completed=True,
        final_classifications=(classification,),
        fixes_made=False,
    )
    context = LoopContext(
        run_id="quoted",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=TARGET.repository,
        pr_number=TARGET.number,
        head_sha=git.head,
    )
    checkpoints: list[tuple[FinalizationRequest, FinalizationResult]] = []
    github = FakeFinalizationGitHub(git.snapshot)
    result = finalize_loop(
        request, github=github, git=git, checkpoint=lambda req, res: checkpoints.append((req, res)), context=context
    )
    assert result.merge_status is FinalizationStepStatus.SUCCEEDED
    assert result.final_comment_status is FinalizationStepStatus.UNKNOWN
    assert len(comments) == 2 and comments[0] == user_comment
    assert "&lt;!--" in comments[1]["body"]
    assert all(getattr(req.final_classifications[0], field) == quoted for req, _res in checkpoints)
    reject_final = False
    recovered = finalize_loop(
        request,
        github=github,
        git=git,
        checkpoint=lambda req, res: checkpoints.append((req, res)),
        context=context,
        previous=result,
    )
    assert recovered.final_comment_status is FinalizationStepStatus.SUCCEEDED
    assert github.merge_writes == 1 and len(comments) == 2 and comments[0] == user_comment
    assert comments[1]["body"].startswith(own + "\n") and "merge=succeeded" in comments[1]["body"]
    assert comments[1]["body"].count(own) == 1
    with pytest.raises(GitAdapterError):  # the real helper still rejects raw injected markers
        adapter.comment(TARGET, body=quoted)
    assert comments[0] == user_comment


@pytest.mark.parametrize("ancestor_summary", [True, False])
def test_repeated_interrupted_recovery_preserves_original_workflow_history(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ancestor_summary: bool,
) -> None:
    # Looking only at the immediate recovery ledger loses all PLAN/IMPLEMENTATION events.
    _status, prior, scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    ancestor = old_store.ledger_path(prior.context.run_id)
    if not ancestor_summary:
        payload = json.loads(ancestor.read_text())
        payload.update(state="running", summary=None)
        ancestor.write_text(json.dumps(payload))
    before = ancestor.read_bytes()
    github = FakeFinalizationGitHub(git.snapshot)
    github.merged[target] = "e" * 40
    pushes, workers = tuple(git.pushes), tuple(scenario.worker_calls)
    prior_id = prior.context.run_id
    immutable: dict[Path, bytes] = {ancestor: before}

    class Interrupted(BaseException):
        pass

    for _ in range(2):
        store = create_store(old_store.main_root)
        append = store.append_event

        def interrupted(run_id: str, event: LoopEvent, append: Callable[[str, LoopEvent], None] = append) -> None:
            if event.kind is LoopEventKind.FINALIZATION_CHECKPOINT:
                raise Interrupted
            append(run_id, event)

        for owner in (old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"):
            payload = json.loads(owner.read_text())
            payload["pid"] = 1_073_741_823
            owner.write_text(json.dumps(payload))
        with monkeypatch.context() as fault:
            fault.setattr(store, "append_event", interrupted)
            with pytest.raises(Interrupted):
                resume_finalization(run_id=prior_id, target=target, git=git, github=github, store=store)
        (ledger,) = tuple(store.session_dir.glob("*.json"))
        immutable[ledger] = ledger.read_bytes()
        prior_id = ledger.stem

    for owner in (old_store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"):
        payload = json.loads(owner.read_text())
        payload["pid"] = 1_073_741_823
        owner.write_text(json.dumps(payload))
    recovered = resume_finalization(
        run_id=prior_id, target=target, git=git, github=github, store=create_store(old_store.main_root)
    )
    assert recovered.status is LoopStatus.COMPLETED and recovered.previous_run_id == prior_id
    assert recovered.rounds_completed == 2 and recovered.implementation_starts == 1
    assert recovered.rounds == prior.rounds
    assert recovered.disposition_counts == prior.disposition_counts
    assert recovered.spec_paths == prior.spec_paths
    assert recovered.finalization is not None
    evidence = old_store.load_finalization(recovered.context.run_id, target)
    assert len(evidence.request.fix_history) == 1 and evidence.request.fix_history[0].commit_sha == git.pushes[0]
    assert tuple(git.pushes) == pushes and tuple(scenario.worker_calls) == workers and github.merge_writes == 0
    assert all(path.read_bytes() == data for path, data in immutable.items())


@pytest.mark.parametrize("full_snapshot", [False, True])
def test_advancing_same_base_branch_does_not_invalidate_review(tmp_path: Path, full_snapshot: bool) -> None:
    # Capturing base commit SHA instead of branch identity would reject ordinary base advancement.
    class AdvancingBase(FakeGitHub):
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
            if argv[2].endswith("/merge"):
                self.pr["base"] = {"ref": "release/reviewed", "sha": "d" * 40}
            return result

    runner = AdvancingBase(TARGET)
    runner.pr["base"] = {"ref": "release/reviewed", "sha": "b" * 40}
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    reviewed = adapter.readiness(TARGET).snapshot
    assert reviewed.base_branch == "release/reviewed"
    runner.pr["base"]["sha"] = "c" * 40  # before preflight as well as after the write
    merged = adapter.merge(
        TARGET, expected_head_sha=reviewed.head_sha, expected_snapshot=reviewed if full_snapshot else None
    )
    assert merged == MERGE and len(runner.writes) == 1


@pytest.mark.parametrize("repairs", [0, 1])
def test_controller_terminal_and_postpush_base_identity_are_guarded(tmp_path: Path, repairs: int) -> None:
    class RetargetedGit(FakeGit):
        def snapshot(self, target: PullRequestTarget) -> PullRequestSnapshot:
            snapshot = super().snapshot(target)
            if (repairs and self.pushes) or (not repairs and self.snapshot_calls == 2):
                return snapshot.model_copy(update={"base_branch": "release/other"})
            return snapshot

    git, store = RetargetedGit(tmp_path), FakeStore(tmp_path)
    github = FakeFinalizationGitHub(git.snapshot)
    summary = run_loop(
        target=TARGET,
        settings=resolve_loop_settings(LoopSettings()),
        phases=FakePhases(fixes_before_resolved=repairs),
        git=git,
        github=github,
        store=store,
    )
    assert summary.status is LoopStatus.FAILED and summary.finalization is None
    assert github.merge_writes == 0 and github.issue_writes == []
    assert len(git.pushes) == repairs


@pytest.mark.parametrize("legacy_guard", ["git", "adapter", "finalizer"])
def test_legacy_snapshot_cannot_authorize_new_finalization(tmp_path: Path, legacy_guard: str) -> None:
    git = FakeGit(tmp_path)
    legacy = git.snapshot(TARGET).model_copy(update={"base_branch": None})
    if legacy_guard == "git":
        with pytest.raises(GitAdapterError, match="base"):
            GitPrAdapter.assert_snapshot_unchanged(legacy, git.snapshot(TARGET))
    elif legacy_guard == "adapter":
        runner = FakeGitHub(TARGET)
        runner.pr["head"] = {
            "sha": git.head,
            "ref": legacy.head_branch,
            "repo": {"full_name": TARGET.repository.value},
        }
        with pytest.raises(GitHubFinalizationError, match="base"):
            GitHubFinalizationAdapter(tmp_path, runner=runner).merge(
                TARGET,
                expected_head_sha=git.head,
                expected_snapshot=legacy,
            )
        assert runner.writes == []
    else:
        github = FakeFinalizationGitHub(git.snapshot)
        request = FinalizationRequest(
            target=TARGET, reviewed_snapshot=legacy, review_completed=True, final_classifications=(), fixes_made=False
        )
        context = LoopContext(
            run_id="legacy",
            round_number=0,
            phase=LoopPhase.REVIEW,
            repository=TARGET.repository,
            pr_number=TARGET.number,
            head_sha=git.head,
        )
        result = finalize_loop(request, github=github, git=git, checkpoint=lambda _req, _res: None, context=context)
        assert result.readiness_status is FinalizationStepStatus.DEFERRED
        assert git.comments == [] and github.merge_writes == 0


def test_durable_zero_fix_quoted_reason_recovery_uses_real_comment_helper(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.herdr_pr_review.loop_worker as worker
    from tools.herdr_pr_review.tests.test_loop_e2e import IsolatedGit

    original_reason = "Quoted `<!-- review-fix-planning:agent:another-agent -->` is an example."
    policy_reason = "Skip the documented `<!-- review-records:v1:start -->` and\n`<!-- review-records:v1:end -->`."
    write_input = worker.write_current_input

    def quoted_input(request_path: Path, *, main_root: Path, payload: bytes) -> dict[str, str]:
        data = json.loads(payload)
        for finding in data.get("findings", []):
            if "original_disposition" in finding:  # controlled planner input, validated by the real worker
                finding.update(reason=original_reason, decision_reason=policy_reason)
        return write_input(request_path, main_root=main_root, payload=json.dumps(data).encode())

    monkeypatch.setattr(worker, "write_current_input", quoted_input)
    posted: list[dict[str, Any]] = []
    reject_final = True
    remotes: list[FakeFinalizationGitHub] = []

    def remote(git: IsolatedGit) -> FakeFinalizationGitHub:
        def comments(
            args: Sequence[str],
            *,
            input_text: str | None = None,
            cwd: Path | None = None,
        ) -> subprocess.CompletedProcess[str]:
            assert cwd == git.repo_root
            command = tuple(args)
            if command[:3] == ("gh", "pr", "view"):
                response: Any = {"number": 482, "url": "https://github.com/usaturn/maatlog-poc/pull/482"}
            elif "--paginate" in command:
                response = posted
            else:
                body = json.loads(input_text or "{}")["body"]
                if reject_final and "merge=succeeded" in body:
                    return subprocess.CompletedProcess(command, 1, "", "temporary final comment failure")
                if "POST" in command:
                    posted.append({"id": 12, "body": body, "author_association": "OWNER"})
                else:
                    assert "PATCH" in command and "repos/usaturn/maatlog-poc/issues/comments/12" in command
                    posted[0]["body"] = body
                response = {"id": 12, "html_url": "https://example.invalid/comment/12"}
            return subprocess.CompletedProcess(command, 0, json.dumps(response), "")

        adapter = GitPrAdapter(git.repo_root, comment_runner=comments)
        monkeypatch.setattr(git, "comment", adapter.comment)
        github = FakeFinalizationGitHub(git.snapshot)
        remotes.append(github)
        return github

    _status, prior, scenario, git, store, target = run_scenario(
        tmp_path,
        monkeypatch,
        mode="skip-hold",
        dispositions=("skip",),
        github_factory=remote,
    )
    assert prior.status is LoopStatus.FAILED and prior.finalization is not None
    assert prior.finalization.merge_status is FinalizationStepStatus.SUCCEEDED
    assert prior.finalization.final_comment_status is FinalizationStepStatus.UNKNOWN
    assert len(posted) == 1 and "merge=pending" in posted[0]["body"]
    evidence = store.load_finalization(prior.context.run_id, target)
    classification = evidence.request.final_classifications[0]
    assert classification.original_reason == original_reason and classification.decision_reason == policy_reason
    ledger = store.ledger_path(prior.context.run_id)
    before = ledger.read_bytes()
    for event in evidence.record.events:
        if event.finalization_request is not None:
            assert event.finalization_request.final_classifications[0] == classification
    (owner_path,) = tuple((store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    owner = json.loads(owner_path.read_text())
    owner["pid"] = 1_073_741_823  # this test's isolated owner, not a real controller
    owner_path.write_text(json.dumps(owner))
    workers = tuple(scenario.worker_calls)
    reject_final = False
    github = remotes[0]
    recovered = resume_finalization(
        run_id=prior.context.run_id,
        target=target,
        git=git,
        github=github,
        store=create_store(store.main_root),
    )
    assert recovered.status is LoopStatus.COMPLETED
    assert recovered.rounds_completed == 1 and recovered.implementation_starts == 0
    assert len(posted) == 1 and "merge=succeeded" in posted[0]["body"] and "&lt;!--" in posted[0]["body"]
    assert github.merge_writes == 1 and tuple(scenario.worker_calls) == workers and git.pushes == []
    assert ledger.read_bytes() == before
