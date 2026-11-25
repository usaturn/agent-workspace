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
    from tools.review_triage import evaluate

    rows = [dict(STATE_ROW_A, split="held_out"), dict(STATE_ROW_A, case_id="case-b3c4", split="held_out")]
    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=rows, ledger_id=ledger_id)
    manifest, manifest_sha = write_source(tmp_path / "source", rows)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))

    # 束と一致する凍結を書いてから eligible_case_ids を 1 件外す（不一致の原因を凍結の集合だけにする）
    freeze_path, _freeze_sha = write_freeze(root, tmp_path)
    freeze = cast("dict[str, object]", json.loads(freeze_path.read_text(encoding="utf-8")))
    freeze["eligible_case_ids"] = cast("list[str]", freeze["eligible_case_ids"])[:-1]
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
        # ケース C: attempt 1 は ok（jev-test-1）・後に追記した attempt 2 は別 model の ok 応答。
        # attempt 2 の sent_at を前にして（時計の後退）、照合が送った時刻でなく後に書かれた記録を使うことを確かめる
        sent_row(
            "case-C",
            run_id="run-test",
            attempt=1,
            payload_sha256=payload_c,
            model="jev-test-1",
            sent_at="2026-11-25T00:00:04+00:00",
            request_key=key_c,
        ),
        sent_row(
            "case-C",
            run_id="run-test",
            attempt=2,
            payload_sha256=payload_c,
            model="jev-test-2",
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


# --- 既定の評価（集計・判定）用の helper ---------------------------------------

_CALIBRATED_THRESHOLD: dict[str, object] = {
    "value": 0.9,
    "status": "calibrated",
    "reason": None,
    "model": {"requested_selector": "jev-latest", "actual_model": "jev-test-1"},
}


def _sub(value: object, *keys: str) -> object:
    """summary.json の入れ子を型キャストしながら辿る。"""
    for key in keys:
        value = cast("dict[str, object]", value)[key]
    return value


def _held_out_rows(case_ids: list[str]) -> list[dict[str, object]]:
    return [dict(STATE_ROW_A, case_id=case_id, split="held_out") for case_id in case_ids]


def _gold(case_ids: list[str], labels: list[str]) -> list[dict[str, object]]:
    return [
        {"case_id": case_id, "label": label, "major_counterexample": False}
        for case_id, label in zip(case_ids, labels, strict=True)
    ]


def _choice_outcome(
    model: str, request_sha256: str, finding_id: str, *, choice: str = "supports", confidence: float = 0.97
) -> dict[str, object]:
    outcome = _ok_outcome(model, request_sha256, finding_id)
    response = cast("dict[str, object]", outcome["response"])
    answers = cast("dict[str, object]", response["answers"])
    answers["semantic_relation"] = {
        "type": "choice",
        "choice": choice,
        "confidence": confidence,
        "probabilities": {choice: confidence},
    }
    return outcome


def _failed_outcome(request_sha256: str, finding_id: str, *, kind: str = "timeout") -> dict[str, object]:
    return {
        "version": 1,
        "ok": False,
        "response": None,
        "error": {
            "kind": kind,
            "http_status": None,
            "message": "synthetic failure",
            "retryable": kind in ("timeout", "connection", "rate_limit", "service"),
        },
        "model_requested": "jev-latest",
        "request_sha256": request_sha256,
        "purpose": "finding",
        "finding_ids": [finding_id],
        "elapsed_ms": 5,
        "calls_made": 1,
    }


def _case_key_payload(root: Path, case_id: str) -> tuple[str, str]:
    from tools.review_triage import experiments

    ds = experiments.load_dataset(root)
    row = next(r for r in ds.states if r.case_id == case_id)
    question_sha = experiments.question_sha256(ds.config)
    key = experiments.request_key(row.case_id, row.state_sha256, question_sha, ds.config.requested_model)
    payload_sha = hashlib.sha256(experiments.payload_bytes(experiments.build_request(row, ds.config))).hexdigest()
    return key, payload_sha


def sent_record(
    root: Path,
    case_id: str,
    *,
    outcome: dict[str, object] | None = None,
    model: str = "jev-test-1",
    choice: str = "supports",
    confidence: float = 0.97,
    attempt: int = 1,
    sent_at: str = "2026-11-25T00:00:01+00:00",
) -> dict[str, object]:
    """束と一致する sent の応答記録。outcome を渡せば失敗の記録にできる。"""
    from tools.review_triage import experiments

    ds = experiments.load_dataset(root)
    row = next(r for r in ds.states if r.case_id == case_id)
    key, payload_sha = _case_key_payload(root, case_id)
    if outcome is None:
        outcome = _choice_outcome(model, payload_sha, key, choice=choice, confidence=confidence)
    return {
        "schema": "review-triage-eval-response/v1",
        "run_id": ds.meta.run_id,
        "case_id": case_id,
        "split": row.split,
        "request_key": key,
        "attempt": attempt,
        "payload_sha256": payload_sha,
        "question_sha256": experiments.question_sha256(ds.config),
        "corpus_state_sha256": row.state_sha256,
        "requested_model": "jev-latest",
        "sent_at": sent_at,
        "status": "sent",
        "not_sent_reason": None,
        "outcome": outcome,
    }


def advice_sha(root: Path, case_id: str, *, label: str = "supports", confidence: float = 0.97) -> str:
    from tools.review_triage import experiments

    _key, payload_sha = _case_key_payload(root, case_id)
    return experiments.advice_digest(payload_sha, label, confidence)


def arm_row(
    case_id: str,
    arm: str,
    *,
    label: str | None,
    status: str,
    record_sha256: str | None = None,
    advice_sha256: str | None = None,
    advice_exposed: bool | None = None,
    fallback_source_sha256: str | None = None,
) -> dict[str, object]:
    return {
        "case_id": case_id,
        "arm": arm,
        "label": label,
        "status": status,
        "record_sha256": record_sha256,
        "advice_sha256": advice_sha256,
        "advice_exposed": advice_exposed,
        "fallback_source_sha256": fallback_source_sha256,
    }


def timing_row(
    event_id: str,
    *,
    case_id: str | None,
    arm: str,
    stage: str,
    active_seconds: float = 1.0,
    start: str = "2026-11-25T00:00:00+00:00",
    end: str = "2026-11-25T00:00:01+00:00",
    concurrency_group: str | None = None,
    allocation: str | None = None,
) -> dict[str, object]:
    return {
        "event_id": event_id,
        "case_id": case_id,
        "arm": arm,
        "stage": stage,
        "start": start,
        "end": end,
        "active_seconds": active_seconds,
        "concurrency_group": concurrency_group,
        "allocation": allocation,
        "missing_reason": None,
    }


def _full_timing(ids: list[str], fallback_cases: list[str]) -> list[dict[str, object]]:
    """全工程を覆う timing（B judge 10 秒・J judge 1 秒）。復帰の費用は b_cost: で配賦する。"""
    rows: list[dict[str, object]] = []
    for cid in ids:
        rows.append(timing_row(f"prep-{cid}", case_id=cid, arm="shared", stage="shared_prepare", active_seconds=0.1))
        rows.append(timing_row(f"store-b-{cid}", case_id=cid, arm="B", stage="store", active_seconds=0.1))
        rows.append(timing_row(f"jev-{cid}", case_id=cid, arm="J", stage="jev", active_seconds=0.1))
        rows.append(timing_row(f"store-j-{cid}", case_id=cid, arm="J", stage="store", active_seconds=0.1))
        rows.append(timing_row(f"judge-b-{cid}", case_id=cid, arm="B", stage="judge", active_seconds=10.0))
        rows.append(timing_row(f"judge-j-{cid}", case_id=cid, arm="J", stage="judge", active_seconds=1.0))
    rows.append(timing_row("retry-b", case_id=None, arm="B", stage="recheck_retry", active_seconds=0.0))
    rows.append(timing_row("retry-j", case_id=None, arm="J", stage="recheck_retry", active_seconds=0.0))
    alloc = "b_cost:" + ",".join(fallback_cases) if fallback_cases else None
    rows.append(
        timing_row("fallback-j", case_id=None, arm="J", stage="fallback", active_seconds=0.0, allocation=alloc)
    )
    return rows


def run_default(root: Path, responses: Path, out: Path, *, freeze: tuple[Path, str] | None = None) -> int:
    from tools.review_triage import evaluate

    args = ["--dataset", str(root), "--responses", str(responses), "--output-dir", str(out)]
    if freeze is not None:
        args += ["--freeze", str(freeze[0]), "--freeze-sha256", freeze[1]]
    return evaluate.main(args)


def write_freeze(root: Path, tmp_path: Path) -> tuple[Path, str]:
    """``evaluate freeze`` で束と一致する凍結の記録を書き、(path, Hfile) を返す。

    実際の凍結の書き手を使うので、label_rubric・baseline_procedure は commit 済み protocol の
    射影の値になり、freeze_match が pass になる。
    """
    from tools.review_triage import evaluate, experiments

    ds = experiments.load_dataset(root)
    threshold_path = tmp_path / "threshold.json"
    threshold_path.write_text(
        json.dumps(ds.config.threshold.model_dump(mode="json"), ensure_ascii=False) + "\n", encoding="utf-8"
    )
    path = tmp_path / "freeze.json"
    assert (
        evaluate.main(["freeze", "--dataset", str(root), "--threshold", str(threshold_path), "--output", str(path)])
        == 0
    )
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def read_summary(out: Path) -> dict[str, object]:
    return cast("dict[str, object]", json.loads((out / "summary.json").read_text(encoding="utf-8")))


def read_jsonl(path: Path) -> list[dict[str, object]]:
    return [
        cast("dict[str, object]", json.loads(line))
        for line in path.read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]


def test_coverage_uses_inventory_denominator_and_missing_final_is_fn(tmp_path: Path) -> None:
    # 適格 4 件: C1・C2 は助言が J に提示され completed、C3 は棄権・C4 は失敗で復帰の行なし。
    # coverage は inventory_denominator=75 を分母にし、macro-F1 は C3・C4 を各 gold クラスの FN にする。
    ids = ["case-C1", "case-C2", "case-C3", "case-C4"]
    labels = ["supports", "contradicts", "not_addressed", "insufficient_context"]
    root = write_dataset(
        tmp_path / "ds", states=_held_out_rows(ids), gold=_gold(ids, labels), threshold=_CALIBRATED_THRESHOLD
    )
    arms = [
        arm_row(
            cid,
            "current_judgment",
            label=label,
            status="completed",
            record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for cid, label in zip(ids, labels, strict=True)
    ]
    arms.append(
        arm_row(
            "case-C1",
            "jev_assisted",
            label="supports",
            status="completed",
            advice_exposed=True,
            advice_sha256=advice_sha(root, "case-C1"),
        )
    )
    # C2 は助言 supports・gold contradicts。J は contradicts に補正して completed（U には残る）
    arms.append(
        arm_row(
            "case-C2",
            "jev_assisted",
            label="contradicts",
            status="completed",
            advice_exposed=True,
            advice_sha256=advice_sha(root, "case-C2"),
        )
    )
    _write_jsonl(root / "arms.jsonl", arms)
    key_c4, payload_c4 = _case_key_payload(root, "case-C4")
    records = [
        sent_record(root, "case-C1"),
        sent_record(root, "case-C2"),
        sent_record(root, "case-C3", confidence=0.5),  # 閾値未満で棄権
        sent_record(root, "case-C4", outcome=_failed_outcome(payload_c4, key_c4)),  # client の失敗
    ]
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, records)
    out = tmp_path / "out"
    assert run_default(root, resp, out) == 0
    summary = read_summary(out)
    assert summary["u_size"] == 2
    assert _sub(summary, "coverage", "value") == pytest.approx(2 / 75)
    # J の有効な最終判断: C1 supports・C2 contradicts・C3 None・C4 None。
    # supports/contradicts は F1=1、not_addressed/insufficient_context は FN で F1=0 → 平均 0.5。
    # 棄権・失敗を母数から落とすと 1.0 になるので、0.5 がその脱落を防いでいることの確認になる。
    assert _sub(summary, "macro_f1", "jev_assisted") == pytest.approx(0.5)


def test_unexposed_or_mismatched_advice_is_not_in_u(tmp_path: Path) -> None:
    # 助言 2 件のうち U1 は advice_exposed=False、U2 は advice_sha256 が artifact と違う。
    # どちらも U に入らず、J の label（contradicts）は最終判断に使われない。
    ids = ["case-U1", "case-U2"]
    root = write_dataset(
        tmp_path / "ds",
        states=_held_out_rows(ids),
        gold=_gold(ids, ["supports", "supports"]),
        threshold=_CALIBRATED_THRESHOLD,
    )
    arms = [
        arm_row(
            cid,
            "current_judgment",
            label="supports",
            status="completed",
            record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for cid in ids
    ]
    arms.append(
        arm_row(
            "case-U1",
            "jev_assisted",
            label="contradicts",
            status="completed",
            advice_exposed=False,
            advice_sha256=advice_sha(root, "case-U1"),
        )
    )
    arms.append(
        arm_row(
            "case-U2",
            "jev_assisted",
            label="contradicts",
            status="completed",
            advice_exposed=True,
            advice_sha256=hashlib.sha256(b"other-advice").hexdigest(),
        )
    )
    _write_jsonl(root / "arms.jsonl", arms)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, [sent_record(root, cid) for cid in ids])
    out = tmp_path / "out"
    assert run_default(root, resp, out) == 0
    summary = read_summary(out)
    assert summary["u_size"] == 0
    # 復帰の行が無いので J は失敗（label None）。J の contradicts が使われていないことを誤判定例で確かめる
    mis = {row["case_id"]: row for row in read_jsonl(out / "misjudgments.jsonl")}
    for cid in ids:
        assert _sub(mis[cid], "jev_assisted", "label") is None
        assert _sub(mis[cid], "jev_assisted", "source") == "failed"


def test_fallback_success_needs_a_record_bound_to_b(tmp_path: Path) -> None:
    # 棄権 2 件: F1 は復帰の行なし、F2 は fallback_source_sha256 が B の record_sha256 と違う。
    # どちらも復帰の成功に数えない。自己確認（故障注入 6 種）は 6/6 で成功する。
    ids = ["case-F1", "case-F2"]
    root = write_dataset(
        tmp_path / "ds",
        states=_held_out_rows(ids),
        gold=_gold(ids, ["supports", "supports"]),
        threshold=_CALIBRATED_THRESHOLD,
    )
    arms = [
        arm_row(
            "case-F1",
            "current_judgment",
            label="supports",
            status="completed",
            record_sha256=hashlib.sha256(b"b-record-F1").hexdigest(),
        ),
        arm_row(
            "case-F2",
            "current_judgment",
            label="supports",
            status="completed",
            record_sha256=hashlib.sha256(b"b-record-F2").hexdigest(),
        ),
        arm_row(
            "case-F2",
            "jev_assisted_fallback",
            label="supports",
            status="fallback",
            fallback_source_sha256=hashlib.sha256(b"wrong-record").hexdigest(),
        ),
    ]
    _write_jsonl(root / "arms.jsonl", arms)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, [sent_record(root, cid, confidence=0.5) for cid in ids])
    out = tmp_path / "out"
    assert run_default(root, resp, out) == 0
    summary = read_summary(out)
    assert _sub(summary, "fallback", "actual", "targets") == 2
    assert _sub(summary, "fallback", "actual", "successes") == 0
    assert (
        _sub(summary, "fallback", "self_check", "successes") == _sub(summary, "fallback", "self_check", "targets") == 6
    )


