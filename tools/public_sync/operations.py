from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from tools.public_sync.git import (
    RepositoryError,
    add_worktree,
    ensure_clean,
    is_ancestor,
    read_public_refs,
    run_git,
    run_git_bytes,
    run_git_result,
    stage_gitlink,
)
from tools.public_sync.merge import MergeConflict, merge_snapshots
from tools.public_sync.model import (
    AckResult,
    BootstrapResult,
    Manifest,
    Ownership,
    PreparedWorktree,
    RepositorySide,
)
from tools.public_sync.safety import (
    ScannerUnavailableError,
    SecretLeakError,
    config_path,
    scan_generated_tree,
)
from tools.public_sync.snapshot import Snapshot, UnsafeEntryError, materialize, snapshot_commit, snapshot_worktree
from tools.public_sync.state import unclassified_parent_paths

_OID_RE = re.compile(r"^[0-9a-f]{40}$")


class MergeConflictError(RuntimeError):
    def __init__(self, conflicts: tuple[MergeConflict, ...]) -> None:
        self.conflicts = conflicts
        super().__init__("; ".join(f"{c.path}: {c.reason}" for c in conflicts))


class AckRequired(RuntimeError):
    """The public advance changes only public-owned paths."""


class UnsafeSyncError(RuntimeError):
    """Semantic sync safety violation (ownership / non-fast-forward / unsafe paths)."""


def _format_path_list(paths: tuple[PurePosixPath, ...]) -> str:
    return ", ".join(path.as_posix() for path in paths)


def _diff_paths(repo: Path, old_oid: str, new_oid: str) -> tuple[PurePosixPath, ...]:
    raw = run_git_bytes(repo, "diff", "--no-renames", "--name-only", "-z", old_oid, new_oid)
    try:
        return tuple(PurePosixPath(item.decode("utf-8")) for item in raw.split(b"\0") if item)
    except UnicodeDecodeError as error:
        raise RepositoryError("diff path is not UTF-8") from error


def _staged_paths(repo: Path) -> tuple[PurePosixPath, ...]:
    """Return staged paths, NUL-separated so quoting and newlines cannot corrupt them."""
    raw = run_git_bytes(repo, "diff", "--cached", "--name-only", "-z")
    try:
        return tuple(PurePosixPath(item.decode("utf-8")) for item in raw.split(b"\0") if item)
    except UnicodeDecodeError as error:
        raise RepositoryError("staged path is not UTF-8") from error


def _describe_parity_failure(expected: Snapshot, actual: Snapshot) -> str:
    """Name the paths that make *actual* diverge from *expected*."""
    missing = tuple(sorted(path for path in expected.entries if path not in actual.entries))
    unexpected = tuple(sorted(path for path in actual.entries if path not in expected.entries))
    differing = tuple(
        sorted(
            path for path, blob in expected.entries.items() if path in actual.entries and actual.entries[path] != blob
        )
    )
    details: list[str] = []
    if missing:
        details.append(f"missing: {_format_path_list(missing)}")
    if unexpected:
        details.append(f"unexpected: {_format_path_list(unexpected)}")
    if differing:
        details.append(f"differing content or mode: {_format_path_list(differing)}")
    if not details:
        return "digest differs without a path-level difference"
    return "; ".join(details)


def _classify_public_change(path: PurePosixPath, manifest: Manifest) -> Ownership | None:
    public_side = manifest.classify(path, RepositorySide.PUBLIC)
    if public_side is Ownership.SHARED or public_side is Ownership.PUBLIC:
        return public_side
    return None


def _public_checkout(parent: Path, manifest: Manifest) -> Path:
    return parent / Path(*manifest.public_path.parts)


def _stage_shared_roots(worktree: Path, shared_roots: tuple[PurePosixPath, ...]) -> None:
    """Stage shared roots that exist on disk or are already tracked.

    Empty pathspecs (roots never present in this tree) are skipped so ``git add``
    does not fail with ``pathspec did not match``.
    """
    pathspecs: list[str] = []
    for root in shared_roots:
        root_s = root.as_posix()
        target = worktree.joinpath(*root.parts)
        tracked = run_git(worktree, "ls-files", "--", root_s)
        if target.exists() or target.is_symlink() or tracked:
            pathspecs.append(root_s)
    if pathspecs:
        run_git(worktree, "add", "-A", "--", *pathspecs)


