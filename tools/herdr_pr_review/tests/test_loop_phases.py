from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import cast

import pytest

from tools.herdr_pr_review.config import load_skill_syntax
from tools.herdr_pr_review.fake_herdr import (
    AgentScript,
    FakeClock,
    FakeHerdr,
    LaunchFailure,
    ScheduledClock,
    StatusStep,
)
from tools.herdr_pr_review.herdr import AgentStatus, CreatedTab, HerdrError, PaneInfo, SplitDirection
from tools.herdr_pr_review.loop_artifacts import build_review_manifest, save_result, sha256_file
from tools.herdr_pr_review.loop_models import (
    CleanupStatus,
    Disposition,
    EffectiveLoopSettings,
    ExecutionStatus,
    ImplementationResult,
    LoopContext,
    LoopError,
    LoopPhase,
    LoopPlan,
    PlanFinding,
    PlanStatus,
    ReviewFinding,
    ReviewReceipt,
    ReviewStatus,
    SettingProvenance,
)
from tools.herdr_pr_review.loop_phases import HerdrLoopPhases
from tools.herdr_pr_review.loop_store import LoopStore
from tools.herdr_pr_review.loop_worker import (
    ReviewWorkerResult,
    WorkerFailure,
    WorkerRequest,
)
from tools.herdr_pr_review.models import PullRequestTarget, Repository, ReviewConfig


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, shell=False)


def _store(root: Path) -> LoopStore:
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git")
    sessions = root / "tmp" / "agents"
    sessions.mkdir(parents=True)
    session = sessions / "phase-session"
    session.mkdir()
    return LoopStore(root, session_dir_factory=lambda _root, _topic: session)


@pytest.mark.parametrize(
    ("count", "splits", "panes"),
    [
        (1, [], [1]),
        (2, [(1, "right")], [1, 2]),
        (3, [(1, "right"), (1, "down")], [1, 2, 3]),
        (4, [(1, "right"), (1, "down"), (2, "down")], [1, 2, 3, 4]),
        (5, [(1, "right"), (2, "right"), (1, "down"), (2, "down")], [1, 2, 3, 4, 5]),
        (6, [(1, "right"), (2, "right"), (1, "down"), (2, "down"), (3, "down")], [1, 2, 3, 4, 5, 6]),
        (
            7,
            [(1, "right"), (2, "right"), (1, "down"), (4, "down"), (2, "down"), (3, "down")],
            [1, 2, 3, 4, 6, 7, 5],
        ),
        (
            8,
            [(1, "right"), (2, "right"), (1, "down"), (4, "down"), (2, "down"), (6, "down"), (3, "down")],
            [1, 2, 3, 4, 6, 8, 5, 7],
        ),
    ],
)
@pytest.mark.parametrize("repository", [Repository.PARENT, Repository.PUBLIC])
def test_reviewers_use_grid_layout_and_row_major_launch_order(
    tmp_path: Path, count: int, splits: list[tuple[int, str]], panes: list[int], repository: Repository
) -> None:
    root = tmp_path / "main root"
    store = _store(root)
    (root / "public").mkdir()
    target = PullRequestTarget(repository=repository, number=482)
    context = LoopContext(
        run_id="run-grid",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    clock = FakeClock()
    commands = [f"reviewer-{position}" for position in range(1, count + 1)]
    fake = FakeHerdr(clock, {command: [LaunchFailure(output="")] for command in commands})
    config = ReviewConfig.model_validate({"reviewers": commands, "planner": "planner"})
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=1,
            phase_timeout_seconds=1,
        )
        manifest = phases.review(context)

    assert manifest.status is ReviewStatus.FAILED
    assert [call.args for call in fake.calls if call.method == "create_tab"] == [
        (f"{'pr' if repository is Repository.PARENT else 'pub'}#482-loop-r0-review", str(root))
    ]
    assert [call.args for call in fake.calls if call.method == "split_pane"] == [
        (f"w1:p{parent}", direction, str(root)) for parent, direction in splits
    ]
    expected_panes = [f"w1:p{pane}" for pane in panes]
    assert [call.args for call in fake.calls if call.method == "run_in_pane"] == list(
        zip(expected_panes, commands, strict=True)
    )
    state = json.loads((store.session_dir / "resources/run-grid/round-0/review.json").read_text(encoding="utf-8"))
    assert [(pane["pane_id"], pane["slot_id"]) for pane in state["panes"]] == [
        (pane_id, f"reviewer-{position}") for position, pane_id in enumerate(expected_panes, start=1)
    ]
    assert len(state["creation_attempts"]) == count
    assert all(attempt["status"] == "created" for attempt in state["creation_attempts"])
    assert all(attempt["cwd"] == str(root) for attempt in state["creation_attempts"])
    requests = [
        WorkerRequest.model_validate_json(path.read_text(encoding="utf-8"))
        for path in (store.session_dir / "requests").glob("*.json")
    ]
    assert len(requests) == count
    repository_root = root if repository is Repository.PARENT else root / "public"
    assert all(request.repository_root == repository_root for request in requests)
    assert all(request.source_root == tmp_path and request.main_root == root for request in requests)


