"""直接起動したエージェントのセッションの実行・記録と Git の観測を検証する。"""

from __future__ import annotations

import importlib.util
import json
import os
import secrets
import shlex
import signal
import subprocess
import sys
import time
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import TypedDict, cast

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


WEIRD_ARGS = ["", " a b ", "line1\nline2", "日本語", "--", "--flag"]


class ChildDump(TypedDict):
    argv: list[str]
    environ: list[str]
    cwd: str


def wrapper_env(store: Path) -> dict[str, str]:
    return {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "AGENT_SESSION_DIR": str(store)}


def run_wrapper(
    *args: str, env: dict[str, str], cwd: Path, stderr: int = subprocess.PIPE
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=stderr,
        check=False,
        timeout=30,
    )


def records(store: Path) -> list[dict[str, object]]:
    return [json.loads(path.read_bytes()) for path in store.glob("*/session-*.json")]


def test_exit_and_signal_are_recorded_and_returned(tmp_path: Path) -> None:
    agent_session = load_agent_session()
    repo = make_repo(tmp_path / "repo")
    git(repo, "commit", "--allow-empty", "-m", "base")
    store = tmp_path / "sessions"
    dump = tmp_path / "child.json"
    env = wrapper_env(store) | {"LANG": "C", "AGENT_SESSION_TEST_OUT": str(dump)}

    first = run_wrapper(
        "--",
        sys.executable,
        "-c",
        """
import json, os, sys
from pathlib import Path
Path(os.environ['AGENT_SESSION_TEST_OUT']).write_text(json.dumps({
    'argv': sys.argv[1:],
    'environ': [os.fsdecode(e) for e in Path('/proc/self/environ').read_bytes().split(b'\\0')],
    'cwd': os.getcwd(),
}), encoding='utf-8')
sys.exit(3)
""",
        *WEIRD_ARGS,
        env=env,
        cwd=repo,
    )

    assert first.returncode == 3
    dumped = cast(ChildDump, json.loads(dump.read_bytes()))
    assert dumped["argv"] == WEIRD_ARGS
    assert any(e.startswith("AGENT_SESSION_TEST_OUT=") for e in dumped["environ"])
    assert not any(e.startswith("LC_CTYPE=") for e in dumped["environ"])
    assert dumped["cwd"] == str(repo)
    (normal,) = records(store)
    assert normal["status"] == agent_session.STATUS_FINISHED
    assert normal["exit_code"] == 3 and normal["signal"] is None
    assert normal["agent"] == Path(sys.executable).name and normal["model"] is None
    git_start = cast(dict[str, object], normal["git_start"])
    git_end = cast(dict[str, object], normal["git_end"])
    assert git_start["root"] == str(repo)
    assert git_end["base_head"] == git_start["head"]

    second = run_wrapper(
        "--agent",
        "x",
        "--model",
        "y",
        "--",
        sys.executable,
        "-c",
        "import os, signal; os.kill(os.getpid(), signal.SIGTERM)",
        env=env,
        cwd=repo,
    )

    assert second.returncode == 128 + signal.SIGTERM
    (signaled,) = [r for r in records(store) if r["session_id"] != normal["session_id"]]
    assert signaled["status"] == agent_session.STATUS_FINISHED
    assert signaled["signal"] == signal.SIGTERM and signaled["exit_code"] is None
    assert (signaled["agent"], signaled["model"]) == ("x", "y")
    assert signaled["agent_source"] != normal["agent_source"]


def test_store_failure_keeps_child_result(tmp_path: Path) -> None:
    load_agent_session()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "link"
    link.symlink_to(outside, target_is_directory=True)
    marker = tmp_path / "child-ran"

    with Path("/dev/full").open("wb") as stderr:
        result = run_wrapper(
            "--",
            sys.executable,
            "-c",
            "import sys; from pathlib import Path; Path(sys.argv[1]).touch(); sys.exit(7)",
            str(marker),
            env=wrapper_env(link / "store"),
            cwd=tmp_path,
            stderr=stderr.fileno(),
        )

    assert marker.exists()
    assert list(outside.iterdir()) == []
    assert result.returncode == 7


