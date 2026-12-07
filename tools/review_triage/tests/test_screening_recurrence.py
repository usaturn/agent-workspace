import hashlib
import json
import shutil
import subprocess
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

# 新しいモジュールの import は各テストの本体に置く（実装の前でも収集でき、本体で失敗する）

REPOSITORY = "Owner/Repo"
PR = 7
FIXES = "fixes_pushed"
NO_FIX = "no_fix_needed"


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def _new_repo(root: Path) -> Path:
    root.mkdir()
    _git(root, "init", "-q")
    _commit(root, "README.md")
    return root


def _commit(root: Path, name: str) -> str:
    path = root / name
    path.write_text((path.read_text(encoding="utf-8") if path.exists() else "") + "x\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(
        root,
        "-c",
        "commit.gpgsign=false",
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "-m",
        f"change {name}",
    )
    return _git(root, "rev-parse", "HEAD")


def _definition(tmp_path: Path) -> Path:
    path = tmp_path / "candidate.toml"
    path.write_text(
        """
format_version = 1
candidate_id = "recurrence_next_fix"
candidate_version = 1
skipped_work = "次のサイクルで修正が要るかを LLM が先に調べる作業"
truth_source = "existing_records"
threshold = 0.5
evaluation = "held-out の正例・負例で前倒し候補率と取りこぼしを数える"
acceptance = "取りこぼし 0 件"

[question]
instructions = "次のレビューのサイクルでも修正が必要になりますか。"

[required.calibration]
positive = 0
negative = 0

[required.held_out]
positive = 0
negative = 0
""",
        encoding="utf-8",
    )
    return path


def _write_verified(review_dir: Path, head: str, files: list[str]) -> dict[str, str]:
    findings = [
        {
            "id": f"F{i}",
            "verdict": "confirmed",
            "property": "説明の 1 行目\n```python\nx = 1\n```",
            "locations": [f"`{name}:3-4`"],
        }
        for i, name in enumerate(files)
    ]
    data = {
        "schema": "review-findings/v2",
        "kind": "verified",
        "mode": "cycle",
        "reviewed_head": head,
        "pr": {"repository": REPOSITORY, "number": PR},
        "findings": findings,
    }
    path = review_dir / "verified" / f"{head[:12]}-{uuid.uuid4().hex}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    path.write_bytes(raw)
    return {"verified_file": str(path), "verified_sha256": hashlib.sha256(raw).hexdigest()}


def _write_run(review_dir: Path, repo: Path, run_id: str, cycles: Sequence[tuple[list[str], str | None, str]]) -> Path:
    """cycles の各要素は (指摘のファイル, 修正で触るファイル, outcome)。修正のたびに repo に 1 commit 足す。"""
    run_dir = review_dir / "loop" / run_id
    run_dir.mkdir(parents=True)
    run = {"schema": "pr-review-fix-loop/v1", "run_id": run_id, "pr": {"repository": REPOSITORY, "number": PR}}
    (run_dir / "run.json").write_text(json.dumps(run), encoding="utf-8")
    for n, (files, fix_file, outcome) in enumerate(cycles, start=1):
        head = _git(repo, "rev-parse", "HEAD")
        commit = _commit(repo, fix_file) if fix_file is not None else None
        planning = {
            "outcome": outcome,
            "commit": commit,
            "pushed_sha": commit,
            **_write_verified(review_dir, head, files),
        }
        cycle = {
            "schema": "pr-review-fix-loop/v1",
            "run_id": run_id,
            "cycle": n,
            "state": "ended",
            "head": head,
            "planning": planning,
        }
        (run_dir / f"cycle-{n}.json").write_text(json.dumps(cycle), encoding="utf-8")
    return run_dir


def _set_outcome(cycle_file: Path, outcome: str) -> None:
    data = json.loads(cycle_file.read_text(encoding="utf-8"))
    data["planning"]["outcome"] = outcome
    data["planning"]["commit"] = None
    data["planning"]["pushed_sha"] = None
    cycle_file.write_text(json.dumps(data), encoding="utf-8")


def _prepare(main: Callable[[Sequence[str]], int], tmp_path: Path, name: str, repo: Path, *review_dirs: Path) -> Path:
    out = tmp_path / name
    argv = ["prepare", "--definition", str(_definition(tmp_path)), "--output-dir", str(out)]
    for review_dir in review_dirs:
        argv += ["--review-dir", str(review_dir)]
    argv += ["--checkout", f"{REPOSITORY.lower()}={repo}"]
    assert main(argv) == 0
    return out


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _by_id(out: Path, kind: str) -> dict[str, dict[str, Any]]:
    return {line[kind]["case_id"]: line for line in _lines(out / f"{kind}s.jsonl")}


def _baseline(out: Path) -> dict[str, Any]:
    return json.loads((out / "recurrence-baseline.json").read_text(encoding="utf-8"))