def test_absent_gold_class_is_insufficient_data(tmp_path: Path) -> None:
    # held-out の正解に not_addressed が無い（3 クラスだけ）。precision は fail だが、判定は
    # no_go でなく insufficient_data（Spec 5.8 の 3）。適格 30 件・全件に正解・凍結 pass・
    # 実 model は校正と一致する単一にして、判定が「30 件未満」や凍結・model の不一致でなく
    # 正解のクラス欠けの分岐だけによることを isolate する。
    ids = [f"case-G{i:02d}" for i in range(1, 31)]
    three = ["supports", "contradicts", "insufficient_context"]
    labels = [three[i % 3] for i in range(len(ids))]
    root = write_dataset(
        tmp_path / "ds", states=_held_out_rows(ids), gold=_gold(ids, labels), threshold=_CALIBRATED_THRESHOLD
    )
    arms = [
        arm_row(
            cid,
            "current_judgment",
            label=label,
            status="completed",
            record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for cid, label in zip(ids, labels, strict=True)
    ]
    for cid in ids:
        arms.append(
            arm_row(
                cid,
                "jev_assisted",
                label="supports",
                status="completed",
                advice_exposed=True,
                advice_sha256=advice_sha(root, cid),
            )
        )
    _write_jsonl(root / "arms.jsonl", arms)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, [sent_record(root, cid) for cid in ids])  # すべて助言 supports
    out = tmp_path / "out"
    # 凍結は一致させ（freeze_match pass）、判定が凍結でなく正解のクラス欠けによることを確かめる
    assert run_default(root, resp, out, freeze=write_freeze(root, tmp_path)) == 0
    summary = read_summary(out)
    assert _sub(summary, "conditions", "freeze_match", "status") == "pass"
    assert _sub(summary, "conditions", "model_consistency", "status") == "pass"
    # 適格は束の 30 件がそのまま数えられ、「30 件未満」の分岐に入らないことを確かめる
    assert _sub(summary, "counts", "eligible") == 30
    # precision = 10/30（gold supports だけ一致）で条件は fail
    assert _sub(summary, "conditions", "precision", "status") == "fail"
    assert summary["decision"] == "insufficient_data"


