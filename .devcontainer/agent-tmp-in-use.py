#!/usr/bin/env python3
"""動作中の Claude Code・Muse が使っている、/tmp の中間出力のディレクトリを列挙する（Issue #1617）。

cleanup-workspace.bash が、終了したセッションの分だけを消すために呼ぶ。読むだけで、何も変更しない。

    python3 .devcontainer/agent-tmp-in-use.py claude <TMP_ROOT>/claude-<uid>
    python3 .devcontainer/agent-tmp-in-use.py muse <TMP_ROOT>

標準出力は NUL で終わるレコードで、欄の区切りはタブ。パスはどれも物理パス。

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
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
MUSE_SESSION = re.compile(rf"({UUID})(?:\.json)?(?: \(deleted\))?")
# 記録の時刻より少し前に作られたディレクトリも、そのセッションのものとみなす幅。
MARGIN_SECONDS = 10 * 60


class UnidentifiedError(Exception):
    """動作中のエージェントなのに、使うディレクトリを調べる手がかりが無い。"""


@dataclass(frozen=True)
class ClaudeSession:
    config_dir: Path
    session_id: str
    was_cleared: bool
    # epoch 秒。起動と、今のセッションの始まり（/clear をしていなければ起動と同じ）から MARGIN_SECONDS 前
    process_since: int
    session_since: int


def report(*fields: object) -> None:
    sys.stdout.buffer.write(os.fsencode("\t".join(map(str, fields))) + b"\0")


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
    # comm は空白や括弧を含み得るので、最後の ") " より後ろで数える。
    process_start = (process / "stat").read_text(errors="replace").rpartition(") ")[2].split()[19]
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
        process_since=int(started_at / 1000) - MARGIN_SECONDS,
        session_since=int(cleared_at / 1000) - MARGIN_SECONDS,
    )


def numbered_directories(session: ClaudeSession, root: Path) -> set[Path]:
    """会話の記録の scratchpadDirectory から、<root>/s/<番号> を集める。"""
    found = set()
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
                        found |= {
                            directory
                            for directory in (scratchpad, *scratchpad.parents)
                            if directory.parent == root / "s" and directory.name.isdecimal()
                        }
    return found


def report_claude(process: Path, root: Path) -> None:
    session = find_claude_session(process)
    if session is None:
        return

    for project in root.iterdir():
        directory = project / session.session_id
        if directory.exists():
            report("use", process.name, os.path.realpath(directory))
    # /clear をすると、起動時のセッション ID は記録から消える。そのディレクトリは、中の tasks を
    # 開いたままにしているので、片付けの使用中の判定が見つける。開いていなければ特定できない。
    if session.was_cleared and not any(Path(link).is_relative_to(root) for link in open_files(process)):
        report("unknown", process.name, session.process_since, root, "its first session is not recorded after /clear")

    directories = numbered_directories(session, root)
    for directory in directories:
        report("use", process.name, directory)
    if not directories:
        # 番号のディレクトリは /clear のたびに新しく作られるので、今のセッションの始まりから後だけを残す。
        report("unknown", process.name, session.session_since, root / "s", "its transcript names no scratchpad")


def report_muse(process: Path, root: Path) -> None:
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
        report("use", process.name, os.path.realpath(root / f"muse-{name}"))


def main() -> None:
    parser = argparse.ArgumentParser(description="List temporary directories used by running agents.")
    parser.add_argument("agent", choices=("claude", "muse"))
    parser.add_argument("root", type=Path)
    arguments = parser.parse_args()
    root = Path(os.path.realpath(arguments.root))
    report_used_directories = {"claude": report_claude, "muse": report_muse}[arguments.agent]

    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            report_used_directories(process, root)
        except UnidentifiedError as error:
            if process.exists():
                report("unknown", process.name, 0, root, error)
        except FileNotFoundError, ProcessLookupError:
            # 走査の途中で終わったプロセスは、もう何も使っていない。
            if process.exists():
                raise


if __name__ == "__main__":
    main()
