"""Confirm a run's stop from its Linux process stamp and inherited run markers.

This is not a sandbox: a detached descendant that discards the marker can
escape observation. This module observes processes but never signals them.
"""

import os
import stat
import tempfile
from pathlib import Path
from typing import Final, Literal, Self

from pydantic import Field, model_validator

from tools.agent_runner.models import Identifier, Nonblank, StrictModel

RUNS_ENV: Final = "AGENT_RUNNER_RUNS"
RUN_STAMP: Final = "runner.json"
PROCESS_SCAN_UNSTABLE: Final = "processes disappeared before they could be checked on every process scan"
_PROC: Final = Path("/proc")
_PROC_SCAN_PASSES: Final = 8
_NOT_A_DIRECTORY: Final = "the artifact directory is not a directory"
_UNREADABLE_STAMP: Final = "the run stamp is not readable"
_OWNER_MISMATCH: Final = "the run stamp does not match the recorded owner"
_UNREADABLE_PROCESS: Final = "the environment of a process of the same user cannot be read"


class ProcessStamp(StrictModel):
    boot_id: Nonblank
    pid_namespace: Nonblank
    pid: int = Field(gt=0)
    starttime: int = Field(ge=0)


class RunStamp(StrictModel):
    schema_version: Literal[1] = 1
    run_id: Identifier
    owner: ProcessStamp


_StopState = Literal["stopped", "running", "unknown"]
_StopEvidence = Literal["boot_changed", "not_launched", "no_live_process"]


class StopCheck(StrictModel):
    state: _StopState
    evidence: _StopEvidence | None
    reason: str | None
    run_id: str | None
    boot_id: str

    @model_validator(mode="after")
    def _check_state_fields(self) -> Self:
        if self.state == "stopped":
            if self.evidence is None or self.reason is not None:
                raise ValueError("a stopped check requires evidence and no reason")
        elif self.evidence is not None or self.reason is None:
            raise ValueError("a running or unknown check requires a reason and no evidence")
        return self


def _boot_id() -> str:
    try:
        boot_id = (_PROC / "sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except UnicodeDecodeError:
        raise OSError("the current boot ID is not readable") from None
    if not boot_id:
        raise OSError("the current boot ID is empty")
    return boot_id


def _pid_namespace() -> str:
    return os.readlink(_PROC / "self/ns/pid")


def _process_stat(process: Path) -> tuple[int, bool] | None:
    """Return (starttime, live), or None if the process disappeared."""
    try:
        raw = (process / "stat").read_bytes()
    except FileNotFoundError, ProcessLookupError:
        return None
    # comm can contain spaces, newlines and closing parentheses. After the
    # last closing parenthesis the fields start at state (field 3).
    _, delimiter, tail = raw.rpartition(b")")
    fields = tail.split()
    if not delimiter or len(fields) < 20:
        raise OSError("process stat is not readable")
    try:
        return int(fields[19]), fields[0] not in (b"Z", b"X")
    except ValueError:
        raise OSError("process stat is not readable") from None


def _live_starttime(process: Path) -> int | None:
    info = _process_stat(process)
    return info[0] if info is not None and info[1] else None


def current_stamp() -> ProcessStamp:
    """Identify this process, including across PID reuse and host restarts."""
    starttime = _live_starttime(_PROC / "self")
    if starttime is None:
        raise OSError("current process stat is not readable")
    return ProcessStamp(boot_id=_boot_id(), pid_namespace=_pid_namespace(), pid=os.getpid(), starttime=starttime)


def chain_runs(run_id: str, inherited: str | None) -> str:
    return f"{inherited}:{run_id}" if inherited else run_id


def write_run_stamp(artifact_dir: Path, run_id: str) -> RunStamp:
    """Publish a complete stamp without replacing an existing directory entry."""
    stamp = RunStamp(run_id=run_id, owner=current_stamp())
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=artifact_dir, prefix=f".{RUN_STAMP}.", delete_on_close=False
    ) as temporary:
        temporary.write(stamp.model_dump_json())
        temporary.flush()
        os.fsync(temporary.fileno())
        os.link(temporary.name, artifact_dir / RUN_STAMP)
    return stamp


class _NotArtifactDirectory(ValueError):
    pass


