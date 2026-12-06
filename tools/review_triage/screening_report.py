"""Jev のふるいの再生結果（``screening_replay`` の出力ディレクトリ）から、取りこぼしと削減率を集計する CLI。

通信しない。JSON のキーと各指標の分子・分母は ``screening-report.rst`` にある。
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from tools.review_triage.screening import (
    CandidateDefinition,
    Case,
    CaseTruth,
    DefinitionRef,
    Eligibility,
    PhaseTime,
    Prediction,
    ProcessState,
    ResultRecord,
    Split,
    Truth,
    Verdict,
    case_sha256,
    definition_sha256,
    predict_skip,
    read_records,
)
from tools.review_triage.screening_fix_check import Unconverted

FORMAT = "screening-report/v1"
EXIT_OK = 0
EXIT_USAGE = 2
_PHASES = ("check", "transport", "prepare")


class ReportError(Exception):
    """出力ディレクトリの構成・内容が合わない。集計を出さずに終了コード 2 で終える。"""


@dataclass(frozen=True)
class OutputDir:
    definition: DefinitionRef
    eligibility_prepare: Eligibility
    eligibility_freeze: Eligibility | None
    frozen: CandidateDefinition | None
    cases: dict[Split, list[Case]]
    truths: dict[str, Truth]
    unconverted: list[Unconverted]
    prepare_ms: dict[str, int]
    eligibility: dict[Split, Eligibility | None]
    results: dict[Split, list[ResultRecord] | None]


def _versioned(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ReportError(f"{path.name}: expected a JSON object")
    data = cast(dict[str, Any], data)
    version = data.get("version")
    if type(version) is not int or version != 1:
        raise ReportError(f"{path.name}: unsupported version")
    return data


def _lines(path: Path) -> list[Any]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def _eligibility(path: Path) -> Eligibility | None:
    return Eligibility.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None


def load_output_dir(out: Path) -> OutputDir:
    """出力ディレクトリを検証して読む。構成・内容が合わなければ ``ReportError`` などで止まる。"""
    prepare = _versioned(out / "prepare.json")
    _versioned(out / "split.json")
    prepare_ms = prepare["prepare_ms"]
    if not isinstance(prepare_ms, dict) or not all(
        isinstance(v, int) and not isinstance(v, bool) for v in cast(dict[str, object], prepare_ms).values()
    ):
        raise ReportError("prepare.json: prepare_ms must map review directories to integers")

    cases: dict[Split, list[Case]] = {split: [] for split in Split}
    case_ids: set[str] = set()
    for item in _lines(out / "cases.jsonl"):
        case = Case.model_validate(item["case"])
        if case.case_id in case_ids:
            raise ReportError(f"cases.jsonl: duplicate case id {case.case_id}")
        case_ids.add(case.case_id)
        cases[Split(item["split"])].append(case)
    truths: dict[str, Truth] = {}
    for item in _lines(out / "truths.jsonl"):
        truth = CaseTruth.model_validate(item["truth"])
        if truth.case_id in truths:
            raise ReportError(f"truths.jsonl: duplicate case id {truth.case_id}")
        truths[truth.case_id] = truth.truth
    if set(truths) != case_ids:
        raise ReportError("truths.jsonl and cases.jsonl have different case ids")

    eligibility_prepare = _eligibility(out / "eligibility-prepare.json")
    if eligibility_prepare is None:
        raise ReportError("eligibility-prepare.json not found")

    frozen: CandidateDefinition | None = None
    if (out / "freeze.json").exists():
        record = _versioned(out / "freeze.json")
        frozen = CandidateDefinition.model_validate(record["definition_content"])
        if definition_sha256(frozen) != DefinitionRef.model_validate(record["definition"]).definition_sha256:
            raise ReportError("freeze.json: definition_content does not match definition_sha256")

    results: dict[Split, list[ResultRecord] | None] = {}
    for split in Split:
        path = out / f"results-{split}.jsonl"
        if not path.exists():
            results[split] = None
            continue
        records = read_records(path)
        ids = [record.case_id for record in records]
        if len(ids) != len(set(ids)) or set(ids) != {case.case_id for case in cases[split]}:
            raise ReportError(f"{path.name}: case ids do not match the {split} cases")
        results[split] = records

    return OutputDir(
        definition=DefinitionRef.model_validate(prepare["definition"]),
        eligibility_prepare=eligibility_prepare,
        eligibility_freeze=_eligibility(out / "eligibility-freeze.json"),
        frozen=frozen,
        cases=cases,
        truths=truths,
        unconverted=[Unconverted.model_validate(item) for item in _lines(out / "unconverted.jsonl")],
        prepare_ms=cast(dict[str, int], prepare_ms),
        eligibility={split: _eligibility(out / f"eligibility-{split}.json") for split in Split},
        results=results,
    )


def _threshold_for(
    frozen: CandidateDefinition | None, cases: Sequence[Case], records: Sequence[ResultRecord]
) -> tuple[float | None, str | None]:
    """候補 ID と、凍結時の質問で計算し直したハッシュが全レコードで一致するときだけ閾値を返す。"""
    if frozen is None:
        return None, "freeze.json not found"
    by_id = {case.case_id: case for case in cases}
    for record in records:
        expected = case_sha256(by_id[record.case_id].model_copy(update={"question": frozen.question}))
        if record.definition.candidate_id != frozen.candidate_id or record.case_sha256 != expected:
            return None, f"record {record.case_id} does not match the frozen definition"
    return frozen.threshold, None


def _rate(numerator: int | None, denominator: int | None, reason: str | None) -> dict[str, Any]:
    if reason is None and denominator == 0:
        reason = "the denominator is 0"
    value = None if reason is not None or numerator is None or not denominator else numerator / denominator
    return {"numerator": numerator, "denominator": denominator, "value": value, "unevaluated_reason": reason}


def _timings(records: Sequence[ResultRecord]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for phase in _PHASES:
        times: list[PhaseTime] = [getattr(record.timings, phase) for record in records]
        measured = [time.ms for time in times if time.ms is not None]
        missing = Counter(str(time.missing_reason) for time in times if time.ms is None)
        result[phase] = {
            "measured": len(measured),
            "total_ms": sum(measured),
            "missing": [{"reason": reason, "count": count} for reason, count in sorted(missing.items())],
        }
    return result


def aggregate_split(
    case_count: int,
    records: Sequence[ResultRecord] | None,
    truths: Mapping[str, Truth],
    threshold: float | None,
    *,
    unavailable_reason: str | None,
    reduction_unavailable_reason: str | None,
) -> dict[str, Any]:
    """1 つの分割の件数と率。閾値が無ければ閾値に依存する値を ``None``（未評価）にする。"""
    if records is None:
        reason = unavailable_reason or "not replayed"
        return {
            "sent": None,
            "judged": None,
            "not_judged": None,
            "threshold": None,
            "threshold_unavailable_reason": reason,
            "predicted_skip": None,
            "predicted_read": None,
            "skip_truth": None,
            "miss_rate": _rate(None, None, reason),
            "reduction_rate": _rate(None, None, reason),
            "timings": None,
        }
    sent = [record for record in records if record.state is ProcessState.SENT]
    not_judged = Counter(
        (str(record.state), record.reason.code if record.reason is not None else "")
        for record in records
        if record.state is not ProcessState.SENT
    )
    result: dict[str, Any] = {
        "sent": len(sent),
        "not_judged": {
            "total": sum(not_judged.values()),
            "by_reason": [
                {"state": state, "code": code, "count": count} for (state, code), count in sorted(not_judged.items())
            ],
        },
        "threshold": threshold,
        "threshold_unavailable_reason": unavailable_reason,
        "timings": _timings(records),
    }
    if threshold is None:
        reason = unavailable_reason or "threshold unavailable"
        result.update(
            threshold_unavailable_reason=reason,
            judged=None,
            predicted_skip=None,
            predicted_read=None,
            skip_truth=None,
            miss_rate=_rate(None, None, reason),
            reduction_rate=_rate(None, None, reason),
        )
        return result
    skip_truth: Counter[Truth] = Counter()
    read = 0
    for record in sent:
        prediction = predict_skip(threshold, record.answer.noul if record.answer is not None else None)
        if prediction is Prediction.SKIP:
            skip_truth[truths[record.case_id]] += 1
        elif prediction is Prediction.READ:
            read += 1
        else:
            raise ReportError(f"sent record {record.case_id} has no answer")
    needed, not_needed, unknown = skip_truth[Truth.NEEDED], skip_truth[Truth.NOT_NEEDED], skip_truth[Truth.UNKNOWN]
    result.update(
        judged=len(sent),
        predicted_skip=needed + not_needed + unknown,
        predicted_read=read,
        skip_truth={"needed": needed, "not_needed": not_needed, "unknown": unknown},
        miss_rate=_rate(needed, needed + not_needed, None),
        reduction_rate=_rate(not_needed, case_count, reduction_unavailable_reason),
    )
    return result


def _dump(eligibility: Eligibility | None) -> dict[str, Any] | None:
    return None if eligibility is None else eligibility.model_dump(mode="json")


def aggregate(data: OutputDir, output_dir: str) -> dict[str, Any]:
    """出力ディレクトリ全体の集計（``screening-report/v1``）。"""
    splits: dict[str, Any] = {}
    for split in Split:
        cases = data.cases[split]
        records = data.results[split]
        eligibility = data.eligibility[split]
        if records is None:
            threshold, reason = None, "not replayed"
        else:
            threshold, reason = _threshold_for(data.frozen, cases, records)
        if eligibility is None:
            reduction_reason: str | None = f"eligibility-{split}.json not found"
        elif eligibility.verdict is not Verdict.SENDABLE:
            reduction_reason = f"the split is {eligibility.verdict}; no case was sent"
        else:
            reduction_reason = None
        splits[str(split)] = {
            "replayed": records is not None,
            "eligibility": _dump(eligibility),
            "cases": len(cases),
            "source_groups": len({case.source_group for case in cases}),
            **aggregate_split(
                len(cases),
                records,
                data.truths,
                threshold,
                unavailable_reason=reason,
                reduction_unavailable_reason=reduction_reason,
            ),
        }
    unconverted = Counter((str(item.kind), item.reason) for item in data.unconverted)
    return {
        "format": FORMAT,
        "output_dir": output_dir,
        "definition": data.definition.model_dump(mode="json"),
        "eligibility_prepare": _dump(data.eligibility_prepare),
        "eligibility_freeze": _dump(data.eligibility_freeze),
        "frozen": None
        if data.frozen is None
        else {"definition_sha256": definition_sha256(data.frozen), "threshold": data.frozen.threshold},
        "unconverted": {
            "total": len(data.unconverted),
            "by_reason": [
                {"kind": kind, "reason": reason, "count": count}
                for (kind, reason), count in sorted(unconverted.items())
            ],
        },
        "prepare_time": {"total_ms": sum(data.prepare_ms.values()), "review_dirs": len(data.prepare_ms)},
        "splits": splits,
    }


def _text(value: Any) -> str:
    """表の 1 セル。改行を含む文字列も 1 行に収める。"""
    if value is None:
        return "-"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _rate_text(rate: dict[str, Any]) -> str:
    fraction = f"{_text(rate['numerator'])}/{_text(rate['denominator'])}"
    if rate["value"] is None:
        return f"{fraction} = 未評価（{_text(rate['unevaluated_reason'])}）"
    return f"{fraction} = {rate['value']:.4f}"


def _eligibility_text(eligibility: dict[str, Any] | None) -> str:
    if eligibility is None:
        return "-"
    detail = eligibility["shortfalls"] or eligibility["reasons"]
    return (
        eligibility["verdict"] if not detail else f"{eligibility['verdict']} {json.dumps(detail, ensure_ascii=False)}"
    )


def render_table(report: dict[str, Any]) -> str:
    """集計を人が読む表にする。"""
    prepare = report["prepare_time"]
    lines = [
        f"出力ディレクトリ: {_text(report['output_dir'])}",
        f"適格性（prepare）: {_eligibility_text(report['eligibility_prepare'])}",
        f"適格性（freeze）: {_eligibility_text(report['eligibility_freeze'])}",
        f"凍結の閾値: {_text(None if report['frozen'] is None else report['frozen']['threshold'])}",
        f"準備時間: {prepare['total_ms']} ms（記録ディレクトリ {prepare['review_dirs']} 件）",
        f"ケースにならなかった記録: {report['unconverted']['total']}",
    ]
    lines += [
        f"  {item['kind']} {_text(item['reason'])}: {item['count']}" for item in report["unconverted"]["by_reason"]
    ]
    for name, split in report["splits"].items():
        skip_truth: dict[str, int] = split["skip_truth"] or {}
        lines += [
            "",
            f"[{name}]",
            f"  再生: {'済み' if split['replayed'] else '未再生'}",
            f"  適格性: {_eligibility_text(split['eligibility'])}",
            f"  入力の総数: {split['cases']}（出典グループ {split['source_groups']}）",
            f"  送信済み: {_text(split['sent'])}",
            f"  判定に成功: {_text(split['judged'])}",
            f"  判定に成功しなかった: {_text(None if split['not_judged'] is None else split['not_judged']['total'])}",
        ]
        if split["not_judged"] is not None:
            lines += [
                f"    {item['state']} {item['code']}: {item['count']}" for item in split["not_judged"]["by_reason"]
            ]
        reason = split["threshold_unavailable_reason"]
        lines += [
            f"  閾値: {_text(split['threshold'])}" + ("" if reason is None else f"（{_text(reason)}）"),
            f"  省くと予測: {_text(split['predicted_skip'])}　読むと予測: {_text(split['predicted_read'])}",
            f"    正解が必要（取りこぼし）: {_text(skip_truth.get('needed'))}"
            f"　不要: {_text(skip_truth.get('not_needed'))}　正解不明: {_text(skip_truth.get('unknown'))}",
            f"  取りこぼし率: {_rate_text(split['miss_rate'])}",
            f"  削減率: {_rate_text(split['reduction_rate'])}",
        ]
        if split["timings"] is not None:
            for phase, timing in split["timings"].items():
                lines.append(f"  {phase} の時間: {timing['total_ms']} ms（計測 {timing['measured']} 件）")
                lines += [f"    未計測 {_text(item['reason'])}: {item['count']}" for item in timing["missing"]]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.review_triage.screening_report",
        description="Jev のふるいの再生結果から、取りこぼしと削減率を集計する（通信しない）",
    )
    parser.add_argument("--output-dir", required=True, help="screening_replay の出力ディレクトリ")
    parser.add_argument("--table", action="store_true", help="JSON の代わりに人が読む表を出す")
    args = parser.parse_args(argv)
    output_dir: str = args.output_dir
    try:
        report = aggregate(load_output_dir(Path(output_dir)), output_dir)
    except (ReportError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE
    print(render_table(report) if args.table else json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
