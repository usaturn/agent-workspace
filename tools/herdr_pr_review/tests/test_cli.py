"""cli.py の試験。herdr は FakeHerdr、時計は ScheduledClock、作業ツリーは一時の git リポジトリを使う。"""

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

from tools.herdr_pr_review.cli import (
    EXIT_FAILED,
    EXIT_INTERRUPTED,
    EXIT_OK,
    EXIT_OUTSIDE_HERDR,
    EXIT_RUN_FAILED,
    EXIT_USAGE,
    README_SECTION,
    RepoRootError,
    resolve_repo_root,
    run,
)
from tools.herdr_pr_review.fake_herdr import AgentScript, FakeHerdr, LaunchFailure, ScheduledClock, StatusStep
from tools.herdr_pr_review.herdr import (
    AgentStatus,
    CreatedTab,
    HerdrClient,
    HerdrError,
    HerdrErrorCode,
    PaneInfo,
    SplitDirection,
    TabInfo,
)
from tools.herdr_pr_review.orchestrator import PROMPT_TIMEOUT_MS

PARENT_ORIGIN = "https://github.com/usaturn/maatlog-poc.git"
_GIT_OPTIONS = ("-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false")


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *_GIT_OPTIONS, "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _init_repo(path: Path, *, origin: str | None = PARENT_ORIGIN, commit: bool = False) -> Path:
    """一時の git リポジトリを作り、実パスを返す。"""
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    if origin is not None:
        _git(path, "remote", "add", "origin", origin)
    if commit:
        _git(path, "commit", "-q", "--allow-empty", "-m", "init")
    return path.resolve()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _init_repo(tmp_path / "parent")


READY_AT = 4.0  # AgentScript の既定の startup で idle になる時刻
REVIEW_DIR = Path("reviews") / "usaturn" / "maatlog-poc" / "#445-feat-x"  # Issue #483


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    return path


def _write_config(home: Path, *reviewers: str, planner: str = "plan", review: int = 3600) -> Path:
    path = home / ".config" / "herdr-pr-review" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    listed = ", ".join(f'"{command}"' for command in reviewers)
    path.write_text(
        f'reviewers = [{listed}]\nplanner = "{planner}"\nreview_timeout_seconds = {review}\n', encoding="utf-8"
    )
    return path


def _herdr_env(**extra: str) -> dict[str, str]:
    return {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1", **extra}


def _reviewer(kind: str) -> AgentScript:
    """送信後 0.5 秒で working、300 秒で done になるレビュアー。"""
    return AgentScript(
        kind=kind,
        after_prompt=(
            StatusStep(after_s=0.5, status=AgentStatus.WORKING),
            StatusStep(after_s=300.0, status=AgentStatus.DONE),
        ),
    )


def _sent_at(position: int) -> float:
    """全員が READY_AT に入力可能になったときの r<position> の送信時刻。送信は PROMPT_TIMEOUT_MS で順に戻る。"""
    return READY_AT + PROMPT_TIMEOUT_MS / 1000 * (position - 1)


def _save_at(clock: ScheduledClock, at: float, path: Path) -> None:
    """at 秒に、pr-review の helper と同じく一時ファイルからの os.replace で成果物を保存する。"""

    def save() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text(f"review {path.stem}", encoding="utf-8")
        os.replace(temporary, path)

    clock.schedule(at, save)


def _run_cli(
    argv: list[str],
    *,
    repo: Path,
    home: Path,
    fake: HerdrClient | None = None,
    clock: ScheduledClock | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """fake が None なら、herdr のクライアントを作ろうとした時点で試験を失敗させる。"""

    def make_client(workspace_id: str) -> HerdrClient:
        if fake is None:
            raise AssertionError(f"herdr のクライアントを作ってはいけない: {workspace_id}")
        assert workspace_id == "w1"
        return fake

    return run(
        argv,
        env=_herdr_env() if env is None else env,
        cwd=repo,
        home=home,
        make_client=make_client,
        clock=ScheduledClock() if clock is None else clock,
    )


def _args(fake: FakeHerdr, method: str) -> list[tuple[str, ...]]:
    return [call.args for call in fake.calls if call.method == method]


def test_cli_claude_prompt_box_timeout_is_a_launch_failure_without_any_prompt(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "ccdo", review=600)
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"ccdo": [AgentScript(kind="claude", input_ready_after_s=200)]})

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    assert code == EXIT_RUN_FAILED
    assert fake.prompts == ()
    assert clock.monotonic() == 120
    assert "default_known_agent_idle_fallback" in capsys.readouterr().out


