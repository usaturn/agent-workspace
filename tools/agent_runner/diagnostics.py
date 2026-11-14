"""Bounded safe log reading and finite preparation-failure classification."""

from __future__ import annotations

import errno
import os
import re
import stat
from pathlib import Path
from typing import Literal

from tools.agent_runner.models import Attempt, PreparationDiagnostic, PreparationReason, State

# 各ログの末尾の読み取り上限。pi の agent_end は会話の履歴全体を 1 行に含み、1 MiB を超えるため、
# 大きな履歴の後の終端失敗も読み取れる大きさにする。
DIAGNOSTIC_READ_BYTES = 64 << 20

Unavailable = Literal[
    "not_recorded",
    "not_stopped",
    "sensitive",
    "outside_output",
    "missing",
    "not_regular_file",
    "unreadable",
    "partial",
    "not_observed",
]

_PREPARATION_PATTERNS: tuple[tuple[PreparationReason, re.Pattern[str]], ...] = (
    (
        "already_registered",
        re.compile(
            r"(?:^|\n)fatal:\s+'[^']*'\s+"
            r"(?:is a missing but (?:already registered|locked) worktree|is already used by worktree)\b"
        ),
    ),
    (
        "lock_held",
        re.compile(
            r"(?:^|\n)(?:error|fatal):\s+(?:Unable to create '[^']*\.lock': File exists\b|cannot lock ref\b)"
            r"|(?:^|\n)Another git process seems to be running in this repository\b"
        ),
    ),
    (
        "destination_exists",
        re.compile(r"(?:^|\n)fatal:\s+'[^']*'\s+already exists\s*(?:\n|$)"),
    ),
    (
        "permission_denied",
        re.compile(
            r"(?:^|\n)(?:fatal|error):\s+(?:[^\n]*|'[^']*')[^\n]*:\s+"
            r"(?:Permission denied|Operation not permitted|Read-only file system)\s*(?:\n|$)"
        ),
    ),
    (
        "destination_invalid",
        re.compile(
            r"(?:^|\n)(?:fatal|error):\s+could not create (?:leading )?director(?:y|ies) of '[^']*':\s+"
            r"(?:Not a directory|No such file or directory|File name too long)\s*(?:\n|$)"
        ),
    ),
    (
        "revision_invalid",
        re.compile(
            r"(?:^|\n)fatal:\s+(?:invalid reference:|not a valid object name\b|bad object |reference is not a tree:)"
        ),
    ),
)


def valid_preparation_diagnostic(value: object) -> PreparationDiagnostic | None:
    """Keep only a well-formed finite PreparationDiagnostic; drop invalid instances."""
    if value is None:
        return None
    try:
        return PreparationDiagnostic.model_validate(value)
    except Exception:
        return None


