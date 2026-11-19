"""Real fake-CLI subprocesses; no agent runtime is invoked."""

import asyncio
import os
import signal
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import process
from tools.agent_runner.adapters import LaunchSpec
from tools.agent_runner.process import (
    ProcessResult,
    _Proc,  # pyright: ignore[reportPrivateUsage] - deterministic process-identity regression
    _read_proc,  # pyright: ignore[reportPrivateUsage] - identity-safe regression cleanup
    _stop_confirmed,  # pyright: ignore[reportPrivateUsage]
    _Tree,  # pyright: ignore[reportPrivateUsage]
    execute,
)


def launch(code: str, stdin: bytes = b"") -> LaunchSpec:
    return LaunchSpec((sys.executable, "-u", "-c", code), stdin)


def run(tmp_path: Path, spec: LaunchSpec, *, deadline: float = 5, secrets: tuple[str, ...] = ()) -> ProcessResult:
    return asyncio.run(
        execute(
            spec,
            cwd=tmp_path,
            env={"PATH": os.defpath, "OVERRIDE": "original"},
            deadline_seconds=deadline,
            stdout_path=tmp_path / "stdout",
            stderr_path=tmp_path / "stderr",
            cancel=threading.Event(),
            secrets=secrets,
            stop_grace_seconds=0.1,
        )
    )


# Shell interpolation, not closing stdin, or the wrong cwd/env loses the exact prompt.
def test_stdin_quotes_multiline_cwd_and_environment_are_literal(tmp_path: Path) -> None:
    prompt = b"'quoted' \"double\" $HOME; $(echo forbidden)\nsecond line\n"
    spec = launch(
        "import os,sys; assert os.getcwd() == os.environ['EXPECTED_CWD']; "
        "sys.stdout.buffer.write(sys.stdin.buffer.read()); sys.stderr.write(os.environ['EXTRA'])",
        prompt,
    )
    result = asyncio.run(
        execute(
            spec,
            cwd=tmp_path,
            env={"EXPECTED_CWD": str(tmp_path), "EXTRA": "literal"},
            deadline_seconds=5,
            stdout_path=tmp_path / "stdout",
            stderr_path=tmp_path / "stderr",
            cancel=threading.Event(),
        )
    )
    assert result.state is None
    assert result.exit_code == 0
    assert result.stop_confirmed
    assert result.elapsed_seconds > 0
    assert (tmp_path / "stdout").read_bytes() == prompt
    assert (tmp_path / "stderr").read_text() == "literal"


# Failing to start an independent session risks signaling the controller's process group.
def test_process_has_independent_session(tmp_path: Path) -> None:
    result = run(tmp_path, launch("import os; print(os.getpid(), os.getppid(), os.getpgrp(), os.getsid(0))"))
    pid, parent, group, session = map(int, (tmp_path / "stdout").read_text().split())
    assert parent == group == session
    assert pid != parent
    assert group != os.getpgrp()
    assert result.stop_confirmed


# Redacting each received chunk independently leaks a secret split across pipe reads.
def test_secrets_split_across_reads_are_redacted_on_both_pipes(tmp_path: Path) -> None:
    secret = "unique-credential-é-12345"
    code = """import os, sys, time
secret = sys.stdin.buffer.read()
for fd in (1, 2):
    os.write(fd, b'prefix|')
    for byte in secret:
        os.write(fd, bytes([byte]))
        time.sleep(0.01)
    os.write(fd, b'|tail:unique-cred')
"""
    result = run(tmp_path, launch(code, secret.encode()), secrets=(secret, "credential", ""))
    assert result.state is None
    for name in ("stdout", "stderr"):
        output = (tmp_path / name).read_bytes()
        assert secret.encode() not in output
        assert b"credential" not in output
        assert output.startswith(b"prefix|")
        assert output.endswith(b"|tail:unique-cred")


