"""抽出 JSONL を集計 CLI に渡し、結果が黙って変わるケースを確かめる。"""

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "run_record_stats.py"
WORKSPACE = "usaturn/agent-workspace"
OTHER_REPO = "usaturn/maatlog"


def _issue_url(repository: str, number: int = 17) -> str:
    return f"https://github.com/{repository}/issues/{number}"


def _entry(
    repository: str, comment_id: int, status: str, value: Any = None, *, version: int | None = 1
) -> dict[str, Any]:
    return {
        "id": comment_id,
        "url": f"{_issue_url(repository)}#issuecomment-{comment_id}",
        "created_at": "2026-10-03T01:00:00Z",
        "extraction": {"status": status, "version": version, "value": value, "line": 2, "reason": None},
    }


def _run(minutes: int, **changes: Any) -> dict[str, Any]:
    return {
        "issue": {"repository": WORKSPACE, "number": 17},
        "skill": "issue-to-pr",
        "session": "same-session",
        "runtime": "codex",
        "model": "model-a",
        "started_at": "2026-10-01T00:00:00Z",
        "ended_at": "2026-10-03T23:00:00Z",
        "outcome": "merged",
        "active_minutes": minutes,
        "user_wait_minutes": 0,
        "tasks": [{"name": "準備 | 読み込み\n集計", "minutes": 0}],
        "actual_size": "M",
        "stops": [],
        "resumes": 0,
        "review_cycles": 0,
        "pr": f"https://github.com/{WORKSPACE}/pull/22",
        **changes,
    }


def _row(
    repository: str, records: list[dict[str, Any]], *, number: int = 17, unreadable: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "repository": repository,
        "number": number,
        "url": _issue_url(repository, number),
        "run_records": records,
        "unreadable_comments": unreadable or [],
        "metadata": {"status": "broken"},
        "check": False,
        "evaluations": "unused",
    }


@pytest.fixture
def snapshots(tmp_path: Path) -> tuple[Path, Path]:
    times = [0, 1, 5, 8, 10, 12, 16, 20, 25, 30, 40, 65, 90]
    runs = [_run(minutes) for minutes in times]
    runs[0].update(
        started_at="2026-10-02T15:00:00Z",
        review_cycles=None,
        stops=[
            {"reason": "判断待ち\n再開", "kind": "expected", "stage": "plan"},
            {"reason": "旧記録", "kind": "unexpected"},
        ],
    )
    runs[1].update(started_at="2026-10-02T16:00:00Z", resumes=1, user_wait_minutes=5)
    runs[2].update(
        started_at="2026-10-02T16:00:00Z",
        outcome="stopped",
        pr=None,
        user_wait_minutes=9,
        stops=[{"reason": "検証の待機", "kind": "expected", "stage": "verify"}],
    )
    runs[3].update(started_at="2026-10-03T00:00:00Z")
    runs[4].update(outcome="pr_created")
    runs[5].update(started_at="2026-10-02T17:00:00Z", model="model-b")
    runs[6].update(started_at="2026-10-02T18:00:00Z", runtime="pi")

    first = [_entry(WORKSPACE, 101 + step, "ok", value) for step, value in enumerate(runs)]
    duplicate = deepcopy(first[0])
    duplicate["extraction"]["line"] = 30
    duplicate["extraction"]["value"]["stops"][1]["stage"] = None
    duplicate["extraction"]["value"]["issue"]["repository"] = WORKSPACE.upper()
    duplicate["extraction"]["value"]["started_at"] = "2026-10-03T00:00:00+09:00"

    eligible = _run(120, started_at="2026-10-02T16:30:00Z")
    first.extend((_entry(WORKSPACE, 190, "ok", eligible), _entry(WORKSPACE, 191, "ok", _run(88))))
    missing_time = _run(55)
    del missing_time["user_wait_minutes"]
    second = [
        duplicate,
        _entry(WORKSPACE, 190, "ok", {**eligible, "active_minutes": None}),
        _entry(WORKSPACE, 194, "broken"),
        _entry(WORKSPACE, 195, "unknown_version", version=2),
        _entry(WORKSPACE, 196, "ok", _run(56, issue={"repository": WORKSPACE, "number": 81})),
        _entry(WORKSPACE, 197, "ok", missing_time),
    ]
    unreadable = [_entry(WORKSPACE, comment_id, "broken", version=None) for comment_id in (191, 193)]
    paths = (tmp_path / "first.jsonl", tmp_path / "second.jsonl")
    rows = (
        [_row(WORKSPACE, first), _row(WORKSPACE, [], number=18)],
        [
            _row(WORKSPACE.upper(), second, unreadable=unreadable),
            _row(WORKSPACE.upper(), [], number=18),
            _row(
                OTHER_REPO,
                [
                    _entry(OTHER_REPO, 111, "ok", _run(40, issue={"repository": OTHER_REPO, "number": 17})),
                    _entry(OTHER_REPO, 198, "broken"),
                ],
            ),
        ],
    )
    for path, batch in zip(paths, rows, strict=True):
        path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in batch), "utf-8")
    return paths


