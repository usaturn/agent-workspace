from __future__ import annotations

import hashlib
import shutil
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType

from tools.public_sync.git import run_git_bytes

_ALLOWED_BLOB_MODES = frozenset({0o100644, 0o100755})
_MODE_EXECUTABLE = 0o100755
_MODE_SYMLINK = 0o120000
_MODE_GITLINK = 0o160000


class UnsafeEntryError(RuntimeError):
    """A shared path contains a type that must not be copied."""


@dataclass(frozen=True)
class Blob:
    mode: int
    data: bytes


@dataclass(frozen=True)
class Snapshot:
    entries: Mapping[PurePosixPath, Blob]

    def __post_init__(self) -> None:
        object.__setattr__(self, "entries", MappingProxyType(dict(self.entries)))

    def digest(self) -> str:
        value = hashlib.sha256()
        ordered = sorted(self.entries.items())
        value.update(b"maatlog-snapshot-v1\0")
        value.update(len(ordered).to_bytes(8, "big"))
        for path, blob in ordered:
            path_bytes = path.as_posix().encode("utf-8")
            value.update(len(path_bytes).to_bytes(8, "big"))
            value.update(path_bytes)
            value.update(blob.mode.to_bytes(4, "big"))
            value.update(len(blob.data).to_bytes(8, "big"))
            value.update(blob.data)
        return value.hexdigest()


def _shared_root_strings(shared_roots: tuple[PurePosixPath, ...]) -> list[str]:
    return [root.as_posix() for root in shared_roots]


def _parse_path(raw: bytes, context: str) -> PurePosixPath:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UnsafeEntryError(f"{context} is not UTF-8") from error
    path = PurePosixPath(text)
    if not text or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise UnsafeEntryError(f"unsafe path: {text!r}")
    return path


def _mode_from_git(mode_text: str, path: PurePosixPath) -> int:
    try:
        mode = int(mode_text, 8)
    except ValueError as error:
        raise UnsafeEntryError(f"invalid mode for {path.as_posix()}: {mode_text}") from error
    if mode in _ALLOWED_BLOB_MODES:
        return mode
    if mode == _MODE_SYMLINK:
        raise UnsafeEntryError(f"symlink not allowed: {path.as_posix()}")
    if mode == _MODE_GITLINK:
        raise UnsafeEntryError(f"gitlink not allowed: {path.as_posix()}")
    raise UnsafeEntryError(f"unsupported mode {mode_text} for {path.as_posix()}")


def _read_regular_file(repo: Path, relative: PurePosixPath) -> bytes:
    path = repo.joinpath(*relative.parts)
    try:
        st = path.lstat()
    except FileNotFoundError as error:
        raise UnsafeEntryError(f"missing worktree file: {relative.as_posix()}") from error
    if not stat.S_ISREG(st.st_mode):
        raise UnsafeEntryError(f"not a regular file: {relative.as_posix()}")
    return path.read_bytes()


def snapshot_worktree(repo: Path, shared_roots: tuple[PurePosixPath, ...]) -> Snapshot:
    if not shared_roots:
        return Snapshot({})

    raw = run_git_bytes(
        repo,
        "ls-files",
        "-s",
        "-z",
        "--cached",
        "--",
        *_shared_root_strings(shared_roots),
    )
    entries: dict[PurePosixPath, Blob] = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        try:
            meta, path_bytes = record.split(b"\t", 1)
        except ValueError as error:
            raise UnsafeEntryError("malformed ls-files record") from error
        parts = meta.decode("ascii", errors="replace").split(" ")
        if len(parts) != 3:
            raise UnsafeEntryError("malformed ls-files record")
        mode_text, _oid, stage = parts
        path = _parse_path(path_bytes, "tracked path")
        if stage != "0":
            raise UnsafeEntryError(f"unmerged index entry: {path.as_posix()}")
        mode = _mode_from_git(mode_text, path)
        data = _read_regular_file(repo, path)
        entries[path] = Blob(mode=mode, data=data)
    return Snapshot(entries)


def snapshot_commit(
    repo: Path,
    commit_oid: str,
    shared_roots: tuple[PurePosixPath, ...],
) -> Snapshot:
    if not shared_roots:
        return Snapshot({})

    raw = run_git_bytes(
        repo,
        "ls-tree",
        "-rz",
        commit_oid,
        "--",
        *_shared_root_strings(shared_roots),
    )
    entries: dict[PurePosixPath, Blob] = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        try:
            meta, path_bytes = record.split(b"\t", 1)
        except ValueError as error:
            raise UnsafeEntryError("malformed ls-tree record") from error
        parts = meta.decode("ascii", errors="replace").split(" ")
        if len(parts) != 3:
            raise UnsafeEntryError("malformed ls-tree record")
        mode_text, kind, blob_oid = parts
        path = _parse_path(path_bytes, "tree path")
        if kind != "blob":
            raise UnsafeEntryError(f"unsupported tree entry {kind} at {path.as_posix()}")
        mode = _mode_from_git(mode_text, path)
        data = run_git_bytes(repo, "cat-file", "blob", blob_oid)
        entries[path] = Blob(mode=mode, data=data)
    return Snapshot(entries)


def _reject_symlinked_ancestors(dest: Path, relative: PurePosixPath) -> None:
    """Reject a target whose ancestor directories inside *dest* are symlinks.

    The lexical containment check cannot see a symlinked ancestor, so writing or
    removing through one would follow the link out of the destination. Fail
    closed instead of resolving and allowing it.
    """
    current = dest
    for part in relative.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise UnsafeEntryError(f"symlinked ancestor {current} for destination path: {relative.as_posix()}")


def _bounded_path(destination: Path, relative: PurePosixPath) -> Path:
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise UnsafeEntryError(f"unsafe path: {relative.as_posix()!r}")
    dest = destination.resolve()
    target = dest.joinpath(*relative.parts)
    try:
        target.relative_to(dest)
    except ValueError as error:
        raise UnsafeEntryError(f"path escapes destination: {relative.as_posix()}") from error
    _reject_symlinked_ancestors(dest, relative)
    return target


def _remove_root(destination: Path, root: PurePosixPath) -> None:
    target = _bounded_path(destination, root)
    if not target.exists() and not target.is_symlink():
        return
    if target.is_symlink() or target.is_file():
        target.unlink()
        return
    if target.is_dir():
        shutil.rmtree(target)
        return
    raise UnsafeEntryError(f"cannot remove special path: {root.as_posix()}")


def _entry_belongs_to_roots(path: PurePosixPath, shared_roots: tuple[PurePosixPath, ...]) -> bool:
    return any(path == root or root in path.parents for root in shared_roots)


def materialize(
    snapshot: Snapshot,
    destination: Path,
    shared_roots: tuple[PurePosixPath, ...],
) -> None:
    for path, blob in snapshot.entries.items():
        if blob.mode not in _ALLOWED_BLOB_MODES:
            raise UnsafeEntryError(f"unsafe mode for {path.as_posix()}: {blob.mode:o}")
        if not _entry_belongs_to_roots(path, shared_roots):
            raise UnsafeEntryError(f"snapshot path outside shared roots: {path.as_posix()}")

    for root in shared_roots:
        _remove_root(destination, root)

    for path, blob in snapshot.entries.items():
        destination_path = _bounded_path(destination, path)
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        destination_path.write_bytes(blob.data)
        permissions = 0o755 if blob.mode == _MODE_EXECUTABLE else 0o644
        destination_path.chmod(permissions)
