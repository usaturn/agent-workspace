from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytest_plugins = ("tools.test_support.plugin",)

pytestmark = pytest.mark.usefixtures("outside_codex")

SCRIPT = Path(__file__).parents[1] / "scripts" / "pr_review_workspace.py"
SPEC = importlib.util.spec_from_file_location("pr_review_workspace", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
workspace = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(workspace)

THREAD_ID = "019fd23a-4723-7e02-83d9-58f32849f5ab"
# Allow Python startup and Git operations under full-suite load after releasing the lock.
POST_LOCK_TIMEOUT = 60


def write_rollout(codex_home: Path, models: list[str], thread_id: str = THREAD_ID) -> Path:
    rollout = codex_home / "sessions" / "2026" / "08" / "05" / f"rollout-{thread_id}.jsonl"
    rollout.parent.mkdir(parents=True, exist_ok=True)
    with rollout.open("w", encoding="utf-8") as stream:
        for model in models:
            record = {
                "type": "turn_context",
                "payload": {"model": model},
            }
            stream.write(json.dumps(record) + "\n")
    return rollout


def write_rollout_text(codex_home: Path, text: str) -> Path:
    rollout = codex_home / "sessions" / "2026" / "08" / "05" / f"rollout-{THREAD_ID}.jsonl"
    rollout.parent.mkdir(parents=True, exist_ok=True)
    rollout.write_text(text, encoding="utf-8")
    return rollout


def test_resolve_codex_model_name_uses_latest_turn_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    codex_home = tmp_path / "codex"
    write_rollout(codex_home, ["gpt-5", "gpt-5.6-sol"])
    (codex_home / "config.toml").write_text('model = "gpt-5"\n', encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CODEX_THREAD_ID", THREAD_ID)

    assert workspace.resolve_codex_model_name() == "gpt-5.6-sol"


def test_resolve_codex_model_name_rejects_a_non_unique_rollout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    codex_home = tmp_path / "codex"
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CODEX_THREAD_ID", THREAD_ID)
    write_rollout(codex_home, ["gpt-5.6-sol"])
    write_rollout(
        codex_home / "sessions" / "2026" / "08" / "05" / "other",
        ["gpt-5.6-sol"],
    )

    with pytest.raises(workspace.WorkspaceError):
        workspace.resolve_codex_model_name()


def test_resolve_codex_model_name_rejects_malformed_completed_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex_home = tmp_path / "codex"
    write_rollout_text(
        codex_home,
        '{"type":"turn_context","payload":{"model":"gpt-5.6-sol"}}\nnot-json\n',
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CODEX_THREAD_ID", THREAD_ID)

    with pytest.raises(workspace.WorkspaceError):
        workspace.resolve_codex_model_name()


def test_resolve_runtime_model_name_rejects_a_trailing_space_outside_codex() -> None:
    with pytest.raises(workspace.WorkspaceError):
        workspace.resolve_runtime_model_name("Composer ", {})


def test_snapshot_existing_review_copies_regular_file(tmp_path: Path) -> None:
    backup_dir = tmp_path / "review-backup"
    backup_dir.mkdir()
    destination = tmp_path / "reviews/branch/gpt-5.6-sol.md"
    destination.parent.mkdir(parents=True)
    destination.write_text("existing review\n", encoding="utf-8")

    fingerprint, previous = workspace.snapshot_existing_review(destination, backup_dir)

    assert fingerprint == workspace.destination_fingerprint(destination)
    assert previous == backup_dir / "previous-review.md"
    assert previous.read_text(encoding="utf-8") == "existing review\n"


@pytest.mark.parametrize("kind", ["symlink", "fifo"])
def test_snapshot_existing_review_rejects_non_regular(tmp_path: Path, kind: str) -> None:
    backup_dir = tmp_path / "review-backup"
    backup_dir.mkdir()
    destination = tmp_path / "reviews/branch/gpt-5.6-sol.md"
    destination.parent.mkdir(parents=True)
    if kind == "symlink":
        target = tmp_path / "other-model.md"
        target.write_text("must not be read\n", encoding="utf-8")
        destination.symlink_to(target)
    else:
        os.mkfifo(destination)

    with pytest.raises(workspace.WorkspaceError):
        workspace.snapshot_existing_review(destination, backup_dir)
    assert list(backup_dir.iterdir()) == []


def test_snapshot_existing_review_rejects_source_race(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    backup_dir = tmp_path / "review-backup"
    backup_dir.mkdir()
    destination = tmp_path / "reviews/branch/gpt-5.6-sol.md"
    destination.parent.mkdir(parents=True)
    destination.write_text("existing review\n", encoding="utf-8")
    original = workspace.destination_fingerprint
    calls = 0

    def changing(path: Path) -> dict[str, str]:
        nonlocal calls
        result = original(path)
        if path == destination:
            calls += 1
            if calls == 2:
                return {**result, "sha256": "0" * 64}
        return result

    monkeypatch.setattr(workspace, "destination_fingerprint", changing)
    with pytest.raises(workspace.WorkspaceError):
        workspace.snapshot_existing_review(destination, backup_dir)
    assert not (backup_dir / "previous-review.md").exists()


def test_safe_destination_rejects_symlink_escape(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    reviews = repo / "reviews"
    outside = repo / "outside"
    reviews.mkdir(parents=True)
    outside.mkdir()
    (reviews / "branch").symlink_to(outside, target_is_directory=True)

    with pytest.raises(workspace.WorkspaceError):
        workspace.safe_destination(repo, "reviews/branch/model.md")


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def make_repo(path: Path, *, tracked_reviews: bool = True) -> str:
    path.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(path)], check=True, capture_output=True)
    git(path, "config", "user.name", "Test User")
    git(path, "config", "user.email", "test@example.com")
    (path / "README.md").write_text("fixture\n", encoding="utf-8")
    git(path, "add", "README.md")
    if tracked_reviews:
        old_review = path / "reviews" / "#4-fix-herdr-session-cwd" / "gpt-5.md"
        old_review.parent.mkdir(parents=True)
        old_review.write_text("existing alias\n", encoding="utf-8")
        git(path, "add", "reviews/#4-fix-herdr-session-cwd/gpt-5.md")
    git(path, "commit", "-m", "fixture")
    return git(path, "rev-parse", "HEAD")


def create_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    tracked_reviews: bool = True,
    with_submodule: bool = False,
) -> dict[str, Any]:
    codex_home = tmp_path / "codex"
    write_rollout(codex_home, ["gpt-5.6-sol"])
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CODEX_THREAD_ID", THREAD_ID)
    repo = tmp_path / "repo"
    commit = make_repo(repo, tracked_reviews=tracked_reviews)
    if with_submodule:
        submodule_source = tmp_path / "submodule-source"
        make_repo(submodule_source, tracked_reviews=False)
        git(repo, "-c", "protocol.file.allow=always", "submodule", "add", str(submodule_source), "vendor")
        git(repo, "commit", "-am", "add submodule")
        commit = git(repo, "rev-parse", "HEAD")
    result = workspace.create(
        argparse.Namespace(
            repo=str(repo),
            pr_number=4,
            commit=commit,
            head_branch="fix/herdr-session-cwd",
            model_name=None,
            temp_root=str(tmp_path / "sessions"),
        )
    )
    return {"result": result, "codex_home": codex_home, "repo": repo}


@pytest.fixture
def created_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    return create_session(tmp_path, monkeypatch)


def test_first_session_wins_same_destination(
    created_session: dict[str, Any],
) -> None:
    first = created_session["result"]
    repo = created_session["repo"]
    commit = git(repo, "rev-parse", "HEAD")
    second = workspace.create(
        argparse.Namespace(
            repo=str(repo),
            pr_number=4,
            commit=commit,
            head_branch="fix/herdr-session-cwd",
            model_name=None,
            temp_root=str(Path(first["state_file"]).parents[1]),
        )
    )
    Path(first["draft"]).write_text("first review\n", encoding="utf-8")
    Path(second["draft"]).write_text("second review\n", encoding="utf-8")

    workspace.save(argparse.Namespace(state=first["state_file"]))
    with pytest.raises(workspace.WorkspaceError):
        workspace.save(argparse.Namespace(state=second["state_file"]))

    destination = repo / first["destination"]
    assert destination.read_text(encoding="utf-8") == "first review\n"


def test_save_rejects_changed_runtime_model(created_session: dict[str, Any]) -> None:
    result = created_session["result"]
    codex_home = created_session["codex_home"]
    Path(result["draft"]).write_text("review\n", encoding="utf-8")
    write_rollout(codex_home, ["gpt-5.6-sol", "gpt-5"])

    with pytest.raises(workspace.WorkspaceError):
        workspace.save(argparse.Namespace(state=result["state_file"]))


def test_save_waits_for_repository_review_lock(
    created_session: dict[str, Any],
) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    Path(result["draft"]).write_text("review\n", encoding="utf-8")
    destination = repo / result["destination"]

    with workspace.review_save_lock(repo):
        process = subprocess.Popen(
            [sys.executable, str(SCRIPT), "save", "--state", result["state_file"]],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=os.environ.copy(),
        )
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=1)
        assert not destination.exists()

    stdout, stderr = process.communicate(timeout=POST_LOCK_TIMEOUT)
    assert process.returncode == 0, stderr
    assert json.loads(stdout)["destination"] == str(destination)
    assert destination.read_text(encoding="utf-8") == "review\n"


def saved_session(session: dict[str, Any], body: str = "review\n") -> dict[str, str]:
    result = session["result"]
    Path(result["draft"]).write_text(body, encoding="utf-8")
    return workspace.save(argparse.Namespace(state=result["state_file"]))


def test_cleanup_refuses_before_save(created_session: dict[str, Any]) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    session_dir = Path(result["state_file"]).parent
    Path(result["draft"]).write_text("review\n", encoding="utf-8")

    with pytest.raises(workspace.WorkspaceError):
        workspace.cleanup(argparse.Namespace(state=result["state_file"]))

    assert session_dir.is_dir()
    assert Path(result["worktree"]).is_dir()
    assert result["worktree"] in git(repo, "worktree", "list")
    assert not (repo / result["destination"]).exists()


def test_cleanup_refuses_when_destination_diverges_from_draft(
    created_session: dict[str, Any],
) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    session_dir = Path(result["state_file"]).parent
    saved = saved_session(created_session)
    Path(saved["destination"]).write_text("hand edited\n", encoding="utf-8")

    with pytest.raises(workspace.WorkspaceError):
        workspace.cleanup(argparse.Namespace(state=result["state_file"]))

    assert session_dir.is_dir()
    assert result["worktree"] in git(repo, "worktree", "list")
    assert Path(saved["destination"]).read_text(encoding="utf-8") == "hand edited\n"


def test_cleanup_keeps_other_worktrees_and_main_checkout(tmp_path: Path, created_session: dict[str, Any]) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    other = tmp_path / "unrelated-worktree"
    git(repo, "worktree", "add", "--detach", str(other), "HEAD")
    other_review = repo / "reviews/#4-fix-herdr-session-cwd/gemini-3.6-flash.md"
    other_review.parent.mkdir(parents=True, exist_ok=True)
    other_review.write_text("gemini review\n", encoding="utf-8")
    saved_session(created_session)

    workspace.cleanup(argparse.Namespace(state=result["state_file"]))

    assert other.is_dir()
    assert str(other) in git(repo, "worktree", "list")
    assert (repo / "README.md").read_text(encoding="utf-8") == "fixture\n"
    assert other_review.read_text(encoding="utf-8") == "gemini review\n"


def test_cleanup_waits_for_repository_review_lock(
    created_session: dict[str, Any],
) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    session_dir = Path(result["state_file"]).parent
    saved_session(created_session)

    with workspace.review_save_lock(repo):
        process = subprocess.Popen(
            [sys.executable, str(SCRIPT), "cleanup", "--state", result["state_file"]],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=os.environ.copy(),
        )
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=1)
        assert session_dir.is_dir()

    stdout, stderr = process.communicate(timeout=POST_LOCK_TIMEOUT)
    assert process.returncode == 0, stderr
    assert json.loads(stdout)["session_dir"] == str(session_dir)
    assert not session_dir.exists()