@pytest.mark.parametrize("fail_at", [1, 2, 3])
def test_grid_split_failure_preserves_created_panes_and_unknown_attempt(tmp_path: Path, fail_at: int) -> None:
    class LostSplitResponseFake(FakeHerdr):
        def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
            pane = super().split_pane(pane_id, direction=direction, cwd=cwd)
            split_count = sum(call.method == "split_pane" for call in self.calls)
            if split_count == fail_at:
                raise HerdrError("execution_failed", "split response was lost")
            return pane

    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    context = LoopContext(
        run_id="run-grid-failure",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    clock = FakeClock()
    fake = LostSplitResponseFake(clock, {})
    config = ReviewConfig.model_validate(
        {
            "reviewers": ["reviewer-a", "reviewer-b", "reviewer-c", "reviewer-d"],
            "planner": "planner",
        }
    )
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
        )
        with pytest.raises(LoopError, match="split response was lost"):
            phases.review(context)
        with pytest.raises(LoopError, match="creation"):
            phases.close_phase(context, LoopPhase.REVIEW)

    state = json.loads(
        (store.session_dir / "resources/run-grid-failure/round-0/review.json").read_text(encoding="utf-8")
    )
    expected_splits = [("w1:p1", "right"), ("w1:p1", "down"), ("w1:p2", "down")][:fail_at]
    assert [call.args[:2] for call in fake.calls if call.method == "split_pane"] == expected_splits
    assert [pane["pane_id"] for pane in state["panes"]] == [f"w1:p{position}" for position in range(1, fail_at + 1)]
    attempts = state["creation_attempts"]
    assert [attempt["status"] for attempt in attempts] == ["created"] * fail_at + ["unknown"]
    assert attempts[-1]["parent_pane_id"] == expected_splits[-1][0]
    assert attempts[-1]["pane_id"] is None
    assert "split response was lost" in attempts[-1]["reason"]
    assert state["close_reasons"]
    assert not any(call.method in {"run_in_pane", "close_pane", "close_tab"} for call in fake.calls)


@pytest.mark.parametrize("result_at", [5.0, 5.5])
def test_review_receipt_at_or_after_original_phase_deadline_is_rejected(tmp_path: Path, result_at: float) -> None:
    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    clock = ScheduledClock()
    fake = FakeHerdr(
        clock,
        {
            "reviewer-a": [
                AgentScript(
                    kind="claude",
                    after_prompt=(
                        StatusStep(after_s=0.5, status=AgentStatus.WORKING),
                        StatusStep(after_s=1.0, status=AgentStatus.DONE),
                    ),
                )
            ]
        },
    )
    context = LoopContext(
        run_id="run-review-deadline",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    config = ReviewConfig.model_validate({"reviewers": ["reviewer-a"], "planner": "planner"})

    def write_current_result() -> None:
        request_path = next((store.session_dir / "requests").glob("*.json"))
        request = WorkerRequest.model_validate_json(request_path.read_text(encoding="utf-8"))
        review_path = store.session_dir / "reviews" / context.run_id / "round-0" / "reviewer-1.md"
        review_path.parent.mkdir(parents=True)
        review_path.write_text("saved review body", encoding="utf-8")
        raw_path = store.session_dir / "raw-findings" / f"{request.request_id}.json"
        raw_path.parent.mkdir(parents=True)
        raw_path.write_text('{"schema_version":1,"findings":[]}', encoding="utf-8")
        receipt = ReviewReceipt(
            review_id=request.request_id,
            slot_id=request.slot_id,
            model_id="model-a",
            status=ReviewStatus.COMPLETED,
            saved=True,
            cleanup_status=CleanupStatus.SUCCEEDED,
            context=context,
            path=review_path.relative_to(root),
            sha256=sha256_file(review_path),
        )
        result = ReviewWorkerResult(
            request_id=request.request_id,
            context=context,
            slot_id=request.slot_id,
            status=ReviewStatus.COMPLETED,
            receipt=receipt,
            raw_findings_path=raw_path.relative_to(root),
            raw_findings_sha256=sha256_file(raw_path),
        )
        save_result(result, request.result_path, root=store.session_dir)

    clock.schedule(result_at, write_current_result)
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=5,
            phase_timeout_seconds=5,
        )
        manifest = phases.review(context)
        phases.close_phase(context, LoopPhase.REVIEW)

    assert manifest.status is ReviewStatus.FAILED
    assert manifest.reviews == ()
    assert clock.monotonic() == 5.0
    assert not any(call.method in {"close_pane", "close_tab"} for call in fake.calls)


