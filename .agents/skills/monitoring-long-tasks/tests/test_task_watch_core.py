"""Issue #598: task_watch の判定の優先順と、進捗 JSONL の読み取り。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "task_watch.py"
SPEC = importlib.util.spec_from_file_location("task_watch", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
watch = importlib.util.module_from_spec(SPEC)
# dataclass と pydantic は注釈の解決にモジュールの登録を要する。
sys.modules["task_watch"] = watch
SPEC.loader.exec_module(watch)


def obs(**values: Any) -> Any:
    fields: dict[str, Any] = {
        "elapsed": 0.0,
        "exited": False,
        "exit_code": None,
        "result_present": False,
        "since_substantive": 0.0,
        "safety_signature": None,
        "max_failure_count": 0,
        "investigation_in_reserve": False,
    }
    fields.update(values)
    return watch.Observation(**fields)


def test_exit_is_completed_only_with_zero_and_declared_result() -> None:
    policy = watch.Policy(deadline_seconds=10, stop="TERM", result_file="/r.json")

    assert watch.decide(policy, obs(exited=True, exit_code=0, result_present=True)) == ("completed", "")
    assert watch.decide(policy, obs(exited=True, exit_code=1, result_present=True)) == ("exited_incomplete", "")


def test_progress_reader_counts_only_complete_lines(tmp_path: Path) -> None:
    # 安全の失敗の記録が 2 回に分けて書かれても、書きかけの行を消費せずに次の読み取りで拾う。
    path = tmp_path / "progress.jsonl"
    path.write_text('{"kind": "failure", "class": "safety", "signature": "unknown-send"', encoding="utf-8")
    state = watch.ProgressState()
    watch.read_progress(path, state, elapsed=1.0, reserve_from=None)
    with path.open("a", encoding="utf-8") as stream:
        stream.write("}\n")

    watch.read_progress(path, state, elapsed=2.0, reserve_from=None)

    assert state.safety_signature == "unknown-send"


def test_line_longer_than_read_limit_is_skipped_and_later_records_are_read(tmp_path: Path) -> None:
    path = tmp_path / "progress.jsonl"
    long_item = "x" * (watch.READ_LIMIT_BYTES * 3 // 2)
    path.write_text(
        f'{{"kind": "progress", "items": ["{long_item}"]}}\n'
        '{"kind": "failure", "class": "safety", "signature": "unknown-send"}\n',
        encoding="utf-8",
    )
    state = watch.ProgressState()

    watch.read_progress(path, state, elapsed=1.0, reserve_from=None)

    assert (state.invalid_records, state.safety_signature, state.offset) == (1, "unknown-send", path.stat().st_size)
