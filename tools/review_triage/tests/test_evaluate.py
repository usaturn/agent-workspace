"""評価（#391）のオフライン試験。外部ネットワークと実キー・私有データを使わない。

壊れてもエラーにならない失敗だけを確かめる: 正解・ID を持たないはずの payload にそれらが漏れること。
束の作成 helper は合成のデータだけを書き、state の hash は実装と独立に標準ライブラリで計算する。
"""

import hashlib
import json
from pathlib import Path

# 日本語・複数行・否定を含み、`at` を持つ要素（第 2 段階）と持たない要素（pilot）を混ぜた合成の state。
STATE_ROW_A: dict[str, object] = {
    "case_id": "case-a1b2",
    "split": "calibration",
    "eligible": True,
    "family_id": "family-x9y8",
    "repository": "usaturn/synthetic-app",
    "target_sha": "1234abcd" * 5,
    "state": {
        "claim": "この変更は例外を送出しない。\n条件分岐でも必ず成功する。",
        "diff": "diff --git a/src/app.py b/src/app.py\n--- a/src/app.py\n+++ b/src/app.py\n@@ -10,3 +10,5 @@\n",
        "evidence": [
            {
                "path": "src/app.py",
                "start_line": 10,
                "end_line": 14,
                "text": 'if not enabled:\n    raise ValueError("無効な設定です")',
                "at": "1234abcd" * 5,
            },
            {
                "path": "docs/notes.md",
                "start_line": 1,
                "end_line": 3,
                "text": "この機能は既定では無効。\n有効化には明示的な設定が必要。",
            },
        ],
    },
}

_QUESTION: dict[str, object] = {
    "id": "semantic-consistency",
    "version": "1",
    "instructions": (
        "提示された変更と根拠だけで、主張との意味上の関係を1つ選んでください。"
        "主張の否定・条件・例外を保ち、実行結果や省略箇所を推測しないでください。"
    ),
    "criteria": {
        "supports": "提示された根拠が、主張の否定・例外・条件の範囲まで支持する。",
        "contradicts": "提示根拠に、主張と両立しない条件・反例・挙動が明示されている。",
        "not_addressed": "根拠の欠損がないと確認できるが、提示された根拠はその主張を扱っていない。",
        "insufficient_context": "判断に必要な根拠・対象範囲が不足し、支持/矛盾/無関係のいずれとも確定できない。",
    },
}

_DEFAULT_THRESHOLD: dict[str, object] = {
    "value": None,
    "status": "not_calibrated",
    "reason": "合成の束のため未校正",
    "model": {"requested_selector": "jev-latest", "actual_model": None},
}


def _hjson_sha256(value: object) -> str:
    """Hjson（corpus の hash の定義）を実装と独立に計算する。"""
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def write_dataset(
    root: Path,
    *,
    states: list[dict[str, object]],
    gold: list[dict[str, object]] | None = None,
    arms: list[dict[str, object]] | None = None,
    timing: list[dict[str, object]] | None = None,
    threshold: dict[str, object] | None = None,
    ledger_id: str = "ledger-test",
    task_id: str = "task-test",
) -> Path:
    """合成の評価の束を ``root`` に書く。state の hash は行に無ければ計算して補う。"""
    root.mkdir(parents=True, exist_ok=True)
    meta: dict[str, object] = {
        "schema": "review-triage-eval-dataset/v1",
        "corpus_version": "2.1",
        "run_id": "run-test",
        "task_id": task_id,
        "request_ledger_id": ledger_id,
        "use": "semantic_consistency",
        "inventory_denominator": 75,
        "denominator_basis": "合成の束: 第 2 段階 65 + pilot 10",
        "source_hashes": {"synthetic-states": hashlib.sha256(b"synthetic-source").hexdigest()},
    }
    config: dict[str, object] = {
        "schema": "review-triage-eval-config/v1",
        "requested_model": "jev-latest",
        "question": _QUESTION,
        "threshold": threshold if threshold is not None else _DEFAULT_THRESHOLD,
        "limits": {
            "timeout_s": 60.0,
            "max_state_bytes": 16384,
            "max_question_bytes": 2048,
            "max_payload_bytes": 65536,
        },
    }
    (root / "dataset.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    state_rows: list[dict[str, object]] = []
    for row in states:
        record = dict(row)
        record.setdefault("state_sha256", _hjson_sha256(record["state"]))
        state_rows.append(record)
    _write_jsonl(root / "states.jsonl", state_rows)
    if gold is not None:
        _write_jsonl(root / "gold.jsonl", gold)
    if arms is not None:
        _write_jsonl(root / "arms.jsonl", arms)
    if timing is not None:
        _write_jsonl(root / "timing.jsonl", timing)
    return root


def test_payload_has_only_state_model_questions_and_no_ids(tmp_path: Path) -> None:
    from tools.review_triage.experiments import (
        build_request,
        check_payload,
        load_dataset,
        payload_bytes,
        to_jev_state,
    )

    root = write_dataset(
        tmp_path / "ds",
        states=[STATE_ROW_A],
        gold=[{"case_id": "case-a1b2", "label": "contradicts", "major_counterexample": True}],
    )
    ds = load_dataset(root)
    row = ds.states[0]
    payload = payload_bytes(build_request(row, ds.config))
    body = json.loads(payload)
    assert set(body) == {"state", "model", "questions"}
    assert body["state"] == to_jev_state(row.state)
    for value in (row.case_id, row.family_id, row.repository, row.target_sha):
        assert value.encode() not in payload
    assert check_payload(payload, row, ds.config) == []
