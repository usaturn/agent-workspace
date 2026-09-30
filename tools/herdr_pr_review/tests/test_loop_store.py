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


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "parent"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "--quiet"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
    return root


def _store(root: Path) -> LoopStore:
    def create_session_dir(main_root: Path, topic: str) -> Path:
        base = main_root / "tmp" / "agents"
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"{topic}-{len(list(base.iterdir()))}"
        path.mkdir()
        return path

    return LoopStore(root, session_dir_factory=create_session_dir)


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
    root = _repo(tmp_path)
    first = _store(root)
    second = _store(root)

    with first.acquire(_target()):
        with pytest.raises(LoopLockError, match="already active"):
            second.acquire(_target())

    with second.acquire(_target()):
        pass


def test_same_number_in_another_repository_has_a_distinct_lock(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    store = _store(root)

    with store.acquire(_target(Repository.PARENT, 482)):
        with store.acquire(_target(Repository.PUBLIC, 482)):
            with store.acquire(_target(Repository.PARENT, 483)):
                pass


def test_release_does_not_delete_an_owner_record_replaced_by_a_new_token(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    store = _store(root)
    lease = store.acquire(_target())
    lease.__enter__()
    owner_path = lease.owner_path
    owner = json.loads(owner_path.read_text(encoding="utf-8"))
    owner["token"] = "new-owner-token"
    owner_path.write_text(json.dumps(owner), encoding="utf-8")

    lease.release()

    assert json.loads(owner_path.read_text(encoding="utf-8"))["token"] == "new-owner-token"


def test_stale_owner_record_is_not_overwritten_after_process_lock_is_released(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    store = _store(root)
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
    store = _store(_repo(tmp_path))
    owner_path: Path | None = None

    with pytest.raises(KeyboardInterrupt):
        with store.acquire(_target()) as lease:
            owner_path = lease.owner_path
            raise KeyboardInterrupt

    assert owner_path is not None and owner_path.exists()
    with pytest.raises(LoopLockError, match="owner record"):
        store.acquire(_target())


def test_run_events_and_terminal_summary_are_durable(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    store = _store(root)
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


def test_corrupt_durable_ledger_fails_closed(tmp_path: Path) -> None:
    store = _store(_repo(tmp_path))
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
