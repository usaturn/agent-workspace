"""Standard-library-only worktree git classification, retry loop, and safety guards.

Standalone scripts (``agent_tmp.py`` and ``pr_review_workspace.py``) load this
file directly by filesystem path without registering it in ``sys.modules`` and
without project dependencies installed. Keep imports strictly to the Python
standard library (no ``tools.agent_runner``, ``pydantic``, or ``dataclasses``).
"""

import errno
import os
import random
import re
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final, Literal

ATTEMPTS: Final = 5
BASE_DELAY_SECONDS: Final = 0.1
WINDOW_SECONDS: Final = 10.0

type Environ = Mapping[str, str] | None

# 準備失敗の有限分類。パス・stderr 本文・秘密・例外文は値にしない。
PreparationReason = Literal[
    "destination_exists",
    "destination_invalid",
    "already_registered",
    "lock_held",
    "permission_denied",
    "revision_invalid",
    "launch_failed",
    "registration_unreadable",
    "unknown",
]

RegistrationStderr = Literal["registration_unreadable", "incomplete_registration"]

_QUOTED_SPAN_OR_UNCLOSED = re.compile(r"'([^']*)'|\"([^\"]*)\"|(['\"])")
_LOCK_OR_EMPTY_QUOTES = ("''", '""', "'.lock'", '".lock"', "'/locked'", '"/locked"')
_PERMISSION_SUFFIXES = (
    "Permission denied",
    "Operation not permitted",
    "Read-only file system",
)

_PREPARATION_PATTERNS: tuple[tuple[PreparationReason, re.Pattern[str]], ...] = (
    (
        "already_registered",
        re.compile(
            r"^fatal:[ \t]++'(?:\.lock|/locked)?'[ \t]++"
            r"(?:is a missing but (?:already registered|locked) worktree;?[ \t\r]*+$"
            r"|is already used by worktree(?:[ \t]++at[ \t]++'(?:\.lock|/locked)?')?[ \t\r]*+$)"
        ),
    ),
    (
        "lock_held",
        re.compile(
            r"^(?:error|fatal):[ \t]++(?:Unable to create '\.lock':[ \t]*+File exists\.?[ \t\r]*+$"
            r"|cannot lock ref[ \t]++'(?:\.lock)?':[ \t]++Unable to create '\.lock':[ \t]*+File exists\.?[ \t\r]*+$)"
            r"|^Another git process seems to be running in this repository(?:,[ \t]++e\.g\.)?[ \t\r]*+$"
        ),
    ),
    (
        "destination_exists",
        re.compile(r"^fatal:[ \t]++'(?:\.lock|/locked)?'[ \t]++already exists[ \t\r]*+$"),
    ),
    (
        "destination_invalid",
        re.compile(
            r"^(?:fatal|error):[ \t]++could not create (?:leading )?director(?:y|ies) of '(?:\.lock|/locked)?':[ \t]++"
            r"(?:Not a directory|No such file or directory|File name too long)[ \t\r]*+$"
        ),
    ),
    (
        "revision_invalid",
        re.compile(
            r"^fatal:[ \t]++(?:(?:invalid reference:|bad object|reference is not a tree:)[ \t]++"
            r"[^\s'\"]++(?:[ \t]++[^\s'\"]++)*+"
            r"|not a valid object name"
            r"(?::[ \t]*+'(?:\.lock|/locked)?'\.?|(?::[ \t]*+|[ \t]++)[^\s'\"]++(?:[ \t]++[^\s'\"]++)*+))"
            r"[ \t\r]*+$"
        ),
    ),
)

_BENIGN_QUOTED_LINES: tuple[tuple[PreparationReason | None, re.Pattern[str]], ...] = (
    (
        None,
        re.compile(
            r"^Preparing worktree \((?:checking out|new branch) (?:'(?:/locked)?'|\"(?:/locked)?\")\)[ \t\r]*+$"
        ),
    ),
    (
        "already_registered",
        re.compile(r"^use '' to override, or (?:'' and )?'' or '' to clear[ \t\r]*+$"),
    ),
    (
        "lock_held",
        re.compile(r"^an editor opened by ''\. Please make sure all processes[ \t\r]*+$"),
    ),
)

