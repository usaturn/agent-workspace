from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import cast

import pytest

from tools.herdr_pr_review import launch
from tools.herdr_pr_review.herdr import AgentInfo, AgentStatus, HerdrClient, PaneInfo, TabInfo
from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.models import PullRequestTarget, Repository

PROG = "herdr-pr-review-launch"
PARENT = Repository.PARENT
PUBLIC = Repository.PUBLIC


class FakeClient:
    def __init__(self, tabs: tuple[TabInfo, ...] = (), agents: tuple[AgentInfo, ...] = ()) -> None:
        self._tabs = tabs
        self._agents = agents

    def list_tabs(self) -> tuple[TabInfo, ...]:
        return self._tabs

    def list_agents(self) -> tuple[AgentInfo, ...]:
        return self._agents

    def list_panes(self) -> tuple[PaneInfo, ...]:
        return ()


@pytest.fixture
def environment(tmp_path: Path) -> dict[str, Path]:
    main_root = tmp_path / "parent"
    (main_root / ".git").mkdir(parents=True)
    source_root = tmp_path / "source"
    wrapper = source_root / ".devcontainer" / "herdr-pr-review.bash"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    home = tmp_path / "home"
    config = home / ".config" / "herdr-pr-review" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        'reviewers = ["reviewer"]\nplanner = "planner"\n[loop]\nmax_iterations = 7\nhold_action = "fix"\n',
        encoding="utf-8",
    )
    return {"main": main_root, "source": source_root, "home": home}


