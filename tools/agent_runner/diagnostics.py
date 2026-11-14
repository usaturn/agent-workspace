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

_QUOTED_SPAN_OR_UNCLOSED = re.compile(r"'([^']*)'|\"([^\"]*)\"|(['\"])")
_LEADING_QUOTED_LINE = re.compile(r"^[ \t]*(?:''|\"\"|'\.lock'|\"\.lock\")", re.MULTILINE)
_TRAILING_QUOTED_FATAL_LINE = re.compile(r"^fatal:[^\n]*(?:''|\"\")[ \t\r]*$", re.MULTILINE)
_ALREADY_USED_BY_WORKTREE = re.compile(r"^fatal:[ \t]+'(?:\.lock)?'[ \t]+is already used by worktree\b")

_PREPARATION_PATTERNS: tuple[tuple[PreparationReason, re.Pattern[str]], ...] = (
    (
        "already_registered",
        re.compile(
            r"^fatal:[ \t]+'(?:\.lock)?'[ \t]+"
            r"(?:is a missing but (?:already registered|locked) worktree|is already used by worktree)\b",
            re.MULTILINE,
        ),
    ),
    (
        "lock_held",
        re.compile(
            r"^(?:error|fatal):[ \t]+(?:Unable to create '\.lock':[ \t]*File exists\b|cannot lock ref\b)"
            r"|^Another git process seems to be running in this repository\b",
            re.MULTILINE,
        ),
    ),
    (
        "destination_exists",
        re.compile(r"^fatal:[ \t]+'(?:\.lock)?'[ \t]+already exists[ \t\r]*$", re.MULTILINE),
    ),
    (
        "permission_denied",
        re.compile(
            r"^(?:fatal|error):[ \t]+[^\n]+:[ \t]+"
            r"(?:Permission denied|Operation not permitted|Read-only file system)[ \t\r]*$",
            re.MULTILINE,
        ),
    ),
    (
        "destination_invalid",
        re.compile(
            r"^(?:fatal|error):[ \t]+could not create (?:leading )?director(?:y|ies) of '(?:\.lock)?':[ \t]+"
            r"(?:Not a directory|No such file or directory|File name too long)[ \t\r]*$",
            re.MULTILINE,
        ),
    ),
    (
        "revision_invalid",
        re.compile(
            r"^fatal:[ \t]+(?:invalid reference:|not a valid object name\b|bad object |reference is not a tree:)",
            re.MULTILINE,
        ),
    ),
)


class _AmbiguousQuotes(Exception):
    pass


def _collapse_quoted_spans(text: str) -> str | None:
    """Replace balanced quoted spans with single-line tokens, or return None if ambiguous.

    Only whether a quoted span ends with ``.lock`` is preserved so multiline quoted paths
    cannot inject diagnostic lines; unclosed or unseparable quotes force ``unknown``.
    """
    if "'" not in text and '"' not in text:
        return text

    def replace(match: re.Match[str]) -> str:
        if match.group(3) is not None:
            raise _AmbiguousQuotes
        start, end = match.span()
        if start > 0 and (text[start - 1].isalnum() or text[start - 1] in "_/\\"):
            raise _AmbiguousQuotes
        if end < len(text) and (text[end].isalnum() or text[end] in "_/\\"):
            raise _AmbiguousQuotes
        if match.group(1) is not None:
            return "'.lock'" if match.group(1).endswith(".lock") else "''"
        inner = match.group(2) or ""
        return '".lock"' if inner.endswith(".lock") else '""'

    try:
        collapsed = _QUOTED_SPAN_OR_UNCLOSED.sub(replace, text)
    except _AmbiguousQuotes:
        return None
    if _LEADING_QUOTED_LINE.search(collapsed):
        return None
    if "''" in collapsed or '""' in collapsed:
        for match in _TRAILING_QUOTED_FATAL_LINE.finditer(collapsed):
            if not _ALREADY_USED_BY_WORKTREE.match(match.group(0)):
                return None
    return collapsed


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
    collapsed = _collapse_quoted_spans(text)
    if collapsed is None:
        return "unknown"
    matched: list[PreparationReason] = [
        reason for reason, pattern in _PREPARATION_PATTERNS if pattern.search(collapsed)
    ]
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
