#!/usr/bin/env python3
"""extract_issues.py の JSONL から issue-to-pr の実行記録を集計する。"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING, Any, cast

from pydantic import ValidationError

if TYPE_CHECKING:
    from .issue_format import RunRecord

OUTCOMES = ("pr_created", "merged", "stopped")
DIAGNOSTICS = ("broken", "unknown_version", "unreadable_comments", "invalid", "conflict")
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")
LIMITS = (
    "#1384 より前や boot_id の無い記録は推定補正しません。現行の能動時間も、"
    "同一 boot 中のスリープ等を区別しません。入力に現れない run の件数は求められません。"
)

type JsonObject = dict[str, Any]


def _load_run_record() -> type[RunRecord]:
    path = Path(__file__).with_name("issue_format.py")
    spec = importlib.util.spec_from_file_location("issue_format", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return cast("type[RunRecord]", module.RunRecord)


_RUN_RECORD = _load_run_record()


@dataclass(frozen=True)
class Issue:
    repository: str
    number: int
    url: str

    @property
    def key(self) -> tuple[str, int]:
        return self.repository, self.number


@dataclass(frozen=True)
class Comment:
    issue: Issue
    id: int | None
    url: str | None
    collection: str
    payload: str
    record: RunRecord | None
    diagnostic: str | None

    @property
    def identity(self) -> tuple[object, ...]:
        return self.issue.key, self.collection, self.payload, self.record, self.diagnostic


def _object(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _url(value: object) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"https?://\S+", value) else None


def _positive_int(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def _reject_constant(value: str) -> None:
    raise ValueError(f"JSON に使えない値 {value}")


def _read_issues(path: Path) -> Iterator[tuple[Issue, list[object], list[object]]]:
    try:
        with path.open("rb") as stream:
            for line_number, line in enumerate(stream, 1):
                try:
                    row = _object(json.loads(line.decode("utf-8"), parse_constant=_reject_constant))
                    repository = row.get("repository")
                    number = _positive_int(row.get("number"))
                    url = _url(row.get("url"))
                    records = row.get("run_records")
                    unreadable = row.get("unreadable_comments")
                    if not isinstance(repository, str) or REPOSITORY.fullmatch(repository) is None:
                        raise ValueError("repository は owner/repo 形式が必要です")
                    if number is None or url is None:
                        raise ValueError("正の Issue 番号と URL が必要です")
                    if not isinstance(records, list) or not isinstance(unreadable, list):
                        raise ValueError("run_records と unreadable_comments の配列が必要です")
                    yield (
                        Issue(repository.casefold(), number, url),
                        cast("list[object]", records),
                        cast("list[object]", unreadable),
                    )
                except ValueError as error:
                    raise ValueError(f"{path}:{line_number}: {error}") from error
    except OSError as error:
        raise ValueError(f"{path}: {error.strerror}") from error


def _comment(issue: Issue, item: object, collection: str) -> Comment:
    entry = _object(item)
    comment_id = _positive_int(entry.get("id"))
    url = _url(entry.get("url"))
    extraction = _object(entry.get("extraction"))
    status = extraction.get("status")
    version = extraction.get("version")
    value = extraction.get("value")
    record = None
    diagnostic = "invalid"
    if collection == "unreadable_comments":
        diagnostic = "unreadable_comments"
    elif status in ("broken", "unknown_version"):
        diagnostic = str(status)
    elif status == "ok" and type(version) is int and version == 1 and comment_id is not None and url is not None:
        try:
            candidate = _RUN_RECORD.model_validate_json(_json(value))
            if (candidate.issue.repository.casefold(), candidate.issue.number) == issue.key:
                record = candidate.model_copy(
                    update={"issue": candidate.issue.model_copy(update={"repository": issue.repository})}
                )
                diagnostic = None
        except ValidationError, UnicodeError:
            pass
    # 有効な値は RunRecord として比べ、不正な値だけ JSON の構造を比べる。
    fields = ("status", "version") if record is not None else ("status", "version", "value")
    payload = _json({field: extraction[field] for field in fields if field in extraction})
    return Comment(issue, comment_id, url, collection, payload, record, diagnostic)


def _diagnostic(kind: str, group: Sequence[Comment]) -> JsonObject:
    comment = group[0]
    return {
        "kind": kind,
        "repository": comment.issue.repository,
        "comment_id": comment.id,
        "urls": sorted({item.url or item.issue.url for item in group}),
    }


def _collect(paths: Sequence[Path], repository: str | None) -> tuple[list[Comment], dict[str, int], list[JsonObject]]:
    issues: set[tuple[str, int]] = set()
    grouped: defaultdict[tuple[str, int], list[Comment]] = defaultdict(list)
    diagnostics: list[JsonObject] = []
    for path in paths:
        for issue, records, unreadable in _read_issues(path):
            if repository is not None and issue.repository != repository:
                continue
            issues.add(issue.key)
            for collection, items in (("run_records", records), ("unreadable_comments", unreadable)):
                for item in items:
                    comment = _comment(issue, item, collection)
                    if comment.id is None:
                        diagnostics.append(_diagnostic(comment.diagnostic or "invalid", [comment]))
                    else:
                        grouped[issue.repository, comment.id].append(comment)

    valid: list[Comment] = []
    for key in sorted(grouped):
        group = grouped[key]
        representative = min(group, key=lambda item: (item.url or "", item.issue.url))
        if any(item.identity != representative.identity for item in group):
            diagnostics.append(_diagnostic("conflict", group))
        elif representative.diagnostic is not None:
            diagnostics.append(_diagnostic(representative.diagnostic, group))
        else:
            valid.append(representative)
    diagnostics.sort(key=lambda item: (item["repository"], item["comment_id"] or 0, item["kind"], item["urls"]))
    return (
        valid,
        {"total": len(issues), "without_valid_runs": len(issues - {item.issue.key for item in valid})},
        diagnostics,
    )


def _utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _matches(record: RunRecord, args: argparse.Namespace) -> bool:
    return (
        (args.runtime is None or record.runtime == args.runtime)
        and (args.model is None or record.model == args.model)
        and (args.outcome is None or record.outcome == args.outcome)
        and (args.since is None or args.since <= record.started_at)
        and (args.until is None or record.started_at < args.until)
    )


def _sample(n: int, total: int) -> JsonObject:
    return {"n": n, "missing": total - n, "small_sample": n < 5}


def _distribution[T: (str, int)](values: Iterable[T | None]) -> JsonObject:
    observations = list(values)
    counts = Counter(value for value in observations if value is not None)
    return {**_sample(counts.total(), len(observations)), "counts": dict(sorted(counts.items()))}


def _statistics(records: Sequence[RunRecord]) -> JsonObject:
    n = len(records)
    outcomes = Counter(record.outcome for record in records)
    active = sorted(record.active_minutes for record in records)
    waiting = [record.user_wait_minutes for record in records]
    stops = [stop for record in records for stop in record.stops]
    return {
        "run_count": n,
        "outcome": {
            **_sample(n, n),
            "counts": {outcome: outcomes[outcome] for outcome in OUTCOMES},
            "rates": {outcome: outcomes[outcome] / n if n else None for outcome in OUTCOMES},
        },
        "active_minutes": {
            **_sample(n, n),
            "median": median(active) if active else None,
            "p90": active[math.ceil(0.9 * n) - 1] if active else None,
            "max": active[-1] if active else None,
        },
        "user_wait_minutes": {
            **_sample(n, n),
            "median": median(waiting) if waiting else None,
            "sum": sum(waiting) if waiting else None,
        },
        "resumes": _distribution(record.resumes for record in records),
        "review_cycles": _distribution(record.review_cycles for record in records),
        "stops": {
            "runs_with_stops": sum(bool(record.stops) for record in records),
            "event_count": len(stops),
            "stage": _distribution(stop.stage for stop in stops),
            "kind": _distribution(stop.kind for stop in stops),
        },
    }


def _run_detail(comment: Comment, record: RunRecord) -> JsonObject:
    return {
        "repository": comment.issue.repository,
        "issue_url": comment.issue.url,
        "comment_id": comment.id,
        "comment_url": comment.url,
        "started_at": _utc(record.started_at),
        "runtime": record.runtime,
        "model": record.model,
        "outcome": record.outcome,
        "active_minutes": record.active_minutes,
        "tasks": [task.model_dump(mode="json") for task in record.tasks],
        "stops": [stop.model_dump(mode="json") for stop in record.stops],
    }


def _report(args: argparse.Namespace) -> JsonObject:
    valid, issues, diagnostics = _collect(args.files, args.repository)
    selected = [
        (comment, comment.record) for comment in valid if comment.record is not None and _matches(comment.record, args)
    ]
    runs = [_run_detail(comment, record) for comment, record in selected]
    long_runs = sorted(
        (run for run in runs if run["active_minutes"] > args.active_over),
        key=lambda run: (-run["active_minutes"], run["repository"], run["comment_id"]),
    )
    counts = Counter(item["kind"] for item in diagnostics)
    return {
        "filters": {
            "repository": args.repository,
            "runtime": args.runtime,
            "model": args.model,
            "outcome": args.outcome,
            "since": _utc(args.since) if args.since is not None else None,
            "until": _utc(args.until) if args.until is not None else None,
            "active_over_minutes": args.active_over,
        },
        "issues": issues,
        "diagnostics": {"counts": {kind: counts[kind] for kind in DIAGNOSTICS}, "entries": diagnostics},
        "statistics": _statistics([record for _, record in selected]),
        "long_runs": long_runs,
        "runs": runs,
    }


def _cell(value: object) -> str:
    text = "未算出" if value is None else str(value)
    return json.dumps(text, ensure_ascii=False)[1:-1].replace("|", r"\|")


def _table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    return [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *("| " + " | ".join(map(_cell, row)) + " |" for row in rows),
    ]


def _render_table(report: JsonObject) -> str:
    filters = report["filters"]
    stats = report["statistics"]
    issues = report["issues"]
    result = [
        "## 適用条件（UTC）",
        *_table(("条件", "値"), ((name, "指定なし" if value is None else value) for name, value in filters.items())),
        "",
        f"有効 run {stats['run_count']} 件",
        f"対象 Issue {issues['total']} 件、有効な記録の無い Issue {issues['without_valid_runs']} 件",
        f"停止を含む run {stats['stops']['runs_with_stops']} 件、停止イベント {stats['stops']['event_count']} 件",
        "",
    ]
    outcome = stats["outcome"]
    rows: list[tuple[str, JsonObject, str]] = []
    for name in OUTCOMES:
        rate = outcome["rates"][name]
        outcome_value = f"{outcome['counts'][name]} 件、" + ("率は未算出" if rate is None else f"{rate:.1%}")
        rows.append((name, outcome, outcome_value))
    metrics = (
        ("能動時間（分）", stats["active_minutes"], ("median", "p90", "max")),
        ("利用者待ち時間（分）", stats["user_wait_minutes"], ("median", "sum")),
        ("再開回数", stats["resumes"], ("counts",)),
        ("レビューサイクル数", stats["review_cycles"], ("counts",)),
        ("停止工程", stats["stops"]["stage"], ("counts",)),
        ("停止種別", stats["stops"]["kind"], ("counts",)),
    )
    for name, metric, fields in metrics:
        values = "、".join(
            f"{field} " + ("未算出" if metric[field] is None else str(metric[field])) for field in fields
        )
        rows.append((name, metric, values))
    result.extend(
        _table(
            ("指標", "n", "欠損", "値", "標本"),
            ((name, m["n"], m["missing"], value, "参考値" if m["small_sample"] else "") for name, m, value in rows),
        )
    )
    result.extend(("", "## 診断（run の絞り込み前）"))
    result.extend(_table(("区分", "件数"), report["diagnostics"]["counts"].items()))
    if report["diagnostics"]["entries"]:
        result.extend(
            _table(
                ("区分", "repository", "コメント ID", "URL"),
                (
                    (item["kind"], item["repository"], item["comment_id"], " ".join(item["urls"]))
                    for item in report["diagnostics"]["entries"]
                ),
            )
        )
    result.extend(("", f"## 能動時間 {filters['active_over_minutes']:g} 分超"))
    result.extend(
        _table(
            ("開始（UTC）", "能動時間（分）", "Issue URL", "コメント URL"),
            (
                (run["started_at"], run["active_minutes"], run["issue_url"], run["comment_url"])
                for run in report["long_runs"]
            ),
        )
    )
    result.extend(("", "## 工程の自己申告と停止理由"))
    result.extend(
        _table(
            ("コメント URL", "工程（分）", "停止理由"),
            (
                (
                    run["comment_url"],
                    "、".join(f"{task['name']} ({task['minutes']:g})" for task in run["tasks"]),
                    "、".join(f"{stop['stage'] or '未観測'}/{stop['kind']} {stop['reason']}" for stop in run["stops"]),
                )
                for run in report["runs"]
                if run["tasks"] or run["stops"]
            ),
        )
    )
    return "\n".join(result)


def _date(value: str) -> datetime:
    try:
        date = datetime.fromisoformat(value)
        if date.utcoffset() is not None:
            return date.astimezone(UTC)
    except ValueError, OverflowError:
        pass
    raise argparse.ArgumentTypeError("ISO 8601 のタイムゾーン付き日時が必要です")


def _repository(value: str) -> str:
    if REPOSITORY.fullmatch(value) is None:
        raise argparse.ArgumentTypeError("owner/repo 形式が必要です")
    return value.casefold()


def _minutes(value: str) -> float:
    try:
        minutes = float(value)
        if math.isfinite(minutes) and minutes >= 0:
            return minutes
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("しきい値は 0 以上の有限の分数にしてください")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, epilog=LIMITS)
    parser.add_argument("files", type=Path, nargs="+", metavar="JSONL", help="抽出結果のファイル")
    parser.add_argument("--format", choices=("table", "json"), default="table", help="出力形式（既定 table）")
    parser.add_argument("--repository", type=_repository, metavar="OWNER/REPO", help="repository で絞り込む")
    parser.add_argument("--runtime", help="runtime で絞り込む")
    parser.add_argument("--model", help="model で絞り込む")
    parser.add_argument("--outcome", choices=OUTCOMES, help="outcome で絞り込む")
    parser.add_argument("--since", type=_date, help="この開始日時を含む")
    parser.add_argument("--until", type=_date, help="この開始日時を含まない")
    parser.add_argument("--active-over", type=_minutes, default=30.0, metavar="MINUTES", help="しきい値（既定 30 分）")
    args = parser.parse_args(argv)
    if args.since is not None and args.until is not None and args.since > args.until:
        parser.error("--since は --until 以下にしてください")
    try:
        report = _report(args)
        output = (
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
            if args.format == "json"
            else (_render_table(report))
        )
    except ValueError as error:
        print(f"run_record_stats: {error}", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
