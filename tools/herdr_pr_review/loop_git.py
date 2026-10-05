"""Isolated, argv-only Git/GitHub operations for PR fix loops."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Protocol, cast
from urllib.parse import urlparse

from tools.herdr_pr_review.loop_models import (
    ExecutionStatus,
    LoopContext,
    LoopError,
    LoopPhase,
    VerificationCommandResult,
    VerificationResult,
    check_repository_path,
)
from tools.herdr_pr_review.loop_records import PullRequestSnapshot as PullRequestSnapshot
from tools.herdr_pr_review.models import PullRequestTarget, Repository

_SHA_PATTERN = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class GitAdapterError(LoopError):
    """GitHub または Git の操作が安全に完了しなかった。"""


class CommandRunner(Protocol):
    """差し替え可能な shell を介さないコマンド実行口。"""

    def __call__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        check: bool = True,
        shell: bool = False,
        timeout: float | None = None,
        env: Mapping[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """argv を shell=False で、必要なら期限付きで実行する。"""
        ...


def run_command(
    argv: Sequence[str],
    *,
    cwd: Path | None = None,
    check: bool = True,
    shell: bool = False,
    timeout: float | None = None,
    env: Mapping[str, str] | None = None,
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
    ):
        environment.pop(name, None)
    if env is not None:
        environment.update(env)
    # stdin is closed, but Git still asks for credentials on the controlling terminal unless told not to.
    environment["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        list(argv),
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
        shell=False,
        env=environment,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
    )


class CommentRunner(Protocol):
    """既存の PR コメント upsert helper に渡す差し替え可能 runner。"""

    def __call__(
        self,
        args: Sequence[str],
        *,
        input_text: str | None = None,
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[str]: ...


def _comment_command(
    args: Sequence[str], *, input_text: str | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args),
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
        shell=False,
        stdin=subprocess.DEVNULL if input_text is None else None,
        cwd=cwd,
    )


class GitPrAdapter:
    """Create a detached temporary worktree and safely publish its exact changed paths."""

    def __init__(
        self,
        repo_root: Path,
        *,
        runner: CommandRunner = run_command,
        temp_root: Path | None = None,
        verification_timeout_seconds: float = 3600,
        log_directory: Path | None = None,
        comment_runner: CommentRunner = _comment_command,
    ) -> None:
        self.repo_root = repo_root.resolve(strict=True)
        self.runner = runner
        self.temp_root = None if temp_root is None else temp_root.resolve(strict=True)
        self.verification_timeout_seconds = verification_timeout_seconds
        self.log_directory = None if log_directory is None else log_directory.resolve(strict=True)
        if self.log_directory is not None and not self.log_directory.is_dir():
            raise GitAdapterError("verification log destination is not a directory")
        self.comment_runner = comment_runner
        self._owned_worktrees: dict[Path, PullRequestSnapshot] = {}
        self._allocated_worktrees: dict[Path, PullRequestSnapshot] = {}

    @staticmethod
    def _normalize_github_repository(url: str) -> str | None:
        value = url.strip()
        if value.startswith("git@github.com:"):
            name = value.removeprefix("git@github.com:")
        else:
            parsed = urlparse(value)
            if parsed.hostname != "github.com" or parsed.path.count("/") != 2:
                return None
            name = parsed.path.lstrip("/")
        if name.endswith(".git"):
            name = name[:-4]
        return name if _REPOSITORY_PATTERN.fullmatch(name) else None

    def _validate_url_rewrites(
        self, config_root: Path, target: PullRequestTarget, *, head_repository: str | None = None
    ) -> None:
        rewrites = self._run(
            (
                "git",
                "-C",
                str(config_root),
                "config",
                "--includes",
                "--null",
                "--get-regexp",
                r"^url\..*\.(insteadof|pushinsteadof)$",
            ),
            check=False,
        )
        if rewrites.returncode not in {0, 1}:
            raise GitAdapterError("Git URL rewrite configuration could not be verified")
        rules: list[tuple[str, str, str]] = []
        for record in rewrites.stdout.split("\0"):
            if not record:
                continue
            key, separator, prefix = record.partition("\n")
            if not separator:
                raise GitAdapterError("Git URL rewrite configuration could not be parsed")
            replacement, _, kind = key.removeprefix("url.").rpartition(".")
            if not replacement or kind not in {"insteadof", "pushinsteadof"}:
                raise GitAdapterError("Git URL rewrite configuration could not be parsed")
            rules.append((replacement, prefix, kind))
        destinations = [(f"https://github.com/{target.repository.value}.git", False)]
        if head_repository is not None:
            destinations.append((f"https://github.com/{head_repository}.git", True))
        for destination, is_push_destination in destinations:
            kinds = {"insteadof", "pushinsteadof"} if is_push_destination else {"insteadof"}
            if any(kind in kinds and destination.startswith(prefix) for _replacement, prefix, kind in rules):
                raise GitAdapterError("Git URL rewrite could redirect a fetch or push destination")

    def _validate_repository(self, target: PullRequestTarget, *, head_repository: str | None = None) -> None:
        top = self._run(("git", "-C", str(self.repo_root), "rev-parse", "--show-toplevel"))
        origin = self._run(("git", "-C", str(self.repo_root), "remote", "get-url", "origin"))
        self._validate_url_rewrites(self.repo_root, target, head_repository=head_repository)
        actual_root = Path(top.stdout.strip()).resolve()
        actual_repository = self._normalize_github_repository(origin.stdout)
        if actual_root != self.repo_root or actual_repository != target.repository.value:
            raise GitAdapterError(f"repository root/origin does not match target {target.repository.value}")

    def _validate_worktree(self, worktree: Path, snapshot: PullRequestSnapshot) -> Path:
        self._validate_repository(snapshot.target, head_repository=snapshot.head_repository)
        resolved = worktree.resolve(strict=True)
        owned = self._owned_worktrees.get(resolved)
        if owned != snapshot:
            raise GitAdapterError("worktree is not owned for this PR snapshot")
        top = self._git("-C", str(resolved), "rev-parse", "--show-toplevel").stdout.strip()
        common = self._git(
            "-C", str(resolved), "rev-parse", "--path-format=absolute", "--git-common-dir"
        ).stdout.strip()
        expected_common = self._git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
        if Path(top).resolve() != resolved or Path(common).resolve() != Path(expected_common).resolve():
            raise GitAdapterError("worktree root/common directory does not match the owned repository")
        return resolved

    def _run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        check: bool = True,
        timeout: float | None = None,
        env: Mapping[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        try:
            options: dict[str, Any] = {"cwd": cwd, "check": check, "shell": False}
            if timeout is not None:
                options["timeout"] = timeout
            if env is not None:
                options["env"] = env
            result = self.runner(argv, **options)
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
        self._validate_repository(target)
        result = self._run(
            (
                "gh",
                "pr",
                "view",
                str(target.number),
                "--repo",
                target.repository.value,
                "--json",
                "number,state,headRefName,headRefOid,headRepository,baseRefName",
            ),
            cwd=self.repo_root,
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
                base_branch=payload["baseRefName"],
            )
            if snapshot.base_branch is None:
                raise ValueError("base branch identity is missing")
        except (KeyError, TypeError, ValueError) as error:
            raise GitAdapterError("gh returned a missing or malformed pull request snapshot") from error
        return snapshot

    def finalization_commands(self, snapshot: PullRequestSnapshot) -> tuple[tuple[str, ...], ...]:
        """Select the required entrypoint from the entire pinned PR, not this round's diff.

        Python/type/comment-only changes conservatively use quick: paths alone cannot
        prove static-only Python edits. Rename source paths also count toward full.
        Pagination/count/identity failures never turn into an empty/static diff.
        """
        self._validate_repository(snapshot.target)
        self.assert_snapshot_unchanged(snapshot, self.snapshot(snapshot.target))
        if snapshot.target.repository is Repository.PARENT:
            return (("./scripts/ci/verify-devenv.sh",),)
        view = self._run(
            (
                "gh",
                "pr",
                "view",
                str(snapshot.target.number),
                "--repo",
                snapshot.target.repository.value,
                "--json",
                "number,headRefOid,changedFiles",
            ),
            cwd=self.repo_root,
        )
        files = self._run(
            (
                "gh",
                "api",
                f"repos/{snapshot.target.repository.value}/pulls/{snapshot.target.number}/files?per_page=100",
                "--hostname",
                "github.com",
                "--paginate",
                "--slurp",
            ),
            cwd=self.repo_root,
        )
        try:
            metadata = cast(dict[str, object], json.loads(view.stdout))
            if (
                metadata["number"] != snapshot.target.number
                or metadata["headRefOid"] != snapshot.head_sha
                or type(metadata["changedFiles"]) is not int
            ):
                raise ValueError("PR diff identity/count mismatch")
            pages: object = json.loads(files.stdout)
            if not isinstance(pages, list) or not pages:
                raise ValueError("missing diff pages")
            paths: list[str] = []
            filenames: set[str] = set()
            for page in cast(list[object], pages):
                if not isinstance(page, list):
                    raise ValueError("invalid diff page")
                for raw in cast(list[object], page):
                    if not isinstance(raw, dict):
                        raise ValueError("invalid changed file")
                    item = cast(dict[str, object], raw)
                    filename = item["filename"]
                    if not isinstance(filename, str) or filename in filenames:
                        raise ValueError("missing/duplicate diff path")
                    check_repository_path(filename)
                    filenames.add(filename)
                    paths.append(filename)
                    old = item.get("previous_filename")
                    if old is not None:
                        if not isinstance(old, str):
                            raise ValueError("invalid rename path")
                        paths.append(check_repository_path(old))
            if len(filenames) != metadata["changedFiles"]:
                raise ValueError("incomplete whole-PR diff")
        except (KeyError, TypeError, ValueError) as error:
            raise GitAdapterError("whole-PR diff is missing or invalid") from error
        self.assert_snapshot_unchanged(snapshot, self.snapshot(snapshot.target))
        full_names = {
            "pyproject.toml",
            "uv.lock",
            "package.json",
            "package-lock.json",
            "scripts/ci/verify.sh",
            ".nvmrc",
            ".prettierignore",
            "eslint.config.mjs",
            "prettier.config.mjs",
            "stylelint.config.mjs",
            "tsconfig.json",
        }
        if not paths or any(
            path in full_names or path.startswith(("MANIFEST", "src/maatlog/themes/", "tests/acceptance/"))
            for path in paths
        ):
            profile = "full"
        elif all(
            Path(path).suffix in {".md", ".rst"}
            or (path.startswith("docs/") and Path(path).suffix == ".txt")
            or path in {"LICENSE", "LICENSE.txt", "README"}
            for path in paths
        ):
            profile = "static"
        else:
            profile = "quick"
        return (("./scripts/ci/verify.sh", profile),)

    def assert_verification_head(self, worktree: Path, snapshot: PullRequestSnapshot) -> None:
        """Bind final verification to the exact detached reviewed commit, even for identical trees."""
        resolved = self._validate_worktree(worktree, snapshot)
        actual = self._git("-C", str(resolved), "rev-parse", "HEAD").stdout.strip()
        branch = self._git("-C", str(resolved), "branch", "--show-current").stdout.strip()
        if actual != snapshot.head_sha or branch:
            raise GitAdapterError("verification worktree HEAD is not the exact detached reviewed HEAD")

    def prepare_snapshot_head(self, snapshot: PullRequestSnapshot, *, expected_sha: str) -> None:
        """Fetch one validated PR head into the local object database without creating shared refs."""
        if snapshot.head_sha != expected_sha:
            raise GitAdapterError("live pull request head does not match the pinned request SHA")
        if snapshot.state != "OPEN":
            raise GitAdapterError("cannot prepare a review workspace for a non-open pull request")
        self._validate_repository(snapshot.target, head_repository=snapshot.head_repository)
        ref = f"refs/heads/{snapshot.head_branch}"
        self._git("check-ref-format", ref)
        url = f"https://github.com/{snapshot.head_repository}.git"
        try:
            with tempfile.TemporaryDirectory(prefix="maatlog-review-head-", dir=self.temp_root) as cache_value:
                cache = Path(cache_value)
                self._run(("git", "init", "--bare", "--quiet", str(cache)), cwd=self.repo_root)
                self._validate_url_rewrites(cache, snapshot.target, head_repository=snapshot.head_repository)
                cache_ref = f"refs/maatlog/pr-review/{uuid.uuid4().hex}"
                self._run(
                    (
                        "git",
                        "-C",
                        str(cache),
                        "fetch",
                        "--no-tags",
                        "--no-write-fetch-head",
                        url,
                        f"+{ref}:{cache_ref}",
                    ),
                    cwd=self.repo_root,
                )
                fetched = self._run(("git", "-C", str(cache), "rev-parse", cache_ref), cwd=self.repo_root)
                if fetched.stdout.strip() != expected_sha:
                    raise GitAdapterError("fetched PR head does not match the pinned snapshot SHA")
                self._run(
                    (
                        "git",
                        "-C",
                        str(self.repo_root),
                        "fetch",
                        "--no-tags",
                        "--no-write-fetch-head",
                        str(cache),
                        cache_ref,
                    ),
                    cwd=self.repo_root,
                )
                self._git("cat-file", "-e", f"{expected_sha}^{{commit}}")
        except GitAdapterError:
            raise
        except Exception as error:
            raise GitAdapterError("pinned PR head could not be fetched into the local object database") from error

    @staticmethod
    def assert_snapshot_unchanged(expected: PullRequestSnapshot, actual: PullRequestSnapshot) -> None:
        """Reject closed, retargeted, or externally advanced PR heads."""
        if actual.target != expected.target:
            raise GitAdapterError("pull request target changed")
        if actual.state != "OPEN":
            raise GitAdapterError(f"pull request is no longer open: {actual.state.lower()}")
        if expected.base_branch is None or actual.base_branch != expected.base_branch:
            raise GitAdapterError("pull request base branch is missing or changed")
        if (
            actual.head_repository != expected.head_repository
            or actual.head_branch != expected.head_branch
            or actual.head_sha != expected.head_sha
        ):
            raise GitAdapterError("pull request head changed outside this loop")

    def _ensure_head_object(self, snapshot: PullRequestSnapshot) -> None:
        exists = self._git("cat-file", "-e", f"{snapshot.head_sha}^{{commit}}", check=False)
        if exists.returncode == 0:
            return
        # Same isolated cache/temporary-ref fetch as review preparation; never reads or writes the user's FETCH_HEAD.
        self.prepare_snapshot_head(snapshot, expected_sha=snapshot.head_sha)

    def create_worktree(
        self,
        snapshot: PullRequestSnapshot,
        *,
        on_allocated: Callable[[Path], None] | None = None,
    ) -> Path:
        """Allocate and record an isolated worktree before fetch/add can partially fail."""
        self._validate_repository(snapshot.target, head_repository=snapshot.head_repository)
        if snapshot.state != "OPEN":
            raise GitAdapterError("cannot create a worktree for a non-open pull request")
        if snapshot.head_branch == "main":
            raise GitAdapterError("reflection to the main branch is forbidden")
        if self.temp_root is not None and not self.temp_root.is_dir():
            raise GitAdapterError("temporary worktree parent is unavailable")
        self._ensure_head_object(snapshot)
        try:
            parent = Path(tempfile.mkdtemp(prefix="maatlog-pr-loop-", dir=self.temp_root))
        except OSError as error:
            raise GitAdapterError("temporary worktree directory could not be created") from error
        worktree = parent / "worktree"
        allocated = worktree.absolute()
        self._allocated_worktrees[allocated] = snapshot
        if on_allocated is not None:
            on_allocated(allocated)
        # Register ownership before the risky Git call so failures remain recoverable.
        self._owned_worktrees[allocated] = snapshot
        try:
            self._git("worktree", "add", "--detach", "--", str(worktree), snapshot.head_sha)
            resolved = worktree.resolve(strict=True)
            self._validate_worktree(resolved, snapshot)
            actual_head = self._git("-C", str(resolved), "rev-parse", "HEAD").stdout.strip()
            branch = self._git("-C", str(resolved), "branch", "--show-current").stdout.strip()
            if actual_head != snapshot.head_sha or branch:
                raise GitAdapterError("created worktree is not detached at the requested head")
        except Exception:
            # Retain allocation and any partial registration for explicit recovery.
            raise
        self._owned_worktrees[resolved] = snapshot
        self._allocated_worktrees.pop(allocated, None)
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
        try:
            check_repository_path(path)
        except ValueError as error:
            raise GitAdapterError(f"changed path is unsafe: {path!r}") from error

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
        self._assert_initialized_gitlinks_pinned(worktree, base_sha)
        tracked = self._git(
            "-C",
            str(worktree),
            "diff",
            "--name-only",
            "--no-renames",
            "--ignore-submodules=none",
            "-z",
            base_sha,
            "--",
        ).stdout
        untracked = self._git("-C", str(worktree), "ls-files", "--others", "--exclude-standard", "-z").stdout
        paths = tuple(sorted(set(path for path in (*tracked.split("\0"), *untracked.split("\0")) if path)))
        self._validate_scope(snapshot, paths)
        for relative in paths:
            path = worktree / relative
            if path.is_symlink():
                raise GitAdapterError("symlink changes are forbidden")
        return paths

    def _gitlink_entries(self, worktree: Path, base_sha: str) -> tuple[tuple[str, str], ...]:
        listing = self._run(("git", "-C", str(worktree), "ls-tree", "-r", "-z", "--full-tree", base_sha)).stdout
        entries: list[tuple[str, str]] = []
        for entry in listing.split("\0"):
            if not entry:
                continue
            metadata, separator, path = entry.partition("\t")
            fields = metadata.split()
            if not separator or len(fields) != 3:
                raise GitAdapterError("pinned source tree listing could not be parsed")
            if fields[0] == "160000" and fields[1] == "commit":
                entries.append((path, fields[2]))
        return tuple(entries)

    def _assert_initialized_gitlinks_pinned(self, worktree: Path, base_sha: str) -> None:
        gitlinks = self._gitlink_entries(worktree, base_sha)
        if not gitlinks:
            return
        worktree_gitdir = Path(
            self._git("-C", str(worktree), "rev-parse", "--path-format=absolute", "--git-dir").stdout.strip()
        ).resolve()
        modules_dir = worktree_gitdir / "modules"
        for relative, pinned_sha in gitlinks:
            module_path = worktree.joinpath(*PurePosixPath(relative).parts)
            cursor = worktree
            for part in PurePosixPath(relative).parts:
                cursor = cursor / part
                if cursor.is_symlink():
                    raise GitAdapterError("initialized gitlink path is a symlink")
            if not module_path.is_dir():
                continue
            git_marker = module_path / ".git"
            if not git_marker.exists() and not git_marker.is_symlink():
                continue
            if git_marker.is_symlink():
                raise GitAdapterError(f"initialized gitlink metadata is unsafe: {relative}")
            top = self._git("-C", str(module_path), "rev-parse", "--show-toplevel", check=False)
            gitdir = self._git("-C", str(module_path), "rev-parse", "--path-format=absolute", "--git-dir", check=False)
            if top.returncode != 0 or gitdir.returncode != 0:
                raise GitAdapterError("initialized gitlink HEAD could not be verified")
            actual_root = Path(top.stdout.strip()).resolve()
            actual_gitdir = Path(gitdir.stdout.strip()).resolve()
            if actual_root != module_path.resolve() or not actual_gitdir.is_relative_to(modules_dir.resolve()):
                raise GitAdapterError(f"initialized gitlink is outside the owned worktree: {relative}")
            head = self._git("-C", str(module_path), "rev-parse", "--verify", "HEAD", check=False)
            if head.returncode != 0 or head.stdout.strip() != pinned_sha:
                raise GitAdapterError(f"initialized gitlink HEAD differs from pinned entry: {relative}")

    def _source_tree_sha(self, worktree: Path, base_sha: str) -> str:
        """Build a Git tree from pinned sources, treating gitlinks as opaque entries."""
        self._assert_initialized_gitlinks_pinned(worktree, base_sha)
        gitlinks = [path for path, _sha in self._gitlink_entries(worktree, base_sha)]
        pathspecs = (".", *(f":(top,exclude,literal){path}" for path in gitlinks))
        object_directory = Path(
            self._run(
                (
                    "git",
                    "-C",
                    str(worktree),
                    "rev-parse",
                    "--path-format=absolute",
                    "--git-path",
                    "objects",
                )
            ).stdout.strip()
        ).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="maatlog-source-index-") as temporary:
            temporary_objects = Path(temporary) / "objects"
            temporary_objects.mkdir()
            environment = {
                "GIT_INDEX_FILE": str(Path(temporary) / "index"),
                "GIT_OBJECT_DIRECTORY": str(temporary_objects),
                "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(object_directory),
            }
            self._run(
                ("git", "-C", str(worktree), "read-tree", f"{base_sha}^{{tree}}"),
                env=environment,
            )
            self._run(
                (
                    "git",
                    "-C",
                    str(worktree),
                    "-c",
                    "core.filemode=true",
                    "add",
                    "--all",
                    "--",
                    *pathspecs,
                ),
                env=environment,
            )
            tree = self._run(("git", "-C", str(worktree), "write-tree"), env=environment).stdout.strip()
        if not _SHA_PATTERN.fullmatch(tree):
            raise GitAdapterError("canonical source tree identity is invalid")
        return tree

    def _raw_source_sha(self, worktree: Path, base_sha: str) -> str:
        """Hash raw source bytes and modes without descending into gitlinks."""
        gitlinks = {path for path, _sha in self._gitlink_entries(worktree, base_sha)}
        listing = self._git(
            "-C",
            str(worktree),
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
        ).stdout
        paths = sorted({path for path in listing.split("\0") if path})
        digest = hashlib.sha256()
        for relative in paths:
            if relative in gitlinks or any(relative.startswith(f"{path}/") for path in gitlinks):
                continue
            source = worktree.joinpath(*PurePosixPath(relative).parts)
            cursor = worktree
            for part in PurePosixPath(relative).parts[:-1]:
                cursor = cursor / part
                if cursor.is_symlink():
                    raise GitAdapterError("source path traverses a symlink directory")
            try:
                metadata = source.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(metadata.st_mode):
                mode = b"120000"
                content = os.fsencode(os.readlink(source))
            elif stat.S_ISREG(metadata.st_mode):
                mode = b"100755" if metadata.st_mode & 0o111 else b"100644"
                try:
                    content = source.read_bytes()
                except OSError as error:
                    raise GitAdapterError("raw source bytes could not be read") from error
            elif stat.S_ISDIR(metadata.st_mode):
                continue
            else:
                raise GitAdapterError("source path is not a regular file or symlink")
            for field in (os.fsencode(relative), mode, content):
                digest.update(len(field).to_bytes(8, "big"))
                digest.update(field)
        return digest.hexdigest()

    def fingerprint(self, worktree: Path, *, base_sha: str) -> str:
        """Bind canonical Git tree identity to raw non-gitlink source bytes and modes."""
        snapshot = self._owned_snapshot(worktree)
        if base_sha != snapshot.head_sha:
            raise GitAdapterError("requested fingerprint base differs from the owned worktree head")
        resolved = self._validate_worktree(worktree, snapshot)
        raw_before = self._raw_source_sha(resolved, base_sha)
        tree_sha = self._source_tree_sha(resolved, base_sha)
        raw_after = self._raw_source_sha(resolved, base_sha)
        if raw_before != raw_after:
            raise GitAdapterError("raw source bytes changed while computing canonical fingerprint")
        canonical_sha = hashlib.sha256(tree_sha.encode("ascii")).hexdigest()
        return hashlib.sha256(f"{canonical_sha}:{raw_after}".encode("ascii")).hexdigest()

    @staticmethod
    def _text(value: str | bytes | None) -> str:
        if value is None:
            return ""
        return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value

    def _persist_log(self, context: LoopContext, index: int, suffix: str, text: str) -> Path | None:
        if self.log_directory is None:
            return None
        name = f"{context.run_id}-round-{context.round_number}-command-{index}-{uuid.uuid4().hex}.{suffix}.log"
        destination = self.log_directory / name
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=self.log_directory)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
            directory_fd = os.open(self.log_directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise
        return destination

    def verify(
        self,
        worktree: Path,
        *,
        context: LoopContext,
        commands: tuple[tuple[str, ...], ...],
    ) -> VerificationResult:
        """Run argv commands with a deadline and retain each command's output and exit status."""
        snapshot = self._owned_snapshot(worktree)
        resolved = self._validate_worktree(worktree, snapshot)
        if context.phase is not LoopPhase.VERIFY:
            raise GitAdapterError("verification context phase must be verify")
        encoded_commands = tuple(json.dumps(command, ensure_ascii=False) for command in commands)
        tree_fingerprint = self.fingerprint(resolved, base_sha=snapshot.head_sha)
        if not commands:
            return VerificationResult(
                context=context,
                status=ExecutionStatus.FAILED,
                checked_head_sha=context.head_sha,
                commands=encoded_commands,
                detail="no verification commands were supplied",
                tree_fingerprint=tree_fingerprint,
            )
        results: list[VerificationCommandResult] = []
        failed = False
        for index, command in enumerate(commands, start=1):
            if not command or any(not argument for argument in command):
                raise GitAdapterError("verification command argv is empty or malformed")
            try:
                result = self._run(command, cwd=resolved, check=False, timeout=self.verification_timeout_seconds)
                returncode: int | None = result.returncode
                stdout = self._text(result.stdout)
                stderr = self._text(result.stderr)
            except subprocess.TimeoutExpired as error:
                returncode = None
                stdout = self._text(cast(str | bytes | None, error.stdout))
                stderr = self._text(cast(str | bytes | None, error.stderr))
                stderr += f"\ncommand exceeded {self.verification_timeout_seconds} seconds"
            stdout_log = self._persist_log(context, index, "stdout", stdout)
            stderr_log = self._persist_log(context, index, "stderr", stderr)
            results.append(
                VerificationCommandResult(
                    argv=command,
                    returncode=returncode,
                    stdout=stdout,
                    stderr=stderr,
                    stdout_log=stdout_log,
                    stderr_log=stderr_log,
                )
            )
            if returncode != 0:
                failed = True
                break
        return VerificationResult(
            context=context,
            status=ExecutionStatus.FAILED if failed else ExecutionStatus.COMPLETED,
            checked_head_sha=context.head_sha,
            commands=encoded_commands,
            detail="related verification failed" if failed else "all related verification commands passed",
            command_results=tuple(results),
            tree_fingerprint=tree_fingerprint,
        )

    def commit(
        self,
        worktree: Path,
        *,
        base_sha: str,
        changed_files: tuple[str, ...],
        message: str,
        verified_fingerprint: str,
    ) -> str:
        """Stage only adopted paths and prove index/commit trees equal verified source."""
        snapshot = self._owned_snapshot(worktree)
        self._validate_repository(snapshot.target)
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
        current_fingerprint = self.fingerprint(worktree, base_sha=base_sha)
        if current_fingerprint != verified_fingerprint:
            raise GitAdapterError("source tree changed immediately before staging")
        current_head = self._git("-C", str(worktree), "rev-parse", "HEAD").stdout.strip()
        if current_head != base_sha:
            raise GitAdapterError("worktree HEAD changed before commit")
        pre_staged = self._git(
            "-C", str(worktree), "diff", "--cached", "--name-only", "--no-renames", "-z", base_sha, "--"
        ).stdout
        pre_staged_paths = tuple(sorted(path for path in pre_staged.split("\0") if path))
        if any(path not in paths for path in pre_staged_paths):
            raise GitAdapterError("index contains staged paths outside the adopted changes")
        self._git("-C", str(worktree), "-c", "core.filemode=true", "add", "--", *paths)
        staged = self._git(
            "-C", str(worktree), "diff", "--cached", "--name-only", "--no-renames", "-z", base_sha, "--"
        ).stdout
        staged_paths = tuple(sorted(path for path in staged.split("\0") if path))
        if staged_paths != paths:
            raise GitAdapterError("Git staged paths differ from the verified changed paths")
        staged_fingerprint = self.fingerprint(worktree, base_sha=base_sha)
        if staged_fingerprint != verified_fingerprint:
            raise GitAdapterError("canonical or raw source files changed while staging adopted paths")
        source_tree = self._source_tree_sha(worktree, base_sha)
        self._git("-C", str(worktree), "diff", "--cached", "--check", base_sha, "--")
        expected_tree = self._git("-C", str(worktree), "write-tree").stdout.strip()
        if expected_tree != source_tree:
            raise GitAdapterError("staged tree does not match the verified source tree")
        self._git("-C", str(worktree), "commit", "-m", message)
        commit_sha = self._git("-C", str(worktree), "rev-parse", "HEAD").stdout.strip()
        committed_tree = self._git("-C", str(worktree), "rev-parse", f"{commit_sha}^{{tree}}").stdout.strip()
        parent_sha = self._git("-C", str(worktree), "rev-parse", "HEAD^").stdout.strip()
        branch = self._git("-C", str(worktree), "branch", "--show-current").stdout.strip()
        if (
            not _SHA_PATTERN.fullmatch(commit_sha)
            or parent_sha != base_sha
            or branch
            or committed_tree != expected_tree
        ):
            raise GitAdapterError("new commit is not the verified direct child tree of the fixed head")
        committed_source_tree = self._source_tree_sha(worktree, base_sha)
        if committed_source_tree != committed_tree:
            raise GitAdapterError("commit hook changed the verified canonical source tree")
        if self.fingerprint(worktree, base_sha=base_sha) != verified_fingerprint:
            raise GitAdapterError("commit hook changed verified raw source bytes or modes")
        status = self._git("-C", str(worktree), "status", "--porcelain=v1", "--untracked-files=all").stdout
        if status:
            raise GitAdapterError("worktree is not clean after the commit")
        return commit_sha

    def push(self, snapshot: PullRequestSnapshot, *, commit_sha: str) -> None:
        """Push one exact child commit only if the confirmed remote branch still equals the source."""
        self._validate_repository(snapshot.target, head_repository=snapshot.head_repository)
        if not _SHA_PATTERN.fullmatch(commit_sha):
            raise GitAdapterError("push commit SHA is invalid")
        if snapshot.state != "OPEN":
            raise GitAdapterError("cannot push to a non-open pull request")
        if snapshot.head_branch == "main":
            raise GitAdapterError("reflection to the main branch is forbidden")
        ref = f"refs/heads/{snapshot.head_branch}"
        self._git("check-ref-format", ref)
        self.assert_snapshot_unchanged(snapshot, self.snapshot(snapshot.target))
        url = f"https://github.com/{snapshot.head_repository}.git"
        owned_worktree = next(
            (path for path, owned_snapshot in self._owned_worktrees.items() if owned_snapshot == snapshot),
            None,
        )
        if owned_worktree is None:
            raise GitAdapterError("push commit has no adapter-owned worktree")
        self._validate_worktree(owned_worktree, snapshot)
        worktree_head = self._git("-C", str(owned_worktree), "rev-parse", "HEAD").stdout.strip()
        parents = self._git("-C", str(owned_worktree), "rev-list", "--parents", "-n", "1", commit_sha).stdout.split()
        if worktree_head != commit_sha or len(parents) != 2 or parents[1] != snapshot.head_sha:
            raise GitAdapterError("push commit is not the verified direct child of the PR snapshot")
        remote = self._run(("git", "ls-remote", "--heads", url, ref), cwd=self.repo_root)
        rows = [line.split() for line in remote.stdout.splitlines() if line.strip()]
        if len(rows) != 1 or len(rows[0]) != 2 or rows[0][1] != ref or rows[0][0] != snapshot.head_sha:
            raise GitAdapterError("remote branch is missing or no longer equals the expected PR source SHA")
        self._run(("git", "push", "--porcelain", url, f"{commit_sha}:{ref}"), cwd=self.repo_root)

    def comment(self, target: PullRequestTarget, *, body: str) -> None:
        """Upsert the controller's stable PR status comment instead of posting duplicates."""
        if not body.strip():
            raise GitAdapterError("PR comment body must not be blank")
        script = (
            Path(__file__).resolve().parents[2] / ".agents/skills/review-fix-planning/scripts/upsert_pr_comment.py"
        )
        spec = importlib.util.spec_from_file_location("maatlog_pr_comment_upsert", script)
        if spec is None or spec.loader is None:
            raise GitAdapterError("existing PR comment upsert helper could not be loaded")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        upsert = getattr(module, "upsert", None)
        if not callable(upsert):
            raise GitAdapterError("existing PR comment upsert helper has no callable upsert API")

        def scoped_comment_runner(
            args: Sequence[str], *, input_text: str | None = None
        ) -> subprocess.CompletedProcess[str]:
            return self.comment_runner(args, input_text=input_text, cwd=self.repo_root)

        try:
            # Reconcile a lost response by the existing owned marker before replay.
            # Identical content already observed remotely needs no PATCH at all.
            helper = cast(Any, module)
            helper.resolve_pr(target.number, target.repository.value, scoped_comment_runner)
            comments = helper.list_comments(target.repository.value, target.number, scoped_comment_runner)
            existing = helper.find_own_comment_id(comments, "maatlog-pr-review-loop")
            expected_body = helper.compose_body("maatlog-pr-review-loop", body)
            if existing is not None and any(
                comment["id"] == existing and comment["body"] == expected_body for comment in comments
            ):
                return
            cast(Any, upsert)(
                target.number,
                target.repository.value,
                "maatlog-pr-review-loop",
                body,
                runner=scoped_comment_runner,
            )
        except Exception as error:
            raise GitAdapterError("PR status comment upsert failed") from error

    def remove_worktree(self, worktree: Path) -> None:
        """Remove only an adapter-owned worktree; unowned paths are still rejected.

        Forced removal is safe here because ownership was proven above and the
        worktree lives in this adapter's own temporary directory. Git refuses to
        remove a worktree once its submodule is initialized, so --force is
        required for the cleanup path to converge.
        """
        snapshot = self._owned_snapshot(worktree)
        self._validate_worktree(worktree, snapshot)
        resolved = worktree.resolve(strict=True)
        parent = resolved.parent
        self._git("worktree", "remove", "--force", "--", str(resolved))
        self._owned_worktrees.pop(resolved, None)
        try:
            parent.rmdir()
        except OSError:
            pass