@pytest.mark.parametrize("stalled", [False, True])
def test_idle_or_done_without_current_typed_receipt_is_not_a_completed_phase(tmp_path: Path, stalled: bool) -> None:
    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    clock = FakeClock()
    script = (
        AgentScript(kind="cursor", after_prompt=(StatusStep(after_s=1.0, status=AgentStatus.DONE),))
        if stalled
        else AgentScript(kind="claude")
    )
    fake = FakeHerdr(clock, {"reviewer-a": [script]})
    context = LoopContext(
        run_id="run-current",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    config = ReviewConfig.model_validate({"reviewers": ["reviewer-a"], "planner": "planner"})
    lease = store.acquire(target)
    with lease:
        store.begin_run(context.run_id, target)
        previous = root / "reviews" / "old-run" / "round-0" / "reviewer-1.md"
        previous.parent.mkdir(parents=True)
        previous.write_text("old review only", encoding="utf-8")
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=5 if stalled else 2,
            phase_timeout_seconds=16 if stalled else 2,
        )

        manifest = phases.review(context)
        phases.close_phase(context, LoopPhase.REVIEW)

    assert manifest is not None, "review phases must return a typed manifest"
    assert manifest.status is ReviewStatus.FAILED
    assert manifest.reviews == ()
    assert manifest.failure_detail.startswith("reviewer-1: ")
    if stalled:
        assert "agent_prompt_stalled" in manifest.failure_detail
        assert "not resent" in manifest.failure_detail
        assert len(fake.prompts) == 1
        assert clock.monotonic() == 16.0
    assert not any(call.method in {"close_pane", "close_tab"} for call in fake.calls)


class CloseFailureFake(FakeHerdr):
    def close_pane(self, pane_id: str) -> None:
        raise HerdrError("execution_failed", f"could not close {pane_id}")


class TabCloseFailureFake(FakeHerdr):
    def close_tab(self, tab_id: str) -> None:
        self._record("close_tab", tab_id)
        raise HerdrError("execution_failed", f"could not close tab {tab_id}")