class _ListTabsFails(FakeHerdr):
    def list_tabs(self) -> tuple[TabInfo, ...]:
        raise HerdrError(HerdrErrorCode.EXECUTION_FAILED, "herdr is not running")


class _SplitFails(FakeHerdr):
    def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
        argv = ("herdr", "pane", "split", pane_id, "--direction", direction.value, "--cwd", str(cwd), "--no-focus")
        raise HerdrError(HerdrErrorCode.PANE_NOT_FOUND, "pane disappeared", argv=argv)


class _InterruptedLaunch(FakeHerdr):
    def run_in_pane(self, pane_id: str, command: str) -> None:
        raise KeyboardInterrupt


class _CreateTabFails(FakeHerdr):
    """created が真なら、herdr がタブを作った後に error で終わる（応答を受け取れなかった）。"""

    def __init__(self, clock: ScheduledClock, error: BaseException, *, created: bool) -> None:
        super().__init__(clock, {})
        self._error = error
        self._created = created

    def create_tab(self, *, label: str, cwd: Path) -> CreatedTab:
        if self._created:
            super().create_tab(label=label, cwd=cwd)
        raise self._error


class _SplitThenBadResponse(FakeHerdr):
    """herdr はペインを作って 0 で終了したが、応答を解釈できなかった。"""

    def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
        super().split_pane(pane_id, direction=direction, cwd=cwd)
        raise HerdrError(HerdrErrorCode.INVALID_RESPONSE, "bad json", argv=("herdr", "pane", "split"), exit_code=0)


def test_repo_root_is_the_toplevel_from_a_subdirectory(repo: Path) -> None:
    nested = repo / "a" / "b"
    nested.mkdir(parents=True)
    assert resolve_repo_root(nested) == repo


def test_repo_root_moves_from_a_linked_worktree_to_the_main_worktree(tmp_path: Path) -> None:
    main = _init_repo(tmp_path / "parent", commit=True)
    linked = tmp_path / "linked"
    _git(main, "worktree", "add", "-q", "-b", "feature", str(linked))
    assert resolve_repo_root(linked) == main


def test_repo_root_moves_from_the_public_submodule_to_the_superproject(tmp_path: Path) -> None:
    source = _init_repo(tmp_path / "public-source", origin=None, commit=True)
    main = _init_repo(tmp_path / "parent", commit=True)
    _git(main, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "public")
    assert resolve_repo_root(main / "public") == main


def test_repo_root_moves_from_a_public_linked_worktree_to_the_parent(tmp_path: Path) -> None:
    # repository-ownership は公開側の worktree も親の .claude/worktrees/ に置く。
    # submodule の worktree list の先頭は checkout ではなく gitdir（.git/modules/public）になる
    source = _init_repo(tmp_path / "public-source", origin=None, commit=True)
    main = _init_repo(tmp_path / "parent", commit=True)
    _git(main, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "public")
    linked = main / ".claude" / "worktrees" / "app-x"
    _git(main / "public", "worktree", "add", "-q", "--detach", str(linked))
    assert resolve_repo_root(linked) == main


@pytest.mark.parametrize(
    "origin",
    [
        "git@github.com:usaturn/maatlog-poc.git",
        "ssh://git@github.com/usaturn/maatlog-poc",
        "https://github.com/USATURN/maatlog-poc/",
        "https://x-access-token@github.com/usaturn/maatlog-poc.git",
    ],
)
def test_repo_root_accepts_the_parent_origin_forms(tmp_path: Path, origin: str) -> None:
    root = _init_repo(tmp_path / "parent", origin=origin)
    assert resolve_repo_root(root) == root


@pytest.mark.parametrize(
    "origin", ["https://github.com/usaturn/maatlog.git", "https://github.com/usaturn/maatlog-poc-fork.git", None]
)
def test_repo_root_rejects_other_repositories_without_showing_the_url(tmp_path: Path, origin: str | None) -> None:
    root = _init_repo(tmp_path / "other", origin=origin)
    with pytest.raises(RepoRootError, match="親リポジトリ usaturn/maatlog-poc の checkout の中で実行してください"):
        resolve_repo_root(root)
    with pytest.raises(RepoRootError) as caught:
        resolve_repo_root(root)
    assert "github.com" not in str(caught.value)


