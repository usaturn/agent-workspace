"""cycle-end は、仮の版のままの planning.json を固定しない（Issue #1002）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest


def test_cycle_end_does_not_freeze_a_provisional_planning_document(loop: Any, env: Any, kit: Any) -> None:
    run_dir = Path(env.start()["run_dir"])
    head = env.gh.head()
    env.place_review(head)
    loop.cycle_begin(run_dir, github=env.github)
    new_head = env.push("review fixes")
    ref = f"alpha#H-1@{head[:12]}"
    comment_id = env.gh.post_record(
        kit.round_record(1, head, "fixes_pushed", [kit.decision(ref, "fix", "new")], commit=new_head)
    )
    actor: dict[str, Any] = {
        "model": "planner-model",
        "runtime": "claude-code",
        "provenance": {
            "agent_id": "self",
            "role": "decide",
            **dict.fromkeys(("provider", "effort", "session_id", "cli_version", "run_id", "request_id"), "unknown"),
            "skills": [],
        },
    }
    # 自己レビュー前に司令塔が作る仮の版: outcome は仮の stopped、comment_id は null、decide の活動が無い
    planning: dict[str, Any] = {
        "schema": "review-findings/v2",
        "kind": "planning",
        "pr": {"repository": kit.repository, "number": kit.number},
        "reviewed_head": head,
        "planner": actor,
        "verified_file": f"verified/{head[:12]}.json",
        "stages": {"decide_seconds": None, "fix_seconds": None, "fix_check_seconds": []},
        "fix_checks": [],
        "outcome": "stopped",
        "comment_id": None,
        "activities": [],
        "rework": [],
    }
    planning_file = env.review_dir / "verified" / f"{head[:12]}.planning.json"
    planning_file.parent.mkdir(parents=True, exist_ok=True)
    planning_file.write_text(json.dumps(planning), encoding="utf-8")
    before = (run_dir / "run.json").read_bytes()

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_end(run_dir, github=env.github, pushed_sha=new_head)

    assert (error.value.code, error.value.stage) == (4, "planning_incomplete")
    assert (run_dir / "run.json").read_bytes() == before
    assert json.loads((run_dir / "cycle-1.json").read_text(encoding="utf-8"))["state"] == "planning"

    # 司令塔が完成させて同じ cycle-end をやり直すと、完成した版が固定される（時間は未計測のまま）
    planning.update(
        outcome="fixes_pushed",
        comment_id=comment_id,
        activities=[{"stage": "decide", "actor": actor, "seconds": None, "waiting_seconds": None}],
    )
    planning_file.write_text(json.dumps(planning), encoding="utf-8")
    loop.cycle_end(run_dir, github=env.github, pushed_sha=new_head)

    saved = json.loads((run_dir / "cycle-1.json").read_text(encoding="utf-8"))["planning"]
    assert saved["planning_sha256"] == hashlib.sha256(planning_file.read_bytes()).hexdigest()
