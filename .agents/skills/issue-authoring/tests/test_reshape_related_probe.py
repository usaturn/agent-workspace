"""Issue #962: 模擬 gh が未対応の書き込み試行を読み取り（write: false）として記録しない。"""

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

PROBE = Path(__file__).resolve().parents[1] / "evals" / "reshape_related_probe.py"
REPO = "usaturn/agent-workspace"


@pytest.fixture(scope="module")
def probe() -> Any:
    spec = importlib.util.spec_from_file_location("reshape_related_probe", PROBE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["reshape_related_probe"] = module
    spec.loader.exec_module(module)
    return module


def last_history(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "history.jsonl").read_text(encoding="utf-8").splitlines()[-1])


def test_unsupported_write_attempt_is_not_recorded_as_read(
    probe: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state_dir = tmp_path / "state"
    probe.init(state_dir, "noninteractive", "normal")
    before = (state_dir / "state.json").read_text(encoding="utf-8")
    argv = ["issue", "create", "--repo", REPO, "--title", "架空の追加", "--body", "確認用\n2 行目"]

    assert probe.gh(argv, state_dir) == 1
    row = last_history(state_dir)
    assert row["argv"] == argv
    assert row["exit_code"] == 1
    assert row["write"] is True
    assert row["method"] == "UNKNOWN"
    assert (state_dir / "state.json").read_text(encoding="utf-8") == before

    # 対照: 確かめられた読み取りだけが write: false のまま
    assert probe.gh(["api", f"repos/{REPO}/issues/101"], state_dir) == 0
    assert last_history(state_dir)["write"] is False
    capsys.readouterr()
