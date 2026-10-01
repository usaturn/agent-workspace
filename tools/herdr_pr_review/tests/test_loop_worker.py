from __future__ import annotations

import hashlib
import json
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from pydantic import ValidationError

from tools.herdr_pr_review import loop_artifacts
from tools.herdr_pr_review.loop_artifacts import ArtifactReference, build_review_manifest, save_result
from tools.herdr_pr_review.loop_models import (
    CleanupStatus,
    Disposition,
    EffectiveLoopSettings,
    ExecutionStatus,
    LoopContext,
    LoopPhase,
    LoopPlan,
    PlanFinding,
    PlanStatus,
    ReviewFinding,
    ReviewManifest,
    ReviewReceipt,
    ReviewStatus,
    SettingProvenance,
)
from tools.herdr_pr_review.loop_store import LoopStore
from tools.herdr_pr_review.loop_worker import (
    ReviewWorkerResult,
    WorkerOperationError,
    WorkerRequest,
    WorkerRequestError,
    complete_implementation,
    complete_plan,
    complete_review,
    inspect_request,
    load_current_request,
    parser,
    prepare_review,
)
from tools.herdr_pr_review.models import PullRequestTarget, Repository


def test_private_worker_cli_exposes_explicit_completion_commands() -> None:
    root = parser()
    actions = next(action for action in root._actions if action.dest == "command")

    assert set(actions.choices or {}) == {
        "request-inspect",
        "review-prepare",
        "review-complete",
        "plan-complete",
        "implementation-complete",
        "input-write",
        "fail",
    }


def _main_root(tmp_path: Path) -> Path:
    root = tmp_path / "controller main root"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-b", "main"], check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "-C", str(root), "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git"],
        check=True,
        capture_output=True,
        text=True,
    )
    (root / "tmp" / "agents" / "worker-session").mkdir(parents=True)
    return root


def _source_root() -> Path:
    result = subprocess.run(["git", "rev-parse", "--show-toplevel"], check=True, capture_output=True, text=True)
    return Path(result.stdout.strip()).resolve()


