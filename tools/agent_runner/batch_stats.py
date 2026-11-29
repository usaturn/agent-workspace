"""Summarize saved agent-runner batches without running agents or reading runner config."""

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import NoReturn, TypedDict, cast

from pydantic import ValidationError

from tools.agent_runner.models import (
    Attempt,
    BatchResult,
    CheckoutAudit,
    CollectionDiagnostic,
    Identity,
    PayloadCheckDiagnostic,
    PreparationDiagnostic,
    ResponseRecord,
    Result,
    ResultDiagnostic,
    ResultError,
)

KNOWN_FIELDS = frozenset(
    field
    for model in (
        BatchResult,
        Result,
        Attempt,
        Identity,
        CheckoutAudit,
        CollectionDiagnostic,
        PreparationDiagnostic,
        ResultDiagnostic,
        ResultError,
        PayloadCheckDiagnostic,
        ResponseRecord,
    )
    for field in model.model_fields
)


def _reject_nonfinite(_: str) -> NoReturn:
    raise ValueError("Nonfinite JSON number")


def _validation_location(loc: tuple[int | str, ...], error_type: str) -> str:
    parts: list[str] = []
    for index, part in enumerate(loc):
        # A dictionary key or extra field can match a schema field name elsewhere.
        is_key = index > 0 and loc[index - 1] in {"assignments", "skill_versions"}
        is_extra = error_type == "extra_forbidden" and index == len(loc) - 1
        if isinstance(part, int):
            parts.append(str(part))
        elif part in KNOWN_FIELDS and not (is_key or is_extra):
            parts.append(part)
        elif not parts or parts[-1] != "<key>":
            parts.append("<key>")
    return f"{'.'.join(parts) or '$'}: {error_type}"


def _diagnostic(category: str, paths: list[str], locations: list[str], run_id: str | None = None) -> dict[str, object]:
    return {"category": category, "paths": paths, "run_id": run_id, "locations": locations}


def _load_input(path: str) -> BatchResult | dict[str, object]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        return _diagnostic("unreadable_file", [path], ["$"])
    try:
        parsed: object = json.loads(text, parse_constant=_reject_nonfinite)
    except json.JSONDecodeError as err:
        return _diagnostic("invalid_json", [path], [f"{err.lineno}:{err.colno}"])
    except ValueError, RecursionError:
        return _diagnostic("invalid_json", [path], ["$"])

    if not isinstance(parsed, dict):
        return _diagnostic("invalid_schema", [path], ["$"])
    if "batch" in parsed:
        raw_batch = cast(dict[str, object], parsed)["batch"]
        if raw_batch is None:
            return _diagnostic("null_batch", [path], ["batch"])
        if not isinstance(raw_batch, dict):
            return _diagnostic("invalid_schema", [path], ["batch"])
        try:
            text = json.dumps(raw_batch, allow_nan=False)
        except ValueError, TypeError, RecursionError:
            return _diagnostic("invalid_json", [path], ["batch"])

    try:
        return BatchResult.model_validate_json(text)
    except ValidationError as err:
        locations = [
            _validation_location(error["loc"], error["type"])
            for error in err.errors(include_url=False, include_context=False, include_input=False)
        ]
        return _diagnostic("invalid_schema", [path], locations)


def load_inputs(
    paths: Sequence[str | Path],
) -> tuple[list[tuple[str, BatchResult]], list[dict[str, object]], int, int]:
    """Read each normalized input path once, retaining only safe diagnostics for failures."""
    unique_paths = sorted({str(Path(path)) for path in paths})
    loaded: list[tuple[str, BatchResult]] = []
    diagnostics: list[dict[str, object]] = []
    for path in unique_paths:
        record = _load_input(path)
        if isinstance(record, BatchResult):
            loaded.append((path, record))
        else:
            diagnostics.append(record)
    return loaded, diagnostics, len(paths), len(unique_paths)


def _batch_key(batch: BatchResult) -> str:
    return json.dumps(batch.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False)


def deduplicate_batches(
    loaded: Sequence[tuple[str, BatchResult]],
) -> tuple[list[tuple[list[str], BatchResult]], list[dict[str, object]], int, int]:
    """Collapse equivalent records; exclude every record of a conflicting run ID."""
    by_run: dict[str, list[tuple[str, BatchResult]]] = defaultdict(list)
    for path, batch in loaded:
        by_run[batch.run_id].append((path, batch))

    adopted: list[tuple[list[str], BatchResult]] = []
    diagnostics: list[dict[str, object]] = []
    duplicates = conflicting_files = 0
    for run_id, records in sorted(by_run.items()):
        source_paths = sorted({path for path, _ in records})
        batch = records[0][1]
        key = _batch_key(batch)
        if any(_batch_key(other) != key for _, other in records[1:]):
            diagnostics.append(_diagnostic("run_id_conflict", source_paths, ["run_id"], run_id))
            conflicting_files += len(source_paths)
        else:
            adopted.append((source_paths, batch))
            duplicates += len(source_paths) - 1
    return adopted, diagnostics, duplicates, conflicting_files