def prepare_import(parent: Path, manifest: Manifest) -> PreparedWorktree:
    """Prepare an isolated parent worktree with public shared changes staged.

    Calculates snapshots and merge results before any worktree mutation.
    Does not create a commit or touch remotes.
    """
    # Ownership gate before any remote-state decisions (matches classify_state).
    bad = unclassified_parent_paths(parent, manifest)
    if bad:
        raise UnsafeSyncError(f"unclassified parent paths: {_format_path_list(bad)}")

    ensure_clean(parent)
    public_rel = Path(*manifest.public_path.parts)
    public_checkout = _public_checkout(parent, manifest)
    ensure_clean(public_checkout)

    refs = read_public_refs(parent, public_rel, manifest.public_remote)
    p0 = refs.gitlink_oid
    p1 = refs.remote_main_oid

    if not _OID_RE.fullmatch(p1):
        raise RepositoryError(f"invalid remote main oid: {p1!r}")

    if p0 == p1:
        raise RepositoryError(f"public origin/main matches gitlink; nothing to import ({p1[:12]})")

    if not is_ancestor(public_checkout, p0, p1):
        raise UnsafeSyncError(f"public origin/main is not a fast-forward of gitlink ({p0[:12]}..{p1[:12]} diverged)")

    changed = _diff_paths(public_checkout, p0, p1)
    unsafe_paths: list[PurePosixPath] = []
    has_shared = False
    for path in changed:
        ownership = _classify_public_change(path, manifest)
        if ownership is Ownership.SHARED:
            has_shared = True
        elif ownership is Ownership.PUBLIC:
            continue
        else:
            unsafe_paths.append(path)

    if unsafe_paths:
        ordered = tuple(sorted(unsafe_paths))
        raise UnsafeSyncError(
            f"public advance includes unclassified or parent-owned paths: {_format_path_list(ordered)}"
        )

    if not has_shared:
        raise AckRequired(
            "public origin/main is a fast-forward of gitlink with "
            f"public-owned changes only ({p0[:12]}..{p1[:12]}); "
            "use ack instead of import"
        )

    base_oid = run_git(parent, "rev-parse", "origin/main")
    base = snapshot_commit(public_checkout, p0, manifest.shared)
    ours = snapshot_commit(parent, base_oid, manifest.shared)
    theirs = snapshot_commit(public_checkout, p1, manifest.shared)
    merged = merge_snapshots(base, ours, theirs)

    if merged.conflicts:
        raise MergeConflictError(merged.conflicts)

    # Mutation boundary: only after a conflict-free merge result.
    short = p1[:12]
    branch = f"sync/import-public-{short}"
    worktree_path = parent / ".worktrees" / f"public-import-{short}"

    if worktree_path.exists():
        raise RepositoryError(
            f"import worktree already exists at {worktree_path}; "
            f"remove it with: git worktree remove {worktree_path.resolve()}"
        )

    (parent / ".worktrees").mkdir(parents=True, exist_ok=True)
    add_worktree(
        parent,
        worktree_path,
        branch=branch,
        start_point=base_oid,
    )
    worktree_abs = worktree_path.resolve()
    cleanup = f"git worktree remove {worktree_abs}"

    # Worktree exists: never auto-remove. Annotate later failures with cleanup.
    try:
        materialize(merged.snapshot, worktree_path, manifest.shared)
        _stage_shared_roots(worktree_path, manifest.shared)

        imported_snapshot = snapshot_worktree(worktree_path, manifest.shared)
        if imported_snapshot.digest() != merged.snapshot.digest():
            detail = _describe_parity_failure(merged.snapshot, imported_snapshot)
            raise RepositoryError(f"import snapshot parity failed after materialize/stage ({detail})")

        stage_gitlink(worktree_path, manifest.public_path, p1)

        # Shared-only temp tree: never scan parent-only configuration.
        with TemporaryDirectory(prefix="public-sync-import-scan-") as tmp:
            scan_root = Path(tmp)
            materialize(merged.snapshot, scan_root, manifest.shared)
            scan_generated_tree(scan_root, config_path(parent))

        staged_paths = _staged_paths(worktree_path)
    except (SecretLeakError, ScannerUnavailableError) as error:
        raise type(error)(f"{error}; import worktree left at {worktree_abs}; remove it with: {cleanup}") from error
    except Exception as error:
        raise RepositoryError(f"{error}; import worktree left at {worktree_abs}; remove it with: {cleanup}") from error

    return PreparedWorktree(
        path=worktree_path,
        branch=branch,
        staged_paths=staged_paths,
        base_oid=base_oid,
        target_oid=p1,
    )


def _destination_is_inside_parent(destination: Path, parent: Path) -> bool:
    """Return True when *destination* is the parent root or a path beneath it."""
    parent_abs = parent.resolve()
    dest_abs = destination.resolve()
    if dest_abs == parent_abs:
        return True
    try:
        dest_abs.relative_to(parent_abs)
    except ValueError:
        return False
    return True


def bootstrap_failure_suffix(destination: Path) -> str:
    """Recovery guidance appended to failures that fire after bootstrap mutates *destination*."""
    return (
        f"bootstrap destination left modified at {destination}; "
        "inspect `git status --short` and restore it to a clean unborn state before retrying"
    )


