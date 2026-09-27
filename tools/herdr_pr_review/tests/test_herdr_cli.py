import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from tools.herdr_pr_review.herdr import (
    AgentStatus,
    CommandResult,
    HerdrClient,
    HerdrError,
    HerdrErrorCode,
)
from tools.herdr_pr_review.herdr_cli import (
    DEFAULT_COMMAND_TIMEOUT_S,
    CliHerdrClient,
    SubprocessRunner,
)

HERDR_FIXTURES = Path(__file__).parent / "fixtures" / "herdr"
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
