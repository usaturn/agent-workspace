"""評価（#391）のオフライン試験。外部ネットワークと実キー・私有データを使わない。

壊れてもエラーにならない失敗だけを確かめる: 正解・ID を持たないはずの payload への漏れ、
出典・凍結と一致しない state の送信、起動・再開をまたいだタスク全体の request 上限の超過。
束の作成 helper は合成のデータだけを書き、state の hash は実装と独立に標準ライブラリで計算する。
"""

import hashlib
import json
from pathlib import Path
from typing import cast

import pytest

from tools.review_triage.models import API_ENDPOINT, HttpRequest, HttpResponse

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

# pilot（v2）の形: diff は {path, text} の配列で、evidence の要素は `at` を持たない。
STATE_ROW_B: dict[str, object] = {
    "case_id": "case-p7q8",
    "split": "calibration",
    "eligible": True,
    "family_id": "family-v2w3",
    "repository": "usaturn/synthetic-app",
    "target_sha": "5678efab" * 5,
    "state": {
        "claim": "このハンドラは入力が空でも例外を送出しない。",
        "diff": [
            {
                "path": "src/handler.py",
                "text": (
                    "@@ -4,3 +4,6 @@\n"
                    " def handle(items):\n"
                    "+    if not items:\n"
                    '+        raise ValueError("空の入力は受け付けません")\n'
                    "     return run(items)\n"
                ),
            },
            {
                "path": "docs/handler.md",
                "text": "空の入力は既定では拒否する。\n例外を送出しないのは有効化時のみ。",
            },
        ],
        "evidence": [
            {
                "path": "src/handler.py",
                "start_line": 4,
                "end_line": 9,
                "text": (
                    "def handle(items):\n"
                    "    if not items:\n"
                    '        raise ValueError("空の入力は受け付けません")\n'
                    "    return run(items)"
                ),
            },
            {
                "path": "docs/handler.md",
                "start_line": 1,
                "end_line": 2,
                "text": "空の入力は既定では拒否する。\n例外を送出しないのは有効化時のみ。",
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
        states=[STATE_ROW_A, STATE_ROW_B],
        gold=[
            {"case_id": "case-a1b2", "label": "contradicts", "major_counterexample": True},
            {"case_id": "case-p7q8", "label": "contradicts", "major_counterexample": False},
        ],
    )
    ds = load_dataset(root)
    # 第 2 段階の文字列 diff と pilot の配列 diff の両方を同じ照合に通す
    for row in ds.states:
        payload = payload_bytes(build_request(row, ds.config))
        body = json.loads(payload)
        assert set(body) == {"state", "model", "questions"}
        assert body["state"] == to_jev_state(row.state)
        for value in (row.case_id, row.family_id, row.repository, row.target_sha):
            assert value.encode() not in payload
        check = check_payload(payload, row, ds.config)
        assert check.problems == []
        assert not check.id_in_payload


# --- collect 用の fake と helper -------------------------------------------------


class FakeTransport:
    """送られた HttpRequest を記録し、合成の Jev の応答を返す（通信しない）。"""

    def __init__(self) -> None:
        self.sent: list[HttpRequest] = []

    def send(self, request: HttpRequest) -> HttpResponse:
        self.sent.append(request)
        body: dict[str, object] = {
            "model": "jev-test-1",
            "answers": {
                "semantic_relation": {
                    "type": "choice",
                    "choice": "supports",
                    "confidence": 0.97,
                    "probabilities": {
                        "supports": 0.97,
                        "contradicts": 0.01,
                        "not_addressed": 0.01,
                        "insufficient_context": 0.01,
                    },
                }
            },
            "usage": {"input_tokens": 10, "output_tokens": 2},
        }
        return HttpResponse(
            status=200, headers={}, body=json.dumps(body, ensure_ascii=False).encode("utf-8"), final_url=API_ENDPOINT
        )


def read_responses(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def write_source(root: Path, rows: list[dict[str, object]]) -> tuple[Path, str]:
    """合成の #832 の出典（states.jsonl と sha256sum 形式の manifest）を書き、(manifest, Hfile) を返す。"""
    root.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, object]] = []
    for row in rows:
        record = dict(row)
        record.setdefault("state_sha256", _hjson_sha256(record["state"]))
        records.append(record)
    states = root / "states.jsonl"
    _write_jsonl(states, records)
    digest = hashlib.sha256(states.read_bytes()).hexdigest()
    manifest = root / "MANIFEST.sha256"
    manifest.write_text(f"{digest}  states.jsonl\n", encoding="utf-8")
    return manifest, hashlib.sha256(manifest.read_bytes()).hexdigest()


def write_approved(path: Path, entries: list[dict[str, object]]) -> Path:
    data: dict[str, object] = {
        "schema": "review-triage-eval-approved/v1",
        "scanner": "synthetic-scanner",
        "entries": entries,
    }
    path.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def approved_entries(root: Path) -> list[dict[str, object]]:
    """束と自己整合する承認の一覧の項目（payload の hash は束から計算する）。"""
    from tools.review_triage import experiments

    ds = experiments.load_dataset(root)
    entries: list[dict[str, object]] = []
    for row in ds.states:
        payload = experiments.payload_bytes(experiments.build_request(row, ds.config))
        entries.append(
            {
                "case_id": row.case_id,
                "split": row.split,
                "corpus_state_sha256": row.state_sha256,
                "payload_sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    return entries


def init_ledger(path: Path) -> str:
    """CLI で台帳を 1 回作り、その ledger_id を返す。"""
    from tools.review_triage import evaluate

    assert evaluate.main(["init-ledger", "--path", str(path), "--task-id", "task-test"], environ={}) == 0
    header = json.loads(path.read_text(encoding="utf-8").split("\n")[0])
    ledger_id: str = header["ledger_id"]
    return ledger_id


def test_collect_skips_state_not_in_source(tmp_path: Path) -> None:
    from tools.review_triage import evaluate

    # 出典は元の state のまま。束は 1 文字変え、hash と承認の一覧は束に合わせて作り直す（束と一覧は自己整合）
    manifest, manifest_sha = write_source(tmp_path / "source", [STATE_ROW_A])
    state = dict(cast("dict[str, object]", STATE_ROW_A["state"]))
    state["claim"] = str(state["claim"]) + "！"
    changed = dict(STATE_ROW_A, state=state)

    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=[changed], ledger_id=ledger_id)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))

    fake = FakeTransport()
    responses = tmp_path / "responses.jsonl"
    code = evaluate.main(
        [
            "collect",
            "--dataset",
            str(root),
            "--split",
            "calibration",
            "--approved",
            str(approved),
            "--source-manifest",
            f"{manifest}={manifest_sha}",
            "--source-file",
            "states.jsonl",
            "--request-ledger",
            str(ledger),
            "--responses",
            str(responses),
        ],
        transport=fake,
        environ={"TYPESAFE_API_KEY": "k"},
    )
    assert code == 0
    assert fake.sent == []  # 出典と一致しないケースは送らない
    rec = read_responses(responses)[0]
    assert rec["status"] == "not_sent"
    assert rec["not_sent_reason"] == "not_in_source"


def test_collect_uses_only_selected_source_rows(tmp_path: Path) -> None:
    from tools.review_triage import evaluate

    # manifest に 2 版の states の行を置く: 旧版は case-a1b2 の state が違い、case-p7q8 は旧版にだけある。
    # 束は新版と一致する。--source-file で選んだ行だけが照合する出典になる
    old_state = dict(cast("dict[str, object]", STATE_ROW_A["state"]))
    old_state["claim"] = str(old_state["claim"]) + "（旧版）"
    source = tmp_path / "source"
    write_source(source / "old", [dict(STATE_ROW_A, state=old_state), STATE_ROW_B])
    write_source(source / "new", [STATE_ROW_A])
    old_digest = hashlib.sha256((source / "old" / "states.jsonl").read_bytes()).hexdigest()
    new_digest = hashlib.sha256((source / "new" / "states.jsonl").read_bytes()).hexdigest()
    manifest = source / "MANIFEST.sha256"
    manifest.write_text(f"{old_digest}  old/states.jsonl\n{new_digest}  new/states.jsonl\n", encoding="utf-8")
    manifest_sha = hashlib.sha256(manifest.read_bytes()).hexdigest()

    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=[STATE_ROW_A, STATE_ROW_B], ledger_id=ledger_id)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))

    fake = FakeTransport()
    responses = tmp_path / "responses.jsonl"
    code = evaluate.main(
        [
            "collect",
            "--dataset",
            str(root),
            "--split",
            "calibration",
            "--approved",
            str(approved),
            "--source-manifest",
            f"{manifest}={manifest_sha}",
            "--source-file",
            "new/states.jsonl",
            "--request-ledger",
            str(ledger),
            "--responses",
            str(responses),
        ],
        transport=fake,
        environ={"TYPESAFE_API_KEY": "k"},
    )
    assert code == 0
    assert len(fake.sent) == 1  # 選んだ行の state と一致するケースだけが送られる
    records = {record["case_id"]: record for record in read_responses(responses)}
    assert records["case-a1b2"]["status"] == "sent"
    assert records["case-p7q8"]["status"] == "not_sent"
    assert records["case-p7q8"]["not_sent_reason"] == "not_in_source"


