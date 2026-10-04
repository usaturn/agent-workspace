from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from tools.herdr_pr_review.loop_models import (
    LoopContext,
    LoopEvent,
    LoopEventKind,
    LoopPhase,
    LoopStatus,
)
from tools.herdr_pr_review.loop_store import LoopLockError, LoopStore, LoopStoreError
from tools.herdr_pr_review.models import PullRequestTarget, Repository


def create_repo(tmp_path: Path) -> Path:
    root = tmp_path / "parent"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "--quiet"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
    return root


def create_store(root: Path) -> LoopStore:
    def create_session_dir(main_root: Path, topic: str) -> Path:
        base = main_root / "tmp" / "agents"
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"{topic}-{len(list(base.iterdir()))}"
        path.mkdir()
        return path

    return LoopStore(root, session_dir_factory=create_session_dir)


def prepare_stopped_owner(store: LoopStore, target: PullRequestTarget) -> Path:
    """Create a valid retained owner for a stopped controller in an isolated fixture."""
    with store.acquire(target) as lease:
        lease.preserve_owner()
        owner_path = lease.owner_path
    owner = json.loads(owner_path.read_text(encoding="utf-8"))
    owner["pid"] = 1_073_741_823  # impossible Linux PID; never a real controller
    owner_path.write_text(json.dumps(owner), encoding="utf-8")
    return owner_path


def prepare_recovery_checkpoint(store: LoopStore, prior_run_id: str, new_run_id: str) -> None:
    """Persist an actual prior request/result, keeping its validated lineage intact."""
    prior = store.load_saved_run(prior_run_id)
    evidence = store.load_finalization(prior_run_id, prior.target)
    context = prior.events[-1].context.model_copy(update={"run_id": new_run_id})
    store.begin_run(new_run_id, prior.target)
    store.append_event(
        new_run_id,
        LoopEvent(
            sequence=1,
            kind=LoopEventKind.FINALIZATION_STARTED,
            context=context,
            finalization_request=evidence.request,
            finalization=evidence.previous,
            previous_run_id=prior_run_id,
        ),
    )


def _target(repository: Repository = Repository.PARENT, number: int = 482) -> PullRequestTarget:
    return PullRequestTarget(repository=repository, number=number)


def _event(sequence: int = 1) -> LoopEvent:
    return LoopEvent(
        sequence=sequence,
        kind=LoopEventKind.REVIEW_COMPLETED,
        context=LoopContext(
            run_id="run-1",
            round_number=1,
            phase=LoopPhase.REVIEW,
            repository=Repository.PARENT,
            pr_number=482,
            head_sha="a" * 40,
        ),
        detail="review finished",
    )


