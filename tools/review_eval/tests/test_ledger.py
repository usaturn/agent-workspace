"""確認待ち台帳: 確認なしの適格化、露出した系列の held-out、並行の追記の取りこぼしを確かめる。

候補は、収集で観測させた v2 の候補一覧から `sync` で作る（実際の経路）。正解は packet.export と answer.import の
op を台帳へ直接追記して与える（packet の書き出しの経路は Task 8）。
"""

import json
import multiprocessing
from pathlib import Path

import pytest

from tools.review_eval.capture import collect
from tools.review_eval.ledger import Label, Ledger, LedgerError, new_id
from tools.review_eval.store import Store
from tools.test_support.review_eval import append_times_worker, write_collection_config, write_projects_toml

pytest_plugins = ("tools.test_support.plugin",)
pytestmark = pytest.mark.usefixtures("outside_runner")

REPOS = ("usaturn/alpha", "usaturn/beta")
HEAD = "9" * 40
BASE = "8" * 40
CURATOR = "curator"
RUNTIME = "claude-code"


def _candidates_document(repository: str, number: int) -> bytes:
    document = {
        "schema": "review-findings/v2",
        "kind": "candidates",
        "source": "reviewer",
        "pr": {"repository": repository, "number": number},
        "reviewed_head": HEAD,
        "base": BASE,
        "reviewer": {"model": "claude-opus-5-5", "runtime": RUNTIME, "review_file": "claude-opus-5-5.md"},
        "findings": [
            {
                "id": "M-1",
                "severity": "Medium",
                "title": "オフセット付きの日時を UTC として読む\n2 つ目の主張: 書き出しも同じ",
                "locations": ["src/schedule/importer.py:41"],
                "detected_head": HEAD[:12],
            }
        ],
        "unverified_candidates": [],
    }
    return json.dumps(document, ensure_ascii=False, indent=2).encode()


def _setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ledger:
    """alpha の #5・#6 と beta の #5（同じ番号の別 repo）の候補一覧を収集し、台帳に候補として登録する。"""
    root = tmp_path / "workspace"
    write_projects_toml(root, REPOS)
    store = Store.init(tmp_path / "store")
    config = write_collection_config(tmp_path / "review-eval.toml", store=store.root, workspace_root=root, repos=REPOS)
    monkeypatch.setenv("REVIEW_EVAL_CONFIG", str(config))
    for repository, number in (("usaturn/alpha", 5), ("usaturn/alpha", 6), ("usaturn/beta", 5)):
        review_dir = root / "reviews" / repository / f"#{number}-feat"
        findings = review_dir / "findings" / f"claude-opus-5-5-{HEAD[:12]}.json"
        findings.parent.mkdir(parents=True)
        findings.write_bytes(_candidates_document(repository, number))
        collect(route="pr-review", event="complete", review_dir=review_dir, files=[findings])
    ledger = Ledger(store, lock_timeout=10)
    assert ledger.sync(by=CURATOR) == 3
    assert ledger.sync(by=CURATOR) == 0
    return ledger


def _claim(ledger: Ledger, repository: str, pr: int) -> str:
    (candidate,) = [c for c in ledger.state().candidates.values() if c.repository == repository and c.pr == pr]
    ledger.append(
        {"op": "candidate.status", "candidate_id": candidate.candidate_id, "status": "selected", "reason": "日時"},
        by=CURATOR,
    )
    claim_id = new_id()
    state = {
        "claim": "オフセット付きの日時を UTC として読む",
        "diff": "-    return parse(value)\n+    return parse(value).astimezone(UTC)\n",
        "evidence": [
            {"at": "before", "path": "src/a.py", "start_line": 40, "end_line": 41, "text": "return parse(value)"},
            {"at": "after", "path": "src/a.py", "start_line": 40, "end_line": 41, "text": "astimezone(UTC)"},
        ],
    }
    ledger.append(
        {
            "op": "claim.create",
            "claim_id": claim_id,
            "candidates": [candidate.candidate_id],
            "target": {"before_sha": BASE, "after_sha": HEAD},
            "language": "ja",
            "state": state,
        },
        by=CURATOR,
    )
    return claim_id


def _permit(ledger: Ledger, subject: str) -> None:
    for scope, runtime in (("local_use", None), ("runtime_presentation", RUNTIME)):
        ledger.append(
            {"op": "permission.set", "subject": subject, "scope": scope, "runtime": runtime, "grant": True},
            by=CURATOR,
        )


def _export(ledger: Ledger, claim_id: str, role: str, worker: str) -> tuple[str, str]:
    """1 件の主張の packet を書き出したことにする（packet の書き出しの経路は Task 8）。(packet_id, item_id) を返す。"""
    claim = ledger.state().claims[claim_id]
    packet_id, item_id = new_id(), new_id()
    item = {"item_id": item_id, "claim_id": claim_id, "revision": claim.revision, "state_sha256": claim.state_sha256}
    packet = {"op": "packet.export", "packet_id": packet_id, "role": role, "worker": worker, "runtime": RUNTIME}
    ledger.append({**packet, "items": [item]}, by=CURATOR)
    return packet_id, item_id