@pytest.mark.parametrize(
    "change",
    [
        "none",
        "extra",
        "extra-tab",
        "moved",
        "close-fails",
        "tab-close-fails",
        "result-before-settled",
        "stalled-delayed",
        "stalled-unobserved",
        "blocked-after-result",
        "replacement-after-result",
    ],
)
def test_completed_review_closes_only_controller_owned_pane_and_tab(tmp_path: Path, change: str) -> None:
    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    clock = ScheduledClock()

    class ResultRaceFake(FakeHerdr):
        race_polls: int = 0

        def list_agents(self):
            agents = super().list_agents()
            result_files = tuple((store.session_dir / "results").glob("*.json"))
            if result_files and self.race_polls < 2:
                self.race_polls += 1
                return tuple(agent.model_copy(update={"agent_status": AgentStatus.WORKING}) for agent in agents)
            return agents

    class ResultIdentityFailureFake(FakeHerdr):
        def list_agents(self):
            agents = super().list_agents()
            if tuple((store.session_dir / "results").glob("*.json")):
                if change == "blocked-after-result":
                    return tuple(agent.model_copy(update={"agent_status": AgentStatus.BLOCKED}) for agent in agents)
                return tuple(agent.model_copy(update={"name": "replacement-agent"}) for agent in agents)
            return agents

    fake_type = (
        ResultIdentityFailureFake
        if change in {"blocked-after-result", "replacement-after-result"}
        else CloseFailureFake
        if change == "close-fails"
        else TabCloseFailureFake
        if change == "tab-close-fails"
        else ResultRaceFake
        if change == "result-before-settled"
        else FakeHerdr
    )
    stalled = change.startswith("stalled-")
    after_prompt = (
        (StatusStep(after_s=6.0, status=AgentStatus.WORKING), StatusStep(after_s=7.0, status=AgentStatus.DONE))
        if change == "stalled-delayed"
        else (StatusStep(after_s=1.0, status=AgentStatus.DONE),)
        if change == "stalled-unobserved"
        else (StatusStep(after_s=0.5, status=AgentStatus.WORKING), StatusStep(after_s=1.0, status=AgentStatus.DONE))
    )
    fake = fake_type(
        clock,
        {
            "reviewer-a": [
                AgentScript(
                    kind="cursor" if stalled else "claude",
                    after_prompt=after_prompt,
                )
            ]
        },
    )
    context = LoopContext(
        run_id="run-owned",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    config = ReviewConfig.model_validate({"reviewers": ["reviewer-a"], "planner": "planner"})

    def write_current_result() -> None:
        session = store.session_dir
        request_path = next((session / "requests").glob("*.json"))
        request = WorkerRequest.model_validate_json(request_path.read_text(encoding="utf-8"))
        review_path = session / "reviews" / context.run_id / "round-0" / "reviewer-1.md"
        review_path.parent.mkdir(parents=True)
        review_path.write_text("saved review body", encoding="utf-8")
        raw_path = session / "raw-findings" / f"{request.request_id}.json"
        raw_path.parent.mkdir(parents=True)
        raw_path.write_text('{"schema_version":1,"findings":[{"id":"f1","content":"issue"}]}', encoding="utf-8")
        receipt = ReviewReceipt(
            review_id=request.request_id,
            slot_id=request.slot_id,
            model_id="model-a",
            status=ReviewStatus.COMPLETED,
            saved=True,
            cleanup_status=CleanupStatus.SUCCEEDED,
            context=context,
            path=review_path.relative_to(root),
            sha256=sha256_file(review_path),
        )
        result = ReviewWorkerResult(
            request_id=request.request_id,
            context=context,
            slot_id=request.slot_id,
            status=ReviewStatus.COMPLETED,
            receipt=receipt,
            findings=(ReviewFinding(id="reviewer-1:f1", content="issue", source=request.request_id),),
            raw_findings_path=raw_path.relative_to(root),
            raw_findings_sha256=sha256_file(raw_path),
        )
        save_result(result, request.result_path, root=session)

    clock.schedule(12.5 if stalled else 4.5, write_current_result)
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=5,
            phase_timeout_seconds=16 if stalled else 8,
        )
        manifest = phases.review(context)
        if change in {"blocked-after-result", "replacement-after-result"}:
            assert manifest.status is ReviewStatus.FAILED
            phases.close_phase(context, LoopPhase.REVIEW)
            assert not any(call.method in {"close_pane", "close_tab"} for call in fake.calls)
            state = json.loads(
                (store.session_dir / "resources/run-owned/round-0/review.json").read_text(encoding="utf-8")
            )
            assert state["close_allowed"] is False
            return
        assert manifest.status is ReviewStatus.COMPLETED, (fake.calls, fake.prompts, clock.monotonic())
        owned_pane = fake.list_agents()[0].pane_id
        foreign_pane: PaneInfo | None = None
        if change == "extra":
            foreign_pane = fake.split_pane(owned_pane, direction=SplitDirection.RIGHT, cwd=tmp_path)
        elif change == "extra-tab":
            foreign_pane = fake.create_tab(label="user-added-tab", cwd=tmp_path).root_pane
        elif change == "moved":
            fake.move_pane_for_test(owned_pane, tab_id="user-owned-tab")
        if change in {"close-fails", "moved", "tab-close-fails"}:
            with pytest.raises(LoopError, match="closure failed"):
                phases.close_phase(context, LoopPhase.REVIEW)
        else:
            phases.close_phase(context, LoopPhase.REVIEW)

    resource_state = store.session_dir / "resources/run-owned/round-0/review.json"
    assert resource_state.is_file()
    state = json.loads(resource_state.read_text(encoding="utf-8"))
    assert state["close_allowed"] is True
    assert state["close_attempted"] is True
    assert state["tab"]["tab_id"]
    methods = [call.method for call in fake.calls]
    assert methods.count("close_pane") == (0 if change in {"moved", "close-fails"} else 1)
    should_close_tab = stalled or change in {"none", "extra-tab", "tab-close-fails", "result-before-settled"}
    assert methods.count("close_tab") == (1 if should_close_tab else 0)
    remaining = {pane.pane_id for pane in fake.list_panes()}
    if change == "none" or stalled:
        assert remaining == set()
    elif change in {"extra", "extra-tab"}:
        assert foreign_pane is not None
        assert remaining == {foreign_pane.pane_id}
    elif change == "moved":
        assert remaining == {owned_pane}
    elif change in {"close-fails", "result-before-settled", "tab-close-fails"}:
        assert remaining == (set() if change in {"result-before-settled", "tab-close-fails"} else {owned_pane})
    if change in {"close-fails", "moved", "tab-close-fails"}:
        assert state["close_reasons"]
        assert state["close_failures"]
        if change == "close-fails":
            assert state["panes"][0]["closed"] is False
    if change == "extra-tab":
        assert any("foreign tab" in reason for reason in state["retained_foreign_resources"])
    if change == "result-before-settled":
        assert 4.5 < clock.monotonic() < 8.0
        assert isinstance(fake, ResultRaceFake)
        assert fake.race_polls == 2
    if change == "extra":
        assert any("foreign pane" in reason for reason in state["retained_foreign_resources"])
    if stalled:
        assert len(fake.prompts) == 1
        assert manifest.failure_detail == ""
        assert 12.5 <= clock.monotonic() < 16.0
    prompt = fake.prompts[0][1]
    assert "LOOP_CONTEXT_V1=" in prompt
    assert "review-prepare" in prompt and "review-complete" in prompt
    assert "request-inspect" in prompt
    assert "input-write" in prompt and "完全な JSON で一度だけ実行する" in prompt
    assert shlex.quote(str(root)) in prompt