def test_held_out_collect_sends_nothing_when_freeze_mismatches(tmp_path: Path) -> None:
    from tools.review_triage import evaluate, experiments

    rows = [dict(STATE_ROW_A, split="held_out"), dict(STATE_ROW_A, case_id="case-b3c4", split="held_out")]
    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=rows, ledger_id=ledger_id)
    ds = experiments.load_dataset(root)
    manifest, manifest_sha = write_source(tmp_path / "source", rows)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))

    # 凍結の eligible_case_ids から 1 件を外す（ほかの項目は束と一致させ、不一致の原因を凍結の集合だけにする）
    eligible = sorted((row for row in ds.states if row.eligible), key=lambda row: row.case_id)
    freeze: dict[str, object] = {
        "schema": "review-triage-eval-freeze/v1",
        "task_id": ds.meta.task_id,
        "run_id": ds.meta.run_id,
        "config_sha256": experiments.hfile_sha256(root / "config.json"),
        "dataset_sha256": experiments.hfile_sha256(root / "dataset.json"),
        "states_collection_sha256": experiments.hjson_sha256(
            [{"case_id": row.case_id, "state": row.state} for row in eligible]
        ),
        "eligible_case_ids": [row.case_id for row in eligible][:-1],
        "split_assignments": {row.case_id: row.split for row in ds.states},
        "inventory_denominator": ds.meta.inventory_denominator,
        "question_sha256": experiments.question_sha256(ds.config),
        "label_rubric_sha256": experiments.hjson_sha256({"synthetic": "label-rubric"}),
        "baseline_procedure_sha256": experiments.hjson_sha256({"synthetic": "baseline-procedure"}),
        "threshold": ds.config.threshold.model_dump(mode="json"),
        "calibration_summary_sha256": experiments.hjson_sha256({"synthetic": "calibration-summary"}),
        "created_at": "2026-11-25T00:00:00+00:00",
    }
    freeze_path = tmp_path / "freeze.json"
    freeze_path.write_text(json.dumps(freeze, ensure_ascii=False) + "\n", encoding="utf-8")
    freeze_sha = hashlib.sha256(freeze_path.read_bytes()).hexdigest()

    fake = FakeTransport()
    responses = tmp_path / "responses.jsonl"
    code = evaluate.main(
        [
            "collect",
            "--dataset",
            str(root),
            "--split",
            "held_out",
            "--approved",
            str(approved),
            "--source-manifest",
            f"{manifest}={manifest_sha}",
            "--source-file",
            "states.jsonl",
            "--request-ledger",
            str(ledger),
            "--responses",
            str(responses),
            "--freeze",
            str(freeze_path),
            "--freeze-sha256",
            freeze_sha,
        ],
        transport=fake,
        environ={"TYPESAFE_API_KEY": "k"},
    )
    assert code == 1
    assert fake.sent == []
    records = read_responses(responses)
    assert len(records) == len(rows)
    assert all(record["not_sent_reason"] == "not_frozen" for record in records)