def test_cleanup_can_explicitly_preserve_unowned_pinned_review_ref(created_session: dict[str, Any]) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/pr-review/4", commit)
    saved_session(created_session)

    workspace.cleanup(argparse.Namespace(state=result["state_file"], preserve_unowned_ref=True))

    assert git(repo, "rev-parse", "refs/pr-review/4") == commit
    assert not Path(result["worktree"]).exists()


def test_cleanup_keeps_ref_repinned_by_another_session(created_session: dict[str, Any]) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    first_commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/pr-review/4", first_commit)
    (repo / "README.md").write_text("updated head\n", encoding="utf-8")
    git(repo, "commit", "-am", "updated head")
    new_commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/pr-review/4", new_commit)
    saved_session(created_session)

    workspace.cleanup(argparse.Namespace(state=result["state_file"]))

    assert git(repo, "rev-parse", "refs/pr-review/4") == new_commit
    assert not Path(result["state_file"]).exists()
    assert result["worktree"] not in git(repo, "worktree", "list")


def test_cleanup_preserves_ref_changed_during_delete(
    created_session: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    original_commit = git(repo, "rev-parse", "HEAD")
    (repo / "README.md").write_text("new head\n", encoding="utf-8")
    git(repo, "commit", "-am", "new head")
    new_commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/pr-review/4", original_commit)
    saved_session(created_session)
    original_git = workspace.git

    def repin_before_delete(path: Path, *args: str, binary: bool = False) -> str | bytes:
        if args[:2] == ("update-ref", "-d"):
            git(repo, "update-ref", "refs/pr-review/4", new_commit)
        return original_git(path, *args, binary=binary)

    monkeypatch.setattr(workspace, "git", repin_before_delete)
    workspace.cleanup(argparse.Namespace(state=result["state_file"]))

    assert git(repo, "rev-parse", "refs/pr-review/4") == new_commit
    assert not Path(result["state_file"]).exists()


def test_cleanup_removes_only_own_pr_review_ref(created_session: dict[str, Any]) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    commit = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/pr-review/4", commit)
    git(repo, "update-ref", "refs/pr-review/77", commit)
    saved_session(created_session)

    workspace.cleanup(argparse.Namespace(state=result["state_file"]))

    assert git(repo, "for-each-ref", "--format=%(refname)", "refs/pr-review") == "refs/pr-review/77"
    assert git(repo, "rev-parse", "--verify", "refs/heads/main")


@pytest.mark.parametrize(
    "problem",
    [
        "copied-state",
        "unknown-session-entry",
        "unknown-backup-entry",
        "untracked-worktree",
        "ignored-worktree",
    ],
)
def test_reap_check_rejects_unverified_session_without_removing_data(
    tmp_path: Path,
    created_session: dict[str, Any],
    problem: str,
) -> None:
    result = created_session["result"]
    repo = created_session["repo"]
    state_file = Path(result["state_file"])
    session_dir = state_file.parent
    backup_dir = Path(result["backup_dir"])
    worktree = Path(result["worktree"])
    saved = saved_session(created_session)

    if problem == "copied-state":
        copied_session = session_dir.parent / "pr-review-4-abcdefgh"
        copied_session.mkdir()
        copied_state = copied_session / "session.json"
        copied_state.write_bytes(state_file.read_bytes())
        state_file = copied_state
    elif problem == "unknown-session-entry":
        (session_dir / "operator-note.txt").write_text("keep me\n", encoding="utf-8")
    elif problem == "unknown-backup-entry":
        (backup_dir / "operator-note.txt").write_text("keep me\n", encoding="utf-8")
    elif problem == "untracked-worktree":
        (worktree / "untracked.txt").write_text("keep me\n", encoding="utf-8")
    else:
        excludes = tmp_path / "git-excludes"
        excludes.write_text("build/\n", encoding="utf-8")
        git(worktree, "config", "core.excludesFile", str(excludes))
        build = worktree / "build"
        build.mkdir()
        (build / "artifact.log").write_text("keep me\n", encoding="utf-8")

    with pytest.raises(workspace.WorkspaceError):
        workspace.check_reap_candidate(argparse.Namespace(state=str(state_file)))

    assert Path(saved["destination"]).exists()
    assert repo.is_dir()
    assert state_file.exists()
    assert session_dir.exists()
    assert worktree.exists()


@pytest.mark.parametrize("index_flag", ["--skip-worktree", "--assume-unchanged"])
def test_reap_check_rejects_flagged_modified_tracked_files(
    created_session: dict[str, Any],
    index_flag: str,
) -> None:
    result = created_session["result"]
    worktree = Path(result["worktree"])
    saved_session(created_session)
    tracked_file = worktree / "README.md"

    git(worktree, "update-index", index_flag, "README.md")
    tracked_file.write_text("unsaved local work\n", encoding="utf-8")
    assert git(worktree, "status", "--porcelain", "--untracked-files=all") == ""
    assert git(worktree, "ls-files", "--others").strip() == ""

    with pytest.raises(workspace.WorkspaceError):
        workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"]))

    assert tracked_file.read_text(encoding="utf-8") == "unsaved local work\n"
    assert worktree.is_dir()


@pytest.mark.parametrize("problem", ["ignored", "--skip-worktree"])
def test_reap_check_rejects_ignored_or_flagged_files_inside_initialized_submodule(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    repo = tmp_path / "repo-with-submodule"
    make_repo(repo, tracked_reviews=False)
    submodule_source = tmp_path / "submodule-source"
    make_repo(submodule_source, tracked_reviews=False)
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", str(submodule_source), "vendor")
    git(repo, "commit", "-am", "add submodule")
    commit = git(repo, "rev-parse", "HEAD")
    result = workspace.create(
        argparse.Namespace(
            repo=str(repo),
            pr_number=4,
            commit=commit,
            head_branch="fix/submodule",
            model_name="gpt-5.6-sol",
            temp_root=str(tmp_path / "sessions"),
        )
    )
    worktree = Path(result["worktree"])
    git(worktree, "-c", "protocol.file.allow=always", "submodule", "update", "--init")
    submodule = worktree / "vendor"
    artifact = submodule / "ignored-build" / "result.bin"
    tracked_file = submodule / "README.md"
    if problem == "ignored":
        ignored = tmp_path / "submodule-excludes"
        ignored.write_text("ignored-build/\n", encoding="utf-8")
        git(submodule, "config", "core.excludesFile", str(ignored))
        artifact.parent.mkdir()
        artifact.write_bytes(b"keep me")
    else:
        git(submodule, "update-index", problem, "README.md")
        tracked_file.write_text("unsaved submodule work\n", encoding="utf-8")
        assert git(submodule, "status", "--porcelain", "--untracked-files=all") == ""
    saved_session({"result": result})

    with pytest.raises(workspace.WorkspaceError):
        workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"]))

    if problem == "ignored":
        assert artifact.is_file()
    else:
        assert tracked_file.read_text(encoding="utf-8") == "unsaved submodule work\n"
    assert worktree.is_dir()


def test_reap_check_rejects_files_inside_uninitialized_submodule(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = create_session(tmp_path, monkeypatch, with_submodule=True)
    result = session["result"]
    session_dir = Path(result["state_file"]).parent
    worktree = Path(result["worktree"])
    saved_session(session)
    assert workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"])) == {"status": "eligible"}
    hidden = worktree / "vendor" / "hidden.txt"
    hidden.write_text("keep me\n", encoding="utf-8")
    assert git(worktree, "status", "--porcelain", "--untracked-files=all") == ""

    with pytest.raises(workspace.WorkspaceError):
        workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"]))

    assert hidden.read_text(encoding="utf-8") == "keep me\n"
    assert session_dir.is_dir()
    assert worktree.is_dir()


def test_reap_check_rejects_files_inside_nested_uninitialized_submodule(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nested_source = tmp_path / "nested-source"
    make_repo(nested_source, tracked_reviews=False)
    session = create_session(tmp_path, monkeypatch, with_submodule=True)
    repo = session["repo"]
    submodule_source = tmp_path / "submodule-source"
    git(submodule_source, "-c", "protocol.file.allow=always", "submodule", "add", str(nested_source), "nested")
    git(submodule_source, "commit", "-am", "add nested submodule")
    git(repo, "-c", "protocol.file.allow=always", "submodule", "update", "--remote", "vendor")
    git(repo, "commit", "-am", "bump submodule")
    workspace_root = tmp_path / "nested-sessions"
    result = workspace.create(
        argparse.Namespace(
            repo=str(repo),
            pr_number=4,
            commit=git(repo, "rev-parse", "HEAD"),
            head_branch="fix/nested-submodule",
            model_name=None,
            temp_root=str(workspace_root),
        )
    )
    worktree = Path(result["worktree"])
    git(worktree, "-c", "protocol.file.allow=always", "submodule", "update", "--init", "vendor")
    saved_session({"result": result})
    assert workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"])) == {"status": "eligible"}
    hidden = worktree / "vendor" / "nested" / "hidden.txt"
    hidden.write_text("keep me\n", encoding="utf-8")

    with pytest.raises(workspace.WorkspaceError):
        workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"]))

    assert hidden.read_text(encoding="utf-8") == "keep me\n"


def test_strict_cleanup_parser_requires_explicit_guard_flag() -> None:
    args = workspace.parser().parse_args(["cleanup", "--strict-reap", "--state", "/tmp/session.json"])

    assert args.strict_reap is True


def test_strict_cleanup_refuses_state_changed_after_successful_reap_check(
    created_session: dict[str, Any],
) -> None:
    result = created_session["result"]
    session_dir = Path(result["state_file"]).parent
    saved = saved_session(created_session)
    assert workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"])) == {"status": "eligible"}
    Path(saved["destination"]).write_text("changed after preflight\n", encoding="utf-8")

    with pytest.raises(workspace.WorkspaceError):
        workspace.cleanup(argparse.Namespace(state=result["state_file"], strict_reap=True))

    assert session_dir.is_dir()
    assert Path(result["worktree"]).is_dir()
    assert Path(saved["destination"]).read_text(encoding="utf-8") == "changed after preflight\n"


# --- Issue #547: 候補一覧の JSON（review-findings v1） ---------------------------------------------------------

FINDINGS_MARKDOWN = """- 対象: PR #4 / head {head12} / 2026-10-05
- レビュアー: gpt-5.6-sol（ランタイム: codex）

## Medium

### M-1: 例の指摘【検証済み】

- 位置: `app.py:1`
- 検出時 HEAD: `{head12}`
"""


def findings_document(commit: str, **overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "schema": "review-findings/v1",
        "kind": "candidates",
        "source": "reviewer",
        "pr": {"repository": "usaturn/maatlog-poc", "number": 4},
        "reviewed_head": commit,
        "base": commit,
        "reviewer": {"model": "gpt-5.6-sol", "runtime": "codex", "review_file": "gpt-5.6-sol.md"},
        "skill": {"path": ".agents/skills/pr-review/SKILL.md", "sha256": "0" * 64},
        "timing": {"started_at": "2026-10-05T01:00:00Z", "finished_at": "2026-10-05T01:30:00Z", "seconds": 1800},
        "coverage": {"read": ["PR の差分全体"], "checks": [], "declined": []},
        "findings": [
            {
                "id": "M-1",
                "severity": "Medium",
                "confidence": "verified",
                "title": "例の指摘",
                "locations": ["app.py:1"],
                "detected_head": commit[:12],
                "result_kind": {"value": "maintainability"},
                "pr_relation": {"value": "introduced", "basis": "この PR が入れた"},
                "property": "例の性質",
                "variants": [],
                "statement_sites": [],
            }
        ],
        "unverified_candidates": [],
    }
    value.update(overrides)
    return value


def write_findings_pair(session: dict[str, Any], document: dict[str, Any] | None = None) -> tuple[Path, Path]:
    result = session["result"]
    commit = json.loads(Path(result["state_file"]).read_text(encoding="utf-8"))["commit"]
    draft = Path(result["draft"])
    draft.write_text(FINDINGS_MARKDOWN.format(head12=commit[:12]), encoding="utf-8")
    findings_draft = Path(result["findings_draft"])
    findings_draft.write_text(json.dumps(document or findings_document(commit), ensure_ascii=False), encoding="utf-8")
    return draft, findings_draft


def findings_destination(session: dict[str, Any]) -> Path:
    result = session["result"]
    commit = json.loads(Path(result["state_file"]).read_text(encoding="utf-8"))["commit"]
    return session["repo"] / f"reviews/#4-fix-herdr-session-cwd/findings/gpt-5.6-sol-{commit[:12]}.json"


def test_save_with_findings_restores_the_candidates_when_the_review_copy_fails(
    created_session: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    result = created_session["result"]
    write_findings_pair(created_session)
    previous = findings_destination(created_session)
    previous.parent.mkdir(parents=True)
    previous.write_text('{"old": true}\n', encoding="utf-8")
    real_copy = workspace.atomic_copy

    def failing_copy(source: Path, destination: Path) -> None:
        if destination.suffix == ".md":
            raise OSError("disk full")
        real_copy(source, destination)

    monkeypatch.setattr(workspace, "atomic_copy", failing_copy)

    with pytest.raises(OSError):
        workspace.save(argparse.Namespace(state=result["state_file"], findings=True))

    assert previous.read_text(encoding="utf-8") == '{"old": true}\n'


def test_save_without_findings_removes_the_stale_candidates_of_the_same_head(
    created_session: dict[str, Any],
) -> None:
    # 最終レビュー I-2: 同じ HEAD を Markdown だけで保存し直したとき、古い候補一覧を review-verify に読ませない
    result = created_session["result"]
    stale = findings_destination(created_session)
    stale.parent.mkdir(parents=True)
    stale.write_text('{"old": true}\n', encoding="utf-8")
    other = stale.with_name("other-model-000000000000.json")
    other.write_text("{}\n", encoding="utf-8")
    Path(result["draft"]).write_text("review\n", encoding="utf-8")

    saved = workspace.save(argparse.Namespace(state=result["state_file"]))

    assert Path(saved["destination"]).read_text(encoding="utf-8") == "review\n"
    assert not stale.exists()
    assert other.exists()
    assert saved["removed_stale_findings"] == str(stale)


# Issue #483: 保存先を親の reviews/<owner>/<repo>/ にする呼び方（create --target、state version 7）

TARGET_REPOSITORY = "usaturn/wabun-rst-ulint"
TARGET_MODEL = "gpt-5.6-sol"


def make_parent(path: Path, *, ignore_reviews: bool = True) -> Path:
    path.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(path)], check=True, capture_output=True)
    git(path, "config", "user.name", "Test User")
    git(path, "config", "user.email", "test@example.com")
    (path / ".gitignore").write_text("/reviews/\n" if ignore_reviews else "/build/\n", encoding="utf-8")
    git(path, "add", ".gitignore")
    git(path, "commit", "-m", "parent")
    git(path, "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git")
    return path.resolve()


def make_remote(
    tmp_path: Path, *, name: str = "remote", number: int = 3, branch: str = "hogehoge"
) -> tuple[Path, str]:
    """bare remote に main と head ブランチを置き、refs/pull/<number>/head を head に向ける。"""
    work = tmp_path / f"{name}-work"
    work.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(work)], check=True, capture_output=True)
    git(work, "config", "user.name", "Test User")
    git(work, "config", "user.email", "test@example.com")
    (work / "README.md").write_text(f"{name}\n", encoding="utf-8")
    git(work, "add", "README.md")
    git(work, "commit", "-m", "base")
    git(work, "switch", "-c", branch)
    (work / "change.txt").write_text("change\n", encoding="utf-8")
    git(work, "add", "change.txt")
    git(work, "commit", "-m", "change")
    remote = tmp_path / f"{name}.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
    git(work, "push", "-q", str(remote), "main", branch, f"{branch}:refs/pull/{number}/head")
    return remote.resolve(), git(work, "rev-parse", "HEAD")


def redirect(monkeypatch: pytest.MonkeyPatch, remote: Path, repository: str) -> None:
    """GitHub の URL の fetch・clone をローカルの bare remote へ向ける（URL の文字列は変えない）。"""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{remote.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"https://github.com/{repository}.git")

    def live_head(_repository: str, number: int) -> str:
        return git(remote, "rev-parse", f"refs/pull/{number}/head")

    monkeypatch.setattr(workspace, "current_pr_head", live_head, raising=False)


def target_json(
    parent: Path,
    head_sha: str,
    *,
    repository: str = TARGET_REPOSITORY,
    number: int = 3,
    head_ref: str = "hogehoge",
    target_root: Path | None = None,
) -> str:
    return json.dumps(
        {
            "parent_root": str(parent),
            "repository": repository,
            "number": number,
            "url": f"https://github.com/{repository}/pull/{number}",
            "head_ref": head_ref,
            "head_sha": head_sha,
            "head_repository": repository,
            "base_ref": "main",
            "state": "open",
            "clone_url": f"https://github.com/{repository}.git",
            "review_dir": str(parent / "reviews" / repository / f"#{number}-{head_ref}"),
            "target_root": str(target_root) if target_root is not None else None,
        }
    )


def create_target_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    repository: str = TARGET_REPOSITORY,
    remote_name: str = "remote",
    target_root: Path | None = None,
    head_sha: str | None = None,
) -> dict[str, Any]:
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    parent = tmp_path / "parent"
    if not parent.exists():
        make_parent(parent)
    remote = tmp_path / f"{remote_name}.git"
    if remote.exists():
        head = git(remote, "rev-parse", "refs/pull/3/head")
    else:
        remote, head = make_remote(tmp_path, name=remote_name)
    redirect(monkeypatch, remote, repository)
    result = workspace.create(
        argparse.Namespace(
            target=target_json(parent.resolve(), head_sha or head, repository=repository, target_root=target_root),
            model_name=TARGET_MODEL,
            temp_root=str(tmp_path / "sessions"),
        )
    )
    return {"result": result, "parent": parent.resolve(), "head": head, "remote": remote}