@pytest.mark.parametrize("result_kind", ["failed", "wrong-run", "wrong-head", "cleanup-incomplete", "partial"])
def test_failed_stale_or_partial_result_is_never_completion_evidence(tmp_path: Path, result_kind: str) -> None:
    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    clock = ScheduledClock()
    fake = FakeHerdr(
        clock,
        {
            "reviewer-a": [
                AgentScript(
                    kind="claude",
                    after_prompt=(
                        StatusStep(after_s=0.5, status=AgentStatus.WORKING),
                        StatusStep(after_s=1.0, status=AgentStatus.DONE),
                    ),
                )
            ]
        },
    )
    context = LoopContext(
        run_id="run-outcome",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    config = ReviewConfig.model_validate({"reviewers": ["reviewer-a"], "planner": "planner"})

    def write_result() -> None:
        request_path = next((store.session_dir / "requests").glob("*.json"))
        request = WorkerRequest.model_validate_json(request_path.read_text(encoding="utf-8"))
        result_path = store.session_dir / request.result_path
        result_path.parent.mkdir(parents=True, exist_ok=True)
        if result_kind == "partial":
            result_path.write_text(
                json.dumps({"schema_version": 1, "request_id": request.request_id}), encoding="utf-8"
            )
            return
        if result_kind == "cleanup-incomplete":
            receipt = ReviewReceipt(
                review_id=request.request_id,
                slot_id=request.slot_id,
                model_id="model-a",
                status=ReviewStatus.FAILED,
                saved=False,
                cleanup_status=CleanupStatus.FAILED,
                context=request.context,
                path=Path("reviews/failed.md"),
                sha256="a" * 64,
            )
            result = ReviewWorkerResult(
                request_id=request.request_id,
                context=request.context,
                slot_id=request.slot_id,
                status=ReviewStatus.FAILED,
                receipt=receipt,
                detail="cleanup failed",
            )
            save_result(result, request.result_path, root=store.session_dir)
            return
        failure_context = request.context
        if result_kind == "wrong-run":
            failure_context = request.context.model_copy(update={"run_id": "another-run"})
        elif result_kind == "wrong-head":
            failure_context = request.context.model_copy(update={"head_sha": "b" * 40})
        failure = WorkerFailure(
            request_id=request.request_id, slot_id=request.slot_id, context=failure_context, detail="worker failed"
        )
        save_result(failure, request.result_path, root=store.session_dir)

    clock.schedule(4.5, write_result)
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=5,
            phase_timeout_seconds=5,
        )
        manifest = phases.review(context)
        phases.close_phase(context, LoopPhase.REVIEW)

    assert manifest.status is ReviewStatus.FAILED
    assert manifest.reviews == ()
    assert not any(call.method in {"close_pane", "close_tab"} for call in fake.calls)


@pytest.mark.parametrize(
    "operation",
    [
        "create_tab",
        "split_pane",
        "create_tab-unparseable",
        "split_pane-unparseable",
        "create_tab-inconsistent",
        "split_pane-inconsistent",
    ],
)
def test_resource_creation_attempt_and_unknown_effect_are_persisted(tmp_path: Path, operation: str) -> None:
    class EffectThenErrorFake(FakeHerdr):
        def create_tab(self, *, label: str, cwd: Path) -> CreatedTab:
            created = super().create_tab(label=label, cwd=cwd)
            if operation == "create_tab":
                raise HerdrError("execution_failed", "create response was lost")
            if operation == "create_tab-unparseable":
                return cast(CreatedTab, object())
            if operation == "create_tab-inconsistent":
                wrong_root = created.root_pane.model_copy(update={"tab_id": "foreign-tab"})
                return created.model_copy(update={"root_pane": wrong_root})
            return created

        def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
            pane = super().split_pane(pane_id, direction=direction, cwd=cwd)
            if operation == "split_pane":
                raise HerdrError("execution_failed", "split response was lost")
            if operation == "split_pane-unparseable":
                return cast(PaneInfo, object())
            if operation == "split_pane-inconsistent":
                return pane.model_copy(update={"tab_id": "foreign-tab"})
            return pane

    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    context = LoopContext(
        run_id="run-unknown-create",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    clock = FakeClock()
    fake = EffectThenErrorFake(
        clock,
        {"reviewer-a": [AgentScript(kind="claude")], "reviewer-b": [AgentScript(kind="pi")]},
    )
    reviewers = ["reviewer-a"] if operation.startswith("create_tab") else ["reviewer-a", "reviewer-b"]
    config = ReviewConfig.model_validate({"reviewers": reviewers, "planner": "planner"})
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=2,
            phase_timeout_seconds=2,
        )
        message = (
            "unparseable"
            if operation.endswith("unparseable")
            else "response IDs"
            if operation == "create_tab-inconsistent"
            else "does not identify"
            if operation == "split_pane-inconsistent"
            else "response was lost"
        )
        with pytest.raises(LoopError, match=message):
            phases.review(context)
        with pytest.raises(LoopError, match="creation"):
            phases.close_phase(context, LoopPhase.REVIEW)

    state = json.loads(
        (store.session_dir / "resources/run-unknown-create/round-0/review.json").read_text(encoding="utf-8")
    )
    attempts = state["creation_attempts"]
    expected_operation = operation.removesuffix("-unparseable").removesuffix("-inconsistent")
    failed = next(attempt for attempt in attempts if attempt["operation"] == expected_operation)
    assert failed["status"] == "unknown"
    assert failed["reason"]
    if operation.endswith("inconsistent"):
        assert failed["reported_pane_id"]
        if expected_operation == "create_tab":
            assert failed["reported_tab_id"]
    if expected_operation == "split_pane":
        assert failed["parent_pane_id"]
    assert state["close_reasons"] or state["creation_attempts"]


