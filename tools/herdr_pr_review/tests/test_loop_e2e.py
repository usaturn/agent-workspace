from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal, cast

import pytest

import tools.herdr_pr_review.loop_artifacts as loop_artifacts
import tools.herdr_pr_review.loop_worker as loop_worker
from tools.herdr_pr_review.config import load_skill_syntax
from tools.herdr_pr_review.fake_herdr import AgentScript, FakeClock, FakeHerdr, LaunchFailure
from tools.herdr_pr_review.herdr import AgentInfo
from tools.herdr_pr_review.loop import run_loop
from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.loop_models import (
    ExecutionStatus,
    LoopContext,
    LoopStatus,
    LoopSummary,
    VerificationCommandResult,
    VerificationResult,
)
from tools.herdr_pr_review.loop_phases import HerdrLoopPhases
from tools.herdr_pr_review.loop_store import LoopStore
from tools.herdr_pr_review.loop_worker import (
    WorkerRequest,
    complete_implementation,
    complete_plan,
    complete_review,
    inspect_request,
    prepare_review,
)
from tools.herdr_pr_review.models import PullRequestTarget, Repository, ReviewConfig
from tools.herdr_pr_review.tests.finalization_fakes import FakeFinalizationGitHub


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        shell=False,
    )
    return result.stdout.strip()


def _initialize_isolated_repo(root: Path, remote: Path) -> str:
    root.mkdir(parents=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Loop E2E")
    _git(root, "config", "user.email", "loop-e2e@example.invalid")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git")
    source = root / "src" / "module.py"
    source.parent.mkdir(parents=True)
    source.write_text("VALUE = 'before'\n", encoding="utf-8")
    _git(root, "add", "src/module.py")
    _git(root, "commit", "-m", "initial PR head")
    head = _git(root, "rev-parse", "HEAD")
    remote.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "--git-dir", str(remote), "fetch", str(root), f"{head}:refs/heads/feature/loop"],
        check=True,
        capture_output=True,
        text=True,
    )
    return head