def test_control_eof_never_uses_successful_helper_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_launch = asyncio.create_subprocess_exec

    async def helper_without_report(*_: str, **kwargs: Any) -> asyncio.subprocess.Process:
        return await real_launch(sys.executable, "-c", "pass", **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", helper_without_report)
    result = run(tmp_path, launch("print('must not execute')"))
    assert result.state == "response_failed"
    assert result.exit_code is None
    assert result.stop_confirmed
    assert (tmp_path / "stdout").read_bytes() == b""


def test_command_does_not_inherit_private_control_socket(tmp_path: Path) -> None:
    code = """import os
for fd in os.listdir('/proc/self/fd'):
    try:
        target = os.readlink('/proc/self/fd/' + fd)
    except FileNotFoundError:
        continue
    if target.startswith('socket:'):
        print(target)
"""
    result = run(tmp_path, launch(code))
    assert result.state is None and result.stop_confirmed
    assert (tmp_path / "stdout").read_bytes() == b""


# A pre-set event must not spawn even a short-lived process with side effects.
def test_already_cancelled_does_not_spawn(tmp_path: Path) -> None:
    cancel = threading.Event()
    cancel.set()
    result = asyncio.run(
        execute(
            launch("from pathlib import Path; Path('spawned').touch()"),
            cwd=tmp_path,
            env={"PATH": os.defpath, "OVERRIDE": "original"},
            deadline_seconds=5,
            stdout_path=tmp_path / "stdout",
            stderr_path=tmp_path / "stderr",
            cancel=cancel,
        )
    )
    assert result.state == "interrupted"
    assert result.exit_code is None
    assert result.stop_confirmed
    assert not (tmp_path / "spawned").exists()


def alive(pid: int) -> bool:
    try:
        # Zombies cannot execute or mutate retained workspaces.
        # A pid reaped between open and read fails with ESRCH instead.
        state = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[0]
    except FileNotFoundError, ProcessLookupError:
        return False
    return state not in (b"Z", b"X")


async def wait_for(path: Path) -> None:
    async with asyncio.timeout(5):
        while not path.exists() or not path.read_text():
            await asyncio.sleep(0.01)


def test_immediate_exit_before_ownership_observation_stops_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_launch = asyncio.create_subprocess_exec
    children: list[_Proc] = []

    async def after_original_exit(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
        proc = await real_launch(*args, **kwargs)
        await wait_for(tmp_path / "leader.pid")
        leader = int((tmp_path / "leader.pid").read_text())
        # Hold delivery, not the command: the original CLI must be reaped before
        # execute constructs its ownership tree. The supervisor must still live.
        async with asyncio.timeout(2):
            while _read_proc(leader) is not None:
                await asyncio.sleep(0.001)
        child = _read_proc(int((tmp_path / "child.pid").read_text()))
        assert child is not None
        children.append(child)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", after_original_exit)
    spec = launch(
        "import os,subprocess,sys; open('leader.pid','w').write(str(os.getpid())); "
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        "open('child.pid','w').write(str(child.pid)); sys.exit(0)"
    )
    try:
        result = run(tmp_path, spec, deadline=3)
        assert result.stop_confirmed
        assert result.exit_code == 0
        assert result.state is None
        assert result.elapsed_seconds < 2
        assert all(not alive(child.pid) for child in children)
    finally:
        for child in children:
            current = _read_proc(child.pid)
            if current is not None and current.starttime == child.starttime and alive(child.pid):
                os.kill(child.pid, signal.SIGKILL)


# A normal leader exit is not completion when live children still hold the log pipes.
def test_leader_exit_stops_observed_descendants(tmp_path: Path) -> None:
    # Stage child.pid via os.replace so os.path.exists never exposes an empty file.
    code = """import os, signal, subprocess, sys, time
child = subprocess.Popen([sys.executable, '-u', '-c',
    'import os,pathlib,signal,time; os.setsid(); ' +
    'signal.signal(signal.SIGTERM, signal.SIG_IGN); '
    'pathlib.Path("child.pid.tmp").write_text(str(os.getpid())); '
    'os.replace("child.pid.tmp", "child.pid"); time.sleep(60)'])
while not os.path.exists('child.pid'):
    time.sleep(0.01)
# Give observation multiple scheduling opportunities before the leader exits.
time.sleep(0.3)
sys.exit(0)
"""
    result = run(tmp_path, launch(code), deadline=3)
    pid = int((tmp_path / "child.pid").read_text())
    try:
        assert result.state is None
        assert result.exit_code == 0
        assert result.stop_confirmed
        assert not alive(pid)
        assert result.elapsed_seconds < 3
    finally:
        if alive(pid):
            os.kill(pid, signal.SIGKILL)


# Deadlines must cover unread stdin and output drains, not only proc.wait().
def test_deadline_kills_term_resistant_leader(tmp_path: Path) -> None:
    spec = launch(
        "import os,signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        "open('leader.pid','w').write(str(os.getpid())); time.sleep(60)",
        b"p" * 2_000_000,
    )
    # The deadline includes supervisor and leader startup up to SIG_IGN and
    # leader.pid, which a loaded host stretches (#705); its length is not the
    # property. A deadline that skips stdin or drains waits for the 60 s sleep.
    result = run(tmp_path, spec, deadline=3)
    pid = int((tmp_path / "leader.pid").read_text())
    try:
        assert result.state == "timed_out"
        assert result.stop_confirmed
        assert result.exit_code == -signal.SIGKILL
        assert not alive(pid)
        assert result.elapsed_seconds < 30
    finally:
        if alive(pid):
            os.kill(pid, signal.SIGKILL)


# Cancellation of the coroutine must not skip the finally-based process teardown.
def test_coroutine_cancellation_stops_leader_and_escaped_descendant(tmp_path: Path) -> None:
    code = """import os, subprocess, sys, time
open('leader.pid','w').write(str(os.getpid()))
subprocess.Popen([sys.executable, '-u', '-c',
    'import os,time; os.setsid(); open("child.pid","w").write(str(os.getpid())); time.sleep(60)'])
time.sleep(60)
"""

    async def exercise() -> None:
        task = asyncio.create_task(
            execute(
                launch(code),
                cwd=tmp_path,
                env={"PATH": os.defpath, "OVERRIDE": "original"},
                deadline_seconds=10,
                stdout_path=tmp_path / "stdout",
                stderr_path=tmp_path / "stderr",
                cancel=threading.Event(),
            )
        )
        await wait_for(tmp_path / "child.pid")
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 3)

    asyncio.run(exercise())
    pids = [int((tmp_path / name).read_text()) for name in ("leader.pid", "child.pid")]
    try:
        assert all(not alive(pid) for pid in pids)
    finally:
        for pid in pids:
            if alive(pid):
                os.kill(pid, signal.SIGKILL)


# Cancellation while create_subprocess_exec is completing must never lose its PID.
def test_repeated_cancellation_during_launch_still_stops_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_launch = asyncio.create_subprocess_exec
    delivery = asyncio.Event()

    async def delayed_launch(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
        proc = await real_launch(*args, **kwargs)
        # Emulate a launch boundary that has created the OS process but has not
        # yet delivered it to execute. Preserve every real subprocess side effect.
        await delivery.wait()
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed_launch)

    async def exercise() -> None:
        task = asyncio.create_task(
            execute(
                launch("import os,time; open('leader.pid','w').write(str(os.getpid())); time.sleep(60)"),
                cwd=tmp_path,
                env={"PATH": os.defpath, "OVERRIDE": "original"},
                deadline_seconds=10,
                stdout_path=tmp_path / "stdout",
                stderr_path=tmp_path / "stderr",
                cancel=threading.Event(),
            )
        )
        await wait_for(tmp_path / "leader.pid")
        task.cancel()
        await asyncio.sleep(0.02)
        task.cancel()
        delivery.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 3)

    asyncio.run(exercise())
    pid = int((tmp_path / "leader.pid").read_text())
    try:
        assert not alive(pid)
    finally:
        if alive(pid):
            os.kill(pid, signal.SIGKILL)


