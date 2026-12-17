"""Issue #598: issue_budget.py が能動時間・checkpoint の期日・同じ失敗の回数を数える仕様。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "issue_budget.py"
SPEC = importlib.util.spec_from_file_location("issue_budget", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
budget = importlib.util.module_from_spec(SPEC)
sys.modules["issue_budget"] = budget
SPEC.loader.exec_module(budget)

T0 = datetime(2026, 10, 10, 0, 0, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def entries(*items: dict[str, Any]) -> list[Any]:
    return [budget.parse_entry(json.dumps(item, default=str)) for item in items]


def start(minutes: float = 0, **values: Any) -> dict[str, Any]:
    return {"event": "start", "at": at(minutes).isoformat(), "budget_minutes": 60, **values}


def event(name: str, minutes: float, **values: Any) -> dict[str, Any]:
    return {"event": name, "at": at(minutes).isoformat(), **values}


def test_user_wait_is_excluded_from_active_time() -> None:
    ledger = entries(start(), event("await-user", 10), event("resume", 40), event("end", 50))

    summary = budget.summarize(ledger, now=at(90))

    assert (summary.wall_seconds, summary.user_wait_seconds, summary.active_seconds) == (3000, 1800, 1200)
    assert summary.state == "ended"


def test_open_user_wait_counts_until_now() -> None:
    summary = budget.summarize(entries(start(), event("await-user", 10)), now=at(25))

    assert (summary.state, summary.user_wait_seconds, summary.active_seconds) == ("waiting_user", 900, 600)


def test_checkpoint_is_due_on_active_time_until_recorded() -> None:
    # 予算 60 分の 25%・75% は能動 15 分・45 分。10〜40 分の利用者待ち（30 分）で壁時計の 45 分・75 分に移る
    ledger = entries(start(checkpoint_percents=[25, 75]), event("await-user", 10), event("resume", 40))
    assert budget.summarize(ledger, now=at(44)).due_checkpoints == ()
    assert budget.summarize(ledger, now=at(46)).due_checkpoints == (25,)

    ledger += entries(event("checkpoint", 47, decision="continue", reason="x"))

    assert budget.summarize(ledger, now=at(74)).due_checkpoints == ()
    assert budget.summarize(ledger, now=at(76)).due_checkpoints == (75,)


def test_retry_limit_counts_same_reliability_signature() -> None:
    ledger = entries(
        start(retry_limit=1),
        event("failure", 1, failure_class="reliability", signature="timeout"),
        event("failure", 2, failure_class="reliability", signature="format"),
    )
    assert budget.summarize(ledger, now=at(3)).retry_limit_reached == ()

    ledger += entries(event("failure", 4, failure_class="reliability", signature="timeout"))
    summary = budget.summarize(ledger, now=at(5))

    assert summary.retry_limit_reached == ("timeout",)
    assert summary.failures["timeout"].count == 2
    assert summary.safety_failure is False


def test_single_safety_failure_is_reported() -> None:
    ledger = entries(start(), event("failure", 1, failure_class="safety", signature="unknown-send"))

    assert budget.summarize(ledger, now=at(2)).safety_failure is True


def test_entry_after_end_is_rejected() -> None:
    checkpoint = event("checkpoint", 2, decision="stop", reason="x")
    # end が無ければ同じ checkpoint を受け付ける（拒むのは end の後の記録だけ）
    budget.summarize(entries(start(), checkpoint), now=at(10))
    ledger = entries(start(), event("end", 1), checkpoint)

    with pytest.raises(budget.LedgerError) as raised:
        budget.summarize(ledger, now=at(10))

    assert raised.value.line == 3


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=30)


def test_cli_records_and_shows_budget(tmp_path: Path) -> None:
    ledger = str(tmp_path / "budget.jsonl")
    assert run("start", "--ledger", ledger, "--budget-minutes", "240").returncode == 0
    assert run("mark", "--ledger", ledger, "--event", "await-user").returncode == 0
    assert run("start", "--ledger", ledger, "--budget-minutes", "240").returncode == 2
    checkpoint = ("mark", "--ledger", ledger, "--event", "checkpoint", "--decision", "continue", "--reason", "x")
    assert run(*checkpoint).returncode == 2
    # resume の後は同じ checkpoint を受け付ける（拒んだのは待ちの最中の記録だけ。台帳も上書き・破損していない）
    assert run("mark", "--ledger", ledger, "--event", "resume").returncode == 0
    assert run(*checkpoint).returncode == 0


def test_cli_rejects_corrupted_ledger_with_line_number(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.jsonl"
    assert run("start", "--ledger", str(ledger), "--budget-minutes", "30").returncode == 0
    assert run("show", "--ledger", str(ledger)).returncode == 0
    with ledger.open("a", encoding="utf-8") as stream:
        stream.write("{not json\n")

    shown = run("show", "--ledger", str(ledger))

    assert shown.returncode == 2


def test_host_restart_interval_is_not_active_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = str(tmp_path / "budget.jsonl")
    clock = {"now": T0}
    monkeypatch.setattr(budget, "_now", lambda: clock["now"])

    def show() -> dict[str, Any]:
        capsys.readouterr()
        assert budget.main(["show", "--ledger", ledger]) == 0
        return json.loads(capsys.readouterr().out)

    # start は実際の boot_id を記録する（読めなければ再起動を検出できず、下の検査が失敗する）
    assert budget.main(["start", "--ledger", ledger, "--budget-minutes", "60"]) == 0
    # ホストが再起動した後の boot
    monkeypatch.setattr(budget, "current_boot_id", lambda: "boot-after-restart")
    clock["now"] = at(600)

    # 閉じていない ledger の末尾（最後の記録の後に再起動した区間）も数えない
    open_tail = show()
    assert (open_tail["active_seconds"], open_tail["host_restart_seconds"]) == (0, 36000)
    assert [item["excluded_seconds"] for item in open_tail["host_restarts"]] == [36000]

    # 再起動の後の最初の記録を mark が書く。その boot_id で区間を検出し、後の 20 分だけを数える
    checkpoint = ["mark", "--ledger", ledger, "--event", "checkpoint", "--decision", "continue", "--reason", "再開"]
    assert budget.main(checkpoint) == 0
    clock["now"] = at(620)
    assert budget.main(["mark", "--ledger", ledger, "--event", "end"]) == 0

    ended = show()
    assert (ended["wall_seconds"], ended["active_seconds"], ended["host_restart_seconds"]) == (37200, 1200, 36000)
    assert [item["excluded_seconds"] for item in ended["host_restarts"]] == [36000]


def test_interruption_is_excluded_once_even_when_it_overlaps_a_host_restart() -> None:
    # 1 つ目の中断（20〜50 分）は boot_id の無い start との隙間にある。ホストの再起動として外れないので中断として外す。
    # 2 つ目の中断（70〜100 分）は boot-a → boot-b の隙間（50〜100 分）にあり、
    # 再起動としてすでに外れるので追加で引かない。
    ledger = entries(
        start(),
        event("interruption", 50, since=at(20).isoformat(), reason="rate limit", boot_id="boot-a"),
        event("interruption", 100, since=at(70).isoformat(), reason="ログイン切れ", boot_id="boot-b"),
        event("end", 110, boot_id="boot-b"),
    )

    summary = budget.summarize(ledger, now=at(200))

    assert (summary.wall_seconds, summary.host_restart_seconds, summary.interruption_seconds) == (6600, 3000, 1800)
    assert summary.active_seconds == 1800
    assert [item.excluded_seconds for item in summary.interruptions] == [1800, 0]


def test_interruption_cannot_start_before_the_previous_entry() -> None:
    # 直前の記録（10 分の checkpoint）より前を始まりにすると、記録済みの区間と二重に引きうるので拒否する
    ledger = entries(
        start(),
        event("checkpoint", 10, decision="continue", reason="x"),
        event("interruption", 30, since=at(5).isoformat()),
    )

    with pytest.raises(budget.LedgerError) as raised:
        budget.summarize(ledger, now=at(40))

    assert raised.value.line == 3
