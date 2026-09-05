"""Issue #146 の契約テスト: /tmp/pr-review-* の残骸と yarn キャッシュの定期掃除。

安全条件（Issue #152 共有仕様 §4）を固定する:

- git worktree として登録済みの作業ツリーは削除しない
- 未コミット変更のある git 作業ツリーは削除しない
- 使用中（プロセスの cwd）と判定できるものは削除しない
- 経過日数のみを削除条件にしない（安全条件との AND）
- 冪等に何度でも実行できる。削除した対象と件数を出力する
- 実行契機を「手動で持ち越さない」（install_beforehand.bash と zshrc.txt から呼ばれる）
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


def test_keeps_directory_with_registered_git_worktree(isolated_root: Path, tmp_path: Path) -> None:
    main_repo = tmp_path / "main-repo"
    main_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=main_repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=main_repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=main_repo, check=True)
    (main_repo / "README.md").write_text("hello\n")
    subprocess.run(["git", "add", "README.md"], cwd=main_repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=main_repo, check=True)

    review_dir = isolated_root / "pr-review-999-cccccccc"
    review_dir.mkdir()
    worktree = review_dir / "worktree"
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(worktree)],
        cwd=main_repo,
        check=True,
    )
    _make_old(review_dir)
    _make_old(worktree)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert review_dir.exists()
    assert worktree.exists()


def test_keeps_directory_with_uncommitted_changes_in_worktree(isolated_root: Path, tmp_path: Path) -> None:
    main_repo = tmp_path / "main-repo-dirty"
    main_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=main_repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=main_repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=main_repo, check=True)
    (main_repo / "README.md").write_text("hello\n")
    subprocess.run(["git", "add", "README.md"], cwd=main_repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=main_repo, check=True)

    review_dir = isolated_root / "pr-review-999-dddddddd"
    review_dir.mkdir()
    worktree = review_dir / "worktree"
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(worktree)],
        cwd=main_repo,
        check=True,
    )
    (worktree / "untracked.txt").write_text("dirty\n")
    _make_old(review_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert review_dir.exists()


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