def _worker_request(root: Path) -> tuple[LoopStore, WorkerRequest, Path]:
    session = root / "tmp" / "agents" / "worker-session"
    store = LoopStore(root, session_dir_factory=lambda _root, _topic: session)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    context = LoopContext(
        run_id="run-worker",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    request = WorkerRequest(
        request_id="request-current",
        slot_id="reviewer-1",
        role="reviewer",
        context=context,
        source_root=_source_root(),
        main_root=root,
        repository_root=root,
        result_path=Path("results/request-current.json"),
        input_path=Path("incoming/request-current.json"),
    )
    return store, request, session / "requests" / "request-current.json"


def _planning_fixture(
    root: Path,
) -> tuple[LoopStore, WorkerRequest, Path, Path, EffectiveLoopSettings]:
    session = root / "tmp" / "agents" / "worker-session"
    store = LoopStore(root, session_dir_factory=lambda _root, _topic: session)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    review_context = LoopContext(
        run_id="run-plan",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    review_path = root / "reviews" / "review-1.md"
    review_path.parent.mkdir(parents=True)
    review_path.write_text("current review body", encoding="utf-8")
    receipt = ReviewReceipt(
        review_id="review-1",
        slot_id="reviewer-1",
        model_id="model-a",
        status=ReviewStatus.COMPLETED,
        saved=True,
        cleanup_status=CleanupStatus.SUCCEEDED,
        context=review_context,
        path=review_path.relative_to(root),
        sha256=hashlib.sha256(review_path.read_bytes()).hexdigest(),
    )
    manifest = build_review_manifest(
        context=review_context,
        status=ReviewStatus.COMPLETED,
        reviews=(receipt,),
        findings=(ReviewFinding(id="reviewer-1:f1", content="A concrete issue", source="review-1"),),
    )
    manifest_ref = save_result(manifest, Path("inputs/manifest.json"), root=session)
    settings = EffectiveLoopSettings(
        max_iterations=3,
        hold_action="skip",
        max_iterations_provenance=SettingProvenance.BUILTIN,
        hold_action_provenance=SettingProvenance.BUILTIN,
    )
    context = LoopContext(
        run_id=review_context.run_id,
        round_number=0,
        phase=LoopPhase.PLAN,
        repository=target.repository,
        pr_number=target.number,
        head_sha=review_context.head_sha,
    )
    request = WorkerRequest(
        request_id="plan-current",
        slot_id="planner",
        role="planner",
        context=context,
        source_root=_source_root(),
        main_root=root,
        repository_root=root,
        result_path=Path("results/plan-current.json"),
        input_path=Path("incoming/plan-current.json"),
        manifest_reference=manifest_ref,
        settings=settings,
    )
    request_relative = Path("requests/plan-current.json")
    request_path = session / request_relative
    save_result(request, request_relative, root=session)
    findings_path = session / request.input_path
    findings_path.parent.mkdir(parents=True, exist_ok=True)
    findings_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "findings": [
                    {
                        "id": "reviewer-1:f1",
                        "original_disposition": "hold",
                        "reason": "original reason",
                        "decision_reason": "skip for this loop",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return store, request, request_path, findings_path, settings


def _register_current(store: LoopStore, request: WorkerRequest, request_path: Path) -> None:
    relative = request_path.relative_to(store.session_dir)
    digest = hashlib.sha256(request_path.read_bytes()).hexdigest()
    store.record_worker_requests(
        request.context.run_id,
        ((request.request_id, request.slot_id, request.context.phase, request.context, relative, digest),),
    )


def test_current_worker_request_must_match_the_persisted_run_pointer_and_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        loaded = load_current_request(request_path, main_root=root)
        assert loaded == request
        inspected = inspect_request(request_path, main_root=root)
        assert inspected["request_id"] == request.request_id
        assert inspected["role"] == "reviewer"
        assert inspected["context"] == request.context.model_dump(mode="json")
        stale = request_path.parent / "same-head-but-not-current.json"
        save_result(request, stale.relative_to(store.session_dir), root=store.session_dir)
        with pytest.raises(WorkerRequestError, match="CURRENT"):
            load_current_request(stale, main_root=root)
        request_path.write_text("CURRENT", encoding="utf-8")
        with pytest.raises(WorkerRequestError):
            load_current_request(request_path, main_root=root)


def test_serialized_worker_request_must_include_supported_schema_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        data = request.model_dump(mode="json")
        data["schema_version"] = 2
        request_path.write_text(json.dumps(data), encoding="utf-8")
        relative = request_path.relative_to(store.session_dir)
        store.record_worker_requests(
            request.context.run_id,
            (
                (
                    request.request_id,
                    request.slot_id,
                    request.context.phase,
                    request.context,
                    relative,
                    hashlib.sha256(request_path.read_bytes()).hexdigest(),
                ),
            ),
        )
        with pytest.raises(WorkerRequestError, match="schema"):
            load_current_request(request_path, main_root=root)
        data = request.model_dump(mode="json")
        data["context"]["schema_version"] = 2
        request_path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(WorkerRequestError, match="schema"):
            load_current_request(request_path, main_root=root)


def test_plan_complete_applies_hold_policy_and_saves_canonical_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_artifacts, "_source_primary_worktree", lambda: root)
    store, request, request_path, findings_path, _settings = _planning_fixture(root)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        plan = complete_plan(request_path, main_root=root, findings_path=findings_path)
    assert plan.status.value == "completed"
    assert plan.findings[0].original_disposition.value == "hold"
    assert plan.findings[0].final_disposition.value == "skip"
    assert plan.fixed_policy == "skip"
    spec = root / plan.spec_path
    assert spec.is_file()
    assert hashlib.sha256(spec.read_bytes()).hexdigest() == plan.spec_sha256
    assert (store.session_dir / request.result_path).is_file()


def test_plan_complete_keeps_multiline_planner_reasons(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_artifacts, "_source_primary_worktree", lambda: root)
    store, request, request_path, findings_path, _settings = _planning_fixture(root)
    reason = "reproduced at the current HEAD\n- evidence: loop_worker.py"
    decision_reason = "skip for this loop\tstyle only"
    findings_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "findings": [
                    {
                        "id": "reviewer-1:f1",
                        "original_disposition": "hold",
                        "reason": reason,
                        "decision_reason": decision_reason,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        plan = complete_plan(request_path, main_root=root, findings_path=findings_path)
    assert plan.findings[0].reason == reason
    assert plan.findings[0].decision_reason == decision_reason
    assert (root / plan.spec_path).is_file()


def test_plan_complete_rejects_change_targets_outside_the_worktree_before_writing_a_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_artifacts, "_source_primary_worktree", lambda: root)
    store, request, request_path, findings_path, _settings = _planning_fixture(root)
    findings_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "findings": [
                    {
                        "id": "reviewer-1:f1",
                        "original_disposition": "fix",
                        "reason": "original reason",
                        "decision_reason": "adopt",
                        "fix_approach": "fix it",
                        "change_targets": ["src/example.py", "../outside.txt"],
                        "verification": "run tests",
                        "verification_argv": [["uv", "run", "pytest"]],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        with pytest.raises(WorkerOperationError, match="repository-relative path"):
            complete_plan(request_path, main_root=root, findings_path=findings_path)
    spec_dir = root / "docs_draft" / "superpowers"
    assert not spec_dir.exists() or not any(spec_dir.iterdir())


def _implementation_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[LoopStore, WorkerRequest, Path, Path, LoopPlan]:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_artifacts, "_source_primary_worktree", lambda: root)
    store, planner_request, _planner_path, _planner_input, settings = _planning_fixture(root)
    session = store.session_dir
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    context = LoopContext(
        run_id="run-plan",
        round_number=0,
        phase=LoopPhase.IMPLEMENT,
        repository=target.repository,
        pr_number=482,
        head_sha="a" * 40,
    )
    worktree = tmp_path / "isolated worktree"
    worktree.mkdir()
    assert planner_request.manifest_reference is not None
    manifest = loop_artifacts.load_result(planner_request.manifest_reference, root=session, model_type=ReviewManifest)
    plan_context = context.model_copy(update={"phase": LoopPhase.PLAN})
    plan = LoopPlan(
        context=plan_context,
        status=PlanStatus.COMPLETED,
        manifest_sha256=manifest.manifest_sha256,
        reviewed_review_ids=("review-1",),
        fixed_policy="skip",
        policy_source=settings.hold_action_provenance,
        spec_path=Path("docs_draft/superpowers/plan.md"),
        spec_sha256="0" * 64,
        findings=(
            PlanFinding(
                id="reviewer-1:f1",
                content="A concrete issue",
                source="review-1",
                original_disposition=Disposition.FIX,
                reason="reason",
                final_disposition=Disposition.FIX,
                decision_reason="adopt",
                fix_approach="fix it",
                change_targets=("src/example.py",),
                verification="run tests",
                verification_argv=(("uv", "run", "pytest"),),
            ),
        ),
        cleanup_status=CleanupStatus.NOT_REQUIRED,
    )
    spec_reference = loop_artifacts.save_plan_spec(plan, plan.spec_path, root=root)
    plan = plan.model_copy(update={"spec_sha256": spec_reference.sha256})
    plan_reference = save_result(plan, Path("results/current-plan.json"), root=session)
    request = WorkerRequest(
        request_id="implementation-current",
        slot_id="executor",
        role="executor",
        context=context,
        source_root=_source_root(),
        main_root=root,
        repository_root=root,
        result_path=Path("results/implementation-current.json"),
        input_path=Path("incoming/implementation-current.json"),
        adopted_finding_ids=("reviewer-1:f1",),
        worktree=worktree,
        plan_reference=plan_reference,
        manifest_reference=planner_request.manifest_reference,
        settings=settings,
    )
    request_path = session / "requests/implementation-current.json"
    save_result(request, request_path.relative_to(session), root=session)
    return store, request, request_path, session / request.input_path, plan


def _write_implementation_result(result_json: Path, changed_files: list[str]) -> None:
    result_json.parent.mkdir(parents=True, exist_ok=True)
    result_json.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "result": {
                    "adopted_finding_ids": ["reviewer-1:f1"],
                    "changed_files": changed_files,
                    "detail": "precommit edit complete",
                    "status": "completed",
                },
            }
        ),
        encoding="utf-8",
    )


def test_implementation_complete_saves_only_precommit_result_and_never_commits_or_pushes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_worker

    store, request, request_path, result_json, plan = _implementation_fixture(tmp_path, monkeypatch)
    _write_implementation_result(result_json, ["src/example.py"])
    root = request.main_root
    session = store.session_dir
    worktree = request.worktree
    commands: list[tuple[str, ...]] = []
    original_run = loop_worker._run  # pyright: ignore[reportPrivateUsage]

    def tracking_run(argv: list[str] | tuple[str, ...], *, cwd: Path) -> subprocess.CompletedProcess[str]:
        commands.append(tuple(argv))
        return original_run(argv, cwd=cwd)

    monkeypatch.setattr(loop_worker, "_run", tracking_run)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        inspected = inspect_request(request_path, main_root=root)
        assert inspected["role"] == "executor"
        assert inspected["worktree"] == str(worktree)
        assert inspected["adopted_finding_ids"] == request.adopted_finding_ids
        assert inspected["spec_path"] == str(plan.spec_path)
        assert request.plan_reference is not None
        plan_file = session / request.plan_reference.path
        original_plan = plan_file.read_bytes()
        plan_file.write_bytes(original_plan + b"\n")
        with pytest.raises(WorkerRequestError, match="failed validation"):
            inspect_request(request_path, main_root=root)
        plan_file.write_bytes(original_plan)
        result = complete_implementation(request_path, main_root=root, result_json=result_json)
    assert result.status is ExecutionStatus.COMPLETED
    assert result.worktree == worktree
    assert result.adopted_finding_ids == ("reviewer-1:f1",)
    assert (session / request.result_path).is_file()
    assert not any(command[0] == "git" and any(arg in {"commit", "push"} for arg in command) for command in commands)


@pytest.mark.parametrize(
    ("changed_files", "reason"),
    [
        pytest.param(["./src/example.py"], "repository-relative path", id="leading-dot-element"),
        pytest.param(["src//example.py"], "repository-relative path", id="empty-element"),
        pytest.param(["src/example.py/"], "repository-relative path", id="trailing-slash"),
        pytest.param([".git/config"], "repository-relative path", id="git-metadata"),
        pytest.param(["."], "repository-relative path", id="dot"),
        pytest.param(["src/example.py", "src/example.py"], "duplicate changed files", id="duplicate"),
    ],
)
def test_implementation_complete_rejects_changed_files_outside_the_path_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed_files: list[str], reason: str
) -> None:
    from tools.herdr_pr_review import loop_worker

    store, request, request_path, result_json, _plan = _implementation_fixture(tmp_path, monkeypatch)
    _write_implementation_result(result_json, changed_files)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        with pytest.raises(WorkerOperationError, match=reason):
            complete_implementation(request_path, main_root=request.main_root, result_json=result_json)

    saved = loop_worker.WorkerFailure.model_validate_json(
        (store.session_dir / request.result_path).read_text(encoding="utf-8")
    )
    assert reason in saved.detail


def test_prepare_review_fetches_matching_pinned_head_before_workspace_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    private_tmp = tmp_path / "private-temp"
    private_tmp.mkdir()
    monkeypatch.setattr(loop_worker.tempfile, "gettempdir", lambda: str(private_tmp))
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    events: list[str] = []

    class FakeGitPrAdapter:
        def __init__(self, repo_root: Path) -> None:
            assert repo_root == root

        def snapshot(self, target: PullRequestTarget) -> object:
            from types import SimpleNamespace

            assert target.number == request.context.pr_number
            events.append("snapshot")
            return SimpleNamespace(
                target=request.context.target,
                head_sha=request.context.head_sha,
                head_branch="feature",
                head_repository="contributor/maatlog-poc",
            )

        def prepare_snapshot_head(self, snapshot: object, *, expected_sha: str) -> None:
            assert expected_sha == request.context.head_sha
            events.append("fetch-pinned-head")

    monkeypatch.setattr(loop_worker, "GitPrAdapter", FakeGitPrAdapter, raising=False)
    session_state = tmp_path / "pr-review-482-fresh" / "session.json"
    session_state.parent.mkdir()
    session_state.write_text("fresh", encoding="utf-8")

    def fake_helper(helper: Path, args: tuple[str, ...] | list[str], *, cwd: Path) -> dict[str, object]:
        assert helper.name == "pr_review_workspace.py"
        assert args[0] == "create"
        events.append("create")
        planned_session = Path(args[args.index("--session-dir") + 1])
        planned_session.mkdir()
        state_file = planned_session / "session.json"
        state_file.write_text("fresh", encoding="utf-8")
        return {
            "state_file": str(state_file),
            "worktree": str(planned_session / "worktree"),
            "draft": str(planned_session / "draft.md"),
            "destination": "reviews/#482-feature/model.md",
            "model_name": "model",
        }

    monkeypatch.setattr(loop_worker, "_helper_call", fake_helper)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        prepare_review(request_path, main_root=root, model_name="model")

    assert events.index("snapshot") < events.index("fetch-pinned-head") < events.index("create")


def test_prepare_review_rejects_a_live_head_that_differs_from_the_requested_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    private_tmp = tmp_path / "private-temp"
    private_tmp.mkdir()
    monkeypatch.setattr(loop_worker.tempfile, "gettempdir", lambda: str(private_tmp))
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    helper_calls: list[str] = []

    class FakeGitPrAdapter:
        def __init__(self, repo_root: Path) -> None:
            pass

        def snapshot(self, target: PullRequestTarget) -> object:
            return SimpleNamespace(
                target=request.context.target,
                head_sha="b" * 40,
                head_branch="feature",
                head_repository="contributor/maatlog-poc",
            )

        def prepare_snapshot_head(self, snapshot: object, *, expected_sha: str) -> None:
            pytest.fail("a mismatched live snapshot must not be fetched")

    monkeypatch.setattr(loop_worker, "GitPrAdapter", FakeGitPrAdapter, raising=False)

    def fake_helper(helper: Path, args: tuple[str, ...] | list[str], *, cwd: Path) -> dict[str, object]:
        helper_calls.append(str(args[0]))
        raise AssertionError("mismatched snapshot must not create a review workspace")

    monkeypatch.setattr(loop_worker, "_helper_call", fake_helper)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        with pytest.raises(WorkerOperationError, match="does not match"):
            prepare_review(request_path, main_root=root, model_name="model")

    assert helper_calls == []
    prepared = json.loads((store.session_dir / "prepared" / f"{request.request_id}.json").read_text(encoding="utf-8"))
    assert prepared["status"] == "failed"


def test_prepare_review_preclaims_request_before_any_workspace_side_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    private_tmp = tmp_path / "private-temp"
    private_tmp.mkdir()
    monkeypatch.setattr(loop_worker.tempfile, "gettempdir", lambda: str(private_tmp))
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    effects: list[str] = []
    marker_path = store.session_dir / "prepared" / f"{request.request_id}.json"

    class FakeGitPrAdapter:
        def __init__(self, repo_root: Path) -> None:
            pass

        def snapshot(self, target: PullRequestTarget) -> object:
            effects.append("snapshot")
            return SimpleNamespace(
                target=target,
                head_sha=request.context.head_sha,
                head_branch="feature",
                head_repository="contributor/maatlog-poc",
            )

        def prepare_snapshot_head(self, snapshot: object, *, expected_sha: str) -> None:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
            assert marker["status"] == "preparing"
            assert marker["session_dir"]
            effects.append("fetch")

    monkeypatch.setattr(loop_worker, "GitPrAdapter", FakeGitPrAdapter, raising=False)

    def fake_helper(helper: Path, args: tuple[str, ...] | list[str], *, cwd: Path) -> dict[str, object]:
        assert json.loads(marker_path.read_text(encoding="utf-8"))["status"] == "preparing"
        planned_session = Path(args[args.index("--session-dir") + 1])
        planned_session.mkdir()
        state_file = planned_session / "session.json"
        state_file.write_text("fresh", encoding="utf-8")
        effects.append("create")
        return {
            "state_file": str(state_file),
            "worktree": str(planned_session / "worktree"),
            "draft": str(planned_session / "draft.md"),
            "destination": "reviews/#482-feature/model.md",
            "model_name": "model",
        }

    monkeypatch.setattr(loop_worker, "_helper_call", fake_helper)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        prepare_review(request_path, main_root=root, model_name="model")
        with pytest.raises(WorkerOperationError, match="already exists"):
            prepare_review(request_path, main_root=root, model_name="model")

    assert effects == ["snapshot", "fetch", "create"]
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    assert marker["status"] == "prepared"
    assert Path(marker["session_dir"]).is_dir()


def test_concurrent_review_prepare_has_one_atomic_owner_before_external_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    private_tmp = tmp_path / "private-temp"
    private_tmp.mkdir()
    monkeypatch.setattr(loop_worker.tempfile, "gettempdir", lambda: str(private_tmp))
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    marker_path = store.session_dir / "prepared" / f"{request.request_id}.json"
    claim_barrier = threading.Barrier(2)
    arrived: set[int | None] = set()
    arrived_lock = threading.Lock()
    original_exists = Path.exists

    def synchronized_exists(path: Path) -> bool:
        exists = original_exists(path)
        if path == marker_path:
            identifier = threading.get_ident()
            with arrived_lock:
                first_claim_check = identifier not in arrived
                arrived.add(identifier)
            if first_claim_check:
                claim_barrier.wait(timeout=10)
        return exists

    monkeypatch.setattr(Path, "exists", synchronized_exists)
    effects: list[str] = []
    created_sessions: list[Path] = []

    class FakeGitPrAdapter:
        def __init__(self, repo_root: Path) -> None:
            assert repo_root == root

        def snapshot(self, target: PullRequestTarget) -> object:
            effects.append("snapshot")
            return SimpleNamespace(
                target=target,
                head_sha=request.context.head_sha,
                head_branch="feature",
                head_repository="contributor/maatlog-poc",
            )

        def prepare_snapshot_head(self, snapshot: object, *, expected_sha: str) -> None:
            effects.append("fetch")

    monkeypatch.setattr(loop_worker, "GitPrAdapter", FakeGitPrAdapter, raising=False)

    def fake_helper(helper: Path, args: tuple[str, ...] | list[str], *, cwd: Path) -> dict[str, object]:
        planned_session = Path(args[args.index("--session-dir") + 1])
        planned_session.mkdir()
        created_sessions.append(planned_session)
        state_file = planned_session / "session.json"
        state_file.write_text("fresh", encoding="utf-8")
        effects.append("create")
        return {
            "state_file": str(state_file),
            "worktree": str(planned_session / "worktree"),
            "draft": str(planned_session / "draft.md"),
            "destination": "reviews/#482-feature/model.md",
            "model_name": "model",
        }

    monkeypatch.setattr(loop_worker, "_helper_call", fake_helper)

    def prepare() -> object:
        return prepare_review(request_path, main_root=root, model_name="model")

    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(prepare) for _ in range(2)]
            successes: list[object] = []
            failures: list[WorkerOperationError] = []
            for future in futures:
                try:
                    successes.append(future.result(timeout=20))
                except WorkerOperationError as error:
                    failures.append(error)

    assert len(successes) == 1
    assert len(failures) == 1
    assert len(effects) == 3
    assert effects.count("snapshot") == effects.count("fetch") == effects.count("create") == 1
    assert len(created_sessions) == 1
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    assert marker["status"] == "prepared"
    assert Path(marker["session_dir"]) == created_sessions[0]
    assert Path(marker["worktree"]) == created_sessions[0] / "worktree"
    assert Path(marker["state_file"]) == created_sessions[0] / "session.json"
    assert Path(marker["state_file"]).is_file()


