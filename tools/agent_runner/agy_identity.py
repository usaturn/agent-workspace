"""agy の同じ attempt の init event から model/session を観測する。

prepare は request が属する attempt の先頭 init だけを読む。後続行は並行書き込み中なので解析しない。
"""

import json
import os
import stat
import time
from pathlib import Path
from typing import cast

from tools.agent_runner.models import Identity, Request


def _nonblank(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected nonblank text")
    return value


def _reject_constant(value: str) -> object:
    raise ValueError("nonstandard JSON constant")


def parse_init_identity(event: object) -> Identity:
    """init event 1 件から model/session を取り出す。adapter の完全 stream 検査と共有する。"""
    if not isinstance(event, dict):
        raise ValueError("expected a JSON object")
    data = cast(dict[str, object], event)
    if data.get("event") != "init":
        raise ValueError("expected an init event")
    conversation = _nonblank(data.get("conversation_id"))
    init = data.get("init")
    if not isinstance(init, dict):
        raise ValueError("expected a JSON object")
    return Identity(model=_nonblank(cast(dict[str, object], init).get("model")), session_id=conversation)


def _first_completed_line(stdout_path: Path, timeout_seconds: float) -> str:
    """先頭の非空行が改行で完結するまでだけ待つ。後続行は読まない。"""
    deadline = time.monotonic() + timeout_seconds
    line = bytearray()
    # O_NOFOLLOW は開く直前の symlink 差替えを拒否し、fstat が FIFO などの特殊ファイルを拒否する。
    descriptor = os.open(stdout_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("attempt stdout is not a regular file")
        while time.monotonic() < deadline:
            byte = stream.read(1)
            if byte == b"\n":
                text = line.decode("utf-8").strip()
                if text:
                    return text
                line.clear()
            elif byte:
                line.extend(byte)
            else:
                time.sleep(0.02)
    raise ValueError("agy init did not complete before the observation deadline")


def observe_agy_identity(request_path: Path, *, work_dir: Path, timeout_seconds: float = 2.0) -> Identity:
    """同じ attempt の request.json/worktree/stdout.log だけから init を観測する。

    3 つが通常の実体であることを確認し、request.work_dir が attempt の worktree と
    呼び出し cwd の両方に一致することを要求する。最新ログの探索や別 attempt の
    request は観測元にしない。失敗は ValueError/OSError で呼び出し側へ伝える。
    """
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
    if request.work_dir.resolve(strict=True) != worktree.resolve(strict=True):
        raise ValueError("request work_dir is not this attempt's worktree")
    if work_dir.resolve(strict=True) != request.work_dir.resolve(strict=True):
        raise ValueError("request work_dir does not match the invocation cwd")
    line = _first_completed_line(stdout_path, timeout_seconds)
    return parse_init_identity(json.loads(line, parse_constant=_reject_constant))