def test_target_create_keeps_repositories_apart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = create_target_session(tmp_path, monkeypatch, repository="usaturn/a", remote_name="a")
    Path(first["result"]["draft"]).write_text("a\n", encoding="utf-8")
    first_saved = workspace.save(argparse.Namespace(state=first["result"]["state_file"]))
    second = create_target_session(tmp_path, monkeypatch, repository="usaturn/b", remote_name="b")
    Path(second["result"]["draft"]).write_text("b\n", encoding="utf-8")
    second_saved = workspace.save(argparse.Namespace(state=second["result"]["state_file"]))

    assert second["result"]["previous_review"] is None
    assert Path(first_saved["destination"]).read_text(encoding="utf-8") == "a\n"
    assert Path(second_saved["destination"]).read_text(encoding="utf-8") == "b\n"
    assert "/reviews/usaturn/a/#3-hogehoge/" in first_saved["destination"]
    assert "/reviews/usaturn/b/#3-hogehoge/" in second_saved["destination"]


def test_target_update_reads_previous_review_and_cleanup_removes_clone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = create_target_session(tmp_path, monkeypatch)
    Path(first["result"]["draft"]).write_text("first\n", encoding="utf-8")
    saved = workspace.save(argparse.Namespace(state=first["result"]["state_file"]))
    first_session = Path(first["result"]["state_file"]).parent
    workspace.cleanup(argparse.Namespace(state=first["result"]["state_file"]))

    assert not first_session.exists()
    assert Path(saved["destination"]).read_text(encoding="utf-8") == "first\n"

    second = create_target_session(tmp_path, monkeypatch)
    previous = second["result"]["previous_review"]
    assert previous is not None
    assert Path(previous).read_text(encoding="utf-8") == "first\n"


