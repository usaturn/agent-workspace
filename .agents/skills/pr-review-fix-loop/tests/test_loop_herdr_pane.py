"""herdr が応答しなくても start が止まらず、ロックと run の記録を残すことを、PATH に置いた偽の herdr で確かめる。

実際の herdr は呼ばない。conftest の no_herdr が HERDR_ENV・HERDR_PANE_ID を外し、このファイルのテストだけが
偽の herdr（fake_herdr）を置いてから設定し直す。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

PANE = "w1:p9"


def enter_pane(monkeypatch: pytest.MonkeyPatch) -> None:
    """Herdr のペインの中の環境変数にする。"""
    monkeypatch.setenv("HERDR_ENV", "1")
    monkeypatch.setenv("HERDR_PANE_ID", PANE)


def start_cli(loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Any:
    """CLI の start を実行して、終了コードと出力の JSON を返す（GitHub と親 checkout の探索だけ隔離する）。"""
    monkeypatch.setattr(loop, "GitHub", lambda: env.github)
    monkeypatch.setattr(loop.target, "default_parent_root", lambda: env.parent)
    code = loop.main(
        [
            "start",
            "#900",
            "--controller-model",
            "test-planner",
            "--controller-runtime",
            "pi",
            "--template",
            str(env.template),
        ]
    )
    output = json.loads(capsys.readouterr().out)
    if output.get("run_dir"):
        env.run_dirs.append(Path(output["run_dir"]))
    return code, output


def read_run(started: dict[str, Any]) -> dict[str, Any]:
    run: dict[str, Any] = json.loads((Path(started["run_dir"]) / "run.json").read_text(encoding="utf-8"))
    return run


def test_start_succeeds_when_herdr_hangs(
    loop: Any, env: Any, fake_herdr: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """herdr が応答しないとき、期限で打ち切って start を成功させる。打ち切りが外れると start が止まったままになる。"""
    enter_pane(monkeypatch)
    fake_herdr.set_mode("hang")
    monkeypatch.setattr(loop, "HERDR_TIMEOUT_SECONDS", 0.5)

    began = time.monotonic()
    code, started = start_cli(loop, env, monkeypatch, capsys)
    elapsed = time.monotonic() - began

    assert code == 0
    pane = started["herdr_pane"]
    assert (pane["state"], pane["pane_id"], pane["label"]) == ("failed", PANE, "PR#900")
    assert pane["reason"]
    lock = json.loads((env.review_dir / "loop/lock.json").read_text(encoding="utf-8"))
    assert lock["run_id"] == started["run_id"]
    run = read_run(started)
    assert run["state"] == "running"
    assert run["herdr_pane"] == pane
    assert elapsed < 5
    assert fake_herdr.calls() == [["pane", "rename", PANE, "PR#900"]]