def test_repo_root_outside_git_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(RepoRootError, match="git の作業ツリーの中で実行してください"):
        resolve_repo_root(plain)


def test_success_starts_planning_and_prints_each_slot_without_commands(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a", "launch-b", planner="launch-a")
    clock = ScheduledClock()
    fake = FakeHerdr(
        clock, {"launch-a": [_reviewer("claude"), AgentScript(kind="claude")], "launch-b": [_reviewer("devin")]}
    )
    _save_at(clock, _sent_at(1) + 200.0, repo / REVIEW_DIR / "claude.md")
    _save_at(clock, _sent_at(2) + 200.0, repo / REVIEW_DIR / "devin.md")

    code = _run_cli(["#445"], repo=repo, home=home, fake=fake, clock=clock)

    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert captured.err == ""
    lines = captured.out.splitlines()
    assert lines[0].startswith("usaturn/maatlog-poc#445 のレビューを始めます（タブ pr#445、レビュアー 2 件、")
    assert lines[1:] == [
        "結果: planning_started（全レビュアーが完了し、review-fix-planning を起動しました）",
        "タブ: pr#445（w1:t1）",
        "- r1: completed（種別 claude、エージェント pr445-r1-claude、ペイン w1:p1）"
        " 成果物 reviews/usaturn/maatlog-poc/#445-feat-x/claude.md",
        "- r2: completed（種別 devin、エージェント pr445-r2-devin、ペイン w1:p2）"
        " 成果物 reviews/usaturn/maatlog-poc/#445-feat-x/devin.md",
        "- planner: completed（種別 claude、エージェント pr445-plan-claude、ペイン w1:p3）",
    ]
    assert "launch-" not in captured.out
    assert _args(fake, "create_tab") == [("pr#445", str(repo))]


def test_launch_failure_reports_review_failed_with_escaped_pane_output(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a", "launch-b", review=600)
    clock = ScheduledClock()
    fake = FakeHerdr(
        clock,
        {"launch-a": [_reviewer("claude")], "launch-b": [LaunchFailure(output="\x1b[31mlauncher failed\x1b[0m")]},
    )
    # 起動待ちは r2 の検出待ちの上限 120 秒まで続くため、r1 の送信は 120 秒ごろ（test_orchestrator と同じ値）
    _save_at(clock, 320.0, repo / REVIEW_DIR / "claude.md")

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    out = capsys.readouterr().out
    assert code == EXIT_RUN_FAILED
    assert "結果: review_failed（完了しなかったレビュアーがあるため、review-fix-planning を起動していません）" in out
    assert "- r1: completed（種別 claude" in out
    assert "- r2: launch_failed（種別 -、エージェント -、ペイン w1:p2）" in out
    assert "\n    \\x1b[31mlauncher failed\\x1b[0m" in out
    assert "\x1b" not in out
    assert README_SECTION in out
    assert "- planner:" not in out


@pytest.mark.parametrize("kind", ["unknown", "codex"])  # 判定できない種別と、書式表に無い種別
def test_kind_unresolved_shows_the_position_instead_of_the_launch_command(
    repo: Path, home: Path, kind: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "TOKEN=abc123 launch-a", review=600)
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"TOKEN=abc123 launch-a": [AgentScript(kind=kind)]})

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    captured = capsys.readouterr()
    assert code == EXIT_RUN_FAILED
    assert f"- r1: kind_unresolved（種別 {kind}、" in captured.out
    assert "（起動コマンド: <r1 の起動コマンド>、判定された種別: " in captured.out
    assert "abc123" not in captured.out + captured.err


@pytest.mark.parametrize(
    ("command", "output", "shown"),
    [
        (
            "TOKEN=abc123 launch-a",
            "╰─ 20:43:38 ❯ TOKEN=abc123 launch-a\n[launch-a] ERROR: key is not set",
            "\n    ╰─ 20:43:38 ❯ <r1 の起動コマンド>\n    [launch-a] ERROR: key is not set",
        ),
        # 空白で区切られた語だけを伏せる。短いコマンドを含む cursor や /dev/cur は診断のまま残す
        (
            "cur",
            "❯ cur\ncursor-agent: /dev/cur not found",
            "\n    ❯ <r1 の起動コマンド>\n    cursor-agent: /dev/cur not found",
        ),
    ],
)
def test_launch_failure_hides_the_typed_launch_command_in_the_pane_output(
    repo: Path, home: Path, command: str, output: str, shown: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, command, review=600)
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {command: [LaunchFailure(output=output)]})

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    out = capsys.readouterr().out
    assert code == EXIT_RUN_FAILED
    assert shown in out
    assert "abc123" not in out