def read_log_tail(
    path: Path | None,
    attempt: Attempt,
    output_dir: Path,
    *,
    max_bytes: int = DIAGNOSTIC_READ_BYTES,
) -> tuple[str | None, Unavailable | None]:
    """試行のログの末尾（``max_bytes`` まで）を読む。読まない・読めないときは (None, 理由)。

    停止を確認できない試行（生きた書き手が差し替えうる）、``sensitive_paths``、指定した出力ディレクトリの外、
    symlink・特殊ファイルは読まない。上限を超えたら末尾だけを読み、理由に ``partial`` を返す。
    末尾の読み始めが行の途中なら、切れた最初の行を捨てる。
    """
    if path is None:
        return None, "not_recorded"
    if not attempt.stop_confirmed:
        return None, "not_stopped"
    path, output_dir = path.absolute(), output_dir.absolute()
    if ".." in path.parts or ".." in output_dir.parts or not path.is_relative_to(output_dir):
        return None, "outside_output"
    sensitive = [Path(os.path.abspath(item)) for item in attempt.sensitive_paths]
    if any(path == item or path.is_relative_to(item) for item in sensitive):
        return None, "sensitive"
    try:
        # 最終要素だけの O_NOFOLLOW では親ディレクトリの symlink を通ってしまう。
        # 各ディレクトリを fd で固定し、全要素を symlink をたどらずに開く。
        parent_fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for component in path.parts[1:-1]:
                child_fd = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
                os.close(parent_fd)
                parent_fd = child_fd
            descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
        finally:
            os.close(parent_fd)
    except FileNotFoundError:
        return None, "missing"
    except OSError as error:
        return None, "not_regular_file" if error.errno in (errno.ELOOP, errno.ENOTDIR) else "unreadable"
    try:
        with os.fdopen(descriptor, "rb") as stream:
            size = os.fstat(stream.fileno())
            if not stat.S_ISREG(size.st_mode):
                return None, "not_regular_file"
            partial = size.st_size > max_bytes
            boundary = b"\n"
            if partial:
                # 読み始めの直前の 1 バイトで、末尾が行境界から始まるかを確かめる（分類には使わない）。
                stream.seek(size.st_size - max_bytes - 1)
                boundary = stream.read(1)
            data = stream.read(max_bytes)
            if boundary != b"\n":
                # 行の途中から始まる断片は信頼できる診断行と区別できないので捨てる。
                data = data.partition(b"\n")[2]
    except OSError:
        return None, "unreadable"
    return data.decode("utf-8", errors="replace"), "partial" if partial else None


def _os_error_reason(error: OSError) -> PreparationReason:
    if isinstance(error, FileExistsError) or error.errno == errno.EEXIST:
        return "destination_exists"
    if isinstance(error, PermissionError) or error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return "permission_denied"
    if isinstance(error, (NotADirectoryError, FileNotFoundError)) or error.errno in (
        errno.ENOTDIR,
        errno.ENOENT,
        errno.ENAMETOOLONG,
        errno.ELOOP,
    ):
        return "destination_invalid"
    return "unknown"


def classify_directory_error(error: BaseException) -> PreparationDiagnostic:
    """Classify an attempt-directory creation failure into a finite reason."""
    reason: PreparationReason = _os_error_reason(error) if isinstance(error, OSError) else "unknown"
    return PreparationDiagnostic(stage="attempt_directory", reason=reason)


def classify_worktree_exception(error: BaseException) -> PreparationDiagnostic:
    """Classify a pre-launch exception raised by prepare_worktree."""
    preparation_reason = getattr(error, "preparation_reason", None)
    if preparation_reason is not None:
        validated = valid_preparation_diagnostic({"stage": "worktree", "reason": preparation_reason})
        if validated is not None:
            return validated
    reason: PreparationReason = _os_error_reason(error) if isinstance(error, OSError) else "unknown"
    return PreparationDiagnostic(stage="worktree", reason=reason)


def classify_preparation_stderr(text: str) -> PreparationReason:
    """Classify Git worktree stderr into a single finite reason, or unknown when unmatched/ambiguous."""
    matched: list[PreparationReason] = [reason for reason, pattern in _PREPARATION_PATTERNS if pattern.search(text)]
    return matched[0] if len(matched) == 1 else "unknown"


def diagnose_preparation_worktree(
    attempt: Attempt,
    output_dir: Path,
    *,
    process_state: State | None,
) -> PreparationDiagnostic:
    """Classify a per-attempt prepare_worktree failure while obeying log-read safety guards."""
    if process_state == "launch_failed":
        return PreparationDiagnostic(stage="worktree", reason="launch_failed")
    if process_state in ("timed_out", "interrupted") or not attempt.stop_confirmed:
        return PreparationDiagnostic(stage="worktree", reason="unknown")
    text, _ = read_log_tail(attempt.stderr_path, attempt, output_dir)
    reason = classify_preparation_stderr(text) if text is not None else "unknown"
    return PreparationDiagnostic(stage="worktree", reason=reason)