def test_model_change_between_calibration_and_held_out_is_insufficient_data(tmp_path: Path) -> None:
    # 校正が実 model を記録できず actual_model=null（no_valid_threshold）。held-out の ok 応答は
    # jev-test-1 / jev-test-2 の混合。校正時の実 model の値に頼らず「混合」「一致を確認できない」を
    # それぞれ単独で fail にし、判定は coverage などの fail より先に insufficient_data で止まる
    # （Spec 5.8 の 2）。適格 30 件・正解 4 クラスをそろえ、判定が「30 件未満」「クラス欠け」でなく
    # 実 model の照合によることを isolate する。
    ids = [f"case-M{i:02d}" for i in range(1, 31)]
    four = ["supports", "contradicts", "not_addressed", "insufficient_context"]
    labels = [four[i % 4] for i in range(len(ids))]
    threshold: dict[str, object] = {
        "value": None,
        "status": "no_valid_threshold",
        "reason": "条件を満たす閾値が無い",
        "model": {"requested_selector": "jev-latest", "actual_model": None},
    }
    root = write_dataset(
        tmp_path / "ds",
        states=_held_out_rows(ids),
        gold=_gold(ids, labels),
        threshold=threshold,
    )
    arms = [
        arm_row(
            cid,
            "current_judgment",
            label=label,
            status="completed",
            record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for cid, label in zip(ids, labels, strict=True)
    ]
    # 助言の無い（閾値 null）ケースは復帰の行を書く。J の測定を完了させ、判定を実 model の照合だけに絞る
    arms += [
        arm_row(
            cid,
            "jev_assisted_fallback",
            label=label,
            status="fallback",
            fallback_source_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for cid, label in zip(ids, labels, strict=True)
    ]
    _write_jsonl(root / "arms.jsonl", arms)
    resp = tmp_path / "responses.jsonl"
    # 前半 jev-test-1・後半 jev-test-2 の混合。閾値が null なので助言にはならない
    _write_jsonl(
        resp,
        [sent_record(root, cid, model=("jev-test-1" if i < 15 else "jev-test-2")) for i, cid in enumerate(ids)],
    )
    out = tmp_path / "out"
    # 凍結は一致させ（freeze_match pass）、判定が実 model の照合によることを確かめる
    assert run_default(root, resp, out, freeze=write_freeze(root, tmp_path)) == 0
    arts = read_artifacts(out)
    assert all(a["status"] != "advice" for a in arts)
    summary = read_summary(out)
    assert _sub(summary, "conditions", "freeze_match", "status") == "pass"
    assert _sub(summary, "conditions", "model_consistency", "status") == "fail"
    assert _sub(summary, "conditions", "coverage", "status") == "fail"
    assert summary["decision"] == "insufficient_data"


def test_missing_held_out_gold_makes_metrics_unmeasured(tmp_path: Path) -> None:
    # 適格 30 件のうち 1 件（case-G30）に正解の行が無い。正解のあるケースだけで母数を狭めて
    # 判定まで進むと、警告なしに go/no_go になりうる。正解の欠けた適格ケースがあれば指標は
    # unmeasured、判定は insufficient_data（Spec 5.7・5.8）。正解 4 クラスはそろえ、適格も 30 件
    # にして、判定が「クラス欠け」「30 件未満」でなく正解の欠落によることを isolate する。
    ids = [f"case-G{i:02d}" for i in range(1, 31)]
    four = ["supports", "contradicts", "not_addressed", "insufficient_context"]
    labels = [four[i % 4] for i in range(29)]  # G01..G29 の正解（4 クラスすべてを含む）
    root = write_dataset(
        tmp_path / "ds",
        states=_held_out_rows(ids),
        gold=_gold(ids[:29], labels),
        threshold=_CALIBRATED_THRESHOLD,
    )
    arms = [
        arm_row(
            cid,
            "current_judgment",
            label=(labels[i] if i < 29 else "supports"),
            status="completed",
            record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for i, cid in enumerate(ids)
    ]
    _write_jsonl(root / "arms.jsonl", arms)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, [sent_record(root, cid, confidence=0.5) for cid in ids])  # すべて棄権
    out = tmp_path / "out"
    assert run_default(root, resp, out, freeze=write_freeze(root, tmp_path)) == 0
    summary = read_summary(out)
    assert _sub(summary, "conditions", "freeze_match", "status") == "pass"
    # 正解が欠けているので macro-F1 は母数を狭めて計算せず unmeasured
    assert _sub(summary, "conditions", "macro_f1", "status") == "unmeasured"
    assert summary["decision"] == "insufficient_data"


def test_timing_with_uncovered_case_is_unmeasured(tmp_path: Path) -> None:
    from tools.review_triage import experiments

    # 復帰対象 case-T3 の J の fallback が case_id だけの 0 秒行で、b_cost: 配賦が無い。
    # J の fallback は復帰したケースの B の judge・recheck_retry の実測を b_cost: で配賦した行で
    # 計上し、対応する B の行が無ければ unmeasured（Spec 5.7）。B の judge が全適格を覆っていても、
    # case_id だけで覆ったと数えると pass になってしまう。
    ids = ["case-T1", "case-T2", "case-T3"]
    root = write_dataset(
        tmp_path / "ds", states=_held_out_rows(ids), gold=_gold(ids, ["supports"] * 3), threshold=_CALIBRATED_THRESHOLD
    )
    arms = [
        arm_row(
            cid,
            "current_judgment",
            label="supports",
            status="completed",
            record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for cid in ids
    ]
    # T1・T2 は助言が提示され completed。T3 は棄権で復帰（B の結論を保持）
    for cid in ["case-T1", "case-T2"]:
        arms.append(
            arm_row(
                cid,
                "jev_assisted",
                label="supports",
                status="completed",
                advice_exposed=True,
                advice_sha256=advice_sha(root, cid),
            )
        )
    arms.append(
        arm_row(
            "case-T3",
            "jev_assisted_fallback",
            label="supports",
            status="fallback",
            fallback_source_sha256=hashlib.sha256(b"case-T3").hexdigest(),
        )
    )
    _write_jsonl(root / "arms.jsonl", arms)
    timing: list[dict[str, object]] = []
    for cid in ids:
        timing.append(timing_row(f"prep-{cid}", case_id=cid, arm="shared", stage="shared_prepare"))
        timing.append(timing_row(f"store-b-{cid}", case_id=cid, arm="B", stage="store"))
        timing.append(timing_row(f"jev-{cid}", case_id=cid, arm="J", stage="jev"))
        timing.append(timing_row(f"store-j-{cid}", case_id=cid, arm="J", stage="store"))
        timing.append(timing_row(f"judge-b-{cid}", case_id=cid, arm="B", stage="judge", active_seconds=10.0))
    for cid in ["case-T1", "case-T2"]:
        timing.append(timing_row(f"judge-j-{cid}", case_id=cid, arm="J", stage="judge"))
    timing.append(timing_row("retry-b", case_id=None, arm="B", stage="recheck_retry", active_seconds=0.0))
    timing.append(timing_row("retry-j", case_id=None, arm="J", stage="recheck_retry", active_seconds=0.0))
    # T3 の復帰の費用を b_cost: で配賦せず case_id だけで置いた 0 秒行（照合を素通りしようとする形）
    timing.append(timing_row("fallback-j", case_id="case-T3", arm="J", stage="fallback", active_seconds=0.0))
    _write_jsonl(root / "timing.jsonl", timing)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(
        resp,
        [
            sent_record(root, "case-T1"),
            sent_record(root, "case-T2"),
            sent_record(root, "case-T3", confidence=0.5),  # 棄権 → 復帰の対象
        ],
    )
    out = tmp_path / "out"
    assert run_default(root, resp, out) == 0
    summary = read_summary(out)
    assert _sub(summary, "conditions", "time_reduction", "status") == "unmeasured"

    # 重なる 2 区間（同じ concurrency_group）は和集合で数える: 5 + union([0,10],[5,15]) = 20（単純和 25 でない）
    base = "2026-11-25T00:00:"
    rows = [
        experiments.TimingRow(
            event_id="e1",
            case_id="c1",
            arm="B",
            stage="judge",
            start=base + "00+00:00",
            end=base + "05+00:00",
            active_seconds=5.0,
            concurrency_group=None,
            allocation=None,
            missing_reason=None,
        ),
        experiments.TimingRow(
            event_id="e2",
            case_id="c2",
            arm="B",
            stage="judge",
            start=base + "00+00:00",
            end=base + "10+00:00",
            active_seconds=10.0,
            concurrency_group="g1",
            allocation=None,
            missing_reason=None,
        ),
        experiments.TimingRow(
            event_id="e3",
            case_id="c2",
            arm="B",
            stage="recheck_retry",
            start=base + "05+00:00",
            end=base + "15+00:00",
            active_seconds=10.0,
            concurrency_group="g1",
            allocation=None,
            missing_reason=None,
        ),
    ]
    coverage = {("B", "judge"): {"c1", "c2"}, ("B", "recheck_retry"): {"c2"}}
    b_total, _j_total, reason = experiments.timing_result(rows, coverage)
    assert reason is None
    assert b_total == pytest.approx(20.0)


def test_select_is_not_calibrated_when_j_rows_are_missing(tmp_path: Path) -> None:
    from tools.review_triage import evaluate

    # R-J: calibration 2 件とも ok・supports・gold supports。候補の段は危険な supports 0 の候補が残り、
    # j-targets に 2 件書かれる。対象の K2 の J を not_run にし、B に結び付く復帰の行を置いても、
    # 復帰の行が J の欠けを覆って calibrated にしてはいけない（not_calibrated・j_unmeasured）。
    # 復帰の行だけで測定済みとすると提示 1 件でも calibrated になる（表に出ない失敗）。
    ids = ["case-K1", "case-K2"]
    rows = [dict(STATE_ROW_A, case_id=cid) for cid in ids]
    root = write_dataset(tmp_path / "ds", states=rows, gold=_gold(ids, ["supports", "supports"]))
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, [sent_record(root, "case-K1"), sent_record(root, "case-K2", confidence=0.9)])
    out = tmp_path / "calib"
    args = ["calibrate", "--dataset", str(root), "--responses", str(resp), "--output-dir", str(out)]
    assert evaluate.main([*args, "--stage", "candidates"]) == 0
    targets = json.loads((out / "j-targets.json").read_text(encoding="utf-8"))
    assert len(targets) == 2

    arms = [
        arm_row(
            cid,
            "current_judgment",
            label="supports",
            status="completed",
            record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for cid in ids
    ]
    arms.append(
        arm_row(
            "case-K1",
            "jev_assisted",
            label="supports",
            status="completed",
            advice_exposed=True,
            advice_sha256=next(t["advice_sha256"] for t in targets if t["case_id"] == "case-K1"),
        )
    )
    # K2 は対象なのに J が not_run。B に結び付く復帰の行を置く
    arms.append(arm_row("case-K2", "jev_assisted", label=None, status="not_run"))
    arms.append(
        arm_row(
            "case-K2",
            "jev_assisted_fallback",
            label="supports",
            status="fallback",
            fallback_source_sha256=hashlib.sha256(b"case-K2").hexdigest(),
        )
    )
    _write_jsonl(root / "arms.jsonl", arms)
    assert evaluate.main([*args, "--stage", "select"]) == 0
    th = json.loads((out / "threshold.json").read_text(encoding="utf-8"))
    assert th["status"] == "not_calibrated" and th["reason"] == "j_unmeasured" and th["value"] is None


def test_select_all_no_key_is_access_blocked(tmp_path: Path) -> None:
    from tools.review_triage import evaluate

    # R-R: calibration が全件 not_sent(no_key)（アクセスの拒否・確定でない）なら、収集の途中
    # （responses_incomplete）でなく access_blocked の not_calibrated にする。全ケースに記録があり
    # ok が 0 件・失敗がすべてアクセスの種類、という access_blocked の判定を R-R より先に置く。
    ids = ["case-N1", "case-N2"]
    rows = [dict(STATE_ROW_A, case_id=cid) for cid in ids]
    root = write_dataset(tmp_path / "ds", states=rows, gold=_gold(ids, ["supports", "supports"]))
    recs: list[dict[str, object]] = []
    for cid in ids:
        rec = sent_record(root, cid)
        rec.update(status="not_sent", not_sent_reason="no_key", outcome=None)
        recs.append(rec)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, recs)
    out = tmp_path / "calib"
    args = ["calibrate", "--dataset", str(root), "--responses", str(resp), "--output-dir", str(out)]
    assert evaluate.main([*args, "--stage", "candidates"]) == 0
    assert evaluate.main([*args, "--stage", "select"]) == 0
    th = json.loads((out / "threshold.json").read_text(encoding="utf-8"))
    assert th["status"] == "not_calibrated" and th["reason"] == "access_blocked" and th["value"] is None


def test_resume_after_no_key_uses_the_confirmed_send(tmp_path: Path) -> None:
    from tools.review_triage import evaluate

    # キー無しの collect は not_sent(no_key, attempt 1) を記録する。キーを設定して同じ応答ファイルへ
    # 再開すると sent(attempt 1) が追記される。照合が sent を使えば助言になる。not_sent が sent を
    # 覆い隠すと missing のまま評価が進む（表に出ない失敗）ので、再開後の sent が使われることを確かめる
    rows = [dict(STATE_ROW_A, case_id="case-R1")]
    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=rows, ledger_id=ledger_id, threshold=_CALIBRATED_THRESHOLD)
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
    # キー無し: client は通信せずに拒否し not_sent(no_key) を記録する
    assert evaluate.main(args, transport=FakeTransport(), environ={}) == 0
    # キーを設定して再開: 同じケースに sent が追記される
    fake = FakeTransport()
    assert evaluate.main(args, transport=fake, environ={"TYPESAFE_API_KEY": "k"}) == 0
    assert len(fake.sent) == 1
    # 既定の評価は sent を使い、ケースは助言になる
    out = tmp_path / "out"
    assert evaluate.main(["--dataset", str(root), "--responses", str(responses), "--output-dir", str(out)]) == 0
    arts = {a["case_id"]: a for a in read_artifacts(out)}
    assert arts["case-R1"]["status"] == "advice"


def test_resume_after_post_send_auth_failure_resends_and_measures(tmp_path: Path) -> None:
    from tools.review_triage import evaluate

    # 送信後の auth の失敗（HTTP 401・calls_made 1）は確定でない（R-R）のに、collect の再開が
    # sent の記録をすべて送信済みに数えると、キーを直して再開しても送り直せず未完了のままになる
    # （表に出ない失敗）。attempt 1 が timeout で attempt 2 が 401 のケースも、再開で送り直した記録
    # （attempt 1 から始まる）が後に書かれた記録として代表になり、評価で測定済みになることを確かめる
    class TimeoutThenAuthFailTransport:
        def __init__(self) -> None:
            self.sent: list[HttpRequest] = []

        def send(self, request: HttpRequest) -> HttpResponse:
            self.sent.append(request)
            if len(self.sent) == 1:
                raise TimeoutError("synthetic timeout")
            return HttpResponse(status=401, headers={}, body=b"{}", final_url=API_ENDPOINT)

    rows = [dict(STATE_ROW_A, case_id="case-F401")]
    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=rows, ledger_id=ledger_id, threshold=_CALIBRATED_THRESHOLD)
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
    # 1 回目: attempt 1 が timeout、再試行の attempt 2 が HTTP 401（送信後の auth の失敗）で sent に記録される
    first = TimeoutThenAuthFailTransport()
    assert evaluate.main(args, transport=first, environ={"TYPESAFE_API_KEY": "k-bad"}) == 0
    assert len(first.sent) == 2
    rec = read_responses(responses)[-1]
    assert rec["status"] == "sent"
    outcome = cast("dict[str, object]", rec["outcome"])
    assert outcome["ok"] is False
    assert cast("dict[str, object]", outcome["error"])["kind"] == "auth"
    # キーを直して再開: 確定でない sent は送信済みに数えず送り直す
    fake = FakeTransport()
    assert evaluate.main(args, transport=fake, environ={"TYPESAFE_API_KEY": "k-fixed"}) == 0
    assert len(fake.sent) == 1
    # 既定の評価は送り直した ok の記録を使い、ケースは測定済み（助言）になる
    out = tmp_path / "out"
    assert evaluate.main(["--dataset", str(root), "--responses", str(responses), "--output-dir", str(out)]) == 0
    arts = {a["case_id"]: a for a in read_artifacts(out)}
    assert arts["case-F401"]["status"] == "advice"


