"""ロック・サイクルの状態・判断の記録の照合・結果ごとの終わり方を、偽の gh と bare remote で確かめる。

計画担当（review-fix-planning）の代わりに、テストが記録の投稿・push・マージを行う。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest


def reuse_or_run(loop: Any, env: Any) -> dict[str, Any]:
    """現在の HEAD の成果 2 件を置いてから cycle-begin を呼び、レビュアーを起動せずに計画の段階へ進める。

    レビュアーの起動は test_loop_review で確かめる。
    """
    env.place_review(env.gh.head())
    begun: dict[str, Any] = loop.cycle_begin(Path(env.run_dirs[-1]), github=env.github)
    assert begun["review"]["mode"] == "reuse"
    return begun


def test_second_start_is_refused_while_the_first_run_holds_the_lock(loop: Any, env: Any) -> None:
    first = env.start()

    with pytest.raises(loop.LoopError) as error:
        env.start()

    assert error.value.code == 3
    assert error.value.stage == "lock_held"
    lock = json.loads((env.review_dir / "loop/lock.json").read_text(encoding="utf-8"))
    assert lock["run_id"] == first["run_id"]


@pytest.mark.parametrize(
    ("entrypoint", "hold_options", "expected"),
    [
        ("api", {"hold_action": "fix"}, "fix"),
        ("cli", {"hold_action": "fix"}, "fix"),
    ],
)
def test_start_records_options_and_effective_assignments(
    loop: Any,
    env: Any,
    kit: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    entrypoint: str,
    hold_options: dict[str, Any],
    expected: str,
) -> None:
    # CLI でも保存と計画への引き渡しは実 helper を使い、GitHub と親 checkout の探索だけ隔離する。
    if entrypoint == "api":
        started = env.start(assign=["inspect=beta,alpha", "implement=beta"], max_cycles=2, **hold_options)
    else:
        monkeypatch.setattr(loop, "GitHub", lambda: env.github)
        monkeypatch.setattr(loop.target, "default_parent_root", lambda: env.parent)
        args = [
            "start",
            f"#{kit.number}",
            "--controller-model",
            "test-planner",
            "--controller-runtime",
            "agy",
            "--max-cycles",
            "2",
            "--assign",
            "inspect=beta,alpha",
            "--assign",
            "implement=beta",
            "--template",
            str(env.template),
        ]
        if hold_options:
            args += ["--hold-action", hold_options["hold_action"]]
        assert loop.main(args) == 0
        started = json.loads(capsys.readouterr().out)
        env.run_dirs.append(Path(started["run_dir"]))

    run_dir = Path(started["run_dir"])
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert run["options"]["max_cycles"] == 2
    assert run["options"]["hold_action"] == expected
    # 固定した CLI run に未照合の成果を置かず、保存済みの run から計画への引き渡しを組み立てる。
    assert loop.planning_guidance(loop.load_run(run_dir))["hold_action"] == expected
    assert run["assignments"]["review"]["inspect"]["agents"] == ["beta", "alpha"]
    assert run["assignments"]["fix"]["implement"]["agents"] == ["beta"]
    if entrypoint == "api":
        assert run["tool_commit"] == kit.git(env.parent, "rev-parse", "HEAD")
    if entrypoint == "cli":
        assert run["controller"] == {"model": "test-planner", "runtime": "agy", "model_source": "declared"}
    assert started["next"][-3:] == ["cycle-begin", "--run", started["run_dir"]]


def test_start_refuses_a_malformed_controller_runtime_before_touching_github(
    loop: Any,
    env: Any,
    kit: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 形式の検査が外れると、不正な値が黙って run.json に保存される。
    # GitHub・ロック・run に触れる前に止まることを確かめる。
    monkeypatch.setattr(loop, "GitHub", lambda: pytest.fail("GitHub に触れた"))
    monkeypatch.setattr(loop.target, "default_parent_root", lambda: env.parent)

    code = loop.main(
        [
            "start",
            f"#{kit.number}",
            "--controller-model",
            "test-planner",
            "--controller-runtime",
            "Claude Code",
            "--template",
            str(env.template),
        ]
    )

    output = json.loads(capsys.readouterr().out)
    assert code == 2
    assert output["status"] == "error"
    assert output["stage"] == "arguments"
    assert not (env.review_dir / "loop" / "lock.json").exists()
    assert list((env.parent / "reviews").glob("**/run.json")) == []


def test_record_for_another_head_is_not_taken_as_this_cycle(loop: Any, env: Any, kit: Any) -> None:
    env.start()
    old_head = env.gh.head()
    env.gh.post_record(kit.round_record(1, old_head, "stopped", [], stop_reason="external: 古い記録", seats=[]))
    env.push("別の commit")
    reuse_or_run(loop, env)

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(env.run_dirs[-1], github=env.github)

    assert error.value.stage == "record_missing"


def test_a_later_push_by_another_session_is_not_recorded_as_this_runs_fix(loop: Any, env: Any, kit: Any) -> None:
    env.start()
    head = env.gh.head()
    reuse_or_run(loop, env)
    ours = env.push("自分の修正")
    ref = f"alpha#H-1@{head[:12]}"
    env.gh.post_record(kit.round_record(1, head, "fixes_pushed", [kit.decision(ref, "fix", "new")], commit=ours))
    theirs = env.push("ほかのセッションの push")

    ended = loop.cycle_end(env.run_dirs[-1], github=env.github, pushed_sha=ours)

    cycle = json.loads((env.run_dirs[-1] / "cycle-1.json").read_text(encoding="utf-8"))
    assert cycle["planning"]["outcome"] == "fixes_pushed"
    assert cycle["planning"]["commit"] == ours
    assert cycle["planning"]["pushed_sha"] == ours
    assert cycle["planning"]["foreign_head"] == theirs
    assert ended["foreign_head"] == theirs
    run = json.loads((env.run_dirs[-1] / "run.json").read_text(encoding="utf-8"))
    assert run["result"]["outcome"] == "stopped"
    assert ended["next"][-3:] == ["finish", "--run", str(env.run_dirs[-1])]


def test_read_back_push_is_not_retried_when_remote_returns_to_previous_head(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    run_dir = Path(env.start()["run_dir"])
    head = env.gh.head()
    reuse_or_run(loop, env)
    pushed = env.push("自分の修正")
    assert env.gh.head() == pushed
    ref = f"alpha#H-1@{head[:12]}"
    record_file = tmp_path / "record.json"
    record = kit.round_record(1, head, "fixes_pushed", [kit.decision(ref, "fix", "new")], commit=pushed)
    record_file.write_text(json.dumps(record), encoding="utf-8")
    kit.git(env.work, "push", "-q", "-f", str(env.remote), f"{head}:refs/heads/feature/demo")
    assert env.gh.head() == head

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(run_dir, github=env.github, record_file=record_file, pushed_sha=pushed)

    assert (error.value.stage, error.value.cause) == ("pushed_head_mismatch", "wait")
    rejection = loop._default_rejection(error.value, command_name="cycle-end", run_dir=run_dir)
    operations = [cast(str | list[str], item["operation"]) for item in rejection["next_operations"]]
    assert any(
        isinstance(op, list) and "finish" in op and any(arg.startswith("--abort=") for arg in op) for op in operations
    )
    assert not any(isinstance(op, str) and "push" in op and "やり直" in op for op in operations)


def test_continued_runs_keep_the_cycle_limit_and_failure_counts(loop: Any, env: Any, kit: Any) -> None:
    max_cycles = 2
    signature = "loop:review:head_moved"
    first = Path(env.start(max_cycles=max_cycles)["run_dir"])
    head = env.gh.head()
    reuse_or_run(loop, env)
    pushed = env.push("1 サイクル目の修正")
    first_ref = f"alpha#H-1@{head[:12]}"
    env.gh.post_record(
        kit.round_record(1, head, "fixes_pushed", [kit.decision(first_ref, "fix", "new")], commit=pushed)
    )
    loop.cycle_end(first, github=env.github, pushed_sha=pushed)
    loop.finish(first, abort="external: テストの中断")

    second_out = env.start(max_cycles=max_cycles, continue_from=first, failure_signature=signature)
    second = Path(second_out["run_dir"])
    assert second_out["same_failure"]["count"] == 1
    assert not second_out["same_failure"]["mechanical_retry_exhausted"]
    # サイクルを始める前に同じ原因で閉じても、失敗は数え、サイクルの枠は消費しない。
    loop.finish(second, abort="external: 同じ原因で再び中断")

    last_out = env.start(max_cycles=max_cycles, continue_from=second, failure_signature=signature)
    last = Path(last_out["run_dir"])
    assert last_out["chain"]["cycles_carried"] == 1
    assert last_out["same_failure"]["count"] == 2
    assert last_out["same_failure"]["mechanical_retry_exhausted"]
    saved = json.loads((last / "run.json").read_text(encoding="utf-8"))
    assert saved["options"]["max_cycles"] == loop.status(run_dir=last)["cycles_remaining"] == 1

    head = env.gh.head()
    reuse_or_run(loop, env)
    assert loop.status(run_dir=last)["cycles_remaining"] == 0
    pushed = env.push("2 サイクル目の修正")
    decisions = [
        kit.decision(first_ref, "resolved", "changed", previous_state="fix"),
        kit.decision(f"alpha#H-1@{head[:12]}", "fix", "new"),
    ]
    env.gh.post_record(kit.round_record(2, head, "fixes_pushed", decisions, commit=pushed))
    ended = loop.cycle_end(last, github=env.github, pushed_sha=pushed)
    assert ended["next"][-3:] == ["finish", "--run", str(last)]
    with pytest.raises(loop.LoopError):
        loop.cycle_begin(last, github=env.github)
    assert loop.finish(last)["result"]["ended_by"] == "cycle_limit"

    # 古い run から枝を作ると、後続の run のサイクルと失敗を落とせるので拒否する。
    with pytest.raises(loop.LoopError) as branched:
        env.start(max_cycles=max_cycles, continue_from=first, failure_signature=signature)
    assert branched.value.cause == "input"

    with pytest.raises(loop.LoopError) as limited:
        env.start(max_cycles=max_cycles, continue_from=last, failure_signature=signature)
    assert limited.value.cause == "limit"


def test_no_fix_needed_needs_a_merged_finalize_result_at_the_same_head(loop: Any, env: Any, kit: Any) -> None:
    env.start()
    head = env.gh.head()
    begun = reuse_or_run(loop, env)
    comment = env.gh.post_record(kit.round_record(1, head, "no_fix_needed", []))

    with pytest.raises(loop.LoopError) as missing:
        loop.cycle_end(env.run_dirs[-1], github=env.github)
    assert (missing.value.code, missing.value.stage) == (2, "arguments")

    result = kit.finalize_result(
        Path(begun["finalize_result_file"]), "no_fix_needed", merged=True, round_=1, comment_id=comment
    )
    with pytest.raises(loop.LoopError) as unmerged:
        loop.cycle_end(env.run_dirs[-1], github=env.github, finalize_result=result)
    assert (unmerged.value.code, unmerged.value.stage) == (4, "merge_mismatch")

    env.gh.merge()
    ended = loop.cycle_end(env.run_dirs[-1], github=env.github)
    assert ended["outcome"] == "no_fix_needed"
    run = json.loads((env.run_dirs[-1] / "run.json").read_text(encoding="utf-8"))
    assert run["result"]["merged"] is True
    assert run["result"]["ended_by"] == "outcome"


def test_waiting_finalize_does_not_end_the_cycle_or_set_the_run_result(loop: Any, env: Any, kit: Any) -> None:
    run_dir = Path(env.start()["run_dir"])
    head = env.gh.head()
    begun = reuse_or_run(loop, env)
    env.gh.post_record(kit.round_record(1, head, "no_fix_needed", []))
    result = Path(begun["finalize_result_file"])
    result.write_text(
        json.dumps(
            {
                "outcome": "stopped",
                "merged": False,
                "issues": [],
                "round": 1,
                "wait_for": "mergeable",
                "rejection": {"target": {"repository": "Usaturn/Maatlog-POC", "number": kit.number, "revision": head}},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(run_dir, github=env.github, finalize_result=result)

    assert (error.value.code, error.value.stage) == (4, "finalize_pending")
    assert json.loads((run_dir / "cycle-1.json").read_text(encoding="utf-8"))["state"] == "planning"
    assert json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["result"] is None


def test_finalize_with_an_earlier_comment_at_the_same_head_does_not_end_this_cycle(
    loop: Any, env: Any, kit: Any
) -> None:
    first = Path(env.start()["run_dir"])
    head = env.gh.head()
    reuse_or_run(loop, env)
    old_comment = env.gh.post_record(kit.round_record(1, head, "no_fix_needed", []))
    stop_reason = "external: PR の base が一致しない"
    loop.finish(first, abort=stop_reason)

    second = Path(env.start()["run_dir"])
    begun = reuse_or_run(loop, env)
    comment = env.gh.post_record(kit.round_record(2, head, "no_fix_needed", []))
    # 置き場所が正しくても、前のコメントを参照する結果は拒否する。
    result = Path(begun["finalize_result_file"])
    result.write_text(
        json.dumps(
            {
                "outcome": "stopped",
                "merged": False,
                "issues": [],
                "round": 2,
                "blocked_by": "base_conflict",
                "stop_reason": stop_reason,
                "comment": {"comment_id": old_comment},
                "rejection": {"target": {"repository": kit.repository, "number": kit.number, "revision": head}},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(second, github=env.github, finalize_result=result)

    assert (error.value.code, error.value.stage, error.value.cause) == (2, "arguments", "input")
    assert any(
        item["check"] == "comment_id" and item["expected"] == comment and item["actual"] == old_comment
        for item in error.value.errors
    )
    assert json.loads((second / "cycle-1.json").read_text(encoding="utf-8"))["state"] == "planning"
    assert json.loads((second / "run.json").read_text(encoding="utf-8"))["result"] is None


def test_a_stopped_finalize_of_an_earlier_cycle_at_the_same_head_does_not_end_this_cycle(
    loop: Any, env: Any, kit: Any
) -> None:
    first = Path(env.start()["run_dir"])
    head = env.gh.head()
    reuse_or_run(loop, env)
    env.gh.post_record(kit.round_record(1, head, "no_fix_needed", []))
    stop_reason = "external: PR の base が一致しない"
    loop.finish(first, abort=stop_reason)

    second = Path(env.start()["run_dir"])
    begun = reuse_or_run(loop, env)
    env.gh.post_record(kit.round_record(2, head, "no_fix_needed", []))
    # 前のサイクル（round 1）の投稿前の停止。comment は無く、PR・HEAD は同じ。
    result = Path(begun["finalize_result_file"])
    result.write_text(
        json.dumps(
            {
                "outcome": "stopped",
                "merged": False,
                "issues": [],
                "round": 1,
                "blocked_by": "base_conflict",
                "stop_reason": stop_reason,
                "rejection": {"target": {"repository": kit.repository, "number": kit.number, "revision": head}},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(second, github=env.github, finalize_result=result)

    assert (error.value.code, error.value.stage, error.value.cause) == (2, "arguments", "input")
    assert any(item["check"] == "round" and item["actual"] == 1 for item in error.value.errors)
    assert json.loads((second / "cycle-1.json").read_text(encoding="utf-8"))["state"] == "planning"
    assert json.loads((second / "run.json").read_text(encoding="utf-8"))["result"] is None


def test_finalize_from_an_earlier_run_does_not_end_a_cycle_with_an_unposted_record(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    first = Path(env.start()["run_dir"])
    head = env.gh.head()
    begun = reuse_or_run(loop, env)
    stop_reason = "external: PR の base が一致しない"
    result = Path(begun["finalize_result_file"])
    result.write_text(
        json.dumps(
            {
                "outcome": "stopped",
                "merged": False,
                "issues": [],
                "round": 1,
                "blocked_by": "base_conflict",
                "stop_reason": stop_reason,
                "rejection": {
                    "target": {
                        "kind": "pull_request",
                        "repository": kit.repository,
                        "number": kit.number,
                        "revision": head,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    loop.finish(first, abort=stop_reason)

    second = Path(env.start()["run_dir"])
    current = reuse_or_run(loop, env)
    record_file = tmp_path / "record.json"
    record_file.write_text(json.dumps(kit.round_record(1, head, "no_fix_needed", [])), encoding="utf-8")

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(second, github=env.github, record_file=record_file, finalize_result=result)

    assert (error.value.code, error.value.stage, error.value.cause) == (2, "arguments", "input")
    assert any(
        item["check"] == "finalize_result_file"
        and item["expected"] == current["finalize_result_file"]
        and item["actual"] == str(result)
        for item in error.value.errors
    )
    assert json.loads((second / "cycle-1.json").read_text(encoding="utf-8"))["state"] == "planning"
    assert json.loads((second / "run.json").read_text(encoding="utf-8"))["result"] is None


def test_terminal_finalize_for_another_head_does_not_end_the_cycle(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    old_head = env.gh.head()
    head = env.push("サイクルの対象となる commit")
    run_dir = Path(env.start()["run_dir"])
    begun = reuse_or_run(loop, env)
    record_file = tmp_path / "record.json"
    record_file.write_text(json.dumps(kit.round_record(1, head, "no_fix_needed", [])), encoding="utf-8")
    result = Path(begun["finalize_result_file"])
    result.write_text(
        json.dumps(
            {
                "outcome": "stopped",
                "merged": False,
                "issues": [],
                "round": 1,
                "blocked_by": "base_conflict",
                "stop_reason": "external: PR の base が一致しない",
                "rejection": {"target": {"repository": kit.repository, "number": kit.number, "revision": old_head}},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(run_dir, github=env.github, record_file=record_file)

    assert (error.value.code, error.value.stage) == (2, "arguments")
    assert json.loads((run_dir / "cycle-1.json").read_text(encoding="utf-8"))["state"] == "planning"
    assert json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["result"] is None


def test_finalize_stopped_ends_the_run_as_stopped_and_not_merged(loop: Any, env: Any, kit: Any) -> None:
    env.start()
    head = env.gh.head()
    begun = reuse_or_run(loop, env)
    env.gh.post_record(kit.round_record(1, head, "no_fix_needed", []))
    result = kit.finalize_result(
        Path(begun["finalize_result_file"]),
        "stopped",
        merged=False,
        round_=1,
        stop_reason="external: mergeable が UNKNOWN",
    )

    ended = loop.cycle_end(env.run_dirs[-1], github=env.github, finalize_result=result)

    assert ended["outcome"] == "stopped"
    run = json.loads((env.run_dirs[-1] / "run.json").read_text(encoding="utf-8"))
    assert run["result"] == {
        "outcome": "stopped",
        "ended_by": "outcome",
        "stop_reason": "external: mergeable が UNKNOWN",
        "merged": False,
        "cycles": 1,
    }
    cycle = json.loads((env.run_dirs[-1] / "cycle-1.json").read_text(encoding="utf-8"))
    assert cycle["planning"]["finalize"]["result"]["outcome"] == "stopped"


def test_finish_releases_only_its_own_lock(loop: Any, env: Any) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])
    lock = env.review_dir / "loop/lock.json"
    other = json.loads(lock.read_text(encoding="utf-8"))
    other["run_id"] = "f" * 32
    lock.write_text(json.dumps(other), encoding="utf-8")

    with pytest.raises(loop.LoopError) as error:
        loop.finish(run_dir, abort="external: テスト")

    assert (error.value.code, error.value.stage) == (3, "not_owner")
    assert json.loads(lock.read_text(encoding="utf-8"))["run_id"] == "f" * 32


@pytest.mark.parametrize("saved_hold_action", [None])
def test_status_returns_the_next_command_after_a_restart(
    loop: Any, env: Any, kit: Any, saved_hold_action: str | None
) -> None:
    started = env.start(hold_action="fix")
    run_dir = Path(started["run_dir"])
    # 変更前の run.json（null を含む）を保存済み記録として用意する。新規 start の既定を使わない。
    run_file = run_dir / "run.json"
    saved = json.loads(run_file.read_text(encoding="utf-8"))
    saved["options"]["hold_action"] = saved_hold_action
    run_file.write_text(json.dumps(saved), encoding="utf-8")
    loop.status(run_dir=run_dir)
    assert reuse_or_run(loop, env)["planning"]["hold_action"] == saved_hold_action
    assert json.loads(run_file.read_text(encoding="utf-8"))["options"]["hold_action"] == saved_hold_action

    by_run = loop.status(run_dir=run_dir)
    by_pr = loop.status(argument=f"#{kit.number}", github=env.github, parent_root=env.parent)

    assert by_run["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    assert by_pr["run_id"] == started["run_id"]
    assert by_pr["next"] == by_run["next"]


def test_record_from_an_earlier_run_for_the_same_head_is_not_taken(loop: Any, env: Any, kit: Any) -> None:
    # 前の run が同じ HEAD で stopped を投稿した後、同じ HEAD で新しい run を始めた場合
    # （例: 権限不足で止まった run を同じ HEAD で再実行）
    first = env.start()
    head = env.gh.head()
    reuse_or_run(loop, env)
    env.gh.post_record(
        kit.round_record(1, head, "stopped", [], stop_reason="permission: 追加レビューの認可が無い", seats=[])
    )
    loop.cycle_end(Path(first["run_dir"]), github=env.github)
    loop.finish(Path(first["run_dir"]))

    second = env.start(hold_action="fix")
    run_dir = Path(second["run_dir"])
    assert loop.cycle_begin(run_dir, github=env.github)["review"]["mode"] == "reuse"

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(run_dir, github=env.github)
    assert (error.value.code, error.value.stage) == (4, "record_missing")

    env.gh.post_record(kit.round_record(2, head, "stopped", [], stop_reason="external: 二回目の計画の停止", seats=[]))
    ended = loop.cycle_end(run_dir, github=env.github)
    assert (ended["round"], ended["stop_reason"]) == (2, "external: 二回目の計画の停止")


def test_a_differently_cased_pr_url_shares_the_lock(loop: Any, env: Any) -> None:
    env.start()

    with pytest.raises(loop.LoopError) as error:
        loop.start(
            "https://github.com/Usaturn/Maatlog-POC/pull/900",
            controller_model="m",
            controller_runtime="claude-code",
            github=env.github,
            parent_root=env.parent,
            tool_root=env.parent,
            template=env.template,
        )

    assert (error.value.code, error.value.stage) == (3, "lock_held")


def test_no_fix_needed_finalize_result_that_is_not_merged_does_not_end_the_cycle(
    loop: Any, env: Any, kit: Any
) -> None:
    env.start()
    head = env.gh.head()
    begun = reuse_or_run(loop, env)
    comment = env.gh.post_record(kit.round_record(1, head, "no_fix_needed", []))
    result = kit.finalize_result(
        Path(begun["finalize_result_file"]), "no_fix_needed", merged=False, round_=1, comment_id=comment
    )

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(env.run_dirs[-1], github=env.github, finalize_result=result)

    assert (error.value.code, error.value.stage) == (4, "merge_mismatch")
    cycle = json.loads((env.run_dirs[-1] / "cycle-1.json").read_text(encoding="utf-8"))
    assert cycle["state"] == "planning"
    assert json.loads((env.run_dirs[-1] / "run.json").read_text(encoding="utf-8"))["result"] is None
