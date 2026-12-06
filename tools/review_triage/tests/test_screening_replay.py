import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from tools.review_triage.models import API_ENDPOINT, HttpRequest, HttpResponse
from tools.review_triage.screening import Case

# 新しいモジュールの import は各テストの本体に置く（実装の前でも収集でき、本体で失敗する）

REPO_ROOT = Path(__file__).resolve().parents[3]
REVIEW_FINDINGS = REPO_ROOT / ".agents" / "scripts" / "review_findings.py"
API_KEY = {"TYPESAFE_API_KEY": "test-key"}

BEFORE = ["import os", "retry_count = 3", *[f"# line {n}" for n in range(3, 40)], "# tail", "# end"]
AFTER = ["import os", "retry_limit = 3", *[f"# line {n}" for n in range(3, 40)], "# tail changed", "# end"]


class _Transport:
    """呼ばれた回数を数え、決まった status を返す（外部へ通信しない）。"""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.calls = 0

    def send(self, request: HttpRequest) -> HttpResponse:
        self.calls += 1
        return HttpResponse(
            status=self.status,
            headers={"content-type": "application/json"},
            body=b'{"error": "server"}',
            final_url=API_ENDPOINT,
        )


def _definition(tmp_path: Path, *, calibration_positive: int = 0, threshold: float = 0.2) -> Path:
    text = f"""
format_version = 1
candidate_id = "fix_check_doc"
candidate_version = 1
skipped_work = "修正の確認で、条件を述べる文書の候補を LLM が読む作業"
truth_source = "existing_records"
threshold = {threshold}
evaluation = "held-out の正例・負例で、省いた件数と見逃しを数える"
acceptance = "見逃し 0 件"

[question]
instructions = "この候補の文書を読む必要がありますか。"

[required.calibration]
positive = {calibration_positive}
negative = 0

[required.held_out]
positive = 0
negative = 0
"""
    path = tmp_path / f"candidate-{calibration_positive}-{threshold}.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit(root: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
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
        message,
    )
    return _git(root, "rev-parse", "HEAD")


def _repository(root: Path) -> tuple[Path, str, str, str]:
    """合成の Git リポジトリ。commit の SHA がほかのリポジトリと重ならないよう、メッセージにディレクトリ名を入れる。"""
    root.mkdir()
    _git(root, "init", "-q")
    readme = "# 設定\n\n`retry_limit` は再試行の上限である。\n"
    start = _commit(root, {"app.py": "\n".join(BEFORE) + "\n", "README.md": readme}, f"start {root.name}")
    end = _commit(root, {"app.py": "\n".join(AFTER) + "\n"}, f"fix {root.name}")
    end2 = _commit(root, {"note.txt": "x\n"}, f"again {root.name}")
    return root, start, end, end2