@pytest.mark.parametrize("late_phase", [None, "plan", "implement"])
@pytest.mark.parametrize("repository", [Repository.PARENT, Repository.PUBLIC])
@pytest.mark.parametrize("agent_kind", ["pi", "claude"])
def test_planner_and_executor_use_durable_phase_bound_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, late_phase: str | None, repository: Repository, agent_kind: str
) -> None:
    from tools.herdr_pr_review import loop_artifacts

    root = tmp_path / "main root"
    monkeypatch.setattr(loop_artifacts, "_source_primary_worktree", lambda: root)
    store = _store(root)
    (root / "public").mkdir()
    repository_root = root if repository is Repository.PARENT else root / "public"
    target = PullRequestTarget(repository=repository, number=482)
    clock = ScheduledClock()

    class SettlingAfterResultFake(FakeHerdr):
        def __init__(self, fake_clock: FakeClock, launches: dict[str, list[AgentScript]]) -> None:
            super().__init__(fake_clock, launches)
            self.result_race_polls: dict[Path, int] = {}

        def list_agents(self):
            agents = super().list_agents()
            if late_phase is not None:
                return agents
            for result_file in (store.session_dir / "results").glob("*.json"):
                count = self.result_race_polls.get(result_file, 0)
                if count < 2:
                    self.result_race_polls[result_file] = count + 1
                    return tuple(agent.model_copy(update={"agent_status": AgentStatus.WORKING}) for agent in agents)
            return agents

    fake = SettlingAfterResultFake(
        clock,
        {
            "planner-cmd": [
                AgentScript(
                    kind=agent_kind,
                    input_ready_after_s=4.5,
                    after_prompt=(
                        StatusStep(after_s=0.5, status=AgentStatus.WORKING),
                        StatusStep(after_s=1.0, status=AgentStatus.DONE),
                    ),
                ),
                AgentScript(
                    kind=agent_kind,
                    input_ready_after_s=4.5,
                    after_prompt=(
                        StatusStep(after_s=0.5, status=AgentStatus.WORKING),
                        StatusStep(after_s=1.0, status=AgentStatus.DONE),
                    ),
                ),
            ]
        },
    )
    review_context = LoopContext(
        run_id="run-plan-impl",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    review_path = repository_root / "reviews" / "reviewer.md"
    review_path.parent.mkdir()
    review_path.write_text("review input", encoding="utf-8")
    receipt = ReviewReceipt(
        review_id="review-1",
        slot_id="reviewer-1",
        model_id="model-a",
        status=ReviewStatus.COMPLETED,
        saved=True,
        cleanup_status=CleanupStatus.SUCCEEDED,
        context=review_context,
        path=review_path.relative_to(root),
        sha256=sha256_file(review_path),
    )
    manifest = build_review_manifest(
        context=review_context,
        status=ReviewStatus.COMPLETED,
        reviews=(receipt,),
        findings=(ReviewFinding(id="reviewer-1:f1", content="issue", source="review-1"),),
    )
    settings = EffectiveLoopSettings(
        max_iterations=2,
        hold_action="skip",
        max_iterations_provenance=SettingProvenance.BUILTIN,
        hold_action_provenance=SettingProvenance.BUILTIN,
    )
    config = ReviewConfig.model_validate(
        {
            "reviewers": ["reviewer-a"],
            "planner": {"command": "planner-cmd", "instruction": "CUSTOM {skill} {args}"},
        }
    )
    phases = HerdrLoopPhases(
        herdr=fake,
        clock=clock,
        config=config,
        syntax=load_skill_syntax(),
        code_root=tmp_path,
        main_root=root,
        store=store,
        detect_timeout_seconds=5,
        phase_timeout_seconds=8,
    )

    plan_context = review_context.model_copy(update={"phase": LoopPhase.PLAN})

    def write_plan_result() -> None:
        if agent_kind == "claude" and late_phase != "plan":
            assert not fake.prompts
        request_path = next((store.session_dir / "requests").glob("*.json"))
        request = WorkerRequest.model_validate_json(request_path.read_text(encoding="utf-8"))
        plan = LoopPlan(
            context=request.context,
            status=PlanStatus.COMPLETED,
            manifest_sha256=manifest.manifest_sha256,
            reviewed_review_ids=("review-1",),
            fixed_policy="skip",
            policy_source=settings.hold_action_provenance,
            spec_path=Path("docs_draft/superpowers/loop-plan.md"),
            spec_sha256="0" * 64,
            findings=(
                PlanFinding(
                    id="reviewer-1:f1",
                    content="issue",
                    source="review-1",
                    original_disposition=Disposition.FIX,
                    reason="original reason",
                    final_disposition=Disposition.FIX,
                    decision_reason="adopted",
                    fix_approach="correct the issue",
                    change_targets=("src/example.py",),
                    verification="run tests",
                    verification_argv=(("uv", "run", "pytest"),),
                ),
            ),
            cleanup_status=CleanupStatus.NOT_REQUIRED,
        )
        spec = loop_artifacts.save_plan_spec(plan, plan.spec_path, root=root)
        plan = plan.model_copy(update={"spec_sha256": spec.sha256})
        save_result(plan, request.result_path, root=store.session_dir)

    clock.schedule(8.0 if late_phase == "plan" else 4.5, write_plan_result)
    with store.acquire(target):
        store.begin_run(review_context.run_id, target)
        if late_phase == "plan":
            with pytest.raises(LoopError, match="without a current typed result"):
                phases.plan(plan_context, manifest, settings)
            assert not any(call.method in {"close_pane", "close_tab"} for call in fake.calls)
            return
        plan = phases.plan(plan_context, manifest, settings)
        phases.close_phase(plan_context, LoopPhase.PLAN)

        implement_context = plan_context.model_copy(update={"phase": LoopPhase.IMPLEMENT})
        worktree = tmp_path / "isolated worktree"
        worktree.mkdir()

        def write_implementation_result() -> None:
            if agent_kind == "claude" and late_phase != "implement":
                assert len(fake.prompts) == 1
            request_path = next(
                path
                for path in (store.session_dir / "requests").glob("*.json")
                if json.loads(path.read_text(encoding="utf-8"))["role"] == "executor"
            )
            request = WorkerRequest.model_validate_json(request_path.read_text(encoding="utf-8"))
            assert request.worktree is not None
            result = ImplementationResult(
                context=request.context,
                start_context=request.context,
                status=ExecutionStatus.COMPLETED,
                worktree=request.worktree,
                adopted_finding_ids=request.adopted_finding_ids,
                changed_files=("src/example.py",),
                detail="precommit result",
            )
            save_result(result, request.result_path, root=store.session_dir)

        clock.schedule(clock.monotonic() + (8.0 if late_phase == "implement" else 4.5), write_implementation_result)
        if late_phase == "implement":
            with pytest.raises(LoopError, match="without a current typed result"):
                phases.implement(implement_context, plan, worktree)
            resource_state = store.session_dir / "resources/run-plan-impl/round-0/implement.json"
            assert json.loads(resource_state.read_text(encoding="utf-8"))["close_allowed"] is False
            assert [call.method for call in fake.calls].count("close_pane") == 1
            return
        implementation = phases.implement(implement_context, plan, worktree)
        phases.close_phase(implement_context, LoopPhase.IMPLEMENT)

    assert plan.context == plan_context
    assert implementation.context == implement_context
    assert implementation.adopted_finding_ids == ("reviewer-1:f1",)
    assert fake.prompts[0][1].startswith("CUSTOM review-fix-planning")
    assert "request-inspect" in fake.prompts[0][1]
    executor_prefix = "/pr-review-fix-loop" if agent_kind == "claude" else "/skill:pr-review-fix-loop"
    assert fake.prompts[1][1].startswith(executor_prefix)
    assert "request-inspect" in fake.prompts[1][1]
    for prompt in (fake.prompts[0][1], fake.prompts[1][1]):
        assert f"--directory {shlex.quote(str(tmp_path))} --project" in prompt
        assert "input-write" in prompt and "完全な JSON で一度だけ実行する" in prompt
        assert "loop_worker fail --request" in prompt and "--reason" in prompt
    planner_prompt, executor_prompt = fake.prompts[0][1], fake.prompts[1][1]
    assert str(store.session_dir / "inputs") in planner_prompt or "manifest_path" in planner_prompt
    assert "decision_reason" in planner_prompt
    planner_request = WorkerRequest.model_validate_json(
        next(
            path
            for path in (store.session_dir / "requests").glob("*.json")
            if json.loads(path.read_text(encoding="utf-8"))["role"] == "planner"
        ).read_text(encoding="utf-8")
    )
    assert planner_request.manifest_reference is not None
    executor_request = WorkerRequest.model_validate_json(
        next(
            path
            for path in (store.session_dir / "requests").glob("*.json")
            if json.loads(path.read_text(encoding="utf-8"))["role"] == "executor"
        ).read_text(encoding="utf-8")
    )
    for request in (planner_request, executor_request):
        assert request.source_root == tmp_path
        assert request.main_root == root
        assert request.repository_root == repository_root
    assert executor_request.worktree == worktree
    assert [call.args[1] for call in fake.calls if call.method == "create_tab"] == [str(root), str(root)]
    for phase in ("plan", "implement"):
        state = json.loads(
            (store.session_dir / f"resources/run-plan-impl/round-0/{phase}.json").read_text(encoding="utf-8")
        )
        assert all(attempt["cwd"] == str(root) for attempt in state["creation_attempts"])
    manifest_file_sha = planner_request.manifest_reference.sha256
    assert manifest_file_sha != manifest.manifest_sha256
    assert f"manifest_sha256 はこのファイルの sha256（{manifest_file_sha}）を返す" in planner_prompt
    assert f"manifest_sha256 フィールド（{manifest.manifest_sha256}）は manifest 内容の hash" in planner_prompt
    assert f"manifest は {manifest.manifest_sha256}" not in planner_prompt
    assert f"作業場所（owned worktree）: {worktree}" in executor_prompt
    assert "change_targets はこの worktree からの相対パス" in executor_prompt
    assert "CUSTOM" not in fake.prompts[1][1]
    assert sum(fake.result_race_polls.values()) == 4
    assert [call.method for call in fake.calls].count("close_pane") == 2
    assert [call.method for call in fake.calls].count("close_tab") == 2


def test_startup_failure_is_logged_and_never_closed_as_a_successful_phase(tmp_path: Path) -> None:
    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    clock = FakeClock()
    fake = FakeHerdr(clock, {"reviewer-a": [LaunchFailure(output="launch rejected")]})
    context = LoopContext(
        run_id="run-startup-failure",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    config = ReviewConfig.model_validate({"reviewers": ["reviewer-a"], "planner": "planner"})
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=2,
            phase_timeout_seconds=2,
        )
        manifest = phases.review(context)
        phases.close_phase(context, LoopPhase.REVIEW)

    assert manifest.status is ReviewStatus.FAILED
    assert not fake.prompts
    assert not any(call.method in {"close_pane", "close_tab"} for call in fake.calls)
    resource_state = json.loads(
        (store.session_dir / "resources/run-startup-failure/round-0/review.json").read_text(encoding="utf-8")
    )
    assert resource_state["close_allowed"] is False
    assert any(
        path.is_file() for path in (store.session_dir / "logs/run-startup-failure/round-0/review").glob("*.log")
    )


def test_claude_prompt_box_timeout_fails_review_before_the_phase_deadline_and_keeps_the_reason(tmp_path: Path) -> None:
    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    clock = FakeClock()
    fake = FakeHerdr(clock, {"ccdo": [AgentScript(kind="claude", input_ready_after_s=100)]})
    context = LoopContext(
        run_id="run-claude-startup",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    config = ReviewConfig.model_validate({"reviewers": ["ccdo"], "planner": "planner"})
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=6,
            phase_timeout_seconds=600,
        )
        manifest = phases.review(context)

    assert manifest.status is ReviewStatus.FAILED
    assert "default_known_agent_idle_fallback" in manifest.failure_detail
    assert fake.prompts == ()
    assert clock.monotonic() == 6


def test_review_instruction_build_failure_fails_the_slot_without_waiting_for_the_phase_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_phases
    from tools.herdr_pr_review.instructions import InstructionError

    root = tmp_path / "main root"
    store = _store(root)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    clock = FakeClock()
    fake = FakeHerdr(clock, {"reviewer-a": [AgentScript(kind="claude")]})
    context = LoopContext(
        run_id="run-build-failure",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    config = ReviewConfig.model_validate({"reviewers": ["reviewer-a"], "planner": "planner"})

    def refuse(*_args: object, **_kwargs: object) -> str:
        raise InstructionError(
            "no skill syntax for this agent kind", command="reviewer-a", kind="claude", skill="pr-review"
        )

    monkeypatch.setattr(loop_phases, "build_instruction", refuse)
    with store.acquire(target):
        store.begin_run(context.run_id, target)
        phases = HerdrLoopPhases(
            herdr=fake,
            clock=clock,
            config=config,
            syntax=load_skill_syntax(),
            code_root=tmp_path,
            main_root=root,
            store=store,
            detect_timeout_seconds=10,
            phase_timeout_seconds=600,
        )
        manifest = phases.review(context)

    assert manifest.status is ReviewStatus.FAILED
    assert "instruction could not be built" in manifest.failure_detail
    assert not any(call.method == "prompt_agent" for call in fake.calls)
    assert clock.monotonic() < 600


def test_executor_reported_failure_keeps_its_detail(tmp_path: Path) -> None:
    from tools.herdr_pr_review.loop_phases import checked_implementation_result

    context = LoopContext(
        run_id="run-executor",
        round_number=0,
        phase=LoopPhase.IMPLEMENT,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha="a" * 40,
    )
    worktree = tmp_path / "owned worktree"
    worktree.mkdir()
    failed = ImplementationResult(
        context=context,
        start_context=context,
        status=ExecutionStatus.FAILED,
        worktree=worktree,
        adopted_finding_ids=("reviewer-1:f1",),
        changed_files=(),
        detail="target file is generated; cannot apply the planned change",
    )

    with pytest.raises(LoopError, match="cannot apply the planned change"):
        checked_implementation_result(
            failed, context=context, worktree=worktree, adopted_finding_ids=("reviewer-1:f1",)
        )
    with pytest.raises(LoopError, match="did not match the fixed current request"):
        checked_implementation_result(
            failed.model_copy(update={"status": ExecutionStatus.COMPLETED}),
            context=context,
            worktree=worktree,
            adopted_finding_ids=("reviewer-1:other",),
        )