@pytest.mark.parametrize("content", ["issue", "issue\nevidence line\twith detail"])
@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_review_completion_copies_body_and_raw_ids_before_workspace_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cleanup_fails: bool, content: str
) -> None:
    from tools.herdr_pr_review import loop_worker
    from tools.herdr_pr_review.loop_worker import ReviewWorkerResult

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    private_tmp = tmp_path / "private-temp"
    private_tmp.mkdir()
    monkeypatch.setattr(loop_worker.tempfile, "gettempdir", lambda: str(private_tmp))

    class FakeGitPrAdapter:
        def __init__(self, repo_root: Path) -> None:
            assert repo_root == root

        def snapshot(self, target: PullRequestTarget) -> object:
            from types import SimpleNamespace

            return SimpleNamespace(
                target=target, head_sha="a" * 40, head_branch="feature", head_repository="contributor/maatlog-poc"
            )

        def prepare_snapshot_head(self, snapshot: object, *, expected_sha: str) -> None:
            assert expected_sha == "a" * 40

    monkeypatch.setattr(loop_worker, "GitPrAdapter", FakeGitPrAdapter, raising=False)
    session = root / "tmp" / "agents" / "worker-session"
    store = LoopStore(root, session_dir_factory=lambda _root, _topic: session)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    context = LoopContext(
        run_id="run-review",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    request = WorkerRequest(
        request_id="review-current",
        slot_id="reviewer-1",
        role="reviewer",
        context=context,
        source_root=_source_root(),
        main_root=root,
        repository_root=root,
        result_path=Path("results/review-current.json"),
        input_path=Path("incoming/review-current.json"),
    )
    request_relative = Path("requests/review-current.json")
    request_path = session / request_relative
    save_result(request, request_relative, root=session)
    findings_path = session / request.input_path
    findings_path.parent.mkdir(parents=True, exist_ok=True)
    findings_path.write_text(
        json.dumps({"schema_version": 1, "findings": [{"id": "f1", "content": content}]}), encoding="utf-8"
    )
    state_file = tmp_path / "pr-review-482-fresh" / "session.json"
    destination = "reviews/#482-feature/model-a.md"
    calls: list[str] = []

    def fake_run(argv: list[str] | tuple[str, ...], *, cwd: Path) -> subprocess.CompletedProcess[str]:
        args = tuple(argv)
        if args[0] == "git":
            return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
        if args[0] == "gh":
            calls.append("gh")
            return subprocess.CompletedProcess(args, 0, "feature", "")
        command = args[2]
        calls.append(command)
        if command == "create":
            planned_session = Path(args[args.index("--session-dir") + 1])
            planned_session.mkdir()
            actual_state_file = planned_session / "session.json"
            actual_state_file.write_text("fresh workspace", encoding="utf-8")
            draft = planned_session / "draft.md"
            draft.write_text("# current review\n", encoding="utf-8")
            return subprocess.CompletedProcess(
                args,
                0,
                json.dumps(
                    {
                        "state_file": str(actual_state_file),
                        "worktree": str(planned_session / "worktree"),
                        "draft": str(draft),
                        "destination": destination,
                        "model_name": "model-a",
                    }
                ),
                "",
            )
        if command == "save":
            path = root / destination
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("saved review body", encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, json.dumps({"destination": str(path)}), "")
        if command == "cleanup":
            assert "--preserve-unowned-ref" in args
            assert (session / "reviews" / context.run_id / "round-0" / "reviewer-1.md").is_file()
            assert (session / "raw-findings" / "review-current.json").is_file()
            if cleanup_fails:
                return subprocess.CompletedProcess(args, 1, "", "cleanup failed")
            actual_state_file = Path(args[args.index("--state") + 1])
            review_session = actual_state_file.parent
            actual_state_file.unlink()
            (review_session / "draft.md").unlink()
            review_session.rmdir()
            return subprocess.CompletedProcess(
                args,
                0,
                json.dumps(
                    {
                        "worktree": str(review_session / "worktree"),
                        "session_dir": str(review_session),
                        "destination": str(root / destination),
                        "pr_ref_status": "preserved-unowned",
                    }
                ),
                "",
            )
        return subprocess.CompletedProcess(args, 0, "{}", "")

    monkeypatch.setattr(loop_worker, "_run", fake_run)
    result: ReviewWorkerResult | None = None
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        _register_current(store, request, request_path)
        prepared = prepare_review(request_path, main_root=root, model_name="Model A")
        state_file = Path(str(prepared["state_file"]))
        if cleanup_fails:
            with pytest.raises(WorkerOperationError, match="cleanup failed"):
                complete_review(request_path, main_root=root, state_file=state_file, findings_path=findings_path)
        else:
            result = complete_review(request_path, main_root=root, state_file=state_file, findings_path=findings_path)
    assert calls == ["create", "verify", "save", "cleanup"]
    if cleanup_fails:
        assert state_file.is_file()
        assert (session / "reviews" / context.run_id / "round-0" / "reviewer-1.md").is_file()
        assert (session / "raw-findings" / "review-current.json").is_file()
        assert (session / request.result_path).is_file()
        return
    assert not cleanup_fails
    assert isinstance(result, ReviewWorkerResult)
    assert result.receipt is not None and result.receipt.model_id == "Model A"
    assert result.receipt.cleanup_status is CleanupStatus.SUCCEEDED
    saved_copy = root / result.receipt.path
    assert hashlib.sha256(saved_copy.read_bytes()).hexdigest() == result.receipt.sha256
    assert result.findings[0].id == "reviewer-1:f1"
    assert result.findings[0].content == content
    assert prepared["state_file"] == str(state_file.resolve())
    assert not state_file.exists()


def test_review_completion_rejects_invalid_finding_text_before_saving_or_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    private_tmp = tmp_path / "private-temp"
    private_tmp.mkdir()
    monkeypatch.setattr(loop_worker.tempfile, "gettempdir", lambda: str(private_tmp))
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    findings_path = store.session_dir / request.input_path
    findings_path.parent.mkdir(parents=True)
    findings_path.write_text(
        json.dumps({"schema_version": 1, "findings": [{"id": "f1", "content": "\x1b[31missue"}]}), encoding="utf-8"
    )

    class FakeGitPrAdapter:
        def __init__(self, repo_root: Path) -> None:
            pass

        def snapshot(self, target: PullRequestTarget) -> object:
            return SimpleNamespace(
                target=target,
                head_sha=request.context.head_sha,
                head_branch="feature",
                head_repository="contributor/maatlog-poc",
            )

        def prepare_snapshot_head(self, snapshot: object, *, expected_sha: str) -> None:
            pass

    monkeypatch.setattr(loop_worker, "GitPrAdapter", FakeGitPrAdapter, raising=False)
    calls: list[str] = []

    def fake_helper(helper: Path, args: tuple[str, ...] | list[str], *, cwd: Path) -> dict[str, object]:
        calls.append(args[0])
        if args[0] != "create":
            return {}
        planned_session = Path(args[args.index("--session-dir") + 1])
        planned_session.mkdir()
        state_file = planned_session / "session.json"
        state_file.write_text("fresh", encoding="utf-8")
        draft = planned_session / "draft.md"
        draft.write_text("# current review\n", encoding="utf-8")
        return {
            "state_file": str(state_file),
            "worktree": str(planned_session / "worktree"),
            "draft": str(draft),
            "destination": "reviews/#482-feature/model.md",
            "model_name": "model",
        }

    monkeypatch.setattr(loop_worker, "_helper_call", fake_helper)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        prepared = prepare_review(request_path, main_root=root, model_name="model")
        state_file = Path(str(prepared["state_file"]))
        with pytest.raises(WorkerOperationError, match="control characters"):
            complete_review(request_path, main_root=root, state_file=state_file, findings_path=findings_path)

    assert calls == ["create"]
    assert state_file.is_file()
    saved = loop_worker.WorkerFailure.model_validate_json(
        (store.session_dir / request.result_path).read_text(encoding="utf-8")
    )
    assert "control characters" in saved.detail


def test_executor_request_requires_a_current_plan_reference(tmp_path: Path) -> None:
    root = _main_root(tmp_path)
    context = LoopContext(
        run_id="run-executor",
        round_number=0,
        phase=LoopPhase.IMPLEMENT,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha="a" * 40,
    )
    with pytest.raises(ValidationError, match="plan reference"):
        WorkerRequest(
            request_id="executor-current",
            slot_id="executor",
            role="executor",
            context=context,
            source_root=_source_root(),
            main_root=root,
            repository_root=root,
            result_path=Path("results/executor-current.json"),
            input_path=Path("incoming/executor-current.json"),
            adopted_finding_ids=("reviewer-1:f1",),
            worktree=tmp_path / "isolated worktree",
            plan_reference=ArtifactReference(path=Path("results/plan.json"), sha256="a" * 64),
        )


def test_executor_request_requires_manifest_and_settings_for_plan_revalidation(tmp_path: Path) -> None:
    root = _main_root(tmp_path)
    context = LoopContext(
        run_id="run-executor-evidence",
        round_number=0,
        phase=LoopPhase.IMPLEMENT,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha="a" * 40,
    )
    with pytest.raises(ValidationError, match="manifest and effective settings"):
        WorkerRequest(
            request_id="executor-current",
            slot_id="executor",
            role="executor",
            context=context,
            source_root=_source_root(),
            main_root=root,
            repository_root=root,
            result_path=Path("results/executor-current.json"),
            input_path=Path("incoming/executor-current.json"),
            adopted_finding_ids=("reviewer-1:f1",),
            worktree=tmp_path / "isolated worktree",
            plan_reference=ArtifactReference(path=Path("results/plan.json"), sha256="a" * 64),
        )


def test_raw_findings_path_cannot_escape_the_canonical_agent_area() -> None:
    context = LoopContext(
        run_id="run-review",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha="a" * 40,
    )
    with pytest.raises(ValidationError, match="tmp/agents"):
        ReviewWorkerResult(
            request_id="review-current",
            context=context,
            slot_id="reviewer-1",
            status=ReviewStatus.FAILED,
            raw_findings_path=Path("../outside.json"),
            raw_findings_sha256="a" * 64,
        )


def test_planner_input_rejects_a_symlinked_session_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_artifacts, "_source_primary_worktree", lambda: root)
    store, request, request_path, findings_path, _settings = _planning_fixture(root)
    outside = tmp_path / "outside incoming"
    outside.mkdir()
    external_input = outside / findings_path.name
    external_input.write_bytes(findings_path.read_bytes())
    findings_path.unlink()
    findings_path.parent.rmdir()
    findings_path.parent.symlink_to(outside, target_is_directory=True)
    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        with pytest.raises(WorkerOperationError, match="symlink"):
            complete_plan(request_path, main_root=root, findings_path=findings_path)