def _record(review: Path, root: Path, start: str, end: str, result: str, repository: str, number: int) -> None:
    """``review_findings.py statement-candidates`` で候補ファイルを作り、判定ファイルを組み立てる。"""
    verified = review / "verified"
    verified.mkdir(parents=True, exist_ok=True)
    candidates_path = verified / f"{end[:12]}.statement-candidates.json"
    subprocess.run(
        [
            sys.executable,
            str(REVIEW_FINDINGS),
            "statement-candidates",
            "--root",
            str(root),
            "--from",
            start,
            "--to",
            end,
            "--output",
            str(candidates_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    ids = [item["id"] for item in json.loads(candidates_path.read_text(encoding="utf-8"))["candidates"]]
    fix_check = {
        "schema": "review-findings/v2",
        "pr": {"repository": repository, "number": number},
        "fix_check": {"from": start, "to": end, "fix_evidence": "evidence"},
        "findings": [{"basis": "evidence"}],
        "statement_candidates": {
            "file": candidates_path.name,
            "judgments": [{"ids": ids, "result": result, "basis": "evidence"}],
        },
    }
    (verified / f"{end[:12]}.fix-check.json").write_text(json.dumps(fix_check), encoding="utf-8")


def _reviews(tmp_path: Path) -> tuple[list[Path], list[str]]:
    """2 つのリポジトリ・2 つの PR・同じ PR の 2 つの SHA・表記違い・unchecked・欠けた記録・checkout の無い記録。"""
    example, start, end, end2 = _repository(tmp_path / "example")
    lib, lib_start, lib_end, _ = _repository(tmp_path / "lib")
    first, second = tmp_path / "review-1", tmp_path / "review-2"
    _record(first, example, start, end, "inconsistent", "octo/example", 1)
    _record(first, example, start, end2, "unrelated", "Octo/Example", 1)
    _record(second, example, start, end, "unchecked", "octo/example", 3)
    _record(second, example, start, end2, "unrelated", "octo/example", 3)
    _record(second, lib, lib_start, lib_end, "inconsistent", "other/lib", 4)
    (second / "verified" / f"{'a' * 12}.fix-check.json").write_text("{}", encoding="utf-8")
    return [first, second], [f"octo/example={example}"]


def _prepare(
    main: Callable[[list[str]], int],
    tmp_path: Path,
    definition: Path,
    reviews: list[Path],
    checkouts: list[str],
    name: str = "out",
) -> Path:
    out = tmp_path / name
    argv = ["prepare", "--definition", str(definition), "--output-dir", str(out)]
    for review in reviews:
        argv += ["--review-dir", str(review)]
    for checkout in checkouts:
        argv += ["--checkout", checkout]
    assert main(argv) == 0
    return out


def _lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_same_pr_stays_in_one_split_regardless_of_input_order(tmp_path: Path) -> None:
    from tools.review_triage.screening_replay import main

    reviews, checkouts = _reviews(tmp_path)
    definition = _definition(tmp_path)

    forward = _prepare(main, tmp_path, definition, reviews, checkouts, "forward")
    backward = _prepare(main, tmp_path, definition, reviews[::-1], checkouts, "backward")

    assert (forward / "split.json").read_text(encoding="utf-8") == (backward / "split.json").read_text(
        encoding="utf-8"
    )
    splits: dict[tuple[str, int], set[str]] = {}
    shas: dict[tuple[str, int], set[str]] = {}
    for item in _lines(forward / "cases.jsonl"):
        source = Case.model_validate(item["case"]).source
        key = (source.repository.casefold(), source.pr)
        splits.setdefault(key, set()).add(str(item["split"]))
        shas.setdefault(key, set()).add(source.sha)
    assert len(shas[("octo/example", 1)]) == 2  # 同じ PR の 2 つの SHA（表記違いを含む）が変換されている
    assert all(len(found) == 1 for found in splits.values())
    # checkout を渡さないリポジトリの記録は、黙って落とさず「入力不足」として残る
    assert any(item["kind"] == "insufficient_input" for item in _lines(forward / "unconverted.jsonl"))


def test_held_out_is_not_sent_when_definition_changed_after_freeze(tmp_path: Path) -> None:
    from tools.review_triage.screening_replay import main

    reviews, checkouts = _reviews(tmp_path)
    definition = _definition(tmp_path)
    out = _prepare(main, tmp_path, definition, reviews, checkouts)
    assert main(["freeze", "--definition", str(definition), "--output-dir", str(out)]) == 0
    assert (out / "freeze.json").exists()
    transport = _Transport()

    code = main(
        [
            "replay",
            "--definition",
            str(_definition(tmp_path, threshold=0.5)),
            "--output-dir",
            str(out),
            "--split",
            "held_out",
            "--send",
            "live",
        ],
        environ=API_KEY,
        transport=transport,
    )

    assert code != 0
    assert transport.calls == 0
    assert not (out / "results-held_out.jsonl").exists()


def test_failed_transport_is_not_saved_as_sent(tmp_path: Path) -> None:
    from tools.review_triage.screening_replay import main

    reviews, checkouts = _reviews(tmp_path)
    definition = _definition(tmp_path)
    out = _prepare(main, tmp_path, definition, reviews, checkouts)
    transport = _Transport(status=500)

    code = main(
        [
            "replay",
            "--definition",
            str(definition),
            "--output-dir",
            str(out),
            "--split",
            "calibration",
            "--send",
            "live",
        ],
        environ=API_KEY,
        transport=transport,
    )

    assert code == 0
    assert transport.calls > 0
    records = _lines(out / "results-calibration.jsonl")
    assert records and all(record["state"] != "sent" for record in records)
    assert any(record["state"] == "failed" for record in records)


def test_unknown_truths_are_not_counted_and_nothing_is_sent(tmp_path: Path) -> None:
    from tools.review_triage.screening_replay import main

    reviews, checkouts = _reviews(tmp_path)
    # calibration の正例は unchecked（正解不明）だけ。数えなければ件数が足りない
    definition = _definition(tmp_path, calibration_positive=1)
    out = _prepare(main, tmp_path, definition, reviews, checkouts)
    transport = _Transport()

    code = main(
        ["replay", "--definition", str(definition), "--output-dir", str(out), "--split", "held_out", "--send", "live"],
        environ=API_KEY,
        transport=transport,
    )

    assert code == 0
    assert transport.calls == 0
    eligibility = json.loads((out / "eligibility-held_out.json").read_text(encoding="utf-8"))
    assert eligibility["verdict"] == "awaiting_data"
    records = _lines(out / "results-held_out.jsonl")
    assert records and all(record["state"] == "not_sent" for record in records)
