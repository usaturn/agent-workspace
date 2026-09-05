"""Issue #146 の契約テスト: /tmp/pr-review-* の残骸と yarn キャッシュの定期掃除。

安全条件（Issue #152 共有仕様 §4）を固定する:

- 未コミット変更のある git 作業ツリーは削除しない
- 使用中（プロセスの cwd）と判定できるものは削除しない
- 経過日数のみを削除条件にしない（安全条件との AND）
- 冪等に何度でも実行できる。削除した対象と件数を出力する
- 実行契機を「手動で持ち越さない」（install_beforehand.bash と zshrc.txt から呼ばれる）
- git worktree として登録済みでも、上記の安全条件を満たせば `git worktree remove`
  （--force は使わない）で git 管理と整合させて撤去する。pr-review スキルは
  worktree を自動削除しないため、これをしないと debris の大半が永久に残り続ける
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CLEANUP_SCRIPT = ROOT / ".devcontainer/cleanup-workspace.bash"
INSTALL_SCRIPT = ROOT / ".devcontainer/install_beforehand.bash"
ZSHRC = ROOT / ".devcontainer/zshrc.txt"

TWO_DAYS_SECONDS = 2 * 24 * 60 * 60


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


def test_cleanup_script_exists_and_is_executable() -> None:
    assert CLEANUP_SCRIPT.is_file()
    assert CLEANUP_SCRIPT.stat().st_mode & 0o111


def test_cleanup_script_has_valid_bash_syntax() -> None:
    completed = subprocess.run(
        ["bash", "-n", str(CLEANUP_SCRIPT)],
        check=False,
        text=True,
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_install_beforehand_invokes_cleanup_script() -> None:
    text = INSTALL_SCRIPT.read_text()
    assert "cleanup-workspace.bash" in text


def test_zshrc_invokes_cleanup_periodically_without_manual_action() -> None:
    text = ZSHRC.read_text()
    assert "cleanup-workspace" in text
    # 毎回起動せず間引く（手動での定期実行を要求しない）ことの根拠として、
    # 24 時間 (86400 秒) 相当の間引きロジックが存在することを確認する。
    assert "86400" in text


@pytest.fixture
def isolated_root(tmp_path: Path) -> Path:
    root = tmp_path / "tmp-root"
    root.mkdir()
    return root


def _env_for(root: Path, yarn_cache: Path, min_age_days: int = 1) -> dict[str, str]:
    return {
        "MAATLOG_CLEANUP_TMP_ROOT": str(root),
        "MAATLOG_CLEANUP_YARN_CACHE_DIR": str(yarn_cache),
        "MAATLOG_CLEANUP_MIN_AGE_DAYS": str(min_age_days),
    }


def _init_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("hello\n")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=path, check=True)


def _add_worktree(main_repo: Path, worktree: Path) -> None:
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(worktree)],
        cwd=main_repo,
        check=True,
    )


def _registered_worktrees(main_repo: Path) -> list[str]:
    completed = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=main_repo,
        check=True,
        text=True,
        capture_output=True,
    )
    return [line.removeprefix("worktree ") for line in completed.stdout.splitlines() if line.startswith("worktree ")]


def test_removes_old_pure_debris_directory(isolated_root: Path, tmp_path: Path) -> None:
    debris = isolated_root / "pr-review-999-aaaaaaaa"
    (debris / "review-backup").mkdir(parents=True)
    (debris / "session.json").write_text("{}")
    _make_old(debris)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert not debris.exists()
    assert "removed" in result.stdout
    assert str(debris) in result.stdout


def test_keeps_fresh_debris_directory_younger_than_min_age(isolated_root: Path, tmp_path: Path) -> None:
    fresh = isolated_root / "pr-review-999-bbbbbbbb"
    fresh.mkdir()
    # mtime is "now" (not aged)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert fresh.exists()


def test_removes_orphaned_loose_session_files_when_no_sibling_directory_remains(
    isolated_root: Path, tmp_path: Path
) -> None:
    """PR 番号を共有する pr-review-<PR>-* ディレクトリが他に残っていなければ、
    /tmp 直下の対になる loose なセッション状態ファイルも一緒に片付く。"""
    debris = isolated_root / "pr-review-999-aaaaaaaa"
    debris.mkdir()
    _make_old(debris)
    patch_file = isolated_root / "pr-review-999-diff.patch"
    patch_file.write_text("diff\n")
    env_file = isolated_root / "pr-review-999-session.env"
    env_file.write_text("PR_NUMBER=999\n")

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert not debris.exists()
    assert not patch_file.exists()
    assert not env_file.exists()
    assert "removed orphaned session file" in result.stdout


def test_keeps_loose_session_files_while_a_sibling_directory_remains(isolated_root: Path, tmp_path: Path) -> None:
    """同じ PR 番号の別インスタンスがまだ残っていれば、loose ファイルには触れない
    （他インスタンスがまだ参照しているかもしれないため）。"""
    removable = isolated_root / "pr-review-999-aaaaaaaa"
    removable.mkdir()
    _make_old(removable)
    still_active = isolated_root / "pr-review-999-bbbbbbbb"
    still_active.mkdir()
    # mtime is "now": too young to remove, so this sibling survives the run.
    patch_file = isolated_root / "pr-review-999-diff.patch"
    patch_file.write_text("diff\n")

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert not removable.exists()
    assert still_active.exists()
    assert patch_file.exists()


def test_releases_registered_clean_old_worktree_via_git_worktree_remove(isolated_root: Path, tmp_path: Path) -> None:
    """登録済み・クリーン・古い worktree は git worktree remove で撤去され、
    親ディレクトリごと削除される（#146 フォローアップ: 根本原因への対応）。"""
    main_repo = tmp_path / "main-repo"
    _init_repo(main_repo)

    review_dir = isolated_root / "pr-review-999-cccccccc"
    review_dir.mkdir()
    worktree = review_dir / "worktree"
    _add_worktree(main_repo, worktree)
    _make_old(review_dir)
    _make_old(worktree)

    assert str(worktree) in _registered_worktrees(main_repo)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert "released registered worktree via git worktree remove" in result.stdout
    assert not review_dir.exists()
    assert not worktree.exists()
    # 元のリポジトリ自体は無傷で、worktree の登録だけが正しく外れている。
    assert main_repo.exists()
    assert str(worktree) not in _registered_worktrees(main_repo)
    assert _registered_worktrees(main_repo) == [str(main_repo)]