_RACE_PATH_SUFFIX: Final = "': No such file or directory"
_RACE_PATH_PREFIXES: Final = (
    ("fatal: Invalid path '", True),
    ("fatal: could not create directory of '", False),
)


class _AmbiguousQuotes(Exception):
    pass


def _collapse_quoted_spans(text: str) -> str | None:
    """Replace balanced quoted spans with single-line tokens, or return None if ambiguous.

    Only whether a quoted span ends with ``.lock`` or ``/locked`` is preserved so multiline quoted
    paths cannot inject diagnostic lines; unclosed or unseparable quotes force ``unknown``.
    """
    if "'" not in text and '"' not in text:
        return text

    def replace(match: re.Match[str]) -> str:
        if match.group(3) is not None:
            raise _AmbiguousQuotes
        start, end = match.span()
        if start > 0 and (text[start - 1].isalnum() or text[start - 1] in "_/\\'\""):
            raise _AmbiguousQuotes
        if end < len(text) and (text[end].isalnum() or text[end] in "_/\\'\""):
            raise _AmbiguousQuotes
        if match.group(1) is not None:
            inner = match.group(1)
            if inner.endswith(".lock"):
                return "'.lock'"
            if inner.endswith("/locked"):
                return "'/locked'"
            return "''"
        inner = match.group(2) or ""
        if inner.endswith(".lock"):
            return '".lock"'
        if inner.endswith("/locked"):
            return '"/locked"'
        return '""'

    try:
        return _QUOTED_SPAN_OR_UNCLOSED.sub(replace, text)
    except _AmbiguousQuotes:
        return None


def _matches_permission_denied(line: str) -> bool:
    """Match Git fatal/error permission-denied lines in linear time without regex backtracking."""
    if not line.startswith(("fatal:", "error:")):
        return False
    rest = line[6:]
    if not rest or rest[0] not in (" ", "\t"):
        return False
    body = rest.lstrip(" \t").rstrip(" \t\r")
    for suffix in _PERMISSION_SUFFIXES:
        if body.endswith(suffix):
            before_suffix = body[: -len(suffix)]
            before_spaces = before_suffix.rstrip(" \t")
            if len(before_spaces) < len(before_suffix) and before_spaces.endswith(":"):
                return bool(before_spaces[:-1].strip())
    return False


def _fatal_body(line: str) -> str | None:
    if not line.startswith("fatal:"):
        return None
    rest = line[6:]
    if not rest or rest[0] not in (" ", "\t"):
        return None
    return rest.lstrip(" \t").rstrip(" \t\r")


def _matches_registration_unreadable(line: str) -> bool:
    """Match Git fatal lines where an in-flight worktree registration file could not be read."""
    if _matches_permission_denied(line):
        return False
    body = _fatal_body(line)
    if body is None:
        return False
    prefix = "failed to read "
    if not body.startswith(prefix):
        return False
    remainder = body[len(prefix) :]
    if remainder in ("'/locked': No such file or directory", '"/locked": No such file or directory'):
        return True
    path_part, sep, err_part = remainder.rpartition(": ")
    if not sep or not err_part.strip():
        return False
    parts = path_part.split("/")
    return len(parts) >= 3 and parts[-3] == "worktrees" and bool(parts[-2]) and parts[-1] == "commondir"


def _matches_incomplete_registration(line: str) -> bool:
    """Match Git fatal lines where a worktree gitfile points to an incomplete registration."""
    body = _fatal_body(line)
    if body is None:
        return False
    prefix = "gitfile does not point to a valid repository: "
    if not body.startswith(prefix):
        return False
    path = body[len(prefix) :]
    return path.split("/")[-1] == ".git"