def test_task_cap_counts_unsettled_reservations_across_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.review_triage import evaluate, experiments

    monkeypatch.setattr(experiments, "TASK_REQUEST_CAP", 2)
    # 送信される 1 件を pilot の形（配列 diff）にして、送信の経路もその形を通るようにする
    rows = [STATE_ROW_B, dict(STATE_ROW_A, case_id="case-b3c4")]
    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    # 前の run で中断され settle の無い予約も上限に数える
    reservation: dict[str, object] = {
        "kind": "reserve",
        "request_key": "0" * 32,
        "attempt": 1,
        "payload_sha256": hashlib.sha256(b"interrupted-request").hexdigest(),
        "reserved_at": "2026-11-25T00:00:00+00:00",
    }
    with ledger.open("a", encoding="utf-8") as file:
        file.write(json.dumps(reservation, ensure_ascii=False) + "\n")

    root = write_dataset(tmp_path / "ds", states=rows, ledger_id=ledger_id)
    manifest, manifest_sha = write_source(tmp_path / "source", rows)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))
    responses = tmp_path / "responses.jsonl"
    fake = FakeTransport()
    code = evaluate.main(
        [
            "collect",
            "--dataset",
            str(root),
            "--split",
            "calibration",
            "--approved",
            str(approved),
            "--source-manifest",
            f"{manifest}={manifest_sha}",
            "--source-file",
            "states.jsonl",
            "--request-ledger",
            str(ledger),
            "--responses",
            str(responses),
        ],
        transport=fake,
        environ={"TYPESAFE_API_KEY": "k"},
    )
    assert code == 1
    assert len(fake.sent) == 1  # 上限 2 − 既存の予約 1 = 残り枠 1
    assert read_responses(responses)[-1]["not_sent_reason"] == "task_cap"

    # dataset.json の request_ledger_id と違う台帳では 1 件も送らない
    other = tmp_path / "other-ledger.jsonl"
    init_ledger(other)
    fake2 = FakeTransport()
    responses2 = tmp_path / "responses2.jsonl"
    code2 = evaluate.main(
        [
            "collect",
            "--dataset",
            str(root),
            "--split",
            "calibration",
            "--approved",
            str(approved),
            "--source-manifest",
            f"{manifest}={manifest_sha}",
            "--source-file",
            "states.jsonl",
            "--request-ledger",
            str(other),
            "--responses",
            str(responses2),
        ],
        transport=fake2,
        environ={"TYPESAFE_API_KEY": "k"},
    )
    assert code2 == 1
    assert fake2.sent == []
    assert all(record["not_sent_reason"] == "ledger_mismatch" for record in read_responses(responses2))


