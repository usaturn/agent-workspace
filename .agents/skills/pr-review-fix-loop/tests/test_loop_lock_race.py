"""ロックの解放と取得が重なっても、後から取った run のロックを消さないこと。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest


def test_release_paused_after_reading_does_not_remove_a_lock_taken_meanwhile(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = env.start()
    run = loop.load_run(Path(started["run_dir"]))
    review_dir = Path(run.review_dir)
    paused = threading.Event()
    resume = threading.Event()
    original = loop.read_lock

    def read_then_pause(path: Path) -> Any:
        value = original(path)
        if threading.current_thread().name == "releaser" and not paused.is_set():
            paused.set()
            assert resume.wait(10)
        return value

    monkeypatch.setattr(loop, "read_lock", read_then_pause)
    releaser = threading.Thread(target=loop.release_lock, args=(review_dir, run.run_id), name="releaser")
    releaser.start()
    assert paused.wait(10)

    other = loop.LockRecord(
        run_id="e" * 32, pr=run.pr, run_dir=str(loop.loop_dir(review_dir) / ("e" * 32)), created_at=loop.now()
    )

    def release_and_take() -> None:
        loop.release_lock(review_dir, run.run_id)
        loop.acquire_lock(review_dir, other)

    racer = threading.Thread(target=release_and_take)
    racer.start()
    racer.join(1.0)
    resume.set()
    releaser.join(10)
    racer.join(10)

    assert not releaser.is_alive() and not racer.is_alive()
    lock = json.loads(loop.lock_path(review_dir).read_text(encoding="utf-8"))
    assert lock["run_id"] == other.run_id