def summarize_elapsed(values: Sequence[float]) -> dict[str, object]:
    """Report valid sample size and nearest-rank P90 without inventing values for empty samples."""
    ordered = sorted(values)
    n = len(ordered)
    return {
        "n": n,
        "missing": 0,
        "median": statistics.median(ordered) if n else None,
        "p90": ordered[math.ceil(0.9 * n) - 1] if n else None,
        "max": ordered[-1] if n else None,
        "small_sample": n < 5,
    }


class _AttemptRow(TypedDict):
    run_id: str
    request_id: str
    attempt_index: int
    role: str
    requested_agent: str
    actual_agent: str
    agent_id: str
    model: str | None
    model_observed: bool
    provider: str | None
    effort: str | None
    elapsed_seconds: float
    state: str
    source_paths: list[str]


def _attempt_rows(batch: BatchResult, source_paths: list[str]) -> Iterator[_AttemptRow]:
    for result in batch.results:
        if result.state == "self":
            continue
        for index, attempt in enumerate(result.attempts, start=1):
            identity = attempt.identity
            yield {
                "run_id": batch.run_id,
                "request_id": result.request_id,
                "attempt_index": index,
                "role": result.role,
                "requested_agent": result.requested_agent,
                "actual_agent": result.actual_agent,
                "agent_id": attempt.agent_id,
                "model": identity.model,
                "model_observed": identity.model is not None,
                "provider": identity.provider,
                "effort": identity.effort,
                "elapsed_seconds": attempt.elapsed_seconds,
                "state": attempt.state,
                "source_paths": source_paths,
            }


def _attempt_order(row: _AttemptRow) -> tuple[str, str, int]:
    return row["run_id"], row["request_id"], row["attempt_index"]


def _groups(attempts: Iterable[_AttemptRow]) -> list[dict[str, object]]:
    grouped: dict[tuple[str, str | None, str], list[_AttemptRow]] = defaultdict(list)
    for row in attempts:
        grouped[row["agent_id"], row["model"], row["role"]].append(row)
    groups: list[dict[str, object]] = []
    for key in sorted(grouped, key=lambda key: (key[0], key[1] is None, key[1] or "", key[2])):
        agent_id, model, role = key
        rows = grouped[key]
        elapsed = summarize_elapsed([row["elapsed_seconds"] for row in rows])
        state_counts = Counter(row["state"] for row in rows)
        groups.append(
            {
                "agent_id": agent_id,
                "model": model,
                "model_observed": model is not None,
                "role": role,
                "n": elapsed["n"],
                "small_sample": elapsed["small_sample"],
                "state_counts": dict(sorted(state_counts.items())),
                "elapsed_seconds": elapsed,
            }
        )
    return groups


def _diagnostic_order(diagnostic: Mapping[str, object]) -> tuple[str, tuple[str, ...], str]:
    return str(diagnostic["category"]), tuple(cast(list[str], diagnostic["paths"])), str(diagnostic["run_id"] or "")