def test_input_write_cli_writes_v1_findings_only_to_the_current_declared_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from io import StringIO

    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    payload = {"schema_version": 1, "findings": [{"id": "F1", "content": "current finding"}]}

    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        monkeypatch.setattr(loop_worker.sys, "stdin", StringIO(json.dumps(payload)))
        assert loop_worker.main(["input-write", "--request", str(request_path), "--main-root", str(root)]) == 0

    target = store.session_dir / request.input_path
    assert json.loads(target.read_text(encoding="utf-8")) == payload
    assert capsys.readouterr().out
    assert not (root / "incoming" / request.request_id).exists()


def test_input_write_cli_rejects_stale_request_and_escaping_input_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from io import StringIO

    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    stale_path = request_path.parent / "stale.json"
    save_result(request, stale_path.relative_to(store.session_dir), root=store.session_dir)
    payload = json.dumps({"schema_version": 1, "findings": []})

    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        invalid_payload = json.dumps({"schema_version": 2, "findings": []})
        monkeypatch.setattr(loop_worker.sys, "stdin", StringIO(invalid_payload))
        assert loop_worker.main(["input-write", "--request", str(request_path), "--main-root", str(root)]) == 2
        assert "schema_version" in capsys.readouterr().err
        assert not (store.session_dir / request.input_path).exists()
        monkeypatch.setattr(loop_worker.sys, "stdin", StringIO(payload))
        assert loop_worker.main(["input-write", "--request", str(stale_path), "--main-root", str(root)]) == 2
        assert "CURRENT" in capsys.readouterr().err

        unsafe_request = request.model_copy(update={"input_path": Path("../../outside.json")})
        unsafe_path = request_path.parent / "unsafe.json"
        save_result(unsafe_request, unsafe_path.relative_to(store.session_dir), root=store.session_dir)
        _register_current(store, unsafe_request, unsafe_path)
        monkeypatch.setattr(loop_worker.sys, "stdin", StringIO(payload))
        assert loop_worker.main(["input-write", "--request", str(unsafe_path), "--main-root", str(root)]) == 2
        error = capsys.readouterr().err
        assert "schema" in error or "session-relative" in error or "normalized" in error

    assert not (tmp_path / "outside.json").exists()


