"""Detached worktrees and observational audits, never automatic cleanup.

Audits cover HEAD, index entries, tracked files and nonignored untracked files
(including initialized submodule checkouts). Gitignored resources, symlink
referents, and arbitrary directories outside registered checkouts are outside
this boundary. A changed fingerprint is evidence of change, not attribution.

A run audits the checkout it was given (the target). The repository's main
worktree is not audited when it is not the target; when the target cannot be
identified (a bare repository), every registered checkout is protected.
Only registrations that cannot be audited block acceptance, and only when they
are not the identified target. Content changes and removals, including the
target's, and the target's own audit failures are non-blocking observations.

A non-protected registration whose path is absent is recorded as absent at the
start; still absent after the run it reports no finding, while a path that has
appeared counts as a change.
"""

import asyncio
import dataclasses
import hashlib
import os
import re
import stat
import subprocess
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Final, Literal, NoReturn, overload

from tools.agent_runner.adapters import LaunchSpec
from tools.agent_runner.environ import literal_environ
from tools.agent_runner.models import AuditReason, CheckoutAudit
from tools.agent_runner.process import ProcessResult, execute
from tools.agent_runner.worktree_git import (
    WINDOW_SECONDS as _RACE_WINDOW_SECONDS,
)
from tools.agent_runner.worktree_git import (
    PreparationReason,
    RegistrationStderr,
    classify_preparation_stderr,
    classify_registration_stderr,
    is_race_failure,
    is_race_stderr,
    retry_git,
)
from tools.agent_runner.worktree_git import (
    next_delay as _next_race_delay,
)

_REMOVAL_SETTLE_SECONDS = 30.0
_REMOVAL_POLL_SECONDS = 1.0
_GIT_TIMEOUT_SECONDS: Final = 10.0
_PREPARATION_STDERR_READ_BYTES: Final = 1 << 20
_RETRY_POLL_SECONDS: Final = 0.05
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
        stderr_form: RegistrationStderr | None = None,
        incomplete_registration: bool = False,
    ) -> None:
        super().__init__("agent-runner workspace operation failed")
        self.reason: AuditReason = reason
        self.preparation_reason: PreparationReason | None = preparation_reason
        self.stderr_form: RegistrationStderr | None = stderr_form
        self.incomplete_registration: bool = incomplete_registration


class CheckoutSnapshot(dict[str, str | None]):
    """Keep the historical mapping API while preserving checkout-local diagnostics.

    protected holds the registered paths the run protects: the target, or every
    registration when the target is unknown. The main worktree is not listed at
    all when it is not the target. common_dir lists the registrations again after
    the run, even when the given checkout is gone.
    A value is a fingerprint, None for an unreadable checkout, or the ``_ABSENT``
    marker for a non-protected registration whose path was missing at the start.
    """

    def __init__(self, common_dir: Path | None = None) -> None:
        super().__init__()
        self.failures: dict[str, CheckoutAudit] = {}
        self.flags: dict[str, tuple[bool, bool]] = {}
        self.protected: set[str] = set()
        self.common_dir = common_dir
        self.target: str | None = None


class CheckoutAuditError(Exception):
    """Strict callers reject an unauditable baseline before any paid work or reservation."""

    def __init__(self, findings: list[CheckoutAudit]) -> None:
        super().__init__("registered checkouts cannot be audited before execution")
        self.findings = findings


def _git_environment() -> dict[str, str]:
    """The environment for Git calls: ambient Git routing must not redirect the requested repository."""
    return {key: value for key, value in literal_environ().items() if not key.startswith("GIT_")}


@overload
def _git(
    repository: Path, *arguments: str, timeout: float = _GIT_TIMEOUT_SECONDS, raw: Literal[False] = False
) -> bytes: ...


@overload
def _git(
    repository: Path, *arguments: str, timeout: float = _GIT_TIMEOUT_SECONDS, raw: Literal[True]
) -> subprocess.CompletedProcess[bytes]: ...


