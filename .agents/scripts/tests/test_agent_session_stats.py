"""C1 の日付別保存先を CLI から読み、分類・選択の誤りを検出する。"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "agent_session_stats.py"
type Record = dict[str, Any]


def write_record(store: Path, record: Record) -> Path:
    day = store / record["started_at"][:10]
    day.mkdir(parents=True, exist_ok=True)
    path = day / f"session-{record['session_id']}.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


@pytest.fixture
def sessions(tmp_path: Path) -> Path:
    store = tmp_path / "sessions"
    # 期間の開始は UTC 23:59、終了は翌日 00:02。
    starts = ["01T23:59", "02T00:00", "02T00:01", "02T00:02"]
    durations = [1801, 1800, 1800.5, 1802, 0, 1, 2, 3, 4, 5, 6, 7, -1]
    exits = [0, 7, 130, None, 0, 0, 0, 0, 0, 0, 0, 0, 9]
    record: Record = {
        "schema_version": 1,
        "agent": "editor",
        "model": None,
        "status": "finished",
        "git_end": {"changed_files": 2, "added_lines": None, "reasons": {"added_lines": "undecodable"}},
    }
    for index, (duration, code) in enumerate(zip(durations, exits, strict=True)):
        record.update(
            session_id=f"{index + 1:032x}",
            started_at="2020-03-" + (starts[index] if index < len(starts) else "01T20:00") + ":00+00:00",
            exit_code=code,
            signal=15 if index in (3, 11) else None,
            duration_seconds=duration,
        )
        write_record(store, record)
    for index, status in enumerate(("incomplete", "spawn_failed"), 14):
        write_record(
            store,
            {
                **record,
                "session_id": f"{index:032x}",
                "model": "null",
                "agent": "editor" if status == "incomplete" else "",
                "agent_source": "specified" if status == "incomplete" else "command_name",
                "status": status,
                "duration_seconds": None,
                "exit_code": None,
                "signal": None,
                "git_end": None,
            },
        )
    record.pop("model")
    write_record(store, {**record, "session_id": f"{16:032x}"})
    (store / "2020-03-01" / f"session-{17:032x}.json").write_bytes(b"{")
    return store


def report(store: Path, *options: str) -> Record:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(store), "--format", "json", *options],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def test_metrics_keep_independent_observations(sessions: Path) -> None:
    data = report(sessions)
    overall = data["overall"]
    assert overall["count"] == 15
    assert overall["status"] == {"finished": 13, "incomplete": 1, "spawn_failed": 1}
    duration = overall["duration_seconds"]
    # 昇順は 0..7, 1800, 1800.5, 1801, 1802。中央値は6番目と7番目、P90は11番目。
    assert (duration["n"], duration["missing"], duration["median"], duration["p90"], duration["max"]) == (
        12,
        1,
        5.5,
        1801,
        1802,
    )
    outcome = overall["outcome"]
    assert (outcome["n"], outcome["missing"]) == (12, 1)
    assert outcome["counts"] == {"zero": 8, "nonzero": 3, "signal": 1}
    assert outcome["rates"] == {"zero": 8 / 12, "nonzero": 3 / 12, "signal": 1 / 12}
    assert overall["git_end"]["changed_files"]["n"] == 13
    missing = overall["git_end"]["added_lines"]
    assert (missing["n"], missing["missing"], missing["reasons"]) == (0, 13, {"undecodable": 13})
    assert [(g["agent"], g["count"]) for g in data["by_agent"]] == [("", 1), ("editor", 14)]
    unnamed, unspecified, literal_null = data["by_agent_model"]
    assert (unnamed["agent"], unnamed["model"], unnamed["count"]) == ("", "null", 1)
    assert (unspecified["agent"], unspecified["model"], unspecified["count"]) == ("editor", None, 13)
    assert (literal_null["model"], literal_null["count"]) == ("null", 1)
    empty = literal_null["duration_seconds"]
    assert (empty["n"], empty["missing"], empty["small_sample"]) == (0, 0, True)
    assert empty["median"] is empty["p90"] is empty["max"] is None
    assert set(literal_null["outcome"]["rates"].values()) == {None}
    diagnostics = data["diagnostics"]
    assert {Path(item["source"]).stem for item in diagnostics if item["reason"]} == {
        f"session-{index:032x}" for index in (12, 13, 16, 17)
    }
    assert data["diagnostic_count"] == len(diagnostics)


def snapshot(store: Path) -> dict[Path, tuple[bytes, int]]:
    return {
        file.relative_to(store): (file.read_bytes(), file.stat().st_mtime_ns)
        for file in store.glob("*/*")
        if file.is_file() and not file.is_symlink() and not file.parent.is_symlink()
    }


def test_selection_uses_start_time_and_leaves_records_untouched(sessions: Path, tmp_path: Path) -> None:
    day = sessions / "2020-03-01"
    first = day / f"session-{1:032x}.json"
    (day / ".session-scratch.tmp").write_bytes(first.read_bytes())
    (day / f"session-{100:032x}.json").symlink_to(first)
    (sessions / "2020-03-03").symlink_to(day, target_is_directory=True)
    options = ("--since", "2020-03-02T08:59:00+09:00", "--until", "2020-03-02T09:02:00+09:00")
    original = snapshot(sessions)
    data = report(sessions, *options)
    assert snapshot(sessions) == original
    assert data["overall"]["count"] == 3
    assert [item["session_id"] for item in data["long_sessions"]] == [f"{index:032x}" for index in (1, 3)]
    assert data["long_sessions"][1]["exit_code"] == 130
    assert data["long_sessions"][0]["git_end"]["reasons"]["added_lines"] == "undecodable"

    # 同じパスにファイルを逆順で作る。診断に出る入力元も同じになる。
    sessions.rename(tmp_path / "original")
    for relative, (content, _) in reversed(list(original.items())):
        path = sessions / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    (day / f"session-{100:032x}.json").symlink_to(first)
    (sessions / "2020-03-03").symlink_to(day, target_is_directory=True)
    assert report(sessions, *options) == data