# /proc comm names are arbitrary bytes; decoding the whole stat record hides live children.
def test_non_utf8_descendant_name_does_not_escape_tracking(tmp_path: Path) -> None:
    child_code = (
        "import ctypes,os,time; os.setsid(); "
        "ctypes.CDLL(None).prctl(15, b'\\xff ) child', 0, 0, 0); "
        "open('child.pid','w').write(str(os.getpid())); time.sleep(60)"
    )
    # Wait for the named child before giving the tracker its observation window.
    code = f"""import subprocess, sys, time
from pathlib import Path
subprocess.Popen([sys.executable, '-u', '-c', {child_code!r}])
pid_file = Path('child.pid')
while not pid_file.exists() or not pid_file.read_text().strip():
    time.sleep(0.01)
time.sleep(0.3)
"""
    result = run(tmp_path, launch(code))
    pid = int((tmp_path / "child.pid").read_text())
    try:
        assert result.state is None
        assert result.stop_confirmed
        assert not alive(pid)
    finally:
        if alive(pid):
            os.kill(pid, signal.SIGKILL)


def proc_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    snapshot: dict[int, _Proc],
) -> list[tuple[str, int]]:
    """Model /proc identities and intercept signals; never signal real victims."""
    signals: list[tuple[str, int]] = []

    def read(pid: int) -> _Proc | None:
        return snapshot.get(pid)

    def entries(_: Path) -> Iterator[Path]:
        return iter(Path(f"/proc/{pid}") for pid in snapshot)

    def kill(pid: int, _: int) -> None:
        signals.append(("pid", pid))

    def killpg(pid: int, _: int) -> None:
        signals.append(("group", pid))

    monkeypatch.setattr(process, "_read_proc", read)
    monkeypatch.setattr(Path, "iterdir", entries)
    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(os, "killpg", killpg)
    return signals


