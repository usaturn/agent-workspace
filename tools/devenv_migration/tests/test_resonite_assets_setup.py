"""`.devcontainer/setup-resonite-assets.bash` が既存の資材を壊さず、探索の結果を誤って採用しないこと（#1376・#1403）。

一時 HOME と、空白・日本語・アポストロフィを含むパスで実際にスクリプトを実行する。Windows 側
（powershell.exe・wslpath）は、PATH の先頭に置いた偽のコマンドで置き換える。
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / ".devcontainer" / "setup-resonite-assets.bash"


def _run(home: Path, *args: str, path: str = os.defpath) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(SCRIPT), *args],
        env={"HOME": str(home), "PATH": path},
        capture_output=True,
        text=True,
        timeout=120,
    )


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "ホーム it's dir"
    home.mkdir()
    return home


def _base(home: Path) -> Path:
    return home / ".local/share/agent-workspace/resonite"


def _fake_windows(tmp_path: Path, lines: list[str]) -> str:
    """偽の powershell.exe（lines と done を CRLF で出す）と wslpath（そのまま返す）を置き、PATH を返す。"""
    bin_dir = tmp_path / "fake bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "ps-output").write_bytes("".join(f"{line}\r\n" for line in [*lines, "done"]).encode())
    powershell = bin_dir / "powershell.exe"
    powershell.write_text('#!/bin/bash\ncat -- "$(dirname -- "$0")/ps-output"\n')
    wslpath = bin_dir / "wslpath"
    wslpath.write_text('#!/bin/bash\n[ "$1" = -u ] && shift\nprintf \'%s\\n\' "$1"\n')
    for command in (powershell, wslpath):
        command.chmod(0o755)
    return f"{bin_dir}{os.pathsep}{os.defpath}"


def _alive(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


# Break caught: the ancestor/self checks run after the receiver's parents are created, or miss a
# case, so a link to HOME (publishing all of HOME) or a self-referencing link is left behind.
def test_photos_refuses_ancestor_and_self_without_changes(tmp_path: Path) -> None:
    home = _home(tmp_path)
    recv = _base(home) / "photos"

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
    recv = _base(home) / "photos"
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


# Break caught: the full-drive search always reports "not found" (or finds only one kind), one
# kind's miss blocks the other, the search repeats on every start after a miss, or `rescan`
# does not re-enable it.
def test_full_scan_finds_both_assets_once_and_rescan_reenables(tmp_path: Path) -> None:
    home = _home(tmp_path)
    drive = tmp_path / "ドライブ D it's"
    dll_dir = drive / "Games" / "Resonite 日本語"
    dll_dir.mkdir(parents=True)
    (dll_dir / "FrooxEngine.dll").write_bytes(b"synthetic")
    path = _fake_windows(tmp_path, [f"drive\t{drive}"])
    photos = _base(home) / "photos"
    managed = _base(home) / "managed"

    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert managed.is_symlink()
    assert managed.resolve() == dll_dir.resolve()
    assert photos.is_dir()
    assert not photos.is_symlink()

    photo_dir = drive / "Users data" / "撮影 it's"
    photo_dir.mkdir(parents=True)
    (photo_dir / "Resonite_2026-11-26 12.00.00.png").write_bytes(b"synthetic")
    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert not photos.is_symlink()

    assert _run(home, "rescan", "photos", path=path).returncode == 0
    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert photos.is_symlink()
    assert photos.resolve() == photo_dir.resolve()
    assert managed.resolve() == dll_dir.resolve()


# Break caught: a full-drive search that could not search any drive (the drives PowerShell lists
# are not visible in WSL) is recorded as done, so later starts never search again.
def test_full_scan_without_visible_drives_is_not_recorded(tmp_path: Path) -> None:
    home = _home(tmp_path)
    drive = tmp_path / "Unmounted drive 日本語"
    path = _fake_windows(tmp_path, [f"drive\t{drive}"])
    managed = _base(home) / "managed"

    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert managed.is_dir()
    assert not managed.is_symlink()

    dll_dir = drive / "Games" / "Resonite"
    dll_dir.mkdir(parents=True)
    (dll_dir / "FrooxEngine.dll").write_bytes(b"synthetic")
    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert managed.resolve() == dll_dir.resolve()


# Break caught: a read error drops the last full-scan hit, making two folders look like one.
def test_full_scan_with_unreadable_directory_does_not_link_ambiguous_photos(tmp_path: Path) -> None:
    home = _home(tmp_path)
    drive = tmp_path / "Drive 写真"
    for name in ("Photos A", "Photos B"):
        photo_dir = drive / name
        photo_dir.mkdir(parents=True)
        (photo_dir / "Resonite_1.png").write_bytes(b"synthetic")
    unreadable = drive / "Unreadable"
    unreadable.mkdir()
    path = _fake_windows(tmp_path, [f"drive\t{drive}"])
    photos = _base(home) / "photos"

    unreadable.chmod(0o000)
    try:
        if os.access(unreadable, os.R_OK):
            pytest.skip("chmod 000 does not prevent reading the directory")
        result = _run(home, "auto", path=path)
        assert result.returncode == 0, result.stderr
        assert not photos.is_symlink()
        assert photos.is_dir()
    finally:
        unreadable.chmod(0o700)


# Break caught: when powershell.exe is not on PATH, interop is treated as unavailable even though
# the standard Windows PowerShell can be started through wslpath, so the photos receiver stays
# empty while initialization still succeeds (#1413).
def test_powershell_outside_path_is_found_through_wslpath(tmp_path: Path) -> None:
    home = _home(tmp_path)
    pictures = tmp_path / "Pictures 写真 it's"
    (pictures / "Resonite").mkdir(parents=True)
    windows = tmp_path / "windows dir"
    windows.mkdir()
    (windows / "ps-output").write_bytes(f"pictures\t{pictures}\r\ndone\r\n".encode())
    powershell = windows / "powershell.exe"
    powershell.write_text('#!/bin/bash\ncat -- "$(dirname -- "$0")/ps-output"\n')
    bin_dir = tmp_path / "fake bin"
    bin_dir.mkdir()
    wslpath = bin_dir / "wslpath"
    wslpath.write_text(
        '#!/bin/bash\n[ "$1" = -u ] && shift\n'
        'case "$1" in\n'
        f"    *\\\\powershell.exe) printf '%s\\n' {shlex.quote(str(powershell))} ;;\n"
        "    *) printf '%s\\n' \"$1\" ;;\n"
        "esac\n"
    )
    for command in (powershell, wslpath):
        command.chmod(0o755)

    result = _run(home, "auto", path=f"{bin_dir}{os.pathsep}{os.defpath}")
    assert result.returncode == 0, result.stderr
    photos = _base(home) / "photos"
    assert photos.is_symlink()
    assert photos.resolve() == (pictures / "Resonite").resolve()


# Break caught: the record of a full-drive search that could not choose a folder also stops the fast
# search, so a photo folder that appears later at a known starting point is never linked.
def test_full_scan_record_does_not_stop_the_fast_search(tmp_path: Path) -> None:
    home = _home(tmp_path)
    base = _base(home)
    base.mkdir(parents=True)
    (base / "photos.full-scan").write_text("not_found\n")
    pictures = tmp_path / "Pictures 写真 it's"
    (pictures / "Resonite").mkdir(parents=True)
    path = _fake_windows(tmp_path, [f"pictures\t{pictures}"])

    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert (base / "photos").resolve() == (pictures / "Resonite").resolve()


# Break caught: with two different candidates at the same level, one is picked silently (the
# first or the last) instead of leaving the receiver empty.
def test_ambiguous_fast_candidates_are_not_linked(tmp_path: Path) -> None:
    home = _home(tmp_path)
    pictures = tmp_path / "Pictures 写真"
    (pictures / "Resonite").mkdir(parents=True)
    profile = tmp_path / "Profile it's"
    (profile / "Pictures" / "Resonite").mkdir(parents=True)
    path = _fake_windows(tmp_path, [f"pictures\t{pictures}", f"profile\t{profile}"])
    photos = _base(home) / "photos"

    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert photos.is_dir()
    assert not photos.is_symlink()

    (profile / "Pictures" / "Resonite").rmdir()
    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert photos.resolve() == (pictures / "Resonite").resolve()


# Break caught: output that a search printed before it was cut off at the time limit is treated as
# a complete, unique result and linked, the timeout is not recorded, or the search keeps running.
def test_timed_out_full_scan_is_not_adopted(tmp_path: Path) -> None:
    home = _home(tmp_path)
    drive = tmp_path / "Slow drive 日本語"
    dll_dir = drive / "Resonite"
    dll_dir.mkdir(parents=True)
    (dll_dir / "FrooxEngine.dll").write_bytes(b"synthetic")
    path = _fake_windows(tmp_path, [f"drive\t{drive}"])
    bin_dir = tmp_path / "fake bin"
    pid_file = tmp_path / "find.pid"
    real_find = shutil.which("find", path=os.defpath)
    real_timeout = shutil.which("timeout", path=os.defpath)
    assert real_find is not None and real_timeout is not None
    (bin_dir / "find").write_text(
        "#!/bin/bash\n"
        'for arg in "$@"; do\n'
        f'  if [ "$arg" = {shlex.quote(str(drive))} ]; then\n'
        f"    printf '%s\\0' {shlex.quote(str(dll_dir / 'FrooxEngine.dll'))}\n"
        f"    echo $$ > {shlex.quote(str(pid_file))}\n"
        "    exec sleep 60\n"
        "  fi\n"
        "done\n"
        f'exec {shlex.quote(real_find)} "$@"\n'
    )
    (bin_dir / "timeout").write_text(
        "#!/bin/bash\n"
        'while [ "${1#-}" != "$1" ]; do shift; done\n'
        "shift\n"
        f'exec {shlex.quote(real_timeout)} --kill-after=1 3 "$@"\n'
    )
    for command in ("find", "timeout"):
        (bin_dir / command).chmod(0o755)
    managed = _base(home) / "managed"

    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert managed.is_dir()
    assert not managed.is_symlink()
    assert (_base(home) / "managed.full-scan").is_file()
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 10
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(pid)


# Break caught: an unusable explicit path makes the search fall back silently to another
# candidate instead of leaving the receiver empty.
def test_invalid_explicit_path_does_not_fall_back(tmp_path: Path) -> None:
    home = _home(tmp_path)
    pictures = tmp_path / "Pictures 写真"
    (pictures / "Resonite").mkdir(parents=True)
    path = _fake_windows(tmp_path, [f"pictures\t{pictures}"])
    photos = _base(home) / "photos"

    assert _run(home, "set", "photos", str(tmp_path / "missing 写真 it's"), path=path).returncode == 0
    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert photos.is_dir()
    assert not photos.is_symlink()


# Break caught: the "whole folder" guard only filters search candidates, so an explicit setting
# or the manual command still links the whole Pictures folder into the container.
def test_whole_pictures_folder_is_not_linked_even_when_explicit(tmp_path: Path) -> None:
    home = _home(tmp_path)
    pictures = tmp_path / "Pictures 写真 it's"
    pictures.mkdir()
    (pictures / "Resonite_1.png").write_bytes(b"synthetic")
    path = _fake_windows(tmp_path, [f"pictures\t{pictures}"])
    photos = _base(home) / "photos"

    assert _run(home, "set", "photos", str(pictures), path=path).returncode == 0
    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert not photos.is_symlink()

    result = _run(home, "photos", str(pictures), path=path)
    assert result.returncode != 0
    assert not photos.is_symlink()


# Break caught: auto treats an old copied DLL set or an existing link as "unset" and replaces it,
# or replaces a broken managed link instead of stopping.
def test_auto_keeps_existing_receivers_and_stops_on_a_broken_link(tmp_path: Path) -> None:
    home = _home(tmp_path)
    base = _base(home)
    managed = base / "managed"
    managed.mkdir(parents=True)
    (managed / "Old Copy.dll").write_bytes(b"old")
    windows = tmp_path / "Windows Pictures 写真"
    windows.mkdir()
    photos = base / "photos"
    photos.symlink_to(windows)
    other = tmp_path / "Other Pictures"
    (other / "Resonite").mkdir(parents=True)
    path = _fake_windows(tmp_path, [f"pictures\t{other}"])

    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert not managed.is_symlink()
    assert [entry.name for entry in managed.iterdir()] == ["Old Copy.dll"]
    assert os.readlink(photos) == str(windows)

    managed.rename(tmp_path / "old managed")
    missing = tmp_path / "Unmounted Resonite"
    managed.symlink_to(missing)
    result = _run(home, "auto", path=path)
    assert result.returncode != 0
    assert os.readlink(managed) == str(missing)
    assert not missing.exists()
    assert os.readlink(photos) == str(windows)


# Break caught: `set <kind> off` or `rescan` removes links, other settings or the other kind's
# record, or `off` does not stop the automatic setup.
def test_set_and_rescan_change_only_their_own_entry(tmp_path: Path) -> None:
    home = _home(tmp_path)
    base = _base(home)
    base.mkdir(parents=True)
    windows = tmp_path / "Windows Pictures 写真"
    windows.mkdir()
    dll_dir = tmp_path / "Resonite 日本語"
    dll_dir.mkdir()
    (dll_dir / "FrooxEngine.dll").write_bytes(b"synthetic")
    photos = base / "photos"
    managed = base / "managed"
    photos.symlink_to(windows)
    managed.symlink_to(dll_dir)
    assert _run(home, "set", "managed", str(dll_dir)).returncode == 0
    (base / "photos.full-scan").write_text("not_found\n")
    (base / "managed.full-scan").write_text("not_found\n")

    assert _run(home, "set", "photos", "off").returncode == 0
    assert _run(home, "rescan", "managed").returncode == 0
    assert os.readlink(photos) == str(windows)
    assert os.readlink(managed) == str(dll_dir)
    assert f"managed={dll_dir}" in (base / "assets.conf").read_text().splitlines()
    assert (base / "photos.full-scan").is_file()
    assert not (base / "managed.full-scan").exists()

    pictures = tmp_path / "Pictures"
    (pictures / "Resonite").mkdir(parents=True)
    path = _fake_windows(tmp_path, [f"pictures\t{pictures}"])
    photos.unlink()
    photos.mkdir()
    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert not photos.is_symlink()

    assert _run(home, "set", "photos", "auto").returncode == 0
    assert _run(home, "rescan", "photos").returncode == 0
    result = _run(home, "auto", path=path)
    assert result.returncode == 0, result.stderr
    assert photos.resolve() == (pictures / "Resonite").resolve()
