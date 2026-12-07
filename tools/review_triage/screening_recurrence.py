"""レビュー修正ループの記録から「次のサイクルも修正するか」のケースと、ファイル重なり規則の基準線を作る（通信しない）。

使い方と出力の説明は ``screening-recurrence.rst`` にある。
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from pydantic import ValidationError

from tools.review_triage.cli import location_refs
from tools.review_triage.screening import (
    CandidateDefinition,
    Case,
    CaseCounts,
    CaseSource,
    CaseTruth,
    Prediction,
    Split,
    Truth,
    definition_ref,
    judge_eligibility,
    load_definition,
)
from tools.review_triage.screening_fix_check import Unconverted, UnconvertedKind

EXIT_OK = 0
EXIT_USAGE = 2
SPLIT_METHOD = "sha256-prefix/v1"
BASELINE_FORMAT = "screening-recurrence-baseline/v1"
RULE = "previous-finding-files-overlap/v1"

_SPLIT_SALT = "screening-replay/split/v1\0"
_LOOP_SCHEMA = "pr-review-fix-loop/v1"
_VERIFIED_SCHEMAS = ("review-findings/v1", "review-findings/v2")
_RUN_ID = re.compile(r"[0-9a-f]{32}")
_CYCLE_FILE = re.compile(r"cycle-([1-9][0-9]*)\.json")
_SHA = re.compile(r"[0-9a-f]{40}")
_BACKTICK_SPAN = re.compile(r"`([^`\n]+)`")
_EMPTY = "（なし）"


class UsageError(Exception):
    """使い方・入力の誤り（終了コード 2）。"""


class _Insufficient(Exception):
    """ケースを作る入力が欠けている・食い違う。メッセージは集計に使う短い理由。"""


@dataclass(frozen=True)
class _Item:
    split: Split
    case: Case
    truth: CaseTruth
    overlap: tuple[str, ...]
    prediction: Prediction


@dataclass
class _Tally:
    not_target: Counter[str] = field(default_factory=Counter[str])
    unconverted: Counter[str] = field(default_factory=Counter[str])
    unconverted_without_head: int = 0
    runs_without_run_json: int = 0
    unreadable_records: int = 0
    duplicate_cases: int = 0
    conflicting_duplicate_cases: int = 0


def split_of(repository: str, pr: int) -> Split:
    """PR ごとに決まる分割（``screening-replay.rst`` の式と同じ）。"""
    key = f"{repository.casefold()}#{pr}"
    digest = hashlib.sha256((_SPLIT_SALT + key).encode("utf-8")).hexdigest()
    return Split.CALIBRATION if int(digest[:8], 16) < 2**31 else Split.HELD_OUT


def finding_files(findings: Sequence[Mapping[str, Any]]) -> set[str]:
    """指摘の ``locations`` から指したファイルの集合を返す。行参照の解釈は ``location_refs`` に任せる。"""
    files: set[str] = set()
    for finding in findings:
        previous: str | None = None
        locations = finding.get("locations")
        for location in cast(list[object], locations) if isinstance(locations, list) else []:
            if not isinstance(location, str):
                continue
            refs = location_refs(location if "`" in location else f"`{location}`")
            if refs:
                for ref in refs:
                    path = ref.path or previous
                    if path:
                        files.add(path)
                        previous = path
                continue
            for span in _BACKTICK_SPAN.findall(location) or [location]:
                if span.strip():
                    files.add(span.strip())
    return files


def _object(value: object) -> dict[str, Any] | None:
    return cast(dict[str, Any], value) if isinstance(value, dict) else None


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        return _object(json.loads(path.read_text(encoding="utf-8")))
    except OSError, ValueError:
        return None


def _planning(cycle: Mapping[str, Any]) -> Mapping[str, Any]:
    return _object(cycle.get("planning")) or {}


def _verified_findings(cycle: Mapping[str, Any], repository: str, pr: int, label: str) -> list[dict[str, Any]]:
    planning = _planning(cycle)
    path, expected = planning.get("verified_file"), planning.get("verified_sha256")
    if not isinstance(path, str) or not isinstance(expected, str):
        raise _Insufficient(f"{label}: no verified file")
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise _Insufficient(f"{label}: verified file unreadable") from None
    if hashlib.sha256(raw).hexdigest() != expected:
        raise _Insufficient(f"{label}: verified sha256 mismatch")
    try:
        data = _object(json.loads(raw))
    except ValueError:
        raise _Insufficient(f"{label}: verified file is not JSON") from None
    if (
        data is None
        or data.get("schema") not in _VERIFIED_SCHEMAS
        or data.get("kind") != "verified"
        or data.get("mode") != "cycle"
    ):
        raise _Insufficient(f"{label}: not a verified cycle list")
    if data.get("reviewed_head") != cycle.get("head"):
        raise _Insufficient(f"{label}: reviewed_head differs from the cycle head")
    pr_data = _object(data.get("pr")) or {}
    if str(pr_data.get("repository", "")).casefold() != repository.casefold() or pr_data.get("number") != pr:
        raise _Insufficient(f"{label}: verified list is for another PR")
    raw_findings = data.get("findings")
    findings = (
        [_object(item) for item in cast(list[object], raw_findings)] if isinstance(raw_findings, list) else [None]
    )
    checked = [item for item in findings if item is not None]
    if len(checked) != len(findings):
        raise _Insufficient(f"{label}: findings are not a list of objects")
    return checked


def _fixed_files(checkout: Path, head: str, commit: str) -> list[str]:
    # 呼び出し元の GIT_DIR などで別のリポジトリを読まないよう GIT_ の変数を除く（screening_fix_check と同じ）
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "-C", str(checkout), "diff", "--name-only", "--no-renames", "-z", head, commit, "--"],
        capture_output=True,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        raise _Insufficient("git diff failed")
    return sorted(name for name in result.stdout.decode("utf-8", "surrogateescape").split("\0") if name)


def _truth(case_id: str, next_file: Path, run_id: str, next_cycle: int) -> CaseTruth:
    """正解は厳密な次のサイクルの記録だけから決める。"""
    data = _load_json(next_file)
    if (
        data is None
        or data.get("schema") != _LOOP_SCHEMA
        or data.get("run_id") != run_id
        or data.get("cycle") != next_cycle
    ):
        return CaseTruth(case_id=case_id, truth=Truth.UNKNOWN, reason="next cycle record is missing or unreadable")
    state, outcome = data.get("state"), _planning(data).get("outcome")
    if state == "ended" and outcome == "fixes_pushed":
        return CaseTruth(case_id=case_id, truth=Truth.NEEDED, reason="next cycle pushed fixes")
    if state == "ended" and outcome == "no_fix_needed":
        return CaseTruth(case_id=case_id, truth=Truth.NOT_NEEDED, reason="next cycle needed no fix")
    return CaseTruth(case_id=case_id, truth=Truth.UNKNOWN, reason=f"next cycle state={state} outcome={outcome}")


def _state(findings: Sequence[Mapping[str, Any]], fixed: Sequence[str], previous: Sequence[str]) -> dict[str, str]:
    """サイクル n の時点の入力だけで作る。次のサイクルの記録は受け取らない。"""
    shown = [{key: item.get(key) for key in ("id", "verdict", "locations", "property")} for item in findings]
    return {
        "findings": json.dumps(shown, ensure_ascii=False, indent=2),
        "fixed_files": "\n".join(fixed) or _EMPTY,
        "previous_finding_files": "\n".join(previous) or _EMPTY,
    }


def _cycles(run_dir: Path, run_id: str, tally: _Tally) -> dict[int, dict[str, Any]]:
    cycles: dict[int, dict[str, Any]] = {}
    for path in sorted(run_dir.iterdir()):
        match = _CYCLE_FILE.fullmatch(path.name)
        if match is None:
            continue
        data = _load_json(path)
        n = int(match.group(1))
        if (
            data is None
            or data.get("schema") != _LOOP_SCHEMA
            or data.get("run_id") != run_id
            or data.get("cycle") != n
        ):
            tally.unreadable_records += 1
            continue
        cycles[n] = data
    return cycles


def _convert_run(
    definition: CandidateDefinition,
    review_dir: Path,
    run_dir: Path,
    checkouts: Mapping[str, Path],
    tally: _Tally,
    unconverted: list[Unconverted],
) -> list[_Item]:
    run = _load_json(run_dir / "run.json")
    if run is None:
        if not (run_dir / "run.json").exists():
            tally.runs_without_run_json += 1
        else:
            tally.unreadable_records += 1
        return []
    pr_data = _object(run.get("pr")) or {}
    repository, pr = pr_data.get("repository"), pr_data.get("number")
    run_id = run_dir.name
    if (
        run.get("schema") != _LOOP_SCHEMA
        or run.get("run_id") != run_id
        or not isinstance(repository, str)
        or not isinstance(pr, int)
    ):
        tally.unreadable_records += 1
        return []
    items: list[_Item] = []
    cycles = _cycles(run_dir, run_id, tally)
    for n, cycle in sorted(cycles.items()):
        planning = _planning(cycle)
        if n == 1:
            tally.not_target["first cycle"] += 1
            continue
        if cycle.get("state") != "ended":
            tally.not_target[f"state {cycle.get('state')}"] += 1
            continue
        if planning.get("outcome") != "fixes_pushed":
            tally.not_target[f"outcome {planning.get('outcome')}"] += 1
            continue
        head = cycle.get("head")
        case_id = f"{repository}#{pr}/{run_id}/cycle-{n}"
        try:
            if not isinstance(head, str) or not _SHA.fullmatch(head):
                raise _Insufficient("cycle head is not a SHA")
            findings = _verified_findings(cycle, repository, pr, "cycle")
            previous_cycle = cycles.get(n - 1)
            if previous_cycle is None:
                raise _Insufficient("previous cycle record is missing or unreadable")
            previous_head = previous_cycle.get("head")
            if not isinstance(previous_head, str) or not _SHA.fullmatch(previous_head):
                raise _Insufficient("previous cycle head is not a SHA")
            previous_files = sorted(
                finding_files(_verified_findings(previous_cycle, repository, pr, "previous cycle"))
            )
            commit = planning.get("commit")
            if not isinstance(commit, str) or not _SHA.fullmatch(commit):
                raise _Insufficient("fix commit is missing")
            pushed = planning.get("pushed_sha")
            if pushed is not None and pushed != commit:
                raise _Insufficient("pushed_sha differs from the fix commit")
            checkout = checkouts.get(repository.casefold())
            if checkout is None:
                raise _Insufficient("no checkout for the repository")
            fixed = _fixed_files(checkout, head, commit)
            case = Case(
                case_id=case_id,
                definition=definition_ref(definition),
                source=CaseSource(repository=repository, pr=pr, sha=commit, source_candidate_id=f"{run_id}:{n}"),
                source_group=f"{repository.casefold()}#{pr}",
                state=_state(findings, fixed, previous_files),
                question=definition.question,
            )
        except (_Insufficient, ValidationError) as error:
            reason = str(error) if isinstance(error, _Insufficient) else "record does not fit the case model"
            tally.unconverted[f"{UnconvertedKind.INSUFFICIENT_INPUT}: {reason}"] += 1
            if isinstance(head, str) and _SHA.fullmatch(head):
                unconverted.append(
                    Unconverted(
                        kind=UnconvertedKind.INSUFFICIENT_INPUT,
                        reason=f"{run_id} cycle-{n}: {reason}",
                        review_dir=str(review_dir),
                        head12=head[:12],
                    )
                )
            else:
                tally.unconverted_without_head += 1
            continue
        overlap = tuple(sorted(set(previous_files) & set(fixed)))
        items.append(
            _Item(
                split=split_of(repository, pr),
                case=case,
                truth=_truth(case_id, run_dir / f"cycle-{n + 1}.json", run_id, n + 1),
                overlap=overlap,
                prediction=Prediction.READ if overlap else Prediction.SKIP,
            )
        )
    return items


def _dedupe(items: Sequence[_Item], tally: _Tally) -> list[_Item]:
    """同じ case_id は、内容がすべて同じなら 1 件にまとめ、食い違えばすべて外す。"""
    groups: dict[str, list[_Item]] = {}
    for item in items:
        groups.setdefault(item.case.case_id, []).append(item)
    kept: list[_Item] = []
    for case_id in sorted(groups):
        group = groups[case_id]
        if all(item == group[0] for item in group):
            kept.append(group[0])
            tally.duplicate_cases += len(group) - 1
        else:
            tally.conflicting_duplicate_cases += 1
    return kept


def _rate(numerator: int, denominator: int, reason: str) -> dict[str, Any]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
        "unevaluated_reason": None if denominator else reason,
    }


def _summary(items: Sequence[_Item]) -> dict[str, Any]:
    known = [item for item in items if item.truth.truth is not Truth.UNKNOWN]

    def count(prediction: Prediction, truth: Truth) -> int:
        return sum(1 for item in known if item.prediction is prediction and item.truth.truth is truth)

    tp, fp = count(Prediction.READ, Truth.NEEDED), count(Prediction.READ, Truth.NOT_NEEDED)
    fn, tn = count(Prediction.SKIP, Truth.NEEDED), count(Prediction.SKIP, Truth.NOT_NEEDED)
    return {
        "cases": len(items),
        "prs": len({item.case.source_group for item in items}),
        "truth_unknown": len(items) - len(known),
        "n": len(known),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "missed": fn,
        "candidate_rate": _rate(tp + fp, len(known), "no cases with a known truth"),
        "precision": _rate(tp, tp + fp, "no candidates predicted"),
    }


def _baseline(items: Sequence[_Item], tally: _Tally) -> dict[str, Any]:
    return {
        "format": BASELINE_FORMAT,
        "rule": RULE,
        "cases": [
            {
                "case_id": item.case.case_id,
                "split": str(item.split),
                "source": item.case.source.model_dump(mode="json"),
                "overlap": list(item.overlap),
                "prediction": str(item.prediction),
                "truth": str(item.truth.truth),
            }
            for item in items
        ],
        "splits": {str(split): _summary([item for item in items if item.split is split]) for split in Split},
        "excluded": {
            "not_target": dict(sorted(tally.not_target.items())),
            "unconverted": dict(sorted(tally.unconverted.items())),
            "unconverted_without_head": tally.unconverted_without_head,
            "runs_without_run_json": tally.runs_without_run_json,
            "unreadable_records": tally.unreadable_records,
            "duplicate_cases": tally.duplicate_cases,
            "conflicting_duplicate_cases": tally.conflicting_duplicate_cases,
        },
    }


def _write_new(path: Path, text: str) -> None:
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError:
        raise UsageError(f"refusing to overwrite {path}") from None


def _write_json(path: Path, data: object) -> None:
    _write_new(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _parse_checkouts(values: Sequence[str]) -> dict[str, Path]:
    checkouts: dict[str, Path] = {}
    for value in values:
        repository, sep, path = value.partition("=")
        if not sep or not repository or not path:
            raise UsageError(f"--checkout must be OWNER/REPO=PATH: {value}")
        if repository.casefold() in checkouts:
            raise UsageError(f"duplicate --checkout for {repository}")
        checkouts[repository.casefold()] = Path(path).resolve()
    return checkouts


def _prepare(args: argparse.Namespace) -> int:
    out: Path = args.output_dir
    if out.exists():
        raise UsageError(f"output directory already exists: {out}")
    definition = load_definition(args.definition)
    checkouts = _parse_checkouts(args.checkout)
    review_dirs = sorted({Path(path).resolve() for path in args.review_dir})
    for review_dir in review_dirs:
        if not review_dir.is_dir():
            raise UsageError(f"review directory not found: {review_dir}")
    tally = _Tally()
    unconverted: list[Unconverted] = []
    items: list[_Item] = []
    prepare_ms: dict[str, int] = {}
    for review_dir in review_dirs:
        started = time.monotonic()
        loop_dir = review_dir / "loop"
        run_dirs = (
            sorted(p for p in loop_dir.iterdir() if p.is_dir() and _RUN_ID.fullmatch(p.name))
            if loop_dir.is_dir()
            else []
        )
        for run_dir in run_dirs:
            items.extend(_convert_run(definition, review_dir, run_dir, checkouts, tally, unconverted))
        prepare_ms[str(review_dir)] = round((time.monotonic() - started) * 1000)
    items = _dedupe(items, tally)
    counts = {
        split: CaseCounts(
            positive=sum(1 for i in items if i.split is split and i.truth.truth is Truth.NEEDED),
            negative=sum(1 for i in items if i.split is split and i.truth.truth is Truth.NOT_NEEDED),
        )
        for split in Split
    }
    eligibility = judge_eligibility(definition, counts)
    baseline = _baseline(items, tally)

    out.mkdir(parents=True)
    _write_json(
        out / "prepare.json",
        {
            "version": 1,
            "definition": definition_ref(definition).model_dump(mode="json"),
            "review_dirs": [str(path) for path in review_dirs],
            "checkouts": {key: str(path) for key, path in sorted(checkouts.items())},
            "prepare_ms": prepare_ms,
        },
    )
    groups = dict(sorted({item.case.source_group: str(item.split) for item in items}.items()))
    _write_json(out / "split.json", {"version": 1, "method": SPLIT_METHOD, "groups": groups})
    _write_new(
        out / "cases.jsonl",
        "".join(
            json.dumps({"split": str(i.split), "case": i.case.model_dump(mode="json")}, ensure_ascii=False) + "\n"
            for i in items
        ),
    )
    _write_new(
        out / "truths.jsonl",
        "".join(
            json.dumps({"split": str(i.split), "truth": i.truth.model_dump(mode="json")}, ensure_ascii=False) + "\n"
            for i in items
        ),
    )
    _write_new(out / "unconverted.jsonl", "".join(item.model_dump_json() + "\n" for item in unconverted))
    _write_new(out / "eligibility-prepare.json", eligibility.model_dump_json(indent=2) + "\n")
    _write_json(out / "recurrence-baseline.json", baseline)
    print(json.dumps(baseline["splits"], ensure_ascii=False))
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.review_triage.screening_recurrence",
        description="レビュー修正ループの記録から、次のサイクルも修正するかのケースと重なり規則の基準線を作る",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="ケース・正解・分割・基準線を保存する")
    prepare.add_argument("--definition", type=Path, required=True)
    prepare.add_argument("--output-dir", type=Path, required=True)
    prepare.add_argument("--review-dir", action="append", required=True)
    prepare.add_argument("--checkout", action="append", default=[], metavar="OWNER/REPO=PATH")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _prepare(args)
    except (UsageError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
