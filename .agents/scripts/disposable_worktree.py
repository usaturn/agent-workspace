"""Issue, inspect and release a disposable Git fixture on a Linux filesystem."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator, Sequence
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import BinaryIO, Literal, Never
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.agent_runner import worktree_git  # noqa: E402

type Kind = Literal["empty", "owned-clone", "linked-checkout"]
type Identity = tuple[int, int]
LOCATOR = "user.agent_workspace.disposable_manifest"
SEAL = "user.agent_workspace.disposable_receipt"
PROGRESS = "user.agent_workspace.disposable_progress"


class Refused(ValueError):
    """The operation lacks verified ownership or Git evidence."""


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Resource(Record):
    path: Path
    role: Literal["parent", "owned-clone", "linked-checkout"]
    git_dir: Path | None = None
    git_common_dir: Path | None = None


class Manifest(Record):
    schema_version: Literal[1] = 1
    owner_id: str
    kind: Kind
    parent: Path
    resources: list[Resource]


class Receipt(Record):
    """Outside the issued root. Bound to both the bytes and inode of the public manifest."""

    manifest_path: Path
    manifest_id: Identity
    manifest_hash: str
    root_id: Identity
    repo_id: Identity | None = None
    admin_id: Identity | None = None
    common_id: Identity | None = None
    content: str | None = None
    linked_admin_content: str | None = None
    source_manifest: Path | None = None


class Issued:
    def __init__(self, manifest: Manifest, receipt: Receipt, file: BinaryIO) -> None:
        self.manifest = manifest
        self.receipt = receipt
        self.file = file

    def progress(self) -> bytes:
        state = os.getxattr(self.file.fileno(), PROGRESS)
        if state not in (b"issued", b"child-removed", b"done"):
            raise Refused
        return state

    def advance(self, state: bytes) -> None:
        os.setxattr(self.file.fileno(), PROGRESS, state, flags=os.XATTR_REPLACE)
        os.fsync(self.file.fileno())


def physical(path: Path) -> Path:
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise Refused
    return path


def identity(path: Path) -> Identity:
    info = physical(path).stat()
    if info.st_uid != os.getuid():
        raise Refused
    return info.st_dev, info.st_ino


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def receipt_path(manifest: Path, owner_id: str) -> Path:
    if len(owner_id) != 32 or any(ch not in "0123456789abcdef" for ch in owner_id):
        raise Refused
    return manifest.with_name(f".disposable-{owner_id}.receipt")


@contextmanager
def open_issued(path: Path, *, exclusive: bool) -> Generator[Issued]:
    physical(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        fcntl.flock(file, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        opened = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
            or identity(path) != (opened.st_dev, opened.st_ino)
        ):
            raise Refused
        seal = os.getxattr(file.fileno(), SEAL)
        limit = 1024 * 1024
        data = file.read(limit + 1)
        if len(data) > limit:
            raise Refused
        manifest = Manifest.model_validate_json(data)
        proof = physical(receipt_path(path, manifest.owner_id))
        with os.fdopen(os.open(proof, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise Refused
            record = handle.read(limit + 1)
        if len(record) > limit or sha(record).encode() != seal:
            raise Refused
        receipt = Receipt.model_validate_json(record)
        if (
            receipt.manifest_path != path
            or receipt.manifest_id != identity(path)
            or receipt.manifest_hash != sha(data)
        ):
            raise Refused
        yield Issued(manifest, receipt, file)


def git_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")} | {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "core.hooksPath",
        "GIT_CONFIG_VALUE_0": os.devnull,
        "GIT_CONFIG_KEY_1": "core.fsmonitor",
        "GIT_CONFIG_VALUE_1": "false",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0",
    }


def git(repo: Path, *args: str | Path) -> bytes:
    return subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, check=True, env=git_env(), timeout=60
    ).stdout


def git_path(repo: Path, flag: str) -> Path:
    return physical(Path(os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", flag).removesuffix(b"\n"))))


def snapshot(path: Path, entries: dict[Path, os.stat_result] | None = None, *, skip: Path | None = None) -> str:
    """Hash even ignored files, unreachable Git data, symlink targets and empty directories."""
    digest = hashlib.sha256()

    def visit(entry: Path) -> None:
        if entry == skip:
            return
        info = entry.lstat()
        if entries is not None:
            entries[entry] = info
        name = os.fsencode(entry.relative_to(path))
        digest.update(len(name).to_bytes(8) + name + info.st_mode.to_bytes(4))
        if stat.S_ISDIR(info.st_mode):
            for child in sorted(entry.iterdir()):
                visit(child)
        elif stat.S_ISREG(info.st_mode):
            with os.fdopen(os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
                if not os.path.samestat(info, os.fstat(file.fileno())):
                    raise Refused
                digest.update(hashlib.file_digest(file, "sha256").digest())
        elif stat.S_ISLNK(info.st_mode):
            digest.update(hashlib.sha256(os.fsencode(os.readlink(entry))).digest())
        else:
            raise Refused

    visit(path)
    return digest.hexdigest()


def remove_clone(path: Path, receipt: Receipt) -> None:
    """Only unlink names verified in the inventory. Leave a concurrently added name intact."""
    entries: dict[Path, os.stat_result] = {}
    if identity(path) != receipt.repo_id or snapshot(path, entries) != receipt.content:
        raise Refused

    def remove(directory: Path, fd: int) -> None:
        if not os.path.samestat(entries[directory], os.fstat(fd)):
            raise Refused
        names = os.listdir(fd)
        for name in names:
            child = directory / name
            expected = entries.get(child)
            current = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if (
                expected is None
                or not os.path.samestat(current, expected)
                or current.st_ctime_ns != expected.st_ctime_ns
            ):
                raise Refused
            if stat.S_ISDIR(current.st_mode):
                child_fd = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                try:
                    remove(child, child_fd)
                finally:
                    os.close(child_fd)
                os.rmdir(name, dir_fd=fd)
            else:
                os.unlink(name, dir_fd=fd)

    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        remove(path, fd)
        if not os.path.samestat(path.lstat(), os.fstat(fd)):
            raise Refused
        path.rmdir()
    finally:
        os.close(fd)


def check_root(issued: Issued) -> None:
    root = issued.manifest.parent
    if identity(root) != issued.receipt.root_id or os.getxattr(root, LOCATOR) != os.fsencode(
        issued.receipt.manifest_path
    ):
        raise Refused


def check_source(source: Path, issued: Issued) -> Path:
    check_root(issued)
    manifest = issued.manifest
    if issued.progress() != b"issued" or manifest.kind == "linked-checkout" or source != manifest.resources[-1].path:
        raise Refused
    if manifest.kind == "owned-clone" and identity(source) != issued.receipt.repo_id:
        raise Refused
    common = physical(source / ".git")
    if (
        not common.is_dir()
        or git_path(source, "--show-toplevel") != source
        or git_path(source, "--git-common-dir") != common
    ):
        raise Refused
    if git_path(source, "--absolute-git-dir") != common:
        raise Refused
    if manifest.kind == "owned-clone" and identity(common) != issued.receipt.common_id:
        raise Refused
    if os.path.lexists(common / "worktrees"):
        physical(common / "worktrees")
    return common


def writable(path: Path) -> bool:
    return bool(path.stat().st_mode & 0o222) and os.access(path, os.W_OK)


def create(parent: Path, kind: Kind, source: Path | None, manifest_path: Path) -> dict[str, str]:
    physical(parent)
    physical(manifest_path.parent)
    if not parent.is_dir() or (source is None) != (kind == "empty"):
        raise Refused
    if parent.stat().st_uid != os.getuid() and not (parent.stat().st_mode & stat.S_ISVTX):
        raise Refused
    origin = Path(os.fsdecode(os.getxattr(physical(source), LOCATOR))) if source is not None else None
    with open_issued(origin, exclusive=True) if origin else nullcontext() as owner:
        if source is not None:
            if owner is None or not writable(check_source(source, owner)):
                raise Refused
        with os.fdopen(os.open(manifest_path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600), "wb") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            owner_id = uuid4().hex
            root = Path(tempfile.mkdtemp(dir=parent, prefix="disposable-"))
            # Leave the allocation discoverable if Git fails before issuance.
            file.write((json.dumps({"pending_root": str(root), "owner_id": owner_id}) + "\n").encode())
            file.flush()
            os.fsync(file.fileno())
            resources = [Resource(path=root, role="parent")]
            facts = Receipt(
                manifest_path=manifest_path,
                manifest_id=identity(manifest_path),
                manifest_hash="",
                root_id=identity(root),
            )
            if source is not None and kind != "empty":
                repo = root / ("clone" if kind == "owned-clone" else "checkout")
                if kind == "owned-clone":
                    git(root, "clone", "--no-local", "--", source, repo)
                else:
                    git(source, "worktree", "add", "--detach", "--", repo, "HEAD")
                admin = git_path(repo, "--absolute-git-dir")
                common = git_path(repo, "--git-common-dir")
                if common != (repo if kind == "owned-clone" else source) / ".git":
                    raise Refused
                resources.append(Resource(path=repo, role=kind, git_dir=admin, git_common_dir=common))
                facts = facts.model_copy(
                    update=dict(
                        repo_id=identity(repo),
                        admin_id=identity(admin),
                        common_id=identity(common),
                        content=snapshot(repo),
                        linked_admin_content=snapshot(admin, skip=admin / "gitdir")
                        if kind == "linked-checkout"
                        else None,
                        source_manifest=origin if kind == "linked-checkout" else None,
                    )
                )
                if kind == "owned-clone":
                    os.setxattr(repo, LOCATOR, os.fsencode(manifest_path), flags=os.XATTR_CREATE)
            manifest = Manifest(owner_id=owner_id, kind=kind, parent=root, resources=resources)
            data = (manifest.model_dump_json() + "\n").encode()
            record = facts.model_copy(update={"manifest_hash": sha(data)}).model_dump_json().encode()
            with os.fdopen(
                os.open(receipt_path(manifest_path, owner_id), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as receipt_file:
                receipt_file.write(record)
                receipt_file.flush()
                os.fsync(receipt_file.fileno())
            file.seek(0)
            file.write(data)
            file.truncate()
            file.flush()
            os.setxattr(root, LOCATOR, os.fsencode(manifest_path), flags=os.XATTR_CREATE)
            os.setxattr(file.fileno(), SEAL, sha(record).encode(), flags=os.XATTR_CREATE)
            os.setxattr(file.fileno(), PROGRESS, b"issued", flags=os.XATTR_CREATE)
            os.fsync(file.fileno())
    return {"manifest": str(manifest_path), "owner_id": owner_id}


def registrations(repo: Path) -> dict[str, bool]:
    result = worktree_git.registrations(repo, env=git_env(), deadline=time.monotonic() + 10)
    if result is None:
        raise Refused
    return result


def assess(issued: Issued, owner: Issued | None, outside: list[str]) -> None:
    manifest, receipt = issued.manifest, issued.receipt
    root = manifest.parent
    check_root(issued)
    if not writable(root) or not writable(root.parent) or not writable(receipt.manifest_path):
        raise Refused("The directory or its completion record is read-only.")
    if manifest.kind == "empty" or issued.progress() == b"child-removed":
        if (root / ".git").is_dir() and manifest.kind == "empty":
            outside.extend(p for p in registrations(root) if not Path(p).is_relative_to(root))
        if any(root.iterdir()):
            raise Refused("The issued root still contains unissued entries.")
        return
    resource = manifest.resources[-1]
    repo, admin, common = resource.path, resource.git_dir, resource.git_common_dir
    if admin is None or common is None or identity(repo) != receipt.repo_id:
        raise Refused
    if identity(admin) != receipt.admin_id or identity(common) != receipt.common_id:
        raise Refused
    physical(repo / ".git")
    if git_path(repo, "--show-toplevel") != repo or git_path(repo, "--absolute-git-dir") != admin:
        raise Refused
    if git_path(repo, "--git-common-dir") != common or not writable(common) or not writable(admin):
        raise Refused
    regs = registrations(common.parent)
    outside.extend(p for p in regs if p != str(common.parent) and not Path(p).is_relative_to(root))
    if regs.get(str(repo)) is not False or set(root.iterdir()) != {repo}:
        raise Refused("The registration is unavailable or the issued root has other entries.")
    if manifest.kind == "owned-clone":
        if admin != repo / ".git" or common != admin or set(regs) != {str(repo)}:
            raise Refused("The clone or its registered worktrees have changed.")
    else:
        if owner is None or check_source(common.parent, owner) != common or admin.parent != common / "worktrees":
            raise Refused
        backref = os.fsdecode((admin / "gitdir").read_bytes().removesuffix(b"\n"))
        if (admin / backref).resolve(strict=True) != repo / ".git" or not writable(admin.parent):
            raise Refused
        if snapshot(admin, skip=admin / "gitdir") != receipt.linked_admin_content:
            raise Refused
    if snapshot(repo) != receipt.content:
        raise Refused("The checkout contains changes since issuance.")


def release_child(issued: Issued) -> None:
    """Withdraw the published checkout name before the final inspection and removal.

    A new Git command against the original path cannot acquire the tree while we
    release it. Callers must already have stopped jobs using open directory handles.
    Git itself relocates and unregisters linked checkouts.
    """
    resource = issued.manifest.resources[-1]
    repo, admin, common = resource.path, resource.git_dir, resource.git_common_dir
    assert admin is not None and common is not None
    linked = issued.manifest.kind == "linked-checkout"
    stage = issued.manifest.parent / (".retiring-" + issued.manifest.owner_id)
    stage.mkdir(mode=0o700)
    retired = stage / repo.name
    try:
        if linked:
            git(common.parent, "worktree", "move", "--", repo, retired)
        else:
            repo.rename(retired)
        if identity(retired) != issued.receipt.repo_id:
            raise Refused
        if linked:
            if git_path(retired, "--absolute-git-dir") != admin or git_path(retired, "--git-common-dir") != common:
                raise Refused
            if (admin / os.fsdecode((admin / "gitdir").read_bytes().removesuffix(b"\n"))).resolve(
                strict=True
            ) != retired / ".git":
                raise Refused
            if snapshot(admin, skip=admin / "gitdir") != issued.receipt.linked_admin_content:
                raise Refused
            if (
                snapshot(retired) != issued.receipt.content
                or registrations(common.parent).get(str(retired)) is not False
            ):
                raise Refused
            error = worktree_git.remove_worktree(common.parent, retired, env=git_env())
            if error:
                raise Refused(error)
            if str(retired) in registrations(common.parent) or os.path.lexists(retired):
                raise Refused
        else:
            if git_path(retired, "--git-common-dir") != retired / ".git" or registrations(retired) != {
                str(retired): False
            }:
                raise Refused
            remove_clone(retired, issued.receipt)
        issued.advance(b"child-removed")
    finally:
        if os.path.lexists(retired) and not os.path.lexists(repo) and identity(retired) == issued.receipt.repo_id:
            if linked:
                git(common.parent, "worktree", "move", "--", retired, repo)
            else:
                retired.rename(repo)
        if not any(stage.iterdir()):
            stage.rmdir()


def operate(path: Path, *, cleanup: bool) -> tuple[dict[str, object], int]:
    with open_issued(path, exclusive=cleanup) as issued:
        manifest, receipt = issued.manifest, issued.receipt
        progress = issued.progress()
        root = manifest.parent
        removed: list[str] = []
        outside: list[str] = []
        reason = ""
        if progress != b"done":
            try:
                origin = receipt.source_manifest if progress == b"issued" else None
                with open_issued(origin, exclusive=cleanup) if origin else nullcontext() as owner:
                    assess(issued, owner, outside)
                    if cleanup:
                        # Confirm the journal can be advanced before any irreversible change.
                        issued.advance(progress)
                        if manifest.kind != "empty" and progress == b"issued":
                            release_child(issued)
                            removed.append(str(manifest.resources[-1].path))
                        check_root(issued)
                        root.rmdir()
                        issued.advance(b"done")
                        removed.append(str(root))
            except Refused as error:
                reason = str(error) or "Ownership, contents or registration could not be confirmed."
            except OSError, ValueError, subprocess.SubprocessError:
                reason = "Filesystem or Git verification failed. Inspect the retained resources before retrying."
        if not cleanup:
            return dict(
                owner_id=manifest.owner_id,
                resources=manifest.model_dump(mode="json")["resources"],
                outside_registrations=sorted(outside),
                safe_to_cleanup=not reason,
            ), 0
        retained = [str(r.path) for r in manifest.resources if str(r.path) not in removed] if reason else []
        if reason:
            if issued.progress() == b"child-removed":
                retained = [str(root)]
            if manifest.kind != "empty":
                stage = root / (".retiring-" + manifest.owner_id)
                if os.path.lexists(stage):
                    retained.append(str(stage))
            print(reason, file=sys.stderr)
        return dict(owner_id=manifest.owner_id, removed=removed, retained=retained, removed_parent=not reason), int(
            bool(reason)
        )


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise Refused


def main(argv: Sequence[str] | None = None) -> int:
    parser = Parser()
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("create")
    new.add_argument("--parent", type=Path, required=True)
    new.add_argument("--kind", choices=["empty", "owned-clone", "linked-checkout"], required=True)
    new.add_argument("--source", type=Path)
    for command in [new, commands.add_parser("inspect"), commands.add_parser("cleanup")]:
        command.add_argument("--manifest", required=True, type=Path)
    try:
        args = parser.parse_args(argv)
        if args.command == "create":
            output, code = create(args.parent, args.kind, args.source, args.manifest), 0
        else:
            output, code = operate(args.manifest, cleanup=args.command == "cleanup")
        print(json.dumps(output))
        return code
    except OSError, ValueError, subprocess.SubprocessError:
        print("Invalid input or unverifiable disposable resource.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
