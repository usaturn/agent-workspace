"""agy の同じ attempt の init event から model/session を観測する。

prepare は request が属する attempt の先頭 init だけを読む。後続行は並行書き込み中なので解析しない。
"""

import json
from pathlib import Path
from typing import cast

from tools.agent_runner.attempt_output import completed_stdout_lines
from tools.agent_runner.models import Identity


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


def observe_agy_identity(request_path: Path, *, work_dir: Path, timeout_seconds: float = 2.0) -> Identity:
    """同じ試行の stdout の先頭の非空完結行だけから init を観測する。"""
    with completed_stdout_lines(request_path, work_dir=work_dir, timeout_seconds=timeout_seconds) as lines:
        line = next(lines, None)
    if line is None:
        raise ValueError("agy init did not complete before the observation deadline")
    return parse_init_identity(json.loads(line, parse_constant=_reject_constant))
