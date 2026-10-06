"""Linux process-group execution with bounded streaming and observed descendants.

This is not a sandbox: a malicious detached double-fork that escapes observation
cannot be contained without a cgroup. PID/starttime checks protect observed PIDs
against reuse; zombies are stopped for purposes of workspace retention.
"""

import asyncio
import os
import re
import signal
import stat
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, cast

from tools.agent_runner.adapters import LaunchSpec
from tools.agent_runner.models import State


@dataclass(frozen=True, slots=True)
class ProcessResult:
    state: State | None
    exit_code: int | None
    stop_confirmed: bool
    elapsed_seconds: float


@dataclass(frozen=True, slots=True)
class _Proc:
    pid: int
    starttime: int
    parent: int
    group: int
    state: str


def _read_proc(pid: int) -> _Proc | None:
    try:
        fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
        return _Proc(pid, int(fields[19]), int(fields[1]), int(fields[2]), fields[0].decode("ascii"))
    except OSError, ValueError, IndexError:
        return None


class _Tree:
    def __init__(self, pid: int) -> None:
        self.group = pid
        self.observed: dict[int, int] = {}
        leader = _read_proc(pid)
        self.leader_starttime = leader.starttime if leader is not None else None
        self.group_members: set[int] = set()
        self.uncertain = False
        if leader is not None:
            self.observed[pid] = leader.starttime
            if leader.group == self.group:
                self.group_members.add(pid)

    def live(self) -> list[_Proc]:
        snapshot: dict[int, _Proc] = {}
        for path in Path("/proc").iterdir():
            if path.name.isdecimal():
                entry = _read_proc(int(path.name))
                if entry is not None:
                    snapshot[entry.pid] = entry
        # A numeric PGID is not an identity: it may belong to a replacement
        # leader. Only original identities can anchor discovery of group peers.
        parents = {pid for pid, start in self.observed.items() if pid in snapshot and snapshot[pid].starttime == start}
        leader = snapshot.get(self.group)
        replacement = leader is not None and leader.starttime != self.leader_starttime
        anchored = not replacement and any(
            pid in parents and snapshot[pid].group == self.group for pid in self.group_members
        )
        group = {entry.pid for entry in snapshot.values() if entry.group == self.group}
        if any(
            snapshot[pid].state not in ("Z", "X")
            and (not anchored or self.observed.get(pid, snapshot[pid].starttime) != snapshot[pid].starttime)
            for pid in group
        ):
            # Ownership was lost. Retain this uncertainty even if the unknown
            # processes subsequently disappear; never claim a proven teardown.
            self.uncertain = True
        if anchored:
            members = {
                pid for pid in group if self.observed.get(pid, snapshot[pid].starttime) == snapshot[pid].starttime
            }
            parents.update(members)
            self.group_members.update(members)
        while True:
            descendants = {
                entry.pid
                for entry in snapshot.values()
                if entry.parent in parents and self.observed.get(entry.pid, entry.starttime) == entry.starttime
            }
            if descendants <= parents:
                break
            parents.update(descendants)
        for pid in parents:
            self.observed.setdefault(pid, snapshot[pid].starttime)
        return [
            entry
            for pid, start in self.observed.items()
            if (entry := snapshot.get(pid)) is not None and entry.starttime == start and entry.state not in ("Z", "X")
        ]

    def signal(self, sig: signal.Signals) -> None:
        live = self.live()
        # Never broadcast to a numeric group: even a currently genuine group
        # could contain a PID whose recorded identity was replaced. Signal only
        # individually observed identities, checking again immediately beforehand.
        for entry in live:
            # Recheck immediately before signaling an individually tracked PID.
            current = _read_proc(entry.pid)
            if current is not None and current.starttime == entry.starttime and current.state not in ("Z", "X"):
                try:
                    os.kill(entry.pid, sig)
                except OSError:
                    pass


def _stop_confirmed(tree: _Tree) -> bool:
    """Independent stop evidence; intentionally replaceable by safety tests."""
    return not tree.live() and not tree.uncertain


async def _stop(tree: _Tree, grace: float) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if _stop_confirmed(tree):
            return
        tree.signal(sig)
        until = time.monotonic() + max(0, grace)
        while time.monotonic() < until:
            if _stop_confirmed(tree):
                return
            await asyncio.sleep(0.01)


class _Redactor:
    def __init__(self, secrets: tuple[str, ...]) -> None:
        values = sorted({value.encode() for value in secrets if value}, key=len, reverse=True)
        self.pattern = re.compile(b"|".join(re.escape(value) for value in values)) if values else None
        self.keep = max((len(value) for value in values), default=1) - 1
        self.pending = b""

    def feed(self, chunk: bytes, *, final: bool = False) -> bytes:
        data = self.pending + chunk
        cutoff = len(data) if final else max(0, len(data) - self.keep)
        if self.pattern is None:
            self.pending = b""
            return data
        output = bytearray()
        position = 0
        for match in self.pattern.finditer(data):
            if match.start() >= cutoff:
                break
            output.extend(data[position : match.start()])
            output.extend(b"[REDACTED]")
            position = match.end()
        consumed = max(position, cutoff)
        output.extend(data[position:consumed])
        self.pending = data[consumed:]
        return bytes(output)


