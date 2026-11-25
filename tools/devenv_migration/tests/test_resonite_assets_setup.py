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


# Break caught: the loop check runs after the receiver's parents are created, or misses the
# ancestor / self cases, so a link to HOME (publishing all of HOME) or a self-referencing link
# is left behind.
def test_photos_refuses_ancestor_and_self_without_changes(tmp_path: Path) -> None:
    home = _home(tmp_path)
    base = home / ".local/share/agent-workspace/resonite"
    recv = base / "photos"

    result = _run(home, "photos", str(home))
    assert result.returncode != 0
    assert not (home / ".local/share/agent-workspace").exists()

    recv.mkdir(parents=True)
    result = _run(home, "photos", str(recv))
    assert result.returncode != 0
    assert not recv.is_symlink()
    assert recv.is_dir()
    assert list(recv.iterdir()) == []


# Break caught: an existing link to another photo folder is silently replaced (ln -sf, or
# rm + ln) and the command still exits 0.
def test_photos_keeps_existing_link_to_another_folder(tmp_path: Path) -> None:
    home = _home(tmp_path)
    recv = home / ".local/share/agent-workspace/resonite/photos"
    recv.parent.mkdir(parents=True)
    current = tmp_path / "Windows Pictures 写真"
    current.mkdir()
    (current / "photo 1.webp").write_bytes(b"synthetic")
    recv.symlink_to(current)
    other = tmp_path / "Other 写真 it's"
    other.mkdir()

    result = _run(home, "photos", str(other))
    assert result.returncode != 0
    assert os.readlink(recv) == str(current)
    assert [entry.name for entry in current.iterdir()] == ["photo 1.webp"]
    assert (current / "photo 1.webp").read_bytes() == b"synthetic"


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
