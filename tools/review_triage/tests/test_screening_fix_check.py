import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

# 新しいモジュールの import は各テストの本体に置く（実装の前でも収集でき、本体で失敗する）
if TYPE_CHECKING:
    from tools.review_triage.screening import CandidateDefinition

REPO_ROOT = Path(__file__).resolve().parents[3]
REVIEW_FINDINGS = REPO_ROOT / ".agents" / "scripts" / "review_findings.py"
MARK = "JUDGMENT-ONLY-MARK"

DEFINITION = """
format_version = 1
candidate_id = "fix_check_doc"
candidate_version = 1
skipped_work = "修正の確認で、条件を述べる文書の候補を LLM が読む作業"
truth_source = "existing_records"
threshold = 0.2
evaluation = "held-out の正例・負例で、省いた件数と見逃しを数える"
acceptance = "見逃し 0 件"

[question]
instructions = "この候補の文書を読む必要がありますか。"

[required.calibration]
positive = 2
negative = 2

[required.held_out]
positive = 3
negative = 3
"""

# 2 行目と 40 行目を変える。hunk は 2 つに分かれる（-U3）
BEFORE = ["import os", "retry_count = 3", *[f"# line {n}" for n in range(3, 40)], "# tail", "# end"]
AFTER = ["import os", "retry_limit = 3", *[f"# line {n}" for n in range(3, 40)], "# tail changed", "# end"]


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


def _repository(tmp_path: Path) -> tuple[Path, str, str, str]:
    """合成の Git リポジトリ。from..to と、別の to（to2）を作る。"""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    readme = "# 設定\n\n`retry_limit` は再試行の上限である。\n"
    start = _commit(root, {"app.py": "\n".join(BEFORE) + "\n", "README.md": readme}, "start")
    end = _commit(root, {"app.py": "\n".join(AFTER) + "\n"}, "fix")
    end2 = _commit(root, {"note.txt": "x\n"}, "again")
    return root, start, end, end2


def _record(
    tmp_path: Path, root: Path, review: str, start: str, end: str, result: str, *, fix_from: str | None = None
) -> tuple[Path, Path]:
    """``review_findings.py statement-candidates`` で候補ファイルを作り、判定ファイルを組み立てる。"""
    verified = tmp_path / review / "verified"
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
        "pr": {"repository": "octo/example", "number": 7},
        "fix_check": {"from": fix_from or start, "to": end, "fix_evidence": MARK},
        "findings": [{"basis": MARK}],
        "statement_candidates": {
            "file": candidates_path.name,
            "judgments": [{"ids": ids, "result": result, "basis": MARK}],
        },
    }
    fix_check_path = verified / f"{end[:12]}.fix-check.json"
    fix_check_path.write_text(json.dumps(fix_check, ensure_ascii=False), encoding="utf-8")
    return candidates_path, fix_check_path


def _definition(tmp_path: Path) -> CandidateDefinition:
    from tools.review_triage.screening import load_definition

    path = tmp_path / "candidate.toml"
    path.write_text(DEFINITION, encoding="utf-8")
    return load_definition(path)


def test_state_has_no_judgment_content(tmp_path: Path) -> None:
    from tools.review_triage.screening_fix_check import convert_review_dir

    root, start, end, _ = _repository(tmp_path)
    _record(tmp_path, root, "review", start, end, "inconsistent")

    conversion = convert_review_dir(_definition(tmp_path), tmp_path / "review", root)

    assert conversion.cases and not conversion.unconverted
    for case in conversion.cases:
        assert MARK not in json.dumps(case.model_dump(mode="json"), ensure_ascii=False)


def test_same_candidate_id_gets_its_own_record_truth(tmp_path: Path) -> None:
    from tools.review_triage.screening import Truth
    from tools.review_triage.screening_fix_check import convert_review_dir

    root, start, end, end2 = _repository(tmp_path)
    _record(tmp_path, root, "review", start, end, "consistent")
    _record(tmp_path, root, "review", start, end2, "unchecked")

    conversion = convert_review_dir(_definition(tmp_path), tmp_path / "review", root)

    truths = {truth.case_id: truth.truth for truth in conversion.truths}
    assert truths == {
        f"octo/example#7@{end}:S-1": Truth.NEEDED,
        f"octo/example#7@{end2}:S-1": Truth.UNKNOWN,
    }


def test_sha_mismatch_is_unusable(tmp_path: Path) -> None:
    from tools.review_triage.screening_fix_check import UnconvertedKind, convert_record

    root, start, end, end2 = _repository(tmp_path)
    candidates_path, fix_check_path = _record(tmp_path, root, "review", start, end, "consistent", fix_from=end2)

    conversion = convert_record(_definition(tmp_path), candidates_path, fix_check_path, root)

    assert conversion.cases == () and conversion.truths == ()
    assert [item.kind for item in conversion.unconverted] == [UnconvertedKind.UNUSABLE]
    assert conversion.unconverted[0].candidate_count == 1


def test_diff_excerpt_keeps_only_origin_hunks(tmp_path: Path) -> None:
    from tools.review_triage.screening_fix_check import convert_review_dir

    root, start, end, _ = _repository(tmp_path)
    _record(tmp_path, root, "review", start, end, "consistent")

    conversion = convert_review_dir(_definition(tmp_path), tmp_path / "review", root)

    [case] = conversion.cases
    assert "+retry_limit = 3" in case.state["diff"]
    assert "tail changed" not in case.state["diff"]