def aggregate_batches(paths: Sequence[str | Path], *, slow_threshold_minutes: float = 30.0) -> dict[str, object]:
    """Return a deterministic, JSON-compatible report for the supplied files."""
    loaded, invalid, input_count, unique_count = load_inputs(paths)
    adopted, conflicts, duplicates, conflicting_files = deduplicate_batches(loaded)
    batches: list[dict[str, object]] = []
    attempts: list[_AttemptRow] = []
    self_count = 0
    for source_paths, batch in adopted:
        rows = list(_attempt_rows(batch, source_paths))
        self_results = sum(result.state == "self" for result in batch.results)
        self_count += self_results
        attempts.extend(rows)
        batches.append(
            {
                "run_id": batch.run_id,
                "state": batch.state,
                "elapsed_seconds": batch.elapsed_seconds,
                "attempt_elapsed_seconds_sum": sum((row["elapsed_seconds"] for row in rows), 0.0),
                "attempt_count": len(rows),
                "self_result_count": self_results,
                "source_paths": source_paths,
            }
        )
    attempts.sort(key=_attempt_order)
    # Compare decimal seconds so an exact boundary is not rounded down.
    threshold_seconds = Decimal(str(slow_threshold_minutes)) * Decimal(60)
    slow = sorted(
        (row for row in attempts if Decimal(str(row["elapsed_seconds"])) > threshold_seconds),
        key=lambda row: (-row["elapsed_seconds"], *_attempt_order(row)),
    )
    diagnostics = sorted([*invalid, *conflicts], key=_diagnostic_order)
    return {
        "summary": {
            "input_files": input_count,
            "unique_input_files": unique_count,
            "valid_files": len(loaded),
            "invalid_files": len(invalid),
            "batches_valid": len(adopted),
            "duplicate_records_collapsed": duplicates,
            "conflicting_run_ids": len(conflicts),
            "conflicting_files": conflicting_files,
            "attempt_count": len(attempts),
            "self_result_count": self_count,
            "unobserved_model_attempts": sum(not row["model_observed"] for row in attempts),
            "elapsed_seconds": summarize_elapsed([row["elapsed_seconds"] for row in attempts]),
            "slow_threshold_minutes": slow_threshold_minutes,
            "slow_attempt_count": len(slow),
            "diagnostics_count": len(diagnostics),
        },
        "batches": batches,
        "groups": _groups(attempts),
        "attempts": attempts,
        "slow_attempts": [
            {
                key: row[key]
                for key in (
                    "run_id",
                    "request_id",
                    "attempt_index",
                    "role",
                    "agent_id",
                    "model",
                    "elapsed_seconds",
                    "state",
                    "source_paths",
                )
            }
            for row in slow
        ],
        "diagnostics": diagnostics,
    }


def format_json(report: Mapping[str, object]) -> str:
    return json.dumps(dict(report), indent=2, allow_nan=False)


def _cell(key: str, value: object) -> str:
    if value is None:
        return "未観測" if key == "model" else "-"
    if key == "small_sample":
        return "参考値" if value else "-"
    if isinstance(value, str):
        return value if value.isprintable() else ascii(value)
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    return str(value)


def _table(title: str, fields: str, rows: Iterable[Mapping[str, object]]) -> str:
    columns = fields.split()
    cells = [columns, *([_cell(key, row[key]) for key in columns] for row in rows)]
    widths = [max(map(len, column)) for column in zip(*cells, strict=True)]
    lines = [" | ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip() for row in cells]
    return "\n".join([title, *lines])


def format_table(report: Mapping[str, object]) -> str:
    summary = cast(Mapping[str, object], report["summary"])
    elapsed = cast(Mapping[str, object], summary["elapsed_seconds"])
    counts = "\n".join(f"{key}: {value}" for key, value in summary.items() if key != "elapsed_seconds")

    def rows(section: str) -> Sequence[Mapping[str, object]]:
        return cast(Sequence[Mapping[str, object]], report[section])

    stats_columns = "n missing median p90 max small_sample"
    return "\n\n".join(
        [
            f"要約\n{counts}",
            _table("全試行の経過時間（秒）", stats_columns, [elapsed]),
            _table(
                "グループ別（秒）",
                f"agent_id model role state_counts {stats_columns}",
                ({**row, **cast(Mapping[str, object], row["elapsed_seconds"])} for row in rows("groups")),
            ),
            _table(
                "batch 別（elapsed_seconds: 壁時計、attempt_elapsed_seconds_sum: 試行合計）",
                "run_id state elapsed_seconds attempt_elapsed_seconds_sum attempt_count self_result_count "
                "source_paths",
                rows("batches"),
            ),
            _table(
                "試行一覧（秒）",
                "run_id request_id attempt_index role requested_agent actual_agent agent_id model provider effort "
                "elapsed_seconds state source_paths",
                rows("attempts"),
            ),
            _table(
                "長時間試行（秒）",
                "run_id request_id attempt_index role agent_id model elapsed_seconds state source_paths",
                rows("slow_attempts"),
            ),
            _table("診断一覧", "category paths run_id locations", rows("diagnostics")),
        ]
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize saved agent-runner batches.")
    parser.add_argument("--format", choices=("table", "json"), default="table")
    parser.add_argument("--slow-threshold-minutes", type=float, default=30.0)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)
    if not math.isfinite(args.slow_threshold_minutes) or args.slow_threshold_minutes < 0:
        parser.error("--slow-threshold-minutes must be finite and nonnegative")
    report = aggregate_batches(args.files, slow_threshold_minutes=args.slow_threshold_minutes)
    print(format_json(report) if args.format == "json" else format_table(report))
    summary = cast(Mapping[str, object], report["summary"])
    return 0 if summary["batches_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