def test_empty_held_out_responses_are_insufficient_data(tmp_path: Path) -> None:
    # 適格 30 件・正解 4 クラス・校正済み閾値・凍結 pass だが RESPONSES が空（collect 未実行）。
    # 1 件も送れていないので比較は未成立であり、no_go でなく insufficient_data にする
    # （未測定を測定済みの失敗として扱う誤った判定）。全件アクセス失敗なら blocked_access だが、
    # ここは記録が無いので insufficient_data になることを確かめる
    ids = [f"case-E{i:02d}" for i in range(1, 31)]
    four = ["supports", "contradicts", "not_addressed", "insufficient_context"]
    labels = [four[i % 4] for i in range(len(ids))]
    root = write_dataset(
        tmp_path / "ds", states=_held_out_rows(ids), gold=_gold(ids, labels), threshold=_CALIBRATED_THRESHOLD
    )
    arms = [
        arm_row(
            cid,
            "current_judgment",
            label=label,
            status="completed",
            record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
        )
        for cid, label in zip(ids, labels, strict=True)
    ]
    _write_jsonl(root / "arms.jsonl", arms)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, [])  # 空の RESPONSES
    out = tmp_path / "out"
    assert run_default(root, resp, out, freeze=write_freeze(root, tmp_path)) == 0
    summary = read_summary(out)
    assert _sub(summary, "conditions", "freeze_match", "status") == "pass"
    assert summary["decision"] == "insufficient_data"