def classify_preparation_stderr(text: str) -> PreparationReason:
    """Classify Git worktree stderr into a single finite reason, or unknown when unmatched/ambiguous."""
    collapsed = _collapse_quoted_spans(text)
    if collapsed is None:
        return "unknown"
    matched: set[PreparationReason] = set()
    unmatched_lines: list[str] = []
    for line in collapsed.split("\n"):
        stripped = line.lstrip(" \t")
        if stripped.startswith(_LOCK_OR_EMPTY_QUOTES):
            return "unknown"
        line_matches: list[PreparationReason] = [
            reason for reason, pattern in _PREPARATION_PATTERNS if pattern.search(line)
        ]
        if _matches_permission_denied(line):
            line_matches.append("permission_denied")
        if _matches_registration_unreadable(line):
            line_matches.append("registration_unreadable")
        if line_matches:
            matched.update(line_matches)
        elif "'" in line or '"' in line or stripped[:6].lower() in ("fatal:", "error:"):
            unmatched_lines.append(line)
    if len(matched) != 1:
        return "unknown"
    sole_reason = next(iter(matched))
    for line in unmatched_lines:
        if not any(
            (required is None or required == sole_reason) and pattern.search(line)
            for required, pattern in _BENIGN_QUOTED_LINES
        ):
            return "unknown"
    return sole_reason


def classify_registration_stderr(text: str) -> RegistrationStderr | None:
    """Classify Git stderr from registration listing or HEAD verification."""
    collapsed = _collapse_quoted_spans(text)
    if collapsed is None:
        return None
    if classify_preparation_stderr(text) == "registration_unreadable":
        return "registration_unreadable"
    diagnostic_lines: list[str] = []
    for line in collapsed.split("\n"):
        if not line.strip():
            continue
        stripped = line.lstrip(" \t")
        if "'" in line or '"' in line or stripped[:6].lower() in ("fatal:", "error:"):
            diagnostic_lines.append(line)
    if len(diagnostic_lines) == 1 and _matches_incomplete_registration(diagnostic_lines[0]):
        return "incomplete_registration"
    return None


def next_delay(tries: int, until: float) -> float | None:
    """Return the jittered backoff delay before the next retry, or None when bounded out."""
    if tries >= ATTEMPTS:
        return None
    delay = BASE_DELAY_SECONDS * 2 ** (tries - 1) * random.uniform(0.5, 1.5)
    if time.monotonic() + delay >= until:
        return None
    return delay


def retry_git[R: subprocess.CompletedProcess[Any]](
    run: Callable[[float | None], R],
    may_retry: Callable[[R, float], bool],
    *,
    until: float | None = None,
) -> R:
    """Execute a git command once and retry transient failures within the time window.

    Exceptions raised by the initial execution propagate directly; ``TimeoutExpired``
    and ``OSError`` during a retry return the last non-zero ``CompletedProcess``.
    """
    deadline = time.monotonic() + WINDOW_SECONDS
    if until is not None:
        deadline = min(deadline, until)
    tries = 1
    result = run(None)
    while result.returncode != 0:
        delay = next_delay(tries, deadline)
        if delay is None:
            return result
        time.sleep(delay)
        if deadline - time.monotonic() <= 0:
            return result
        if not may_retry(result, deadline):
            return result
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return result
        tries += 1
        try:
            result = run(remaining)
        except subprocess.TimeoutExpired, OSError:
            return result
    return result


def retry_any(result: subprocess.CompletedProcess[Any], deadline: float) -> bool:
    """Retry any non-zero exit for read-only worktree listing commands."""
    return True


