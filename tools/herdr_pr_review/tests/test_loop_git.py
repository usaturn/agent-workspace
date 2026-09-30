from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from tools.herdr_pr_review.loop_git import GitAdapterError, GitPrAdapter, PullRequestSnapshot
from tools.herdr_pr_review.models import PullRequestTarget, Repository


def _git(root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        shell=False,
    )
    return completed.stdout.strip()


def _repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "--quiet", "-b", "main"], check=True)
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    (root / "tracked.txt").write_text("committed\n", encoding="utf-8")
    _git(root, "add", "tracked.txt")
    _git(root, "commit", "--quiet", "-m", "initial")
    return root, _git(root, "rev-parse", "HEAD")


class FakeRunner:
    def __init__(self, head_sha: str, *, fail_push: bool = False, fail_comment: bool = False) -> None:
        self.head_sha = head_sha
        self.fail_push = fail_push
        self.fail_comment = fail_comment
        self.calls: list[tuple[str, ...]] = []
        self.shell_values: list[bool] = []

    def __call__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        check: bool = True,
        shell: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        command = tuple(argv)
        self.calls.append(command)
        self.shell_values.append(shell)
        assert shell is False
        if command[0] == "gh" and command[1:3] == ("pr", "view"):
            payload = {
                "number": 482,
                "state": "OPEN",
                "headRefOid": self.head_sha,
                "headRefName": "feature/issue-482",
                "headRepository": {"nameWithOwner": "contributor/maatlog-poc"},
            }
            return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")
        if command[0] == "gh" and command[1:3] == ("pr", "comment"):
            if self.fail_comment:
                raise subprocess.CalledProcessError(1, command, stderr="comment rejected")
            return subprocess.CompletedProcess(command, 0, "comment created", "")
        if command[0] == "git" and "push" in command:
            if self.fail_push:
                raise subprocess.CalledProcessError(1, command, stderr="push rejected")
            return subprocess.CompletedProcess(command, 0, "pushed", "")
        return subprocess.run(
            command,
            cwd=cwd,
            check=check,
            capture_output=True,
            text=True,
            shell=False,
        )


def _snapshot(head: str) -> PullRequestSnapshot:
    return PullRequestSnapshot(
        target=PullRequestTarget(repository=Repository.PARENT, number=482),
        head_repository="contributor/maatlog-poc",
        head_branch="feature/issue-482",
        head_sha=head,
        state="OPEN",
    )


def _committed_worktree(adapter: GitPrAdapter, snapshot: PullRequestSnapshot) -> tuple[Path, str]:
    worktree = adapter.create_worktree(snapshot)
    (worktree / "fix.txt").write_text("fixed\n", encoding="utf-8")
    changed = adapter.changed_files(worktree, base_sha=snapshot.head_sha)
    commit = adapter.commit(
        worktree,
        base_sha=snapshot.head_sha,
        changed_files=changed,
        message="fix: address PR review findings",
    )
    return worktree, commit


def test_snapshot_uses_explicit_repository_and_captures_head_repository(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)

    snapshot = adapter.snapshot(PullRequestTarget(repository=Repository.PARENT, number=482))

    assert snapshot.head_repository == "contributor/maatlog-poc"
    assert snapshot.head_branch == "feature/issue-482"
    assert snapshot.head_sha == head
    assert snapshot.state == "OPEN"
    call = runner.calls[0]
    assert call[:4] == ("gh", "pr", "view", "482")
    assert call[call.index("--repo") + 1] == "usaturn/maatlog-poc"


