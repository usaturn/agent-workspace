import json
import math
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from tools.herdr_pr_review.herdr import (
    SETTLED_STATUSES,
    AgentStatus,
    CommandResult,
    HerdrClient,
    HerdrError,
    HerdrErrorCode,
    SplitDirection,
)
from tools.herdr_pr_review.herdr_cli import (
    DEFAULT_COMMAND_TIMEOUT_S,
    NOTIFICATION_SOUND,
    WAIT_GRACE_S,
    CliHerdrClient,
    SubprocessRunner,
)

HERDR_FIXTURES = Path(__file__).parent / "fixtures" / "herdr"
REPO = Path("/workspaces/maatlog")
ECHO_ARGS = "import json, sys; sys.stdout.buffer.write(json.dumps(sys.argv[1:], ensure_ascii=False).encode('utf-8'))"
KINDS = ("claude", "devin", "pi", "cursor")
PANE_OF_KIND = {"claude": "w1:p1", "devin": "w1:p2", "pi": "w1:p3", "cursor": "w1:p4"}
NAME_OF_KIND = {
    "claude": "probe446-r1-claude",
    "devin": "probe446-r2-devin",
    "pi": "probe446-r3-pi",
    "cursor": "probe446-r4-cursor",
}
AGENT_GET_ARGV = ("herdr", "agent", "get", "probe446-r1-claude")
SENTINEL = "SENTINEL-VALUE-NOT-FOR-DISPLAY"


@pytest.fixture(autouse=True)
def no_herdr_on_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """PATH を空のディレクトリにし、テストが実際の herdr を実行できないようにする。"""
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))


def _fixture(name: str) -> CommandResult:
    """probe の envelope fixture を CommandResult として読む。"""
    data = json.loads((HERDR_FIXTURES / name).read_text(encoding="utf-8"))
    assert data["fixture_version"] == 1
    return CommandResult(
        argv=tuple(data["argv"]), exit_code=data["exit_code"], stdout=data["stdout"], stderr=data["stderr"]
    )


class ReplayRunner:
    """応答を順に返し、受けた argv と timeout_s を記録する。check_argv なら応答の argv との完全一致を確かめる。"""

    def __init__(self, *results: CommandResult, check_argv: bool = True) -> None:
        self._results = list(results)
        self._check_argv = check_argv
        self.calls: list[tuple[tuple[str, ...], float | None]] = []

    def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
        self.calls.append((tuple(argv), timeout_s))
        assert self._results, f"unexpected herdr call: {list(argv)}"
        result = self._results.pop(0)
        if self._check_argv:
            assert tuple(argv) == result.argv
        return result

    @property
    def argvs(self) -> list[tuple[str, ...]]:
        return [argv for argv, _ in self.calls]


class RaisingRunner:
    """runner の例外を再現する。"""

    def __init__(self, error: Exception) -> None:
        self._error = error
        self.calls = 0

    def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
        self.calls += 1
        raise self._error


def _herdr_message(result: CommandResult) -> str:
    return json.loads(result.stderr)["error"]["message"]


def _with_result(name: str, change: Callable[[dict[str, Any]], object]) -> CommandResult:
    """fixture の stdout の result を change で変えた応答。異常系を probe の観測から作る。"""
    fixture = _fixture(name)
    envelope = json.loads(fixture.stdout)
    change(envelope["result"])
    return fixture.model_copy(update={"stdout": json.dumps(envelope, ensure_ascii=False) + "\n"})


def _replay(*names: str) -> tuple[CliHerdrClient, ReplayRunner]:
    """fixture を返し、argv の完全一致を確かめるクライアント。"""
    runner = ReplayRunner(*(_fixture(name) for name in names))
    return CliHerdrClient(workspace_id="w1", runner=runner), runner


def _answering(*results: CommandResult) -> tuple[CliHerdrClient, ReplayRunner]:
    """argv を比べずに results を返すクライアント。"""
    runner = ReplayRunner(*results, check_argv=False)
    return CliHerdrClient(workspace_id="w1", runner=runner), runner


# --- SubprocessRunner ---------------------------------------------------------


def test_subprocess_runner_passes_each_value_as_one_argument() -> None:
    values = ["pr#445 レビュー", "/pr-review #445", "a  b", "#comment", "日本語", "$HOME", "'quoted' \"double\""]
    argv = [sys.executable, "-c", ECHO_ARGS, *values]
    result = SubprocessRunner()(argv, timeout_s=30.0)
    assert (result.argv, result.exit_code, result.stderr) == (tuple(argv), 0, "")
    assert json.loads(result.stdout) == values


def test_subprocess_runner_captures_exit_code_and_both_streams() -> None:
    code = "import sys; sys.stdout.write('out'); sys.stderr.write('bad\\n'); sys.exit(3)"
    result = SubprocessRunner()([sys.executable, "-c", code], timeout_s=30.0)
    assert (result.exit_code, result.stdout, result.stderr) == (3, "out", "bad\n")


