"""Offline, opt-in workspace-state copy and guarded restoration.

Run plan first. Stop all coding agents before apply/restore. Never publish backups.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Generator, Literal

from pydantic import BaseModel, ConfigDict, Field

from tools.devenv_migration.state_plan import (
    MigrationError,
    MigrationPlan,
    Snapshot,
    build_plan,
    digest,
    safe_path,
    snapshot,
)


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str
    before_hash: str | None
    after_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    backup_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    mode: int | None = Field(default=None, ge=0, le=0o777)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    home: str
    status: Literal["prepared", "applied", "restored"] = "prepared"
    records: list[Record]


def _target(home: Path, relative: str) -> Path:
    path = PurePosixPath(relative)
    allowed = relative in {".claude.json", ".codex/config.toml", ".pi/agent/trust.json"}
    allowed = allowed or (len(path.parts) == 3 and path.parts[:2] == (".claude", "projects"))
    allowed = allowed or (len(path.parts) == 4 and path.parts[:3] == (".pi", "agent", "sessions"))
    if not allowed or path.is_absolute() or ".." in path.parts or path.as_posix() != relative:
        raise MigrationError("manifest target is outside supported state paths")
    result = home / relative
    safe_path(result)
    return result


def _backup_path(home: Path, backup: Path) -> None:
    safe_path(backup)
    if home.is_relative_to(backup):
        raise MigrationError("backup must not contain HOME")
    for name in (".claude", ".claude.json", ".codex", ".pi", ".agent-workspace-state.lock"):
        if backup.is_relative_to(home / name):
            raise MigrationError("backup must be outside agent state directories")


@contextmanager
def _lock(home: Path) -> Generator[None]:
    safe_path(home)
    pi_lock = home / ".pi/agent/trust.json.lock"
    safe_path(pi_lock)
    if pi_lock.exists():
        raise MigrationError("Pi trust is locked; stop agents first")
    lock = home / ".agent-workspace-state.lock"
    safe_path(lock)
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise MigrationError("migration is locked; do not remove another process's lock") from exc
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink()


def _write_snapshot(path: Path, data: Snapshot) -> None:
    """Write only a fresh path; backup and new record files are private."""
    safe_path(path)
    if data[""] is not None:
        with path.open("xb") as stream:
            stream.write(data[""])
        path.chmod(0o600)
        return
    path.mkdir(mode=0o700)
    for name, content in sorted(data.items()):
        if not name:
            continue
        target = path / name
        safe_path(target)
        if content is None:
            target.mkdir(mode=0o700)
        else:
            with target.open("xb") as stream:
                stream.write(content)
            target.chmod(0o600)


def _replace_file(path: Path, content: bytes, mode: int = 0o600) -> None:
    safe_path(path)
    fd, name = tempfile.mkstemp(prefix=".workspace-state-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(mode)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _install(path: Path, data: Snapshot, mode: int = 0o600) -> None:
    if data[""] is not None:
        _replace_file(path, data[""], mode)
        return
    safe_path(path)
    with tempfile.TemporaryDirectory(prefix=".workspace-state-", dir=path.parent) as staging:
        source = Path(staging) / "records"
        _write_snapshot(source, data)
        if snapshot(path) is not None:
            raise MigrationError(f"destination appeared: {path}")
        source.rename(path)


def _save_manifest(backup: Path, manifest: Manifest) -> None:
    _replace_file(backup / "manifest.json", (manifest.model_dump_json(indent=2) + "\n").encode())


def _check_plan(home: Path, plan: MigrationPlan) -> None:
    for change in plan.changes:
        if snapshot(_target(home, change.relative)) != change.before or snapshot(change.source) != change.original:
            raise MigrationError(f"input changed since plan: {change.relative}")


def apply_plan(home: Path, plan: MigrationPlan, backup: Path) -> None:
    _backup_path(home, backup)
    if backup.exists():
        raise MigrationError("backup directory already exists; choose a new name")
    with _lock(home):
        _check_plan(home, plan)
        if not plan.changes:
            return
        backup.mkdir(mode=0o700)
        manifest = Manifest(home=str(home), records=[])
        for index, change in enumerate(plan.changes):
            _write_snapshot(backup / str(index), change.original)
            after_hash = digest(change.after)
            backup_hash = digest(change.original)
            assert after_hash is not None and backup_hash is not None
            manifest.records.append(
                Record(
                    target=change.relative,
                    before_hash=digest(change.before),
                    after_hash=after_hash,
                    backup_hash=backup_hash,
                    mode=change.mode,
                )
            )
        _save_manifest(backup, manifest)
        _check_plan(home, plan)
        for change in plan.changes:
            target = _target(home, change.relative)
            if snapshot(target) != change.before or snapshot(change.source) != change.original:
                raise MigrationError(f"input changed before write: {change.relative}")
            _install(target, change.after)
        manifest.status = "applied"
        _save_manifest(backup, manifest)


def restore(home: Path, backup: Path, apply: bool) -> list[str]:
    _backup_path(home, backup)
    manifest_data = snapshot(backup / "manifest.json")
    if manifest_data is None or manifest_data[""] is None:
        raise MigrationError("manifest must be a regular file")
    manifest = Manifest.model_validate_json(manifest_data[""])
    if manifest.home != str(home):
        raise MigrationError("backup belongs to a different HOME")
    if len({record.target for record in manifest.records}) != len(manifest.records):
        raise MigrationError("duplicate manifest targets")
    operations: list[tuple[Path, Snapshot | None, int]] = []
    for index, record in enumerate(manifest.records):
        target = _target(home, record.target)
        original = snapshot(backup / str(index))
        if original is None or digest(original) != record.backup_hash:
            raise MigrationError("backup contents changed or disappeared")
        copied_directory = record.target.startswith((".claude/projects/", ".pi/agent/sessions/"))
        if copied_directory != (record.before_hash is None) or copied_directory != (original[""] is None):
            raise MigrationError("manifest operation does not match target kind")
        if record.before_hash is not None and digest(original) != record.before_hash:
            raise MigrationError("manifest / original backup mismatch")
        current = digest(snapshot(target))
        if current == record.before_hash:
            continue
        if current != record.after_hash:
            raise MigrationError(f"state changed after migration; restore refused: {record.target}")
        if record.before_hash is None:
            operations.append((target, None, 0o600))
        else:
            if original[""] is None or record.mode is None:
                raise MigrationError("unsupported original file in manifest")
            operations.append((target, original, record.mode))
    paths = [str(target.relative_to(home)) for target, _, _ in operations]
    if not apply:
        return paths
    with _lock(home):
        # Validate everything again under the lock, before the first restore write.
        restore(home, backup, False)
        for target, original, mode in operations:
            if original is None:
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            else:
                _install(target, original, mode)
        manifest.status = "restored"
        _save_manifest(backup, manifest)
    return paths


def _standard_layout(home: Path) -> None:
    for key, default in {
        "CLAUDE_CONFIG_DIR": home / ".claude",
        "CODEX_HOME": home / ".codex",
        "PI_CODING_AGENT_DIR": home / ".pi/agent",
        "PI_CODING_AGENT_SESSION_DIR": home / ".pi/agent/sessions",
    }.items():
        value = os.environ.get(key)
        if value and Path(value).expanduser() != default:
            raise MigrationError(f"custom {key} is not supported; migrate that layout manually")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "apply"):
        command = subparsers.add_parser(name)
        command.add_argument("--old-root", default="/workspaces/maatlog")
        command.add_argument("--new-root", default="/workspaces/agent-workspace")
        command.add_argument("--project-path", action="append", default=[])
        if name == "apply":
            command.add_argument("--backup-dir", type=Path, required=True)
    restore_parser = subparsers.add_parser("restore")
    restore_parser.add_argument("--backup-dir", type=Path, required=True)
    restore_parser.add_argument("--apply", action="store_true", help="without this flag, restore is a dry-run")
    args = parser.parse_args(argv)
    home = Path.home()
    try:
        safe_path(home)
        _standard_layout(home)
        if args.command == "restore":
            paths = restore(home, args.backup_dir, args.apply)
            result = {"restored" if args.apply else "would_restore": paths}
        else:
            plan = build_plan(home, args.old_root, args.new_root, args.project_path)
            if args.command == "apply":
                apply_plan(home, plan, args.backup_dir)
            result = plan.preview()
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (ValueError, OSError) as exc:
        # Do not include parser errors whose repr can contain user configuration.
        print(
            json.dumps({"error": str(exc) if isinstance(exc, MigrationError) else "I/O or manifest validation failed"})
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