def test_client_refusal_consumes_no_reservation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.review_triage import evaluate, experiments

    # 上限 1 にして、予約の消費を再開時の送信で観測できるようにする
    monkeypatch.setattr(experiments, "TASK_REQUEST_CAP", 1)
    rows = [STATE_ROW_A]
    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=rows, ledger_id=ledger_id)
    manifest, manifest_sha = write_source(tmp_path / "source", rows)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))
    responses = tmp_path / "responses.jsonl"
    args = [
        "collect",
        "--dataset",
        str(root),
        "--split",
        "calibration",
        "--approved",
        str(approved),
        "--source-manifest",
        f"{manifest}={manifest_sha}",
        "--source-file",
        "states.jsonl",
        "--request-ledger",
        str(ledger),
        "--responses",
        str(responses),
    ]

    # キー無し: client は通信せずに拒否する。送っていないので予約を消費せず sent にもしない
    fake = FakeTransport()
    code = evaluate.main(args, transport=fake, environ={})
    assert code == 0
    assert fake.sent == []
    assert read_responses(responses)[0]["status"] == "not_sent"
    ledger_rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").split("\n") if line.strip()]
    reserved = sum(1 for row in ledger_rows if row.get("kind") == "reserve")
    released = sum(1 for row in ledger_rows if row.get("kind") == "release")
    assert reserved - released == 0

    # キーを設定して再開: キー無しで走らせたケースが送り直せる（予約も done も消費していない）
    fake2 = FakeTransport()
    code2 = evaluate.main(args, transport=fake2, environ={"TYPESAFE_API_KEY": "k"})
    assert code2 == 0
    assert len(fake2.sent) == 1


# --- 既定の評価（助言 artifact）用の helper -------------------------------------


