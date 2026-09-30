"""Isolated, argv-only Git/GitHub operations for PR fix loops."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Protocol

from pydantic import field_validator

from tools.herdr_pr_review.loop_models import (
    ExecutionStatus,
    LoopContext,
    LoopError,
    LoopPhase,
    VerificationResult,
)
from tools.herdr_pr_review.models import PullRequestTarget, Repository, StrictModel

_SHA_PATTERN = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class GitAdapterError(LoopError):
    """GitHub または Git の操作が安全に完了しなかった。"""


class PullRequestSnapshot(StrictModel):
    """明示した PR と、現在の head repository/ref/SHA/state。"""

    target: PullRequestTarget
    head_repository: str
    head_branch: str
    head_sha: str
    state: str

    @field_validator("head_repository")
    @classmethod
    def _check_repository(cls, value: str) -> str:
        if not _REPOSITORY_PATTERN.fullmatch(value):
            raise ValueError("head repository must be owner/repository")
        return value

    @field_validator("head_branch")
    @classmethod
    def _check_branch(cls, value: str) -> str:
        if not value or value.startswith("-") or any(ord(char) < 32 for char in value):
            raise ValueError("head branch is invalid")
        return value

    @field_validator("head_sha")
    @classmethod
    def _check_sha(cls, value: str) -> str:
        if not _SHA_PATTERN.fullmatch(value):
            raise ValueError("head SHA must be a full lowercase Git hash")
        return value

    @field_validator("state")
    @classmethod
    def _check_state(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"OPEN", "CLOSED", "MERGED"}:
            raise ValueError("unknown pull request state")
        return normalized


class CommandRunner(Protocol):
    """差し替え可能な shell を介さないコマンド実行口。"""

    def __call__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        check: bool = True,
        shell: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """argv を shell=False で実行する。"""
        ...


def run_command(
    argv: Sequence[str],
    *,
    cwd: Path | None = None,
    check: bool = True,
    shell: bool = False,
) -> subprocess.CompletedProcess[str]:
    """環境由来の Git override を除き、配列 argv のみで実行する。"""
    if shell:
        raise ValueError("shell execution is not supported")
    environment = os.environ.copy()
    for name in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CEILING_DIRECTORIES",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
    ):
        environment.pop(name, None)
    return subprocess.run(
        list(argv),
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
        shell=False,
        env=environment,
        stdin=subprocess.DEVNULL,
    )


class GitPrAdapter:
    """Create a detached temporary worktree and safely publish its exact changed paths."""

    def __init__(
        self,
        repo_root: Path,
        *,
        runner: CommandRunner = run_command,
        temp_root: Path | None = None,
    ) -> None:
        self.repo_root = repo_root.resolve(strict=True)
        self.runner = runner
        self.temp_root = None if temp_root is None else temp_root.resolve(strict=True)
        self._owned_worktrees: dict[Path, PullRequestSnapshot] = {}

    def _run(
        self, argv: Sequence[str], *, cwd: Path | None = None, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        try:
            result = self.runner(argv, cwd=cwd, check=check, shell=False)
        except (OSError, subprocess.CalledProcessError) as error:
            command = " ".join(argv[:3])
            raise GitAdapterError(f"{command}: command failed") from error
        if check and result.returncode != 0:
            raise GitAdapterError(f"{argv[0]}: command failed with exit code {result.returncode}")
        return result

    def _git(self, *args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
        return self._run(("git", *args), cwd=cwd or self.repo_root, check=check)

    def snapshot(self, target: PullRequestTarget) -> PullRequestSnapshot:
        """Fetch a PR snapshot while always selecting its repository explicitly."""
        result = self._run(
            (
                "gh",
                "pr",
                "view",
                str(target.number),
                "--repo",
                target.repository.value,
                "--json",
                "number,state,headRefName,headRefOid,headRepository",
            )
        )
        try:
            payload = json.loads(result.stdout)
            if payload["number"] != target.number:
                raise ValueError("PR number mismatch")
            head_repository = payload["headRepository"]["nameWithOwner"]
            snapshot = PullRequestSnapshot(
                target=target,
                head_repository=head_repository,
                head_branch=payload["headRefName"],
                head_sha=payload["headRefOid"],
                state=payload["state"],
            )
        except (KeyError, TypeError, ValueError) as error:
            raise GitAdapterError("gh returned a missing or malformed pull request snapshot") from error
        return snapshot

    @staticmethod
    def assert_snapshot_unchanged(expected: PullRequestSnapshot, actual: PullRequestSnapshot) -> None:
        """Reject closed, retargeted, or externally advanced PR heads."""
        if actual.target != expected.target:
            raise GitAdapterError("pull request target changed")
        if actual.state != "OPEN":
            raise GitAdapterError(f"pull request is no longer open: {actual.state.lower()}")
        if (
            actual.head_repository != expected.head_repository
            or actual.head_branch != expected.head_branch
            or actual.head_sha != expected.head_sha
        ):
            raise GitAdapterError("pull request head changed outside this loop")

    def create_worktree(self, snapshot: PullRequestSnapshot) -> Path:
        """Create an adapter-owned detached worktree at the immutable snapshot SHA."""
        if snapshot.state != "OPEN":
            raise GitAdapterError("cannot create a worktree for a non-open pull request")
        if snapshot.head_branch == "main":
            raise GitAdapterError("reflection to the main branch is forbidden")
        if self.temp_root is not None and not self.temp_root.is_dir():
            raise GitAdapterError("temporary worktree parent is unavailable")
        try:
            parent = Path(tempfile.mkdtemp(prefix="maatlog-pr-loop-", dir=self.temp_root))
        except OSError as error:
            raise GitAdapterError("temporary worktree directory could not be created") from error
        worktree = parent / "worktree"
        try:
            self._git("worktree", "add", "--detach", "--", str(worktree), snapshot.head_sha)
            actual_head = self._git("-C", str(worktree), "rev-parse", "HEAD").stdout.strip()
            branch = self._git("-C", str(worktree), "branch", "--show-current").stdout.strip()
            if actual_head != snapshot.head_sha or branch:
                raise GitAdapterError("created worktree is not detached at the requested head")
        except Exception:
            # Keep a possibly registered/partially-created worktree for explicit recovery.
            raise
        resolved = worktree.resolve(strict=True)
        self._owned_worktrees[resolved] = snapshot
        return resolved

    def _owned_snapshot(self, worktree: Path) -> PullRequestSnapshot:
        try:
            resolved = worktree.resolve(strict=True)
        except OSError as error:
            raise GitAdapterError("worktree is unavailable") from error
        snapshot = self._owned_worktrees.get(resolved)
        if snapshot is None:
            raise GitAdapterError("worktree is not owned by this adapter")
        return snapshot

    @staticmethod
    def _validate_changed_path(path: str) -> None:
        pure = PurePosixPath(path)
        if (
            not path
            or pure.is_absolute()
            or ".." in pure.parts
            or "." in pure.parts
            or path.startswith("-")
            or "\x00" in path
            or any(ord(char) < 32 or 127 <= ord(char) < 160 for char in path)
            or pure.parts[0] == ".git"
        ):
            raise GitAdapterError("changed path is unsafe")

    def _validate_scope(self, snapshot: PullRequestSnapshot, paths: tuple[str, ...]) -> None:
        for path in paths:
            self._validate_changed_path(path)
            if snapshot.target.repository is Repository.PARENT and (path == "public" or path.startswith("public/")):
                raise GitAdapterError("parent public gitlink changes are forbidden")

    def changed_files(self, worktree: Path, *, base_sha: str) -> tuple[str, ...]:
        """List tracked and untracked changes relative to the fixed head, without path parsing ambiguity."""
        snapshot = self._owned_snapshot(worktree)
        if base_sha != snapshot.head_sha:
            raise GitAdapterError("requested diff base differs from the owned worktree head")
        actual_head = self._git("-C", str(worktree), "rev-parse", "HEAD").stdout.strip()
        if actual_head != base_sha:
            raise GitAdapterError("worktree HEAD changed before commit")
        tracked = self._git("-C", str(worktree), "diff", "--name-only", "--no-renames", "-z", base_sha, "--").stdout
        untracked = self._git("-C", str(worktree), "ls-files", "--others", "--exclude-standard", "-z").stdout
        paths = tuple(sorted(set(path for path in (*tracked.split("\0"), *untracked.split("\0")) if path)))
        self._validate_scope(snapshot, paths)
        for relative in paths:
            path = worktree / relative
            if path.is_symlink():
                raise GitAdapterError("symlink changes are forbidden")
        return paths

    def fingerprint(self, worktree: Path, *, base_sha: str) -> str:
        """Hash every changed path and its verified working-tree bytes."""
        paths = self.changed_files(worktree, base_sha=base_sha)
        digest = hashlib.sha256()
        for relative in paths:
            path = worktree / relative
            digest.update(relative.encode("utf-8", errors="surrogateescape"))
            digest.update(b"\0")
            if not path.exists():
                digest.update(b"deleted\0")
                continue
            if path.is_symlink() or not path.is_file():
                raise GitAdapterError("changed path is not a regular file")
            digest.update(b"file\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
        return digest.hexdigest()

    def verify(
        self,
        worktree: Path,
        *,
        context: LoopContext,
        commands: tuple[tuple[str, ...], ...],
    ) -> VerificationResult:
        """Run only validated argv commands with shell disabled, collecting failures."""
        self._owned_snapshot(worktree)
        if context.phase is not LoopPhase.VERIFY:
            raise GitAdapterError("verification context phase must be verify")
        encoded_commands = tuple(json.dumps(command, ensure_ascii=False) for command in commands)
        if not commands:
            return VerificationResult(
                context=context,
                status=ExecutionStatus.FAILED,
                checked_head_sha=context.head_sha,
                commands=encoded_commands,
                detail="no verification commands were supplied",
            )
        for command in commands:
            if not command or any(not argument for argument in command):
                raise GitAdapterError("verification command argv is empty or malformed")
            result = self._run(command, cwd=worktree, check=False)
            if result.returncode != 0:
                return VerificationResult(
                    context=context,
                    status=ExecutionStatus.FAILED,
                    checked_head_sha=context.head_sha,
                    commands=encoded_commands,
                    detail=f"verification command failed with exit code {result.returncode}",
                )
        return VerificationResult(
            context=context,
            status=ExecutionStatus.COMPLETED,
            checked_head_sha=context.head_sha,
            commands=encoded_commands,
            detail="all related verification commands passed",
        )

    def commit(
        self,
        worktree: Path,
        *,
        base_sha: str,
        changed_files: tuple[str, ...],
        message: str,
    ) -> str:
        """Stage only the verified paths and create one child commit of the snapshot head."""
        snapshot = self._owned_snapshot(worktree)
        if base_sha != snapshot.head_sha:
            raise GitAdapterError("commit base differs from the fixed PR head")
        self.assert_snapshot_unchanged(snapshot, self.snapshot(snapshot.target))
        paths = tuple(sorted(set(changed_files)))
        if not paths or paths != changed_files:
            raise GitAdapterError("changed paths must be non-empty, unique, and sorted")
        self._validate_scope(snapshot, paths)
        actual_paths = self.changed_files(worktree, base_sha=base_sha)
        if paths != actual_paths:
            raise GitAdapterError("worker changed_files does not match the actual worktree diff")
        current_head = self._git("-C", str(worktree), "rev-parse", "HEAD").stdout.strip()
        if current_head != base_sha:
            raise GitAdapterError("worktree HEAD changed before commit")
        self._git("-C", str(worktree), "add", "--", *paths)
        staged = self._git(
            "-C", str(worktree), "diff", "--cached", "--name-only", "--no-renames", "-z", base_sha, "--"
        ).stdout
        staged_paths = tuple(sorted(path for path in staged.split("\0") if path))
        if staged_paths != paths:
            raise GitAdapterError("Git staged paths differ from the verified changed paths")
        self._git("-C", str(worktree), "diff", "--cached", "--check", base_sha, "--")
        self._git("-C", str(worktree), "commit", "-m", message)
        commit_sha = self._git("-C", str(worktree), "rev-parse", "HEAD").stdout.strip()
        parent_sha = self._git("-C", str(worktree), "rev-parse", "HEAD^").stdout.strip()
        branch = self._git("-C", str(worktree), "branch", "--show-current").stdout.strip()
        if not _SHA_PATTERN.fullmatch(commit_sha) or parent_sha != base_sha or branch:
            raise GitAdapterError("new commit is not a direct child of the fixed detached head")
        status = self._git("-C", str(worktree), "status", "--porcelain=v1", "--untracked-files=all").stdout
        if status:
            raise GitAdapterError("worktree is not clean after the commit")
        return commit_sha

    def push(self, snapshot: PullRequestSnapshot, *, commit_sha: str) -> None:
        """Push one commit to the explicit PR head ref; never force or retry."""
        if not _SHA_PATTERN.fullmatch(commit_sha):
            raise GitAdapterError("push commit SHA is invalid")
        if snapshot.state != "OPEN":
            raise GitAdapterError("cannot push to a non-open pull request")
        if snapshot.head_branch == "main":
            raise GitAdapterError("reflection to the main branch is forbidden")
        ref = f"refs/heads/{snapshot.head_branch}"
        self._git("check-ref-format", ref)
        self.assert_snapshot_unchanged(snapshot, self.snapshot(snapshot.target))
        owned_worktree = next(
            (path for path, owned_snapshot in self._owned_worktrees.items() if owned_snapshot == snapshot),
            None,
        )
        if owned_worktree is None:
            raise GitAdapterError("push commit has no adapter-owned worktree")
        worktree_head = self._git("-C", str(owned_worktree), "rev-parse", "HEAD").stdout.strip()
        parents = self._git("-C", str(owned_worktree), "rev-list", "--parents", "-n", "1", commit_sha).stdout.split()
        if worktree_head != commit_sha or len(parents) != 2 or parents[1] != snapshot.head_sha:
            raise GitAdapterError("push commit is not the verified direct child of the PR snapshot")
        url = f"https://github.com/{snapshot.head_repository}.git"
        self._run(("git", "push", "--porcelain", url, f"{commit_sha}:{ref}"), cwd=self.repo_root)

    def comment(self, target: PullRequestTarget, *, body: str) -> None:
        """Post loop progress as a PR comment using an explicit target repository."""
        if not body.strip():
            raise GitAdapterError("PR comment body must not be blank")
        self._run(("gh", "pr", "comment", str(target.number), "--repo", target.repository.value, "--body", body))

    def remove_worktree(self, worktree: Path) -> None:
        """Remove only an owned, clean worktree; dirty or unowned paths are preserved."""
        resolved = worktree.resolve(strict=True)
        self._owned_snapshot(resolved)
        parent = resolved.parent
        self._git("worktree", "remove", "--", str(resolved))
        self._owned_worktrees.pop(resolved, None)
        try:
            parent.rmdir()
        except OSError:
            pass
