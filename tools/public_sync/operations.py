from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from tools.public_sync.git import (
    RepositoryError,
    add_worktree,
    ensure_clean,
    is_ancestor,
    read_public_refs,
    run_git,
    run_git_bytes,
    stage_gitlink,
)
from tools.public_sync.merge import MergeConflict, merge_snapshots
from tools.public_sync.model import (
    AckResult,
    Manifest,
    Ownership,
    PreparedWorktree,
    RepositorySide,
)
from tools.public_sync.snapshot import materialize, snapshot_commit, snapshot_worktree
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
    raw = run_git_bytes(repo, "diff", "--name-only", "-z", old_oid, new_oid)
    try:
        return tuple(
            PurePosixPath(item.decode("utf-8"))
            for item in raw.split(b"\0")
            if item
        )
    except UnicodeDecodeError as error:
        raise RepositoryError("diff path is not UTF-8") from error


def _classify_public_change(
    path: PurePosixPath, manifest: Manifest
) -> Ownership | None:
    public_side = manifest.classify(path, RepositorySide.PUBLIC)
    if public_side is Ownership.SHARED or public_side is Ownership.PUBLIC:
        return public_side
    return None


def _public_checkout(parent: Path, manifest: Manifest) -> Path:
    return parent / Path(*manifest.public_path.parts)


def _stage_shared_roots(
    worktree: Path, shared_roots: tuple[PurePosixPath, ...]
) -> None:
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
        raise UnsafeSyncError(
            f"unclassified parent paths: {_format_path_list(bad)}"
        )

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
        raise RepositoryError(
            "public origin/main matches gitlink; nothing to import "
            f"({p1[:12]})"
        )

    if not is_ancestor(public_checkout, p0, p1):
        raise UnsafeSyncError(
            "public origin/main is not a fast-forward of gitlink "
            f"({p0[:12]}..{p1[:12]} diverged)"
        )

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
            "public advance includes unclassified or parent-owned paths: "
            f"{_format_path_list(ordered)}"
        )

    if not has_shared:
        raise AckRequired(
            "public origin/main is a fast-forward of gitlink with "
            f"public-owned changes only ({p0[:12]}..{p1[:12]}); "
            "use ack instead of import"
        )

    base = snapshot_commit(public_checkout, p0, manifest.shared)
    ours = snapshot_worktree(parent, manifest.shared)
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
    base_oid = run_git(parent, "rev-parse", "origin/main")
    add_worktree(
        parent,
        worktree_path,
        branch=branch,
        start_point="origin/main",
    )

    materialize(merged.snapshot, worktree_path, manifest.shared)
    _stage_shared_roots(worktree_path, manifest.shared)
    stage_gitlink(worktree_path, manifest.public_path, p1)

    staged_names = [
        line
        for line in run_git(
            worktree_path, "diff", "--cached", "--name-only"
        ).splitlines()
        if line
    ]
    staged_paths = tuple(PurePosixPath(name) for name in staged_names)

    return PreparedWorktree(
        path=worktree_path,
        branch=branch,
        staged_paths=staged_paths,
        base_oid=base_oid,
        target_oid=p1,
    )


def prepare_export(parent: Path, manifest: Manifest) -> PreparedWorktree:
    """Placeholder until Task 7 implements export preparation."""
    raise RepositoryError("operation 'export' is not available")


def prepare_ack(parent: Path, manifest: Manifest) -> AckResult:
    """Placeholder until Task 7 implements ack preparation."""
    raise RepositoryError("operation 'ack' is not available")