def redact_file(path: Path, secrets: tuple[str, ...]) -> bool:
    """Replace an owned, stopped regular artifact with a streaming redacted copy.

    Never follow links or block opening special files. False means the original
    may still contain credentials and must be reported, not silently archived.
    """
    temporary: Path | None = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode):
                return False
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix="redacted-", delete=False) as output:
                temporary = Path(output.name)
                redactor = _Redactor(secrets)
                while chunk := source.read(65536):
                    output.write(redactor.feed(chunk))
                output.write(redactor.feed(b"", final=True))
                output.flush()
                os.fsync(output.fileno())
        current = path.lstat()
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            return False
        os.replace(temporary, path)
        temporary = None
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass


async def _drain(reader: asyncio.StreamReader, output: BinaryIO, secrets: tuple[str, ...]) -> None:
    redactor = _Redactor(secrets)
    try:
        while chunk := await reader.read(65536):
            output.write(redactor.feed(chunk))
            output.flush()
    finally:
        output.write(redactor.feed(b"", final=True))
        output.flush()


async def _input(writer: asyncio.StreamWriter, data: bytes) -> None:
    try:
        # Don't enqueue an arbitrarily large prompt in the transport in one go.
        for offset in range(0, len(data), 65536):
            writer.write(data[offset : offset + 65536])
            await writer.drain()
    except BrokenPipeError, ConnectionResetError:
        pass
    finally:
        writer.close()


async def _finish(
    proc: asyncio.subprocess.Process,
    tree: _Tree,
    tasks: list[asyncio.Task[None]],
    grace: float,
) -> None:
    try:
        await _stop(tree, grace)
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # asyncio's public Process API cannot close inherited pipes. Closing the
        # underlying transport is necessary if an unobserved descendant holds
        # them open; never await proc.wait() indefinitely in that case.
        transport = cast(
            asyncio.SubprocessTransport,
            getattr(proc, "_transport"),  # noqa: B009 - Process has no public pipe-close API
        )
        transport.close()
        try:
            await asyncio.wait_for(proc.wait(), max(0.05, grace))
        except TimeoutError:
            pass


async def _shield_finish(task: asyncio.Task[None]) -> None:
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    task.result()
    if cancelled:
        raise asyncio.CancelledError


async def execute(
    spec: LaunchSpec,
    *,
    cwd: Path,
    env: dict[str, str],
    deadline_seconds: float,
    stdout_path: Path,
    stderr_path: Path,
    cancel: threading.Event,
    secrets: tuple[str, ...] = (),
    stop_grace_seconds: float = 0.3,
) -> ProcessResult:
    """Execute argv (never a shell), returning only safe status/stop evidence.

    The deadline includes stdin and pipe drains. Termination and bounded cleanup
    may extend elapsed time beyond that deadline. Logs contain redacted bytes
    only; retained artifacts are managed by the caller.
    """
    started = time.monotonic()
    proc: asyncio.subprocess.Process | None = None
    tree: _Tree | None = None
    tasks: list[asyncio.Task[None]] = []
    state: State | None = None
    try:
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            if cancel.is_set():
                return ProcessResult("interrupted", None, True, time.monotonic() - started)
            try:
                spawning = asyncio.create_task(
                    asyncio.create_subprocess_exec(
                        *spec.argv,
                        cwd=cwd,
                        env={**env, **spec.env},
                        start_new_session=True,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                )
                # Keep shielding even repeated cancellation until the launched
                # process identity is available for finally-based teardown.
                launch_cancelled = False
                while not spawning.done():
                    try:
                        await asyncio.shield(spawning)
                    except asyncio.CancelledError:
                        launch_cancelled = True
                proc = spawning.result()
                tree = _Tree(proc.pid)
                if launch_cancelled:
                    raise asyncio.CancelledError
                assert proc.stdout is not None and proc.stderr is not None and proc.stdin is not None
                tasks = [
                    asyncio.create_task(_drain(proc.stdout, stdout, secrets)),
                    asyncio.create_task(_drain(proc.stderr, stderr, secrets)),
                    asyncio.create_task(_input(proc.stdin, spec.stdin)),
                ]
                leader_stopped = False
                while True:
                    tree.live()
                    if cancel.is_set():
                        state = "interrupted"
                        break
                    if time.monotonic() - started >= deadline_seconds:
                        state = "timed_out"
                        break
                    if any(task.done() and not task.cancelled() and task.exception() is not None for task in tasks):
                        state = "response_failed"
                        break
                    if proc.returncode is not None:
                        if proc.returncode != 0:
                            state = "response_failed"
                        if not leader_stopped:
                            # Normal leader exit must stop live descendants too.
                            await _stop(tree, stop_grace_seconds)
                            leader_stopped = True
                        if all(task.done() for task in tasks):
                            break
                    await asyncio.sleep(0.01)
            except OSError, ValueError, TypeError:
                state = "launch_failed" if proc is None else "response_failed"
            finally:
                if proc is not None:
                    if tree is None:
                        tree = _Tree(proc.pid)
                    await _shield_finish(asyncio.create_task(_finish(proc, tree, tasks, stop_grace_seconds)))
    except OSError:
        state = "response_failed"
    return ProcessResult(
        state,
        proc.returncode if proc is not None else None,
        _stop_confirmed(tree) if tree is not None else True,
        time.monotonic() - started,
    )
