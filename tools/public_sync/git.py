from __future__ import annotations

import re
import subprocess
from pathlib import Path, PurePosixPath

from tools.public_sync.model import PublicRefs

_OID_RE = re.compile(r"^[0-9a-f]{40}$")


class RepositoryError(RuntimeError):
    """A repository does not satisfy the synchronization contract."""


def run_git_result(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
    )


def run_git(repo: Path, *args: str) -> str:
    result = run_git_result(repo, *args)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RepositoryError(f"git {' '.join(args)} failed in {repo} (exit {result.returncode}): {detail}")
    return result.stdout.rstrip("\n")


def run_git_bytes(repo: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or b"").decode("utf-8", errors="replace").strip()
        raise RepositoryError(f"git {' '.join(args)} failed in {repo} (exit {result.returncode}): {detail}")
    return result.stdout


def ensure_clean(repo: Path) -> None:
    status = run_git(repo, "status", "--porcelain")
    if status:
        raise RepositoryError(f"dirty worktree at {repo}:\n{status}")


def gitlink_oid(parent: Path, relative: PurePosixPath) -> str:
    # -z keeps the record unquoted and separates <mode> SP <type> SP <oid> from
    # the path with a TAB, so paths containing spaces parse correctly.
    raw = run_git_bytes(parent, "ls-tree", "-z", "HEAD", "--", relative.as_posix())
    records = [record for record in raw.split(b"\0") if record]
    if len(records) != 1:
        raise RepositoryError(f"not a gitlink: {relative}")
    meta, separator, path_bytes = records[0].partition(b"\t")
    fields = meta.decode("utf-8", errors="replace").split(" ")
    if not separator or len(fields) != 3:
        raise RepositoryError(f"malformed ls-tree record for {relative}")
    mode, kind, oid = fields
    name = path_bytes.decode("utf-8", errors="replace")
    if (mode, kind, name) != ("160000", "commit", relative.as_posix()):
        raise RepositoryError(f"not a gitlink: {relative}")
    return oid


def is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    result = run_git_result(repo, "merge-base", "--is-ancestor", ancestor, descendant)
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    detail = (result.stderr or result.stdout or "").strip()
    raise RepositoryError(f"git merge-base --is-ancestor failed in {repo} (exit {result.returncode}): {detail}")


def add_worktree(
    repo: Path,
    path: Path,
    *,
    branch: str,
    start_point: str,
) -> None:
    run_git(repo, "worktree", "add", "-b", branch, str(path), start_point)


def stage_gitlink(repo: Path, relative: PurePosixPath, oid: str) -> None:
    if not _OID_RE.fullmatch(oid):
        raise RepositoryError(f"invalid gitlink oid: {oid!r}")
    run_git(
        repo,
        "update-index",
        "--add",
        "--cacheinfo",
        f"160000,{oid},{relative.as_posix()}",
    )


def read_public_refs(
    parent: Path,
    public_path: Path,
    expected_remote: str,
) -> PublicRefs:
    checkout = parent / public_path
    if not checkout.is_dir():
        raise RepositoryError(f"public checkout missing: {checkout}")

    remote_url = run_git(checkout, "remote", "get-url", "origin")
    if remote_url != expected_remote:
        raise RepositoryError(f"remote URL mismatch: got {remote_url!r}, expected {expected_remote!r}")

    symbolic = run_git_result(checkout, "symbolic-ref", "-q", "HEAD")
    if symbolic.returncode == 0:
        raise RepositoryError(f"public checkout must be detached HEAD, got {symbolic.stdout.strip()!r}")
    if symbolic.returncode != 1:
        detail = (symbolic.stderr or symbolic.stdout or "").strip()
        raise RepositoryError(f"git symbolic-ref -q HEAD failed in {checkout} (exit {symbolic.returncode}): {detail}")

    ensure_clean(checkout)

    link_oid = gitlink_oid(parent, PurePosixPath(public_path.as_posix()))
    checkout_oid = run_git(checkout, "rev-parse", "HEAD")

    run_git(checkout, "fetch", "origin", "main")
    remote_main_oid = run_git(checkout, "rev-parse", "origin/main")

    return PublicRefs(
        gitlink_oid=link_oid,
        checkout_oid=checkout_oid,
        remote_main_oid=remote_main_oid,
        remote_url=remote_url,
    )
