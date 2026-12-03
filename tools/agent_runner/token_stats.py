"""Sum recorded agent-runner token counts by caller-supplied stage."""

import argparse
import json
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import NoReturn, cast, get_args

from pydantic import ValidationError

from tools.agent_runner.models import BatchResult, TokenUnmeasuredReason, TokenUsage


class _InputError(ValueError):
    pass


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise _InputError(message)


def _object(value: object, field: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise _InputError(f"{field} must be an object")
    return cast(dict[str, object], value)


def _array(value: object, field: str) -> list[object]:
    if not isinstance(value, list):
        raise _InputError(f"{field} must be an array")
    return cast(list[object], value)


def _reject_nonfinite(_: str) -> NoReturn:
    raise ValueError("nonfinite JSON number")


def _read(path: Path) -> dict[str, object]:
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_nonfinite)
    except (OSError, ValueError, RecursionError) as error:
        raise _InputError(f"cannot read JSON from {str(path)!r}") from error
    return _object(data, f"record in {str(path)!r}")


def _attempts(raw: object) -> Iterator[TokenUsage | None]:
    for entry in _array(raw, "attempts"):
        usage = _object(entry, "attempt").get("token_usage")
        try:
            yield TokenUsage.model_validate(usage) if usage is not None else None
        except ValidationError as error:
            raise _InputError("invalid attempt token_usage") from error


def _batch_attempts(raw: object, path: Path, run_ids: set[str]) -> Iterator[TokenUsage | None]:
    try:
        # JSON validation accepts serialized paths without coercing other fields.
        batch = BatchResult.model_validate_json(json.dumps(raw, allow_nan=False))
    except (ValueError, RecursionError) as error:
        raise _InputError(f"invalid BatchResult in {str(path)!r}") from error
    if batch.run_id in run_ids:
        raise _InputError(f"duplicate batch run_id {batch.run_id!r} in {str(path)!r}")
    run_ids.add(batch.run_id)
    for result in batch.results:
        for attempt in result.attempts:
            yield attempt.token_usage


def _cycle_attempts(record: dict[str, object], path: Path, run_ids: set[str]) -> Iterator[TokenUsage | None]:
    if (planning := record["planning"]) is not None:
        for run in _array(_object(planning, "planning").get("role_runs"), "planning.role_runs"):
            for result in _array(_object(run, "role run").get("results"), "role run results"):
                yield from _attempts(_object(result, "role result").get("attempts"))
    elif record.get("state") == "planning":
        raise _InputError("cycle stopped during planning before its role runs were recorded")

    review = _object(record.get("review"), "review")
    rerun = review.get("rerun")
    for part in (review, _object(rerun, "review.rerun") if rerun is not None else None):
        if part is None:
            continue
        if "batch" not in part:
            raise _InputError("review part must contain batch")
        if (batch := part["batch"]) is None:
            if part.get("output_dir") is not None:
                raise _InputError("review part started without a batch")
            continue
        result_file = _object(batch, "review batch").get("result_file")
        if not isinstance(result_file, str) or not result_file.strip():
            raise _InputError("review batch must name a result_file")
        batch_path = path.parent / result_file
        yield from _batch_attempts(_read(batch_path), batch_path, run_ids)


def _record_attempts(path: Path, run_ids: set[str]) -> Iterator[TokenUsage | None]:
    record = _read(path)
    if "planning" in record:
        yield from _cycle_attempts(record, path, run_ids)
    elif "task" in record and "summary" in record:
        summary = _object(record["summary"], "summary")
        if "attempts" not in summary and summary.get("verdict") in ("self", "no_changes"):
            return
        yield from _attempts(summary.get("attempts"))
    elif "batch" in record:
        batch = record["batch"]
        if batch is None:
            if record.get("mode") == "self":
                return
            # review_spec.py の close は、起動前に止まったレビューを not_launched と記録する。
            try:
                close = _read(path.parent / "close.json")
                check = _object(close.get("check"), "close.check")
            except _InputError:
                pass
            else:
                if check.get("evidence") == "not_launched":
                    return
            raise _InputError("review without a batch must have mode self or be closed before launch")
        yield from _batch_attempts(batch, path, run_ids)
    else:
        yield from _batch_attempts(record, path, run_ids)


def _summarize(usages: list[TokenUsage | None]) -> dict[str, object]:
    unmeasured: dict[str, int] = dict.fromkeys((*get_args(TokenUnmeasuredReason), "not_recorded"), 0)
    measured: list[TokenUsage] = []
    for usage in usages:
        if usage is None:
            unmeasured["not_recorded"] += 1
        elif usage.unmeasured_reason is not None:
            unmeasured[usage.unmeasured_reason] += 1
        else:
            measured.append(usage)
    report: dict[str, object] = {"attempts": len(usages), "measured": len(measured), "unmeasured": unmeasured}
    for name in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
        counts = [count for usage in measured if (count := cast(int | None, getattr(usage, name))) is not None]
        report[name] = {"sum": sum(counts) if counts else None, "n": len(counts)}
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = _ArgumentParser(description="Sum token counts from saved agent-runner records.")
    parser.add_argument("--stage", action="append", nargs="+", required=True, metavar="NAME FILE")
    try:
        groups = cast(list[list[str]], parser.parse_args(argv).stage)
        if any(len(group) < 2 or not group[0].strip() for group in groups):
            raise _InputError("--stage requires a name and at least one file")
        input_paths: set[Path] = set()
        run_ids: set[str] = set()
        stages: list[dict[str, object]] = []
        all_usages: list[TokenUsage | None] = []
        for name, *files in groups:
            usages: list[TokenUsage | None] = []
            for file in files:
                try:
                    path = Path(file).resolve()
                except (OSError, ValueError) as error:
                    raise _InputError(f"cannot resolve input path {file!r}") from error
                if path in input_paths:
                    raise _InputError(f"duplicate input file {str(path)!r}")
                input_paths.add(path)
                try:
                    usages.extend(_record_attempts(path, run_ids))
                except _InputError as error:
                    raise _InputError(f"{file!r}: {error}") from error
            stages.append({"name": name, **_summarize(usages)})
            all_usages.extend(usages)
    except _InputError as error:
        print("token_stats: " + " ".join(str(error).splitlines()), file=sys.stderr)
        return 2
    print(json.dumps({"stages": stages, "total": _summarize(all_usages)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