def test_next_cycle_changes_only_the_truth(tmp_path: Path) -> None:
    from tools.review_triage.screening_recurrence import main

    repo = _new_repo(tmp_path / "repo")
    review_dir = tmp_path / "reviews" / "pr7"
    run_dir = _write_run(
        review_dir, repo, "a" * 32, [(["a.py"], "a.py", FIXES), (["b.py"], "a.py", FIXES), (["c.py"], "c.py", FIXES)]
    )
    case_id = f"{REPOSITORY}#{PR}/{'a' * 32}/cycle-2"

    needed = _prepare(main, tmp_path, "out-needed", repo, review_dir)
    _set_outcome(run_dir / "cycle-3.json", NO_FIX)
    not_needed = _prepare(main, tmp_path, "out-not-needed", repo, review_dir)
    (run_dir / "cycle-3.json").unlink()
    missing = _prepare(main, tmp_path, "out-missing", repo, review_dir)

    cases = [_by_id(out, "case")[case_id]["case"] for out in (needed, not_needed, missing)]
    assert cases[0] == cases[1] == cases[2]
    truths = [_by_id(out, "truth")[case_id]["truth"]["truth"] for out in (needed, not_needed, missing)]
    assert truths == ["needed", "not_needed", "unknown"]

    split = _by_id(missing, "case")[case_id]["split"]
    summary = _baseline(missing)["splits"][split]
    assert (summary["cases"], summary["truth_unknown"], summary["n"], summary["tn"]) == (1, 1, 0, 0)
    assert summary["candidate_rate"]["value"] is None
    assert summary["candidate_rate"]["unevaluated_reason"] is not None


def test_runs_cycles_and_repeated_inputs_are_counted_once(tmp_path: Path) -> None:
    from tools.review_triage.screening_recurrence import main

    repo = _new_repo(tmp_path / "repo")
    review_dir = tmp_path / "reviews" / "pr7"
    three = [(["a.py"], "a.py", FIXES), (["b.py"], "a.py", FIXES), (["c.py"], "c.py", FIXES)]
    _write_run(review_dir, repo, "a" * 32, three)
    _write_run(review_dir, repo, "b" * 32, three)

    twice = _prepare(main, tmp_path, "out-twice", repo, review_dir, review_dir)
    lines = _by_id(twice, "case")
    assert len(lines) == 4
    assert len({line["split"] for line in lines.values()}) == 1

    copy = tmp_path / "copy" / "pr7"
    shutil.copytree(review_dir, copy)
    identical = _prepare(main, tmp_path, "out-identical", repo, review_dir, copy)
    assert set(_by_id(identical, "case")) == set(lines)

    _set_outcome(copy / "loop" / ("a" * 32) / "cycle-3.json", NO_FIX)
    conflicting = _prepare(main, tmp_path, "out-conflicting", repo, review_dir, copy)
    kept = set(_by_id(conflicting, "case"))
    assert kept == set(lines) - {f"{REPOSITORY}#{PR}/{'a' * 32}/cycle-2"}
    assert set(_by_id(conflicting, "truth")) == kept
    assert _baseline(conflicting)["excluded"]["conflicting_duplicate_cases"] == 1


def test_confusion_counts_and_insufficient_input(tmp_path: Path) -> None:
    from tools.review_triage.screening_recurrence import main

    repo = _new_repo(tmp_path / "repo")
    review_dir = tmp_path / "reviews" / "pr7"
    # TP（重なり → 次も修正）と TN（重なりなし → 次は修正不要）
    _write_run(
        review_dir,
        repo,
        "a" * 32,
        [(["a.py"], "a.py", FIXES), (["b.py"], "a.py", FIXES), (["c.py"], "c.py", FIXES), ([], None, NO_FIX)],
    )
    # FP（重なり → 次は修正不要）
    _write_run(review_dir, repo, "b" * 32, [(["a.py"], "d.py", FIXES), (["e.py"], "a.py", FIXES), ([], None, NO_FIX)])
    # FN（重なりなし → 次も修正）と、次のサイクルが無い正解不明
    _write_run(
        review_dir, repo, "c" * 32, [(["a.py"], "f.py", FIXES), (["g.py"], "z.py", FIXES), (["h.py"], "h.py", FIXES)]
    )
    # 入力不足: 1 サイクル目の確認済み一覧が保存したハッシュと一致しない
    run_d = _write_run(review_dir, repo, "d" * 32, [(["a.py"], "a.py", FIXES), (["a.py"], "a.py", FIXES)])
    first = json.loads((run_d / "cycle-1.json").read_text(encoding="utf-8"))
    Path(first["planning"]["verified_file"]).write_text("{}", encoding="utf-8")
    insufficient_head = json.loads((run_d / "cycle-2.json").read_text(encoding="utf-8"))["head"]

    out = _prepare(main, tmp_path, "out", repo, review_dir)

    lines = _by_id(out, "case")
    assert f"{REPOSITORY}#{PR}/{'d' * 32}/cycle-2" not in lines
    (split,) = {line["split"] for line in lines.values()}
    summary = _baseline(out)["splits"][split]
    counts = {key: summary[key] for key in ("cases", "truth_unknown", "n", "tp", "fp", "fn", "tn", "missed")}
    assert counts == {"cases": 5, "truth_unknown": 1, "n": 4, "tp": 1, "fp": 1, "fn": 1, "tn": 1, "missed": 1}
    assert (summary["candidate_rate"]["numerator"], summary["candidate_rate"]["denominator"]) == (2, 4)
    assert (summary["precision"]["numerator"], summary["precision"]["denominator"]) == (1, 2)

    (unconverted,) = _lines(out / "unconverted.jsonl")
    assert (unconverted["kind"], unconverted["head12"]) == ("insufficient_input", insufficient_head[:12])
    assert sum(_baseline(out)["excluded"]["unconverted"].values()) == 1