def test_subprocess_runner_replaces_invalid_utf8_and_closes_stdin() -> None:
    code = "import sys; data = sys.stdin.read(); sys.stdout.buffer.write(b'ok\\xff' + repr(data).encode())"
    result = SubprocessRunner()([sys.executable, "-c", code], timeout_s=30.0)
    assert result.stdout == "ok�''"


def test_subprocess_runner_accepts_no_limit() -> None:
    result = SubprocessRunner()([sys.executable, "-c", "pass"], timeout_s=None)
    assert result.exit_code == 0


def test_subprocess_runner_raises_timeout_expired() -> None:
    with pytest.raises(subprocess.TimeoutExpired):
        SubprocessRunner()([sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=0.5)


def test_replay_runner_reads_probe_fixture() -> None:
    runner = ReplayRunner(_fixture("pane_run.json"))
    assert runner(["herdr", "pane", "run", "w1:p1", "ccd"], timeout_s=1.0).exit_code == 0
    assert runner.argvs == [("herdr", "pane", "run", "w1:p1", "ccd")]


# --- 構築と実行の解釈 -----------------------------------------------------------


def test_client_satisfies_protocol_without_running_herdr() -> None:
    runner = ReplayRunner()
    client: HerdrClient = CliHerdrClient(workspace_id="w1", runner=runner)
    assert isinstance(client, CliHerdrClient)
    assert runner.calls == []


@pytest.mark.parametrize(
    ("workspace_id", "executable"),
    [
        ("", "herdr"),
        ("   ", "herdr"),
        ("w\n1", "herdr"),
        ("-w1", "herdr"),
        ("w1", ""),
        ("w1", "-herdr"),
        ("w1", "her\x00dr"),
    ],
)
def test_constructor_rejects_invalid_values(workspace_id: str, executable: str) -> None:
    with pytest.raises(ValueError):
        CliHerdrClient(workspace_id=workspace_id, executable=executable, runner=ReplayRunner())


def test_default_runner_reports_missing_executable(tmp_path: Path) -> None:
    for executable in ("herdr", str(tmp_path / "missing-herdr")):
        client = CliHerdrClient(workspace_id="w1", executable=executable)
        with pytest.raises(HerdrError) as caught:
            client.list_agents()
        assert (caught.value.code, caught.value.exit_code) == (HerdrErrorCode.EXECUTION_FAILED, None)
        assert caught.value.message == "herdr を実行できません: No such file or directory"


@pytest.mark.parametrize("kind", KINDS)
def test_get_agent_replays_each_kind(kind: str) -> None:
    client, runner = _replay(f"agent_get_{kind}.json")
    info = client.get_agent(NAME_OF_KIND[kind])
    assert (info.agent, info.agent_status, info.name, info.pane_id, info.tab_id, info.workspace_id) == (
        kind,
        AgentStatus.IDLE,
        NAME_OF_KIND[kind],
        PANE_OF_KIND[kind],
        "w1:t1",
        "w1",
    )
    assert info.model_extra is not None and "agent_session" in info.model_extra
    assert runner.calls[0][1] == DEFAULT_COMMAND_TIMEOUT_S


def test_explain_agent_parses_flat_json_and_keeps_the_call_bounded() -> None:
    argv = ("herdr", "agent", "explain", "w1:p1", "--json")
    payload = {
        "agent": "claude",
        "state": "idle",
        "matched_rule": {"id": "live_prompt_box", "state": "idle", "region": "prompt_box_body", "priority": 950},
        "visible_idle": True,
        "screen_detection_skipped": False,
        "skip_state_update": False,
        "fallback_reason": None,
        "manifest_version": "2026.09.11.1",
    }
    runner = ReplayRunner(CommandResult(argv=argv, exit_code=0, stdout=json.dumps(payload), stderr=""))
    client = CliHerdrClient(workspace_id="w1", runner=runner)

    explanation = client.explain_agent("w1:p1", timeout_s=0.25)

    assert explanation.agent == "claude"
    assert explanation.state is AgentStatus.IDLE
    assert explanation.matched_rule is not None and explanation.matched_rule.id == "live_prompt_box"
    assert explanation.model_extra is not None and explanation.model_extra["manifest_version"] == "2026.09.11.1"
    assert runner.calls == [(argv, 0.25)]


@pytest.mark.parametrize(
    "stdout",
    [
        "not-json",
        "null",
        "{}",
        "NaN",
        '{"agent":"claude","state":"idle","matched_rule":null,"visible_idle":true,'
        '"screen_detection_skipped":false,"skip_state_update":false}',
    ],
)
def test_explain_agent_rejects_malformed_or_incomplete_evidence(stdout: str) -> None:
    argv = ("herdr", "agent", "explain", "w1:p1", "--json")
    runner = ReplayRunner(CommandResult(argv=argv, exit_code=0, stdout=stdout, stderr=""))
    client = CliHerdrClient(workspace_id="w1", runner=runner)

    with pytest.raises(HerdrError) as caught:
        client.explain_agent("w1:p1", timeout_s=1)

    assert caught.value.code == HerdrErrorCode.INVALID_RESPONSE
    assert caught.value.argv == argv


@pytest.mark.parametrize("timeout_s", [0, -1, math.inf, math.nan])
def test_startup_observation_rejects_nonfinite_or_nonpositive_timeout(timeout_s: float) -> None:
    runner = ReplayRunner()
    client = CliHerdrClient(workspace_id="w1", runner=runner)

    with pytest.raises(ValueError):
        client.get_agent("w1:p1", timeout_s=timeout_s)
    with pytest.raises(ValueError):
        client.explain_agent("w1:p1", timeout_s=timeout_s)
    assert runner.calls == []


def test_list_agents_replays_named_and_empty_lists() -> None:
    client, runner = _replay("agent_list.json", "agent_list_after_launch_failure.json")
    agents = client.list_agents()
    assert {agent.agent: agent.name for agent in agents} == NAME_OF_KIND
    pi = next(agent for agent in agents if agent.agent == "pi")
    assert pi.model_extra is not None and pi.model_extra["screen_detection_skipped"] is True
    assert client.list_agents() == ()
    assert runner.argvs == [("herdr", "agent", "list"), ("herdr", "agent", "list")]


def test_list_agents_keeps_unnamed_agents() -> None:
    client, _ = _answering(_with_result("agent_list.json", lambda result: result["agents"][0].pop("name")))
    agents = client.list_agents()
    assert agents[0].name is None
    assert len(agents) == 4


ErrorCase = tuple[str, Callable[[CliHerdrClient], object], HerdrErrorCode]
FIXTURE_ERRORS: list[ErrorCase] = [
    (
        "error_agent_not_found.json",
        lambda client: client.get_agent("probe446-missing"),
        HerdrErrorCode.AGENT_NOT_FOUND,
    ),
    ("agent_get_shell_pane.json", lambda client: client.get_agent("w1:p1"), HerdrErrorCode.AGENT_NOT_FOUND),
    ("agent_get_after_launch_failure.json", lambda client: client.get_agent("w1:p3"), HerdrErrorCode.AGENT_NOT_FOUND),
    (
        "agent_wait_after_launch_claude.json",
        lambda client: client.wait_agent("w1:p1", timeout_ms=180_000),
        HerdrErrorCode.AGENT_NOT_FOUND,
    ),
    (
        "agent_wait_after_launch_devin.json",
        lambda client: client.wait_agent("w1:p2", timeout_ms=180_000),
        HerdrErrorCode.AGENT_NOT_FOUND,
    ),
    (
        "agent_wait_after_launch_pi.json",
        lambda client: client.wait_agent("w1:p3", timeout_ms=180_000),
        HerdrErrorCode.AGENT_NOT_FOUND,
    ),
    (
        "agent_wait_after_launch_cursor.json",
        lambda client: client.wait_agent("w1:p4", timeout_ms=180_000),
        HerdrErrorCode.AGENT_NOT_FOUND,
    ),
    (
        "agent_wait_after_launch_failure.json",
        lambda client: client.wait_agent("w1:p3", timeout_ms=5000),
        HerdrErrorCode.AGENT_NOT_FOUND,
    ),
    (
        "error_agent_wait_timeout.json",
        lambda client: client.wait_agent("probe446-r1-claude", timeout_ms=2000, until=AgentStatus.BLOCKED),
        HerdrErrorCode.TIMEOUT,
    ),
    (
        "error_agent_rename_invalid_name.json",
        lambda client: client.rename_agent("probe446-r4-cursor", "Probe446-Upper"),
        HerdrErrorCode.INVALID_AGENT_NAME,
    ),
    (
        "error_agent_rename_duplicate.json",
        lambda client: client.rename_agent("probe446-r4-cursor", "probe446-r1-claude"),
        HerdrErrorCode.AGENT_NAME_TAKEN,
    ),
    (
        "error_agent_prompt_timeout.json",
        lambda client: client.prompt_agent("probe446-r1-claude", "Reply with exactly: probe446-ok", timeout_ms=1000),
        HerdrErrorCode.TIMEOUT,
    ),
    (
        "error_agent_prompt_stalled.json",
        lambda client: client.prompt_agent("probe446-r1-claude", "/help", timeout_ms=30_000),
        HerdrErrorCode.AGENT_PROMPT_STALLED,
    ),
]


@pytest.mark.parametrize(("name", "call", "code"), FIXTURE_ERRORS)
def test_error_fixtures_become_herdr_errors(
    name: str, call: Callable[[CliHerdrClient], object], code: HerdrErrorCode
) -> None:
    client, runner = _replay(name)
    with pytest.raises(HerdrError) as caught:
        call(client)
    fixture = _fixture(name)
    assert (caught.value.code, caught.value.message) == (code, _herdr_message(fixture))
    assert str(caught.value) == f"{code}: {_herdr_message(fixture)}"
    assert caught.value.argv == fixture.argv == runner.argvs[0]
    assert caught.value.exit_code == 1


def test_usage_error_fixture_becomes_cli_usage() -> None:
    client, runner = _answering(_fixture("error_cli_usage.json"))
    with pytest.raises(HerdrError) as caught:
        client.get_agent("probe446-r1-claude")
    assert (caught.value.code, caught.value.message, caught.value.exit_code) == (
        HerdrErrorCode.CLI_USAGE,
        "usage: herdr agent get <target>",
        2,
    )
    assert caught.value.argv == runner.argvs[0] == AGENT_GET_ARGV


@pytest.mark.parametrize(
    ("exit_code", "stderr", "code", "message"),
    [
        (
            1,
            "thread panicked\nat src/main.rs\n",
            "execution_failed",
            "herdr が終了コード 1 で終了しました: thread panicked",
        ),
        (1, "", "execution_failed", "herdr が終了コード 1 で終了しました"),
        (1, "x" * 500, "execution_failed", "herdr が終了コード 1 で終了しました: " + "x" * 200),
        (-9, "", "execution_failed", "herdr が終了コード -9 で終了しました"),
        (2, "", "cli_usage", "herdr が構文エラー（終了コード 2）で終了しました"),
        (
            1,
            '{"error":{"code":"agent_blocked","message":"agent is blocked"},"id":"cli:agent:get"}\n',
            "agent_blocked",
            "agent is blocked",
        ),
        (
            1,
            '{"error":{"code":"future_code","message":"new failure"},"id":"cli:agent:get"}\n',
            "future_code",
            "new failure",
        ),
        (2, '{"error":{"code":"timeout","message":"late"},"id":"cli:agent:get"}\n', "timeout", "late"),
        (
            1,
            '{"error":{"code":"agent_not_found"},"id":"cli:agent:get"}\n',
            "execution_failed",
            'herdr が終了コード 1 で終了しました: {"error":{"code":"agent_not_found"},"id":"cli:agent:get"}',
        ),
    ],
)
def test_nonzero_exit_is_never_success(exit_code: int, stderr: str, code: str, message: str) -> None:
    success_stdout = _fixture("agent_get_claude.json").stdout
    client, _ = _answering(
        CommandResult(argv=AGENT_GET_ARGV, exit_code=exit_code, stdout=success_stdout, stderr=stderr)
    )
    with pytest.raises(HerdrError) as caught:
        client.get_agent("probe446-r1-claude")
    assert (caught.value.code, caught.value.message, caught.value.exit_code) == (code, message, exit_code)
    assert caught.value.argv == AGENT_GET_ARGV


@pytest.mark.parametrize(
    ("error", "code", "message"),
    [
        (
            subprocess.TimeoutExpired(["herdr", "agent", "get", SENTINEL], 30.0),
            HerdrErrorCode.TIMEOUT,
            "herdr が 30 秒以内に終了しませんでした",
        ),
        (
            FileNotFoundError(2, "No such file or directory"),
            HerdrErrorCode.EXECUTION_FAILED,
            "herdr を実行できません: No such file or directory",
        ),
        (
            PermissionError(13, "Permission denied"),
            HerdrErrorCode.EXECUTION_FAILED,
            "herdr を実行できません: Permission denied",
        ),
        (OSError(), HerdrErrorCode.EXECUTION_FAILED, "herdr を実行できません: OSError"),
        (
            subprocess.SubprocessError(SENTINEL),
            HerdrErrorCode.EXECUTION_FAILED,
            "herdr を実行できません: SubprocessError",
        ),
    ],
)
def test_runner_exceptions_become_herdr_errors(error: Exception, code: HerdrErrorCode, message: str) -> None:
    client = CliHerdrClient(workspace_id="w1", runner=RaisingRunner(error))
    with pytest.raises(HerdrError) as caught:
        client.get_agent("probe446-r1-claude")
    assert (caught.value.code, caught.value.message, caught.value.exit_code) == (code, message, None)
    assert caught.value.argv == AGENT_GET_ARGV
    assert caught.value.__cause__ is error
    assert SENTINEL not in str(caught.value)


def test_runner_herdr_error_passes_through_and_test_bugs_are_not_hidden() -> None:
    original = HerdrError("custom", "from runner")
    with pytest.raises(HerdrError) as caught:
        CliHerdrClient(workspace_id="w1", runner=RaisingRunner(original)).list_agents()
    assert caught.value is original
    with pytest.raises(AssertionError):
        CliHerdrClient(workspace_id="w1", runner=RaisingRunner(AssertionError("test bug"))).list_agents()


@pytest.mark.parametrize(
    "stdout",
    [
        "",
        "not json\n",
        'warning: slow server\n{"id":"cli:agent:get","result":{}}\n',
        '{"id":"cli:agent:get","result":{"agent":',
        '{"id":"cli:agent:get","result":{"type":"agent_info","agent":{"agent_status":NaN}}}\n',
        "[]\n",
        '"agent_info"\n',
        '{"id":"cli:agent:get"}\n',
        '{"id":"cli:agent:get","result":"agent_info"}\n',
    ],
)
def test_malformed_stdout_is_invalid_response(stdout: str) -> None:
    client, _ = _answering(_fixture("agent_get_claude.json").model_copy(update={"stdout": stdout}))
    with pytest.raises(HerdrError) as caught:
        client.get_agent("probe446-r1-claude")
    assert (caught.value.code, caught.value.exit_code) == (HerdrErrorCode.INVALID_RESPONSE, 0)
    assert caught.value.argv == AGENT_GET_ARGV


AGENT_CHANGES: list[Callable[[dict[str, Any]], object]] = [
    lambda result: result["agent"].pop("agent_status"),
    lambda result: result["agent"].pop("workspace_id"),
    lambda result: result["agent"].update(pane_id=[SENTINEL]),
    lambda result: result["agent"].update(agent_status=SENTINEL),
    lambda result: result["agent"].update(agent_status="sleeping"),
    lambda result: result["agent"].update(name={"value": SENTINEL}),
    lambda result: result.update(type=SENTINEL),
    lambda result: result.pop("agent"),
]


@pytest.mark.parametrize("change", AGENT_CHANGES)
def test_unexpected_agent_fields_are_invalid_response_without_values(
    change: Callable[[dict[str, Any]], object],
) -> None:
    client, _ = _answering(_with_result("agent_get_claude.json", change))
    with pytest.raises(HerdrError) as caught:
        client.get_agent("probe446-r1-claude")
    assert caught.value.code == HerdrErrorCode.INVALID_RESPONSE
    assert caught.value.message.startswith("応答が想定した型に合いません: ")
    assert SENTINEL not in str(caught.value)


# --- 各メソッドの fixture 再生 ---------------------------------------------------


def test_create_tab_replays_fixture() -> None:
    client, runner = _replay("tab_create.json")
    created = client.create_tab(label="probe446", cwd=REPO)
    assert (created.tab.tab_id, created.tab.label, created.tab.workspace_id) == ("w1:t1", "probe446", "w1")
    assert (created.root_pane.pane_id, created.root_pane.tab_id) == ("w1:p1", "w1:t1")
    assert runner.calls[0][1] == DEFAULT_COMMAND_TIMEOUT_S


def test_list_tabs_replays_fixture() -> None:
    client, _ = _replay("tab_list.json")
    tabs = client.list_tabs()
    assert [(tab.tab_id, tab.label) for tab in tabs] == [("w1:t1", "probe446")]
    assert tabs[0].model_extra is not None and tabs[0].model_extra["pane_count"] == 4


@pytest.mark.parametrize(
    ("name", "pane_id", "direction", "created"),
    [
        ("pane_split_right.json", "w1:p1", SplitDirection.RIGHT, "w1:p2"),
        ("pane_split_down_left.json", "w1:p1", SplitDirection.DOWN, "w1:p3"),
        ("pane_split_down_right.json", "w1:p2", SplitDirection.DOWN, "w1:p4"),
    ],
)
def test_split_pane_replays_fixture(name: str, pane_id: str, direction: SplitDirection, created: str) -> None:
    client, _ = _replay(name)
    pane = client.split_pane(pane_id, direction=direction, cwd=REPO)
    assert (pane.pane_id, pane.tab_id, pane.workspace_id) == (created, "w1:t1", "w1")


def test_run_in_pane_replays_fixture_and_reports_failure() -> None:
    client, runner = _replay("pane_run.json")
    client.run_in_pane("w1:p1", "ccd")
    assert runner.argvs == [("herdr", "pane", "run", "w1:p1", "ccd")]
    failed = CommandResult(
        argv=("herdr", "pane", "run", "w1:p999999", "ccd"),
        exit_code=1,
        stdout="",
        stderr=_fixture("error_pane_not_found.json").stderr,
    )
    client, _ = _answering(failed)
    with pytest.raises(HerdrError) as caught:
        client.run_in_pane("w1:p999999", "ccd")
    assert caught.value.code == HerdrErrorCode.PANE_NOT_FOUND


def test_read_pane_returns_terminal_text() -> None:
    client, _ = _replay("pane_read_piccd_missing_key.json")
    text = client.read_pane("w1:p3", lines=40)
    assert text == _fixture("pane_read_piccd_missing_key.json").stdout
    assert "[piccd] ERROR: COMMANDCODE_API_KEY is not set." in text


def test_read_pane_of_missing_pane_is_pane_not_found() -> None:
    client, runner = _answering(_fixture("error_pane_not_found.json"))
    with pytest.raises(HerdrError) as caught:
        client.read_pane("w1:p999999", lines=40)
    assert (caught.value.code, caught.value.message) == (HerdrErrorCode.PANE_NOT_FOUND, "pane w1:p999999 not found")
    assert runner.argvs == [("herdr", "pane", "read", "w1:p999999", "--source", "recent-unwrapped", "--lines", "40")]


@pytest.mark.parametrize("kind", KINDS)
def test_wait_agent_after_detect_replays_unnamed_idle_agent(kind: str) -> None:
    client, runner = _replay(f"agent_wait_after_detect_{kind}.json")
    info = client.wait_agent(PANE_OF_KIND[kind], timeout_ms=180_000)
    assert (info.agent, info.agent_status, info.name) == (kind, AgentStatus.IDLE, None)
    assert runner.calls[0][1] == 180 + WAIT_GRACE_S


def test_wait_agent_replays_named_idle_agent() -> None:
    client, _ = _replay("agent_wait_idle.json")
    info = client.wait_agent("probe446-r1-claude", timeout_ms=10_000)
    assert (info.agent_status, info.name) == (AgentStatus.IDLE, "probe446-r1-claude")


def test_rename_agent_replays_fixture() -> None:
    client, _ = _replay("agent_rename.json")
    info = client.rename_agent("w1:p1", "probe446-r1-claude")
    assert (info.agent, info.name, info.pane_id) == ("claude", "probe446-r1-claude", "w1:p1")


@pytest.mark.parametrize("skill", ["pr_review", "review_fix_planning"])
@pytest.mark.parametrize("kind", KINDS)
def test_prompt_agent_replays_each_kind_with_a_single_call(kind: str, skill: str) -> None:
    name = f"agent_prompt_{kind}_{skill}.json"
    fixture = _fixture(name)
    _, _, _, target, text, _, _, timeout = fixture.argv
    client, runner = _replay(name)
    info = client.prompt_agent(target, text, timeout_ms=int(timeout))
    assert (info.agent, info.agent_status, info.name) == (kind, AgentStatus.DONE, NAME_OF_KIND[kind])
    # 送信の回避手順を適用しないので、herdr の実行は agent prompt の1回だけ
    assert runner.calls == [(fixture.argv, int(timeout) / 1000 + WAIT_GRACE_S)]


def test_notify_replays_fixture_with_sound_none() -> None:
    client, runner = _replay("notification_show.json")
    client.notify("probe446", body="herdr probe notification test (#447)")
    assert runner.argvs[0][-2:] == ("--sound", NOTIFICATION_SOUND)


# --- 状態と応答の型の検査 ---------------------------------------------------------


@pytest.mark.parametrize("status", sorted(SETTLED_STATUSES))
def test_wait_agent_accepts_settled_statuses(status: AgentStatus) -> None:
    changed = _with_result("agent_wait_idle.json", lambda result: result["agent"].update(agent_status=status.value))
    client, _ = _answering(changed)
    assert client.wait_agent("probe446-r1-claude", timeout_ms=10_000).agent_status is status


StatusCase = tuple[str, Callable[[CliHerdrClient], object], str]
UNEXPECTED_STATUS: list[StatusCase] = [
    ("agent_wait_idle.json", lambda client: client.wait_agent("probe446-r1-claude", timeout_ms=10_000), "working"),
    ("agent_wait_idle.json", lambda client: client.wait_agent("probe446-r1-claude", timeout_ms=10_000), "unknown"),
    (
        "agent_wait_idle.json",
        lambda client: client.wait_agent("probe446-r1-claude", timeout_ms=2000, until=AgentStatus.BLOCKED),
        "idle",
    ),
    (
        "agent_prompt_claude_pr_review.json",
        lambda client: client.prompt_agent("probe446-r1-claude", "/pr-review #999999", timeout_ms=600_000),
        "working",
    ),
    (
        "agent_prompt_claude_pr_review.json",
        lambda client: client.prompt_agent("probe446-r1-claude", "/pr-review #999999", timeout_ms=600_000),
        "unknown",
    ),
]


@pytest.mark.parametrize(("name", "call", "status"), UNEXPECTED_STATUS)
def test_unexpected_status_is_not_success(name: str, call: Callable[[CliHerdrClient], object], status: str) -> None:
    client, _ = _answering(_with_result(name, lambda result: result["agent"].update(agent_status=status)))
    with pytest.raises(HerdrError) as caught:
        call(client)
    assert caught.value.code == HerdrErrorCode.INVALID_RESPONSE
    assert caught.value.message.startswith(f"エージェントの状態 {status} は想定した状態")


def test_rename_agent_rejects_response_with_another_name() -> None:
    client, _ = _answering(_fixture("agent_rename.json"))
    with pytest.raises(HerdrError) as caught:
        client.rename_agent("w1:p1", "probe446-other")
    assert caught.value.code == HerdrErrorCode.INVALID_RESPONSE


WrongResultCase = tuple[str, Callable[[CliHerdrClient], object]]
WRONG_RESULT: list[WrongResultCase] = [
    ("agent_get_claude.json", lambda client: client.create_tab(label="probe446", cwd=REPO)),
    ("tab_create.json", lambda client: client.list_tabs()),
    ("tab_list.json", lambda client: client.split_pane("w1:p1", direction=SplitDirection.RIGHT, cwd=REPO)),
    ("agent_get_claude.json", lambda client: client.list_agents()),
    ("tab_create.json", lambda client: client.get_agent("probe446-r1-claude")),
    ("agent_prompt_claude_pr_review.json", lambda client: client.wait_agent("probe446-r1-claude", timeout_ms=10_000)),
    ("agent_prompt_claude_pr_review.json", lambda client: client.rename_agent("w1:p1", "probe446-r1-claude")),
    (
        "agent_get_claude.json",
        lambda client: client.prompt_agent("probe446-r1-claude", "/pr-review #1", timeout_ms=600_000),
    ),
    ("tab_list.json", lambda client: client.notify("probe446", body="x")),
]


@pytest.mark.parametrize(("name", "call"), WRONG_RESULT)
def test_result_of_another_command_is_invalid_response(name: str, call: Callable[[CliHerdrClient], object]) -> None:
    client, _ = _answering(_fixture(name))
    with pytest.raises(HerdrError) as caught:
        call(client)
    assert caught.value.code == HerdrErrorCode.INVALID_RESPONSE


# --- 引数と上限時間 -------------------------------------------------------------


def test_values_with_spaces_hash_and_japanese_stay_single_arguments() -> None:
    client, runner = _answering(
        _fixture("tab_create.json"),
        _fixture("pane_split_right.json"),
        _fixture("pane_run.json"),
        _fixture("agent_prompt_claude_pr_review.json"),
        _fixture("notification_show.json"),
    )
    cwd = Path("/tmp/作業 dir #1")
    client.create_tab(label="pr#445 レビュー", cwd=cwd)
    client.split_pane("w1:p1", direction=SplitDirection.DOWN, cwd=cwd)
    client.run_in_pane("w1:p1", "ccd --name 'レビュー 1' $HOME # 起動")
    client.prompt_agent("probe446-r1-claude", "/pr-review #445  日本語 の補足", timeout_ms=15_000)
    client.notify("pr#445 の起動失敗", body="r3 piccd:\n[piccd] ERROR: 鍵が未設定 #1")
    assert runner.argvs == [
        (
            "herdr",
            "tab",
            "create",
            "--workspace",
            "w1",
            "--label",
            "pr#445 レビュー",
            "--cwd",
            "/tmp/作業 dir #1",
            "--no-focus",
        ),
        ("herdr", "pane", "split", "w1:p1", "--direction", "down", "--cwd", "/tmp/作業 dir #1", "--no-focus"),
        ("herdr", "pane", "run", "w1:p1", "ccd --name 'レビュー 1' $HOME # 起動"),
        (
            "herdr",
            "agent",
            "prompt",
            "probe446-r1-claude",
            "/pr-review #445  日本語 の補足",
            "--wait",
            "--timeout",
            "15000",
        ),
        (
            "herdr",
            "notification",
            "show",
            "pr#445 の起動失敗",
            "--body",
            "r3 piccd:\n[piccd] ERROR: 鍵が未設定 #1",
            "--sound",
            "none",
        ),
    ]


REJECTED: list[Callable[[CliHerdrClient], object]] = [
    lambda client: client.create_tab(label="-pr445", cwd=REPO),
    lambda client: client.create_tab(label="  ", cwd=REPO),
    lambda client: client.create_tab(label="pr#445", cwd=Path("relative/dir")),
    lambda client: client.create_tab(label="pr#445", cwd=Path("/tmp/a\nb")),
    lambda client: client.split_pane("w1:p1\n", direction=SplitDirection.RIGHT, cwd=REPO),
    lambda client: client.run_in_pane("w1:p1", "ccd\necho second"),
    lambda client: client.run_in_pane("", "ccd"),
    lambda client: client.read_pane("w1:p1", lines=0),
    lambda client: client.get_agent(""),
    lambda client: client.get_agent("-h"),
    lambda client: client.wait_agent("probe446-r1-claude", timeout_ms=0),
    lambda client: client.rename_agent("w1:p1", "-name"),
    lambda client: client.prompt_agent("probe446-r1-claude", "/pr-review #445\n", timeout_ms=15_000),
    lambda client: client.prompt_agent("probe446-r1-claude", "/pr-review\t#445", timeout_ms=15_000),
    lambda client: client.prompt_agent("probe446-r1-claude", "/pr-review #445", timeout_ms=-1),
    lambda client: client.notify("title\n", body=""),
    lambda client: client.notify("title", body="a\x00b"),
]


@pytest.mark.parametrize("call", REJECTED)
def test_invalid_arguments_raise_value_error_without_running_herdr(call: Callable[[CliHerdrClient], object]) -> None:
    runner = ReplayRunner()
    with pytest.raises(ValueError):
        call(CliHerdrClient(workspace_id="w1", runner=runner))
    assert runner.calls == []


# 起動コマンドと指示は個人設定に由来し、foundation の検証は - 始まりを拒否しない。
# 呼び出し側の誤りを表す ValueError ではなく HerdrError にし、orchestrator がスロットの失敗として扱えるようにする
LEADING_DASH_CONTENT: list[tuple[Callable[[CliHerdrClient], object], str]] = [
    (lambda client: client.run_in_pane("w1:p1", "--help"), "起動コマンド"),
    (lambda client: client.prompt_agent("probe446-r1-claude", "-review #445", timeout_ms=15_000), "指示"),
]


@pytest.mark.parametrize(("call", "what"), LEADING_DASH_CONTENT)
def test_configured_content_starting_with_dash_is_herdr_error_without_running_herdr(
    call: Callable[[CliHerdrClient], object], what: str
) -> None:
    runner = ReplayRunner()
    with pytest.raises(HerdrError) as caught:
        call(CliHerdrClient(workspace_id="w1", runner=runner))
    assert (caught.value.code, caught.value.exit_code) == (HerdrErrorCode.CLI_USAGE, None)
    assert caught.value.message.startswith(f"{what}が - で始まるため")
    assert runner.calls == []


def test_every_call_has_a_finite_timeout() -> None:
    names = [
        "tab_create.json",
        "tab_list.json",
        "pane_split_right.json",
        "pane_run.json",
        "pane_read_piccd_missing_key.json",
        "agent_list.json",
        "agent_get_claude.json",
        "agent_wait_idle.json",
        "agent_rename.json",
        "agent_prompt_claude_pr_review.json",
        "notification_show.json",
    ]
    client, runner = _answering(*(_fixture(name) for name in names))
    client.create_tab(label="pr#445", cwd=REPO)
    client.list_tabs()
    client.split_pane("w1:p1", direction=SplitDirection.RIGHT, cwd=REPO)
    client.run_in_pane("w1:p1", "ccd")
    client.read_pane("w1:p3", lines=40)
    client.list_agents()
    client.get_agent("probe446-r1-claude")
    client.wait_agent("probe446-r1-claude", timeout_ms=120_000)
    client.rename_agent("w1:p1", "probe446-r1-claude")
    client.prompt_agent("probe446-r1-claude", "/pr-review #445", timeout_ms=600_000)
    client.notify("pr#445", body="done")
    timeouts = [timeout for _, timeout in runner.calls]
    assert all(timeout is not None and math.isfinite(timeout) and timeout > 0 for timeout in timeouts)
    default = DEFAULT_COMMAND_TIMEOUT_S
    assert timeouts == [default] * 7 + [120 + WAIT_GRACE_S, default, 600 + WAIT_GRACE_S, default]


def test_prompt_process_timeout_is_timeout_without_exit_code() -> None:
    error = subprocess.TimeoutExpired(["herdr", "agent", "prompt"], 25.0)
    client = CliHerdrClient(workspace_id="w1", runner=RaisingRunner(error))
    with pytest.raises(HerdrError) as caught:
        client.prompt_agent("pr445-r1-claude", "/pr-review #445", timeout_ms=15_000)
    assert (caught.value.code, caught.value.exit_code) == (HerdrErrorCode.TIMEOUT, None)
    assert caught.value.message == "herdr が 25 秒以内に終了しませんでした"
    assert "/pr-review" not in str(caught.value)


# --- Loop-owned resource operations -----------------------------------------


def test_list_panes_and_close_operations_use_observed_herdr_cli_shapes() -> None:
    runner = ReplayRunner(
        _fixture("pane_list_loop.json"),
        _fixture("pane_close_loop.json"),
        _fixture("tab_close_loop.json"),
    )
    client = CliHerdrClient(workspace_id="w1", runner=runner)

    panes = client.list_panes()
    client.close_pane("w1:p1")
    client.close_tab("w1:t1")

    assert [(pane.pane_id, pane.tab_id, pane.workspace_id) for pane in panes] == [("w1:p1", "w1:t1", "w1")]
    assert runner.argvs == [
        ("herdr", "pane", "list", "--workspace", "w1"),
        ("herdr", "pane", "close", "w1:p1"),
        ("herdr", "tab", "close", "w1:t1"),
    ]


def test_resource_close_rejects_non_ok_success_envelope() -> None:
    fixture = _fixture("pane_close_loop.json")
    envelope = json.loads(fixture.stdout)
    envelope["result"]["type"] = "unexpected"
    runner = ReplayRunner(fixture.model_copy(update={"stdout": json.dumps(envelope)}))
    client = CliHerdrClient(workspace_id="w1", runner=runner)

    with pytest.raises(HerdrError):
        client.close_pane("w1:p1")
