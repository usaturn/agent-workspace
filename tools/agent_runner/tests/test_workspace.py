"""Git workspace isolation and audits against real repositories."""

import asyncio
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.agent_runner import environ, workspace
from tools.agent_runner.workspace import (
    WorkspaceError,
    _git,  # pyright: ignore[reportPrivateUsage] - exercise the bounded helper directly
    changed_checkouts,
    create_worktree,
    resolve_revision,
    snapshot_checkouts,
)
from tools.test_support.repos import SubmoduleState, create_owned_worktree, create_parent_repo, create_workspace


def git(repository: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "repository"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / "tracked.txt").write_text("committed\n")
    (root / ".gitignore").write_text("ignored/\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "initial")
    return root


# Returning a symbolic revision would let a later branch movement change the worktree commit.
def test_resolve_revision_pins_commit_not_branch(repository: Path) -> None:
    initial = git(repository, "rev-parse", "HEAD")
    assert resolve_revision(repository) == initial
    (repository / "tracked.txt").write_text("second\n")
    git(repository, "commit", "-qam", "second")
    assert resolve_revision(repository, "HEAD~1") == initial


# Hashing porcelain status alone misses a symlink retargeted while it was already dirty at entry.
def test_audit_detects_retargeted_symlink(repository: Path, tmp_path: Path) -> None:
    external = create_worktree(repository, "HEAD", tmp_path / "external checkout\nwith newline")
    path = external / "untracked.txt"
    path.symlink_to("first-target")
    before = snapshot_checkouts(repository)
    assert changed_checkouts(before) == []
    path.unlink()
    path.symlink_to("different-target")
    assert changed_checkouts(before) == [str(external)]


@pytest.mark.parametrize("mutation", ["add", "chmod", "index", "head"])
def test_audit_detects_checkout_mutations(repository: Path, mutation: str) -> None:
    before = snapshot_checkouts(repository)
    path = repository / "tracked.txt"
    if mutation == "add":
        (repository / "new.txt").write_text("new file")
    elif mutation == "chmod":
        path.chmod(0o755)
    elif mutation == "index":
        git(repository, "update-index", "--assume-unchanged", "tracked.txt")
        # Changing the staged blob, not merely an index flag, is audited.
        path.write_text("staged change")
        git(repository, "update-index", "--no-assume-unchanged", "tracked.txt")
        git(repository, "add", "tracked.txt")
        path.write_text("committed\n")
    else:
        git(repository, "commit", "--allow-empty", "-qm", "advance HEAD")
    assert changed_checkouts(before) == [str(repository)]


def test_repair_of_moved_main_and_linked_worktree_preserves_all_resources(repository: Path, tmp_path: Path) -> None:
    old_parent = tmp_path / "旧 root"
    external = create_worktree(repository, "HEAD", old_parent / "checkout\n日本語")
    (external / "tracked.txt").write_text("dirty tracked")
    (external / "tracked.txt").chmod(0o751)
    (external / "untracked.txt").write_text("untracked content")
    (external / "ignored").mkdir()
    (external / "ignored" / "resource").write_text("ignored content")
    (external / "link").symlink_to("untracked.txt")
    head = git(repository, "rev-parse", "HEAD")
    moved_repository = tmp_path / "new-repository"
    repository.rename(moved_repository)
    moved_parent = tmp_path / "new-root"
    old_parent.rename(moved_parent)
    moved = moved_parent / external.name
    git(moved_repository, "worktree", "repair", str(moved))
    assert git(moved, "rev-parse", "HEAD") == head
    assert git(moved, "rev-parse", "--git-common-dir") == str(moved_repository / ".git")
    assert (moved / "tracked.txt").read_text() == "dirty tracked"
    assert (moved / "tracked.txt").stat().st_mode & 0o777 == 0o751
    assert (moved / "untracked.txt").read_text() == "untracked content"
    assert (moved / "ignored" / "resource").read_text() == "ignored content"
    assert os.readlink(moved / "link") == "untracked.txt"
    fresh = workspace.require_auditable_checkouts(moved_repository)
    assert set(fresh) == {str(moved_repository), str(moved)}
    assert workspace.audit_checkouts(fresh) == []


# Initialized submodule working files remain tracked/nonignored checkout content.
def test_audit_detects_submodule_dirty_content(tmp_path: Path) -> None:
    parent = create_parent_repo(tmp_path / "parent", submodule_state=SubmoduleState.PINNED)
    tracked = parent.root / "public" / "README.md"
    tracked.write_text("already dirty")
    before = snapshot_checkouts(parent.root)
    tracked.write_text("dirty edit")
    assert changed_checkouts(before) == [str(parent.root)]


# A repository that another session's pytest only `git init`ed inside its worktree has no
# commit yet (#1300). Its working files are still auditable, so launching must not be
# rejected, and a change to them after launch must not drop out of the findings.
def test_unborn_nested_repository_is_audited(repository: Path, tmp_path: Path) -> None:
    other = create_worktree(repository, "HEAD", tmp_path / "other session")
    nested = other / "nested-check" / "pytest 一時" / "nested"
    nested.mkdir(parents=True)
    git(nested, "init", "-q")
    before = workspace.require_auditable_checkouts(repository)
    assert workspace.audit_checkouts(before) == []
    (nested / "added.txt").write_text("written after launch\n")
    assert [finding.path for finding in workspace.audit_checkouts(before)] == [str(other)]


# A non-protected registration whose checkout is absent at the start has nothing a worker
# could change, so the preflight records the absence instead of rejecting every run (#1080).
# A checkout that appears there during the run must still be reported.
def test_checkout_absent_at_start_is_reported_when_it_appears(repository: Path, tmp_path: Path) -> None:
    external = create_worktree(repository, "HEAD", tmp_path / "登録 checkout\n消えた場所")
    parked = tmp_path / "parked"
    external.rename(parked)
    before = workspace.require_auditable_checkouts(repository)
    parked.rename(external)
    assert [finding.path for finding in workspace.audit_checkouts(before)] == [str(external)]


# A protected checkout cannot be dropped, so its failure must be rejected before any
# registration read or wait, even when a later list would show the registration gone.
def test_protected_checkout_failure_is_rejected_without_waiting(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare = tmp_path / "bare.git"
    git(tmp_path, "clone", "-q", "--bare", str(repository), str(bare))
    linked = create_worktree(bare, "HEAD", tmp_path / "linked")
    shutil.rmtree(linked)

    def forbidden(*_: object) -> None:
        raise AssertionError("a protected failure must be rejected before listing or waiting")

    monkeypatch.setattr(workspace, "_REMOVAL_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(workspace, "_REMOVAL_POLL_SECONDS", 0.01)
    monkeypatch.setattr(workspace, "_registered", forbidden)
    monkeypatch.setattr(workspace, "time", SimpleNamespace(monotonic=time.monotonic, sleep=forbidden))
    with pytest.raises(workspace.CheckoutAuditError) as caught:
        workspace.require_auditable_checkouts(bare)
    assert [item.path for item in caught.value.findings] == [str(linked)]
    assert all(item.protected for item in caught.value.findings)


# An unlistable registration set cannot prove a missing checkout was removed, so the
# remaining failures must still reject the run instead of being treated as gone.
def test_unlistable_registrations_reject_the_remaining_failures(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    external = create_worktree(repository, "HEAD", tmp_path / "external")
    (external / ".git").write_text(f"gitdir: {tmp_path / 'absent'}\n")
    calls: list[Path] = []

    def unlistable(common_dir: Path, until: float | None = None) -> set[str] | None:
        calls.append(common_dir)
        return None

    monkeypatch.setattr(workspace, "_REMOVAL_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(workspace, "_REMOVAL_POLL_SECONDS", 0.01)
    monkeypatch.setattr(workspace, "_registered", unlistable)
    with pytest.raises(workspace.CheckoutAuditError) as caught:
        workspace.require_auditable_checkouts(repository)
    assert calls
    [finding] = caught.value.findings
    assert (finding.path, finding.kind) == (str(external), "unavailable_before")


def test_checkout_recovered_after_snapshot_is_still_reported(repository: Path, tmp_path: Path) -> None:
    external = create_worktree(repository, "HEAD", tmp_path / "external")
    gitfile = external / ".git"
    original = gitfile.read_bytes()
    gitfile.write_text(f"gitdir: {tmp_path / 'absent'}\n")
    before = snapshot_checkouts(repository)
    gitfile.write_bytes(original)
    diagnostics = workspace.audit_checkouts(before)
    assert [item.path for item in diagnostics] == [str(external)]
    assert all(workspace.blocks_acceptance(item) for item in diagnostics)
    assert changed_checkouts(before) == [str(external)]


# A linked worktree removed by another session can be unreadable at the snapshot and lose its
# registration only afterwards (#1025). Only a registration that is gone proves removal. An
# entirely absent directory is recorded as absent instead (#1080), so the checkouts here still
# exist with a stale .git link.
def test_unavailable_before_is_removed_only_when_registration_is_gone(repository: Path, tmp_path: Path) -> None:
    gone = create_worktree(repository, "HEAD", tmp_path / "帰属不明 checkout\n改行")
    kept = create_worktree(repository, "HEAD", tmp_path / "kept checkout")
    for checkout in (gone, kept):
        (checkout / ".git").write_text(f"gitdir: {tmp_path / 'absent'}\n")
    before = snapshot_checkouts(repository)
    shutil.rmtree(gone)
    git(repository, "worktree", "remove", "--force", str(gone))
    findings = {finding.path: finding for finding in workspace.audit_checkouts(before)}
    assert (findings[str(gone)].kind, findings[str(gone)].protected) == ("removed", False)
    assert not workspace.blocks_acceptance(findings[str(gone)])
    assert (findings[str(kept)].kind, findings[str(kept)].protected) == ("unavailable_before", False)
    assert workspace.blocks_acceptance(findings[str(kept)])
    assert before.failures[str(gone)].kind == "unavailable_before"


# A bare repository has no checkout of its own, so every registration is protected (#1004).
def test_protected_unavailable_before_is_not_reclassified_after_removal(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-q")
    git(source, "config", "user.name", "Test")
    git(source, "config", "user.email", "test@example.invalid")
    (source / "tracked.txt").write_text("committed\n")
    git(source, "add", ".")
    git(source, "commit", "-qm", "initial")
    bare = tmp_path / "bare.git"
    git(tmp_path, "clone", "-q", "--bare", str(source), str(bare))
    linked = create_worktree(bare, "HEAD", tmp_path / "linked")
    shutil.rmtree(linked)
    before = snapshot_checkouts(bare)
    git(bare, "worktree", "remove", "--force", str(linked))
    [finding] = workspace.audit_checkouts(before)
    assert (finding.path, finding.kind, finding.protected) == (str(linked), "unavailable_before", True)
    assert workspace.blocks_acceptance(finding)


# Other sessions change and clean up their own worktrees while a run is going (#756, #1099).
# The main worktree is not audited when it is not the target; the target's content changes are
# non-blocking observations; a checkout that vanished while still registered stays unauditable
# (#647) and blocks. The workspace has the real shape: an origin/main detached main worktree
# with linked worktrees beside it.
@pytest.mark.parametrize(
    ("which", "kind", "protected"),
    [
        ("target", "content_changed", True),
        ("other", "unavailable_after", False),
    ],
)
def test_audit_skips_the_main_worktree_and_blocks_only_unauditable_others(
    tmp_path: Path, which: str, kind: str, protected: bool
) -> None:
    fixture = create_workspace(tmp_path / "case")
    main = fixture.root
    target = create_owned_worktree(main, tmp_path / "対象 checkout\n改行", name="feature")
    other = create_owned_worktree(main, tmp_path / "other session", name="worktree")
    before = snapshot_checkouts(target)
    assert str(main) not in before
    assert str(main) not in before.protected
    (main / "README.md").write_text("changed by another session\n")
    checkout = {"target": target, "other": other}[which]
    if which == "target":
        (checkout / "README.md").write_text("changed by another session\n")
    else:
        shutil.rmtree(checkout)
    [finding] = workspace.audit_checkouts(before)
    assert (finding.path, finding.kind, finding.protected) == (str(checkout), kind, protected)
    assert finding.target is (which == "target")
    assert workspace.blocks_acceptance(finding) is (kind == "unavailable_after")


# Without the registrations after the run, a vanished checkout cannot be told apart from a
# stale registration (#647), so it stays unauditable and blocking.
def test_unlisted_registrations_keep_a_vanished_checkout_unauditable(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = create_worktree(repository, "HEAD", tmp_path / "other session")
    before = snapshot_checkouts(repository)
    git(repository, "worktree", "remove", "--force", str(other))

    def listing_fails(
        checkout: Path, *arguments: str, timeout: float = 10.0, raw: bool = False
    ) -> bytes | subprocess.CompletedProcess[bytes]:
        if arguments[:2] == ("worktree", "list"):
            raise WorkspaceError()
        if raw:
            return _git(checkout, *arguments, timeout=timeout, raw=True)
        return _git(checkout, *arguments, timeout=timeout)

    monkeypatch.setattr(workspace, "_git", listing_fails)
    [finding] = workspace.audit_checkouts(before)
    assert (finding.path, finding.kind, finding.protected) == (str(other), "unavailable_after", False)
    assert workspace.blocks_acceptance(finding)


# Callers may name the target through a link; the registered path is the real one.
def test_target_given_through_a_symlink_is_protected(tmp_path: Path) -> None:
    fixture = create_workspace(tmp_path / "case")
    target = create_owned_worktree(fixture.root, tmp_path / "worktrees", name="feature")
    link = tmp_path / "link to feature"
    link.symlink_to(target, target_is_directory=True)
    before = snapshot_checkouts(link)
    (target / "README.md").write_text("changed through the link\n")
    [finding] = workspace.audit_checkouts(before)
    assert (finding.path, finding.protected, finding.target) == (str(target), True, True)
    assert not workspace.blocks_acceptance(finding)


# Without a known target (a bare repository has no checkout of its own), protect every checkout.
def test_unidentified_target_protects_every_checkout(repository: Path, tmp_path: Path) -> None:
    bare = tmp_path / "bare.git"
    git(tmp_path, "clone", "-q", "--bare", str(repository), str(bare))
    linked = create_worktree(bare, "HEAD", tmp_path / "linked")
    before = snapshot_checkouts(bare)
    (linked / "tracked.txt").write_text("changed")
    [finding] = workspace.audit_checkouts(before)
    assert (finding.path, finding.kind, finding.protected) == (str(linked), "content_changed", True)
    assert not workspace.blocks_acceptance(finding)
    (linked / ".git").write_text(f"gitdir: {tmp_path / 'absent'}\n")
    [finding] = workspace.audit_checkouts(before)
    assert (finding.path, finding.kind, finding.protected) == (str(linked), "unavailable_after", True)
    assert workspace.blocks_acceptance(finding)


def test_registration_list_failure_still_stops_snapshot(repository: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(*_: object, **__: object) -> bytes:
        raise WorkspaceError()

    monkeypatch.setattr(workspace, "_git", unavailable)
    with pytest.raises(WorkspaceError):
        snapshot_checkouts(repository)


# Missing subprocess timeouts allow repository helpers to hang even preflight.
def test_git_helper_timeout_has_safe_diagnostics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_git = tmp_path / "git"
    fake_git.write_text(f"#!{sys.executable}\nimport time; time.sleep(0.3); print('SECRET')\n")
    fake_git.chmod(0o755)
    # Git helpers run under the exec environment, not os.environ.
    monkeypatch.setattr(environ, "_literal", {"PATH": str(tmp_path)})
    real_run = subprocess.run

    def shortened(
        args: list[str],
        *,
        check: bool,
        stdout: int,
        stderr: int,
        env: dict[str, str],
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        return real_run(
            args, check=check, stdout=stdout, stderr=stderr, env=env, timeout=0.05 if timeout is not None else None
        )

    monkeypatch.setattr(subprocess, "run", shortened)
    arguments = ("rev-parse", "SECRET")
    with pytest.raises(WorkspaceError):
        _git(tmp_path, *arguments)


# Preparation must consume the already-pinned commit, without synchronous Git
# resolution, and ignore ambient Git routing when creating a detached worktree.
def test_async_preparation_uses_pinned_commit_and_safe_environment(
    repository: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commit = resolve_revision(repository)
    monkeypatch.setenv("GIT_DIR", "/bogus-ambient-git")
    # Ambient Git routing in the exec environment must not reach the helpers.
    monkeypatch.setattr(environ, "_literal", environ.literal_environ() | {"GIT_DIR": "/bogus-ambient-git"})

    def forbidden(*_: object) -> bytes:
        raise AssertionError("synchronous Git in async preparation")

    monkeypatch.setattr(workspace, "_git", forbidden)
    assert callable(getattr(workspace, "prepare_worktree", None))
    destination = tmp_path / "async-worktree"
    result = asyncio.run(
        workspace.prepare_worktree(
            repository,
            commit,
            destination,
            deadline_seconds=3,
            cancel=threading.Event(),
            stdout_path=tmp_path / "worktree.stdout.log",
            stderr_path=tmp_path / "worktree.stderr.log",
        )
    )
    assert result.state is None and result.exit_code == 0 and result.stop_confirmed
    assert (destination / "tracked.txt").read_text() == "committed\n"
    monkeypatch.delenv("GIT_DIR")
    assert git(destination, "rev-parse", "HEAD") == commit
    assert subprocess.run(["git", "-C", str(destination), "symbolic-ref", "-q", "HEAD"]).returncode != 0


# A git that keeps reporting another registration as unreadable must not keep an
# unattended preparation retrying until the role deadline.
def test_preparation_retry_on_unreadable_registration_stops_at_its_own_bound(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit = resolve_revision(repository)
    calls = tmp_path / "calls"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_git = bin_dir / "git"
    fake_git.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"open({str(calls)!r}, 'a').write('x')\n"
        "sys.stderr.write('fatal: failed to read .git/worktrees/worktree/commondir: Success\\n')\n"
        "sys.exit(128)\n"
    )
    fake_git.chmod(0o755)
    monkeypatch.setattr(
        environ, "_literal", environ.literal_environ() | {"PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"}
    )
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    deadline = 60.0
    started = time.monotonic()
    result = asyncio.run(
        workspace.prepare_worktree(
            repository,
            commit,
            attempt / "worktree",
            deadline_seconds=deadline,
            cancel=threading.Event(),
            stdout_path=attempt / "worktree.stdout.log",
            stderr_path=attempt / "worktree.stderr.log",
        )
    )
    elapsed = time.monotonic() - started
    assert result.state == "response_failed" and result.exit_code not in (0, None) and result.stop_confirmed
    assert len(calls.read_text()) > 1
    assert elapsed < deadline / 2


def test_git_common_dir_ignores_ambient_git_routing(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setattr(environ, "_literal", environ.literal_environ() | {"GIT_DIR": str(other / ".git")})
    assert workspace.git_common_dir(repository) == (repository / ".git").resolve()


def test_prepare_worktree_preflight_reports_finite_reasons_without_leaking_paths(
    repository: Path, tmp_path: Path
) -> None:
    commit = resolve_revision(repository)
    existing = tmp_path / "already-here-secret-path"
    existing.mkdir()
    with pytest.raises(WorkspaceError) as existing_error:
        asyncio.run(
            workspace.prepare_worktree(
                repository,
                commit,
                existing,
                deadline_seconds=3,
                cancel=threading.Event(),
                stdout_path=tmp_path / "existing.stdout.log",
                stderr_path=tmp_path / "existing.stderr.log",
            )
        )
    assert getattr(existing_error.value, "preparation_reason", None) == "destination_exists"
    assert str(existing) not in str(existing_error.value)

    with pytest.raises(WorkspaceError) as revision_error:
        asyncio.run(
            workspace.prepare_worktree(
                repository,
                "not-a-commit-sha",
                tmp_path / "fresh",
                deadline_seconds=3,
                cancel=threading.Event(),
                stdout_path=tmp_path / "rev.stdout.log",
                stderr_path=tmp_path / "rev.stderr.log",
            )
        )
    assert getattr(revision_error.value, "preparation_reason", None) == "revision_invalid"

    # Real Git failure returns ProcessResult (exit_code=128) without raising.
    stale = create_worktree(repository, "HEAD", tmp_path / "stale-worktree")
    shutil.rmtree(stale)
    result = asyncio.run(
        workspace.prepare_worktree(
            repository,
            commit,
            stale,
            deadline_seconds=3,
            cancel=threading.Event(),
            stdout_path=tmp_path / "stale.stdout.log",
            stderr_path=tmp_path / "stale.stderr.log",
        )
    )
    assert result.state == "response_failed" and result.exit_code == 128 and result.stop_confirmed