def read_run_stamp(artifact_dir: Path) -> RunStamp | None:
    """Return None for an absent stamp, and reject unreadable or invalid records."""
    try:
        directory = os.open(artifact_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    except NotADirectoryError:
        raise _NotArtifactDirectory(_NOT_A_DIRECTORY) from None
    except OSError, ValueError:
        raise ValueError(_UNREADABLE_STAMP) from None
    try:
        try:
            fd = os.open(RUN_STAMP, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise ValueError(_UNREADABLE_STAMP)
            return RunStamp.model_validate_json(source.read())
    except OSError, ValueError:
        raise ValueError(_UNREADABLE_STAMP) from None
    finally:
        os.close(directory)


def _real_uid(process: Path) -> int:
    for line in (process / "status").read_bytes().splitlines():
        if line.startswith(b"Uid:"):
            fields = line.split()
            if len(fields) >= 2 and fields[1].isdigit():
                return int(fields[1])
            break
    raise OSError("process status is not readable")


def _marked_process_state(run_id: str) -> _StopState | Literal["unstable"]:
    key = RUNS_ENV.encode() + b"="
    target = run_id.encode()
    uid = os.getuid()
    uncertain = False
    seen: set[tuple[str, int]] = set()
    for _ in range(_PROC_SCAN_PASSES):
        disappeared = False
        for process in _PROC.iterdir():
            if not process.name.isdecimal():
                continue
            try:
                info = _process_stat(process)
                if info is None:
                    disappeared = True
                    continue
                starttime, live = info
                identity = (process.name, starttime)
                if identity in seen:
                    continue
                # Track zombies by starttime too, so a lingering zombie
                # doesn't trigger another rescan unless its PID is reused.
                seen.add(identity)
                if not live:
                    disappeared = True
                    continue
                unreadable = False
                environ = b""
                try:
                    environ = (process / "environ").read_bytes()
                except PermissionError:
                    # A process can exit between stat and environ reads.
                    if _live_starttime(process) != starttime:
                        disappeared = True
                        continue
                    unreadable = _real_uid(process) == uid
                    if unreadable:
                        try:
                            os.readlink(process / "exe")
                        except FileNotFoundError:
                            # An exiting process can release its memory before
                            # stat reports it dead. Rescan for any marked child.
                            disappeared = True
                            continue
                        except OSError:
                            # Still unreadable unless the stat recheck below
                            # shows the process exited or the PID was reused.
                            pass
                # Reject evidence from a reused PID or a process that exited
                # before we could confirm which environment we read.
                if _live_starttime(process) != starttime:
                    disappeared = True
                elif unreadable:
                    uncertain = True
                elif any(
                    entry.startswith(key) and target in entry[len(key) :].split(b":") for entry in environ.split(b"\0")
                ):
                    return "running"
            except FileNotFoundError, ProcessLookupError:
                disappeared = True
            except OSError:
                # Failure to establish whether a visible process is relevant is
                # not stop evidence. Continue looking for a definite match.
                uncertain = True
        # A parent whose environment couldn't be checked may have left a
        # marked child absent from the earlier list. New unmarked processes
        # don't require another pass if their environments could be checked.
        if not disappeared:
            return "unknown" if uncertain else "stopped"
    return "unknown" if uncertain else "unstable"


def check_stopped(artifact_dir: Path, owner: ProcessStamp | None = None, *, launched: bool = False) -> StopCheck:
    """Check the recorded owner, then look for surviving marked processes.

    launched indicates independent evidence of a launch: a missing run stamp
    then cannot prove that no child was started.

    Raises OSError if the current boot ID cannot be read. Callers must treat
    this as a failed check, not as evidence of a stop.
    """
    boot_id = _boot_id()
    stamp: RunStamp | None = None

    def result(state: _StopState, *, evidence: _StopEvidence | None = None, reason: str | None = None) -> StopCheck:
        return StopCheck(
            state=state, evidence=evidence, reason=reason, run_id=stamp.run_id if stamp else None, boot_id=boot_id
        )

    try:
        stamp = read_run_stamp(artifact_dir)
        if stamp is not None and owner is not None and stamp.owner != owner:
            return result("unknown", reason=_OWNER_MISMATCH)
        recorded = stamp.owner if stamp is not None else owner
        if recorded is None:
            return result("unknown", reason="no process identity was recorded for this run")
        if recorded.boot_id != boot_id:
            return result("stopped", evidence="boot_changed")
        if recorded.pid_namespace != _pid_namespace():
            return result("unknown", reason="the run was recorded in another PID namespace")
        if _live_starttime(_PROC / str(recorded.pid)) == recorded.starttime:
            return result("running", reason="the runner process is still running")
        if stamp is None:
            # The owner could have published the stamp and launched a child
            # between the initial read and the observation that it is gone.
            stamp = read_run_stamp(artifact_dir)
            if stamp is None:
                if launched:
                    return result("unknown", reason="the run stamp is missing although the runner started")
                return result("stopped", evidence="not_launched")
            if stamp.owner != recorded:
                return result("unknown", reason=_OWNER_MISMATCH)
        state = _marked_process_state(stamp.run_id)
    except _NotArtifactDirectory:
        return result("unknown", reason=_NOT_A_DIRECTORY)
    except ValueError:
        return result("unknown", reason=_UNREADABLE_STAMP)
    except OSError:
        return result("unknown", reason=_UNREADABLE_PROCESS)
    if state == "running":
        return result(state, reason="a process of the run is still running")
    if state == "unknown":
        return result(state, reason=_UNREADABLE_PROCESS)
    if state == "unstable":
        return result("unknown", reason=PROCESS_SCAN_UNSTABLE)
    return result(state, evidence="no_live_process")
