from __future__ import annotations

from pathlib import Path, PurePosixPath

from tools.public_sync.git import (
    RepositoryError,
    ensure_clean,
    is_ancestor,
    read_public_refs,
    run_git_bytes,
)
from tools.public_sync.model import (
    Manifest,
    Ownership,
    PublicRefs,
    RepositorySide,
    StateReport,
    SyncState,
)
from tools.public_sync.snapshot import snapshot_commit, snapshot_worktree


def unclassified_parent_paths(
    parent: Path, manifest: Manifest
) -> tuple[PurePosixPath, ...]:
    raw = run_git_bytes(parent, "ls-files", "-z", "--cached")
    try:
        paths = tuple(
            PurePosixPath(item.decode("utf-8"))
            for item in raw.split(b"\0")
            if item
        )
    except UnicodeDecodeError as error:
        raise RepositoryError("tracked path is not UTF-8") from error
    return tuple(
        sorted(
            path
            for path in paths
            if manifest.classify(path, RepositorySide.PARENT) is None
        )
    )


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
    """Return ownership of a path that appears in the public history delta.

    Shared and public-owned paths are allowed. Parent-owned or unclassified
    paths make the advance unsafe.
    """
    public_side = manifest.classify(path, RepositorySide.PUBLIC)
    if public_side is Ownership.SHARED or public_side is Ownership.PUBLIC:
        return public_side
    return None


def _format_path_list(paths: tuple[PurePosixPath, ...]) -> str:
    return ", ".join(path.as_posix() for path in paths)


def classify_state(parent: Path, manifest: Manifest) -> StateReport:
    bad = unclassified_parent_paths(parent, manifest)
    if bad:
        return StateReport(
            state=SyncState.UNSAFE,
            refs=None,
            parent_digest=None,
            public_digest=None,
            reason=f"unclassified parent paths: {_format_path_list(bad)}",
        )

    ensure_clean(parent)
    public_checkout = parent / Path(*manifest.public_path.parts)
    refs: PublicRefs = read_public_refs(
        parent,
        Path(*manifest.public_path.parts),
        manifest.public_remote,
    )

    p0 = refs.gitlink_oid
    p1 = refs.remote_main_oid

    parent_snapshot = snapshot_worktree(parent, manifest.shared)
    public_snapshot = snapshot_commit(public_checkout, p1, manifest.shared)
    parent_digest = parent_snapshot.digest()
    public_digest = public_snapshot.digest()

    if p0 == p1:
        if parent_digest == public_digest:
            return StateReport(
                state=SyncState.SYNCHRONIZED,
                refs=refs,
                parent_digest=parent_digest,
                public_digest=public_digest,
                reason="gitlink and shared content match public origin/main",
            )
        return StateReport(
            state=SyncState.EXPORT_REQUIRED,
            refs=refs,
            parent_digest=parent_digest,
            public_digest=public_digest,
            reason="parent shared content differs from public at matched gitlink",
        )

    if not is_ancestor(public_checkout, p0, p1):
        return StateReport(
            state=SyncState.UNSAFE,
            refs=refs,
            parent_digest=parent_digest,
            public_digest=public_digest,
            reason=(
                f"public origin/main is not a fast-forward of gitlink "
                f"({p0[:12]}..{p1[:12]} diverged)"
            ),
        )

    changed = _diff_paths(public_checkout, p0, p1)
    unsafe_paths: list[PurePosixPath] = []
    has_shared = False
    has_public_only = False
    for path in changed:
        ownership = _classify_public_change(path, manifest)
        if ownership is Ownership.SHARED:
            has_shared = True
        elif ownership is Ownership.PUBLIC:
            has_public_only = True
        else:
            unsafe_paths.append(path)

    if unsafe_paths:
        ordered = tuple(sorted(unsafe_paths))
        return StateReport(
            state=SyncState.UNSAFE,
            refs=refs,
            parent_digest=parent_digest,
            public_digest=public_digest,
            reason=(
                "public advance includes unclassified or parent-owned paths: "
                f"{_format_path_list(ordered)}"
            ),
        )

    if has_shared:
        return StateReport(
            state=SyncState.IMPORT_REQUIRED,
            refs=refs,
            parent_digest=parent_digest,
            public_digest=public_digest,
            reason=(
                f"public origin/main is a fast-forward of gitlink "
                f"with shared changes ({p0[:12]}..{p1[:12]})"
            ),
        )

    # Public-owned changes only (or empty path list after rename edge cases).
    reason = (
        f"public origin/main is a fast-forward of gitlink "
        f"with public-owned changes only ({p0[:12]}..{p1[:12]}); ack allowed"
    )
    if not has_public_only:
        reason = (
            f"public origin/main is a fast-forward of gitlink "
            f"({p0[:12]}..{p1[:12]}); ack allowed"
        )
    return StateReport(
        state=SyncState.IMPORT_REQUIRED,
        refs=refs,
        parent_digest=parent_digest,
        public_digest=public_digest,
        reason=reason,
    )
