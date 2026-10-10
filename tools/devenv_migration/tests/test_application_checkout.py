"""install_beforehand.bash の public checkout 検査のテスト（#375）。

親リポジトリにアプリ用 project が無くても Dev Container 初期化を進められるよう、
`prepare_public_checkout()` が `public/` submodule を安全に検査・初期化することを
`tools.test_support` の共有 fixture（`public` submodule を持つ親 checkout）で固定する。

実 HOME や実 credential は fixture に使わず、tmp_path 上の共有 fixture と
一時 HOME / GIT_CONFIG_GLOBAL だけで検証する。実 installer は起動しない。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.test_support.repos import SubmoduleState, create_parent_repo

ROOT = Path(__file__).resolve().parents[3]
INSTALL_SCRIPT = ROOT / ".devcontainer" / "install_beforehand.bash"
GIT_REAL = shutil.which("git") or "/usr/bin/git"


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-c",
            "protocol.file.allow=always",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def make_submodule_fixture(tmp_path: Path, state: SubmoduleState = SubmoduleState.PINNED) -> tuple[Path, Path]:
    """`public` submodule を持つ共有 fixture の親 checkout と一時 HOME を tmp_path に作る。"""
    root = create_parent_repo(tmp_path / "repos", submodule_state=state).root
    home = tmp_path / "home"
    home.mkdir()
    return root, home


def run_checkout_guard(
    root: Path,
    text: str,
    home: Path,
    *,
    stub_dir: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """スクリプトから `prepare_public_checkout()` だけを取り出して実行する。"""
    match = re.search(r"(?ms)^prepare_public_checkout\(\) \{\n.*?^\}", text)
    assert match is not None, "prepare_public_checkout() not found in install_beforehand.bash"
    shell = "\n".join(
        [
            "set -u",
            'WORKSPACE_ROOT="$1"',
            'fail() { printf "ERROR: %s\\n" "$*" >&2; exit 1; }',
            'warn() { printf "WARN: %s\\n" "$*" >&2; }',
            match.group(),
            "prepare_public_checkout",
        ]
    )
    env = {
        **os.environ,
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(home / "gitconfig"),
        "GIT_ALLOW_PROTOCOL": "file",
    }
    if stub_dir is not None:
        env["PATH"] = f"{stub_dir}:{os.environ['PATH']}"
    return subprocess.run(
        ["bash", "-c", shell, "guard", str(root.resolve())],
        env=env,
        capture_output=True,
        text=True,
    )


def write_git_status_stub(stub_dir: Path) -> None:
    """`status` だけを失敗させる git stub を置く。"""
    stub_dir.mkdir()
    stub = stub_dir / "git"
    stub.write_text(
        "#!/bin/bash\n"
        'for arg in "$@"; do\n'
        '    if [ "$arg" = "status" ]; then\n'
        '        echo "injected git status failure" >&2\n'
        "        exit 1\n"
        "    fi\n"
        "done\n"
        f'exec "{GIT_REAL}" "$@"\n'
    )
    stub.chmod(0o755)


def test_initialized_clean_public_passes(tmp_path: Path) -> None:
    root, home = make_submodule_fixture(tmp_path)
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home)
    assert result.returncode == 0, result.stderr


def test_deinitialized_empty_public_is_reinitialized(tmp_path: Path) -> None:
    root, home = make_submodule_fixture(tmp_path)
    git(root, "submodule", "deinit", "-f", "public")
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home)
    assert result.returncode == 0, result.stderr
    assert (root / "public" / ".git").exists()
    assert git(root / "public", "status", "--porcelain") == ""


def test_nonempty_uninitialized_public_is_preserved(tmp_path: Path) -> None:
    root, home = make_submodule_fixture(tmp_path)
    git(root, "submodule", "deinit", "-f", "public")
    (root / "public" / "keep.txt").write_text("keep\n")
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home)
    assert result.returncode != 0
    assert (root / "public" / "keep.txt").read_text() == "keep\n"
    assert "ERROR:" in result.stderr


def test_dirty_public_fails_without_touching(tmp_path: Path) -> None:
    root, home = make_submodule_fixture(tmp_path)
    (root / "public" / "local.txt").write_text("local\n")
    head_before = git(root / "public", "rev-parse", "HEAD")
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home)
    assert result.returncode != 0
    assert "uncommitted changes" in result.stderr
    assert (root / "public" / "local.txt").read_text() == "local\n"
    assert git(root / "public", "rev-parse", "HEAD") == head_before


def test_clean_advanced_public_is_untouched(tmp_path: Path) -> None:
    root, home = make_submodule_fixture(tmp_path, SubmoduleState.DIVERGED)
    advanced = git(root / "public", "rev-parse", "HEAD")
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home)
    assert result.returncode == 0, result.stderr
    assert "WARN:" in result.stderr
    assert git(root / "public", "rev-parse", "HEAD") == advanced


def test_git_status_failure_stops(tmp_path: Path) -> None:
    root, home = make_submodule_fixture(tmp_path)
    write_git_status_stub(tmp_path / "stubbin")
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home, stub_dir=tmp_path / "stubbin")
    assert result.returncode != 0
    assert "ERROR:" in result.stderr


def test_foreign_repo_public_is_rejected(tmp_path: Path) -> None:
    root, home = make_submodule_fixture(tmp_path)
    git(root, "submodule", "deinit", "-f", "public")
    git(root / "public", "init", "-q")
    git(root / "public", "commit", "-qm", "foreign", "--allow-empty")
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home)
    assert result.returncode != 0
    assert "ERROR:" in result.stderr


def test_broken_public_git_is_rejected(tmp_path: Path) -> None:
    root, home = make_submodule_fixture(tmp_path)
    git(root, "submodule", "deinit", "-f", "public")
    (root / "public" / ".git").mkdir()
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home)
    assert result.returncode != 0
    assert "ERROR:" in result.stderr


@pytest.mark.parametrize("missing", ["pyproject.toml", "uv.lock"])
def test_missing_app_metadata_fails(tmp_path: Path, missing: str) -> None:
    root, home = make_submodule_fixture(tmp_path)
    git(root / "public", "rm", "-q", missing)
    git(root / "public", "commit", "-qm", f"drop {missing}")
    result = run_checkout_guard(root, INSTALL_SCRIPT.read_text(), home)
    assert result.returncode != 0
    assert "pyproject.toml or uv.lock" in result.stderr