class IsolatedGit:
    """Real temporary worktrees and commits with a local bare remote standing in for GitHub."""

    def __init__(self, root: Path, remote: Path, worktrees: Path, *, failure: str | None = None) -> None:
        self.repo_root = root
        self.remote = remote
        self.worktrees = worktrees
        self.failure = failure
        self.created: list[Path] = []
        self.verifications: list[tuple[tuple[str, ...], ...]] = []
        self.push_attempts: list[str] = []
        self.pushes: list[str] = []
        self.comments: list[str] = []
        self.comment_attempts = 0
        self.removed: list[Path] = []
        self._snapshots: dict[str, PullRequestSnapshot] = {}

    @staticmethod
    def assert_snapshot_unchanged(expected: PullRequestSnapshot, actual: PullRequestSnapshot) -> None:
        if expected != actual:
            raise RuntimeError("isolated fake GitHub head changed")

    def snapshot(self, target: PullRequestTarget) -> PullRequestSnapshot:
        head = subprocess.run(
            ["git", "--git-dir", str(self.remote), "rev-parse", "refs/heads/feature/loop"],
            check=True,
            capture_output=True,
            text=True,
            shell=False,
        ).stdout.strip()
        snapshot = PullRequestSnapshot(
            target=target,
            head_repository=target.repository.value,
            base_branch="main",
            head_branch="feature/loop",
            head_sha=head,
            state="OPEN",
        )
        self._snapshots[head] = snapshot
        return snapshot

    def create_worktree(
        self,
        snapshot: PullRequestSnapshot,
        *,
        on_allocated: Callable[[Path], None] | None = None,
    ) -> Path:
        path = self.worktrees / f"wt-{len(self.created) + 1}"
        path.parent.mkdir(parents=True, exist_ok=True)
        if on_allocated is not None:
            on_allocated(path)
        _git(self.repo_root, "worktree", "add", "--detach", str(path), snapshot.head_sha)
        self.created.append(path)
        return path

    def changed_files(self, worktree: Path, *, base_sha: str) -> tuple[str, ...]:
        tracked = _git(worktree, "diff", "--name-only", base_sha).splitlines()
        untracked = _git(worktree, "ls-files", "--others", "--exclude-standard").splitlines()
        return tuple(sorted(set(tracked) | set(untracked)))

    def fingerprint(self, worktree: Path, *, base_sha: str) -> str:
        del base_sha
        digest = hashlib.sha256()
        for path in sorted(item for item in worktree.rglob("*") if item.is_file() and item.name != ".git"):
            relative = path.relative_to(worktree).as_posix()
            digest.update(relative.encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
        return digest.hexdigest()

    def verify(
        self,
        worktree: Path,
        *,
        context: LoopContext,
        commands: tuple[tuple[str, ...], ...],
    ) -> VerificationResult:
        self.verifications.append(commands)
        failed = self.failure == "verification"
        results = tuple(
            VerificationCommandResult(
                argv=command,
                returncode=1 if failed else 0,
                stdout="",
                stderr="fake related check failed" if failed else "",
            )
            for command in commands
        )
        return VerificationResult(
            context=context,
            status=ExecutionStatus.FAILED if failed else ExecutionStatus.COMPLETED,
            checked_head_sha=context.head_sha,
            commands=tuple(" ".join(command) for command in commands),
            detail="fake related check failed" if failed else "isolated related checks passed",
            command_results=results,
            tree_fingerprint=self.fingerprint(worktree, base_sha=context.head_sha),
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
        assert self.fingerprint(worktree, base_sha=base_sha) == verified_fingerprint
        _git(worktree, "add", "--", *changed_files)
        _git(worktree, "commit", "-m", message)
        return _git(worktree, "rev-parse", "HEAD")

    def push(self, snapshot: PullRequestSnapshot, *, commit_sha: str) -> None:
        self.push_attempts.append(commit_sha)
        if self.failure == "push":
            raise RuntimeError("fake GitHub rejected the push")
        incoming_ref = "refs/maatlog-test/incoming"
        subprocess.run(
            ["git", "--git-dir", str(self.remote), "fetch", str(self.repo_root), f"{commit_sha}:{incoming_ref}"],
            check=True,
            capture_output=True,
            text=True,
            shell=False,
        )
        subprocess.run(
            [
                "git",
                "--git-dir",
                str(self.remote),
                "update-ref",
                "refs/heads/feature/loop",
                incoming_ref,
                snapshot.head_sha,
            ],
            check=True,
            capture_output=True,
            text=True,
            shell=False,
        )
        subprocess.run(
            ["git", "--git-dir", str(self.remote), "update-ref", "-d", incoming_ref],
            check=True,
            capture_output=True,
            text=True,
            shell=False,
        )
        self.pushes.append(commit_sha)

    def comment(self, target: PullRequestTarget, *, body: str) -> None:
        del target
        self.comment_attempts += 1
        if self.failure == "comment":
            raise RuntimeError("fake PR comment service failed")
        self.comments.append(body)

    def finalization_commands(self, snapshot: PullRequestSnapshot) -> tuple[tuple[str, ...], ...]:
        assert snapshot == self.snapshot(snapshot.target)
        return (("./scripts/ci/verify-devenv.sh",),)

    def assert_verification_head(self, worktree: Path, snapshot: PullRequestSnapshot) -> None:
        assert _git(worktree, "rev-parse", "HEAD") == snapshot.head_sha

    def remove_worktree(self, worktree: Path) -> None:
        _git(self.repo_root, "worktree", "remove", "--force", str(worktree))
        self.removed.append(worktree)


class WorkerGitMetadata:
    """Fake PR API metadata for review workers; all commits live in the local bare fixture."""

    def __init__(self, git: IsolatedGit) -> None:
        self.git = git

    def snapshot(self, target: PullRequestTarget) -> PullRequestSnapshot:
        return self.git.snapshot(target)

    def prepare_snapshot_head(self, snapshot: PullRequestSnapshot, *, expected_sha: str) -> None:
        if snapshot.head_sha != expected_sha:
            raise RuntimeError("fake PR API head did not match the request")


class WorkerHerdr(FakeHerdr):
    def __init__(
        self,
        clock: FakeClock,
        launches: Mapping[str, Sequence[AgentScript | LaunchFailure]],
        *,
        callback: Callable[[str], None],
    ) -> None:
        super().__init__(clock, launches)
        self.callback = callback

    def prompt_agent(self, target: str, text: str, *, timeout_ms: int) -> AgentInfo:
        self.callback(target)
        return super().prompt_agent(target, text, timeout_ms=timeout_ms)


class Scenario:
    def __init__(
        self,
        *,
        root: Path,
        store: LoopStore,
        git: IsolatedGit,
        mode: str,
        dispositions: tuple[str, ...],
    ) -> None:
        self.root = root
        self.store = store
        self.git = git
        self.mode = mode
        self.dispositions = dispositions
        self.worker_calls: list[tuple[str, int]] = []
        self.reviewed_rounds: list[int] = []
        self.inspected_executor_requests: list[tuple[str, ...]] = []
        self._review_request_paths: list[Path] = []
        self.previous_review_snapshots: list[str] = []
        self.current_review_ids: list[tuple[str, ...]] = []

    def __call__(self, _pane_id: str) -> None:
        ledger_paths = tuple(self.store.session_dir.glob("*.json"))
        assert len(ledger_paths) == 1
        record = self.store.load_run(ledger_paths[0].stem)
        assert record.current_worker_requests
        pointer = record.current_worker_requests[-1]
        request_path = self.store.session_dir / pointer.path
        request = WorkerRequest.model_validate_json(request_path.read_text(encoding="utf-8"))
        path = self.store.session_dir / request.input_path
        self.worker_calls.append((request.role, request.context.round_number))

        if request.role == "reviewer":
            self._review_request_paths.append(request_path)
            self.reviewed_rounds.append(request.context.round_number)
            findings: list[dict[str, object]] = (
                []
                if self._review_is_clean(request.context.round_number)
                else [{"id": "F1", "content": "Update the module value"}]
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            input_payload = json.dumps({"schema_version": 1, "findings": findings})
            loop_worker.write_current_input(request_path, main_root=self.root, payload=input_payload.encode())
            prepared = prepare_review(request_path, main_root=self.root, model_name="fake-reviewer")
            previous_review = prepared.get("previous_review")
            if previous_review is not None:
                previous_path = Path(str(previous_review))
                self.previous_review_snapshots.append(previous_path.read_text(encoding="utf-8"))
            draft = Path(str(prepared["draft"]))
            draft.write_text("# Isolated fake review\n", encoding="utf-8")
            result = complete_review(
                request_path,
                main_root=self.root,
                state_file=Path(str(prepared["state_file"])),
                findings_path=path,
            )
            self.current_review_ids.append(tuple(finding.id for finding in result.findings))
            return

        if request.role == "planner":
            if self.mode == "stale-phase" and request.context.round_number == 0:
                stale = self._review_request_paths[0]
                with pytest.raises(loop_worker.WorkerRequestError):
                    complete_plan(stale, main_root=self.root, findings_path=path)
                return
            if self.mode == "malformed-plan" and request.context.round_number == 0:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{"findings": []}', encoding="utf-8")
                with pytest.raises(loop_worker.WorkerOperationError):
                    complete_plan(request_path, main_root=self.root, findings_path=path)
                return
            findings = []
            if not self._review_is_clean(request.context.round_number):
                finding_id = "reviewer-1:F1"
                disposition = self.dispositions[min(request.context.round_number, len(self.dispositions) - 1)]
                finding: dict[str, object] = {
                    "id": finding_id,
                    "original_disposition": disposition,
                    "reason": "isolated review reproduced the finding",
                    "decision_reason": "apply the selected loop disposition",
                }
                hold_will_be_fixed = (
                    disposition == "hold" and request.settings is not None and request.settings.hold_action == "fix"
                )
                if disposition == "fix" or hold_will_be_fixed:
                    finding.update(
                        {
                            "fix_approach": "change the exported module value",
                            "change_targets": ["src/"],
                            "verification": "run the focused module check",
                            "verification_argv": [["uv", "run", "pytest", "tests/test_module.py"]],
                        }
                    )
                findings.append(finding)
            loop_worker.write_current_input(
                request_path,
                main_root=self.root,
                payload=json.dumps({"schema_version": 1, "findings": findings}).encode(),
            )
            complete_plan(request_path, main_root=self.root, findings_path=path)
            return

        assert request.role == "executor"
        evidence = inspect_request(request_path, main_root=self.root)
        adopted = tuple(cast(tuple[str, ...], evidence["adopted_finding_ids"]))
        assert adopted == request.adopted_finding_ids
        assert evidence["spec_path"] is not None and evidence["spec_sha256"] is not None
        self.inspected_executor_requests.append(adopted)
        assert request.worktree is not None
        (request.worktree / "src" / "module.py").write_text("VALUE = 'after'\n", encoding="utf-8")
        payload = {
            "schema_version": 1,
            "result": {
                "status": "completed",
                "adopted_finding_ids": list(adopted),
                "changed_files": ["src/module.py"],
                "detail": "repair applied in the controller-owned worktree",
            },
        }
        loop_worker.write_current_input(request_path, main_root=self.root, payload=json.dumps(payload).encode())
        complete_implementation(request_path, main_root=self.root, result_json=path)

    def _review_is_clean(self, round_number: int) -> bool:
        if self.mode == "limit":
            return False
        if self.mode == "stale-phase" and round_number == 0:
            return False
        if self.mode == "malformed-plan" and round_number == 0:
            return False
        return round_number > 0


def run_scenario(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mode: str,
    dispositions: tuple[str, ...] = ("fix",),
    hold_action: Literal["skip", "fix"] = "skip",
    max_iterations: int = 3,
    github_factory: Callable[[IsolatedGit], FakeFinalizationGitHub] | None = None,
) -> tuple[LoopStatus, LoopSummary, Scenario, IsolatedGit, LoopStore, PullRequestTarget]:
    root = tmp_path / "parent"
    remote = tmp_path / "github-fake.git"
    _initialize_isolated_repo(root, remote)
    old_review = root / "reviews" / "#482-feature-loop" / "fake-reviewer.md"
    old_review.parent.mkdir(parents=True)
    old_review.write_text(
        "# Prior model report\n\n## Review history\n\n"
        "| Reviewed at (UTC) | HEAD | Mode |\n| --- | --- | --- |\n"
        "| 2025-01-01T00:00:00Z | `111111111111` | Initial |\n"
        "| 2025-01-02T00:00:00Z | `222222222222` | Update |\n\n"
        "## High\n\n### OLD-FINDING: historical only\n",
        encoding="utf-8",
    )
    session_dir = root / "tmp" / "agents" / "loop-session"
    session_dir.mkdir(parents=True)
    store = LoopStore(root, session_dir_factory=lambda _main, _topic: session_dir)
    failure = mode if mode in {"verification", "push", "comment"} else None
    git = IsolatedGit(root, remote, tmp_path / "worktrees", failure=failure)
    source_root = Path(loop_worker.__file__).resolve().parents[2]
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", lambda: source_root)

    def worker_git_adapter(_root: Path) -> WorkerGitMetadata:
        return WorkerGitMetadata(git)

    monkeypatch.setattr(loop_worker, "GitPrAdapter", worker_git_adapter)
    monkeypatch.setattr(loop_artifacts, "_source_primary_worktree", lambda: root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    scenario = Scenario(root=root, store=store, git=git, mode=mode, dispositions=dispositions)
    clock = FakeClock()
    launches = {
        "review-agent": [AgentScript(kind="claude") for _ in range(5)],
        "worker-agent": [AgentScript(kind="claude") for _ in range(8)],
    }
    herdr = WorkerHerdr(clock, launches, callback=scenario)
    config = ReviewConfig.model_validate(
        {
            "reviewers": ["review-agent"],
            "planner": "worker-agent",
            "review_timeout_seconds": 120,
            "detect_timeout_seconds": 120,
        }
    )
    phases = HerdrLoopPhases(
        herdr=herdr,
        clock=clock,
        config=config,
        syntax=load_skill_syntax(),
        code_root=source_root,
        main_root=root,
        store=store,
        detect_timeout_seconds=120,
        phase_timeout_seconds=120,
    )
    from tools.herdr_pr_review.loop_models import resolve_loop_settings
    from tools.herdr_pr_review.models import LoopSettings

    settings = resolve_loop_settings(
        LoopSettings(max_iterations=max_iterations, hold_action=hold_action),
    )
    summary = run_loop(
        target=target,
        settings=settings,
        phases=phases,
        git=git,
        store=store,
        github=FakeFinalizationGitHub(git.snapshot) if github_factory is None else github_factory(git),
    )
    return summary.status, summary, scenario, git, store, target


def test_fake_herdr_real_phases_workers_and_isolated_git_repair_then_final_no_actionable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status, summary, scenario, git, store, _target = run_scenario(tmp_path, monkeypatch, mode="repair")

    assert status is LoopStatus.COMPLETED, summary.model_dump_json(indent=2)
    assert summary.stop_reason == "no_actionable_fixes"
    assert summary.implementation_starts == 1
    assert summary.final_review_completed
    assert summary.last_reviewed_head_sha == summary.final_head_sha
    assert len(git.verifications) == 2
    assert summary.finalization is not None and summary.finalization.merge_sha == "e" * 40
    assert len(git.pushes) == 1
    assert git.comment_attempts == 3
    assert len(scenario.inspected_executor_requests) == 1
    assert scenario.reviewed_rounds == [0, 1]
    assert scenario.current_review_ids == [("reviewer-1:F1",), ()]
    assert len(scenario.previous_review_snapshots) == 2
    destination = store.main_root / "reviews" / "#482-feature-loop" / "fake-reviewer.md"
    final_review = destination.read_text(encoding="utf-8")
    assert "| 2025-01-01T00:00:00Z | `111111111111` | Initial |" in final_review
    assert "| 2025-01-02T00:00:00Z | `222222222222` | Update |" in final_review
    assert final_review.count("| Update |") == 3  # one prior entry plus both current review rounds
    assert "OLD-FINDING" not in final_review.split("## Review history", 1)[0]
    assert git.removed and not summary.retained_worktrees
    run_record = store.load_run(summary.context.run_id)
    assert any(event.kind.value == "push_completed" for event in run_record.events)
    assert run_record.state == "completed"
    owner_key = hashlib.sha256(b"usaturn/maatlog-poc#482").hexdigest()
    assert not (store.common_dir / "herdr-pr-review" / "locks" / f"{owner_key}.owner.json").exists()


@pytest.mark.parametrize(
    ("mode", "hold_action", "expected_starts", "expected_status"),
    [
        ("skip-hold", "skip", 0, LoopStatus.COMPLETED),
        ("fix-hold", "fix", 1, LoopStatus.COMPLETED),
        ("limit", "skip", 1, LoopStatus.STOPPED),
    ],
)
def test_hold_policy_and_iteration_limit_use_the_complete_review_plan_protocol(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    hold_action: str,
    expected_starts: int,
    expected_status: LoopStatus,
) -> None:
    dispositions = ("fix",) if mode == "limit" else ("hold",)
    actual_mode = "repair" if mode == "fix-hold" else mode
    max_iterations = 1 if mode == "limit" else 3
    status, summary, scenario, git, _store, _target = run_scenario(
        tmp_path,
        monkeypatch,
        mode=actual_mode,
        dispositions=dispositions,
        hold_action=cast(Literal["skip", "fix"], hold_action),
        max_iterations=max_iterations,
    )

    assert status is expected_status
    assert summary.implementation_starts == expected_starts
    if mode == "skip-hold":
        assert not git.pushes
        assert not scenario.inspected_executor_requests
        assert summary.stop_reason == "no_actionable_fixes"
    elif mode == "fix-hold":
        assert len(git.pushes) == 1
        assert scenario.inspected_executor_requests == [("reviewer-1:F1",)]
    else:
        assert summary.stop_reason == "max_iterations"
        assert summary.final_review_completed
        assert scenario.reviewed_rounds == [0, 1]
        assert len(git.pushes) == 1


def test_no_actionable_final_plan_precedes_iteration_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    status, summary, scenario, git, _store, _target = run_scenario(
        tmp_path,
        monkeypatch,
        mode="repair",
        max_iterations=1,
    )
    assert status is LoopStatus.COMPLETED
    assert summary.stop_reason == "no_actionable_fixes"
    assert summary.implementation_starts == 1
    assert summary.final_review_completed
    assert scenario.reviewed_rounds == [0, 1]
    assert len(git.pushes) == 1


@pytest.mark.parametrize(
    ("mode", "expected_pushes", "expected_comments"),
    [
        ("verification", 0, 0),
        ("push", 0, 0),
        ("comment", 1, 1),
    ],
)
def test_failed_verification_push_or_comment_stops_without_repeating_publication(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    expected_pushes: int,
    expected_comments: int,
) -> None:
    status, summary, _scenario, git, store, _target = run_scenario(tmp_path, monkeypatch, mode=mode)
    assert status is LoopStatus.FAILED
    assert len(git.verifications) == 1
    assert len(git.push_attempts) == (0 if mode == "verification" else 1)
    assert len(git.pushes) == expected_pushes
    assert git.comment_attempts == expected_comments
    assert summary.implementation_starts == 1
    record = store.load_run(summary.context.run_id)
    assert record.state == "failed"
    owner_files = tuple((store.common_dir / "herdr-pr-review" / "locks").glob("*.owner.json"))
    assert owner_files


def test_malformed_and_stale_phase_outputs_fail_closed_without_starting_executor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for mode in ("malformed-plan", "stale-phase"):
        isolated = tmp_path / mode
        isolated.mkdir()
        status, summary, scenario, git, store, _target = run_scenario(isolated, monkeypatch, mode=mode)
        assert status is LoopStatus.FAILED
        assert summary.implementation_starts == 0
        assert not git.push_attempts
        assert not scenario.inspected_executor_requests
        assert store.load_run(summary.context.run_id).state == "failed"