def _env() -> Mapping[str, str]:
    return {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1"}


def _no_sleep(_seconds: float) -> None:
    return None


def _dead_pid(_pid: int) -> bool:
    return False


def _live_pid(_pid: int) -> bool:
    return True


def _snapshot(state: str = "OPEN") -> PullRequestSnapshot:
    return PullRequestSnapshot(
        target=PullRequestTarget(repository=PARENT, number=509),
        head_repository="usaturn/maatlog-poc",
        base_branch="main",
        head_branch="chore/remove-pi-distill",
        head_sha="d" * 40,
        state=state,
    )


class Spawned:
    def __init__(self, pid: int) -> None:
        self.pid = pid


def _install_happy_path(
    monkeypatch: pytest.MonkeyPatch,
    environment: dict[str, Path],
    *,
    state: str = "OPEN",
    tabs: tuple[TabInfo, ...] = (),
    agents: tuple[AgentInfo, ...] = (),
) -> dict[str, object]:
    main_root = environment["main"]
    spawned: list[tuple[list[str], Path, Path]] = []
    sessions: list[Path] = []
    calls: dict[str, object] = {"spawned": spawned, "sessions": sessions}

    def repo_root(_cwd: Path) -> Path:
        return main_root

    def source_root() -> Path:
        return environment["source"]

    def target_root(_target: PullRequestTarget, _main_root: Path) -> Path:
        return main_root

    class StoreStub:
        @staticmethod
        def _validate_main_root(root: Path) -> Path:
            return root

    class AdapterStub:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def snapshot(self, _target: PullRequestTarget) -> PullRequestSnapshot:
            return _snapshot(state)

    def no_worktrees(_root: Path) -> tuple[tuple[Path, str], ...]:
        return ()

    def dead(_pid: int) -> bool:
        return False

    monkeypatch.setattr(launch, "resolve_repo_root", repo_root)
    monkeypatch.setattr(launch, "_resolve_source_root", source_root)
    monkeypatch.setattr(launch, "_resolve_target_root", target_root)
    monkeypatch.setattr(launch, "LoopStore", StoreStub, raising=False)
    monkeypatch.setattr(launch, "GitPrAdapter", AdapterStub, raising=False)
    monkeypatch.setattr(launch, "_list_worktrees", no_worktrees)
    monkeypatch.setattr(launch, "_pid_alive", dead)

    def make_client(workspace_id: str) -> HerdrClient:
        calls["workspace"] = workspace_id
        return cast(HerdrClient, FakeClient(tabs=tabs, agents=agents))

    def spawn(argv: Sequence[str], *, cwd: Path, log: Path) -> Spawned:
        spawned.append((list(argv), cwd, log))
        return Spawned(555555)

    def factory(root: Path, topic: str) -> Path:
        session = root / "tmp" / "agents" / f"{topic}.test00"
        session.mkdir(parents=True, exist_ok=True)
        sessions.append(session)
        return session

    calls["make_client"] = make_client
    calls["spawn"] = spawn
    calls["factory"] = factory
    return calls


def _run(
    argv: list[str],
    environment: dict[str, Path],
    calls: dict[str, object],
    *,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    sleep: Callable[[float], None] | None = None,
    monotonic: Callable[[], float] | None = None,
    proc_root: Path | None = None,
) -> int:
    kwargs: dict[str, object] = {
        "env": env or _env(),
        "cwd": cwd or environment["main"],
        "home": environment["home"],
        "make_client": calls["make_client"],
        "spawn": calls["spawn"],
        "session_dir_factory": calls["factory"],
    }
    if sleep is not None:
        kwargs["sleep"] = sleep
    if monotonic is not None:
        kwargs["monotonic"] = monotonic
    kwargs["proc_root"] = proc_root if proc_root is not None else environment["main"] / "proc"
    return launch.run(argv, **kwargs)  # pyright: ignore[reportArgumentType]


def test_usage_error_without_pr(environment: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    assert _run([], environment, calls) == launch.EXIT_USAGE


def test_usage_error_for_unparseable_target(environment: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    assert _run(["nonsense"], environment, calls) == launch.EXIT_USAGE


def test_usage_error_for_non_positive_iterations(
    environment: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    assert _run(["509", "--max-iterations", "0"], environment, calls) == launch.EXIT_USAGE


def test_check_and_wait_are_mutually_exclusive(environment: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    assert _run(["509", "--check", "--wait"], environment, calls) == launch.EXIT_USAGE


def test_outside_herdr_fails_with_guidance(
    environment: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    code = _run(["509"], environment, calls, env={"HERDR_ENV": "0", "HERDR_WORKSPACE_ID": "w1"})
    assert code == launch.EXIT_OUTSIDE_HERDR
    assert "herdr のペイン" in capsys.readouterr().err


def test_check_mode_runs_all_checks_without_spawning(
    environment: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    code = _run(["509", "--check"], environment, calls)
    output = capsys.readouterr().out
    assert code == launch.EXIT_OK
    assert calls["spawned"] == []
    assert calls["sessions"] == []
    for label in (
        "herdr 環境",
        "親リポジトリ",
        "実行元",
        "個人設定",
        "ループ設定",
        "PR の状態",
        "owner record",
        "排他ロック",
        "残存ループプロセス",
        "Herdr の残存",
        "対象ブランチの worktree",
    ):
        assert f"[ok] {label}:" in output
    assert "max_iterations=7 (config)" in output
    assert "hold_action=fix (config)" in output


def test_owner_record_blocks_launch_and_names_recovery(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    key = launch.lock_key(PullRequestTarget(repository=PARENT, number=509))
    locks = environment["main"] / ".git" / "herdr-pr-review" / "locks"
    locks.mkdir(parents=True)
    (locks / f"{key}.owner.json").write_text(
        json.dumps({"pid": 424242, "token": "t", "session_dir": "/old/session"}),
        encoding="utf-8",
    )

    code = _run(["509"], environment, calls)

    output = capsys.readouterr().out
    assert code == launch.EXIT_FAILED
    assert calls["spawned"] == []
    assert "[NG] owner record:" in output
    assert "424242" in output
    assert "SKILL.md" in output or "復旧" in output


def test_held_flock_blocks_launch(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import fcntl

    calls = _install_happy_path(monkeypatch, environment)
    key = launch.lock_key(PullRequestTarget(repository=PARENT, number=509))
    locks = environment["main"] / ".git" / "herdr-pr-review" / "locks"
    locks.mkdir(parents=True)
    holder = (locks / f"{key}.lock").open("a+b")
    fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    code = _run(["509"], environment, calls)

    holder.close()
    assert code == launch.EXIT_FAILED
    assert "[NG] 排他ロック:" in capsys.readouterr().out


def test_leftover_loop_process_blocks_launch(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    proc_root = environment["main"] / "proc"
    entry = proc_root / "4321"
    entry.mkdir(parents=True)
    (entry / "cmdline").write_bytes(b"python\x00-P\x00-m\x00tools.herdr_pr_review\x00509\x00--loop\x00")

    code = _run(["509"], environment, calls, proc_root=proc_root)

    output = capsys.readouterr().out
    assert code == launch.EXIT_FAILED
    assert "[NG] 残存ループプロセス:" in output
    assert "4321" in output


def test_own_launch_process_is_not_a_leftover(
    environment: dict[str, Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    proc_root = tmp_path / "proc"
    mine = proc_root / str(os.getpid())
    mine.mkdir(parents=True)
    (mine / "cmdline").write_bytes(b"python\x00-P\x00-m\x00tools.herdr_pr_review.launch\x00509\x00\x00")
    code = _run(["509", "--check"], environment, calls, proc_root=proc_root)
    assert code == launch.EXIT_OK


def test_leftover_herdr_tab_and_agent_block_launch(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tab = TabInfo(tab_id="w1:t9", workspace_id="w1", label="pr#509-loop-r0-review")
    agent = AgentInfo(
        agent="claude",
        agent_status=AgentStatus.WORKING,
        pane_id="w1:p99",
        tab_id="w1:t9",
        workspace_id="w1",
        name="pr509-r1-ccd",
    )
    calls = _install_happy_path(monkeypatch, environment, tabs=(tab,), agents=(agent,))

    code = _run(["509"], environment, calls)

    output = capsys.readouterr().out
    assert code == launch.EXIT_FAILED
    assert "[NG] Herdr の残存:" in output
    assert "w1:t9" in output and "pr509-r1-ccd" in output


def test_own_tab_and_pane_are_not_herdr_leftovers(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    own_tab = TabInfo(tab_id="w1:t1", workspace_id="w1", label="pr#509")
    own_agent = AgentInfo(
        agent="devin",
        agent_status=AgentStatus.WORKING,
        pane_id="w1:p14",
        tab_id="w1:t1",
        workspace_id="w1",
        name="pr509-operator",
    )
    calls = _install_happy_path(monkeypatch, environment, tabs=(own_tab,), agents=(own_agent,))
    env = {**_env(), "HERDR_TAB_ID": "w1:t1", "HERDR_PANE_ID": "w1:p14"}
    assert _run(["509", "--check"], environment, calls, env=env) == launch.EXIT_OK


def test_foreign_tab_with_same_label_blocks_launch(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tab = TabInfo(tab_id="w1:t7", workspace_id="w1", label="pr#509")
    calls = _install_happy_path(monkeypatch, environment, tabs=(tab,))
    env = {**_env(), "HERDR_TAB_ID": "w1:t1", "HERDR_PANE_ID": "w1:p14"}

    code = _run(["509"], environment, calls, env=env)

    output = capsys.readouterr().out
    assert code == launch.EXIT_FAILED
    assert "[NG] Herdr の残存:" in output and "w1:t7" in output


def test_non_open_pr_blocks_launch(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment, state="MERGED")
    code = _run(["509"], environment, calls)
    assert code == launch.EXIT_FAILED
    assert "[NG] PR の状態:" in capsys.readouterr().out


def test_missing_wrapper_blocks_launch(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    (environment["source"] / ".devcontainer" / "herdr-pr-review.bash").unlink()
    code = _run(["509"], environment, calls)
    assert code == launch.EXIT_FAILED
    assert "[NG] 実行元:" in capsys.readouterr().out


def test_launch_writes_session_contract_and_spawns_detached(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    code = _run(["509", "--max-iterations", "2"], environment, calls)
    output = capsys.readouterr().out

    assert code == launch.EXIT_OK
    spawned = cast(list[tuple[list[str], Path, Path]], calls["spawned"])
    assert len(spawned) == 1
    argv, cwd, log = spawned[0]
    assert argv[:3] == ["setsid", "nohup", "bash"]
    assert cwd == environment["main"]
    assert log.name == "herdr-pr-review-loop.log"

    session = cast(list[Path], calls["sessions"])[0]
    script = session / "run-loop.sh"
    assert (session / "herdr-pr-review-loop.pid").name in script.read_text(encoding="utf-8")
    body = script.read_text(encoding="utf-8")
    assert "EXIT=" in body
    assert "--max-iterations" in body and "2" in body
    assert str(environment["source"] / ".devcontainer" / "herdr-pr-review.bash") in body

    record = json.loads((session / "launch.json").read_text(encoding="utf-8"))
    assert record["target"]["repository"] == "usaturn/maatlog-poc"
    assert record["target"]["number"] == 509
    assert record["pid"] == 555555
    assert record["log"].endswith("herdr-pr-review-loop.log")
    assert record["settings"]["max_iterations"]["value"] == 2
    assert record["settings"]["max_iterations"]["provenance"] == "runtime"
    assert record["settings"]["hold_action"]["value"] == "fix"
    assert record["settings"]["hold_action"]["provenance"] == "config"

    assert "セッション:" in output
    assert "監視" in output and "EXIT=" in output
    assert "stall" in output.lower()
    assert "回収" in output or "復旧" in output


def test_wait_returns_the_loop_exit_code(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)

    def spawn(argv: Sequence[str], *, cwd: Path, log: Path) -> Spawned:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("loop output\nEXIT=0\n", encoding="utf-8")
        return Spawned(555555)

    calls["spawn"] = spawn
    code = _run(["509", "--wait", "--poll-interval", "0"], environment, calls, sleep=_no_sleep)
    assert code == 0
    assert "EXIT=0" in capsys.readouterr().out


def test_wait_propagates_non_zero_exit_code(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _install_happy_path(monkeypatch, environment)

    def spawn(argv: Sequence[str], *, cwd: Path, log: Path) -> Spawned:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("EXIT=6\n", encoding="utf-8")
        return Spawned(555555)

    calls["spawn"] = spawn
    assert _run(["509", "--wait", "--poll-interval", "0"], environment, calls, sleep=_no_sleep) == 6


def test_wait_reports_abnormal_exit_without_marker(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    monkeypatch.setattr(launch, "_pid_alive", _dead_pid)
    code = _run(["509", "--wait", "--poll-interval", "0"], environment, calls, sleep=_no_sleep)
    assert code == launch.EXIT_ABNORMAL
    assert "EXIT=" in capsys.readouterr().out


def test_wait_times_out_with_report(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    monkeypatch.setattr(launch, "_pid_alive", _live_pid)
    ticks = iter([0.0, 1.0, 2.0, 9999.0])

    def monotonic() -> float:
        return next(ticks)

    code = _run(
        ["509", "--wait", "--poll-interval", "0", "--wait-timeout", "5"],
        environment,
        calls,
        sleep=_no_sleep,
        monotonic=monotonic,
    )
    assert code == launch.EXIT_WAIT_TIMEOUT
    output = capsys.readouterr().out
    assert "timeout" in output.lower() or "タイムアウト" in output


def test_wait_reports_stall_once_without_killing(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)

    def spawn(argv: Sequence[str], *, cwd: Path, log: Path) -> Spawned:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("running\n", encoding="utf-8")
        return Spawned(555555)

    calls["spawn"] = spawn
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 3:
            session = cast(list[Path], calls["sessions"])[0]
            (session / "herdr-pr-review-loop.log").write_text("done\nEXIT=0\n", encoding="utf-8")

    monkeypatch.setattr(launch, "_pid_alive", _live_pid)
    ticks = iter([0.0, 100.0, 700.0, 1300.0, 1900.0, 2500.0])

    def monotonic() -> float:
        return next(ticks)

    code = _run(
        ["509", "--wait", "--poll-interval", "0", "--stall-after", "600", "--wait-timeout", "100000"],
        environment,
        calls,
        sleep=fake_sleep,
        monotonic=monotonic,
    )
    assert code == 0
    out = capsys.readouterr().out
    assert out.count("stall 候補") == 1


def test_wait_does_not_report_stall_while_session_dir_is_active(
    environment: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _install_happy_path(monkeypatch, environment)
    monkeypatch.setattr(launch, "_pid_alive", _live_pid)
    sleeps: list[float] = []

    def busy_sleep(_seconds: float) -> None:
        # ループの session dir（tmp/agents 配下）に成果物が出続ける間は stall とみなさない
        sleeps.append(_seconds)
        session = cast(list[Path], calls["sessions"])[0]
        (session / f"progress-{len(sleeps)}").write_text("x", encoding="utf-8")
        if len(sleeps) == 4:
            (session / "herdr-pr-review-loop.log").write_text("done\nEXIT=0\n", encoding="utf-8")

    ticks = iter([0.0, 100.0, 700.0, 1300.0, 1900.0, 2500.0, 3100.0])

    def monotonic() -> float:
        return next(ticks)

    code = _run(
        ["509", "--wait", "--poll-interval", "0", "--stall-after", "600", "--wait-timeout", "100000"],
        environment,
        calls,
        sleep=busy_sleep,
        monotonic=monotonic,
    )
    assert code == 0
    assert "stall 候補" not in capsys.readouterr().out
