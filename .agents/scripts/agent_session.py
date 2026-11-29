"""直接起動したエージェントのセッションを記録するラッパー。

Git の観測は開始時の HEAD からの差を記録する。開始前からの変更や他の人の変更を
区別しないため、エージェント本人の成果ではない。
観測は読み取りだけを行い、外部フィルタや欠けた Git オブジェクトの遅延取得を起動しない。
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Final, NamedTuple, TypedDict

GIT_DEADLINE_SECONDS: Final = 5.0
_DIFF_FIELDS: Final = ("changed_files", "added_lines", "deleted_lines", "binary_files")


class GitRun(NamedTuple):
    returncode: int | None
    stdout: bytes
    reason: str | None


class GitStart(TypedDict):
    root: str | None
    branch: str | None
    head: str | None
    dirty: bool | None
    reasons: dict[str, str]


class GitEnd(GitStart):
    base_head: str | None
    changed_files: int | None
    added_lines: int | None
    deleted_lines: int | None
    binary_files: int | None
    untracked_files: int | None


def git_environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C")
    return env


def run_git(directory: Path, arguments: Sequence[str], deadline: float, *, stdin: bytes | None = None) -> GitRun:
    argv = ["git", "-c", "core.fsmonitor=false", "-C", str(directory), *arguments]
    env = git_environment()
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return GitRun(None, b"", "git_timeout")
    try:
        result = subprocess.run(
            argv,
            env=env,
            stdin=subprocess.DEVNULL if stdin is None else None,
            input=stdin,
            capture_output=True,
            timeout=remaining,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return GitRun(None, b"", "git_timeout")
    except OSError:
        return GitRun(None, b"", "git_unavailable")
    if time.monotonic() >= deadline:
        return GitRun(None, b"", "git_timeout")
    reason = None
    if result.returncode != 0:
        reason = "not_a_repository" if b"not a git repository" in result.stderr else "git_failed"
    return GitRun(result.returncode, result.stdout, reason)


def _git_text(result: GitRun, *, on_exit_one: str | None = None) -> tuple[str | None, str | None]:
    if result.returncode == 1 and on_exit_one is not None:
        return None, on_exit_one
    if result.reason is not None:
        return None, result.reason
    try:
        return result.stdout.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "undecodable"


def _filter_reason(directory: Path, deadline: float) -> str | None:
    tracked = run_git(directory, ("ls-files", "-z"), deadline)
    if tracked.reason is not None:
        return tracked.reason
    attributes, reason = _git_text(
        run_git(directory, ("check-attr", "--stdin", "-z", "filter"), deadline, stdin=tracked.stdout)
    )
    if attributes is None:
        return reason
    fields = attributes.split("\0")
    if fields[-1] or (len(fields) - 1) % 3:
        return "git_failed"
    if any(value != "unspecified" for value in fields[2:-1:3]):
        return "filter_in_use"
    return None


def _missing_start(reason: str) -> GitStart:
    return GitStart(
        root=None,
        branch=None,
        head=None,
        dirty=None,
        reasons=dict.fromkeys(("root", "branch", "head", "dirty"), reason),
    )


def _observe_worktree(cwd: Path, deadline: float, *, fixed_root: bool = False) -> tuple[GitStart, str | None]:
    root, root_reason = _git_text(run_git(cwd, ("rev-parse", "--show-toplevel"), deadline))
    if root is None:
        return _missing_start(root_reason or "git_failed"), None
    root = root.removesuffix("\n")
    directory = cwd if fixed_root else Path(root)

    branch, branch_reason = _git_text(
        run_git(directory, ("symbolic-ref", "-q", "--short", "HEAD"), deadline), on_exit_one="detached_head"
    )
    head, head_reason = _git_text(
        run_git(directory, ("rev-parse", "-q", "--verify", "HEAD^{commit}"), deadline), on_exit_one="no_commit"
    )
    filter_reason = _filter_reason(directory, deadline)
    dirty = None
    dirty_reason = filter_reason
    if time.monotonic() >= deadline:
        dirty_reason = "git_timeout"
    elif filter_reason is None:
        status, dirty_reason = _git_text(
            run_git(
                directory,
                ("status", "--porcelain=v1", "-z", "--untracked-files=normal", "--ignore-submodules=dirty"),
                deadline,
            )
        )
        if status is not None:
            dirty = bool(status)

    reasons = {
        key: reason
        for key, reason in (("branch", branch_reason), ("head", head_reason), ("dirty", dirty_reason))
        if reason is not None
    }
    return GitStart(
        root=root,
        branch=branch.removesuffix("\n") if branch is not None else None,
        head=head.removesuffix("\n") if head is not None else None,
        dirty=dirty,
        reasons=reasons,
    ), filter_reason


def observe_git_start(cwd: Path) -> GitStart:
    try:
        worktree, _ = _observe_worktree(cwd, time.monotonic() + GIT_DEADLINE_SECONDS)
        return worktree
    except Exception:
        return _missing_start("git_failed")


def _numstat_totals(output: str) -> tuple[int, int, int, int]:
    changed = added = deleted = binary = 0
    if output:
        entries = iter(output.removesuffix("\0").split("\0"))
        for entry in entries:
            added_text, deleted_text, path = entry.split("\t", 2)
            if not path:
                next(entries)  # rename の旧パス
                next(entries)  # rename の新パス
            changed += 1
            if added_text == "-" or deleted_text == "-":
                binary += 1
            else:
                added += int(added_text)
                deleted += int(deleted_text)
    return changed, added, deleted, binary


def _end_fields(worktree: GitStart, base_head: str | None) -> GitEnd:
    return GitEnd(
        **worktree,
        base_head=base_head,
        changed_files=None,
        added_lines=None,
        deleted_lines=None,
        binary_files=None,
        untracked_files=None,
    )


def _missing_end(reason: str) -> GitEnd:
    end = _end_fields(_missing_start(reason), None)
    end["reasons"].update(dict.fromkeys((*_DIFF_FIELDS, "base_head", "untracked_files"), reason))
    return end


def observe_git_end(start: GitStart) -> GitEnd:
    try:
        deadline = time.monotonic() + GIT_DEADLINE_SECONDS
        root, base_head = start["root"], start["head"]
        if root is None:
            return _missing_end(start["reasons"]["root"])
        directory = Path(root)
        worktree, filter_reason = _observe_worktree(directory, deadline, fixed_root=True)
        end = _end_fields(worktree, base_head)
        reasons = end["reasons"]
        if base_head is None:
            reasons["base_head"] = "no_base_head"
        if (root_reason := reasons.get("root")) is not None:
            reasons.update(dict.fromkeys((*_DIFF_FIELDS, "untracked_files"), root_reason))
            return end

        diff_reason = filter_reason
        if time.monotonic() >= deadline or reasons.get("dirty") == "git_timeout":
            diff_reason = "git_timeout"
        elif filter_reason is None and base_head is None:
            diff_reason = "no_base_head"
        elif filter_reason is None and base_head is not None:
            diff, diff_reason = _git_text(
                run_git(
                    directory,
                    (
                        "diff",
                        "--numstat",
                        "-z",
                        "-M",
                        "--no-ext-diff",
                        "--no-textconv",
                        "--no-color",
                        "--ignore-submodules=dirty",
                        base_head,
                    ),
                    deadline,
                )
            )
            if diff is not None:
                end["changed_files"], end["added_lines"], end["deleted_lines"], end["binary_files"] = _numstat_totals(
                    diff
                )
        if diff_reason is not None:
            reasons.update(dict.fromkeys(_DIFF_FIELDS, diff_reason))

        untracked, untracked_reason = _git_text(
            run_git(directory, ("ls-files", "--others", "--exclude-standard", "-z"), deadline)
        )
        if untracked is not None:
            end["untracked_files"] = untracked.count("\0")
        elif untracked_reason is not None:
            reasons["untracked_files"] = untracked_reason
        return end
    except Exception:
        return _missing_end("git_failed")
