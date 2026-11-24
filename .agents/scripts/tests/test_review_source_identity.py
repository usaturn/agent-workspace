"""Issue #1344: 保存済み成果の照合が、司令塔自身の自己レビューを外部担当の成果と区別する。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "review_source_identity.py"
SPEC = importlib.util.spec_from_file_location("review_source_identity", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
source_identity = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(source_identity)

REPOSITORY = "example/syncer"
PR_NUMBER = 7
HEAD = "1344" + "a" * 36
SKILL = {"path": ".agents/skills/pr-review/SKILL.md", "sha256": "1" * 64}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def provenance(*, agent_id: str, role: str, session_id: str, run_id: str, request_id: str) -> dict[str, Any]:
    return {
        "agent_id": agent_id,
        "role": role,
        "provider": "unknown",
        "effort": "unknown",
        "session_id": session_id,
        "cli_version": "unknown",
        "run_id": run_id,
        "request_id": request_id,
        "skills": [SKILL],
    }


def save_pair(review_dir: Path, reviewer: dict[str, Any], *, agent_id: str) -> tuple[Path, Path]:
    """complete が保存する形のレビューファイル（末尾に実行情報の節）と候補一覧を置く。"""
    stem = source_identity.target.review_artifact_stem(reviewer["model"], agent_id=agent_id, review_commit=HEAD)
    review = review_dir / f"{stem}.md"
    saved = {**reviewer, "review_file": review.name}
    execution = {
        "reviewer": saved,
        "timing": {"started_at": "2026-11-24T00:00:00Z"},
        "pr_head": HEAD,
        "reviewed_head": HEAD,
        "review_kind": "commit",
    }
    review.write_text(
        f"# PR #{PR_NUMBER} レビュー\n\n"
        f"- レビュアー: {reviewer['model']}（ランタイム: {reviewer['runtime']}）\n\n"
        "## Review history\n\n| 日時 | HEAD | 種別 |\n| --- | --- | --- |\n"
        f"| 2026-11-24 | `{HEAD[:12]}` | Initial |\n"
        "\n## Review timing\n\n<!-- pr-review:execution -->\n"
        f"```json\n{json.dumps(execution, ensure_ascii=False, indent=2)}\n```\n",
        encoding="utf-8",
    )
    candidates: dict[str, Any] = {
        "schema": "review-findings/v2",
        "kind": "candidates",
        "source": "reviewer",
        "pr": {"repository": REPOSITORY, "number": PR_NUMBER},
        "reviewed_head": HEAD,
        "base": "8" * 40,
        "reviewer": saved,
        "skill": SKILL,
        "timing": {
            "started_at": "2026-11-24T00:00:00Z",
            "finished_at": "2026-11-24T00:05:00Z",
            "seconds": 300,
            "waiting_seconds": None,
        },
        "coverage": {"read": ["PR の差分全体"], "checks": [], "declined": []},
        "findings": [],
        "unverified_candidates": [],
    }
    findings = review_dir / "findings" / f"{stem}-{HEAD[:12]}.json"
    findings.parent.mkdir(parents=True, exist_ok=True)
    findings.write_text(json.dumps(candidates, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return review, findings


def save_record(
    review_dir: Path, name: str, reviewer: dict[str, Any], pair: tuple[Path, Path], *, runner: object = None
) -> Path:
    """complete が success に確定した実行記録（runner 欄は attach-runner が書いたときだけ値を持つ）。"""
    review, findings = pair
    record: dict[str, Any] = {
        "schema": "review-findings/v2",
        "kind": "review_run",
        "pr": {"repository": REPOSITORY, "number": PR_NUMBER},
        "review_kind": "commit",
        "mode": "Initial",
        "pr_head": HEAD,
        "reviewed_head": HEAD,
        "base": "8" * 40,
        "reviewer": reviewer,
        "inputs": {
            "request": None,
            "previous_review": None,
            "records": {"sha256": "4" * 64, "decisions": {}},
            "diff": {"files": 1, "added": 1, "deleted": 0, "binary": 0},
        },
        "status": "success",
        "failed_at": None,
        "reason": None,
        "outputs": {
            "review_file": review.name,
            "review_sha256": sha256(review),
            "findings_file": f"findings/{findings.name}",
            "findings_sha256": sha256(findings),
            "active_findings": 0,
            "by_severity": {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0},
            "unverified": 0,
        },
        "timing": {
            "started_at": "2026-11-24T00:00:00Z",
            "finished_at": "2026-11-24T00:05:00Z",
            "prepare_seconds": 1.0,
            "review_seconds": 290.0,
            "save_seconds": 0.5,
            "cleanup_seconds": 0.5,
            "total_seconds": 292.0,
        },
        "runner": runner,
    }
    path = review_dir / "runs" / f"20261124T000000Z-{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def test_saved_sources_tell_controller_self_reviews_from_external_agents(tmp_path: Path) -> None:
    # 司令塔自身の自己レビュー（agent_id == "self"）は runner の試行を持たない。外部担当の agy の成果が runner の
    # 観測なしで同じ扱いを受けたり、self を名乗るだけの成果が実行記録なしで計画へ渡ったりしてはならない。
    review_dir = tmp_path / "reviews" / "example" / "syncer" / "#7-feature"
    review_dir.mkdir(parents=True)
    runtimes = {"gamma": "agy"}

    def check() -> None:
        source_identity.validate_saved_sources(
            review_dir, repository=REPOSITORY, pr_number=PR_NUMBER, runtimes=runtimes
        )

    controller = {
        "model": "agy-unobserved",
        "runtime": "agy",
        "provenance": provenance(
            agent_id="self", role="self-review", session_id="unknown", run_id="batch-1344", request_id="req-self"
        ),
    }
    controller_pair = save_pair(review_dir, controller, agent_id="self")
    save_record(review_dir, "agy-unobserved-self0001", controller, controller_pair)
    before = {path: path.read_bytes() for path in review_dir.rglob("*") if path.is_file()}
    check()  # (b) 実行記録と一致する司令塔自身の agy の成果は通る
    assert {path: path.read_bytes() for path in review_dir.rglob("*") if path.is_file()} == before

    # (a) 設定上の agy 担当の成果は、runner の観測が無ければ止まる
    external = {
        "model": "gamma-model",
        "runtime": "agy",
        "provenance": provenance(
            agent_id="gamma", role="inspect", session_id="gamma-session", run_id="batch-1344", request_id="req-gamma"
        ),
    }
    external_pair = save_pair(review_dir, external, agent_id="gamma")
    external_record = save_record(review_dir, "gamma-model-gamma001", external, external_pair)
    with pytest.raises(ValueError):
        check()
    for path in (*external_pair, external_record):
        path.unlink()
    check()

    # (c) self を名乗る成果は、agy 以外の runtime でも、runner 欄のある記録しか無ければ止まる
    claimed = {
        "model": "claude-opus-5-5",
        "runtime": "claude-code",
        "provenance": provenance(
            agent_id="self", role="self-review", session_id="unknown", run_id="batch-1344", request_id="req-claim"
        ),
    }
    claimed_pair = save_pair(review_dir, claimed, agent_id="self")
    runner = {
        "identity": {
            "model": "claude-opus-5-5",
            "provider": "unknown",
            "effort": "unknown",
            "session_id": "runner-session",
            "cli_version": "unknown",
        },
        "attempt": {"state": "success", "exit_code": 0, "elapsed_seconds": 300.0, "stop_confirmed": True},
    }
    claimed_record = save_record(review_dir, "claude-opus-5-5-claim001", claimed, claimed_pair, runner=runner)
    with pytest.raises(ValueError):
        check()
    # 候補一覧が無く本文だけが残っても、同じ条件で止まる
    claimed_pair[1].unlink()
    with pytest.raises(ValueError):
        check()
    # 実行記録が無くても止まる
    claimed_record.unlink()
    with pytest.raises(ValueError):
        check()