def test_target_cleanup_waits_for_parent_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = create_target_session(tmp_path, monkeypatch)
    result = session["result"]
    session_dir = Path(result["state_file"]).parent
    Path(result["draft"]).write_text("review\n", encoding="utf-8")
    workspace.save(argparse.Namespace(state=result["state_file"]))

    with workspace.review_save_lock(session["parent"]):
        process = subprocess.Popen(
            [sys.executable, str(SCRIPT), "cleanup", "--state", result["state_file"]],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=os.environ.copy(),
        )
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=1)
        assert session_dir.is_dir()

    stdout, stderr = process.communicate(timeout=POST_LOCK_TIMEOUT)
    assert process.returncode == 0, stderr
    assert json.loads(stdout)["session_dir"] == str(session_dir)
    assert not session_dir.exists()


def test_target_reap_check_rejects_extra_files_in_clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = create_target_session(tmp_path, monkeypatch)
    result = session["result"]
    Path(result["draft"]).write_text("review\n", encoding="utf-8")
    workspace.save(argparse.Namespace(state=result["state_file"]))
    (Path(result["state_file"]).parent / "repo" / "notes.txt").write_text("keep\n", encoding="utf-8")

    with pytest.raises(workspace.WorkspaceError):
        workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"]))


def local_commit_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path, str]:
    parent = make_parent(tmp_path / "parent")
    remote, head = make_remote(tmp_path)
    redirect(monkeypatch, remote, TARGET_REPOSITORY)
    source = tmp_path / "remote-work"
    git(source, "remote", "add", "origin", f"https://github.com/{TARGET_REPOSITORY}.git")
    (source / "local.txt").write_text("not pushed\n", encoding="utf-8")
    git(source, "add", "local.txt")
    git(source, "commit", "-m", "local-only change")
    commit = git(source, "rev-parse", "HEAD")
    absent = subprocess.run(["git", "-C", str(remote), "cat-file", "-e", commit], capture_output=True)
    assert absent.returncode != 0
    args = argparse.Namespace(
        target=target_json(parent, head),
        model_name=TARGET_MODEL,
        temp_root=str(tmp_path / "sessions"),
        review_commit=commit,
        source_root=str(source),
    )
    return {"args": args, "parent": parent, "head": head, "remote": remote}, source, commit