def _report(paths: tuple[Path, Path], *options: str) -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--format", "json", *options, *(str(path) for path in paths)],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_summarizes_unique_valid_runs(snapshots: tuple[Path, Path]) -> None:
    report = _report(snapshots)
    stats = report["statistics"]
    assert report["issues"] == {"total": 3, "without_valid_runs": 1}
    assert stats["run_count"] == 14
    assert stats["outcome"]["counts"] == {"merged": 12, "pr_created": 1, "stopped": 1}
    assert stats["outcome"]["rates"]["merged"] == pytest.approx(12 / 14)
    assert stats["outcome"]["n"] == 14
    active = stats["active_minutes"]
    assert (active["n"], active["missing"], active["median"], active["p90"], active["max"]) == (14, 0, 18, 65, 90)
    waiting = stats["user_wait_minutes"]
    assert (waiting["n"], waiting["missing"], waiting["median"], waiting["sum"]) == (14, 0, 0, 14)
    assert stats["resumes"]["counts"] == {"0": 13, "1": 1}
    assert stats["review_cycles"]["counts"] == {"0": 13}
    assert (stats["review_cycles"]["n"], stats["review_cycles"]["missing"]) == (13, 1)
    stops = stats["stops"]
    assert (stops["runs_with_stops"], stops["event_count"]) == (2, 3)
    assert (stops["stage"]["n"], stops["stage"]["missing"]) == (2, 1)
    assert stops["stage"]["counts"] == {"plan": 1, "verify": 1}
    assert stops["kind"]["n"] == 3
    assert stops["kind"]["counts"] == {"expected": 2, "unexpected": 1}

    longer = report["long_runs"]
    assert [(run["active_minutes"], run["repository"]) for run in longer] == [
        (90, WORKSPACE),
        (65, WORKSPACE),
        (40, WORKSPACE),
        (40, OTHER_REPO),
    ]
    assert longer[0]["issue_url"] == _issue_url(WORKSPACE)
    assert longer[0]["comment_url"] == f"{_issue_url(WORKSPACE)}#issuecomment-113"
    assert report["runs"][0]["tasks"][0]["name"] == "準備 | 読み込み\n集計"
    assert report["runs"][0]["stops"][0]["reason"] == "判断待ち\n再開"
    assert report["diagnostics"]["counts"] == {
        "broken": 2,
        "unknown_version": 1,
        "unreadable_comments": 1,
        "invalid": 2,
        "conflict": 2,
    }
    entries = report["diagnostics"]["entries"]
    assert {(item["comment_id"], item["kind"]) for item in entries} == {
        (190, "conflict"),
        (191, "conflict"),
        (193, "unreadable_comments"),
        (194, "broken"),
        (195, "unknown_version"),
        (196, "invalid"),
        (197, "invalid"),
        (198, "broken"),
    }
    assert next(item for item in entries if item["comment_id"] == 193)["urls"] == [
        f"{_issue_url(WORKSPACE)}#issuecomment-193"
    ]


def test_filters_after_resolving_conflicts(snapshots: tuple[Path, Path]) -> None:
    reversed_paths = (snapshots[1], snapshots[0])
    assert _report(snapshots) == _report(reversed_paths)
    whole_repo = _report(snapshots, "--repository", WORKSPACE)
    selection = _report(
        reversed_paths,
        "--repository",
        WORKSPACE.upper(),
        "--runtime",
        "codex",
        "--model",
        "model-a",
        "--outcome",
        "merged",
        "--since",
        "2026-10-03T00:00:00+09:00",
        "--until",
        "2026-10-02T20:00:00-04:00",
    )
    assert [run["comment_id"] for run in selection["runs"]] == [101, 102]
    assert selection["statistics"]["run_count"] == 2
    cycles = selection["statistics"]["review_cycles"]
    assert (cycles["n"], cycles["missing"], cycles["small_sample"], cycles["counts"]) == (1, 1, True, {"0": 1})
    assert whole_repo["diagnostics"]["counts"]["broken"] == 1
    assert selection["diagnostics"] == whole_repo["diagnostics"]
    assert selection["issues"] == whole_repo["issues"]
