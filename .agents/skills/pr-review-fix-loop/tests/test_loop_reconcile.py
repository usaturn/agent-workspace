"""マージ後に中断した記録を、原記録と外部状態を変えずに照合する。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest


def finalized(path: Path, kit: Any, comment_id: int, round_: int) -> Path:
    kit.finalize_result(path, "no_fix_needed", merged=True, round_=round_)
    value = json.loads(path.read_text(encoding="utf-8"))
    value["comment"] = {"action": "created", "comment_id": comment_id}
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


@pytest.fixture
def clock(loop: Any, monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    current = [datetime(2026, 10, 31, tzinfo=UTC)]
    monkeypatch.setattr(loop, "now", lambda: current[0].strftime("%Y-%m-%dT%H:%M:%SZ"))
    return current


@pytest.fixture
def aborted(loop: Any, env: Any, kit: Any, tmp_path: Path, clock: list[datetime]) -> tuple[Path, Path, int]:
    run_dir = Path(env.start()["run_dir"])
    head = env.gh.head()
    env.place_review(head)
    loop.cycle_begin(run_dir, github=env.github)
    new_head = env.push("review fixes")
    ref = f"alpha#H-1@{head[:12]}"
    env.gh.post_record(kit.round_record(1, head, "fixes_pushed", [kit.decision(ref, "fix", "new")], commit=new_head))
    loop.cycle_end(run_dir, github=env.github, pushed_sha=new_head)
    env.place_review(new_head)
    loop.cycle_begin(run_dir, github=env.github)
    comment_id = env.gh.post_record(
        kit.round_record(
            2,
            new_head,
            "no_fix_needed",
            [kit.decision(ref, "resolved", "changed", previous_state="fix")],
            seats=[kit.seat(head, rerun=False), kit.seat(new_head, "beta")],
        )
    )
    result = finalized(tmp_path / "finalize.json", kit, comment_id, 2)
    env.gh.merge()
    clock[0] += timedelta(minutes=1)
    loop.finish(run_dir, abort="external: cycle-end GitHub API unavailable")
    return run_dir, result, comment_id


def test_reconcile_preserves_abort_history_and_never_writes_to_github(
    loop: Any,
    env: Any,
    aborted: tuple[Path, Path, int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_dir, result, comment_id = aborted
    originals = {path: path.read_bytes() for path in run_dir.glob("*.json")}
    before = loop.status(run_dir)
    comments = list(env.gh.comments)
    env.gh.calls.clear()
    monkeypatch.setattr(loop, "GitHub", lambda: env.github)

    assert (
        loop.main(
            ["reconcile", "--run", str(run_dir), "--finalize-result", str(result), "--comment-id", str(comment_id)]
        )
        == 0
    )
    reconciled = json.loads(capsys.readouterr().out)
    after = loop.status(run_dir)

    assert reconciled["result"]["merged"] is True
    assert after["result"]["outcome"] == "no_fix_needed"
    assert after["original_result"] == before["result"]
    assert after["original_result"]["ended_by"] == "abort"
    assert after["cycles"][-1]["state"] == "ended"
    assert after["cycles"][-1]["round"] == 2
    assert after["next"] is None
    assert {path: path.read_bytes() for path in originals} == originals
    assert env.gh.comments == comments
    assert all(
        call[:2] == ["gh", "api"] and not any(arg in call for arg in ["--method", "-X", "-f", "-F"])
        for call in env.gh.calls
    )
    assert not loop.lock_path(env.review_dir).exists()

    sidecar = run_dir / "reconcile.json"
    saved = sidecar.read_bytes()
    modified = sidecar.stat().st_mtime_ns
    loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    assert sidecar.read_bytes() == saved
    assert sidecar.stat().st_mtime_ns == modified


def test_reconcile_keeps_the_abort_cutoff_after_held_resource_recovery(
    loop: Any, env: Any, kit: Any, tmp_path: Path, clock: list[datetime]
) -> None:
    head = env.gh.head()
    env.place_review(head)
    for round_, recovery in enumerate(("recover", "finish"), start=1):
        run_dir = Path(env.start()["run_dir"])
        loop.cycle_begin(run_dir, github=env.github)
        comment_id = env.gh.post_record(kit.round_record(round_, head, "no_fix_needed", []))
        result = finalized(tmp_path / f"{recovery}-finalize.json", kit, comment_id, round_)
        env.gh.merge()
        comment = next(item for item in env.gh.comments if item["id"] == comment_id)
        created, updated, merged = comment["created_at"], comment["updated_at"], env.gh.merged_at

        resource = env.tmp_root / f"{loop.TMP_PREFIX}{recovery}"
        resource.mkdir()
        run = loop.load_run(run_dir)
        run.resources.append(loop.Resource(path=str(resource), cycle=1, state="created"))
        loop.save_run(run_dir, run)
        clock[0] += timedelta(minutes=1)
        cutoff = loop.now()
        with pytest.raises(loop.LoopError) as held:
            loop.finish(run_dir, abort="external: runner stop not yet confirmed")
        assert held.value.code == 7
        assert loop.load_run(run_dir).state == "held"

        clock[0] += timedelta(minutes=5)
        later = loop.now()
        clock[0] += timedelta(minutes=1)
        if recovery == "recover":
            loop.recover(run_dir, operator_confirmed_stopped="ps confirmed no runner or reviewer processes")
        else:
            resource.rmdir()
            loop.finish(run_dir)
        originals = {path: path.read_bytes() for path in run_dir.glob("*.json")}

        # 回収前なら、中断後のマージ・更新・投稿も従来は採用されていた。同じ秒も拒否する。
        for timestamps in (
            (created, updated, later),
            (created, later, merged),
            (later, later, later),
            (created, updated, cutoff),
            (created, cutoff, merged),
        ):
            comment["created_at"], comment["updated_at"], env.gh.merged_at = timestamps
            with pytest.raises(loop.LoopError):
                loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
            assert not (run_dir / "reconcile.json").exists()

        comment["created_at"], comment["updated_at"], env.gh.merged_at = created, updated, merged
        reconciled = loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
        assert reconciled["result"]["merged"] is True
        assert {path: path.read_bytes() for path in originals} == originals
        env.gh.state = "open"
        env.gh.merged = False


def test_reconcile_refuses_a_finalize_for_another_comment(
    loop: Any, env: Any, kit: Any, aborted: tuple[Path, Path, int]
) -> None:
    run_dir, result, comment_id = aborted
    finalized(result, kit, comment_id + 1, 2)
    with pytest.raises(loop.LoopError):
        loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    assert not (run_dir / "reconcile.json").exists()


def test_reconcile_does_not_adopt_an_earlier_round_at_the_same_head(
    loop: Any, env: Any, kit: Any, tmp_path: Path, clock: list[datetime]
) -> None:
    head = env.gh.head()
    comment_id = env.gh.post_record(kit.round_record(1, head, "no_fix_needed", []))
    run_dir = Path(env.start()["run_dir"])
    env.place_review(head)
    loop.cycle_begin(run_dir, github=env.github)
    env.gh.merge()
    clock[0] += timedelta(minutes=1)
    loop.finish(run_dir, abort="external: no new cycle-end record")
    result = finalized(tmp_path / "finalize.json", kit, comment_id, 1)
    with pytest.raises(loop.LoopError):
        loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    assert not (run_dir / "reconcile.json").exists()


def test_reconcile_checks_actual_merge_state(loop: Any, env: Any, aborted: tuple[Path, Path, int]) -> None:
    run_dir, result, comment_id = aborted
    env.gh.merged = False
    with pytest.raises(loop.LoopError):
        loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    assert not (run_dir / "reconcile.json").exists()


def test_reconcile_preserves_an_existing_lock(loop: Any, env: Any, aborted: tuple[Path, Path, int]) -> None:
    run_dir, result, comment_id = aborted
    lock = loop.LockRecord(run_id="another-run", pr=loop.load_run(run_dir).pr, run_dir="other", created_at=loop.now())
    loop.acquire_lock(env.review_dir, lock)
    lock_file = loop.lock_path(env.review_dir)
    saved = lock_file.read_bytes()
    with pytest.raises(loop.LoopError):
        loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    assert lock_file.read_bytes() == saved
    assert not (run_dir / "reconcile.json").exists()


def test_reconcile_cannot_overwrite_different_evidence(loop: Any, env: Any, aborted: tuple[Path, Path, int]) -> None:
    run_dir, result, comment_id = aborted
    loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    sidecar = run_dir / "reconcile.json"
    saved = sidecar.read_bytes()
    result.write_text(result.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(loop.LoopError):
        loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    assert sidecar.read_bytes() == saved


def test_status_rejects_evidence_for_changed_original_records(
    loop: Any, env: Any, aborted: tuple[Path, Path, int]
) -> None:
    run_dir, result, comment_id = aborted
    loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    cycle = run_dir / "cycle-2.json"
    cycle.write_text(cycle.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(loop.LoopError):
        loop.status(run_dir)


def test_reconcile_cannot_adopt_later_runs_finalization(loop: Any, env: Any, kit: Any, clock: list[datetime]) -> None:
    first = Path(env.start()["run_dir"])
    head = env.gh.head()
    env.place_review(head)
    loop.cycle_begin(first, github=env.github)
    clock[0] += timedelta(minutes=1)
    loop.finish(first, abort="external: finalize was not reached")

    clock[0] += timedelta(minutes=1)
    second = Path(env.start()["run_dir"])
    begun = loop.cycle_begin(second, github=env.github)
    comment_id = env.gh.post_record(kit.round_record(1, head, "no_fix_needed", []))
    result = finalized(Path(begun["finalize_result_file"]), kit, comment_id, 1)
    env.gh.merge()
    clock[0] += timedelta(minutes=1)
    loop.cycle_end(second, finalize_result=result, github=env.github)
    loop.finish(second)

    with pytest.raises(loop.LoopError):
        loop.reconcile(first, finalize_result=result, comment_id=comment_id, github=env.github)
    assert not (first / "reconcile.json").exists()


def test_reconcile_excludes_comments_ignored_by_record_reader(
    loop: Any, env: Any, aborted: tuple[Path, Path, int]
) -> None:
    run_dir, result, comment_id = aborted
    comment = next(item for item in env.gh.comments if item["id"] == comment_id)
    comment["body"] = comment["body"].split("\n", 1)[1]
    with pytest.raises(loop.LoopError):
        loop.reconcile(run_dir, finalize_result=result, comment_id=comment_id, github=env.github)
    assert not (run_dir / "reconcile.json").exists()
