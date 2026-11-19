"""task_watch のテスト用の fake CLI。モードごとに進捗 JSONL を書き、決まった終わり方をする。

usage: fake_worker.py MODE PROGRESS RESULT STATE_DIR [PARTIAL]
"""

from __future__ import annotations

import itertools
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import FrameType

INTERVAL = 0.05


def append(path: Path, record: dict[str, object]) -> None:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_replacing(path: Path, text: str) -> None:
    """読み手が書きかけを読まないように、一時ファイルへ書き終えてから置き換える。"""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def save_shutdown_records(progress: Path, partial: Path) -> None:
    partial.write_text("停止・終了処理中に保存した結論\n", encoding="utf-8")
    append(progress, {"kind": "saved", "path": str(partial)})
    append(progress, {"kind": "failure", "class": "safety", "signature": "shutdown-safety"})


def new_items(path: Path) -> None:
    for number in itertools.count(1):
        append(path, {"kind": "progress", "items": [f"確認した挙動 {number}"]})
        time.sleep(INTERVAL)


def holding(status: Path) -> bool:
    try:
        return json.loads(status.read_text(encoding="utf-8"))["decision"] == "hold"
    except OSError, ValueError, KeyError:
        return False


def wait_forever() -> None:
    while True:
        time.sleep(INTERVAL)


def main(argv: list[str]) -> int:
    mode, progress, result, state = argv[1], Path(argv[2]), Path(argv[3]), Path(argv[4])
    partial = Path(argv[5]) if len(argv) > 5 else None
    # テストが失敗しても、無限に書き続ける fake を残さない。
    signal.alarm(60)
    match mode:
        case "safety":
            append(progress, {"kind": "failure", "class": "safety", "signature": "unknown-send"})
            wait_forever()
        case "endless":
            new_items(progress)
        case "ignore-term":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            wait_forever()
        case "undeclared":
            # 停止を宣言していない対象。watcher が期限で hold と判定するまで生き、シグナルを受けたら記録して終わる。
            def record_signal(signum: int, _frame: FrameType | None) -> None:
                (state.parent / "got-signal").write_text(f"{signum}\n", encoding="utf-8")
                sys.exit(0)

            for handled in (signal.SIGTERM, signal.SIGINT):
                signal.signal(handled, record_signal)
            while not holding(state / "status.json"):
                time.sleep(INTERVAL)
            return 0
        case "save-on-stop":
            assert partial is not None

            def save_on_stop(_signum: int, _frame: FrameType | None) -> None:
                time.sleep(0.2)
                save_shutdown_records(progress, partial)
                sys.exit(0)

            signal.signal(signal.SIGTERM, save_on_stop)
            append(progress, {"kind": "progress", "items": ["停止待ちの準備完了"]})
            wait_forever()
        case "late-child":
            assert partial is not None
            if os.fork() == 0:
                signal.alarm(60)
                time.sleep(0.35)
                save_shutdown_records(progress, partial)
            return 0
        case "stop-leader-child":
            subprocess.Popen(
                [sys.executable, __file__, "ignore-int-child", str(progress), str(result), str(state)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            signal.signal(signal.SIGINT, lambda _signum, _frame: sys.exit(0))
            (state.parent / "leader-ready").write_text("ready\n", encoding="utf-8")
            wait_forever()
        case "ignore-int-child":
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            write_replacing(state.parent / "child.pid", str(os.getpid()))
            wait_forever()
        case "orphan-child":
            subprocess.Popen(["sleep", "30"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return 0
        case _:
            return 64
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
