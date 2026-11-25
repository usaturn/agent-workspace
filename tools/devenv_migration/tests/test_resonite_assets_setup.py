"""`.devcontainer/setup-resonite-assets.bash` が既存の資材を壊さず、部分的な一式を公開しないこと（#1376）。

一時 HOME と、空白・日本語・アポストロフィを含むパスで実際にスクリプトを実行する。
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / ".devcontainer" / "setup-resonite-assets.bash"


def _run(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(SCRIPT), *args],
        env={"HOME": str(home), "PATH": os.defpath},
        capture_output=True,
        text=True,
        timeout=30,
    )


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "ホーム it's dir"
    home.mkdir()
    return home


# Break caught: DLLs are copied straight into the receiver (a partial set is published on
# failure), cleanup removes temp directories this run did not create, the copy recurses
# into subdirectories, or the published files are unreadable for other users.
def test_managed_failed_copy_leaves_nothing_and_retry_publishes_the_set(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("an unreadable file cannot make cp fail when running as root")
    home = _home(tmp_path)
    base = home / ".local/share/agent-workspace/resonite"
    recv = base / "managed"
    base.mkdir(parents=True)
    foreign = base / ".managed.tmp.not-mine"
    foreign.mkdir()

    src = tmp_path / "Resonite 日本語 it's"
    src.mkdir()
    for name in ("FrooxEngine.dll", "Elements.Core.dll", "Zeta Dep.dll"):
        (src / name).write_bytes(b"synthetic " + name.encode())
    (src / "sub").mkdir()
    (src / "sub" / "Nested.dll").write_bytes(b"synthetic nested")
    blocked = src / "Zeta Dep.dll"
    blocked.chmod(0)

    result = _run(home, "managed", str(src))
    assert result.returncode != 0
    assert not recv.exists()
    assert sorted(entry.name for entry in base.iterdir()) == [".managed.tmp.not-mine"]

    blocked.chmod(0o644)
    result = _run(home, "managed", str(src))
    assert result.returncode == 0, result.stderr
    assert sorted(entry.name for entry in recv.iterdir()) == sorted(entry.name for entry in src.glob("*.dll"))
    assert recv.stat().st_mode & (stat.S_IROTH | stat.S_IXOTH) == stat.S_IROTH | stat.S_IXOTH
    for entry in recv.iterdir():
        assert entry.stat().st_mode & stat.S_IROTH
    assert foreign.is_dir()