def test_concurrent_sessions_keep_separate_records(tmp_path: Path) -> None:
    load_agent_session()
    store = tmp_path / "sessions"
    env = wrapper_env(store)
    command = [sys.executable, "-c", "import sys, time; time.sleep(0.5); sys.exit(int(sys.argv[1]))"]
    wrapper = [sys.executable, str(SCRIPT)]
    with (
        subprocess.Popen([*wrapper, "--agent", "a", "--model", "ma", "--", *command, "5"], cwd=tmp_path, env=env) as a,
        subprocess.Popen([*wrapper, "--agent", "b", "--model", "mb", "--", *command, "6"], cwd=tmp_path, env=env) as b,
    ):
        a.wait(timeout=30)
        b.wait(timeout=30)

    saved = records(store)
    assert sorted((r["agent"], r["model"], r["exit_code"]) for r in saved) == [("a", "ma", 5), ("b", "mb", 6)]
    assert len({r["session_id"] for r in saved}) == 2


def test_killed_wrapper_leaves_incomplete_record(tmp_path: Path) -> None:
    agent_session = load_agent_session()
    store = tmp_path / "sessions"
    marker = tmp_path / "child-ran"
    with subprocess.Popen(
        [
            sys.executable,
            str(SCRIPT),
            "--",
            sys.executable,
            "-c",
            "import sys, time; from pathlib import Path; Path(sys.argv[1]).touch(); time.sleep(60)",
            str(marker),
        ],
        cwd=tmp_path,
        env=wrapper_env(store),
        start_new_session=True,
    ) as wrapper:
        try:
            deadline = time.monotonic() + 15
            while not marker.exists() and wrapper.poll() is None and time.monotonic() < deadline:
                time.sleep(0.01)
            assert marker.exists()
            (snapshot,) = records(store)
        finally:
            try:
                wrapper.kill()
                wrapper.wait(timeout=5)
            finally:
                with suppress(ProcessLookupError):
                    os.killpg(wrapper.pid, signal.SIGKILL)

    (record,) = records(store)
    assert record == snapshot
    assert record["status"] == agent_session.STATUS_INCOMPLETE
    assert record["ended_at"] is None and record["duration_seconds"] is None
    assert record["exit_code"] is None and record["signal"] is None and record["git_end"] is None


def test_failed_finalize_keeps_incomplete_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agent_session = load_agent_session()
    store = tmp_path / "sessions"
    monkeypatch.setenv("AGENT_SESSION_DIR", str(store))
    store_fd = agent_session.open_store(store)
    assert store_fd is not None
    incomplete = {
        "session_id": "b" * 32,
        "started_at": "2026-06-30T04:05:06+00:00",
        "status": agent_session.STATUS_INCOMPLETE,
    }

    def fail_replace(*_args: object, **_kwargs: object) -> None:
        raise OSError

    try:
        agent_session.write_record(store_fd, incomplete)
        (path,) = store.glob("*/session-*.json")
        monkeypatch.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError):
            agent_session.write_record(store_fd, incomplete | {"status": agent_session.STATUS_FINISHED})
    finally:
        os.close(store_fd)

    assert json.loads(path.read_bytes()) == incomplete
    assert [p for p in path.parent.iterdir() if p.name != path.name] == []


def test_prune_removes_only_expired_session_files(tmp_path: Path) -> None:
    agent_session = load_agent_session()
    today = datetime.now(UTC).date()
    store = tmp_path / "store"

    def session_file(directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"session-{secrets.token_hex(16)}.json"
        path.touch()
        return path

    expired_day = store / (today - timedelta(days=31)).isoformat()
    expired = session_file(expired_day)
    expired_tmp = expired_day / f".session-{secrets.token_hex(16)}.{secrets.token_hex(8)}.tmp"
    expired_tmp.touch()
    notes = expired_day / "notes.txt"
    notes.touch()
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "target"
    target.touch()
    entry_link = expired_day / f"session-{secrets.token_hex(16)}.json"
    entry_link.symlink_to(target)

    boundary = session_file(store / (today - timedelta(days=30)).isoformat())
    current = session_file(store / today.isoformat())
    older = today - timedelta(days=40)
    outside_session = session_file(tmp_path / "outside2")
    day_link = store / older.isoformat()
    day_link.symlink_to(outside_session.parent, target_is_directory=True)
    compact = session_file(store / older.strftime("%Y%m%d"))
    invalid = session_file(store / "2000-02-30")

    store_fd = agent_session.open_store(store)
    assert store_fd is not None
    try:
        agent_session.prune(store_fd, today)
    finally:
        os.close(store_fd)

    assert not expired.exists()
    assert not expired_tmp.exists()
    assert entry_link.is_symlink()
    assert day_link.is_symlink()
    for preserved in (notes, target, boundary, current, outside_session, compact, invalid):
        assert preserved.is_file()