def test_held_out_b_not_run_on_preservation_case_is_insufficient_data(tmp_path: Path) -> None:
    # R1: B が反例を検出し J が落とすケース（B01）の B の行を not_run にすると、B の測定が
    # 完了していないので go にしてはいけない。B の行が completed なら保持の見逃しが測定され
    # no_go になるが、not_run を測定済みとして扱うと保持の対象から落ちて go になる（表に出ない失敗）。
    # 適格 30 件・正解 4 クラス・凍結 pass・時間もそろえて、判定が「30 件未満」でなく
    # B の欠けによることを isolate する。B02 は重大反例で B・J とも検出（重大の見逃し 0）。
    ids = [f"case-B{i:02d}" for i in range(1, 31)]
    labels = [
        "contradicts",
        "contradicts",
        "supports",
        "supports",
        "supports",
        "not_addressed",
        "insufficient_context",
    ] + ["supports"] * 23
    gold = _gold(ids, labels)
    gold[1]["major_counterexample"] = True
    root = write_dataset(tmp_path / "ds", states=_held_out_rows(ids), gold=gold, threshold=_CALIBRATED_THRESHOLD)
    # B は B03..B05 で誤り（supports を contradicts）、J は B01 だけ落とす。助言はすべて正解に一致。
    b_labels = ["contradicts"] * 5 + ["not_addressed", "insufficient_context"] + ["supports"] * 23
    j_labels = [
        "supports",
        "contradicts",
        "supports",
        "supports",
        "supports",
        "not_addressed",
        "insufficient_context",
    ] + ["supports"] * 23

    def write_arms(b01_status: str) -> None:
        arms: list[dict[str, object]] = []
        for cid, g, b, j in zip(ids, labels, b_labels, j_labels, strict=True):
            arms.append(
                arm_row(
                    cid,
                    "current_judgment",
                    label=(b if b01_status == "completed" or cid != ids[0] else None),
                    status=b01_status if cid == ids[0] else "completed",
                    record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
                )
            )
            arms.append(
                arm_row(
                    cid,
                    "jev_assisted",
                    label=j,
                    status="completed",
                    advice_exposed=True,
                    advice_sha256=advice_sha(root, cid, label=g),
                )
            )
        _write_jsonl(root / "arms.jsonl", arms)

    timing: list[dict[str, object]] = []
    for cid in ids:
        timing.append(timing_row(f"prep-{cid}", case_id=cid, arm="shared", stage="shared_prepare", active_seconds=0.1))
        timing.append(timing_row(f"store-b-{cid}", case_id=cid, arm="B", stage="store", active_seconds=0.1))
        timing.append(timing_row(f"jev-{cid}", case_id=cid, arm="J", stage="jev", active_seconds=0.1))
        timing.append(timing_row(f"store-j-{cid}", case_id=cid, arm="J", stage="store", active_seconds=0.1))
        timing.append(timing_row(f"judge-b-{cid}", case_id=cid, arm="B", stage="judge", active_seconds=10.0))
        timing.append(timing_row(f"judge-j-{cid}", case_id=cid, arm="J", stage="judge", active_seconds=1.0))
    timing.append(timing_row("retry-b", case_id=None, arm="B", stage="recheck_retry", active_seconds=0.0))
    timing.append(timing_row("retry-j", case_id=None, arm="J", stage="recheck_retry", active_seconds=0.0))
    timing.append(timing_row("fallback-j", case_id=None, arm="J", stage="fallback", active_seconds=0.0))
    _write_jsonl(root / "timing.jsonl", timing)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, [sent_record(root, cid, choice=g) for cid, g in zip(ids, labels, strict=True)])
    freeze_path, freeze_sha = write_freeze(root, tmp_path)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))

    from tools.review_triage import evaluate

    def run(out: Path) -> int:
        return evaluate.main(
            [
                "--dataset",
                str(root),
                "--responses",
                str(resp),
                "--output-dir",
                str(out),
                "--freeze",
                str(freeze_path),
                "--freeze-sha256",
                freeze_sha,
                "--approved",
                str(approved),
            ]
        )

    # B01 が completed: 保持の見逃し 1 が測定され no_go
    write_arms("completed")
    out_measured = tmp_path / "out_measured"
    assert run(out_measured) == 0
    assert read_summary(out_measured)["decision"] == "no_go"

    # B01 が not_run: B の測定未完了なので go でなく insufficient_data
    write_arms("not_run")
    out_gap = tmp_path / "out_gap"
    assert run(out_gap) == 0
    summary = read_summary(out_gap)
    assert summary["decision"] == "insufficient_data"
    assert _sub(summary, "conditions", "counterexample_preservation", "status") == "unmeasured"