def _answer(ledger: Ledger, exported: tuple[str, str], worker: str, label: Label) -> None:
    packet_id, item_id = exported
    answer: dict[str, object] = {
        "item_id": item_id,
        "label": label,
        "rationale": "同じ SHA で確かめた",
        "evidence_refs": [],
    }
    ledger.append({"op": "answer.import", "packet_id": packet_id, "worker": worker, "answers": [answer]}, by=CURATOR)


def _agreeing_gold(ledger: Ledger, claim_id: str, label: Label) -> None:
    """G1・G2 の packet を書き出したことにし、同じラベルの回答を取り込む。"""
    for role, worker in (("g1", "gold-1"), ("g2", "gold-2")):
        _answer(ledger, _export(ledger, claim_id, role, worker), worker, label)


def test_claim_is_not_eligible_until_claim_and_family_are_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _setup(tmp_path, monkeypatch)
    claim_id = _claim(ledger, "usaturn/alpha", 5)
    _permit(ledger, "repo:usaturn/alpha")
    ledger.append({"op": "split.assign", "claim_id": claim_id, "split": "calibration", "reason": "pilot"}, by=CURATOR)
    with pytest.raises(LedgerError):
        _agreeing_gold(ledger, claim_id, "supports")
    assert ledger.state().eligibility(claim_id)[0] is False

    ledger.append({"op": "claim.confirm", "claim_id": claim_id}, by=CURATOR)
    _export(ledger, claim_id, "evaluator", "zed")
    with pytest.raises(LedgerError):
        _export(ledger, claim_id, "g1", "zed")
    spare = _export(ledger, claim_id, "g1", "gold-3")
    _agreeing_gold(ledger, claim_id, "supports")
    with pytest.raises(LedgerError):
        _answer(ledger, spare, "gold-3", "contradicts")
    state = ledger.state()
    assert state.gold_complete(claim_id) == "supports"
    assert state.eligibility(claim_id)[0] is False

    ledger.append({"op": "family.confirm", "claim_id": claim_id}, by=CURATOR)
    assert ledger.state().eligibility(claim_id) == (True, [])

    other = _claim(ledger, "usaturn/alpha", 6)
    ledger.append({"op": "relation.add", "left": claim_id, "right": other, "relation": "near_duplicate"}, by=CURATOR)
    state = ledger.state()
    assert state.family_of(claim_id).members == tuple(sorted((claim_id, other)))
    assert state.family_of(claim_id).confirmed is False
    assert state.eligibility(claim_id)[0] is False


def test_exposed_family_cannot_be_held_out_and_cross_repo_relation_joins_family(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _setup(tmp_path, monkeypatch)
    alpha = _claim(ledger, "usaturn/alpha", 5)
    beta = _claim(ledger, "usaturn/beta", 5)
    assert ledger.state().family_of(alpha).members == (alpha,)
    ledger.append({"op": "relation.add", "left": alpha, "right": beta, "relation": "same_defect"}, by=CURATOR)
    assert ledger.state().family_of(beta).members == tuple(sorted((alpha, beta)))
    ledger.append({"op": "family.confirm", "claim_id": alpha}, by=CURATOR)
    ledger.append({"op": "exposure.add", "claim_id": beta, "who": "tuner", "kind": "pilot"}, by=CURATOR)
    with pytest.raises(LedgerError):
        ledger.append({"op": "split.assign", "claim_id": alpha, "split": "held_out", "reason": "未知"}, by=CURATOR)
    assert ledger.state().family_of(alpha).split is None

    held = _claim(ledger, "usaturn/alpha", 6)
    _permit(ledger, "repo:usaturn/alpha")
    ledger.append({"op": "claim.confirm", "claim_id": held}, by=CURATOR)
    _agreeing_gold(ledger, held, "contradicts")
    ledger.append({"op": "family.confirm", "claim_id": held}, by=CURATOR)
    ledger.append({"op": "split.assign", "claim_id": held, "split": "held_out", "reason": "未知"}, by=CURATOR)
    assert ledger.state().eligibility(held) == (True, [])
    ledger.append({"op": "exposure.add", "claim_id": held, "who": "tuner", "kind": "tuning"}, by=CURATOR)
    state = ledger.state()
    assert state.family_of(held).held_out_invalidated is True
    assert state.eligibility(held)[0] is False


def test_concurrent_appends_keep_every_operation(tmp_path: Path) -> None:
    store = Store.init(tmp_path / "store")
    context = multiprocessing.get_context("spawn")
    with context.Pool(4) as pool:
        results = pool.starmap(append_times_worker, [(str(store.root), f"worker-{n}", 20) for n in range(4)])
    lines = (store.root / "ledger" / "journal.jsonl").read_bytes().splitlines()
    seqs = sorted(json.loads(line)["seq"] for line in lines)
    assert seqs == list(range(1, 81))
    assert sorted(seq for returned in results for seq in returned) == seqs
    assert Ledger(store, lock_timeout=10).state().last_seq == 80