def test_target_commit_save_and_cleanup_keep_head_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session, source, commit = local_commit_target(tmp_path, monkeypatch)
    directory = session["parent"] / f"reviews/{TARGET_REPOSITORY}/#3-hogehoge"
    directory.mkdir(parents=True)
    head_review = directory / f"{TARGET_MODEL}.md"
    head_review.write_text("live head review\n", encoding="utf-8")
    result = workspace.create(session["args"])
    document = findings_document(commit, pr={"repository": TARGET_REPOSITORY, "number": 3})
    document["reviewer"]["review_file"] = Path(result["destination"]).name
    Path(result["draft"]).write_text(FINDINGS_MARKDOWN.format(head12=commit[:12]), encoding="utf-8")
    Path(result["findings_draft"]).write_text(json.dumps(document), encoding="utf-8")
    saved = workspace.save(argparse.Namespace(state=result["state_file"], findings=True))
    assert Path(saved["destination"]).name == document["reviewer"]["review_file"]
    assert workspace.check_reap_candidate(argparse.Namespace(state=result["state_file"])) == {"status": "eligible"}
    workspace.cleanup(argparse.Namespace(state=result["state_file"], strict_reap=True))
    assert head_review.read_text(encoding="utf-8") == "live head review\n"
    assert not Path(result["state_file"]).parent.exists()
    assert git(source, "rev-parse", "HEAD") == commit