def test_fixed_head_worktree_keeps_dirty_user_worktree_untouched_and_stages_only_changes(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    (root / "tracked.txt").write_text("user dirty\n", encoding="utf-8")
    (root / "untracked-user.txt").write_text("keep me\n", encoding="utf-8")
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)

    worktree = adapter.create_worktree(snapshot)
    (worktree / "src").mkdir()
    (worktree / "src" / "fix.py").write_text("fixed = True\n", encoding="utf-8")
    changed = adapter.changed_files(worktree, base_sha=head)
    commit = adapter.commit(
        worktree,
        base_sha=head,
        changed_files=changed,
        message="fix: address PR review findings",
    )

    assert changed == ("src/fix.py",)
    assert _git(worktree, "rev-parse", "HEAD") == commit
    assert _git(worktree, "rev-parse", "HEAD^") == head
    assert _git(root, "rev-parse", "HEAD") == head
    assert (root / "tracked.txt").read_text(encoding="utf-8") == "user dirty\n"
    assert (root / "untracked-user.txt").read_text(encoding="utf-8") == "keep me\n"
    assert _git(worktree, "branch", "--show-current") == ""


def test_parent_public_gitlink_changes_are_rejected(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    snapshot = _snapshot(head)
    worktree = adapter.create_worktree(snapshot)
    (worktree / "public").mkdir()
    (worktree / "public" / "change.txt").write_text("do not stage", encoding="utf-8")

    with pytest.raises(GitAdapterError, match="public"):
        adapter.changed_files(worktree, base_sha=head)


def test_push_is_non_force_and_targets_the_explicit_pr_head_branch(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)
    _worktree, commit_sha = _committed_worktree(adapter, snapshot)

    adapter.push(snapshot, commit_sha=commit_sha)

    push = next(call for call in runner.calls if call[0] == "git" and "push" in call)
    assert "--force" not in push and "-f" not in push
    assert push[-2:] == (
        "https://github.com/contributor/maatlog-poc.git",
        f"{commit_sha}:refs/heads/feature/issue-482",
    )
    assert runner.shell_values and not any(runner.shell_values)


def test_push_and_comment_failures_are_reported_without_retry(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head, fail_push=True, fail_comment=True)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    snapshot = _snapshot(head)
    _worktree, commit_sha = _committed_worktree(adapter, snapshot)

    with pytest.raises(GitAdapterError, match="push"):
        adapter.push(snapshot, commit_sha=commit_sha)
    with pytest.raises(GitAdapterError, match="comment"):
        adapter.comment(target, body="loop progress")

    assert sum("push" in call for call in runner.calls) == 1
    assert sum(call[:2] == ("gh", "pr") and "comment" in call for call in runner.calls) == 1


def test_adapter_rejects_a_commit_that_is_not_the_owned_direct_child(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)
    adapter.create_worktree(snapshot)

    with pytest.raises(GitAdapterError, match="verified direct child"):
        adapter.push(snapshot, commit_sha=head)

    assert not any("push" in call for call in runner.calls)


def test_commit_rejects_external_head_advance_after_worktree_creation(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)
    worktree = adapter.create_worktree(snapshot)
    (worktree / "fix.txt").write_text("fixed\n", encoding="utf-8")
    changed = adapter.changed_files(worktree, base_sha=head)
    runner.head_sha = "f" * 40

    with pytest.raises(GitAdapterError, match="head changed"):
        adapter.commit(
            worktree,
            base_sha=head,
            changed_files=changed,
            message="fix: address PR review findings",
        )

    assert _git(worktree, "rev-parse", "HEAD") == head


def test_worktree_cleanup_removes_only_adapter_owned_worktree(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))

    adapter.remove_worktree(worktree)

    assert not worktree.exists()
    assert _git(root, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_adapter_refuses_to_reflect_changes_to_the_main_branch(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    snapshot = PullRequestSnapshot(
        target=PullRequestTarget(repository=Repository.PARENT, number=482),
        head_repository="contributor/maatlog-poc",
        head_branch="main",
        head_sha=head,
        state="OPEN",
    )

    with pytest.raises(GitAdapterError, match="main branch"):
        adapter.create_worktree(snapshot)
    with pytest.raises(GitAdapterError, match="main branch"):
        adapter.push(snapshot, commit_sha=head)
