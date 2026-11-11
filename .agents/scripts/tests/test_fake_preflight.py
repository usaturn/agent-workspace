"""Issue #903: fake_preflight.py が kit 未準備のとき外部操作の実行前に止まることを確かめる代表テスト。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "fake_preflight.py"


def test_run_stops_before_executing_when_kit_is_not_prepared(tmp_path: Path) -> None:
    assert SCRIPT.is_file()  # helper 不在で vacuous pass しない（RED を有効にする）
    kit = tmp_path / "kit"  # prepare しない（存在しない）
    marker = tmp_path / "marker"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "run",
            "--kit-dir",
            str(kit),
            "--",
            sys.executable,
            "-c",
            f"from pathlib import Path; Path({str(marker)!r}).write_text('x')",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0  # 実行前に止まる
    data = json.loads(proc.stdout)  # run は拒否時も結果 JSON を stdout に出す
    assert data["executed"] is False
    assert data["ok"] is False
    assert not marker.exists()  # コマンドは実行されていない
    assert not kit.exists()  # stray ディレクトリを作らない
