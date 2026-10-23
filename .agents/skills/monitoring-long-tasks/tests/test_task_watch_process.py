"""Issue #598: task_watch が実プロセスを宣言どおりに判定・停止することを fake CLI で確かめる。"""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "task_watch.py"
FAKE = Path(__file__).resolve().parent / "fake_worker.py"
SPEC = importlib.util.spec_from_file_location("task_watch", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
watch = importlib.util.module_from_spec(SPEC)
sys.modules["task_watch"] = watch
SPEC.loader.exec_module(watch)


def proc_starttime(pid: int) -> int:
    return int(Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[19])


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[0]
    except OSError:
        return False
    return state not in (b"Z", b"X")


def fake_argv(tmp_path: Path, mode: str, *, partial: bool = False) -> list[str]:
    argv = [
        sys.executable,
        str(FAKE),
        mode,
        str(tmp_path / "progress.jsonl"),
        str(tmp_path / "result.json"),
        str(tmp_path / "state"),
    ]
    if partial:
        argv.append(str(tmp_path / "partial.md"))
    return argv


def watch_argv(tmp_path: Path, mode: str, *options: str, partial: bool = False) -> list[str]:
    return [
        sys.executable,
        str(SCRIPT),
        "run",
        "--state-dir",
        str(tmp_path / "state"),
        "--poll-seconds",
        "0.05",
        "--progress-file",
        str(tmp_path / "progress.jsonl"),
        *options,
        "--",
        *fake_argv(tmp_path, mode, partial=partial),
    ]


def run_watch(tmp_path: Path, mode: str, *options: str, partial: bool = False) -> tuple[int, dict[str, Any]]:
    completed = subprocess.run(
        watch_argv(tmp_path, mode, *options, partial=partial), capture_output=True, text=True, timeout=60
    )
    final = json.loads((tmp_path / "state" / "final.json").read_text(encoding="utf-8"))
    return completed.returncode, final


def call(*args: str) -> tuple[int, dict[str, Any]]:
    completed = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60)
    return completed.returncode, json.loads(completed.stdout)


def wait_for(path: Path, timeout: float = 10.0) -> None:
    until = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < until, f"{path} did not appear"
        time.sleep(0.05)


def test_safety_failure_stops_at_first_record(tmp_path: Path) -> None:
    code, final = run_watch(tmp_path, "safety", "--deadline-seconds", "20", "--stop", "TERM")

    assert (code, final["decision"], final["reason"]) == (1, "stopped", "safety")
    # 期限で止めても final の理由は safety になるので、期限より前に止めたことを確かめる。
    assert final["deadline_exceeded"] is False


def test_deadline_stops_even_while_progressing(tmp_path: Path) -> None:
    code, final = run_watch(
        tmp_path, "endless", "--deadline-seconds", "2", "--no-progress-seconds", "1", "--stop", "INT"
    )

    assert (code, final["decision"], final["reason"]) == (1, "stopped", "deadline")
    assert final["stop"]["signal"] == "SIGINT" and final["stop"]["confirmed"] is True
    assert final["substantive_items"] > 3


def test_unstoppable_worker_is_held_and_left_running(tmp_path: Path) -> None:
    code, final = run_watch(
        tmp_path, "ignore-term", "--deadline-seconds", "1", "--stop", "TERM", "--stop-grace-seconds", "0.5"
    )
    pid = final["target"]["pid"]
    try:
        assert (code, final["decision"], final["reason"]) == (3, "hold", "deadline")
        assert final["stop"]["confirmed"] is False and pid in final["residual_pids"]
        assert alive(pid)
    finally:
        os.killpg(pid, signal.SIGKILL)


def test_undeclared_stop_never_signals(tmp_path: Path) -> None:
    # fake は watcher が期限で hold と判定するまで生きるので、観測の順序が時間に依存しない。
    code, final = run_watch(tmp_path, "undeclared", "--deadline-seconds", "0.3", "--stop", "none")

    assert (code, final["decision"], final["stop"]) == (0, "completed", None)
    assert not (tmp_path / "got-signal").exists()


def test_records_written_while_stopping_reach_the_final(tmp_path: Path) -> None:
    code, final = run_watch(
        tmp_path,
        "save-on-stop",
        "--deadline-seconds",
        "1",
        "--stop",
        "TERM",
        "--stop-grace-seconds",
        "2",
        partial=True,
    )

    assert (code, final["decision"], final["reason"]) == (1, "stopped", "safety")
    assert final["stop"]["confirmed"] is True
    assert "shutdown-safety" in final["failures"]
    assert final["partial_results"] == [str(tmp_path / "partial.md")]