def read_artifacts(out: Path) -> list[dict[str, object]]:
    """出力ディレクトリの助言 artifact をすべて読む。"""
    artifacts: list[dict[str, object]] = []
    for path in sorted((out / "advice").glob("*.json")):
        artifacts.append(cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8"))))
    return artifacts


def _ok_outcome(model: str, request_sha256: str, finding_id: str) -> dict[str, object]:
    """合成の ok の ClientOutcome（実 model は引数で差し替える）。"""
    return {
        "version": 1,
        "ok": True,
        "response": {
            "model": model,
            "answers": {
                "semantic_relation": {
                    "type": "choice",
                    "choice": "supports",
                    "confidence": 0.97,
                    "probabilities": {
                        "supports": 0.97,
                        "contradicts": 0.01,
                        "not_addressed": 0.01,
                        "insufficient_context": 0.01,
                    },
                }
            },
            "usage": {"input_tokens": 10, "output_tokens": 2},
        },
        "error": None,
        "model_requested": "jev-latest",
        "request_sha256": request_sha256,
        "purpose": "finding",
        "finding_ids": [finding_id],
        "elapsed_ms": 12,
        "calls_made": 1,
    }


def test_mismatched_responses_are_not_used_as_advice(tmp_path: Path) -> None:
    from tools.review_triage import evaluate, experiments

    # 閾値は校正済み（実 model は jev-test-1）。一致しない応答が助言に使われないことを確かめる
    threshold: dict[str, object] = {
        "value": 0.9,
        "status": "calibrated",
        "reason": None,
        "model": {"requested_selector": "jev-latest", "actual_model": "jev-test-1"},
    }
    rows = [
        dict(STATE_ROW_A, case_id="case-A", split="held_out"),
        dict(STATE_ROW_A, case_id="case-B", split="held_out"),
        dict(STATE_ROW_A, case_id="case-C", split="held_out"),
    ]
    root = write_dataset(tmp_path / "ds", states=rows, threshold=threshold)
    ds = experiments.load_dataset(root)
    question_sha = experiments.question_sha256(ds.config)
    by_id = {row.case_id: row for row in ds.states}

    def key_payload(case_id: str) -> tuple[str, str]:
        row = by_id[case_id]
        key = experiments.request_key(row.case_id, row.state_sha256, question_sha, ds.config.requested_model)
        payload_sha = hashlib.sha256(experiments.payload_bytes(experiments.build_request(row, ds.config))).hexdigest()
        return key, payload_sha

    def sent_row(
        case_id: str,
        *,
        run_id: str,
        attempt: int,
        payload_sha256: str,
        model: str,
        sent_at: str,
        request_key: str,
    ) -> dict[str, object]:
        row = by_id[case_id]
        return {
            "schema": "review-triage-eval-response/v1",
            "run_id": run_id,
            "case_id": case_id,
            "split": row.split,
            "request_key": request_key,
            "attempt": attempt,
            "payload_sha256": payload_sha256,
            "question_sha256": question_sha,
            "corpus_state_sha256": row.state_sha256,
            "requested_model": "jev-latest",
            "sent_at": sent_at,
            "status": "sent",
            "not_sent_reason": None,
            "outcome": _ok_outcome(model, payload_sha256, request_key),
        }

    key_a, payload_a = key_payload("case-A")
    key_b, _payload_b = key_payload("case-B")
    key_c, payload_c = key_payload("case-C")
    other_payload = hashlib.sha256(b"another-payload").hexdigest()

    records = [
        # ケース A: 別の run_id の ok 応答
        sent_row(
            "case-A",
            run_id="run-other",
            attempt=1,
            payload_sha256=payload_a,
            model="jev-test-1",
            sent_at="2026-11-25T00:00:01+00:00",
            request_key=key_a,
        ),
        # ケース B: payload_sha256 が違う ok 応答
        sent_row(
            "case-B",
            run_id="run-test",
            attempt=1,
            payload_sha256=other_payload,
            model="jev-test-1",
            sent_at="2026-11-25T00:00:02+00:00",
            request_key=key_b,
        ),
        # ケース C: attempt 1 は ok（jev-test-1）・attempt 2 は別 model の ok 応答。
        # attempt 2 の行を先に置き、照合がファイルの順でなく最後の attempt を使うことを確かめる
        sent_row(
            "case-C",
            run_id="run-test",
            attempt=2,
            payload_sha256=payload_c,
            model="jev-test-2",
            sent_at="2026-11-25T00:00:04+00:00",
            request_key=key_c,
        ),
        sent_row(
            "case-C",
            run_id="run-test",
            attempt=1,
            payload_sha256=payload_c,
            model="jev-test-1",
            sent_at="2026-11-25T00:00:03+00:00",
            request_key=key_c,
        ),
    ]
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, records)

    out = tmp_path / "out"
    assert evaluate.main(["--dataset", str(root), "--responses", str(resp), "--output-dir", str(out)]) == 0
    arts = {a["case_id"]: a for a in read_artifacts(out)}
    assert arts["case-A"]["status"] == "missing" and arts["case-B"]["status"] == "missing"
    assert arts["case-C"]["status"] == "uncalibrated"
    assert json.loads((out / "j-targets.json").read_text()) == []