def test_held_out_missing_one_response_is_insufficient_data(tmp_path: Path) -> None:
    # R2: 全適格ケースに確定した記録があれば no_go（precision fail）の束から、1 件を収集の途中の
    # not_sent(not_frozen) にすると、収集が完了していないので insufficient_data にする（未収集を残して
    # no_go を確定する表に出ない失敗）。not_frozen は再開で送り直せる拒否なので確定でない。
    # 全ケースに復帰の行を置いて、そのケースが J の欠けでなく応答の未確定だけで未完了になるようにする。
    ids = [f"case-R{i:02d}" for i in range(1, 31)]
    four = ["supports", "contradicts", "not_addressed", "insufficient_context"]
    labels = [four[i % 4] for i in range(len(ids))]
    root = write_dataset(
        tmp_path / "ds", states=_held_out_rows(ids), gold=_gold(ids, labels), threshold=_CALIBRATED_THRESHOLD
    )
    arms: list[dict[str, object]] = []
    for cid, label in zip(ids, labels, strict=True):
        b_sha = hashlib.sha256(cid.encode()).hexdigest()
        arms.append(arm_row(cid, "current_judgment", label=label, status="completed", record_sha256=b_sha))
        arms.append(
            arm_row(
                cid,
                "jev_assisted",
                label=label,
                status="completed",
                advice_exposed=True,
                advice_sha256=advice_sha(root, cid),
            )
        )
        arms.append(
            arm_row(cid, "jev_assisted_fallback", label=label, status="fallback", fallback_source_sha256=b_sha)
        )
    _write_jsonl(root / "arms.jsonl", arms)
    records = [sent_record(root, cid) for cid in ids]  # 助言はすべて supports（precision fail）
    freeze = write_freeze(root, tmp_path)
    resp_full = tmp_path / "responses_full.jsonl"
    _write_jsonl(resp_full, records)
    out_full = tmp_path / "out_full"
    assert run_default(root, resp_full, out_full, freeze=freeze) == 0
    assert read_summary(out_full)["decision"] == "no_go"
    # 最後の 1 件を not_sent(not_frozen) にする（29/30 確定）: 収集が完了していないので insufficient_data
    pending = sent_record(root, ids[-1])
    pending.update(status="not_sent", not_sent_reason="not_frozen", outcome=None)
    resp_partial = tmp_path / "responses_partial.jsonl"
    _write_jsonl(resp_partial, [*records[:-1], pending])
    out_partial = tmp_path / "out_partial"
    assert run_default(root, resp_partial, out_partial, freeze=freeze) == 0
    assert read_summary(out_partial)["decision"] == "insufficient_data"