def registrations(git_root: Path, *, env: Environ, deadline: float) -> dict[str, bool] | None:
    """List registered worktree realpaths and lock state within ``deadline``, or None."""
    if deadline - time.monotonic() <= 0:
        return None
    run_env = None if env is None else dict(env)

    def run(timeout: float | None) -> subprocess.CompletedProcess[bytes]:
        effective = deadline - time.monotonic() if timeout is None else timeout
        if effective <= 0:
            raise subprocess.TimeoutExpired(["git"], 0.0)
        return subprocess.run(
            ["git", "-C", str(git_root), "worktree", "list", "--porcelain", "-z"],
            capture_output=True,
            timeout=effective,
            env=run_env,
        )

    try:
        result = retry_git(run, retry_any, until=deadline)
    except OSError, subprocess.TimeoutExpired:
        return None
    if result.returncode != 0:
        return None
    entries: dict[str, bool] = {}
    for record in result.stdout.split(b"\x00\x00"):
        if not record:
            continue
        worktree_path: str | None = None
        locked = False
        for field in record.split(b"\x00"):
            if field.startswith(b"worktree "):
                worktree_path = os.path.realpath(os.fsdecode(field[len(b"worktree ") :]))
            elif field == b"locked" or field.startswith(b"locked "):
                locked = True
        if worktree_path is not None:
            entries[worktree_path] = locked
    return entries


def _extract_race_worktree_path(text: str) -> tuple[str, bool] | None:
    fatal_lines: list[str] = []
    for raw_line in text.split("\n"):
        stripped = raw_line.lstrip(" \t").rstrip(" \t\r")
        lowered = stripped.lower()
        if lowered.startswith("error:"):
            return None
        if lowered.startswith("fatal:"):
            fatal_lines.append(stripped)
    if len(fatal_lines) != 1:
        return None
    sole_fatal = fatal_lines[0]
    for prefix, allow_worktrees_dir in _RACE_PATH_PREFIXES:
        if (
            len(sole_fatal) > len(prefix) + len(_RACE_PATH_SUFFIX)
            and sole_fatal.startswith(prefix)
            and sole_fatal.endswith(_RACE_PATH_SUFFIX)
        ):
            path_text = sole_fatal[len(prefix) : -len(_RACE_PATH_SUFFIX)]
            if "'" in path_text or '"' in path_text or "\n" in path_text or "\r" in path_text or "\x00" in path_text:
                return None
            if os.path.basename(path_text) in ("", ".", ".."):
                return None
            return path_text, allow_worktrees_dir
    return None


def _race_path_matches(path_text: str, allow_worktrees_dir: bool, git_root: Path, common_dir: Path) -> bool:
    resolved = Path(path_text) if os.path.isabs(path_text) else git_root / path_text
    resolved_str = os.fspath(resolved)
    expected_worktrees = os.path.realpath(os.path.join(common_dir, "worktrees"))
    if os.path.realpath(os.path.dirname(resolved_str)) == expected_worktrees:
        return True
    return allow_worktrees_dir and os.path.realpath(resolved_str) == expected_worktrees


def is_race_stderr(stderr: bytes | str, git_root: Path, common_dir: Path | None) -> bool:
    """Return True when stderr shows a concurrent worktree registration change, without running git.

    ``common_dir`` is the common directory of the repository at ``git_root`` (the value of
    ``git rev-parse --path-format=absolute --git-common-dir``) supplied by the caller. When it
    is None, only the ``registration_unreadable`` form is treated as a race.
    """
    text = stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else stderr
    if classify_registration_stderr(text) == "registration_unreadable":
        return True
    extracted = _extract_race_worktree_path(text)
    if extracted is None or common_dir is None:
        return False
    path_text, allow_worktrees_dir = extracted
    return _race_path_matches(path_text, allow_worktrees_dir, git_root, common_dir)


