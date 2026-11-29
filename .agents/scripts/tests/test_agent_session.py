"""直接起動したエージェントのセッションで行う Git の観測を検証する。"""

from __future__ import annotations

import importlib.util
import os
import shlex
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "agent_session.py"


def load_agent_session() -> ModuleType:
    spec = importlib.util.spec_from_file_location("agent_session", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str) -> str:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    result = subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def make_repo(path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-b", "main")
    git(path, "config", "user.name", "Test User")
    git(path, "config", "user.email", "test@example.com")
    return path.resolve()


def write(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")


def test_git_totals_count_net_change_from_start_head(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_SESSION_DIR", str(tmp_path / "sessions"))
    agent_session = load_agent_session()
    repo = make_repo(tmp_path / "repo")
    write(repo / "a.txt", "1\n2\n3\n")
    write(repo / "old name\twith tab.txt", "keep\nthis\ncontent\n")
    (repo / "b.bin").write_bytes(b"\x00\x01\x02")
    write(repo / "c.txt", "x\n")
    write(repo / ".gitignore", "*.log\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "base")
    write(repo / "pre.log", "ignored before start\n")

    start = agent_session.observe_git_start(repo)

    write(repo / "a.txt", "1\nTWO\n3\n")
    git(repo, "commit", "-am", "edit a")
    git(repo, "mv", "old name\twith tab.txt", "new\nname.txt")
    write(repo / "c.txt", "x\ny\n")
    (repo / "b.bin").write_bytes(b"\x00\x09")
    write(repo / "u 1.txt", "untracked\n")
    write(repo / "x.log", "ignored\n")

    end = agent_session.observe_git_end(start)

    assert start["root"] == str(repo) and start["branch"] == "main"
    assert start["head"] == git(repo, "rev-parse", "HEAD~1")
    assert start["dirty"] is False
    assert end["base_head"] == start["head"]
    assert end["head"] == git(repo, "rev-parse", "HEAD")
    assert end["dirty"] is True
    assert (end["changed_files"], end["added_lines"], end["deleted_lines"], end["binary_files"]) == (4, 2, 1, 1)
    assert end["untracked_files"] == 1


def test_external_filter_is_not_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_SESSION_DIR", str(tmp_path / "sessions"))
    agent_session = load_agent_session()
    repo = make_repo(tmp_path / "repo")
    write(repo / ".gitattributes", "* filter=probe\n")
    write(repo / "f.txt", "one\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "base")
    marker = tmp_path / "filter-ran"
    git(repo, "config", "filter.probe.clean", f"touch {shlex.quote(str(marker))}; cat")
    write(repo / "f.txt", "two\n")

    start = agent_session.observe_git_start(repo)

    assert not marker.exists()
    assert start["dirty"] is None and "dirty" in start["reasons"]
    assert start["head"] == git(repo, "rev-parse", "HEAD")
