"""Issue #333: agent_tmp.py が親の main worktree と tmp/agents/ のセッションディレクトリを決める仕様。"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "agent_tmp.py"
SPEC = importlib.util.spec_from_file_location("agent_tmp", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
agent_tmp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent_tmp)


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main", str(path)], check=True, capture_output=True)
    git(path, "config", "user.name", "Test User")
    git(path, "config", "user.email", "test@example.com")
    (path / ".gitignore").write_text("tmp\n", encoding="utf-8")
    git(path, "add", ".gitignore")
    git(path, "commit", "-m", "fixture")
    return path.resolve()


def test_resolve_main_root_from_subdirectory_and_linked_worktree(tmp_path: Path) -> None:
    main = make_repo(tmp_path / "main")
    nested = main / "nested" / "dir"
    nested.mkdir(parents=True)
    linked = tmp_path / "linked"
    git(main, "worktree", "add", "--detach", str(linked), "HEAD")

    assert agent_tmp.resolve_main_root(nested) == main
    assert agent_tmp.resolve_main_root(linked) == main


def test_make_session_dir_creates_unique_dirs_under_tmp_agents(tmp_path: Path) -> None:
    main = make_repo(tmp_path / "main")

    first = agent_tmp.make_session_dir(main, "issue-333")
    second = agent_tmp.make_session_dir(main, "issue-333")

    assert first != second
    assert first.is_dir() and second.is_dir()
    assert first.parent == second.parent == main / agent_tmp.AGENTS_DIR
    assert git(main, "status", "--porcelain") == ""


def test_make_session_dir_rejects_topic_escaping_tmp_agents(tmp_path: Path) -> None:
    main = make_repo(tmp_path / "main")

    with pytest.raises(agent_tmp.AgentTmpError):
        agent_tmp.make_session_dir(main, "../x")
    assert not (main / "tmp").exists()
    # 同じ checkout で正しい topic は作れる（拒んだのは topic の検査だけ）
    assert agent_tmp.make_session_dir(main, "x").parent == main / agent_tmp.AGENTS_DIR


def test_make_session_dir_refuses_symlink_into_unignored_directory(tmp_path: Path) -> None:
    # `tmp/agents` itself matches the `tmp` ignore rule, so only the resolved target shows it is tracked.
    main = make_repo(tmp_path / "main")
    src = main / "src"
    src.mkdir()
    (src / "keep.py").write_text("x = 1\n", encoding="utf-8")
    git(main, "add", "src/keep.py")
    git(main, "commit", "-m", "tracked src")
    (main / "tmp").mkdir()
    (main / "tmp/agents").symlink_to(Path("../src"), target_is_directory=True)

    with pytest.raises(agent_tmp.AgentTmpError):
        agent_tmp.make_session_dir(main, "issue-333")
    assert [path.name for path in src.iterdir()] == ["keep.py"]
    # symlink を外せば同じ checkout で作れる（拒んだのは symlink の先の判定だけ）
    (main / "tmp/agents").unlink()
    assert agent_tmp.make_session_dir(main, "issue-333").parent == main / agent_tmp.AGENTS_DIR


def test_cli_root_is_independent_of_cwd(tmp_path: Path) -> None:
    common_dir = subprocess.run(
        ["git", "-C", str(SCRIPT.parent), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    expected = Path(common_dir).resolve().parent
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "root"],
        cwd=elsewhere,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{expected}\n"


def test_rm_refuses_sessions_containing_registered_worktree(tmp_path: Path) -> None:
    main = make_repo(tmp_path / "main")
    clean = agent_tmp.make_session_dir(main, "clean")
    dirty = agent_tmp.make_session_dir(main, "dirty")
    nested = dirty / "out" / "attempt-1" / "worktree"
    nested.parent.mkdir(parents=True)
    git(main, "worktree", "add", "--detach", str(nested), "HEAD")

    with pytest.raises(agent_tmp.AgentTmpError):
        agent_tmp.remove_session_dirs(main, [str(clean), str(dirty)])

    assert clean.is_dir() and nested.is_dir()
    listing = git(main, "worktree", "list", "--porcelain")
    assert f"worktree {nested}" in listing
    assert "prunable" not in listing


def test_rm_refuses_home_and_keeps_contents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    main = make_repo(tmp_path / "main")
    session = agent_tmp.make_session_dir(main, "issue-912")
    (session / "record.txt").write_text("keep\n", encoding="utf-8")
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    (fake_home / "credential").write_text("secret\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(fake_home))

    with pytest.raises(agent_tmp.AgentTmpError):
        agent_tmp.remove_session_dirs(main, [str(fake_home)])

    assert (fake_home / "credential").exists()
    assert (session / "record.txt").exists()


def test_rm_keeps_session_when_worktree_list_keeps_failing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    main = make_repo(tmp_path / "main")
    session = agent_tmp.make_session_dir(main, "issue-1160")
    (session / "record.txt").write_text("keep\n", encoding="utf-8")
    real_git = shutil.which("git")
    assert real_git is not None
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.txt"
    fake_git = bin_dir / "git"
    fake_git.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "args = sys.argv[1:]\n"
        "if 'worktree' in args and 'list' in args:\n"
        f"    with open({str(calls)!r}, 'a', encoding='utf-8') as f:\n"
        "        f.write('x')\n"
        "    sys.stderr.write('fatal: failed to read .git/worktrees/x/commondir: Success\\n')\n"
        "    raise SystemExit(128)\n"
        f"os.execv({real_git!r}, [{real_git!r}, *args])\n",
        encoding="utf-8",
    )
    fake_git.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    outcome: dict[str, BaseException] = {}

    def run() -> None:
        try:
            agent_tmp.remove_session_dirs(main, [str(session)])
        except BaseException as exc:
            outcome["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(60)

    assert not thread.is_alive()
    assert isinstance(outcome.get("error"), agent_tmp.AgentTmpError)
    assert (session / "record.txt").read_text(encoding="utf-8") == "keep\n"
    assert len(calls.read_text(encoding="utf-8")) > 1