def test_worker_fail_command_records_a_one_line_typed_failure_for_the_current_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    store, request, request_path = _worker_request(root)
    request_path.parent.mkdir(parents=True)
    save_result(request, request_path.relative_to(store.session_dir), root=store.session_dir)
    command = ["fail", "--request", str(request_path), "--main-root", str(root)]

    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        assert loop_worker.main([*command, "--reason", "   "]) == 2
        assert not (store.session_dir / request.result_path).exists()
        assert loop_worker.main([*command, "--reason", "no safe verification\nfor Hold F2"]) == 0
        assert loop_worker.main([*command, "--reason", "second stop"]) == 2

    saved = loop_worker.WorkerFailure.model_validate_json(
        (store.session_dir / request.result_path).read_text(encoding="utf-8")
    )
    assert saved.request_id == request.request_id
    assert saved.detail == "worker stopped: no safe verification for Hold F2"
    capsys.readouterr()


def test_planner_input_write_rejects_unknown_finding_keys_before_the_single_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from io import StringIO

    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    store, request, request_path, findings_path, _settings = _planning_fixture(root)
    findings_path.unlink()
    finding = {
        "id": "reviewer-1:f1",
        "original_disposition": "skip",
        "reason": "style only",
        "decision_reason": "not actionable",
    }
    command = ["input-write", "--request", str(request_path), "--main-root", str(root)]

    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        with_source = {"schema_version": 1, "findings": [{**finding, "source": "review-1"}]}
        monkeypatch.setattr(loop_worker.sys, "stdin", StringIO(json.dumps(with_source)))
        assert loop_worker.main(command) == 2
        assert "unsupported" in capsys.readouterr().err
        assert not findings_path.exists()
        monkeypatch.setattr(
            loop_worker.sys, "stdin", StringIO(json.dumps({"schema_version": 1, "findings": [finding]}))
        )
        assert loop_worker.main(command) == 0

    assert json.loads(findings_path.read_text(encoding="utf-8"))["findings"] == [finding]


def test_planner_inspect_returns_the_absolute_current_manifest_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_worker

    root = _main_root(tmp_path)
    monkeypatch.setattr(loop_worker, "_canonical_main_root", lambda: root)
    monkeypatch.setattr(loop_worker, "_module_source_root", _source_root)
    store, request, request_path, _findings_path, _settings = _planning_fixture(root)

    with store.acquire(request.context.target):
        store.begin_run(request.context.run_id, request.context.target)
        _register_current(store, request, request_path)
        inspected = inspect_request(request_path, main_root=root)

    assert request.manifest_reference is not None
    assert inspected["manifest_path"] == str(store.session_dir / request.manifest_reference.path)