# Numeric PID/PGID matches alone must never adopt or signal a replacement process.
def test_reused_leader_group_is_not_signaled(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = {100: _Proc(100, 10, 1, 100, "S")}
    signals = proc_snapshot(monkeypatch, snapshot)
    tree = _Tree(100)
    snapshot.clear()
    snapshot.update(
        {
            100: _Proc(100, 20, 1, 100, "S"),
            101: _Proc(101, 21, 100, 100, "S"),
        }
    )
    tree.signal(signal.SIGTERM)
    assert signals == []
    assert tree.observed[100] == 10
    assert not _stop_confirmed(tree)


# Even in the genuine group, a recorded descendant's replacement is not ours.
def test_reused_descendant_identity_is_not_overwritten(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = {
        100: _Proc(100, 10, 1, 100, "S"),
        101: _Proc(101, 11, 100, 100, "S"),
    }
    signals = proc_snapshot(monkeypatch, snapshot)
    tree = _Tree(100)
    tree.live()
    snapshot[101] = _Proc(101, 30, 100, 100, "S")
    snapshot[102] = _Proc(102, 31, 101, 999, "S")
    tree.signal(signal.SIGTERM)
    assert signals == [("pid", 100)]
    assert tree.observed[101] == 11
    assert 102 not in tree.observed
    snapshot[100] = _Proc(100, 10, 1, 100, "Z")
    assert not _stop_confirmed(tree)


# A surviving observed group member anchors new orphans after the leader exits;
# without any identity anchor, stop must stay unconfirmed instead of killing them.
@pytest.mark.parametrize("observed_survivor", [False, True])
def test_group_after_leader_exit_requires_identity_anchor(
    monkeypatch: pytest.MonkeyPatch,
    observed_survivor: bool,
) -> None:
    snapshot = {
        100: _Proc(100, 10, 1, 100, "S"),
        101: _Proc(101, 11, 100, 100, "S"),
    }
    proc_snapshot(monkeypatch, snapshot)
    tree = _Tree(100)
    if observed_survivor:
        tree.live()
    snapshot.clear()
    if observed_survivor:
        snapshot[101] = _Proc(101, 11, 1, 100, "S")
    snapshot[102] = _Proc(102, 12, 1, 100, "S")
    assert {entry.pid for entry in tree.live()} == ({101, 102} if observed_survivor else set())
    assert not _stop_confirmed(tree)
    snapshot.clear()
    assert _stop_confirmed(tree) is observed_survivor
