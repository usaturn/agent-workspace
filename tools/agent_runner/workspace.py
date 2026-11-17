"""Detached worktrees and observational audits, never automatic cleanup.

Audits cover HEAD, index entries, tracked files and nonignored untracked files
(including initialized submodule checkouts). Gitignored resources, symlink
referents, and arbitrary directories outside registered checkouts are outside
this boundary. A changed fingerprint is evidence of change, not attribution.

A run protects the checkout it was given and the repository's main worktree.
Changes there, and registrations that cannot be audited, count against the run;
a proven clean detached main HEAD movement to origin/main's history is non-blocking.
Content changes in other registered checkouts and their removal are also reported without blocking.

A non-protected registration whose path is absent is recorded as absent at the
start; still absent after the run it reports no finding, while a path that has
appeared counts as a change.
"""

import hashlib
import os
import re
import stat
import subprocess
import threading
import time
from pathlib import Path
from typing import Final, NoReturn

from tools.agent_runner.adapters import LaunchSpec
from tools.agent_runner.environ import literal_environ
from tools.agent_runner.models import AuditReason, CheckoutAudit, PreparationReason
from tools.agent_runner.process import ProcessResult, execute

_REMOVAL_SETTLE_SECONDS = 30.0
_REMOVAL_POLL_SECONDS = 1.0
# Recorded instead of a fingerprint when a non-protected registration's path is
# absent; a marker value can never collide with a hexadecimal digest.
_ABSENT: Final = "absent"


class WorkspaceError(Exception):
    """Workspace operation failed without exposing Git diagnostics."""

    def __init__(
        self,
        reason: AuditReason = "audit_unavailable",
        *,
        preparation_reason: PreparationReason | None = None,
    ) -> None:
        super().__init__("agent-runner workspace operation failed")
        self.reason: AuditReason = reason
        self.preparation_reason: PreparationReason | None = preparation_reason


class CheckoutSnapshot(dict[str, str | None]):
    """Keep the historical mapping API while preserving checkout-local diagnostics.

    protected holds the registered paths the run protects. common_dir lists the
    registrations again after the run, even when the given checkout is gone.
    A value is a fingerprint, None for an unreadable checkout, or the ``_ABSENT``
    marker for a non-protected registration whose path was missing at the start.
    """

    def __init__(self, common_dir: Path | None = None) -> None:
        super().__init__()
        self.failures: dict[str, CheckoutAudit] = {}
        self.flags: dict[str, tuple[bool, bool]] = {}
        self.protected: set[str] = set()
        self.common_dir = common_dir
        self.main: str | None = None
        self.target: str | None = None
        self.clean_main_head: str | None = None


class CheckoutAuditError(Exception):
    """Strict callers reject an unauditable baseline before any paid work or reservation."""

    def __init__(self, findings: list[CheckoutAudit]) -> None:
        super().__init__("registered checkouts cannot be audited before execution")
        self.findings = findings


def _git(repository: Path, *arguments: str) -> bytes:
    try:
        return subprocess.run(
            ["git", "-C", str(repository), *arguments],
            check=True,
            timeout=10,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            # Ambient Git routing must not redirect the requested repository.
            env={key: value for key, value in literal_environ().items() if not key.startswith("GIT_")},
        ).stdout
    except OSError, ValueError, subprocess.SubprocessError:
        raise WorkspaceError("git_unavailable") from None