def prepare_bootstrap_export(parent: Path, destination: Path, manifest: Manifest) -> BootstrapResult:
    """Materialize shared files into a clean unborn public clone for the first release.

    Destination must be an absolute path to the root of a Git repository with no
    commits, an empty porcelain status, and ``origin`` set to
    ``manifest.public_remote``. Does not commit or push. Scans the whole
    destination after staging.
    """
    if not destination.is_absolute():
        raise RepositoryError(f"bootstrap destination must be an absolute path: {destination}")

    dest_abs = destination.resolve()
    if not dest_abs.is_dir():
        raise RepositoryError(f"bootstrap destination is not a directory: {dest_abs}")

    if _destination_is_inside_parent(dest_abs, parent):
        raise RepositoryError(f"bootstrap destination is inside the parent repository: {dest_abs}")

    bad = unclassified_parent_paths(parent, manifest)
    if bad:
        raise UnsafeSyncError(f"unclassified parent paths: {_format_path_list(bad)}")

    ensure_clean(parent)

    git_dir = run_git_result(dest_abs, "rev-parse", "--git-dir")
    if git_dir.returncode != 0:
        detail = (git_dir.stderr or git_dir.stdout or "").strip()
        raise RepositoryError(f"bootstrap destination is not a Git repository: {dest_abs} ({detail})")

    toplevel = run_git_result(dest_abs, "rev-parse", "--show-toplevel")
    if toplevel.returncode != 0:
        detail = (toplevel.stderr or toplevel.stdout or "").strip()
        raise RepositoryError(f"bootstrap destination is not a Git work tree: {dest_abs} ({detail})")
    if Path(toplevel.stdout.strip()).resolve() != dest_abs:
        raise RepositoryError(
            f"bootstrap destination is not the repository root: {dest_abs} "
            f"(repository root: {toplevel.stdout.strip()})"
        )

    head = run_git_result(dest_abs, "rev-parse", "--verify", "HEAD")
    if head.returncode == 0:
        raise RepositoryError(
            f"bootstrap destination already has a commit (not unborn): {dest_abs} HEAD={head.stdout.strip()}"
        )
    if head.returncode not in {1, 128}:
        detail = (head.stderr or head.stdout or "").strip()
        raise RepositoryError(f"git rev-parse --verify HEAD failed in {dest_abs} (exit {head.returncode}): {detail}")

    ensure_clean(dest_abs)

    remote_url = run_git(dest_abs, "remote", "get-url", "origin")
    if remote_url != manifest.public_remote:
        raise RepositoryError(f"remote URL mismatch: got {remote_url!r}, expected {manifest.public_remote!r}")

    parent_snapshot = snapshot_worktree(parent, manifest.shared)

    failure_suffix = bootstrap_failure_suffix(dest_abs)

    try:
        materialize(parent_snapshot, dest_abs, manifest.shared)
        _stage_shared_roots(dest_abs, manifest.shared)

        exported_snapshot = snapshot_worktree(dest_abs, manifest.shared)
        if exported_snapshot.digest() != parent_snapshot.digest():
            detail = _describe_parity_failure(parent_snapshot, exported_snapshot)
            raise RepositoryError(f"bootstrap snapshot parity failed after materialize/stage ({detail})")

        scan_generated_tree(dest_abs, config_path(parent))
        staged_paths = _staged_paths(dest_abs)
    except (SecretLeakError, ScannerUnavailableError) as error:
        raise type(error)(f"{error}; {failure_suffix}") from error
    except RepositoryError as error:
        raise RepositoryError(f"{error}; {failure_suffix}") from error
    except (UnsafeEntryError, OSError) as error:
        raise type(error)(f"{error}; {failure_suffix}") from error

    return BootstrapResult(destination=dest_abs, staged_paths=staged_paths)


