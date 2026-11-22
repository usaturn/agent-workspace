"""Private retention of the runner's redacted final responses."""

import errno
import os
import re
import stat
import tempfile
import tomllib
from collections.abc import Generator
from contextlib import contextmanager, suppress
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Final, Literal, cast, get_args

from tools.agent_runner.models import ResultShape, Runtime, State, StrictModel
from tools.agent_runner.workspace import (
    WorkspaceError,
    _git,  # pyright: ignore[reportPrivateUsage] - share the runner's Git timeout and routing isolation
    git_common_dir,
)

STORE_RELATIVE: Final = Path("tmp/agents/agent-runner-responses")
RETENTION_DAYS: Final = 30

_REPOSITORY = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"
_NUMBER = r"[1-9][0-9]*"
SUBJECT_REFERENCE = re.compile(rf"https://github\.com/{_REPOSITORY}/(?:pull|issues)/{_NUMBER}")
_PROMPT_REFERENCE = re.compile(
    rf"(?:{SUBJECT_REFERENCE.pattern}|(?<![A-Za-z0-9_.-]){_REPOSITORY}#{_NUMBER}|(?<![^\W_])(?<![#&])#{_NUMBER})(?!\d)"
)
_DAY_NAME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ENTRY_NAME = re.compile(r"([a-f0-9]{32})\.([a-f0-9]{32})\.attempt-([1-9][0-9]*)\.json")


class StoreUnavailable(Exception):
    """The store could not be located or safely used."""


class ResponseEntry(StrictModel):
    schema_version: Literal[1]
    saved_at: str
    run_id: str
    request_id: str
    attempt: int
    workflow: str
    role: str
    agent_id: str
    runtime: Runtime
    result_shape: ResultShape
    state: State
    subject_references: list[str]
    prompt_references: list[str]
    response: str
    response_length: int


def _checkout() -> Path:
    return Path(__file__).resolve().parents[2]


def default_store() -> Path:
    """Locate the ignored store in the main worktree, including from linked worktrees."""
    try:
        common = git_common_dir(_checkout())
        if common.name != ".git":
            raise StoreUnavailable()
        root = common.parent
        toplevel = Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").rstrip(b"\n")))
        if not toplevel.is_absolute() or toplevel.resolve() != root:
            raise StoreUnavailable()
        ignored = STORE_RELATIVE.parent
        agents = root / ignored
        # A symlink in tmp/agents (or tmp) must not redirect the private store.
        if agents.resolve() != agents:
            raise StoreUnavailable()
        _git(root, "check-ignore", "-q", ignored.as_posix())
        return root / STORE_RELATIVE
    except OSError, ValueError, RuntimeError, WorkspaceError:
        raise StoreUnavailable() from None


def template_agents() -> dict[str, Runtime]:
    """Read the agent/runtime pairs shipped with this runner checkout."""
    with (_checkout() / ".devcontainer/agent-runner.toml").open("rb") as stream:
        agents: object = tomllib.load(stream)["agents"]
    if not isinstance(agents, dict):
        raise ValueError("invalid agents table")
    runtimes: dict[str, Runtime] = {}
    for agent_id, agent in cast(dict[str, object], agents).items():
        if not isinstance(agent, dict):
            raise ValueError("invalid agent table")
        runtime = cast(dict[str, object], agent).get("runtime")
        if runtime not in get_args(Runtime):
            raise ValueError("invalid agent runtime")
        runtimes[agent_id] = cast(Runtime, runtime)
    return runtimes


def prompt_references(prompt: str) -> list[str]:
    """Take the first occurrence of each GitHub reference, without copying the prompt."""
    return list(dict.fromkeys(match[0] for match in _PROMPT_REFERENCE.finditer(prompt)))


def _saved_date(saved_at: str) -> date:
    stamp = datetime.fromisoformat(saved_at)
    if stamp.tzinfo is None:
        raise ValueError("saved_at must include a timezone")
    return stamp.astimezone(UTC).date()


@contextmanager
def _directory(path: Path | str, *, parent_fd: int | None = None, create: bool = False) -> Generator[int]:
    """Use the real directory, not a symlink, and pin it for relative file operations."""
    if create:
        if parent_fd is None:
            with suppress(FileExistsError):
                Path(path).mkdir(mode=0o700, parents=True)
        else:
            with suppress(FileExistsError):
                os.mkdir(path, mode=0o700, dir_fd=parent_fd)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except OSError as error:
        if error.errno in {errno.ENOTDIR, errno.ELOOP}:
            raise StoreUnavailable() from None
        raise
    try:
        if create and stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
            raise StoreUnavailable()
        yield fd
    finally:
        os.close(fd)


def write_entry(store: Path, entry: ResponseEntry) -> Path:
    day = _saved_date(entry.saved_at).isoformat()
    name = f"{entry.run_id}.{entry.request_id}.attempt-{entry.attempt}.json"
    if not _ENTRY_NAME.fullmatch(name):
        raise ValueError("invalid response entry identity")
    with _directory(store, create=True) as store_fd, _directory(day, parent_fd=store_fd, create=True) as day_fd:
        # mkstemp takes a path, not a dir_fd. Use the pinned Linux directory so a
        # rename cannot redirect the temporary write to another directory.
        fd, temporary = tempfile.mkstemp(dir=f"/proc/self/fd/{day_fd}", prefix=".", suffix=".tmp")
        temp_name = Path(temporary).name
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(entry.model_dump_json())
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, name, src_dir_fd=day_fd, dst_dir_fd=day_fd)
        except BaseException:
            with suppress(OSError):
                os.unlink(temp_name, dir_fd=day_fd)
            raise
    return store / day / name


def _prune_entry(day_fd: int, day: date, name: str) -> None:
    match = _ENTRY_NAME.fullmatch(name)
    if match is None or not stat.S_ISREG(os.stat(name, dir_fd=day_fd, follow_symlinks=False).st_mode):
        return
    # The name may have changed since listing/stat; never follow links or wait on a FIFO.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=day_fd)
    with os.fdopen(fd, "rb") as stream:
        observed = os.fstat(fd)
        if not stat.S_ISREG(observed.st_mode):
            return
        entry = ResponseEntry.model_validate_json(stream.read())
        if (
            (entry.run_id, entry.request_id, str(entry.attempt)) == match.groups()
            and _saved_date(entry.saved_at) == day
            and os.path.samestat(observed, os.stat(name, dir_fd=day_fd, follow_symlinks=False))
        ):
            os.unlink(name, dir_fd=day_fd)


def prune(store: Path, *, today: date, retention_days: int = RETENTION_DAYS) -> None:
    """Remove only expired entries whose identity and UTC date match their location."""
    try:
        cutoff = today - timedelta(days=retention_days)
        with _directory(store) as store_fd:
            for dirname in os.listdir(store_fd):
                if not _DAY_NAME.fullmatch(dirname):
                    continue
                with suppress(OSError, StoreUnavailable, ValueError):
                    day = date.fromisoformat(dirname)
                    if day >= cutoff:
                        continue
                    with _directory(dirname, parent_fd=store_fd) as day_fd:
                        for name in os.listdir(day_fd):
                            with suppress(OSError, ValueError, OverflowError):
                                _prune_entry(day_fd, day, name)
                        if os.path.samestat(
                            os.fstat(day_fd), os.stat(dirname, dir_fd=store_fd, follow_symlinks=False)
                        ):
                            os.rmdir(dirname, dir_fd=store_fd)
    except Exception:
        # Cleanup is best-effort, including when the store doesn't exist yet.
        pass
