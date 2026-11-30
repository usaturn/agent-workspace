#!/usr/bin/env python3
"""直接起動したセッションの C1 記録を読み、経過時間と観測済みの終了を集計する。"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import stat
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from . import agent_session
else:
    import agent_session

type JsonObject = dict[str, Any]
STATUSES = (agent_session.STATUS_FINISHED, agent_session.STATUS_INCOMPLETE, agent_session.STATUS_SPAWN_FAILED)
OUTCOMES = ("zero", "nonzero", "signal")
GIT_FIELDS = ("base_head", "changed_files", "added_lines", "deleted_lines", "binary_files", "untracked_files")


@dataclass
class Session:
    session_id: str
    agent: str
    model: str | None
    started_at: datetime
    status: str
    duration_seconds: float | None
    outcome: str | None
    exit_code: int | None
    signal: int | None
    git_end: JsonObject


def utc_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("タイムゾーンの指定が必要です")
    try:
        return parsed.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("UTC に換算できない時刻です") from exc


def source_path(path: Path | None) -> tuple[Path, bool]:
    if path is not None:
        return path, False
    override = os.environ.get(agent_session.STORE_ENV)
    if override is not None:
        if not Path(override).is_absolute() or {".", ".."}.intersection(override.split("/")):
            raise ValueError(f"{agent_session.STORE_ENV} に正規の絶対パスを指定してください")
        return Path(override), False
    default = agent_session.default_store()
    if default is None:
        raise ValueError("標準の保存先を解決できません")
    return default, True


def is_day(name: str) -> bool:
    try:
        return date.fromisoformat(name).isoformat() == name
    except ValueError:
        return False


def directory_error(error: OSError) -> None:
    raise error


def candidates(root: Path, default: bool) -> Iterator[tuple[Path, int | None]]:
    try:
        mode = root.stat(follow_symlinks=False).st_mode
    except FileNotFoundError:
        if default:
            return
        raise
    if stat.S_ISREG(mode):
        yield root, None
    elif stat.S_ISDIR(mode):
        # day の fd から開くので、列挙後に日付ディレクトリが差し替わっても新しいリンクをたどらない。
        for directory, days, names, fd in os.fwalk(root, onerror=directory_error):
            if Path(directory) == root:
                days[:] = sorted(day for day in days if is_day(day))
                continue
            days.clear()
            for name in sorted(names):
                if re.fullmatch(r"session-[0-9a-f]{32}\.json", name):
                    yield Path(directory) / name, fd
    else:
        raise ValueError(f"通常ファイルまたはディレクトリを指定してください: {root}")


def reject_constant(value: str) -> None:
    raise ValueError(f"JSON に使えない値です: {value}")


def read_record(path: Path, dir_fd: int | None) -> JsonObject | None:
    name = path if dir_fd is None else path.name
    if not stat.S_ISREG(os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode):
        return None
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    with os.fdopen(fd, encoding="utf-8") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw: object = json.load(stream, parse_constant=reject_constant)
    if not isinstance(raw, dict):
        raise ValueError("記録が JSON オブジェクトではありません")
    return cast(JsonObject, raw)


def seconds(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if 0 <= value <= sys.float_info.max:
        return float(value)
    return None


def git_observation(value: object) -> JsonObject:
    source = cast(JsonObject, value) if isinstance(value, dict) else {}
    result: JsonObject = {}
    for key in GIT_FIELDS:
        item = source.get(key)
        valid = isinstance(item, str) and bool(item) if key == "base_head" else type(item) is int and item >= 0
        result[key] = item if valid else None
    reasons = source.get("reasons")
    result["reasons"] = (
        {k: v for k, v in cast(JsonObject, reasons).items() if isinstance(v, str)} if isinstance(reasons, dict) else {}
    )
    return result


def parse_session(
    raw: JsonObject, since: datetime | None, until: datetime | None, errors: list[str]
) -> Session | None:
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != 1:
        raise ValueError("未対応の schema_version")
    session_id, agent, model = raw.get("session_id"), raw.get("agent"), raw.get("model")
    if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{32}", session_id):
        raise ValueError("session_id が不正です")
    if not isinstance(agent, str) or (not agent and raw.get("agent_source") != "command_name"):
        raise ValueError("agent が不正です")
    if "model" not in raw or (model is not None and (not isinstance(model, str) or not model)):
        raise ValueError("model が不正です")
    status = raw.get("status")
    if status not in STATUSES:
        raise ValueError("status が不正です")
    try:
        started_at = utc_time(raw["started_at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("started_at が不正です") from exc
    if (since is not None and started_at < since) or (until is not None and started_at >= until):
        return None

    duration = outcome = code = signal = None
    if status == agent_session.STATUS_FINISHED:
        duration = seconds(raw.get("duration_seconds"))
        if duration is None:
            errors.append("duration_seconds が欠損または不正です")
        code, signal = raw.get("exit_code"), raw.get("signal")
        if type(code) is int and code >= 0 and "signal" in raw and signal is None:
            outcome = "zero" if code == 0 else "nonzero"
        elif type(signal) is int and signal > 0 and "exit_code" in raw and code is None:
            outcome = "signal"
        else:
            errors.append("exit_code と signal が未観測または不整合です")
            code = signal = None
    return Session(
        session_id,
        agent,
        model,
        started_at,
        status,
        duration,
        outcome,
        code,
        signal,
        git_observation(raw.get("git_end")),
    )


def sample(n: int, total: int) -> JsonObject:
    return {"n": n, "missing": total - n, "small_sample": n < 5}


def statistics(records: Sequence[Session]) -> JsonObject:
    statuses = Counter(item.status for item in records)
    finished = [item for item in records if item.status == agent_session.STATUS_FINISHED]
    durations = sorted(item.duration_seconds for item in finished if item.duration_seconds is not None)
    n = len(durations)
    median = None
    if n:
        lower, upper = durations[(n - 1) // 2], durations[n // 2]
        median = lower + (upper - lower) / 2
    counts = Counter(item.outcome for item in finished if item.outcome is not None)
    observed = counts.total()
    git: JsonObject = {}
    for key in GIT_FIELDS:
        valid = sum(item.git_end[key] is not None for item in finished)
        reasons = Counter(item.git_end["reasons"][key] for item in finished if key in item.git_end["reasons"])
        git[key] = {**sample(valid, len(finished)), "reasons": dict(sorted(reasons.items()))}
    return {
        "count": len(records),
        "small_sample": len(records) < 5,
        "status": {key: statuses[key] for key in STATUSES},
        "duration_seconds": {
            **sample(n, len(finished)),
            "median": median,
            "p90": durations[math.ceil(0.9 * n) - 1] if n else None,
            "max": durations[-1] if n else None,
        },
        "outcome": {
            **sample(observed, len(finished)),
            "counts": {k: counts[k] for k in OUTCOMES},
            "rates": {k: counts[k] / observed if observed else None for k in OUTCOMES},
        },
        "git_end": git,
    }


def report(args: argparse.Namespace) -> JsonObject:
    records: list[Session] = []
    diagnostics: list[dict[str, str]] = []
    for path, dir_fd in candidates(*source_path(args.path)):
        errors: list[str] = []
        try:
            raw = read_record(path, dir_fd)
            if raw is not None and (record := parse_session(raw, args.since, args.until, errors)) is not None:
                records.append(record)
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            errors.append(f"記録を読み取れません ({type(exc).__name__})")
        except ValueError as exc:
            errors.append(str(exc))
        diagnostics.extend({"source": str(path), "reason": error} for error in errors)

    agents: defaultdict[str, list[Session]] = defaultdict(list)
    models: defaultdict[tuple[str, str | None], list[Session]] = defaultdict(list)
    long: list[JsonObject] = []
    for item in sorted(records, key=lambda item: (item.started_at, item.session_id)):
        agents[item.agent].append(item)
        models[item.agent, item.model].append(item)
        if item.duration_seconds is not None and item.duration_seconds > args.threshold_seconds:
            long.append({**asdict(item), "started_at": item.started_at.isoformat()})
    return {
        "time_unit": "seconds",
        "since": args.since.isoformat() if args.since else None,
        "until": args.until.isoformat() if args.until else None,
        "threshold_seconds": args.threshold_seconds,
        "overall": statistics(records),
        "by_agent": [{"agent": key, **statistics(agents[key])} for key in sorted(agents)],
        "by_agent_model": [
            {"agent": agent, "model": model, **statistics(models[agent, model])}
            for agent, model in sorted(models, key=lambda key: (key[0], key[1] is not None, key[1] or ""))
        ],
        "long_sessions": long,
        "diagnostic_count": len(diagnostics),
        "diagnostics": diagnostics,
    }


def cell(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def sample_label(metric: JsonObject) -> str:
    return f"{metric['n']}{'*' if metric['small_sample'] else ''}/{metric['missing']}"


def table(data: JsonObject) -> str:
    rows = [
        f"経過時間（秒）  開始以上 {data['since']}  終了未満 {data['until']}  "
        f"長時間 > {data['threshold_seconds']} 秒  診断 {data['diagnostic_count']} 件",
        "* は n < 5 の参考値。n/欠損は終了済みセッションの内訳。モデルは起動時の指定値。",
        "対象\t件数\tfinished/incomplete/spawn_failed\t時間 n/欠損\t中央値\tP90\t最大\t終了 n/欠損\t"
        "0 件/率\t非0 件/率\tsignal 件/率",
    ]
    git_rows = ["対象\tGit 項目\tn/欠損\t記録された理由と件数"]
    groups = [("全体", data["overall"])]
    groups.extend((f"agent={cell(g['agent'])}", g) for g in data["by_agent"])
    groups.extend((f"agent={cell(g['agent'])}, model={cell(g['model'])}", g) for g in data["by_agent_model"])
    for label, group in groups:
        duration, outcome = group["duration_seconds"], group["outcome"]
        rows.append(
            "\t".join(
                [
                    label,
                    f"{group['count']}{'*' if group['small_sample'] else ''}",
                    "/".join(str(group["status"][k]) for k in STATUSES),
                    sample_label(duration),
                    *(cell(duration[k]) for k in ("median", "p90", "max")),
                    sample_label(outcome),
                    *(f"{outcome['counts'][k]}/{cell(outcome['rates'][k])}" for k in OUTCOMES),
                ]
            )
        )
        for field, metric in group["git_end"].items():
            git_rows.append(f"{label}\t{field}\t{sample_label(metric)}\t{cell(metric['reasons'])}")
    rows.extend(["", *git_rows, "", "長時間セッション"])
    columns = (
        "session_id",
        "agent",
        "model",
        "started_at",
        "duration_seconds",
        "status",
        "outcome",
        "exit_code",
        "signal",
    )
    rows.append("\t".join((*columns, *GIT_FIELDS, "reasons")))
    for entry in data["long_sessions"]:
        rows.append(
            "\t".join(
                [*(cell(entry[k]) for k in columns), *(cell(entry["git_end"][k]) for k in (*GIT_FIELDS, "reasons"))]
            )
        )
    rows.extend(f"{cell(item['source'])}\t{cell(item['reason'])}" for item in data["diagnostics"])
    return "\n".join(rows)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "経過時間には利用者待ちを含みます。終了コード0は子プロセスの正常終了を表します。"
            "Git の差分には開始前の変更や他者の変更を含むことがあります。"
        ),
    )
    parser.add_argument("path", type=Path, nargs="?", help="単一の記録または C1 の保存先")
    parser.add_argument("--format", choices=("table", "json"), default="table")
    parser.add_argument("--since", type=utc_time, help="開始時刻の下限（オフセット付き、含む）")
    parser.add_argument("--until", type=utc_time, help="開始時刻の上限（オフセット付き、含まない）")
    parser.add_argument("--threshold-seconds", type=float, default=1800, help="長時間とする秒数（超過のみ）")
    args = parser.parse_args(argv)
    if seconds(args.threshold_seconds) is None:
        parser.error("しきい値には有限の非負数を指定してください")
    if args.since and args.until and args.until < args.since:
        parser.error("--until は --since 以降にしてください")
    try:
        data = report(args)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    if args.format == "json":
        print(json.dumps(data, allow_nan=False))
    else:
        print(table(data).encode("utf-8", errors="backslashreplace").decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