def test_dry_run_does_not_release_registered_worktree(isolated_root: Path, tmp_path: Path) -> None:
    """dry-run では git worktree remove を実行しない（稼働中の他レビューを壊さないための確認手段）。"""
    main_repo = tmp_path / "main-repo-dry"
    _init_repo(main_repo)

    review_dir = isolated_root / "pr-review-999-dryrun0"
    review_dir.mkdir()
    worktree = review_dir / "worktree"
    _add_worktree(main_repo, worktree)
    _make_old(review_dir)
    _make_old(worktree)

    env = _env_for(isolated_root, tmp_path / "no-yarn-cache")
    env["MAATLOG_CLEANUP_DRY_RUN"] = "1"
    result = _run_cleanup(env)

    assert result.returncode == 0, result.stderr
    assert "would run: git worktree remove" in result.stdout
    assert review_dir.exists()
    assert worktree.exists()
    assert str(worktree) in _registered_worktrees(main_repo)


def test_keeps_directory_with_uncommitted_changes_in_worktree(isolated_root: Path, tmp_path: Path) -> None:
    main_repo = tmp_path / "main-repo-dirty"
    _init_repo(main_repo)

    review_dir = isolated_root / "pr-review-999-dddddddd"
    review_dir.mkdir()
    worktree = review_dir / "worktree"
    _add_worktree(main_repo, worktree)
    (worktree / "untracked.txt").write_text("dirty\n")
    _make_old(review_dir)
    _make_old(worktree)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert review_dir.exists()
    assert worktree.exists()
    # git 自身も未コミット変更のある worktree の remove を拒否する（二重の安全弁）。
    assert str(worktree) in _registered_worktrees(main_repo)


def test_skips_directory_currently_in_use_by_a_process(isolated_root: Path, tmp_path: Path) -> None:
    busy = isolated_root / "pr-review-999-eeeeeeee"
    busy.mkdir()
    _make_old(busy)

    proc = subprocess.Popen(["sleep", "20"], cwd=busy)
    try:
        time.sleep(0.3)
        result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))
        assert result.returncode == 0, result.stderr
        assert busy.exists(), "directory in use by a live process must not be removed"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_cleanup_is_idempotent(isolated_root: Path, tmp_path: Path) -> None:
    debris = isolated_root / "pr-review-999-ffffffff"
    debris.mkdir()
    _make_old(debris)
    env = _env_for(isolated_root, tmp_path / "no-yarn-cache")

    first = _run_cleanup(env)
    assert first.returncode == 0
    assert not debris.exists()

    second = _run_cleanup(env)
    assert second.returncode == 0
    assert "removed=0" in second.stdout


def test_removes_yarn_cache_when_present(isolated_root: Path, tmp_path: Path) -> None:
    yarn_cache = tmp_path / "cache" / "yarn"
    yarn_cache.mkdir(parents=True)
    (yarn_cache / "some-package.tgz").write_bytes(b"x" * 1024)

    result = _run_cleanup(_env_for(isolated_root, yarn_cache))

    assert result.returncode == 0, result.stderr
    assert not yarn_cache.exists()
    assert "yarn cache" in result.stdout.lower()


def test_dry_run_reports_without_deleting(isolated_root: Path, tmp_path: Path) -> None:
    debris = isolated_root / "pr-review-999-99999999"
    debris.mkdir()
    _make_old(debris)
    yarn_cache = tmp_path / "cache" / "yarn"
    yarn_cache.mkdir(parents=True)
    (yarn_cache / "pkg.tgz").write_bytes(b"x")

    env = _env_for(isolated_root, yarn_cache)
    env["MAATLOG_CLEANUP_DRY_RUN"] = "1"
    result = _run_cleanup(env)

    assert result.returncode == 0, result.stderr
    assert debris.exists()
    assert yarn_cache.exists()
    assert "would remove" in result.stdout


def test_yarn_cache_absent_is_a_no_op(isolated_root: Path, tmp_path: Path) -> None:
    yarn_cache = tmp_path / "cache" / "does-not-exist"

    result = _run_cleanup(_env_for(isolated_root, yarn_cache))

    assert result.returncode == 0, result.stderr
    assert not yarn_cache.exists()
