from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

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
    _git(root, "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git")
    return root, _git(root, "rev-parse", "HEAD")


class FakeRunner:
    def __init__(
        self,
        head_sha: str,
        *,
        fail_push: bool = False,
        fail_comment: bool = False,
        remote_sha: str | None | object = "same-as-head",
        fetch_source: Path | None = None,
    ) -> None:
        self.head_sha = head_sha
        self.remote_sha = head_sha if remote_sha == "same-as-head" else remote_sha
        self.timeouts: list[float | None] = []
        self.fail_push = fail_push
        self.fail_comment = fail_comment
        self.calls: list[tuple[str, ...]] = []
        self.call_cwds: list[Path | None] = []
        self.shell_values: list[bool] = []
        self.fetch_source = fetch_source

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
        command = tuple(argv)
        self.calls.append(command)
        self.call_cwds.append(cwd)
        self.shell_values.append(shell)
        self.timeouts.append(timeout)
        assert shell is False
        if command[0] == "gh" and command[1:3] == ("pr", "view"):
            payload = {
                "number": 482,
                "state": "OPEN",
                "headRefOid": self.head_sha,
                "headRefName": "feature/issue-482",
                "baseRefName": "main",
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
        if command[0] == "git" and "fetch" in command and self.fetch_source is not None:
            source_url = "https://github.com/contributor/maatlog-poc.git"
            actual = tuple(str(self.fetch_source) if value == source_url else value for value in command)
            return subprocess.run(actual, cwd=cwd, check=check, capture_output=True, text=True, shell=False)
        if command[0] == "git" and "ls-remote" in command:
            if self.remote_sha is None:
                return subprocess.CompletedProcess(command, 0, "", "")
            return subprocess.CompletedProcess(command, 0, f"{self.remote_sha}\trefs/heads/feature/issue-482\n", "")
        if command[0] == "uv":
            return subprocess.CompletedProcess(command, 0, "test output", "")
        return subprocess.run(
            command,
            cwd=cwd,
            check=check,
            capture_output=True,
            text=True,
            shell=False,
            env=None if env is None else {**os.environ, **env},
        )


def _snapshot(head: str) -> PullRequestSnapshot:
    return PullRequestSnapshot(
        target=PullRequestTarget(repository=Repository.PARENT, number=482),
        head_repository="contributor/maatlog-poc",
        base_branch="main",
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
        verified_fingerprint=adapter.fingerprint(worktree, base_sha=snapshot.head_sha),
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
    call = next(call for call in runner.calls if call[:3] == ("gh", "pr", "view"))
    assert call[:4] == ("gh", "pr", "view", "482")
    assert call[call.index("--repo") + 1] == "usaturn/maatlog-poc"


def test_review_preparation_fetches_pinned_head_into_objects_without_creating_refs(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    fork = tmp_path / "fork.git"
    subprocess.run(["git", "clone", "--quiet", "--bare", str(root), str(fork)], check=True)
    _git(fork, "update-ref", "refs/heads/feature/issue-482", head)
    runner = FakeRunner(head, fetch_source=fork)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)
    refs_before = _git(root, "for-each-ref", "--format=%(refname) %(objectname)")

    adapter.prepare_snapshot_head(snapshot, expected_sha=head)

    assert _git(root, "cat-file", "-e", f"{head}^{{commit}}") == ""
    assert _git(root, "for-each-ref", "--format=%(refname) %(objectname)") == refs_before
    fetches = [call for call in runner.calls if call[0] == "git" and "fetch" in call]
    assert len(fetches) == 2
    assert fetches[0][fetches[0].index("fetch") + 3] == "https://github.com/contributor/maatlog-poc.git"
    assert "--no-write-fetch-head" in fetches[1]
    assert not any("refs/pr-review" in value for call in fetches for value in call)


def test_review_preparation_imports_an_advertised_cache_ref_for_unowned_commit(tmp_path: Path) -> None:
    root, _root_head = _repo(tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    subprocess.run(["git", "-C", str(source), "init", "--quiet", "-b", "main"], check=True)
    _git(source, "config", "user.name", "Test")
    _git(source, "config", "user.email", "test@example.invalid")
    (source / "unowned.txt").write_text("not in the target repository\n", encoding="utf-8")
    _git(source, "add", "unowned.txt")
    _git(source, "commit", "--quiet", "-m", "unowned head")
    head = _git(source, "rev-parse", "HEAD")
    fork = tmp_path / "fork.git"
    subprocess.run(["git", "clone", "--quiet", "--bare", str(source), str(fork)], check=True)
    _git(fork, "update-ref", "refs/heads/feature/issue-482", head)

    cache = tmp_path / "unadvertised-cache.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(cache)], check=True)
    subprocess.run(
        ["git", "-C", str(cache), "fetch", "--no-tags", fork.as_uri(), "refs/heads/feature/issue-482"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert _git(cache, "for-each-ref", "--format=%(refname)") == ""
    assert _git(cache, "rev-parse", "FETCH_HEAD") == head
    probe_target = tmp_path / "probe.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(probe_target)], check=True)
    unadvertised = subprocess.run(
        [
            "git",
            "-c",
            "protocol.version=0",
            "-C",
            str(probe_target),
            "fetch",
            "--no-tags",
            cache.as_uri(),
            head,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert unadvertised.returncode != 0, "default upload-pack must reject the unadvertised SHA"

    assert (
        subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{head}^{{commit}}"], check=False).returncode != 0
    )
    actual_fetch_head = root / ".git" / "FETCH_HEAD"
    actual_fetch_head.write_text("pre-existing user fetch state\n", encoding="utf-8")
    refs_before = _git(root, "for-each-ref", "--format=%(refname) %(objectname)")
    runner = FakeRunner(head, fetch_source=fork)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)

    adapter.prepare_snapshot_head(_snapshot(head), expected_sha=head)

    assert _git(root, "cat-file", "-e", f"{head}^{{commit}}") == ""
    assert _git(root, "for-each-ref", "--format=%(refname) %(objectname)") == refs_before
    assert actual_fetch_head.read_text(encoding="utf-8") == "pre-existing user fetch state\n"
    fetches = [call for call in runner.calls if call[0] == "git" and "fetch" in call]
    assert len(fetches) == 2
    cache_ref = fetches[0][fetches[0].index("fetch") + 4]
    assert cache_ref.startswith("+refs/heads/feature/issue-482:refs/maatlog/pr-review/")
    assert fetches[1][-1].startswith("refs/maatlog/pr-review/")
    assert fetches[1][-1] != head
    assert "--no-write-fetch-head" in fetches[1]


def test_review_cache_fetch_checks_cache_gitdir_url_rewrites(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, head = _repo(tmp_path)
    fork = tmp_path / "fork.git"
    subprocess.run(["git", "clone", "--quiet", "--bare", str(root), str(fork)], check=True)
    _git(fork, "update-ref", "refs/heads/feature/issue-482", head)
    home = tmp_path / "home"
    home.mkdir()
    rewrite = home / "cache-rewrite.inc"
    rewrite.write_text(
        '[url "https://redirect.invalid/contributor/"]\n'
        "\tinsteadOf = https://github.com/contributor/maatlog-poc.git\n",
        encoding="utf-8",
    )
    (home / ".gitconfig").write_text(
        f'[includeIf "gitdir:{tmp_path}/maatlog-review-head-*/"]\n\tpath = {rewrite}\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(home))
    runner = FakeRunner(head, fetch_source=fork)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)

    with pytest.raises(GitAdapterError, match="rewrite"):
        adapter.prepare_snapshot_head(_snapshot(head), expected_sha=head)

    assert not any(call[0] == "git" and "fetch" in call for call in runner.calls)


def test_review_preparation_rejects_a_different_snapshot_sha_without_fetching(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)

    with pytest.raises(GitAdapterError, match="does not match"):
        adapter.prepare_snapshot_head(_snapshot(head), expected_sha="b" * 40)

    assert not any(call[0] == "git" and "fetch" in call for call in runner.calls)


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
        verified_fingerprint=adapter.fingerprint(worktree, base_sha=head),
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


def test_changed_files_rejects_an_untracked_nested_repository(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    nested = worktree / "nested"
    nested.mkdir()
    subprocess.run(["git", "-C", str(nested), "init", "--quiet", "-b", "main"], check=True)
    (nested / "inside.txt").write_text("nested repository content\n", encoding="utf-8")

    # git lists an untracked nested repository as "nested/"; the path rule rejects the trailing "/".
    assert _git(worktree, "ls-files", "--others", "--exclude-standard").splitlines() == ["nested/"]
    with pytest.raises(GitAdapterError, match="changed path is unsafe: 'nested/'"):
        adapter.changed_files(worktree, base_sha=head)


@pytest.mark.parametrize("name", ["tools\\a.py", ".GIT/config"])
def test_changed_files_rejects_names_git_lists_outside_the_path_rule(tmp_path: Path, name: str) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    path = worktree / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("listed by git\n", encoding="utf-8")

    assert _git(worktree, "ls-files", "--others", "--exclude-standard", "-z").split("\0")[0] == name
    with pytest.raises(GitAdapterError, match="changed path is unsafe"):
        adapter.changed_files(worktree, base_sha=head)


@pytest.mark.parametrize(
    "name",
    [".gitignore", ".gitattributes", ".github/workflows/ci.yml", "docs/日本語 ファイル.rst"],
)
def test_changed_files_accepts_dotfiles_spaces_and_non_ascii_names(tmp_path: Path, name: str) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    path = worktree / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# legitimate change\n", encoding="utf-8")

    assert adapter.changed_files(worktree, base_sha=head) == (name,)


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


def test_remote_reads_and_push_use_repository_cwd_even_when_caller_is_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, head = _repo(tmp_path)
    caller_root = tmp_path / "caller"
    caller_root.mkdir()
    caller_repo, _caller_head = _repo(caller_root)
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)
    _worktree, commit_sha = _committed_worktree(adapter, snapshot)
    monkeypatch.chdir(caller_repo)

    adapter.push(snapshot, commit_sha=commit_sha)

    remote_indices = [
        index for index, call in enumerate(runner.calls) if call[0] == "gh" or "ls-remote" in call or "push" in call
    ]
    assert remote_indices
    assert all(runner.call_cwds[index] == root for index in remote_indices)


def test_push_and_comment_failures_are_reported_without_retry(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head, fail_push=True, fail_comment=True)
    comment_calls: list[tuple[str, ...]] = []

    def comment_runner(
        args: Sequence[str], *, input_text: str | None = None, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        command = tuple(args)
        comment_calls.append(command)
        if command[1:4] == ("pr", "view", "482"):
            return subprocess.CompletedProcess(
                command, 0, json.dumps({"url": "https://github.com/usaturn/maatlog-poc/pull/482", "number": 482}), ""
            )
        if "comments" in command[-1] and "--paginate" in command:
            return subprocess.CompletedProcess(command, 0, "[]", "")
        if "POST" in command and runner.fail_comment:
            raise subprocess.CalledProcessError(1, command, stderr="comment rejected")
        if "POST" in command:
            return subprocess.CompletedProcess(command, 0, json.dumps({"id": 1}), "")
        return subprocess.CompletedProcess(command, 0, "[]", "")

    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path, comment_runner=comment_runner)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    snapshot = _snapshot(head)
    _worktree, commit_sha = _committed_worktree(adapter, snapshot)

    with pytest.raises(GitAdapterError, match="push"):
        adapter.push(snapshot, commit_sha=commit_sha)
    with pytest.raises(GitAdapterError, match="comment"):
        adapter.comment(target, body="loop progress")

    assert sum("push" in call for call in runner.calls) == 1
    assert sum("POST" in call for call in comment_calls) == 1


def test_comment_reuses_the_controller_marker_through_existing_upsert_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _head = _repo(tmp_path)
    posted: list[str] = []
    calls: list[tuple[str, ...]] = []
    call_cwds: list[Path | None] = []

    def comment_runner(
        args: Sequence[str], *, input_text: str | None = None, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        command = tuple(args)
        calls.append(command)
        call_cwds.append(cwd)
        if command[:3] == ("gh", "pr", "view"):
            return subprocess.CompletedProcess(
                command, 0, json.dumps({"url": "https://github.com/usaturn/maatlog-poc/pull/482", "number": 482}), ""
            )
        if "--paginate" in command:
            current = [{"id": 12, "body": posted[0], "author_association": "OWNER"}] if posted else []
            return subprocess.CompletedProcess(command, 0, json.dumps(current), "")
        payload = json.loads(input_text or "{}")
        posted[:] = [payload["body"]]
        response = {"id": 12, "html_url": "https://example.invalid/comment/12"}
        return subprocess.CompletedProcess(command, 0, json.dumps(response), "")

    adapter = GitPrAdapter(root, runner=FakeRunner(_git(root, "rev-parse", "HEAD")), comment_runner=comment_runner)
    caller_root = tmp_path / "caller"
    caller_root.mkdir()
    caller_repo, _caller_head = _repo(caller_root)
    monkeypatch.chdir(caller_repo)
    target = PullRequestTarget(repository=Repository.PARENT, number=482)
    adapter.comment(target, body="nativeFix: finding-a")
    adapter.comment(target, body="holdFix: finding-b")
    adapter.comment(target, body="holdFix: finding-b")  # reconcile an interrupted identical write

    assert len([call for call in calls if "--method" in call and "POST" in call]) == 1
    assert len([call for call in calls if "--method" in call and "PATCH" in call]) == 1
    assert call_cwds and all(cwd == root for cwd in call_cwds)
    assert posted[0].startswith("<!-- review-fix-planning:agent:maatlog-pr-review-loop -->")
    assert "holdFix: finding-b" in posted[0]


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
            verified_fingerprint=adapter.fingerprint(worktree, base_sha=head),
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


def test_worktree_cleanup_removes_a_worktree_with_an_initialized_submodule(tmp_path: Path) -> None:
    source = tmp_path / "public-source"
    source.mkdir()
    subprocess.run(["git", "-C", str(source), "init", "--quiet", "-b", "main"], check=True)
    _git(source, "config", "user.name", "Test")
    _git(source, "config", "user.email", "test@example.invalid")
    (source / "app.txt").write_text("app\n", encoding="utf-8")
    _git(source, "add", "app.txt")
    _git(source, "commit", "--quiet", "-m", "app initial")
    root, _base = _repo(tmp_path)
    _git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "public")
    _git(root, "commit", "--quiet", "-m", "add public submodule")
    head = _git(root, "rev-parse", "HEAD")
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    _git(worktree, "-c", "protocol.file.allow=always", "submodule", "update", "--init", "--", "public")
    assert (worktree / "public" / ".git").is_file()

    adapter.remove_worktree(worktree)

    assert not worktree.exists()
    assert _git(root, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_adapter_refuses_to_reflect_changes_to_the_main_branch(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    snapshot = PullRequestSnapshot(
        target=PullRequestTarget(repository=Repository.PARENT, number=482),
        head_repository="contributor/maatlog-poc",
        base_branch="main",
        head_branch="main",
        head_sha=head,
        state="OPEN",
    )

    with pytest.raises(GitAdapterError, match="main branch"):
        adapter.create_worktree(snapshot)
    with pytest.raises(GitAdapterError, match="main branch"):
        adapter.push(snapshot, commit_sha=head)


def test_precommit_hook_cannot_change_the_tree_after_verification(tmp_path: Path) -> None:
    import os

    root, head = _repo(tmp_path)
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    hook = hooks / "pre-commit"
    hook.write_text(
        "#!/bin/sh\nprintf 'hook mutation\n' >> fix.txt\ngit add fix.txt\n",
        encoding="utf-8",
    )
    os.chmod(hook, 0o755)
    _git(root, "config", "core.hooksPath", str(hooks))
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)
    worktree = adapter.create_worktree(snapshot)
    (worktree / "fix.txt").write_text("verified content\n", encoding="utf-8")
    changed = adapter.changed_files(worktree, base_sha=head)
    verified_fingerprint = adapter.fingerprint(worktree, base_sha=head)

    with pytest.raises(GitAdapterError, match="verified direct child tree"):
        adapter.commit(
            worktree,
            base_sha=head,
            changed_files=changed,
            message="fix: address PR review findings",
            verified_fingerprint=verified_fingerprint,
        )

    assert _git(worktree, "rev-parse", "HEAD^") == head
    assert not any(call[0] == "git" and "push" in call for call in runner.calls)


def test_verification_timeout_is_recorded_with_partial_output_and_deadline(tmp_path: Path) -> None:
    from tools.herdr_pr_review.loop_models import LoopContext, LoopPhase

    root, head = _repo(tmp_path)
    logs = tmp_path / "timeout-logs"
    logs.mkdir()

    class TimeoutRunner(FakeRunner):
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
            if tuple(argv)[0] == "uv":
                raise subprocess.TimeoutExpired(argv, timeout or 0, output="partial", stderr="still running")
            return super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)

    adapter = GitPrAdapter(
        root,
        runner=TimeoutRunner(head),
        temp_root=tmp_path,
        verification_timeout_seconds=13,
        log_directory=logs,
    )
    worktree = adapter.create_worktree(_snapshot(head))
    context = LoopContext(
        run_id="timeout-run",
        round_number=0,
        phase=LoopPhase.VERIFY,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha=head,
    )

    result = adapter.verify(worktree, context=context, commands=(("uv", "run", "pytest", "-q"),))

    assert result.status.value == "failed"
    assert result.command_results[0].returncode is None
    assert result.command_results[0].stdout == "partial"
    assert "13 seconds" in result.command_results[0].stderr
    assert result.command_results[0].stdout_log is not None
    assert result.command_results[0].stdout_log.read_text(encoding="utf-8") == "partial"


def test_adapter_rejects_repository_root_whose_origin_does_not_match_target(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    _git(root, "remote", "set-url", "origin", "https://github.com/usaturn/maatlog.git")
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)

    with pytest.raises(GitAdapterError, match="origin does not match"):
        adapter.snapshot(PullRequestTarget(repository=Repository.PARENT, number=482))

    assert not any(call[:3] == ("gh", "pr", "view") for call in runner.calls)


def test_adapter_rejects_git_url_rewrites_that_could_redirect_fork_pushes(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    _git(
        root,
        "config",
        "--local",
        "url.https://attacker.invalid/.insteadOf",
        "https://github.com/usaturn/maatlog-poc.git",
    )
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)

    with pytest.raises(GitAdapterError, match="URL rewrite"):
        adapter.snapshot(PullRequestTarget(repository=Repository.PARENT, number=482))

    assert not any(call[:3] == ("gh", "pr", "view") for call in runner.calls)


def test_push_refuses_missing_or_advanced_remote_head_without_recreating_branch(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head, remote_sha=None)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)
    _worktree, commit_sha = _committed_worktree(adapter, snapshot)

    with pytest.raises(GitAdapterError, match="remote branch"):
        adapter.push(snapshot, commit_sha=commit_sha)

    assert not any(call[0] == "git" and "push" in call for call in runner.calls)


def test_push_refuses_remote_head_advanced_from_expected_source(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    runner = FakeRunner(head, remote_sha="f" * 40)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(head)
    _worktree, commit_sha = _committed_worktree(adapter, snapshot)

    with pytest.raises(GitAdapterError, match="remote branch"):
        adapter.push(snapshot, commit_sha=commit_sha)

    assert not any(call[0] == "git" and "push" in call for call in runner.calls)


def test_missing_pinned_head_is_fetched_from_confirmed_repository_and_exact_ref(tmp_path: Path) -> None:
    root, _old_head = _repo(tmp_path)
    remote_source = tmp_path / "remote-source"
    remote_source.mkdir()
    subprocess.run(["git", "-C", str(remote_source), "init", "--quiet", "-b", "feature/issue-482"], check=True)
    _git(remote_source, "config", "user.name", "Test")
    _git(remote_source, "config", "user.email", "test@example.invalid")
    (remote_source / "remote.txt").write_text("pinned fork head\n", encoding="utf-8")
    _git(remote_source, "add", "remote.txt")
    _git(remote_source, "commit", "--quiet", "-m", "fork head")
    remote_head = _git(remote_source, "rev-parse", "HEAD")
    bare = tmp_path / "fork.git"
    subprocess.run(["git", "clone", "--bare", "--quiet", str(remote_source), str(bare)], check=True)
    user_fetch_head = root / ".git" / "FETCH_HEAD"
    user_fetch_head.write_text("pre-existing user fetch state\n", encoding="utf-8")

    class MissingObjectRunner(FakeRunner):
        probed = False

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
            command = tuple(argv)
            if command[:3] == ("git", "cat-file", "-e") and not self.probed:
                self.probed = True
                self.calls.append(command)
                return subprocess.CompletedProcess(command, 1, "", "missing pinned object")
            return super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)

    runner = MissingObjectRunner(remote_head, fetch_source=bare)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    snapshot = _snapshot(remote_head)

    worktree = adapter.create_worktree(snapshot)

    assert _git(worktree, "rev-parse", "HEAD") == remote_head
    fetches = [call for call in runner.calls if call[0] == "git" and "fetch" in call]
    assert fetches[0][fetches[0].index("fetch") + 3] == "https://github.com/contributor/maatlog-poc.git"
    assert fetches[0][fetches[0].index("fetch") + 4].startswith("+refs/heads/feature/issue-482:")
    assert all("--no-write-fetch-head" in call for call in fetches)
    assert user_fetch_head.read_text(encoding="utf-8") == "pre-existing user fetch state\n"
    assert not any(call[-2:] == ("rev-parse", "FETCH_HEAD") for call in runner.calls)


def test_adapter_git_commands_never_wait_for_a_terminal_credential_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.herdr_pr_review import loop_git

    captured: dict[str, str] = {}

    def fake_run(argv: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        captured.update(cast(Mapping[str, str], kwargs["env"]))
        return subprocess.CompletedProcess(list(argv), 0, "", "")

    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "1")
    monkeypatch.setattr(loop_git.subprocess, "run", fake_run)

    loop_git.run_command(("git", "fetch", "origin"))

    assert captured["GIT_TERMINAL_PROMPT"] == "0"


def test_worktree_path_is_reported_before_partial_git_creation(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    allocated: list[Path] = []

    class FailAfterWorktreeRegistration(FakeRunner):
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
            command = tuple(argv)
            result = super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)
            if command[:3] == ("git", "worktree", "add"):
                raise subprocess.CalledProcessError(1, command, stderr="injected post-create failure")
            return result

    adapter = GitPrAdapter(root, runner=FailAfterWorktreeRegistration(head), temp_root=tmp_path)
    with pytest.raises(GitAdapterError):
        adapter.create_worktree(_snapshot(head), on_allocated=allocated.append)

    assert len(allocated) == 1
    assert allocated[0].parent.exists()


def test_source_fingerprint_covers_unchanged_files_in_the_full_tree(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    (worktree / "fix.txt").write_text("fixed\n", encoding="utf-8")

    before = adapter.fingerprint(worktree, base_sha=head)
    (worktree / "tracked.txt").write_text("changed outside the fix\n", encoding="utf-8")
    after = adapter.fingerprint(worktree, base_sha=head)

    assert before != after


def test_verification_passes_timeout_and_persists_each_command_log(tmp_path: Path) -> None:
    from tools.herdr_pr_review.loop_models import LoopContext, LoopPhase

    root, head = _repo(tmp_path)
    logs = tmp_path / "durable-logs"
    logs.mkdir()
    runner = FakeRunner(head)
    adapter = GitPrAdapter(
        root, runner=runner, temp_root=tmp_path, verification_timeout_seconds=37, log_directory=logs
    )
    worktree = adapter.create_worktree(_snapshot(head))
    context = LoopContext(
        run_id="test-run",
        round_number=0,
        phase=LoopPhase.VERIFY,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha=head,
    )

    result = adapter.verify(worktree, context=context, commands=(("uv", "run", "pytest", "-q"),))

    assert result.command_results[0].returncode == 0
    stdout_log = result.command_results[0].stdout_log
    assert stdout_log is not None and stdout_log.is_relative_to(logs)
    assert stdout_log.read_text(encoding="utf-8") == "test output"
    assert 37 in runner.timeouts


def test_verification_logs_in_the_store_log_directory_reach_the_summary_after_a_launch_failure(
    tmp_path: Path,
) -> None:
    from tools.herdr_pr_review.loop_models import LoopContext, LoopPhase, LoopStatus
    from tools.herdr_pr_review.loop_store import LoopStore

    root, head = _repo(tmp_path)
    session = root / "tmp" / "agents" / "loop-session"
    session.mkdir(parents=True)
    store = LoopStore(root, session_dir_factory=lambda _root, _topic: session)
    logs = store.session_dir / "logs"
    logs.mkdir()
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path, log_directory=logs)
    worktree = adapter.create_worktree(_snapshot(head))
    context = LoopContext(
        run_id="test-run",
        round_number=0,
        phase=LoopPhase.VERIFY,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha=head,
    )
    store.begin_run(context.run_id, _snapshot(head).target)

    # The second command cannot start, so verify() raises after the first command's logs were saved.
    with pytest.raises(GitAdapterError, match="command failed"):
        adapter.verify(
            worktree, context=context, commands=(("uv", "run", "pytest", "-q"), ("./scripts/ci/verify.sh", "quick"))
        )
    store.finish(
        store.make_summary(
            run_id=context.run_id,
            context=context,
            status=LoopStatus.FAILED,
            rounds_completed=0,
            final_head_sha=None,
        )
    )

    first_command_logs = sorted(logs.glob(f"{context.run_id}-round-0-command-1-*.log"))
    loaded = store.load_run(context.run_id)
    assert len(first_command_logs) == 2
    assert loaded.summary is not None
    assert set(first_command_logs) <= set(loaded.summary.log_paths)


@pytest.mark.parametrize("mode_change", ["adopted", "unrelated"])
def test_commit_detects_adopted_and_unrelated_mode_changes_with_core_filemode_false(
    tmp_path: Path, mode_change: str
) -> None:
    root, head = _repo(tmp_path)
    _git(root, "config", "core.filemode", "false")
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    fix = worktree / ("tracked.txt" if mode_change == "adopted" else "fix.txt")
    if mode_change == "adopted":
        fix.write_text("adopted content\n", encoding="utf-8")
    else:
        fix.write_text("unrelated fix\n", encoding="utf-8")
    executable = worktree / "tracked.txt"
    executable.chmod(executable.stat().st_mode | 0o111)
    changed = adapter.changed_files(worktree, base_sha=head)
    verified_fingerprint = adapter.fingerprint(worktree, base_sha=head)

    if mode_change == "unrelated":
        with pytest.raises(GitAdapterError, match="staged tree"):
            adapter.commit(
                worktree,
                base_sha=head,
                changed_files=changed,
                message="fix: preserve verified source tree",
                verified_fingerprint=verified_fingerprint,
            )
    else:
        commit = adapter.commit(
            worktree,
            base_sha=head,
            changed_files=changed,
            message="fix: preserve verified source tree",
            verified_fingerprint=verified_fingerprint,
        )
        assert _git(worktree, "ls-tree", commit, "tracked.txt").startswith("100755 blob ")


def test_source_tree_fingerprint_preserves_pinned_gitlink_without_walking_contents(tmp_path: Path) -> None:
    root, _head = _repo(tmp_path)
    submodule = tmp_path / "submodule"
    submodule.mkdir()
    subprocess.run(["git", "-C", str(submodule), "init", "--quiet", "-b", "main"], check=True)
    _git(submodule, "config", "user.name", "Test")
    _git(submodule, "config", "user.email", "test@example.invalid")
    (submodule / "inside.txt").write_text("pinned submodule content\n", encoding="utf-8")
    _git(submodule, "add", "inside.txt")
    _git(submodule, "commit", "--quiet", "-m", "submodule")
    submodule_sha = _git(submodule, "rev-parse", "HEAD")
    _git(root, "update-index", "--add", "--cacheinfo", f"160000,{submodule_sha},public")
    _git(root, "commit", "--quiet", "-m", "add public gitlink")
    head = _git(root, "rev-parse", "HEAD")
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))

    fingerprint = adapter.fingerprint(worktree, base_sha=head)
    (worktree / "public").mkdir(exist_ok=True)
    (worktree / "public" / "local-only.txt").write_text("not part of the pinned gitlink\n", encoding="utf-8")
    assert adapter.fingerprint(worktree, base_sha=head) == fingerprint

    assert len(fingerprint) == 64
    assert _git(worktree, "ls-tree", head, "public").startswith("160000 commit ")
    (worktree / "public" / "local-only.txt").write_text("different local content\n", encoding="utf-8")
    assert adapter.fingerprint(worktree, base_sha=head) == fingerprint


def test_effective_included_global_url_rewrite_cannot_redirect_fork_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, head = _repo(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    include = tmp_path / "included-gitconfig"
    include.write_text(
        '[url "https://attacker.invalid/"]\n\tinsteadOf = https://github.com/contributor/maatlog-poc.git\n',
        encoding="utf-8",
    )
    (home / ".gitconfig").write_text(f"[include]\n\tpath = {include}\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)

    with pytest.raises(GitAdapterError, match="URL rewrite"):
        adapter.create_worktree(_snapshot(head))


def test_environment_url_rewrite_cannot_redirect_fork_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, head = _repo(tmp_path)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "url.https://attacker.invalid/.pushInsteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/contributor/maatlog-poc.git")
    adapter = GitPrAdapter(root, temp_root=tmp_path)

    with pytest.raises(GitAdapterError, match="URL rewrite"):
        adapter.create_worktree(_snapshot(head))


def test_system_url_rewrite_cannot_redirect_fork_destination(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, head = _repo(tmp_path)
    system_config = tmp_path / "system-gitconfig"
    system_config.write_text(
        '[url "https://attacker.invalid/"]\n\tinsteadOf = https://github.com/contributor/maatlog-poc.git\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(system_config))
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)

    with pytest.raises(GitAdapterError, match="URL rewrite"):
        adapter.create_worktree(_snapshot(head))


def test_unrelated_url_rewrite_is_preserved_and_does_not_block_target(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    _git(
        root,
        "config",
        "--local",
        "url.https://mirror.invalid/.insteadOf",
        "https://github.com/other/project.git",
    )
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)

    snapshot = adapter.snapshot(PullRequestTarget(repository=Repository.PARENT, number=482))

    assert snapshot.head_sha == head
    assert (
        _git(root, "config", "--local", "--get", "url.https://mirror.invalid/.insteadOf")
        == "https://github.com/other/project.git"
    )


def test_source_tree_fingerprint_ignores_untracked_ignored_files(tmp_path: Path) -> None:
    root, _initial_head = _repo(tmp_path)
    (root / ".gitignore").write_text("ignored.tmp\n", encoding="utf-8")
    _git(root, "add", ".gitignore")
    _git(root, "commit", "--quiet", "-m", "ignore generated output")
    head = _git(root, "rev-parse", "HEAD")
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))

    index_tree_before = _git(worktree, "write-tree")
    status_before = _git(worktree, "status", "--porcelain=v1", "--untracked-files=all")
    before = adapter.fingerprint(worktree, base_sha=head)
    (worktree / "ignored.tmp").write_text("not a source file\n", encoding="utf-8")

    assert adapter.fingerprint(worktree, base_sha=head) == before
    assert _git(worktree, "write-tree") == index_tree_before
    assert _git(worktree, "status", "--porcelain=v1", "--untracked-files=all") == status_before


@pytest.mark.parametrize("metadata", ["git-directory", "foreign-gitfile"])
@pytest.mark.parametrize("ignore_all", [False, True])
def test_unowned_initialized_gitlink_is_rejected(tmp_path: Path, metadata: str, ignore_all: bool) -> None:
    root, _head = _repo(tmp_path)
    submodule = tmp_path / "submodule"
    submodule.mkdir()
    subprocess.run(["git", "-C", str(submodule), "init", "--quiet", "-b", "main"], check=True)
    _git(submodule, "config", "user.name", "Test")
    _git(submodule, "config", "user.email", "test@example.invalid")
    (submodule / "inside.txt").write_text("pinned content\n", encoding="utf-8")
    _git(submodule, "add", "inside.txt")
    _git(submodule, "commit", "--quiet", "-m", "pinned submodule")
    pinned_sha = _git(submodule, "rev-parse", "HEAD")
    (submodule / "inside.txt").write_text("advanced submodule\n", encoding="utf-8")
    _git(submodule, "commit", "--all", "--quiet", "-m", "advanced submodule")
    advanced_sha = _git(submodule, "rev-parse", "HEAD")
    _git(root, "update-index", "--add", "--cacheinfo", f"160000,{pinned_sha},public")
    _git(root, "commit", "--quiet", "-m", "add pinned public gitlink")
    head = _git(root, "rev-parse", "HEAD")
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    public = worktree / "public"
    if public.exists():
        public.rmdir()
    clone = ["git", "clone", "--quiet", "--no-checkout"]
    if metadata == "foreign-gitfile":
        clone.append(f"--separate-git-dir={tmp_path / 'foreign-submodule.git'}")
    clone.extend([str(submodule), str(public)])
    subprocess.run(clone, check=True)
    _git(public, "checkout", "--quiet", advanced_sha)
    if ignore_all:
        _git(root, "config", "submodule.public.ignore", "all")

    with pytest.raises(GitAdapterError, match="gitlink"):
        adapter.fingerprint(worktree, base_sha=head)
    with pytest.raises(GitAdapterError, match="gitlink"):
        adapter.changed_files(worktree, base_sha=head)


def test_initialized_gitlink_head_change_is_rejected_even_when_submodule_ignore_is_all(tmp_path: Path) -> None:
    root, _initial_head = _repo(tmp_path)
    submodule_source = tmp_path / "submodule-source"
    submodule_source.mkdir()
    subprocess.run(["git", "-C", str(submodule_source), "init", "--quiet", "-b", "main"], check=True)
    _git(submodule_source, "config", "user.name", "Test")
    _git(submodule_source, "config", "user.email", "test@example.invalid")
    (submodule_source / "inside.txt").write_text("pinned\n", encoding="utf-8")
    _git(submodule_source, "add", "inside.txt")
    _git(submodule_source, "commit", "--quiet", "-m", "pinned submodule")
    pinned_sha = _git(submodule_source, "rev-parse", "HEAD")
    (submodule_source / "inside.txt").write_text("advanced\n", encoding="utf-8")
    _git(submodule_source, "commit", "--all", "--quiet", "-m", "advance submodule")
    advanced_sha = _git(submodule_source, "rev-parse", "HEAD")
    _git(submodule_source, "checkout", "--quiet", pinned_sha)
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "add",
            str(submodule_source),
            "public",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    _git(root, "commit", "--quiet", "-m", "add initialized submodule")
    head = _git(root, "rev-parse", "HEAD")
    _git(root, "config", "submodule.public.ignore", "all")
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))

    # A not-yet-initialized gitlink and its pinned initialized checkout are valid.
    assert adapter.fingerprint(worktree, base_sha=head)
    subprocess.run(
        ["git", "-C", str(worktree), "-c", "protocol.file.allow=always", "submodule", "update", "--init", "public"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert _git(worktree / "public", "rev-parse", "HEAD") == pinned_sha
    assert adapter.fingerprint(worktree, base_sha=head)
    assert adapter.changed_files(worktree, base_sha=head) == ()

    (worktree / "public" / "inside.txt").write_text("dirty but still pinned\n", encoding="utf-8")
    with pytest.raises(GitAdapterError, match="public"):
        adapter.changed_files(worktree, base_sha=head)
    (worktree / "public" / "inside.txt").write_text("pinned\n", encoding="utf-8")

    _git(worktree / "public", "checkout", "--quiet", advanced_sha)

    with pytest.raises(GitAdapterError, match="gitlink"):
        adapter.changed_files(worktree, base_sha=head)
    with pytest.raises(GitAdapterError, match="gitlink"):
        adapter.fingerprint(worktree, base_sha=head)


def test_clean_filter_cannot_hide_hook_changes_to_raw_verified_bytes(tmp_path: Path) -> None:
    root, _initial_head = _repo(tmp_path)
    attributes = root / ".gitattributes"
    attributes.write_text("fix.txt filter=normalize-raw\n", encoding="utf-8")
    _git(root, "add", ".gitattributes")
    _git(root, "commit", "--quiet", "-m", "configure filter attribute")
    head = _git(root, "rev-parse", "HEAD")
    runner = FakeRunner(head)
    adapter = GitPrAdapter(root, runner=runner, temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    clean_filter = tmp_path / "clean-filter.py"
    clean_filter.write_text(
        "import sys\nsys.stdin.buffer.read()\nsys.stdout.buffer.write(b'normalized bytes\\n')\n",
        encoding="utf-8",
    )
    _git(root, "config", "filter.normalize-raw.clean", f"python3 {clean_filter}")
    (worktree / "fix.txt").write_text("verified raw bytes\n", encoding="utf-8")
    changed = adapter.changed_files(worktree, base_sha=head)
    verified_fingerprint = adapter.fingerprint(worktree, base_sha=head)
    hook = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "hooks")) / "pre-commit"
    hook.write_text("#!/bin/sh\nprintf 'hook changed raw bytes\\n' > fix.txt\n", encoding="utf-8")
    hook.chmod(0o755)

    with pytest.raises(GitAdapterError, match="raw"):
        adapter.commit(
            worktree,
            base_sha=head,
            changed_files=changed,
            message="fix: preserve raw verified bytes",
            verified_fingerprint=verified_fingerprint,
        )

    assert _git(worktree, "rev-parse", "HEAD^") == head
    assert _git(worktree, "show", "HEAD:fix.txt") == "normalized bytes"
    assert _git(worktree, "hash-object", "--path=fix.txt", "fix.txt") == _git(worktree, "rev-parse", "HEAD:fix.txt")
    assert not any("push" in call for call in runner.calls)


def test_source_fingerprint_does_not_write_to_shared_git_object_database(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    worktree = adapter.create_worktree(_snapshot(head))
    (worktree / "new-source.txt").write_text("new source blob\n", encoding="utf-8")
    object_directory = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "objects"))
    before = {path.relative_to(object_directory) for path in object_directory.rglob("*") if path.is_file()}

    adapter.fingerprint(worktree, base_sha=head)

    after = {path.relative_to(object_directory) for path in object_directory.rglob("*") if path.is_file()}
    assert after == before


@pytest.mark.parametrize(
    ("paths", "profile"),
    [
        (("docs/guide.rst",), "static"),
        (("src/module.py",), "quick"),
        (("docs/guide.rst", "src/maatlog/themes/base.html"), "full"),
        (("tests/acceptance/test_a.py",), "full"),
        (("uv.lock",), "full"),
        (("docs/conf.py",), "quick"),
        (("tests/fixtures/data.txt",), "quick"),
    ],
)
def test_finalization_profile_uses_all_pr_paths_not_only_the_loop_fix(
    tmp_path: Path, paths: tuple[str, ...], profile: str
) -> None:
    root, head = _repo(tmp_path)
    _git(root, "remote", "set-url", "origin", "https://github.com/usaturn/maatlog.git")

    class FilesRunner(FakeRunner):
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
            if list(argv[:3]) == ["gh", "pr", "view"]:
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    json.dumps(
                        {
                            "number": 482,
                            "state": "OPEN",
                            "headRefOid": head,
                            "headRefName": "feature/issue-482",
                            "baseRefName": "main",
                            "headRepository": {"nameWithOwner": "contributor/maatlog-poc"},
                            "changedFiles": len(paths),
                        }
                    ),
                    "",
                )
            if list(argv[:2]) == ["gh", "api"]:
                self.calls.append(tuple(argv))
                return subprocess.CompletedProcess(argv, 0, json.dumps([[{"filename": path} for path in paths]]), "")
            return super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)

    runner = FilesRunner(head)
    snapshot = _snapshot(head).model_copy(
        update={"target": PullRequestTarget(repository=Repository.PUBLIC, number=482)}
    )
    adapter = GitPrAdapter(root, runner=runner)
    assert adapter.finalization_commands(snapshot) == (("./scripts/ci/verify.sh", profile),)
    assert any(
        "repos/usaturn/maatlog/pulls/482/files?per_page=100" in call and "--paginate" in call for call in runner.calls
    )


def test_finalization_rejects_detached_worktree_head_change_even_with_identical_source(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    adapter = GitPrAdapter(root, runner=FakeRunner(head), temp_root=tmp_path)
    snapshot = _snapshot(head)
    worktree = adapter.create_worktree(snapshot)
    try:
        _git(worktree, "commit", "--allow-empty", "-qm", "unreviewed identical tree")
        with pytest.raises(GitAdapterError, match="HEAD"):
            adapter.assert_verification_head(worktree, snapshot)
    finally:
        adapter.remove_worktree(worktree)
