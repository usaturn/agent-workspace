"""起動ごとの有効なレビューの通算と必須の Fix（H・D1）の連続を、偽の gh と bare remote で確かめる。

計画担当（review-fix-planning）の代わりに、テストが確認済みの一覧・採否・記録の投稿・push を行う。
レビュアーの起動は test_loop_review で確かめるので、ここでは成果を置いて再利用（reuse）で計画へ進める。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest


def write_verified(env: Any, head: str, model: str = "alpha") -> None:
    """確認済みの一覧の最小の形（tally が読む kind・mode・reviewed_head・inputs だけ）。"""
    verified = env.review_dir / "verified"
    verified.mkdir(parents=True, exist_ok=True)
    document = {
        "kind": "verified",
        "mode": "cycle",
        "reviewed_head": head,
        "inputs": [{"review_file": f"{model}.md", "findings_file": f"findings/{model}-{head[:12]}.json"}],
    }
    (verified / f"{head[:12]}.json").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def begin_cycle(loop: Any, env: Any) -> str:
    """成果を置いて cycle_begin（reuse）し、確認済みの一覧を書く。HEAD を返す。"""
    head = env.gh.head()
    env.place_review(head)
    begun = loop.cycle_begin(env.run_dirs[-1], github=env.github)
    assert begun["review"]["mode"] == "reuse"
    write_verified(env, head)
    return head


def tally(loop: Any, run_dir: Path, tmp_path: Path, decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """採否の判断を tmp_path に書いて tally を呼ぶ。"""
    decisions_file = tmp_path / "tally-decisions.json"
    decisions_file.write_text(json.dumps({"decisions": decisions}, ensure_ascii=False), encoding="utf-8")
    result: dict[str, Any] = loop.tally(run_dir, decisions_file=decisions_file)
    return result


def test_required_streak_resets_on_a_review_with_only_named_or_hold_fixes(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    run_dir = Path(env.start(max_cycles=4)["run_dir"])

    # サイクル 1: 外部のレビューの H。必須の Fix が 1 回続き、初回調査は起動しない。
    head1 = begin_cycle(loop, env)
    ref1 = f"alpha#H-1@{head1[:12]}"
    decisions1 = [kit.decision(ref1, "fix", "new")]
    counted = tally(loop, run_dir, tmp_path, decisions1)
    assert counted["investigation"]["action"] == "none"
    assert counted["launch"]["required_streak"] == 1
    pushed1 = env.push("1 サイクル目の修正")
    env.gh.post_record(kit.round_record(1, head1, "fixes_pushed", decisions1, commit=pushed1))
    loop.cycle_end(run_dir, github=env.github, pushed_sha=pushed1)

    # サイクル 2: 前の H を解消し、新しい H。連続は 2。
    head2 = begin_cycle(loop, env)
    ref2 = f"alpha#H-1@{head2[:12]}"
    decisions2 = [
        kit.decision(ref1, "resolved", "changed", previous_state="fix"),
        kit.decision(ref2, "fix", "new"),
    ]
    counted = tally(loop, run_dir, tmp_path, decisions2)
    assert counted["investigation"]["action"] == "none"
    assert counted["launch"]["required_streak"] == 2
    pushed2 = env.push("2 サイクル目の修正")
    env.gh.post_record(kit.round_record(2, head2, "fixes_pushed", decisions2, commit=pushed2))
    loop.cycle_end(run_dir, github=env.github, pushed_sha=pushed2)

    # サイクル 3: 前の H を解消し、N と Hold の Fix だけ。連続は 0 に戻る。
    head3 = begin_cycle(loop, env)
    n3 = f"alpha#N-1@{head3[:12]}"
    hold3 = f"alpha#Hold-1@{head3[:12]}"
    decisions3 = [
        kit.decision(ref2, "resolved", "changed", previous_state="fix"),
        kit.decision(n3, "fix", "new", reason="N: 利用者が名指しした"),
        kit.decision(hold3, "fix", "new", reason="Hold: 利用者が fix を選んだ"),
    ]
    counted = tally(loop, run_dir, tmp_path, decisions3)
    assert counted["launch"]["required_streak"] == 0
    assert counted["investigation"]["action"] == "none"
    pushed3 = env.push("3 サイクル目の修正")
    # 7. の自己レビュー・修正確認が足した Fix（fix-check の出典）。数えないので launch_skipped にならない。
    fixcheck3 = f"fix-check#V-1@{pushed3[:12]}"
    record3 = decisions3 + [kit.decision(fixcheck3, "fix", "new", reason="H: 修正の確認で見つかった")]
    env.gh.post_record(kit.round_record(3, head3, "fixes_pushed", record3, commit=pushed3))
    ended3 = loop.cycle_end(run_dir, github=env.github, pushed_sha=pushed3)
    assert ended3["outcome"] == "fixes_pushed"

    # サイクル 4: 新しい H。連続は 1 から数え直す。
    head4 = begin_cycle(loop, env)
    ref4 = f"alpha#H-1@{head4[:12]}"
    decisions4 = [
        kit.decision(n3, "resolved", "changed", previous_state="fix"),
        kit.decision(hold3, "resolved", "changed", previous_state="fix"),
        kit.decision(fixcheck3, "resolved", "changed", previous_state="fix"),
        kit.decision(ref4, "fix", "new"),
    ]
    counted = tally(loop, run_dir, tmp_path, decisions4)
    assert counted["launch"]["required_streak"] == 1
    assert counted["investigation"]["action"] == "none"
    pushed4 = env.push("4 サイクル目の修正")
    env.gh.post_record(kit.round_record(4, head4, "fixes_pushed", decisions4, commit=pushed4))
    loop.cycle_end(run_dir, github=env.github, pushed_sha=pushed4)

    saved = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["launch"]
    assert saved["valid_reviews"] == 4
    assert saved["required_streak"] == 1
    assert saved["investigations"] == []


@pytest.mark.parametrize("entrance", ["continue_from", "launch_from"])
def test_rebuilt_runs_do_not_recount_reviews_or_relaunch_the_investigation(
    loop: Any, env: Any, kit: Any, tmp_path: Path, entrance: str
) -> None:
    issue = {"issue_number": 1284} if entrance == "launch_from" else {}
    first_out = env.start(max_cycles=4, **issue)
    first = Path(first_out["run_dir"])

    # サイクル 1: 外部のレビューの H。tally → push → 記録 → cycle-end。
    head1 = begin_cycle(loop, env)
    ref1 = f"alpha#H-1@{head1[:12]}"
    decisions1 = [kit.decision(ref1, "fix", "new")]
    tally(loop, first, tmp_path, decisions1)
    pushed1 = env.push("1 サイクル目の修正")
    env.gh.post_record(kit.round_record(1, head1, "fixes_pushed", decisions1, commit=pushed1))
    loop.cycle_end(first, github=env.github, pushed_sha=pushed1)

    # サイクル 2: 前の H を解消し、新しい H。連続は 2。
    head2 = begin_cycle(loop, env)
    ref2 = f"alpha#H-1@{head2[:12]}"
    decisions2 = [
        kit.decision(ref1, "resolved", "changed", previous_state="fix"),
        kit.decision(ref2, "fix", "new"),
    ]
    tally(loop, first, tmp_path, decisions2)
    pushed2 = env.push("2 サイクル目の修正")
    env.gh.post_record(kit.round_record(2, head2, "fixes_pushed", decisions2, commit=pushed2))
    loop.cycle_end(first, github=env.github, pushed_sha=pushed2)

    # サイクル 3: 連続が 3 に達し、初回調査の pending が作られる。
    head3 = begin_cycle(loop, env)
    ref3 = f"alpha#H-1@{head3[:12]}"
    decisions3 = [
        kit.decision(ref2, "resolved", "changed", previous_state="fix"),
        kit.decision(ref3, "fix", "new"),
    ]
    counted = tally(loop, first, tmp_path, decisions3)
    assert counted["investigation"]["action"] == "start"
    assert counted["launch"]["valid_reviews"] == 3
    assert len(counted["launch"]["investigations"]) == 1
    request_dir = Path(counted["investigation"]["request_dir"])

    # 同じ decisions で tally をやり直しても、回を増やさず同じ依頼のまま。
    again = tally(loop, first, tmp_path, decisions3)
    assert again["launch"]["valid_reviews"] == 3
    assert len(again["launch"]["investigations"]) == 1
    assert again["investigation"]["action"] == "start"
    assert again["investigation"]["request_dir"] == str(request_dir)

    # 起動を予約し、起動の痕跡を確かめる前に中断する。
    request_dir.mkdir(parents=True)
    (request_dir / "request.md").write_text("初回調査の依頼\n", encoding="utf-8")
    (request_dir / "inputs.json").write_text(
        json.dumps({"target": {"head_sha": head3}}, ensure_ascii=False), encoding="utf-8"
    )
    marked = loop.investigation(first, mark="launching", evidence="controller session test-session")
    assert marked["investigation"]["state"] == "launching"
    loop.finish(first, abort="external: テストの中断")

    if entrance == "continue_from":
        second_out = env.start(max_cycles=4, continue_from=first, failure_signature="loop:review:interrupted")
    else:
        second_out = env.start(max_cycles=4, issue_number=1284, launch_from=first)
    second = Path(second_out["run_dir"])
    assert second_out["launch"]["id"] == first_out["launch"]["id"]
    assert second_out["launch"]["valid_reviews"] == 3

    # 同じ HEAD の同じ成果を再利用し、同じ decisions で tally → 回を増やさず、調査を起動し直さない。
    assert begin_cycle(loop, env) == head3
    recounted = tally(loop, second, tmp_path, decisions3)
    assert recounted["launch"]["valid_reviews"] == 3
    assert recounted["launch"]["required_streak"] == 3
    assert len(recounted["launch"]["investigations"]) == 1
    assert recounted["investigation"]["action"] == "reconcile_launch"

    # 起動の痕跡があるので launched と記録する。以降の tally は停止と結果の確認を返す。
    launched = loop.investigation(
        second, mark="launched", evidence="agent-test の transcript の最初の行が request.md と一致"
    )
    assert launched["investigation"]["state"] == "running"
    confirmed = tally(loop, second, tmp_path, decisions3)
    assert confirmed["investigation"]["action"] == "confirm"
    assert len(confirmed["launch"]["investigations"]) == 1
