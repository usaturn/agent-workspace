"""install_beforehand.bash の旧 public/ の撤去（#628）を、段階 2 の前の形を実際に移行した fixture で確かめる。

fixture は submodule を持つ親（tools.test_support の create_parent_repo）に、submodule を消す commit を
origin で足し、main worktree を --no-recurse-submodules でその commit へ checkout して作る。実際の
main worktree の移行と同じく、public/・.git/modules/public・submodule.public の設定が残る。
実 HOME・実 credential は使わず、一時 HOME と GIT_CONFIG_GLOBAL だけで実行する。
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from tools.test_support.repos import SubmoduleState, create_parent_repo

INSTALL_SCRIPT = Path(__file__).resolve().parents[3] / ".devcontainer" / "install_beforehand.bash"


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        [
            "git",
            "-c",
            "protocol.file.allow=always",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-C",
            str(cwd),
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def migrated_workspace(tmp_path: Path, state: SubmoduleState = SubmoduleState.PINNED) -> Path:
    """段階 2 の commit を origin に足し、main worktree をそこへ checkout した親を返す。"""
    parent = create_parent_repo(tmp_path / "repos", submodule_state=state)
    editor = tmp_path / "editor"
    git(tmp_path, "clone", "-q", str(parent.origin), str(editor))
    git(editor, "rm", "-q", "public", ".gitmodules")
    git(editor, "commit", "-qm", "drop the public submodule")
    git(editor, "push", "-q", "origin", "HEAD:main")
    git(parent.root, "fetch", "-q", "origin")
    git(parent.root, "checkout", "-q", "--no-recurse-submodules", "--detach", "origin/main")
    return parent.root.resolve()


def run_removal(root: Path) -> subprocess.CompletedProcess[str]:
    """スクリプトから `remove_legacy_public_checkout()` だけを取り出して実行する。"""
    match = re.search(r"(?ms)^remove_legacy_public_checkout\(\) \{\n.*?^\}", INSTALL_SCRIPT.read_text())
    assert match is not None, "remove_legacy_public_checkout() not found in install_beforehand.bash"
    shell = "\n".join(
        [
            "set -u",
            'WORKSPACE_ROOT="$1"',
            'warn() { printf "WARN: %s\\n" "$*" >&2; }',
            match.group(),
            "remove_legacy_public_checkout",
        ]
    )
    home = root.parent / "home"
    home.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(home / "gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    return subprocess.run(["bash", "-c", shell, "removal", str(root)], env=env, capture_output=True, text=True)


def exclude(public: Path, *patterns: str) -> None:
    """public の info/exclude に ignore の規則を書く（実 public の .gitignore の代わり）。"""
    path = Path(git(public, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{pattern}\n" for pattern in patterns), encoding="utf-8")


def submodule_config(root: Path) -> int:
    return subprocess.run(
        ["git", "-C", str(root), "config", "--get-regexp", r"^submodule\.public\."], capture_output=True
    ).returncode


def assert_kept(root: Path, result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 0, result.stderr
    assert (root / "public" / ".git").exists()
    assert (root / ".git" / "modules" / "public").is_dir()
    assert "WARN:" in result.stderr


def test_removes_public_with_only_recreatable_ignored_files(tmp_path: Path) -> None:
    root = migrated_workspace(tmp_path)
    public = root / "public"
    exclude(public, ".venv/", "__pycache__/")
    (public / ".venv").mkdir()
    (public / ".venv" / "pyvenv.cfg").write_text("x\n", encoding="utf-8")
    (public / "src" / "__pycache__").mkdir(parents=True)
    (public / "src" / "__pycache__" / "m.pyc").write_bytes(b"x")
    assert submodule_config(root) == 0
    result = run_removal(root)
    assert result.returncode == 0, result.stderr
    assert not public.exists()
    assert not (root / ".git" / "modules" / "public").exists()
    assert submodule_config(root) == 1
    assert git(root, "status", "--porcelain") == ""


def test_removes_an_empty_public_directory(tmp_path: Path) -> None:
    # 未初期化の空の public/ は checkout のときに git が消すが、空のディレクトリだけが残った場合も消す
    root = migrated_workspace(tmp_path, SubmoduleState.UNINITIALIZED)
    (root / "public").mkdir(exist_ok=True)
    result = run_removal(root)
    assert result.returncode == 0, result.stderr
    assert not (root / "public").exists()


def test_keeps_public_with_a_worktree(tmp_path: Path) -> None:
    root = migrated_workspace(tmp_path)
    git(root / "public", "worktree", "add", "-q", "--detach", str(tmp_path / "app-wt"))
    assert_kept(root, run_removal(root))
    assert (tmp_path / "app-wt" / "README.md").is_file()


def test_keeps_public_with_uncommitted_changes(tmp_path: Path) -> None:
    root = migrated_workspace(tmp_path)
    (root / "public" / "local.txt").write_text("local\n", encoding="utf-8")
    assert_kept(root, run_removal(root))
    assert (root / "public" / "local.txt").read_text(encoding="utf-8") == "local\n"


def test_keeps_public_with_an_unpushed_commit(tmp_path: Path) -> None:
    root = migrated_workspace(tmp_path)
    git(root / "public", "commit", "-q", "--allow-empty", "-m", "local only")
    assert_kept(root, run_removal(root))


def test_keeps_public_with_a_stash(tmp_path: Path) -> None:
    root = migrated_workspace(tmp_path)
    (root / "public" / "README.md").write_text("changed\n", encoding="utf-8")
    git(root / "public", "stash", "-q")
    assert git(root / "public", "status", "--porcelain") == ""
    assert_kept(root, run_removal(root))


def test_keeps_public_with_unrecoverable_ignored_files(tmp_path: Path) -> None:
    root = migrated_workspace(tmp_path)
    exclude(root / "public", "reviews/", ".venv/")
    (root / "public" / ".venv").mkdir()
    (root / "public" / "reviews" / "#14-x").mkdir(parents=True)
    (root / "public" / "reviews" / "#14-x" / "model.md").write_text("review\n", encoding="utf-8")
    result = run_removal(root)
    assert_kept(root, result)
    assert "reviews/" in result.stderr
    assert (root / "public" / "reviews" / "#14-x" / "model.md").read_text(encoding="utf-8") == "review\n"


def test_leaves_public_alone_while_the_gitlink_is_tracked(tmp_path: Path) -> None:
    root = create_parent_repo(tmp_path / "repos", submodule_state=SubmoduleState.PINNED).root
    result = run_removal(root)
    assert result.returncode == 0, result.stderr
    assert (root / "public" / ".git").exists()
    assert result.stderr == ""
