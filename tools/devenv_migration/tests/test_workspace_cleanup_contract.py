"""定期 cleanup が保護対象を残し、保存済み helper session だけを reaper に渡すことを検証する。

- pr-review-* directory は経過日数・名前だけで削除しない。helper が完全な保存済み session と確認した場合のみ削除する。
- 未保存の session、追加ファイル、dirty/ignored worktree、loose pr-review-* file は残す。
- review-fix-planning.* は、使用中・作成から日が浅い・dirty または判定不能な worktree を含むものを残し、
  それ以外を worktree の登録の解除とともに消す。
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import time
from pathlib import Path

import pytest

from tools.test_support.repos import SubmoduleState, create_owned_worktree, create_parent_repo

pytest_plugins = ("tools.test_support.plugin",)

pytestmark = pytest.mark.usefixtures("outside_codex")

ROOT = Path(__file__).resolve().parents[3]
CLEANUP_SCRIPT = ROOT / ".devcontainer/cleanup-workspace.bash"
HELPER_SCRIPT = ROOT / ".agents/skills/pr-review/scripts/pr_review_workspace.py"
HELPER_SPEC = importlib.util.spec_from_file_location("pr_review_workspace", HELPER_SCRIPT)
assert HELPER_SPEC is not None and HELPER_SPEC.loader is not None
pr_review_workspace = importlib.util.module_from_spec(HELPER_SPEC)
HELPER_SPEC.loader.exec_module(pr_review_workspace)


def _make_old(path: Path, days: float = 2) -> None:
    old = time.time() - days * 24 * 60 * 60
    os.utime(path, (old, old))


def _run_cleanup(env_overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(env_overrides)
    return subprocess.run(
        ["bash", str(CLEANUP_SCRIPT)],
        env=env,
        check=False,
        text=True,
        capture_output=True,
    )


@pytest.fixture
def isolated_root(tmp_path: Path) -> Path:
    root = tmp_path / "tmp-root"
    root.mkdir()
    return root


def _env_for(root: Path, yarn_cache: Path, min_age_days: int = 1) -> dict[str, str]:
    return {
        "AGENT_WORKSPACE_CLEANUP_TMP_ROOT": str(root),
        "AGENT_WORKSPACE_CLEANUP_YARN_CACHE_DIR": str(yarn_cache),
        "AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS": str(min_age_days),
    }


def _init_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("hello\n")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=path, check=True)


def _create_helper_session(
    isolated_root: Path,
    tmp_path: Path,
    *,
    save: bool = True,
    write_draft: bool = True,
    ignored_file: bool = False,
) -> tuple[Path, Path, Path, Path]:
    repo = tmp_path / "helper-main-repo"
    _init_repo(repo)
    if ignored_file:
        (repo / ".gitignore").write_text("ignored.log\n", encoding="utf-8")
        subprocess.run(["git", "add", ".gitignore"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add ignored file rule"], cwd=repo, check=True)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, text=True, capture_output=True
    ).stdout.strip()
    created = pr_review_workspace.create(
        argparse.Namespace(
            repo=str(repo),
            pr_number=999,
            commit=commit,
            head_branch="feature/periodic-cleanup",
            model_name="test-model",
            temp_root=str(isolated_root),
        )
    )
    session_dir = Path(created["state_file"]).parent
    state_file = Path(created["state_file"])
    draft = Path(created["draft"])
    if write_draft:
        draft.write_text("saved review draft\n", encoding="utf-8")
    if save:
        pr_review_workspace.save(argparse.Namespace(state=str(state_file)))
    _make_old(session_dir)
    return repo, session_dir, state_file, draft


def _registered_worktrees(main_repo: Path) -> list[str]:
    completed = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=main_repo,
        check=True,
        text=True,
        capture_output=True,
    )
    return [line.removeprefix("worktree ") for line in completed.stdout.splitlines() if line.startswith("worktree ")]


def _init_submodule_in_worktree(worktree: Path) -> None:
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", "submodule", "update", "--init", "--quiet"],
        cwd=worktree,
        check=True,
    )


def _old_review_fix_planning_worktree(
    isolated_root: Path, tmp_path: Path, name: str, *, submodule: bool = False
) -> tuple[Path, Path, Path]:
    """古い review-fix-planning.<name> の中に、登録済みのクリーンな worktree を作る。"""
    if submodule:
        main_repo = create_parent_repo(tmp_path / f"main-{name}", submodule_state=SubmoduleState.PINNED).root
    else:
        main_repo = tmp_path / f"main-{name}"
        _init_repo(main_repo)
    rfp_dir = isolated_root / f"review-fix-planning.{name}"
    worktree = create_owned_worktree(main_repo, rfp_dir)
    if submodule:
        _init_submodule_in_worktree(worktree)
    _make_old(worktree)
    _make_old(rfp_dir)
    return main_repo, rfp_dir, worktree


def test_installed_cleanup_launcher_reaps_saved_session_and_protects_unknown_files(
    isolated_root: Path, tmp_path: Path
) -> None:
    repo, session_dir, state_file, _ = _create_helper_session(isolated_root, tmp_path)
    unknown_dir = isolated_root / "pr-review-999-session"
    unknown_dir.mkdir()
    unknown_file = unknown_dir / "unique-user-content.txt"
    unknown_file.write_text("keep this directory\n", encoding="utf-8")
    _make_old(unknown_dir)
    loose_file = isolated_root / "pr-review-999-session.env"
    loose_file.write_text("unique loose content\n", encoding="utf-8")
    _make_old(loose_file)

    home = tmp_path / "home-without-agents"
    launcher_dir = home / "bin"
    launcher_dir.mkdir(parents=True)
    launcher = launcher_dir / "cleanup-workspace.bash"
    launcher.symlink_to(CLEANUP_SCRIPT.resolve())
    assert launcher.is_symlink()
    assert launcher.resolve() == CLEANUP_SCRIPT.resolve()
    assert not (home / ".agents").exists()

    env = os.environ.copy()
    env.update(_env_for(isolated_root, tmp_path / "no-yarn-cache"))
    env["HOME"] = str(home)
    dry = subprocess.run(
        [str(launcher)],
        env={**env, "AGENT_WORKSPACE_CLEANUP_DRY_RUN": "1"},
        check=False,
        text=True,
        capture_output=True,
        cwd=tmp_path,
    )

    assert dry.returncode == 0, dry.stderr
    assert session_dir.exists()
    assert state_file.exists()
    assert unknown_file.read_text(encoding="utf-8") == "keep this directory\n"
    assert loose_file.read_text(encoding="utf-8") == "unique loose content\n"

    live = subprocess.run(
        [str(launcher)],
        env=env,
        check=False,
        text=True,
        capture_output=True,
        cwd=tmp_path,
    )

    assert live.returncode == 0, live.stderr
    assert not session_dir.exists()
    assert not state_file.exists()
    assert unknown_file.read_text(encoding="utf-8") == "keep this directory\n"
    assert loose_file.read_text(encoding="utf-8") == "unique loose content\n"
    assert _registered_worktrees(repo) == [str(repo)]


def test_keeps_unsaved_helper_session(isolated_root: Path, tmp_path: Path) -> None:
    _, session_dir, _, draft = _create_helper_session(isolated_root, tmp_path, save=False)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert session_dir.exists()
    assert draft.read_text(encoding="utf-8") == "saved review draft\n"


def test_keeps_saved_session_with_extra_file(isolated_root: Path, tmp_path: Path) -> None:
    _, session_dir, _, _ = _create_helper_session(isolated_root, tmp_path)
    extra = session_dir / "user-notes.txt"
    extra.write_text("unique note\n", encoding="utf-8")
    _make_old(session_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert extra.read_text(encoding="utf-8") == "unique note\n"


def test_keeps_helper_session_with_dirty_worktree(isolated_root: Path, tmp_path: Path) -> None:
    _, session_dir, _, _ = _create_helper_session(isolated_root, tmp_path)
    secret = session_dir / "worktree" / "untracked-secret.txt"
    secret.write_text("retain this\n", encoding="utf-8")
    _make_old(session_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert secret.read_text(encoding="utf-8") == "retain this\n"


def test_keeps_helper_session_with_ignored_worktree_file(isolated_root: Path, tmp_path: Path) -> None:
    _, session_dir, _, _ = _create_helper_session(isolated_root, tmp_path, ignored_file=True)
    ignored = session_dir / "worktree" / "ignored.log"
    ignored.write_text("retain ignored data\n", encoding="utf-8")
    _make_old(session_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert ignored.read_text(encoding="utf-8") == "retain ignored data\n"


def test_keeps_fresh_saved_pr_review_session(isolated_root: Path, tmp_path: Path) -> None:
    """保存済みで回収できる session でも、作成から日が浅ければ回収しない。"""
    _, session_dir, _, _ = _create_helper_session(isolated_root, tmp_path)
    now = time.time()
    os.utime(session_dir, (now, now))

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert session_dir.exists()


def test_keeps_directory_when_git_status_is_unverifiable(isolated_root: Path, tmp_path: Path) -> None:
    """status --porcelain が失敗する worktree は判定不能として残す（--force の前提）。"""
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "Status")
    (worktree / "secret.txt").write_text("uncommitted-secret\n")
    _make_old(rfp_dir)
    git_dir = subprocess.run(
        ["git", "rev-parse", "--absolute-git-dir"],
        cwd=worktree,
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()
    index = Path(git_dir) / "index"
    index.chmod(0o000)

    try:
        result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))
    finally:
        index.chmod(0o644)

    assert result.returncode == 0, result.stderr
    assert (worktree / "secret.txt").exists()
    assert str(worktree) in _registered_worktrees(main_repo)


def test_keeps_directory_with_uncommitted_changes_inside_submodule(isolated_root: Path, tmp_path: Path) -> None:
    """submodule 内の未追跡ファイルは親の porcelain で見え、親の worktree を --force で消さない。"""
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "SubDty", submodule=True)
    (worktree / "public" / "secret.txt").write_text("dirty-in-submodule\n")
    _make_old(rfp_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert (worktree / "public" / "secret.txt").exists()
    assert str(worktree) in _registered_worktrees(main_repo)


def test_keeps_directory_with_uncommitted_changes_in_worktree(isolated_root: Path, tmp_path: Path) -> None:
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "Dirty0")
    (worktree / "untracked.txt").write_text("dirty\n")
    _make_old(rfp_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert (worktree / "untracked.txt").exists()
    assert str(worktree) in _registered_worktrees(main_repo)


@pytest.mark.parametrize("kind", ["review-fix-planning", "pr-review"])
def test_skips_directory_currently_in_use_by_a_process(isolated_root: Path, tmp_path: Path, kind: str) -> None:
    if kind == "pr-review":
        # 保存済みで回収できる session。使用中でなければ回収される
        _, busy, _, _ = _create_helper_session(isolated_root, tmp_path)
        cwd = busy / "review-backup"
    else:
        busy = isolated_root / "review-fix-planning.InUse0"
        busy.mkdir()
        _make_old(busy)
        cwd = busy

    proc = subprocess.Popen(["sleep", "20"], cwd=cwd)
    try:
        time.sleep(0.3)
        result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))
        assert result.returncode == 0, result.stderr
        assert busy.exists()
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_keeps_fresh_review_fix_planning_directory(isolated_root: Path, tmp_path: Path) -> None:
    fresh = isolated_root / "review-fix-planning.Fresh0"
    fresh.mkdir()

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert fresh.exists()


def test_releases_registered_review_fix_planning_worktree(isolated_root: Path, tmp_path: Path) -> None:
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "Wt0001")
    assert str(worktree) in _registered_worktrees(main_repo)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert not rfp_dir.exists()
    assert not worktree.exists()
    assert _registered_worktrees(main_repo) == [str(main_repo)]


def test_dry_run_does_not_remove_review_fix_planning_directory(isolated_root: Path, tmp_path: Path) -> None:
    """dry-run では、ディレクトリも中の登録済み worktree も消さない。"""
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "DryRun")
    env = {**_env_for(isolated_root, tmp_path / "no-yarn-cache"), "AGENT_WORKSPACE_CLEANUP_DRY_RUN": "1"}

    result = _run_cleanup(env)

    assert result.returncode == 0, result.stderr
    assert rfp_dir.exists()
    assert worktree.exists()
    assert str(worktree) in _registered_worktrees(main_repo)


def test_ignores_hyphenated_review_fix_planning_names(isolated_root: Path, tmp_path: Path) -> None:
    hyphen_dir = isolated_root / "review-fix-planning-wt"
    hyphen_dir.mkdir()
    _make_old(hyphen_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert hyphen_dir.exists()