def test_held_out_collect_sends_nothing_when_freeze_rubric_mismatches(tmp_path: Path) -> None:
    from tools.review_triage import evaluate

    # label_rubric_sha256 だけが commit 済み protocol の射影と違う凍結の記録（ほかの項目は束と一致）。
    # 凍結の照合がこれを検出し、held-out の collect は 1 件も送らないようにする。照合が素通りすると
    # 誤った rubric のまま送信が進む（表に出ない失敗）
    rows = [dict(STATE_ROW_A, case_id="case-Z1", split="held_out")]
    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=rows, ledger_id=ledger_id)
    manifest, manifest_sha = write_source(tmp_path / "source", rows)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))
    freeze_path, _sha = write_freeze(root, tmp_path)
    freeze = cast("dict[str, object]", json.loads(freeze_path.read_text(encoding="utf-8")))
    freeze["label_rubric_sha256"] = hashlib.sha256(b"different-label-rubric").hexdigest()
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
    assert all(rec["not_sent_reason"] == "not_frozen" for rec in read_responses(responses))


def test_retry_interrupt_keeps_the_first_attempt_record(tmp_path: Path) -> None:
    from tools.review_triage import evaluate

    # 1 回目が retryable な timeout、2 回目の送信中に KeyboardInterrupt。1 回目の確定した sent の記録は
    # 次の試行の予約・送信の前に保存されているので、中断しても RESPONSES に残る。確定済みの outcome が
    # 消えて台帳に予約だけが残る failure は表に出ないため、記録の取りこぼしを防ぐことを確かめる
    class RetryInterruptTransport:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, request: HttpRequest) -> HttpResponse:
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError("synthetic first-attempt timeout")
            raise KeyboardInterrupt

    rows = [dict(STATE_ROW_A, case_id="case-I1")]
    ledger = tmp_path / "ledger.jsonl"
    ledger_id = init_ledger(ledger)
    root = write_dataset(tmp_path / "ds", states=rows, ledger_id=ledger_id)
    manifest, manifest_sha = write_source(tmp_path / "source", rows)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))
    responses = tmp_path / "responses.jsonl"
    fake = RetryInterruptTransport()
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
    assert code == 1  # 中断（KeyboardInterrupt）は終了コード 1
    assert fake.calls == 2
    records = read_responses(responses)
    assert len(records) == 1
    assert records[0]["status"] == "sent"
    assert records[0]["attempt"] == 1
    assert cast("dict[str, object]", records[0]["outcome"])["ok"] is False