def test_same_pr_in_the_shared_git_common_dir_is_exclusively_locked(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    first = create_store(root)
    second = create_store(root)

    with first.acquire(_target()):
        with pytest.raises(LoopLockError, match="already active"):
            second.acquire(_target())

    with second.acquire(_target()):
        pass


def test_same_number_in_another_repository_has_a_distinct_lock(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    store = create_store(root)

    with store.acquire(_target(Repository.PARENT, 482)):
        with store.acquire(_target(Repository.PUBLIC, 482)):
            with store.acquire(_target(Repository.PARENT, 483)):
                pass


def test_release_does_not_delete_an_owner_record_replaced_by_a_new_token(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    store = create_store(root)
    lease = store.acquire(_target())
    lease.__enter__()
    owner_path = lease.owner_path
    owner = json.loads(owner_path.read_text(encoding="utf-8"))
    owner["token"] = "new-owner-token"
    owner_path.write_text(json.dumps(owner), encoding="utf-8")

    lease.release()

    assert json.loads(owner_path.read_text(encoding="utf-8"))["token"] == "new-owner-token"


def test_stale_owner_record_is_not_overwritten_after_process_lock_is_released(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    store = create_store(root)
    lease = store.acquire(_target())
    owner_path = lease.owner_path
    owner_path.write_text(
        json.dumps({"token": "previous-controller", "pid": 999999, "worker": "possibly-active"}),
        encoding="utf-8",
    )
    lease.release()

    with pytest.raises(LoopLockError, match="owner record"):
        store.acquire(_target())

    assert json.loads(owner_path.read_text(encoding="utf-8"))["token"] == "previous-controller"


def test_interruption_preserves_owner_record_for_uncertain_workers(tmp_path: Path) -> None:
    store = create_store(create_repo(tmp_path))
    owner_path: Path | None = None

    with pytest.raises(KeyboardInterrupt):
        with store.acquire(_target()) as lease:
            owner_path = lease.owner_path
            raise KeyboardInterrupt

    assert owner_path is not None and owner_path.exists()
    with pytest.raises(LoopLockError, match="owner record"):
        store.acquire(_target())


def test_run_events_and_terminal_summary_are_durable(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    store = create_store(root)
    target = _target()
    store.begin_run("run-1", target)
    store.append_event("run-1", _event())
    summary = store.make_summary(
        run_id="run-1",
        context=_event().context,
        status=LoopStatus.COMPLETED,
        rounds_completed=1,
        final_head_sha="a" * 40,
        final_review_completed=True,
    )
    store.finish(summary)

    loaded = store.load_run("run-1")
    assert loaded.events == (_event(),)
    assert loaded.summary == summary
    assert loaded.state == "completed"
    assert loaded.path.is_relative_to(store.session_dir)


def test_terminal_summary_includes_durable_phase_logs(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    store = create_store(root)
    target = _target()
    context = _event().context
    store.begin_run(context.run_id, target)
    log_path = store.session_dir / "logs" / context.run_id / "round-0" / "review" / "reviewer-1.log"
    log_path.parent.mkdir(parents=True)
    log_path.write_text("phase output", encoding="utf-8")
    summary = store.make_summary(
        run_id=context.run_id,
        context=context,
        status=LoopStatus.COMPLETED,
        rounds_completed=1,
        final_head_sha="a" * 40,
        final_review_completed=True,
    )

    store.finish(summary)

    loaded = store.load_run(context.run_id)
    assert loaded.summary is not None
    assert log_path in loaded.summary.log_paths


def test_corrupt_durable_ledger_fails_closed(tmp_path: Path) -> None:
    store = create_store(create_repo(tmp_path))
    store.begin_run("run-1", _target())
    path = store.ledger_path("run-1")
    path.write_text("not json", encoding="utf-8")

    with pytest.raises(LoopStoreError, match="invalid"):
        store.load_run("run-1")
    with pytest.raises(LoopStoreError, match="invalid"):
        store.append_event("run-1", _event())


def test_agent_tmp_root_is_checked_before_a_unique_session_is_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.herdr_pr_review import loop_store as store_module

    canonical_root = tmp_path / "canonical"
    canonical_root.mkdir()
    calls: list[tuple[str, ...]] = []

    def fake_run(argv: Sequence[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        command = tuple(argv)
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, str(canonical_root), "")

    monkeypatch.setattr(store_module.subprocess, "run", fake_run)

    with pytest.raises(LoopStoreError, match="main root"):
        LoopStore._create_agent_tmp_session(  # pyright: ignore[reportPrivateUsage]
            tmp_path / "wrong-root", "pr-review-loop"
        )

    assert len(calls) == 1
    assert calls[0][-1] == "root"


def test_current_worker_request_is_hash_and_owner_bound_in_the_durable_ledger(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    store = create_store(root)
    target = _target()
    context = LoopContext(
        run_id="run-worker",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    request_path = Path("requests/request-current.json")
    request_file = store.session_dir / request_path
    request_file.parent.mkdir(parents=True)
    request_file.write_text('{"schema_version":1}', encoding="utf-8")
    digest = __import__("hashlib").sha256(request_file.read_bytes()).hexdigest()

    with store.acquire(target):
        store.begin_run(context.run_id, target)
        store.record_worker_requests(
            context.run_id,
            (("request-current", "reviewer-1", LoopPhase.REVIEW, context, request_path, digest),),
        )
        record = store.load_run(context.run_id)

    (pointer,) = record.current_worker_requests
    assert (pointer.request_id, pointer.slot_id, pointer.context, pointer.path, pointer.sha256) == (
        "request-current",
        "reviewer-1",
        context,
        request_path,
        digest,
    )
    assert pointer.owner_token


def test_current_worker_request_registration_rejects_wrong_run_or_changed_request_file(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    store = create_store(root)
    target = _target()
    context = LoopContext(
        run_id="run-worker",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    request_path = Path("requests/request-current.json")
    request_file = store.session_dir / request_path
    request_file.parent.mkdir(parents=True)
    request_file.write_text("original", encoding="utf-8")
    digest = __import__("hashlib").sha256(request_file.read_bytes()).hexdigest()

    with store.acquire(target):
        store.begin_run(context.run_id, target)
        request_file.write_text("tampered", encoding="utf-8")
        with pytest.raises(LoopStoreError, match="hash"):
            store.record_worker_requests(
                context.run_id,
                (("request-current", "reviewer-1", LoopPhase.REVIEW, context, request_path, digest),),
            )


def test_current_worker_request_rejects_symlinked_session_parent(tmp_path: Path) -> None:
    root = create_repo(tmp_path)
    store = create_store(root)
    target = _target()
    context = LoopContext(
        run_id="run-worker",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=target.repository,
        pr_number=target.number,
        head_sha="a" * 40,
    )
    real_requests = store.session_dir / "real-requests"
    real_requests.mkdir()
    request_file = real_requests / "request-current.json"
    request_file.write_text('{"schema_version":1}', encoding="utf-8")
    (store.session_dir / "requests").symlink_to(real_requests, target_is_directory=True)
    relative = Path("requests/request-current.json")
    digest = __import__("hashlib").sha256(request_file.read_bytes()).hexdigest()

    with store.acquire(target):
        store.begin_run(context.run_id, target)
        with pytest.raises(LoopStoreError, match="unsafe"):
            store.record_worker_requests(
                context.run_id,
                (("request-current", "reviewer-1", LoopPhase.REVIEW, context, relative, digest),),
            )


def test_owner_record_names_its_session_and_lock_error_names_the_owner_path(tmp_path: Path) -> None:
    store = create_store(create_repo(tmp_path))
    owner_path: Path | None = None

    with pytest.raises(KeyboardInterrupt):
        with store.acquire(_target()) as lease:
            owner_path = lease.owner_path
            raise KeyboardInterrupt

    assert owner_path is not None
    owner = json.loads(owner_path.read_text(encoding="utf-8"))
    assert owner["session_dir"] == str(store.session_dir)
    with pytest.raises(LoopLockError) as rejected:
        create_store(store.main_root).acquire(_target())
    assert str(owner_path) in str(rejected.value)


@pytest.mark.parametrize("has_owner", [False, True])
def test_recovery_preparation_keeps_prior_ownership_and_holds_the_shared_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, has_owner: bool
) -> None:
    from tools.herdr_pr_review import launch
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario

    _status, prior, _scenario, _git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    owner_path = (
        prepare_stopped_owner(old_store, target)
        if has_owner
        else next((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.lock")).with_suffix(".owner.json")
    )
    before = owner_path.read_bytes() if has_owner else None
    store = create_store(old_store.main_root)
    contender = create_store(old_store.main_root)
    with store.acquire_recovery(target, prior.context.run_id) as lease:
        assert (owner_path.read_bytes() if owner_path.exists() else None) == before
        with pytest.raises(LoopLockError, match="already active"):
            contender.acquire(target)
        assert launch._check_lock(old_store.main_root, target).level == "ng"  # pyright: ignore[reportPrivateUsage]
        with pytest.raises(LoopStoreError, match="missing"):
            lease.activate("missing-checkpoint")
        assert (owner_path.read_bytes() if owner_path.exists() else None) == before
    assert (owner_path.read_bytes() if owner_path.exists() else None) == before
    assert launch._check_lock(old_store.main_root, target).level == "ok"  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize("has_owner", [False, True])
def test_recovery_activation_requires_its_own_supported_checkpoint_and_survives_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, has_owner: bool
) -> None:
    from tools.herdr_pr_review import loop_store
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario

    _status, prior, _scenario, _git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    owner_path = (
        prepare_stopped_owner(old_store, target)
        if has_owner
        else next((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.lock")).with_suffix(".owner.json")
    )
    before = owner_path.read_bytes() if has_owner else None
    ancestor = old_store.ledger_path(prior.context.run_id).read_bytes()
    store = create_store(old_store.main_root)
    with store.acquire_recovery(target, prior.context.run_id) as lease:
        with pytest.raises(LoopStoreError, match="lease/session"):
            lease.activate(prior.context.run_id)
        store.begin_run("no-checkpoint", target)
        with pytest.raises(LoopStoreError, match="checkpoint"):
            lease.activate("no-checkpoint")
        prepare_recovery_checkpoint(store, prior.context.run_id, "supported-recovery")
        replace = loop_store.os.replace

        def fail_owner_replace(source: str | Path, destination: str | Path) -> None:
            if Path(destination) == owner_path:
                raise OSError("owner replacement unavailable")
            replace(source, destination)

        with monkeypatch.context() as fault:
            fault.setattr(loop_store.os, "replace", fail_owner_replace)
            with pytest.raises(LoopStoreError, match="owner"):
                lease.activate("supported-recovery")
        assert (owner_path.read_bytes() if owner_path.exists() else None) == before
        lease.activate("supported-recovery")
        owner = json.loads(owner_path.read_text())
        assert owner["token"] == lease.owner_token
        assert owner["session_dir"] == str(store.session_dir)
        assert store.load_finalization("supported-recovery", target).record.run_id == "supported-recovery"
        lease.preserve_owner()
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == ancestor
    owner["pid"] = 1_073_741_823
    owner_path.write_text(json.dumps(owner))
    with create_store(old_store.main_root).acquire_recovery(target, "supported-recovery"):
        pass


@pytest.mark.parametrize("field", ["token", "session_dir", "repository", "pr_number"])
def test_recovery_activation_refuses_a_replaced_prior_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario

    _status, prior, _scenario, _git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    owner_path = prepare_stopped_owner(old_store, target)
    store = create_store(old_store.main_root)
    with store.acquire_recovery(target, prior.context.run_id) as lease:
        owner = json.loads(owner_path.read_text())
        owner[field] = 999 if field == "pr_number" else "changed-owner"
        owner_path.write_text(json.dumps(owner))
        before = owner_path.read_bytes()
        with pytest.raises(LoopLockError, match="changed"):
            lease.activate("not-authorized")
    assert owner_path.read_bytes() == before


@pytest.mark.parametrize("has_owner", [False, True])
def test_owner_write_failure_after_replacement_still_names_a_supported_recovery_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, has_owner: bool
) -> None:
    import stat

    from tools.herdr_pr_review import loop_store
    from tools.herdr_pr_review.loop import resume_finalization
    from tools.herdr_pr_review.tests.finalization_fakes import FakeFinalizationGitHub
    from tools.herdr_pr_review.tests.test_loop_e2e import run_scenario

    _status, prior, _scenario, git, old_store, target = run_scenario(tmp_path, monkeypatch, mode="repair")
    owner_path = (
        prepare_stopped_owner(old_store, target)
        if has_owner
        else next((old_store.common_dir / "herdr-pr-review" / "locks").glob("*.lock")).with_suffix(".owner.json")
    )
    ancestor = old_store.ledger_path(prior.context.run_id).read_bytes()
    store = create_store(old_store.main_root)
    fsync = loop_store.os.fsync

    def fail_directory_sync(descriptor: int) -> None:
        if stat.S_ISDIR(loop_store.os.fstat(descriptor).st_mode):
            raise OSError("owner directory sync failed after replacement")
        fsync(descriptor)

    with pytest.raises(LoopStoreError, match="owner"):
        with store.acquire_recovery(target, prior.context.run_id) as lease:
            prepare_recovery_checkpoint(store, prior.context.run_id, "durable-before-owner")
            with monkeypatch.context() as fault:
                fault.setattr(loop_store.os, "fsync", fail_directory_sync)
                lease.activate("durable-before-owner")
    owner = json.loads(owner_path.read_text())
    assert owner["session_dir"] == str(store.session_dir)
    assert store.load_finalization("durable-before-owner", target).record.run_id == "durable-before-owner"
    owner["pid"] = 1_073_741_823
    owner_path.write_text(json.dumps(owner))
    github = FakeFinalizationGitHub(git.snapshot)
    github.merged[target] = "e" * 40
    recovered = resume_finalization(
        run_id="durable-before-owner", target=target, git=git, github=github, store=create_store(old_store.main_root)
    )
    assert recovered.status is LoopStatus.COMPLETED and not owner_path.exists()
    assert old_store.ledger_path(prior.context.run_id).read_bytes() == ancestor
