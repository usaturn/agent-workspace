"""サイクル上限の元の指定（cycle_limit）の保存・引き継ぎと、起動全体の上限の判定を確かめる。

計画担当（review-fix-planning）の代わりに、テストが確認済みの一覧・採否・記録の投稿・push を行う。
レビュアーの起動は test_loop_review で確かめるので、ここでは成果を置いて再利用（reuse）で計画へ進める。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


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


def test_explicit_limit_is_not_exceeded_and_is_kept_apart_from_the_default(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    # 明示の 3。2 サイクル消費して閉じ、--launch-from で作り直す。
    first = Path(env.start(max_cycles=3, issue_number=1285)["run_dir"])
    previous_ref: str | None = None
    for n in (1, 2):
        head = begin_cycle(loop, env)
        ref = f"alpha#M-{n}@{head[:12]}"
        decisions = [kit.decision(ref, "fix", "new", reason="M: テスト")]
        if previous_ref is not None:
            # 判断の記録の照合は、前の巡で fix のままの判断をすべて列挙することを求める
            decisions.insert(0, kit.decision(previous_ref, "resolved", "changed", previous_state="fix"))
        tally(loop, first, tmp_path, decisions)
        pushed = env.push(f"{n} サイクル目の修正")
        env.gh.post_record(kit.round_record(n, head, "fixes_pushed", decisions, commit=pushed))
        loop.cycle_end(first, github=env.github, pushed_sha=pushed)
        previous_ref = ref
    loop.finish(first, abort="external: テストの作り直し")
    second = Path(env.start(max_cycles=3, issue_number=1285, launch_from=first)["run_dir"])
    head = begin_cycle(loop, env)
    assert previous_ref is not None
    decisions = [
        kit.decision(previous_ref, "resolved", "changed", previous_state="fix"),
        kit.decision(f"alpha#M-3@{head[:12]}", "fix", "new", reason="M: テスト"),
    ]
    tally(loop, second, tmp_path, decisions)
    pushed = env.push("通算 3 サイクル目の修正")
    # 巡の番号は PR 全体で連なる（作り直した run の中でも前の run の続き）
    env.gh.post_record(kit.round_record(3, head, "fixes_pushed", decisions, commit=pushed))
    loop.cycle_end(second, github=env.github, pushed_sha=pushed)
    # 通算 3 回目で上限に達して終わる（作り直した run の中では 1 回目でも）
    saved = json.loads((second / "run.json").read_text(encoding="utf-8"))
    assert saved["result"]["ended_by"] == "cycle_limit"
    assert saved["cycle_limit"]["source"] == "explicit"
    loop.finish(second)
    # 省略した起動（既定の 3）は、明示の 3 と区別して保存される
    third = Path(env.start(issue_number=1285)["run_dir"])
    limit = json.loads((third / "run.json").read_text(encoding="utf-8"))["cycle_limit"]
    assert (limit["source"], limit["requested"]) == ("default", 3)
