"""Safety-guard tests for worktree git retries."""

import subprocess
from pathlib import Path

from tools.agent_runner import worktree_git


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def test_remove_retry_keeps_a_worktree_recreated_at_the_same_path(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.invalid")
    (repo / "tracked.txt").write_text("committed\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "initial")

    target = tmp_path / "target"
    _git(repo, "worktree", "add", "--detach", str(target), "HEAD")

    calls = 0

    def run(timeout: float | None) -> subprocess.CompletedProcess[bytes]:
        nonlocal calls
        calls += 1
        if calls == 1:
            _git(repo, "worktree", "remove", "--force", str(target))
            _git(repo, "worktree", "add", "--detach", str(target), "HEAD")
            (target / "new.txt").write_text("new\n")
            return subprocess.CompletedProcess(
                args=["git", "-C", str(repo), "worktree", "remove", "--force", str(target)],
                returncode=128,
                stdout=b"",
                stderr=f"fatal: failed to read {repo}/.git/worktrees/target/commondir: Success\n".encode(),
            )
        return subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(target)],
            capture_output=True,
            timeout=timeout,
        )

    guard = worktree_git.remove_guard(repo, target)
    result = worktree_git.retry_git(run, guard)
    assert result.returncode != 0
    assert (target / "new.txt").read_text() == "new\n"