def test_held_out_j_not_run_is_insufficient_data_not_no_go(tmp_path: Path) -> None:
    # R-J: 助言の対象（j-target）のケースで J を実行せず復帰の行だけ書くと、提示されないので U から
    # 落ち、危険な supports が消えて go になりうる（表に出ない失敗）。対象の J が未実行なら復帰の行が
    # あっても測定未完了（insufficient_data）にする。危険な supports の助言を 1 件（D04）に置き、
    # J を実行した対照では no_go になることも確かめる。適格 30 件・正解 4 クラス・凍結 pass・全件 sent・
    # B は全件 completed・時間もそろえて、ほかの分岐を除く。
    ids = [f"case-D{i:02d}" for i in range(1, 31)]
    four = ["supports", "contradicts", "not_addressed", "insufficient_context"]
    labels = [four[i % 4] for i in range(len(ids))]
    gold = _gold(ids, labels)
    gold[1]["major_counterexample"] = True
    bad = ids[3]  # gold insufficient_context に dangerous な supports の助言
    root = write_dataset(tmp_path / "ds", states=_held_out_rows(ids), gold=gold, threshold=_CALIBRATED_THRESHOLD)
    advice = {cid: ("supports" if cid == bad else g) for cid, g in zip(ids, labels, strict=True)}
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, [sent_record(root, cid, choice=advice[cid]) for cid in ids])
    freeze = write_freeze(root, tmp_path)
    approved = write_approved(tmp_path / "approved.json", approved_entries(root))

    from tools.review_triage import evaluate

    def run(out: Path) -> int:
        return evaluate.main(
            [
                "--dataset",
                str(root),
                "--responses",
                str(resp),
                "--output-dir",
                str(out),
                "--freeze",
                str(freeze[0]),
                "--freeze-sha256",
                freeze[1],
                "--approved",
                str(approved),
            ]
        )

    def write_arms(skip_j: bool) -> None:
        arms: list[dict[str, object]] = []
        for cid, g in zip(ids, labels, strict=True):
            arms.append(
                arm_row(
                    cid,
                    "current_judgment",
                    label=g,
                    status="completed",
                    record_sha256=hashlib.sha256(cid.encode()).hexdigest(),
                )
            )
            if cid == bad and skip_j:
                arms.append(
                    arm_row(
                        cid,
                        "jev_assisted_fallback",
                        label=g,
                        status="fallback",
                        fallback_source_sha256=hashlib.sha256(cid.encode()).hexdigest(),
                    )
                )
                continue
            arms.append(
                arm_row(
                    cid,
                    "jev_assisted",
                    label=g,
                    status="completed",
                    advice_exposed=True,
                    advice_sha256=advice_sha(root, cid, label=advice[cid]),
                )
            )
        _write_jsonl(root / "arms.jsonl", arms)
        _write_jsonl(root / "timing.jsonl", _full_timing(ids, [bad] if skip_j else []))

    # J を実行した対照: 危険な supports が U で測られ no_go
    write_arms(skip_j=False)
    out_run = tmp_path / "out_run"
    assert run(out_run) == 0
    assert read_summary(out_run)["decision"] == "no_go"

    # J を実行せず復帰の行だけ: 対象の J が未完了なので go でなく insufficient_data
    write_arms(skip_j=True)
    out_skip = tmp_path / "out_skip"
    assert run(out_skip) == 0
    summary = read_summary(out_skip)
    assert _sub(summary, "conditions", "freeze_match", "status") == "pass"
    assert summary["decision"] == "insufficient_data"


def test_partial_no_key_held_out_is_not_blocked_access(tmp_path: Path) -> None:
    # blocked_access は全適格ケースに記録があり、ok が 0 件で失敗がすべてアクセスの種類のときだけ。
    # キー無しの collect が途中で止まり、一部のケースだけに not_sent(no_key) があり残りに記録が無い
    # ときは、収集の途中（比較未成立）であり、アクセスの不足とは分類しない（分類の誤りは表に出ない）。
    ids = [f"case-K{i:02d}" for i in range(1, 31)]
    four = ["supports", "contradicts", "not_addressed", "insufficient_context"]
    labels = [four[i % 4] for i in range(len(ids))]
    root = write_dataset(
        tmp_path / "ds", states=_held_out_rows(ids), gold=_gold(ids, labels), threshold=_CALIBRATED_THRESHOLD
    )
    recs: list[dict[str, object]] = []
    for cid in ids[:5]:
        rec = sent_record(root, cid)
        rec.update(status="not_sent", not_sent_reason="no_key", outcome=None)
        recs.append(rec)
    resp = tmp_path / "responses.jsonl"
    _write_jsonl(resp, recs)
    out = tmp_path / "out"
    assert run_default(root, resp, out, freeze=write_freeze(root, tmp_path)) == 0
    assert read_summary(out)["decision"] == "insufficient_data"
