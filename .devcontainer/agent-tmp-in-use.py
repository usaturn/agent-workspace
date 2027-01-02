#!/usr/bin/env python3
"""動作中の Claude Code・Muse が使っている、/tmp の中間出力のディレクトリを列挙する（Issue #1617）。

cleanup-workspace.bash が、終了したセッションの分だけを消すために呼ぶ。読むだけで、何も変更しない。

    python3 .devcontainer/agent-tmp-in-use.py claude <TMP_ROOT>/claude-<uid>
    python3 .devcontainer/agent-tmp-in-use.py muse <TMP_ROOT>

標準出力は NUL で終わるレコードで、欄の区切りはタブ。パスはどれも物理パス。use をすべて出してから
unknown を出す（先に当たったものを残す理由にしても、使用中と分かっているものが「特定できない」にならない）。

    use <pid> <パス>
        動作中のプロセスが使うディレクトリ。
    unknown <pid> <時刻> <範囲> <理由>
        使うディレクトリの一部を特定できない動作中のプロセス。<範囲> のディレクトリの中に、<時刻>
        （epoch 秒の整数）以降に書き込んだ、特定できないディレクトリがあり得る。0 なら範囲のすべて。

終了コードは 0。予期しない失敗は例外のまま 0 以外で終わる。

読んでいるのは、Claude Code の sessions/<pid>.json と会話の記録、Muse が開いたままにするセッションの記録で、
どれも公式の文書に無い形式である（Claude Code 2.1.358、Muse 1.5.5 で確かめた）。形式が変わって
読めなくなったら unknown にし、片付けが消さずに残す側へ倒す。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
MUSE_SESSION = re.compile(rf"({UUID})(?:\.json)?(?: \(deleted\))?")
# 記録の時刻より少し前に作られたディレクトリも、そのセッションのものとみなす幅。
MARGIN_SECONDS = 10 * 60

# 出力の 1 レコードの欄
type Record = tuple[object, ...]


class UnidentifiedError(Exception):
    """動作中のエージェントなのに、使うディレクトリを調べる手がかりが無い。"""


@dataclass(frozen=True)
class ClaudeSession:
    config_dir: Path
    session_id: str
    was_cleared: bool
    # epoch 秒。起動と、今のセッションの始まり（/clear をしていなければ起動と同じ）
    process_started: float
    session_started: float


def process_stat(process: Path) -> list[str]:
    """/proc/<pid>/stat の 3 番目の欄（状態）から後ろ。"""
    # comm は空白や括弧を含み得るので、最後の ") " より後ろで数える。
    return (process / "stat").read_text(errors="replace").rpartition(") ")[2].split()


def is_running(process: Path) -> bool:
    """終了していなければ True。親に回収されるまでは、終了しても /proc/<pid> が残る。"""
    try:
        return process_stat(process)[0] not in ("Z", "X")
    except FileNotFoundError, ProcessLookupError:
        return False


def open_files(process: Path) -> list[str]:
    """プロセスが開いているファイルのパス。権限が無くて読めなければ空。"""
    links = []
    with suppress(PermissionError):
        for descriptor in (process / "fd").iterdir():
            # 一覧を読んだ後に閉じたもの
            with suppress(FileNotFoundError):
                links.append(os.readlink(descriptor))
    return links


def claude_config_dir(environment: Mapping[str, str]) -> Path:
    if config_dir := environment.get("CLAUDE_CONFIG_DIR"):
        return Path(config_dir)
    if home := environment.get("HOME"):
        return Path(home) / ".claude"
    raise UnidentifiedError("cannot determine its Claude Code config directory")


def process_environment(process: Path) -> dict[str, str]:
    try:
        content = os.fsdecode((process / "environ").read_bytes())
    except PermissionError:
        raise UnidentifiedError("cannot read its environment") from None
    return {name: value for name, _, value in (entry.partition("=") for entry in content.split("\0"))}


def find_claude_session(process: Path) -> ClaudeSession | None:
    """プロセスが Claude Code なら、今のセッションの記録を返す。違えば None。"""
    is_claude = (process / "comm").read_bytes() == b"claude\n"
    # 別の名前で起動した Claude Code は、自分の環境の設定ディレクトリに記録があるかどうかで見分ける。
    config_dir = claude_config_dir(process_environment(process) if is_claude else os.environ)
    process_start = process_stat(process)[19]
    try:
        record = json.loads((config_dir / "sessions" / f"{process.name}.json").read_bytes())
    except FileNotFoundError:
        record = {}
    except OSError, ValueError:
        raise UnidentifiedError("cannot read its session record") from None
    if not isinstance(record, dict):
        raise UnidentifiedError("unexpected session record")

    # 前に終わったプロセスの記録が残っていて、pid だけが同じことがある。
    if record.get("procStart") != process_start:
        if is_claude:
            raise UnidentifiedError("no session record matches it")
        return None

    session_id, started_at = record.get("sessionId"), record.get("startedAt")
    cleared_at = record.get("sessionSince", started_at)
    if (
        not isinstance(session_id, str)
        or not re.fullmatch(UUID, session_id)
        or not isinstance(started_at, int | float)
        or not isinstance(cleared_at, int | float)
    ):
        raise UnidentifiedError("unexpected session record")
    # 記録の時刻はミリ秒
    return ClaudeSession(
        config_dir,
        session_id,
        was_cleared="sessionSince" in record,
        process_started=started_at / 1000,
        session_started=cleared_at / 1000,
    )


def written_since(entry: Mapping[str, object], started: float) -> bool:
    """会話の記録の 1 行が started 以降に書かれたと確かめられれば True。"""
    try:
        # 例: 2027-01-02T13:53:19.123Z
        written = datetime.strptime(str(entry.get("timestamp")), "%Y-%m-%dT%H:%M:%S.%f%z")
    except ValueError:
        return False
    return written.timestamp() >= started


def numbered_directories(session: ClaudeSession, root: Path) -> tuple[set[Path], bool]:
    """会話の記録の scratchpadDirectory から <root>/s/<番号> を集める。今の番号を含むかどうかも返す。

    再開したセッションの記録には、前のプロセスが使った番号も残っている。今のセッションが始まってから
    書かれた番号が無ければ、今の番号はまだ分からない。
    """
    found = set()
    has_current = False
    for transcript in (session.config_dir / "projects").glob(f"*/{session.session_id}.jsonl"):
        with transcript.open("rb") as lines:
            for line in lines:
                if b'"scratchpadDirectory"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                # 本文に現れた番号は使わない。
                match entry:
                    case {
                        "type": "attachment",
                        "attachment": {"type": "environment", "snapshot": {"scratchpadDirectory": str(value)}},
                    }:
                        scratchpad = Path(os.path.realpath(value))
                        for directory in (scratchpad, *scratchpad.parents):
                            if directory.parent == root / "s" and directory.name.isdecimal():
                                found.add(directory)
                                has_current = has_current or written_since(entry, session.session_started)
    return found, has_current


def unknown_since(process: Path, started: float, scope: Path, reason: str) -> Record:
    return ("unknown", process.name, int(started) - MARGIN_SECONDS, scope, reason)


def claude_records(process: Path, root: Path) -> Iterator[Record]:
    session = find_claude_session(process)
    if session is None:
        return

    for project in root.iterdir():
        directory = project / session.session_id
        if directory.exists():
            yield ("use", process.name, os.path.realpath(directory))
    # /clear をすると、起動時のセッション ID は記録から消える。そのディレクトリは、中の tasks を
    # 開いたままにしているので、片付けの使用中の判定が見つける。開いていなければ特定できない。
    if session.was_cleared and not any(Path(link).is_relative_to(root) for link in open_files(process)):
        yield unknown_since(process, session.process_started, root, "its first session is not recorded after /clear")

    directories, has_current = numbered_directories(session, root)
    for directory in directories:
        yield ("use", process.name, directory)
    if not has_current:
        # 番号のディレクトリは /clear のたびに新しく作られるので、今のセッションの始まりから後だけを残す。
        yield unknown_since(process, session.session_started, root / "s", "its transcript names no current scratchpad")


def muse_records(process: Path, root: Path) -> Iterator[Record]:
    if not (process / "comm").read_bytes().startswith(b"muse"):
        return
    session_ids = {
        session[1]
        for link in open_files(process)
        for name in link.partition("/sessions/")[2].split("/")
        if (session := MUSE_SESSION.fullmatch(name))
    }
    if not session_ids:
        raise UnidentifiedError("it has no open session record")
    for session_id in session_ids:
        name = hashlib.sha256(session_id.encode()).hexdigest()[:12]
        yield ("use", process.name, os.path.realpath(root / f"muse-{name}"))


def main() -> None:
    parser = argparse.ArgumentParser(description="List temporary directories used by running agents.")
    parser.add_argument("agent", choices=("claude", "muse"))
    parser.add_argument("root", type=Path)
    arguments = parser.parse_args()
    root = Path(os.path.realpath(arguments.root))
    list_records = {"claude": claude_records, "muse": muse_records}[arguments.agent]

    records: list[Record] = []
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal() or not is_running(process):
            continue
        # 走査の途中で終わったプロセスは、もう何も使っていない。
        try:
            records.extend(list_records(process, root))
        except UnidentifiedError as error:
            if is_running(process):
                records.append(("unknown", process.name, 0, root, error))
        except FileNotFoundError, ProcessLookupError:
            if is_running(process):
                raise

    for record in sorted(records, key=lambda record: record[0] != "use"):
        sys.stdout.buffer.write(os.fsencode("\t".join(map(str, record))) + b"\0")


if __name__ == "__main__":
    main()