def prepare_export(parent: Path, manifest: Manifest) -> PreparedWorktree:
    """Prepare an isolated public worktree with parent shared changes staged.

    Requires ``P0 == P1``. Creates a worktree owned by the nested public
    repository. Does not create a commit or touch remotes.
    """
    bad = unclassified_parent_paths(parent, manifest)
    if bad:
        raise UnsafeSyncError(f"unclassified parent paths: {_format_path_list(bad)}")

    ensure_clean(parent)
    public_checkout = _public_checkout(parent, manifest)
    ensure_clean(public_checkout)

    public_rel = Path(*manifest.public_path.parts)
    refs = read_public_refs(parent, public_rel, manifest.public_remote)
    p0 = refs.gitlink_oid
    p1 = refs.remote_main_oid

    if not _OID_RE.fullmatch(p1):
        raise RepositoryError(f"invalid remote main oid: {p1!r}")

    if p0 != p1:
        raise RepositoryError(
            f"public origin/main is ahead of gitlink ({p0[:12]}..{p1[:12]}); import or ack before export"
        )

    parent_head = run_git(parent, "rev-parse", "HEAD")
    if not _OID_RE.fullmatch(parent_head):
        raise RepositoryError(f"invalid parent HEAD oid: {parent_head!r}")

    parent_snapshot = snapshot_worktree(parent, manifest.shared)

    short = parent_head[:12]
    branch = f"sync/export-parent-{short}"
    worktree_path = parent / ".worktrees" / f"public-export-{short}"
    worktree_abs = worktree_path.resolve()
    public_abs = public_checkout.resolve()
    cleanup = f"git -C {public_abs} worktree remove {worktree_abs}"

    if worktree_path.exists():
        raise RepositoryError(
            f"export worktree already exists at {worktree_abs}; "
            f"owner repository: {public_abs}; remove it with: {cleanup}"
        )

    (parent / ".worktrees").mkdir(parents=True, exist_ok=True)
    add_worktree(
        public_checkout,
        worktree_path,
        branch=branch,
        start_point=p0,
    )

    # Worktree exists: never auto-remove. Annotate later failures with cleanup.
    try:
        materialize(parent_snapshot, worktree_path, manifest.shared)
        _stage_shared_roots(worktree_path, manifest.shared)

        exported_snapshot = snapshot_worktree(worktree_path, manifest.shared)
        if exported_snapshot.digest() != parent_snapshot.digest():
            detail = _describe_parity_failure(parent_snapshot, exported_snapshot)
            raise RepositoryError(f"export snapshot parity failed after materialize/stage ({detail})")

        scan_generated_tree(worktree_path, config_path(parent))

        staged_paths = _staged_paths(worktree_path)
    except (SecretLeakError, ScannerUnavailableError) as error:
        raise type(error)(
            f"{error}; export worktree left at {worktree_abs}; "
            f"owner repository: {public_abs}; remove it with: {cleanup}"
        ) from error
    except Exception as error:
        raise RepositoryError(
            f"{error}; export worktree left at {worktree_abs}; "
            f"owner repository: {public_abs}; remove it with: {cleanup}"
        ) from error

    return PreparedWorktree(
        path=worktree_path,
        branch=branch,
        staged_paths=staged_paths,
        base_oid=p0,
        target_oid=parent_head,
    )


def prepare_ack(parent: Path, manifest: Manifest) -> AckResult:
    """Advance the nested public checkout to P1 and stage the parent gitlink.

    Accepts (a) public-owned-only advances or (b) parent shared digest equal to
    public P1. Does not create a commit.
    """
    bad = unclassified_parent_paths(parent, manifest)
    if bad:
        raise UnsafeSyncError(f"unclassified parent paths: {_format_path_list(bad)}")

    ensure_clean(parent)
    public_checkout = _public_checkout(parent, manifest)
    public_rel = Path(*manifest.public_path.parts)
    refs = read_public_refs(parent, public_rel, manifest.public_remote)
    p0 = refs.gitlink_oid
    p1 = refs.remote_main_oid

    if not _OID_RE.fullmatch(p1):
        raise RepositoryError(f"invalid remote main oid: {p1!r}")

    if p0 == p1:
        raise RepositoryError(f"nothing to ack; gitlink already matches origin/main ({p1[:12]})")

    if not is_ancestor(public_checkout, p0, p1):
        raise UnsafeSyncError(f"public origin/main is not a fast-forward of gitlink ({p0[:12]}..{p1[:12]} diverged)")

    changed = _diff_paths(public_checkout, p0, p1)
    unsafe_paths: list[PurePosixPath] = []
    has_shared = False
    for path in changed:
        ownership = _classify_public_change(path, manifest)
        if ownership is Ownership.SHARED:
            has_shared = True
        elif ownership is Ownership.PUBLIC:
            continue
        else:
            unsafe_paths.append(path)

    if unsafe_paths:
        ordered = tuple(sorted(unsafe_paths))
        raise UnsafeSyncError(
            f"public advance includes unclassified or parent-owned paths: {_format_path_list(ordered)}"
        )

    parent_snapshot = snapshot_worktree(parent, manifest.shared)
    public_snapshot = snapshot_commit(public_checkout, p1, manifest.shared)
    digests_match = parent_snapshot.digest() == public_snapshot.digest()

    if has_shared and not digests_match:
        raise UnsafeSyncError(
            f"unimported shared differences between parent and public ({p0[:12]}..{p1[:12]}); import before ack"
        )

    # Mutation: move public checkout to detached P1, stage parent gitlink only.
    run_git(public_checkout, "checkout", "--detach", p1)
    stage_gitlink(parent, manifest.public_path, p1)

    return AckResult(public_oid=p1, staged_path=manifest.public_path)
