"""直接起動したエージェントのセッションを記録するラッパー。

起動: python3 agent_session.py [--agent NAME] [--model NAME] -- <command> [args...]
最初の -- の後はシェルを介さず、起動時の環境・cwd・標準入出力・継承した fd とともに子へ渡す。
通常終了は子の終了コード、シグナル終了は 128 + 番号を返す。
起動失敗は ENOENT なら 127、それ以外は 126。起動前の Ctrl-C は 130、引数の誤りは 2。
子と同じプロセスグループに残り、シグナルは転送しない。ラッパーの PID だけへの SIGTERM でも
子の終了まで待つ。ラッパーだけが SIGKILL された場合は未完了の記録が残る。

計測は開始時の Git 観測と片付けの後、未完了の記録を書く直前から wait() の直後まで。
開始時の書き込みと対話中の利用者待ちを含み、終了時の Git 観測・書き込みは含まない。

保存先はスクリプトが属する main worktree の tmp/agents/agent-sessions/。AGENT_SESSION_DIR が
設定されていればその絶対パスを使う。開始時刻の UTC の日付 (YYYY-MM-DD) ごとに格納し、
UTC の日付単位で 30 日前の当日まで残す。ファイル名は session-<32 桁の小文字 16 進>.json、
書き込み中の一時ファイル名は .session-<同じ ID>.<乱数>.tmp。

記録は 1 セッションにつき単一の UTF-8 JSON オブジェクト。形を変えるときは schema_version を上げる。
版 1: schema_version は整数の 1、session_id は uuid4 の hex。status は incomplete (終了未確認)、
finished (終了確認済み)、spawn_failed (起動失敗)。agent は --agent またはコマンドの basename、
agent_source は指定時に specified、それ以外は command_name。model は --model または null、
model_source は指定時に specified、それ以外は null。
model_reason はモデル未指定時に not_observed、それ以外は null。started_at と ended_at は UTC の
ISO 8601 (+00:00)、duration_seconds は単調時計で測った秒数。exit_code は通常終了の整数コード、
signal はシグナル終了の整数番号で、一方だけを記録する。ended_at・duration_seconds・exit_code・
signal・git_end は finished 以外では null。spawn_error は起動失敗時の errno の名前、それ以外は null。
git_start と git_end は root・branch・head (文字列)、dirty (真偽値)、reasons (欠損項目名から理由への
対応) を持つ。git_end は base_head (文字列) と changed_files・added_lines・deleted_lines・
binary_files・untracked_files (整数) も持つ。観測できなかった値は null。
コマンドの全文・引数・環境・cwd・標準出力・差分の本文・例外メッセージ・Git の標準エラーは保存しない。

Git の観測は開始時の HEAD からの差を記録する。開始前からの変更や他の人の変更を
区別しないため、エージェント本人の成果ではない。
観測は読み取りだけを行い、外部フィルタや欠けた Git オブジェクトの遅延取得を起動しない。
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from contextlib import ExitStack, suppress
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import FrameType
from typing import Final, NamedTuple, TypedDict
from uuid import uuid4

STORE_ENV: Final = "AGENT_SESSION_DIR"
RETENTION_DAYS: Final = 30
STATUS_INCOMPLETE: Final = "incomplete"
STATUS_FINISHED: Final = "finished"
STATUS_SPAWN_FAILED: Final = "spawn_failed"

GIT_DEADLINE_SECONDS: Final = 5.0
_DIFF_FIELDS: Final = ("changed_files", "added_lines", "deleted_lines", "binary_files")
_DAY_NAME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_SESSION_FILE_NAME = re.compile(r"session-[0-9a-f]{32}\.json|\.session-[0-9a-f]{32}\.[0-9a-f]+\.tmp")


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


def default_store() -> Path | None:
    deadline = time.monotonic() + GIT_DEADLINE_SECONDS
    try:
        script_dir = Path(__file__).resolve().parent
    except OSError:
        return None
    common, _ = _git_text(run_git(script_dir, ("rev-parse", "--path-format=absolute", "--git-common-dir"), deadline))
    if common is None:
        return None
    common_dir = Path(common.removesuffix("\n"))
    if not common_dir.is_absolute() or common_dir.name != ".git":
        return None
    root = common_dir.parent
    top, _ = _git_text(run_git(root, ("rev-parse", "--show-toplevel"), deadline))
    if top is None or top.removesuffix("\n") != str(root):
        return None
    return root / "tmp" / "agents" / "agent-sessions"


def _open_directory(parent_fd: int, name: str) -> int:
    with suppress(FileExistsError):
        os.mkdir(name, 0o700, dir_fd=parent_fd)
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)


def _close_directory(fd: int) -> None:
    with suppress(OSError):
        os.close(fd)


def open_store(path: Path) -> int | None:
    if not path.is_absolute() or {".", ".."}.intersection(path.parts):
        return None
    fd: int | None = None
    try:
        fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
        for part in path.parts[1:]:
            parent_fd, fd = fd, _open_directory(fd, part)
            _close_directory(parent_fd)
        result, fd = fd, None
        return result
    except OSError, ValueError:
        return None
    finally:
        if fd is not None:
            _close_directory(fd)


def _store_path() -> Path | None:
    if (override := os.environ.get(STORE_ENV)) is None:
        return default_store()
    # Path は単独の . を取り除くため、変換前に設定を検査する。
    if {".", ".."}.intersection(override.split("/")):
        return None
    return Path(override)


def prune(store_fd: int, today: date) -> None:
    """保持期間を過ぎた日付から記録と一時ファイルだけを片付ける。"""
    with suppress(OSError, OverflowError):
        cutoff = today - timedelta(days=RETENTION_DAYS)
        for day_name in os.listdir(store_fd):
            if not _DAY_NAME.fullmatch(day_name):
                continue
            with suppress(ValueError, OSError):
                if date.fromisoformat(day_name) >= cutoff:
                    continue
                day_fd = os.open(day_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=store_fd)
                try:
                    for name in os.listdir(day_fd):
                        if not _SESSION_FILE_NAME.fullmatch(name):
                            continue
                        with suppress(OSError):
                            if stat.S_ISREG(os.stat(name, dir_fd=day_fd, follow_symlinks=False).st_mode):
                                os.unlink(name, dir_fd=day_fd)
                finally:
                    _close_directory(day_fd)
                os.rmdir(day_name, dir_fd=store_fd)


def write_record(store_fd: int, record: Mapping[str, object]) -> None:
    started_at, session_id = record.get("started_at"), record.get("session_id")
    if not isinstance(session_id, str) or re.fullmatch(r"[0-9a-f]{32}", session_id) is None:
        raise OSError("invalid session_id")
    if not isinstance(started_at, str):
        raise OSError("invalid started_at")
    try:
        start = datetime.fromisoformat(started_at)
        if start.tzinfo is None:
            raise OSError("started_at has no UTC offset")
        day = start.astimezone(UTC).date().isoformat()
        data = json.dumps(dict(record), ensure_ascii=False).encode("utf-8")
    except (ValueError, TypeError, OverflowError) as exc:
        raise OSError("cannot encode session record") from exc

    final = f"session-{session_id}.json"
    tmp = f".session-{session_id}.{secrets.token_hex(8)}.tmp"
    day_fd = _open_directory(store_fd, day)
    try:
        file_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=day_fd)
        try:
            try:
                with os.fdopen(file_fd, "wb", closefd=False) as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(file_fd)
            finally:
                os.close(file_fd)
            os.replace(tmp, final, src_dir_fd=day_fd, dst_dir_fd=day_fd)
        except BaseException:
            with suppress(OSError):
                os.unlink(tmp, dir_fd=day_fd)
            raise
    finally:
        _close_directory(day_fd)


def _exec_environment() -> dict[str, str] | None:
    # Python が LC_CTYPE を補う前の、exec 時点の環境を渡す。
    try:
        return {
            os.fsdecode(name): os.fsdecode(value)
            for entry in Path("/proc/self/environ").read_bytes().split(b"\0")
            if entry and b"=" in entry
            for name, value in [entry.split(b"=", 1)]
        }
    except OSError:
        return None


def _hold_signal(_signum: int, _frame: FrameType | None) -> None:
    # 捕捉した handler は子の exec で既定に戻る。
    pass


def _stderr(message: str) -> None:
    if sys.stderr is None:
        return
    line = message.replace("\n", r"\n").replace("\r", r"\r") + "\n"
    # 書き込みに失敗しても、終了時の flush に未送信のデータを残さない。
    with suppress(OSError):
        os.write(2, line.encode(sys.stderr.encoding or "utf-8", errors="backslashreplace"))


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        usage="%(prog)s [--agent NAME] [--model NAME] -- <command> [args...]", allow_abbrev=False
    )
    parser.add_argument("--agent")
    parser.add_argument("--model")
    try:
        separator = args.index("--")
    except ValueError:
        parser.error("expected -- followed by a command")
    command = args[separator + 1 :]
    if not command:
        parser.error("expected -- followed by a command")
    options = parser.parse_args(args[:separator])
    agent: str | None = options.agent
    model: str | None = options.model
    if agent == "" or model == "":
        parser.error("--agent and --model must not be empty")

    with ExitStack() as cleanup:
        try:
            store = _store_path()
            store_fd = open_store(store) if store is not None else None
            save_failed = store_fd is None
            if store_fd is not None:
                cleanup.callback(_close_directory, store_fd)
            try:
                git_start = observe_git_start(Path.cwd())
            except OSError:
                git_start = _missing_start("git_failed")
            if store_fd is not None:
                prune(store_fd, datetime.now(UTC).date())
            record: dict[str, object] = {
                "schema_version": 1,
                "session_id": uuid4().hex,
                "status": STATUS_INCOMPLETE,
                "agent": agent if agent is not None else os.path.basename(command[0]),
                "agent_source": "specified" if agent is not None else "command_name",
                "model": model,
                "model_source": "specified" if model is not None else None,
                "model_reason": "not_observed" if model is None else None,
                "ended_at": None,
                "duration_seconds": None,
                "exit_code": None,
                "signal": None,
                "spawn_error": None,
                "git_start": git_start,
                "git_end": None,
            }
            record["started_at"] = datetime.now(UTC).isoformat()
            start_tick = time.monotonic()
            if store_fd is not None:
                try:
                    write_record(store_fd, record)
                except OSError:
                    save_failed = True

            env = _exec_environment()
            for signum in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP):
                previous = signal.getsignal(signum)
                if previous != signal.SIG_IGN:
                    if previous is not None:
                        cleanup.callback(signal.signal, signum, previous)
                    signal.signal(signum, _hold_signal)
        except KeyboardInterrupt:
            return 130

        try:
            child = subprocess.Popen(command, env=env, close_fds=False)
        except OSError as exc:
            result = 127 if exc.errno == errno.ENOENT else 126
            record.update(status=STATUS_SPAWN_FAILED, spawn_error=errno.errorcode.get(exc.errno or 0, "UNKNOWN"))
            _stderr(f"agent_session: cannot run {command[0]}: {exc.strerror}")
            if store_fd is not None:
                try:
                    write_record(store_fd, record)
                except OSError:
                    save_failed = True
        else:
            returncode = child.wait()
            duration = time.monotonic() - start_tick
            ended_at = datetime.now(UTC).isoformat()
            record.update(
                status=STATUS_FINISHED,
                ended_at=ended_at,
                duration_seconds=duration,
                exit_code=returncode if returncode >= 0 else None,
                signal=-returncode if returncode < 0 else None,
                git_end=observe_git_end(git_start),
            )
            if store_fd is not None:
                try:
                    write_record(store_fd, record)
                except OSError:
                    save_failed = True
            result = returncode if returncode >= 0 else 128 - returncode

        if save_failed:
            _stderr("agent_session: session record not saved")
        return result


if __name__ == "__main__":
    raise SystemExit(main())
