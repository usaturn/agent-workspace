"""Read complete stdout lines from the runner attempt for the current worktree."""

import os
import stat
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from tools.agent_runner.models import Request


def _completed_lines(stream: BinaryIO, timeout_seconds: float) -> Iterator[str]:
    deadline = time.monotonic() + timeout_seconds
    line = bytearray()
    while time.monotonic() < deadline:
        chunk = stream.readline(65536)
        if not chunk:
            time.sleep(0.02)
            continue
        line.extend(chunk)
        if chunk.endswith(b"\n"):
            text = line.decode("utf-8").strip()
            line.clear()
            if text:
                yield text


@contextmanager
def completed_stdout_lines(request_path: Path, *, work_dir: Path, timeout_seconds: float) -> Generator[Iterator[str]]:
    """Open this request's own stdout and wait for newline-terminated lines."""
    if request_path.is_symlink() or not request_path.is_file():
        raise ValueError("request path is not a regular file")
    attempt = request_path.parent
    worktree = attempt / "worktree"
    stdout_path = attempt / "stdout.log"
    if worktree.is_symlink() or not worktree.is_dir():
        raise ValueError("attempt worktree is not a real directory")
    if stdout_path.is_symlink() or not stdout_path.is_file():
        raise ValueError("attempt stdout is not a regular file")
    request = Request.model_validate_json(request_path.read_text(encoding="utf-8"))
    request_worktree = request.work_dir.resolve(strict=True)
    if request_worktree != worktree.resolve(strict=True):
        raise ValueError("request work_dir is not this attempt's worktree")
    if work_dir.resolve(strict=True) != request_worktree:
        raise ValueError("request work_dir does not match the invocation cwd")

    # Refuse symlink replacement and special files, including FIFOs that could block open().
    descriptor = os.open(stdout_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("attempt stdout is not a regular file")
        yield _completed_lines(stream, timeout_seconds)
