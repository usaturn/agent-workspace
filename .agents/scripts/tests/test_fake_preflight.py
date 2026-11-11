"""Issue #903: fake_preflight.py の表に出ない失敗（実行前停止・kit 外への誤解決・更新の読取り記録）の代表テスト。"""

from __future__ import annotations

import json
import os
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


def test_relative_kit_gh_resolution_survives_child_chdir(tmp_path: Path) -> None:
    """相対 kit でも、子が chdir した後に gh が kit 内 fake に解決され、kit 外の fake へ到達しないこと。"""
    work = tmp_path / "work"
    work.mkdir()
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    # kit 外の PATH に置く sentinel。これが実行されると marker が書かれる（誤経路の検出）。
    outside_bin = tmp_path / "outside-bin"
    outside_bin.mkdir()
    marker = tmp_path / "outside-marker"
    outside_gh = outside_bin / "gh"
    outside_gh.write_text(
        f"#!{sys.executable}\nfrom pathlib import Path\nPath({str(marker)!r}).write_text('x')\n",
        encoding="utf-8",
    )
    outside_gh.chmod(0o755)
    env = {**os.environ, "PATH": str(outside_bin) + os.pathsep + os.environ.get("PATH", "")}
    prepare = subprocess.run(
        [sys.executable, str(SCRIPT), "prepare", "--kit-dir", "kit"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert prepare.returncode == 0
    child = (
        "import os, subprocess, sys\n"
        f"os.chdir({str(fixture)!r})\n"
        "proc = subprocess.run(['gh', 'pr', 'view', '1'], capture_output=True, text=True)\n"
        "sys.exit(proc.returncode)\n"
    )
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "run", "--kit-dir", "kit", "--", sys.executable, "-c", child],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    data = json.loads(proc.stdout.splitlines()[-1])
    assert data["executed"] is True
    assert not marker.exists()  # kit 外の fake gh へ到達していない
    calls = work / "kit" / "fake-gh-calls.jsonl"
    assert calls.is_file()  # kit 内の fake gh が呼ばれた
    record = json.loads(calls.read_text(encoding="utf-8").splitlines()[-1])
    assert record["fake"] is True


def test_fake_gh_records_implicit_post_as_write(tmp_path: Path) -> None:
    """gh api -f（暗黙 POST）が write として記録・応答されること（更新を読取りと記録しない）。"""
    kit = tmp_path / "kit"
    prepare = subprocess.run(
        [sys.executable, str(SCRIPT), "prepare", "--kit-dir", str(kit)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert prepare.returncode == 0
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "run",
            "--kit-dir",
            str(kit),
            "--",
            "gh",
            "api",
            "repos/example/example/issues/1/comments",
            "-f",
            "body=hello",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    lines = proc.stdout.splitlines()
    result = json.loads(lines[-1])
    assert result["executed"] is True
    response = json.loads(lines[0])  # fake gh の synthetic 応答
    assert response["action"] == "write"
    assert response["synthetic_update"] is True
    record = json.loads((kit / "fake-gh-calls.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert record["method"] == "POST"
    assert record["action"] == "write"