def _git(
    repository: Path, *arguments: str, timeout: float = _GIT_TIMEOUT_SECONDS, raw: bool = False
) -> bytes | subprocess.CompletedProcess[bytes]:
    """Run Git in the requested repository; optionally return the result even when it fails."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repository), *arguments],
            check=not raw,
            timeout=timeout,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_git_environment(),
        )
    except subprocess.CalledProcessError as error:
        if isinstance(error.stderr, bytes):
            stderr = error.stderr.decode("utf-8", errors="replace")
        elif isinstance(error.stderr, str):
            stderr = error.stderr
        else:
            stderr = ""
        raise WorkspaceError("git_unavailable", stderr_form=classify_registration_stderr(stderr)) from None
    except OSError, ValueError, subprocess.SubprocessError:
        raise WorkspaceError("git_unavailable") from None
    if raw:
        return result
    return result.stdout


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


def _read_preparation_stderr(path: Path) -> str | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            return stream.read(_PREPARATION_STDERR_READ_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None


def _archived_log_path(path: Path, attempt_number: int) -> Path:
    return path.with_name(f"{path.stem}.try-{attempt_number}{path.suffix}")


def _archive_logs_exist(stdout_path: Path, stderr_path: Path, attempt_number: int) -> bool:
    for original in (stdout_path, stderr_path):
        archived = _archived_log_path(original, attempt_number)
        if archived.exists() or archived.is_symlink():
            return True
    return False


def _archive_attempt_logs(stdout_path: Path, stderr_path: Path, attempt_number: int) -> bool:
    if _archive_logs_exist(stdout_path, stderr_path, attempt_number):
        return False
    if stdout_path.is_symlink() or stderr_path.is_symlink():
        return False
    archived_stdout = _archived_log_path(stdout_path, attempt_number)
    archived_stderr = _archived_log_path(stderr_path, attempt_number)
    try:
        os.link(stdout_path, archived_stdout, follow_symlinks=False)
    except OSError:
        return False
    try:
        os.link(stderr_path, archived_stderr, follow_symlinks=False)
    except OSError:
        try:
            archived_stdout.unlink()
        except OSError:
            pass
        return False
    for original in (stdout_path, stderr_path):
        try:
            original.unlink()
        except OSError:
            pass
    return True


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
    common_dir: Path | None = None,
    extra_env: Mapping[str, str] = {},
) -> ProcessResult:
    """Supervise checkout and its helpers; retain partial directories and logs.

    Accept only an already-resolved full commit ID. No synchronous Git calls or
    worker threads are used; deadline/cancellation and independent stop evidence
    have the same semantics as agent execution. ``extra_env`` adds or overrides
    values for the supervised command without allowing Git routing overrides.

    ``common_dir`` is the common directory of ``repository`` (the value of
    ``git_common_dir``); when it is None, only ``registration_unreadable`` counts
    as a race form.

    Retries ``git worktree add`` up to ``worktree_git.ATTEMPTS`` total executions
    only when ``execute`` returns a stop-confirmed non-zero ``response_failed``,
    ``destination`` does not exist, and ``stderr_path`` (opened with
    ``O_NOFOLLOW``, up to 1 MiB) shows a concurrent registration change: either
    ``registration_unreadable`` (a registration another git is adding), or, given
    ``common_dir``, ``Invalid path`` under ``<common dir>/worktrees`` or a failed
    ``could not create directory`` of a path there (another git is removing one).
    A retry for the removing form limits the retry window to
    ``min(deadline_seconds, worktree_git.WINDOW_SECONDS from the start)`` and
    never widens it again; a retry only for ``registration_unreadable`` keeps the
    role deadline. Each execution, which writes, still receives the role's
    remaining time. Before each retry, moves ``stdout_path`` and ``stderr_path`` to
    ``<stem>.try-<k><suffix>`` without overwriting existing files; cancels during
    the backoff sleep return ``interrupted``.
    """
    if re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", commit) is None:
        raise WorkspaceError(preparation_reason="revision_invalid")
    if not repository.is_dir():
        raise WorkspaceError(preparation_reason="unknown")
    if destination.exists() or destination.is_symlink():
        raise WorkspaceError(preparation_reason="destination_exists")

    started = time.monotonic()
    deadline = started + deadline_seconds
    spec = LaunchSpec(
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
    )
    cwd = repository.absolute()
    env = _git_environment()
    env.update({key: value for key, value in extra_env.items() if not key.startswith("GIT_")})
    tries = 0
    # A retry only for registration_unreadable keeps the role deadline; the
    # removing form shortens it to the race window and never widens it again.
    retry_until = deadline
    while True:
        tries += 1
        result = await execute(
            spec,
            cwd=cwd,
            env=env,
            deadline_seconds=max(0.0, deadline - time.monotonic()),
            cancel=cancel,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            secrets=secrets,
        )
        if result.state != "response_failed" or not result.stop_confirmed or result.exit_code in (0, None):
            return dataclasses.replace(result, elapsed_seconds=time.monotonic() - started)
        if destination.exists() or destination.is_symlink():
            return dataclasses.replace(result, elapsed_seconds=time.monotonic() - started)
        stderr_text = _read_preparation_stderr(stderr_path)
        if stderr_text is None:
            return dataclasses.replace(result, elapsed_seconds=time.monotonic() - started)
        if classify_preparation_stderr(stderr_text) != "registration_unreadable":
            if not is_race_stderr(stderr_text, repository.absolute(), common_dir):
                return dataclasses.replace(result, elapsed_seconds=time.monotonic() - started)
            retry_until = min(retry_until, started + _RACE_WINDOW_SECONDS)
        delay = _next_race_delay(tries, retry_until)
        if delay is None or _archive_logs_exist(stdout_path, stderr_path, tries):
            return dataclasses.replace(result, elapsed_seconds=time.monotonic() - started)
        wait_until = time.monotonic() + delay
        while True:
            if cancel.is_set():
                return ProcessResult("interrupted", None, True, time.monotonic() - started)
            remaining_wait = wait_until - time.monotonic()
            if remaining_wait <= 0:
                break
            await asyncio.sleep(min(_RETRY_POLL_SECONDS, remaining_wait))
        if cancel.is_set():
            return ProcessResult("interrupted", None, True, time.monotonic() - started)
        if destination.exists() or destination.is_symlink() or retry_until - time.monotonic() <= 0:
            return dataclasses.replace(result, elapsed_seconds=time.monotonic() - started)
        if not _archive_attempt_logs(stdout_path, stderr_path, tries):
            return dataclasses.replace(result, elapsed_seconds=time.monotonic() - started)


def _nested_head(checkout: Path) -> bytes:
    """HEAD of a nested repository for its fingerprint; an unborn branch yields a marker (#1300).

    Only Git exit codes decide: a missing ref (``show-ref --exists`` exit 2) behind a valid
    symbolic HEAD is unborn, while a broken ref, a failed lookup, an invalid ref name or a
    detached unresolvable HEAD stays unauditable.
    """
    verified = _git(checkout, "rev-parse", "--verify", "-q", "HEAD", raw=True)
    if verified.returncode == 0:
        return verified.stdout
    if verified.returncode != 1 or verified.stderr:
        stderr = verified.stderr.decode("utf-8", errors="replace")
        raise WorkspaceError("git_unavailable", stderr_form=classify_registration_stderr(stderr))
    symbolic = _git(checkout, "symbolic-ref", "-q", "--no-recurse", "HEAD", raw=True)
    lines = symbolic.stdout.split(b"\n")
    if (
        symbolic.returncode != 0
        or symbolic.stderr
        or len(lines) != 2
        or lines[1]
        or not lines[0].startswith(b"refs/heads/")
    ):
        raise WorkspaceError("git_unavailable")
    ref = os.fsdecode(lines[0])
    if _git(checkout, "check-ref-format", ref, raw=True).returncode != 0:
        raise WorkspaceError("git_unavailable")
    if _git(checkout, "show-ref", "--exists", ref, raw=True).returncode != 2:
        raise WorkspaceError("git_unavailable")
    return b"unborn\x00" + lines[0]


def _fingerprint(checkout: Path, *, mark_incomplete: bool = False, allow_unborn: bool = False) -> str:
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
    try:
        head = _nested_head(checkout) if allow_unborn else _git(checkout, "rev-parse", "--verify", "HEAD")
    except WorkspaceError as error:
        if mark_incomplete and error.stderr_form is not None:
            raise WorkspaceError("git_unavailable", incomplete_registration=True) from None
        raise
    add(head)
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
                try:
                    with path.open("rb") as stream:
                        while chunk := stream.read(65536):
                            content.update(chunk)
                except FileNotFoundError, NotADirectoryError:
                    # Vanished between lstat and open: a content change, like a missing lstat.
                    add(b"missing")
                    continue
                add(content.digest())
            elif stat.S_ISDIR(mode) and (path / ".git").exists():
                add(_fingerprint(path, allow_unborn=True).encode())
    except OSError:
        raise WorkspaceError("filesystem_unavailable") from None
    return digest.hexdigest()


def _fingerprint_listed(checkout: Path, *, in_progress: bool) -> str:
    if not in_progress:
        return _fingerprint(checkout)
    deadline = time.monotonic() + _RACE_WINDOW_SECONDS
    tries = 0
    while True:
        tries += 1
        try:
            return _fingerprint(checkout, mark_incomplete=True)
        except WorkspaceError as error:
            if not error.incomplete_registration:
                raise
            delay = _next_race_delay(tries, deadline)
            if delay is None:
                raise
            time.sleep(delay)


def _list_registrations(repository: Path, until: float | None = None) -> bytes:
    """List worktree registrations, retrying transient concurrent-registration failures.

    Runs the first ``git worktree list --porcelain -z`` with
    ``_GIT_TIMEOUT_SECONDS`` regardless of ``until``, then retries the race forms
    (``registration_unreadable`` while another git is adding a registration, and
    ``Invalid path`` under ``<common dir>/worktrees[/<id>]`` while another git is
    removing one) up to ``worktree_git.ATTEMPTS`` total executions within
    ``worktree_git.WINDOW_SECONDS`` from the start of the loop (or ``until`` when
    earlier), bounding each retry's timeout to the remaining window.
    """
    env = _git_environment()

    def run(timeout: float | None) -> subprocess.CompletedProcess[bytes]:
        return _git(
            repository,
            "worktree",
            "list",
            "--porcelain",
            "-z",
            timeout=_GIT_TIMEOUT_SECONDS if timeout is None else min(_GIT_TIMEOUT_SECONDS, timeout),
            raw=True,
        )

    def may_retry(result: subprocess.CompletedProcess[bytes], deadline: float) -> bool:
        return is_race_failure(result.stderr, repository, env=env, deadline=deadline)

    # _git turns both the initial launch failure/timeout and a retry's into
    # WorkspaceError("git_unavailable"), so nothing here has to catch them again.
    result = retry_git(run, may_retry, until=until)
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace")
        raise WorkspaceError("git_unavailable", stderr_form=classify_registration_stderr(stderr))
    return result.stdout


def _toplevel(repository: Path) -> str | None:
    """The real path of the checkout holding repository; None without one (a bare repository)."""
    try:
        output = _git(repository, "rev-parse", "--show-toplevel")
    except WorkspaceError:
        return None
    # Strip only the line terminator: a checkout path may itself contain newlines.
    return os.path.realpath(os.fsdecode(output.removesuffix(b"\n")))


def _registered(common_dir: Path, until: float | None = None) -> set[str] | None:
    """The checkout paths registered now; None when they cannot be listed."""
    try:
        output = _list_registrations(common_dir, until)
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
    """Fingerprint registered checkouts, retaining None and safe failure metadata.

    The checkout holding repository (the target) is protected. The main worktree
    (listed first) is not fingerprinted or protected when it is not the target;
    when repository has no checkout of its own, every registered checkout is
    protected. A non-protected registration whose path is absent is recorded as
    ``_ABSENT`` without fingerprinting or failing.

    Registration listing retries the race forms (``registration_unreadable`` and
    ``Invalid path`` while another git removes a worktree) via
    ``_list_registrations`` (up to ``worktree_git.ATTEMPTS`` executions within
    ``worktree_git.WINDOW_SECONDS``). A ``locked`` registration whose listed
    ``HEAD`` is all zeros retries initial ``HEAD`` failures caused by an
    incomplete registration via ``_fingerprint_listed`` under the same bounds.
    """
    records = _list_registrations(repository).split(b"\x00\x00")
    result = CheckoutSnapshot(git_common_dir(repository))
    target = _toplevel(repository)
    result.target = target
    for index, record in enumerate(records):
        fields = record.split(b"\x00")
        if b"bare" in fields:
            continue
        locked = any(field == b"locked" or field.startswith(b"locked ") for field in fields)
        prunable = any(field == b"prunable" or field.startswith(b"prunable ") for field in fields)
        null_head = any(
            field.startswith(b"HEAD ") and (oid := field[len(b"HEAD ") :]) and oid == b"0" * len(oid)
            for field in fields
        )
        for field in fields:
            if field.startswith(b"worktree "):
                path = os.fsdecode(field[len(b"worktree ") :])
                if index == 0 and target is not None and os.path.realpath(path) != target:
                    continue
                protected = target is None or index == 0 or os.path.realpath(path) == target
                if protected:
                    result.protected.add(path)
                result.flags[path] = (locked, prunable)
                if not protected and _absent(Path(path)):
                    result[path] = _ABSENT
                    continue
                try:
                    result[path] = _fingerprint_listed(Path(path), in_progress=locked and null_head)
                except WorkspaceError as error:
                    result[path] = None
                    result.failures[path] = CheckoutAudit(
                        path=path,
                        kind="unavailable_before",
                        reason=error.reason,
                        locked=locked,
                        prunable=prunable,
                        protected=protected,
                        target=target is not None and os.path.realpath(path) == target,
                    )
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
    from the snapshot, as it did not exist when the run started. The identified
    target's own failure never rejects or waits; it stays in the snapshot as an
    unavailable_before observation with target set. When the target is unknown,
    protected failures still reject immediately. Registrations that remain and
    a listing that cannot be read are still rejected.
    """
    try:
        snapshot = snapshot_checkouts(repository)
    except WorkspaceError as error:
        raise CheckoutAuditError(
            [CheckoutAudit(path=str(repository), kind="unavailable_before", reason=error.reason)]
        ) from None
    if not snapshot.failures:
        return snapshot
    waiting = {path: failure for path, failure in snapshot.failures.items() if not failure.target}
    if any(failure.protected for failure in waiting.values()):
        _reject_unavailable(snapshot)
    if not waiting:
        return snapshot
    deadline = time.monotonic() + _REMOVAL_SETTLE_SECONDS
    while True:
        registered = _registered(snapshot.common_dir, deadline) if snapshot.common_dir is not None else None
        if registered is None:
            _reject_unavailable(snapshot)
        for path in sorted(waiting):
            if path not in registered:
                del snapshot.failures[path]
                del waiting[path]
                snapshot.flags.pop(path, None)
                snapshot.pop(path, None)
        if not waiting:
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
    Findings about the identified target carry target=True; with blocks_acceptance
    they are observations, not acceptance blockers.
    """
    snapshot = before if isinstance(before, CheckoutSnapshot) else None
    target = snapshot.target if snapshot is not None else None
    findings: list[CheckoutAudit] = []
    unreadable: list[CheckoutAudit] = []
    missing_before: list[CheckoutAudit] = []
    for path, fingerprint in sorted(before.items()):
        locked, prunable = snapshot.flags.get(path, (False, False)) if snapshot is not None else (False, False)
        protected = snapshot is None or path in snapshot.protected
        is_target = target is not None and os.path.realpath(path) == target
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
                    target=is_target,
                )
            )
        else:
            if current != fingerprint:
                findings.append(
                    CheckoutAudit(
                        path=path,
                        kind="content_changed",
                        reason="content_changed",
                        locked=locked,
                        prunable=prunable,
                        protected=protected,
                        target=is_target,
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

    Only registrations that cannot be audited block acceptance, and only when
    they are not the identified target. Content changes, removals, and the
    target's own audit failures are non-blocking observations; consumers that
    import results verify the target's state separately.
    """
    return finding.kind in ("unavailable_before", "unavailable_after") and not finding.target


def changed_checkouts(before: dict[str, str | None]) -> list[str]:
    """Historical conservative warning list, without changing the audit boundary."""
    return [finding.path for finding in audit_checkouts(before)]