def is_race_failure(stderr: bytes | str, git_root: Path, *, env: Environ, deadline: float) -> bool:
    """Return True when git failed due to a concurrent worktree registration change."""
    text = stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else stderr
    if classify_registration_stderr(text) == "registration_unreadable":
        return True
    if _extract_race_worktree_path(text) is None:
        return False
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return False
    run_env = None if env is None else dict(env)
    try:
        rev_parse = subprocess.run(
            ["git", "-C", str(git_root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            timeout=remaining,
            env=run_env,
        )
    except OSError, subprocess.TimeoutExpired:
        return False
    if rev_parse.returncode != 0:
        return False
    common_dir = os.fsdecode(rev_parse.stdout.removesuffix(b"\n"))
    if not common_dir:
        return False
    return is_race_stderr(text, git_root, Path(common_dir))


def _is_absent(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def add_guard(
    git_root: Path,
    destination: Path,
    *,
    env: Environ = None,
) -> Callable[[subprocess.CompletedProcess[Any], float], bool]:
    """Return a retry predicate confirming ``destination`` stays absent and unregistered."""

    def may_retry(result: subprocess.CompletedProcess[Any], deadline: float) -> bool:
        if result.stderr is None:
            return False
        if not is_race_failure(result.stderr, git_root, env=env, deadline=deadline):
            return False
        regs = registrations(git_root, env=env, deadline=deadline)
        if regs is None or os.path.realpath(destination) in regs:
            return False
        return _is_absent(destination)

    return may_retry


def _worktree_identity(worktree: Path) -> tuple[int, int, bytes, int, int, int] | None:
    try:
        dir_stat = os.lstat(worktree)
    except OSError:
        return None
    if not stat.S_ISDIR(dir_stat.st_mode):
        return None
    gitfile = worktree / ".git"
    try:
        fd = os.open(gitfile, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as stream:
            file_stat = os.fstat(stream.fileno())
            if not stat.S_ISREG(file_stat.st_mode):
                return None
            content = stream.read(1 << 20)
    except OSError:
        return None
    return (
        dir_stat.st_dev,
        dir_stat.st_ino,
        content,
        file_stat.st_dev,
        file_stat.st_ino,
        file_stat.st_ctime_ns,
    )


def _existing_worktree_guard(
    git_root: Path,
    worktree: Path,
    *,
    env: Environ,
    require_unlocked: bool,
) -> Callable[[subprocess.CompletedProcess[Any], float], bool]:
    baseline = _worktree_identity(worktree)
    if baseline is None:
        return lambda _result, _deadline: False
    target_real = os.path.realpath(worktree)

    def may_retry(result: subprocess.CompletedProcess[Any], deadline: float) -> bool:
        if result.stderr is None:
            return False
        if not is_race_failure(result.stderr, git_root, env=env, deadline=deadline):
            return False
        regs = registrations(git_root, env=env, deadline=deadline)
        if regs is None or target_real not in regs:
            return False
        if require_unlocked and regs[target_real]:
            return False
        return _worktree_identity(worktree) == baseline and os.path.realpath(worktree) == target_real

    return may_retry


def remove_guard(
    git_root: Path,
    worktree: Path,
    *,
    env: Environ = None,
) -> Callable[[subprocess.CompletedProcess[Any], float], bool]:
    """Return a retry predicate confirming ``worktree`` kept its identity and registration."""
    return _existing_worktree_guard(git_root, worktree, env=env, require_unlocked=False)


_ADMIN_UNCONFIRMED = "git worktree admin directory could not be confirmed"
_ADMIN_DENIED = "git worktree admin directory is not writable (read-only or permission denied)"
_PERMISSION_ERRNOS = {errno.EACCES, errno.EPERM, errno.EROFS}


class _RemovalRefused(RuntimeError):
    """Worktree removal was refused before running the destructive command."""


def _require_writable_admin(git_root: Path, worktree: Path, env: Environ, timeout: float) -> None:
    def rev_parse(cwd: Path, flag: str) -> Path:
        result = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--path-format=absolute", flag],
            capture_output=True,
            timeout=timeout,
            env=env,
        )
        if result.returncode:
            raise _RemovalRefused(_ADMIN_DENIED if _removal_permission_denied(result.stderr) else _ADMIN_UNCONFIRMED)
        path = Path(os.fsdecode(result.stdout.removesuffix(b"\n")))
        if not path.is_absolute():
            raise _RemovalRefused(_ADMIN_UNCONFIRMED)
        return path.resolve(strict=True)

    try:
        gitfile = worktree / ".git"
        if not stat.S_ISREG(gitfile.lstat().st_mode):
            raise _RemovalRefused(_ADMIN_UNCONFIRMED)
        registrations_dir = (rev_parse(git_root, "--git-common-dir") / "worktrees").resolve(strict=True)
        entry = rev_parse(worktree, "--absolute-git-dir")
        if entry.parent != registrations_dir:
            raise _RemovalRefused(_ADMIN_UNCONFIRMED)
        gitdir = os.fsdecode((entry / "gitdir").read_bytes().removesuffix(b"\n"))
        if not gitdir or (entry / gitdir).resolve(strict=True) != gitfile.resolve(strict=True):
            raise _RemovalRefused(_ADMIN_UNCONFIRMED)
    except OSError as error:
        reason = _ADMIN_DENIED if error.errno in _PERMISSION_ERRNOS else _ADMIN_UNCONFIRMED
        raise _RemovalRefused(reason) from None
    except ValueError, subprocess.TimeoutExpired:
        raise _RemovalRefused(_ADMIN_UNCONFIRMED) from None

    for directory in (registrations_dir, entry):
        try:
            fd, path = tempfile.mkstemp(prefix=".agent-remove-probe-", dir=directory)
            try:
                os.close(fd)
            finally:
                Path(path).unlink()
        except OSError as error:
            reason = _ADMIN_DENIED if error.errno in _PERMISSION_ERRNOS else "git worktree admin write probe failed"
            raise _RemovalRefused(reason) from None


def _removal_permission_denied(stderr: bytes) -> bool:
    text = _collapse_quoted_spans(os.fsdecode(stderr))
    return text is not None and any(_matches_permission_denied(line) for line in text.split("\n"))


def _dirty_worktree(stderr: bytes, worktree: Path) -> bool:
    # Git interpolates the path verbatim, including single quotes or newlines.
    path = os.fsencode(os.path.realpath(worktree))
    return stderr == b"fatal: '" + path + b"' contains modified or untracked files, use --force to delete it\n"


def remove_worktree(
    git_root: Path,
    worktree: Path,
    *,
    env: Environ = None,
    force: bool = False,
    timeout: float = 60,
) -> str | None:
    """Remove a linked worktree, returning a safe failure reason or None on success.

    Probe both admin directories first: Git may delete the checkout before it
    discovers that removing the registration is prohibited. Repeat the probe
    on a guarded retry; this cannot prevent permissions changing mid-removal.
    """
    run_env = dict(os.environ if env is None else env)
    run_env["LC_ALL"] = "C"
    args = ["git", "-C", str(git_root), "worktree", "remove"]
    if force:
        args.append("--force")
    args.extend(("--", str(worktree)))

    def run(remaining: float | None) -> subprocess.CompletedProcess[bytes]:
        attempt_timeout = timeout if remaining is None else min(timeout, remaining)
        _require_writable_admin(git_root, worktree, run_env, attempt_timeout)
        return subprocess.run(args, capture_output=True, timeout=attempt_timeout, env=run_env)

    try:
        result = retry_git(run, remove_guard(git_root, worktree, env=run_env))
    except _RemovalRefused as error:
        return str(error)
    except OSError, subprocess.SubprocessError:
        return "git worktree remove could not run"

    if result.returncode == 0:
        return None
    if _removal_permission_denied(result.stderr):
        return "git worktree remove failed (read-only or permission denied)"
    if _dirty_worktree(result.stderr, worktree):
        return "git worktree remove refused (uncommitted or untracked files)"
    if is_race_failure(result.stderr, git_root, env=run_env, deadline=time.monotonic() + WINDOW_SECONDS):
        return "git worktree remove failed while another git was changing worktree registrations; check by hand"
    return "git worktree remove failed"


def lock_guard(
    git_root: Path,
    worktree: Path,
    *,
    env: Environ = None,
) -> Callable[[subprocess.CompletedProcess[Any], float], bool]:
    """Return a retry predicate confirming ``worktree`` kept its identity and remains unlocked."""
    return _existing_worktree_guard(git_root, worktree, env=env, require_unlocked=True)