def resolve_revision(repository: Path, revision: str = "HEAD") -> str:
    """Resolve an existing repository's revision to an immutable commit ID."""
    if not revision or revision.startswith("-") or "\x00" in revision or not repository.is_dir():
        raise WorkspaceError()
    # This also validates the repository, and rejects trees/blobs rather than commits.
    result = _git(repository, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
    return result.decode("ascii").strip()


def git_common_dir(repository: Path) -> Path:
    """The Git directory a checkout shares with its linked worktrees (the main checkout's ``.git``)."""
    if not repository.is_dir():
        raise WorkspaceError()
    result = _git(repository, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(os.fsdecode(result.rstrip(b"\n"))).resolve()


def create_worktree(repository: Path, revision: str, destination: Path) -> Path:
    """Create a new detached checkout; retain it even if creation fails partway."""
    commit = resolve_revision(repository, revision)
    if destination.exists() or destination.is_symlink():
        raise WorkspaceError()
    _git(repository, "worktree", "add", "--detach", "--", str(destination.absolute()), commit)
    return destination


async def prepare_worktree(
    repository: Path,
    commit: str,
    destination: Path,
    *,
    deadline_seconds: float,
    cancel: threading.Event,
    stdout_path: Path,
    stderr_path: Path,
    secrets: tuple[str, ...] = (),
) -> ProcessResult:
    """Supervise checkout and its helpers; retain partial directories and logs.

    Accept only an already-resolved full commit ID. No synchronous Git calls or
    worker threads are used; deadline/cancellation and independent stop evidence
    have the same semantics as agent execution.
    """
    if re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", commit) is None:
        raise WorkspaceError(preparation_reason="revision_invalid")
    if not repository.is_dir():
        raise WorkspaceError(preparation_reason="unknown")
    if destination.exists() or destination.is_symlink():
        raise WorkspaceError(preparation_reason="destination_exists")
    return await execute(
        LaunchSpec(
            (
                "git",
                "-C",
                str(repository.absolute()),
                "worktree",
                "add",
                "--detach",
                "--",
                str(destination.absolute()),
                commit,
            ),
            b"",
        ),
        cwd=repository.absolute(),
        env={key: value for key, value in literal_environ().items() if not key.startswith("GIT_")},
        deadline_seconds=deadline_seconds,
        cancel=cancel,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        secrets=secrets,
    )


def _fingerprint(checkout: Path) -> str:
    digest = hashlib.sha256()

    def add(data: bytes) -> None:
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)

    try:
        mode = checkout.stat().st_mode
    except FileNotFoundError:
        raise WorkspaceError("checkout_missing") from None
    except OSError:
        raise WorkspaceError("filesystem_unavailable") from None
    if not stat.S_ISDIR(mode):
        raise WorkspaceError("not_directory")
    add(_git(checkout, "rev-parse", "--verify", "HEAD"))
    index = _git(checkout, "ls-files", "--stage", "-z")
    add(index)
    paths = {entry.split(b"\t", 1)[1] for entry in index.split(b"\x00") if entry}
    untracked = _git(checkout, "ls-files", "--others", "--exclude-standard", "-z")
    paths.update(entry for entry in untracked.split(b"\x00") if entry)
    try:
        for name in sorted(paths):
            add(name)
            relative = Path(os.fsdecode(name))
            path = checkout / relative
            parent = checkout
            linked_parent = False
            for part in relative.parts[:-1]:
                parent /= part
                if parent.is_symlink():
                    add(b"symlink-parent")
                    add(os.fsencode(os.readlink(parent)))
                    linked_parent = True
                    break
            if linked_parent:
                continue
            try:
                mode = path.lstat().st_mode
            except FileNotFoundError, NotADirectoryError:
                add(b"missing")
                continue
            add(str(stat.S_IFMT(mode)).encode())
            add(str(stat.S_IMODE(mode)).encode())
            if stat.S_ISLNK(mode):
                add(os.fsencode(os.readlink(path)))
            elif stat.S_ISREG(mode):
                # Stream content; timestamps and porcelain status are insufficient.
                content = hashlib.sha256()
                with path.open("rb") as stream:
                    while chunk := stream.read(65536):
                        content.update(chunk)
                add(content.digest())
            elif stat.S_ISDIR(mode) and (path / ".git").exists():
                add(_fingerprint(path).encode())
    except OSError:
        raise WorkspaceError("filesystem_unavailable") from None
    return digest.hexdigest()


def _clean_detached_head(checkout: Path, fingerprint: str) -> str | None:
    """Prove a stable, raw HEAD match without refreshing or writing the index.

    Unsupported modes, filters, sparse checkouts and submodules fail closed. Raw
    comparison deliberately avoids Git's status shortcuts and clean filters.
    """
    try:
        head = resolve_revision(checkout)
        if _git(checkout, "rev-parse", "--abbrev-ref", "HEAD").strip() != b"HEAD":
            return None
        index = _git(checkout, "ls-files", "--stage", "-z")
        tree = _git(checkout, "ls-tree", "-r", "-z", "--full-tree", head)
        entries: dict[bytes, tuple[bytes, bytes]] = {}
        for entry in tree.split(b"\0"):
            if not entry:
                continue
            header, name = entry.split(b"\t", 1)
            mode, kind, oid = header.split(b" ")
            if kind != b"blob" or mode not in (b"100644", b"100755", b"120000"):
                return None
            entries[name] = (mode, oid)
        staged: dict[bytes, tuple[bytes, bytes]] = {}
        for entry in index.split(b"\0"):
            if not entry:
                continue
            header, name = entry.split(b"\t", 1)
            mode, oid, stage = header.split(b" ")
            if stage != b"0" or name in staged:
                return None
            staged[name] = (mode, oid)
        flags = _git(checkout, "ls-files", "-v", "-z")
        if (
            entries != staged
            or any(not entry.startswith(b"H ") for entry in flags.split(b"\0") if entry)
            or _git(checkout, "ls-files", "--others", "--exclude-standard", "-z")
        ):
            return None
        for name, (mode, oid) in entries.items():
            relative = Path(os.fsdecode(name))
            parent = checkout
            for part in relative.parts[:-1]:
                parent /= part
                if parent.is_symlink():
                    return None
            path = checkout / relative
            info = path.lstat()
            algorithm = "sha1" if len(oid) == 40 else "sha256" if len(oid) == 64 else ""
            if not algorithm:
                return None
            digest = hashlib.new(algorithm)
            if mode == b"120000":
                if not stat.S_ISLNK(info.st_mode):
                    return None
                content = os.fsencode(os.readlink(path))
                digest.update(b"blob " + str(len(content)).encode() + b"\0" + content)
            else:
                permissions = 0o755 if mode == b"100755" else 0o644
                if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != permissions:
                    return None
                digest.update(b"blob " + str(info.st_size).encode() + b"\0")
                with path.open("rb") as stream:
                    while chunk := stream.read(65536):
                        digest.update(chunk)
            if digest.hexdigest().encode() != oid:
                return None
        if (
            resolve_revision(checkout) != head
            or _git(checkout, "rev-parse", "--abbrev-ref", "HEAD").strip() != b"HEAD"
        ):
            return None
        if (
            _fingerprint(checkout) != fingerprint
            or resolve_revision(checkout) != head
            or _git(checkout, "rev-parse", "--abbrev-ref", "HEAD").strip() != b"HEAD"
            or _git(checkout, "ls-files", "-v", "-z") != flags
        ):
            return None
        return head
    except WorkspaceError, OSError, ValueError:
        # Supplemental evidence is optional; fingerprint failures retain their
        # existing preflight and audit behavior.
        return None


def _in_origin_main_history(checkout: Path, head: str) -> bool:
    """Prove the destination is reachable from the current remote-tracking ref."""
    try:
        origin_head = resolve_revision(checkout, "refs/remotes/origin/main")
        _git(checkout, "merge-base", "--is-ancestor", head, origin_head)
    except WorkspaceError:
        return False
    return True


def _toplevel(repository: Path) -> str | None:
    """The real path of the checkout holding repository; None without one (a bare repository)."""
    try:
        output = _git(repository, "rev-parse", "--show-toplevel")
    except WorkspaceError:
        return None
    # Strip only the line terminator: a checkout path may itself contain newlines.
    return os.path.realpath(os.fsdecode(output.removesuffix(b"\n")))


def _registered(common_dir: Path) -> set[str] | None:
    """The checkout paths registered now; None when they cannot be listed."""
    try:
        output = _git(common_dir, "worktree", "list", "--porcelain", "-z")
    except WorkspaceError:
        return None
    return {
        os.fsdecode(field[len(b"worktree ") :]) for field in output.split(b"\x00") if field.startswith(b"worktree ")
    }


def _absent(checkout: Path) -> bool:
    """Whether the path entry itself is missing; any other ``lstat`` outcome is not absent."""
    try:
        checkout.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def snapshot_checkouts(repository: Path) -> CheckoutSnapshot:
    """Fingerprint all registered checkouts, retaining None and safe failure metadata.

    The checkout holding repository and the main worktree (listed first) are protected;
    when repository has no checkout of its own, every registered checkout is.
    A non-protected registration whose path is absent is recorded as ``_ABSENT``
    without fingerprinting or failing.
    """
    records = _git(repository, "worktree", "list", "--porcelain", "-z").split(b"\x00\x00")
    result = CheckoutSnapshot(git_common_dir(repository))
    target = _toplevel(repository)
    result.target = target
    for index, record in enumerate(records):
        fields = record.split(b"\x00")
        if b"bare" in fields:
            continue
        locked = any(field == b"locked" or field.startswith(b"locked ") for field in fields)
        prunable = any(field == b"prunable" or field.startswith(b"prunable ") for field in fields)
        for field in fields:
            if field.startswith(b"worktree "):
                path = os.fsdecode(field[len(b"worktree ") :])
                if index == 0:
                    result.main = path
                protected = target is None or index == 0 or os.path.realpath(path) == target
                if protected:
                    result.protected.add(path)
                result.flags[path] = (locked, prunable)
                if not protected and _absent(Path(path)):
                    result[path] = _ABSENT
                    continue
                try:
                    result[path] = _fingerprint(Path(path))
                except WorkspaceError as error:
                    result[path] = None
                    result.failures[path] = CheckoutAudit(
                        path=path,
                        kind="unavailable_before",
                        reason=error.reason,
                        locked=locked,
                        prunable=prunable,
                        protected=protected,
                    )
    if (
        result.main is not None
        and target is not None
        and os.path.realpath(result.main) != target
        and any(os.path.realpath(path) == target for path in result)
        and result.get(result.main) is not None
    ):
        fingerprint = result[result.main]
        if fingerprint is not None:
            result.clean_main_head = _clean_detached_head(Path(result.main), fingerprint)
    return result


def _reject_unavailable(snapshot: CheckoutSnapshot) -> NoReturn:
    """Reject the failures still recorded in the snapshot, in path order."""
    raise CheckoutAuditError([snapshot.failures[path] for path in sorted(snapshot.failures)])


def require_auditable_checkouts(repository: Path) -> CheckoutSnapshot:
    """Preflight for strict consumers; never repair, prune, reserve or launch.

    A non-protected registration whose path is absent is recorded as absent
    without waiting or rejecting. A non-protected registration that cannot be
    fingerprinted is listed again immediately and then at intervals, because
    another session's ``git worktree remove`` deletes the directory before its
    registration. A registration that disappears within the wait is dropped
    from the snapshot, as it did not exist when the run started. Protected
    failures, registrations that remain, and a listing that cannot be read are
    still rejected.
    """
    try:
        snapshot = snapshot_checkouts(repository)
    except WorkspaceError as error:
        raise CheckoutAuditError(
            [CheckoutAudit(path=str(repository), kind="unavailable_before", reason=error.reason)]
        ) from None
    if not snapshot.failures:
        return snapshot
    if any(failure.protected for failure in snapshot.failures.values()):
        _reject_unavailable(snapshot)
    deadline = time.monotonic() + _REMOVAL_SETTLE_SECONDS
    while True:
        registered = _registered(snapshot.common_dir) if snapshot.common_dir is not None else None
        if registered is None:
            _reject_unavailable(snapshot)
        for path in sorted(snapshot.failures):
            if path not in registered:
                del snapshot.failures[path]
                snapshot.flags.pop(path, None)
                snapshot.pop(path, None)
        if not snapshot.failures:
            return snapshot
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _reject_unavailable(snapshot)
        time.sleep(min(_REMOVAL_POLL_SECONDS, remaining))


def audit_checkouts(before: dict[str, str | None]) -> list[CheckoutAudit]:
    """Distinguish unavailable baselines, later failures, removals and observed content changes.

    A recovered checkout cannot retroactively prove a run's missing baseline.
    Ordinary historical dictionaries remain accepted with an unknown fixed reason,
    every checkout protected and no removal told apart. Flags describe the captured
    registration, not permission to delete it. A checkout unreadable after the run
    was removed only if its registration is gone too; a non-protected checkout that
    was already unreadable before the run is reclassified the same way, while a
    protected one stays unavailable. The registrations are listed once, after every
    fingerprint, giving a concurrent removal the most time to finish.
    A non-protected registration recorded as absent reports no finding while the
    path stays absent; a path that has appeared is a content change, or the usual
    unreadable outcome when it still cannot be fingerprinted.
    """
    snapshot = before if isinstance(before, CheckoutSnapshot) else None
    findings: list[CheckoutAudit] = []
    unreadable: list[CheckoutAudit] = []
    missing_before: list[CheckoutAudit] = []
    for path, fingerprint in sorted(before.items()):
        locked, prunable = snapshot.flags.get(path, (False, False)) if snapshot is not None else (False, False)
        protected = snapshot is None or path in snapshot.protected
        if fingerprint is None:
            failure = snapshot.failures.get(path) if snapshot is not None else None
            finding = failure or CheckoutAudit(
                path=path, kind="unavailable_before", reason="audit_unavailable", protected=protected
            )
            if snapshot is not None and path not in snapshot.protected:
                missing_before.append(finding)
            else:
                findings.append(finding)
            continue
        if fingerprint == _ABSENT and not protected and _absent(Path(path)):
            continue
        try:
            current = _fingerprint(Path(path))
        except WorkspaceError as error:
            unreadable.append(
                CheckoutAudit(
                    path=path,
                    kind="unavailable_after",
                    reason=error.reason,
                    locked=locked,
                    prunable=prunable,
                    protected=protected,
                )
            )
        else:
            if current != fingerprint:
                moved = False
                if snapshot is not None and path == snapshot.main and snapshot.clean_main_head is not None:
                    head = _clean_detached_head(Path(path), current)
                    registered = _registered(snapshot.common_dir) if snapshot.common_dir else None
                    moved = (
                        head is not None
                        and head != snapshot.clean_main_head
                        and _in_origin_main_history(Path(path), head)
                        and registered is not None
                        and path in registered
                        and snapshot.target is not None
                        and any(os.path.realpath(item) == snapshot.target for item in registered)
                    )
                findings.append(
                    CheckoutAudit(
                        path=path,
                        kind="head_moved" if moved else "content_changed",
                        reason="head_moved" if moved else "content_changed",
                        locked=locked,
                        prunable=prunable,
                        protected=protected,
                    )
                )
    if unreadable or missing_before:
        registered = _registered(snapshot.common_dir) if snapshot is not None and snapshot.common_dir else None
        for finding in unreadable:
            if registered is not None and finding.path not in registered:
                finding.kind = "removed"
        for finding in missing_before:
            if registered is not None and finding.path not in registered:
                finding = finding.model_copy(update={"kind": "removed"})
            findings.append(finding)
        findings.extend(unreadable)
    return sorted(findings, key=lambda finding: finding.path)


def blocks_acceptance(finding: CheckoutAudit) -> bool:
    """Whether strict consumers reject a run on this finding.

    A proven clean detached main HEAD movement to origin/main's history is non-blocking despite protection.
    Otherwise protected findings and unauditable registrations block acceptance;
    changes or removal of another checkout do not.
    """
    return finding.kind != "head_moved" and (
        finding.protected or finding.kind in ("unavailable_before", "unavailable_after")
    )


def changed_checkouts(before: dict[str, str | None]) -> list[str]:
    """Historical conservative warning list, without changing the audit boundary."""
    return [finding.path for finding in audit_checkouts(before)]