def test_records_written_by_the_group_after_exit_reach_the_final(tmp_path: Path) -> None:
    code, final = run_watch(
        tmp_path,
        "late-child",
        "--deadline-seconds",
        "20",
        "--stop",
        "TERM",
        "--stop-grace-seconds",
        "2",
        partial=True,
    )
    try:
        assert (code, final["decision"], final["reason"]) == (1, "exited_incomplete", "safety")
        assert "shutdown-safety" in final["failures"]
        assert final["partial_results"] == [str(tmp_path / "partial.md")]
    finally:
        if final["residual_pids"]:
            os.killpg(final["target"]["pid"], signal.SIGKILL)


def test_status_sees_the_group_after_the_watcher_is_killed(tmp_path: Path) -> None:
    watcher = subprocess.Popen(
        watch_argv(
            tmp_path, "stop-leader-child", "--deadline-seconds", "60", "--stop", "INT", "--stop-grace-seconds", "10"
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    target_pid: int | None = None
    try:
        wait_for(tmp_path / "state" / "declaration.json")
        declaration = json.loads((tmp_path / "state" / "declaration.json").read_text(encoding="utf-8"))
        target_pid = int(declaration["target"]["pid"])
        wait_for(tmp_path / "leader-ready")
        wait_for(tmp_path / "child.pid")
        child_pid = int((tmp_path / "child.pid").read_text(encoding="utf-8"))
        watcher.send_signal(signal.SIGINT)
        until = time.monotonic() + 5
        while alive(target_pid):
            assert time.monotonic() < until, "leader did not exit on SIGINT"
            time.sleep(0.05)
        watcher.kill()
        assert watcher.wait(timeout=10) == -signal.SIGKILL
        assert alive(child_pid)
        assert not (tmp_path / "state" / "final.json").exists()

        code, status = call("status", "--state-dir", str(tmp_path / "state"))

        assert (code, status["watcher_alive"], status["target_alive"]) == (0, False, True)
        assert status["target_group_pids"] == [child_pid]
    finally:
        if watcher.poll() is None:
            watcher.kill()
        watcher.wait()
        if target_pid is not None:
            try:
                os.killpg(target_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_processes_left_in_the_group_after_exit_are_held(tmp_path: Path) -> None:
    code, final = run_watch(
        tmp_path, "orphan-child", "--deadline-seconds", "20", "--stop", "TERM", "--stop-grace-seconds", "1"
    )
    try:
        assert (code, final["decision"], final["reason"]) == (3, "hold", "residual_processes")
        assert final["target"]["exit_code"] == 0 and final["residual_pids"]
        assert all(alive(pid) for pid in final["residual_pids"])
    finally:
        os.killpg(final["target"]["pid"], signal.SIGKILL)


def test_stop_refuses_unrelated_and_reused_pids(tmp_path: Path) -> None:
    sleeper = subprocess.Popen(["sleep", "30"])
    # コマンドラインだけを見れば watcher に見えるプロセス。starttime の照合だけが拒否する。
    lookalike = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "task_watch.py"])
    try:
        cases = {
            "unrelated": (sleeper.pid, proc_starttime(sleeper.pid)),
            "reused": (lookalike.pid, proc_starttime(lookalike.pid) + 1),
        }
        for name, (pid, starttime) in cases.items():
            state = tmp_path / name
            state.mkdir()
            declaration = watch.Declaration(
                schema_version=1,
                created_at="2026-10-10T00:00:00Z",
                state_dir=str(state),
                cwd=str(tmp_path),
                argv=("sleep", "30"),
                policy=watch.Policy(deadline_seconds=10, stop="TERM", stop_grace_seconds=1),
                watcher=watch.Identity(pid=pid, starttime=starttime),
                target=watch.Identity(pid=sleeper.pid, starttime=proc_starttime(sleeper.pid)),
            )
            (state / "declaration.json").write_text(declaration.model_dump_json(), encoding="utf-8")

            code, output = call("stop", "--state-dir", str(state))

            assert (code, output.get("refused")) == (2, True), name
        assert sleeper.poll() is None and lookalike.poll() is None
    finally:
        for process in (sleeper, lookalike):
            process.kill()
            process.wait()


def test_existing_state_dir_is_not_reused(tmp_path: Path) -> None:
    # 既存の state dir（前の run のもの）を再利用せず、中身にも触れない。
    state = tmp_path / "state"
    state.mkdir()
    (state / "keep").write_text("x", encoding="utf-8")
    argv = [sys.executable, str(SCRIPT), "run", "--state-dir", str(state), "--stop", "TERM"]
    completed = subprocess.run([*argv, "--deadline-seconds", "5", "--", "true"], capture_output=True, timeout=30)
    assert completed.returncode != 0
    assert [path.name for path in state.iterdir()] == ["keep"]