@pytest.mark.parametrize("env", [{}, {"HERDR_ENV": "0", "HERDR_WORKSPACE_ID": "w1"}])
def test_outside_herdr_stops_before_reading_config_or_creating_a_client(
    repo: Path, home: Path, env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    # 個人設定を置いていないため、読み込みまで進めば終了コードは 2 になる
    assert _run_cli(["445"], repo=repo, home=home, env=env) == EXIT_OUTSIDE_HERDR
    assert "herdr のペインの中で実行してください（HERDR_ENV=1 ではありません）" in capsys.readouterr().err


@pytest.mark.parametrize("env", [{"HERDR_ENV": "1"}, {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": " "}])
def test_missing_workspace_id_is_outside_herdr(
    repo: Path, home: Path, env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run_cli(["445"], repo=repo, home=home, env=env) == EXIT_OUTSIDE_HERDR
    assert "HERDR_WORKSPACE_ID が設定されていません" in capsys.readouterr().err


def test_unusable_workspace_id_is_outside_herdr(repo: Path, home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write_config(home, "launch-a")

    def make_client(workspace_id: str) -> HerdrClient:
        raise ValueError("workspace_id must not start with '-'")

    code = run(["445"], env=_herdr_env(), cwd=repo, home=home, make_client=make_client, clock=ScheduledClock())

    assert code == EXIT_OUTSIDE_HERDR
    assert "HERDR_WORKSPACE_ID の値を使えません: workspace_id must not start with '-'" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("spec", "message"), [("abc", "PR の指定を解釈できません"), ("someone/else#1", "対象外のリポジトリです")]
)
def test_invalid_pr_spec_is_a_usage_error(
    repo: Path, home: Path, spec: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run_cli([spec], repo=repo, home=home) == EXIT_USAGE
    assert message in capsys.readouterr().err


def test_missing_argument_is_a_usage_error(repo: Path, home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run_cli([], repo=repo, home=home) == EXIT_USAGE
    assert "usage: herdr-pr-review" in capsys.readouterr().err


def test_help_exits_zero(repo: Path, home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run_cli(["--help"], repo=repo, home=home) == EXIT_OK
    assert "usage: herdr-pr-review" in capsys.readouterr().out


def test_running_outside_the_parent_checkout_is_a_usage_error(
    tmp_path: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = _init_repo(tmp_path / "other", origin="https://github.com/usaturn/maatlog.git")
    assert _run_cli(["445"], repo=other, home=home) == EXIT_USAGE
    assert "親リポジトリ usaturn/maatlog-poc の checkout の中で実行してください" in capsys.readouterr().err


def test_missing_config_shows_the_template_and_how_to_create_it(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = _run_cli(["445"], repo=repo, home=home)

    err = capsys.readouterr().err
    config = home / ".config" / "herdr-pr-review" / "config.toml"
    template = repo / ".devcontainer" / "herdr-pr-review.toml"
    assert code == EXIT_USAGE
    assert f"{config}: 個人設定が見つかりません" in err
    assert f"mkdir -p {config.parent} && cp {template} {config}" in err


def test_dangling_config_symlink_is_reported_without_a_copy_command(
    repo: Path, home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # install は壊れた symlink を残す。cp はそのリンクへ書き込まないため、案内しても失敗する
    config = home / ".config" / "herdr-pr-review" / "config.toml"
    config.parent.mkdir(parents=True)
    target = tmp_path / "dotfiles" / "herdr-pr-review.toml"
    config.symlink_to(target)

    code = _run_cli(["445"], repo=repo, home=home)

    err = capsys.readouterr().err
    assert code == EXIT_USAGE
    assert f"{config}: 個人設定が見つかりません" in err
    assert f"個人設定の場所は壊れた symlink です（リンク先: {target}）。" in err
    assert "リンク先に個人設定を置くか、リンクを直してください" in err
    assert "&& cp" not in err


def test_relative_config_path_is_resolved_from_the_working_directory(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _herdr_env(HERDR_PR_REVIEW_CONFIG="conf/review.toml")
    assert _run_cli(["445"], repo=repo, home=home, env=env) == EXIT_USAGE
    assert f"{repo / 'conf' / 'review.toml'}: 個人設定が見つかりません" in capsys.readouterr().err


def test_invalid_config_shows_the_positions_without_the_commands(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "TOKEN=abc123 launch", "TOKEN=abc123  launch")

    code = _run_cli(["445"], repo=repo, home=home)

    err = capsys.readouterr().err
    assert code == EXIT_USAGE
    assert "同じ起動コマンドのレビュアーがいます（1・2 番目）" in err
    assert "abc123" not in err
    assert "Traceback" not in err


@pytest.mark.parametrize("commands", [("alpha", "beta"), ("alpha", "beta", "gamma")])
def test_reviewer_commands_and_count_follow_the_config(
    repo: Path, home: Path, commands: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, *commands, planner="alpha")
    clock = ScheduledClock()
    kinds = ("claude", "devin", "pi")
    launches: dict[str, list[AgentScript | LaunchFailure]] = {
        command: [_reviewer(kind)] for command, kind in zip(commands, kinds, strict=False)
    }
    launches["alpha"].append(AgentScript(kind="claude"))
    for position, kind in enumerate(kinds[: len(commands)], start=1):
        _save_at(clock, _sent_at(position) + 200.0, repo / REVIEW_DIR / f"{kind}.md")
    fake = FakeHerdr(clock, launches)

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    assert code == EXIT_OK, capsys.readouterr()
    runs = _args(fake, "run_in_pane")
    assert [command for _, command in runs] == [*commands, "alpha"]
    assert len({pane for pane, _ in runs}) == len(commands) + 1


def test_existing_tab_stops_without_creating_anything(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a")
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {}, existing_tabs=[TabInfo(tab_id="w1:t9", workspace_id="w1", label="pr#445")])

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    err = capsys.readouterr().err
    assert code == EXIT_FAILED
    assert "何も作らずに停止しました" in err
    assert "前回のタブとエージェントを閉じてから再実行してください" in err
    assert _args(fake, "create_tab") == []


def test_herdr_failure_before_creating_reports_nothing_created(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a")
    clock = ScheduledClock()

    code = _run_cli(["445"], repo=repo, home=home, fake=_ListTabsFails(clock, {}), clock=clock)

    err = capsys.readouterr().err
    assert code == EXIT_FAILED
    assert "herdr の操作に失敗したため停止しました: execution_failed: herdr is not running" in err
    assert "何も作らずに停止しました" in err


def test_herdr_failure_after_creating_the_tab_reports_what_remains(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a", "launch-b")
    clock = ScheduledClock()

    code = _run_cli(["445"], repo=repo, home=home, fake=_SplitFails(clock, {}), clock=clock)

    err = capsys.readouterr().err
    assert code == EXIT_FAILED
    # 実機では外部の操作でペインが閉じられることがあるため、残っているとは断定せず、閉じていないことを示す
    assert "herdr の操作（pane split）に失敗したため停止しました: pane_not_found: pane disappeared" in err
    assert "このコマンドが作ったタブ pr#445（w1:t1）とペイン 1 件は閉じていません" in err
    assert "残っています" not in err
    assert "何も作らずに" not in err


def test_planner_pane_failure_points_to_starting_planning_by_hand(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a")
    clock = ScheduledClock()
    fake = _SplitFails(clock, {"launch-a": [_reviewer("claude")]})  # レビュアー1件なので、分割は planner のペインだけ
    _save_at(clock, _sent_at(1) + 200.0, repo / REVIEW_DIR / "claude.md")

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    out = capsys.readouterr().out
    assert code == EXIT_RUN_FAILED
    assert "結果: planning_failed（全レビュアーは完了しましたが、review-fix-planning を起動できませんでした）" in out
    assert "- planner: launch_failed（種別 -、エージェント -、ペイン -）" in out
    # 全レビューはそろっているため、手で planning を始める手順を示す
    assert f"planning を手で始める手順は {README_SECTION} を参照してください" in out


def test_interrupt_during_the_run_reports_what_remains(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a", "launch-b")
    clock = ScheduledClock()

    code = _run_cli(["445"], repo=repo, home=home, fake=_InterruptedLaunch(clock, {}), clock=clock)

    assert code == EXIT_INTERRUPTED
    err = capsys.readouterr().err
    assert "中断しました。このコマンドが作ったタブ pr#445（w1:t1）とペイン 2 件は閉じていません" in err


@pytest.mark.parametrize(
    ("error", "expected_code"),
    [
        (HerdrError(HerdrErrorCode.TIMEOUT, "herdr did not finish", argv=("herdr", "tab", "create")), EXIT_FAILED),
        (KeyboardInterrupt(), EXIT_INTERRUPTED),
    ],
)
def test_unconfirmed_tab_creation_does_not_claim_nothing_was_created(
    repo: Path, home: Path, error: BaseException, expected_code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a")
    clock = ScheduledClock()
    fake = _CreateTabFails(clock, error, created=True)

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    err = capsys.readouterr().err
    assert code == expected_code
    assert "タブ pr#445 が作られたかを確かめられませんでした。herdr のタブを確認し、あれば閉じてください" in err
    assert "何も作らずに" not in err


def test_rejected_tab_creation_reports_nothing_created(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a")
    clock = ScheduledClock()
    error = HerdrError("workspace_not_found", "workspace w1 not found", argv=("herdr", "tab", "create"), exit_code=1)

    code = _run_cli(["445"], repo=repo, home=home, fake=_CreateTabFails(clock, error, created=False), clock=clock)

    err = capsys.readouterr().err
    assert code == EXIT_FAILED
    assert "何も作らずに停止しました" in err
    assert "確かめられませんでした" not in err


def test_bad_response_after_splitting_reports_the_unconfirmed_pane(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_config(home, "launch-a", "launch-b")
    clock = ScheduledClock()

    code = _run_cli(["445"], repo=repo, home=home, fake=_SplitThenBadResponse(clock, {}), clock=clock)

    err = capsys.readouterr().err
    assert code == EXIT_FAILED
    assert "このコマンドが作ったタブ pr#445（w1:t1）とペイン 1 件は閉じていません" in err
    assert "ほかに、作られたかを確かめられなかったペインが 1 件あります" in err


def test_interrupt_while_printing_the_result_reports_what_remains(
    repo: Path, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(home, "launch-a", review=600)
    clock = ScheduledClock()
    fake = FakeHerdr(clock, {"launch-a": [AgentScript(kind="unknown")]})  # kind_unresolved で RunResult が返る

    def interrupt(*_args: object, **_kwargs: object) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr("tools.herdr_pr_review.cli.format_result", interrupt)

    code = _run_cli(["445"], repo=repo, home=home, fake=fake, clock=clock)

    err = capsys.readouterr().err
    assert code == EXIT_INTERRUPTED
    assert "中断しました。このコマンドが作ったタブ pr#445（w1:t1）とペイン 1 件は閉じていません" in err


REPO_ROOT = Path(__file__).resolve().parents[3]


def _module(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """ラッパーと同じく python -P -m で入口を実行する。herdr の環境変数は渡さない。"""
    env = {key: value for key, value in os.environ.items() if not key.startswith("HERDR")}
    env["PYTHONPATH"] = str(REPO_ROOT)
    return subprocess.run(
        [sys.executable, "-P", "-m", "tools.herdr_pr_review", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_module_entry_prints_help_from_another_directory(tmp_path: Path) -> None:
    result = _module("--help", cwd=tmp_path)
    assert result.returncode == EXIT_OK, result.stderr
    assert "usage: herdr-pr-review" in result.stdout


def test_module_entry_ignores_a_package_of_the_same_name_in_the_working_directory(tmp_path: Path) -> None:
    decoy = tmp_path / "tools" / "herdr_pr_review"
    decoy.mkdir(parents=True)
    (tmp_path / "tools" / "__init__.py").write_text("", encoding="utf-8")
    (decoy / "__init__.py").write_text("", encoding="utf-8")
    (decoy / "__main__.py").write_text("raise SystemExit(99)\n", encoding="utf-8")

    result = _module("445", cwd=tmp_path)

    assert result.returncode == EXIT_OUTSIDE_HERDR, result.stderr
    assert "HERDR_ENV=1 ではありません" in result.stderr
