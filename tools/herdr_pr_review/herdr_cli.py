"""CliHerdrClient: 実際の herdr コマンドを subprocess で呼び、HerdrClient を満たす実装（#449）。

引数は list で組み立て、シェルを経由しない。
成功の応答 JSON は herdr.py の型へ、エラー JSON と 0 以外の終了は HerdrError へ変換する。
メソッドごとに herdr を1回だけ実行し、再試行しない（timeout の送信を再送しないため）。

上限時間: SubprocessRunner の timeout_s=None は上限なし（subprocess.run と同じ）を意味する。
CliHerdrClient は常に有限の値を渡す。agent wait・agent prompt は timeout_ms / 1000 + WAIT_GRACE_S、
ほかは DEFAULT_COMMAND_TIMEOUT_S である。
プロセスがこの上限を超えた場合は、操作が行われたか分からないため timeout（exit_code は None）にする。

送信の回避手順: probe（herdr_behavior.rst）で claude・devin・pi・cursor の4種類とも不要だったため持たない。
必要になった場合は prompt_agent の中に閉じて追加し、呼び出し側に種別ごとの分岐を持ち込まない。
型・署名・意味の定義元は interfaces.rst。
"""

import json
import math
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Literal, NoReturn

from pydantic import BaseModel, ConfigDict, ValidationError

from tools.herdr_pr_review.herdr import (
    SETTLED_STATUSES,
    AgentExplanation,
    AgentInfo,
    AgentStatus,
    CommandResult,
    CommandRunner,
    CreatedTab,
    HerdrError,
    HerdrErrorCode,
    PaneInfo,
    SplitDirection,
    TabInfo,
)
from tools.herdr_pr_review.models import contains_control_character

DEFAULT_COMMAND_TIMEOUT_S = 30.0  # herdr 側に待機の上限が無いコマンドの上限。probe の最長は tab close の 775 ms
WAIT_GRACE_S = 10.0  # agent wait・agent prompt の --timeout に足す余裕
NOTIFICATION_SOUND = "none"  # probe が観測した値
_READ_SOURCE = "recent-unwrapped"
_MESSAGE_LIMIT = 200


class SubprocessRunner:
    """CommandRunner を満たす既定の runner。例外は変換せずに送出し、変換は CliHerdrClient が行う。"""

    def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult:
        completed = subprocess.run(
            list(argv),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
        return CommandResult(
            argv=tuple(argv), exit_code=completed.returncode, stdout=completed.stdout, stderr=completed.stderr
        )


class _Result(BaseModel):
    """応答の result。版によって増えるキーを許す。"""

    model_config = ConfigDict(extra="allow", frozen=True)


class _TabCreated(_Result):
    type: Literal["tab_created"]
    tab: TabInfo
    root_pane: PaneInfo


class _TabList(_Result):
    type: Literal["tab_list"]
    tabs: tuple[TabInfo, ...]


class _PaneList(_Result):
    type: Literal["pane_list"]
    panes: tuple[PaneInfo, ...]


class _Ok(_Result):
    type: Literal["ok"]


class _PaneCreated(_Result):
    type: Literal["pane_info"]
    pane: PaneInfo


class _AgentList(_Result):
    type: Literal["agent_list"]
    agents: tuple[AgentInfo, ...]


class _AgentFound(_Result):
    type: Literal["agent_info"]
    agent: AgentInfo


class _AgentPrompted(_Result):
    type: Literal["agent_prompted"]
    agent: AgentInfo


class _NotificationShown(_Result):
    type: Literal["notification_show"]


class _ErrorBody(_Result):
    code: str
    message: str


class _ErrorEnvelope(_Result):
    error: _ErrorBody


def _check_text(value: str, what: str) -> str:
    """herdr へ1引数として渡す値の検査。違反は呼び出し側の誤りなので ValueError。"""
    if not value.strip():
        raise ValueError(f"{what} must not be blank")
    if contains_control_character(value):
        raise ValueError(f"{what} must not contain control characters")
    return value


def _check_value(value: str, what: str) -> str:
    """_check_text に加え、herdr がオプションと解釈しうる - 始まりを拒否する。ID・名前など呼び出し側が作る値に使う。"""
    if _check_text(value, what).startswith("-"):
        raise ValueError(f"{what} must not start with '-'")
    return value


def _reject_leading_dash(argv: tuple[str, ...], value: str, what: str) -> None:
    """個人設定に由来する値（起動コマンド・指示）の - 始まりは、herdr を実行せずに HerdrError にする。

    foundation の検証はこれを拒否しないため、呼び出し側の誤りを表す ValueError にせず、
    orchestrator がスロットの失敗として扱えるようにする。
    """
    if value.startswith("-"):
        message = f"{what}が - で始まるため、herdr がオプションとして解釈するおそれがあり送りません"
        raise HerdrError(HerdrErrorCode.CLI_USAGE, message, argv=argv)


def _check_cwd(cwd: Path) -> str:
    if not cwd.is_absolute():
        raise ValueError("cwd must be an absolute path")
    text = str(cwd)
    if contains_control_character(text):
        raise ValueError("cwd must not contain control characters")
    return text


def _check_positive(value: int, what: str) -> str:
    if value < 1:
        raise ValueError(f"{what} must be 1 or greater: {value}")
    return str(value)


def _observation_timeout_s(timeout_s: float | None) -> float:
    if timeout_s is None:
        return DEFAULT_COMMAND_TIMEOUT_S
    if not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout_s must be finite and positive")
    return min(DEFAULT_COMMAND_TIMEOUT_S, timeout_s)


def _wait_timeout_s(timeout_ms: int) -> float:
    return timeout_ms / 1000 + WAIT_GRACE_S


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0][:_MESSAGE_LIMIT] if lines else ""


def _describe(error: ValidationError) -> str:
    """入力値を含めずに、pydantic の loc と msg だけを並べる。"""
    parts: list[str] = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False):
        location = ".".join(str(part) for part in detail["loc"]) or "(最上位)"
        parts.append(f"{location}: {detail['msg']}")
    return "; ".join(parts)


def _reject_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} は JSON の値として使えません")


def _invalid(argv: tuple[str, ...], message: str) -> HerdrError:
    return HerdrError(HerdrErrorCode.INVALID_RESPONSE, message, argv=argv, exit_code=0)


def _failure(argv: tuple[str, ...], result: CommandResult) -> HerdrError:
    """0 以外の終了を HerdrError にする。stderr のエラー JSON を最優先する。"""
    try:
        body = _ErrorEnvelope.model_validate_json(result.stderr.strip()).error
    except ValidationError:
        pass
    else:
        return HerdrError(body.code, body.message, argv=argv, exit_code=result.exit_code)
    detail = _first_line(result.stderr)
    if result.exit_code == 2:
        message = detail or "herdr が構文エラー（終了コード 2）で終了しました"
        return HerdrError(HerdrErrorCode.CLI_USAGE, message, argv=argv, exit_code=result.exit_code)
    message = f"herdr が終了コード {result.exit_code} で終了しました" + (f": {detail}" if detail else "")
    return HerdrError(HerdrErrorCode.EXECUTION_FAILED, message, argv=argv, exit_code=result.exit_code)


def _expect_status(argv: tuple[str, ...], agent: AgentInfo, wanted: frozenset[AgentStatus]) -> AgentInfo:
    if agent.agent_status not in wanted:
        expected = "・".join(sorted(status.value for status in wanted))
        raise _invalid(
            argv, f"エージェントの状態 {agent.agent_status.value} は想定した状態（{expected}）ではありません"
        )
    return agent


class CliHerdrClient:
    """HerdrClient を満たす実クライアント。構築時の workspace でタブを作り、一覧を読む。"""

    def __init__(self, *, workspace_id: str, executable: str = "herdr", runner: CommandRunner | None = None) -> None:
        self._workspace_id = _check_value(workspace_id, "workspace_id")
        self._executable = _check_value(executable, "executable")
        self._runner: CommandRunner = SubprocessRunner() if runner is None else runner

    def create_tab(self, *, label: str, cwd: Path) -> CreatedTab:
        argv = self._argv(
            "tab",
            "create",
            "--workspace",
            self._workspace_id,
            "--label",
            _check_value(label, "label"),
            "--cwd",
            _check_cwd(cwd),
            "--no-focus",
        )
        created = self._query(argv, _TabCreated)
        return CreatedTab(tab=created.tab, root_pane=created.root_pane)

    def list_tabs(self) -> tuple[TabInfo, ...]:
        return self._query(self._argv("tab", "list", "--workspace", self._workspace_id), _TabList).tabs

    def list_panes(self) -> tuple[PaneInfo, ...]:
        return self._query(self._argv("pane", "list", "--workspace", self._workspace_id), _PaneList).panes

    def close_pane(self, pane_id: str) -> None:
        self._query(self._argv("pane", "close", _check_value(pane_id, "pane_id")), _Ok)

    def close_tab(self, tab_id: str) -> None:
        self._query(self._argv("tab", "close", _check_value(tab_id, "tab_id")), _Ok)

    def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
        argv = self._argv(
            "pane",
            "split",
            _check_value(pane_id, "pane_id"),
            "--direction",
            direction.value,
            "--cwd",
            _check_cwd(cwd),
            "--no-focus",
        )
        return self._query(argv, _PaneCreated).pane

    def run_in_pane(self, pane_id: str, command: str) -> None:
        # 成功時の stdout は空（probe）。版で出力が増えても失敗にしないよう、終了コードだけで判定する
        argv = self._argv("pane", "run", _check_value(pane_id, "pane_id"), _check_text(command, "command"))
        _reject_leading_dash(argv, command, "起動コマンド")
        self._execute(argv)

    def read_pane(self, pane_id: str, *, lines: int) -> str:
        argv = self._argv(
            "pane",
            "read",
            _check_value(pane_id, "pane_id"),
            "--source",
            _READ_SOURCE,
            "--lines",
            _check_positive(lines, "lines"),
        )
        return self._execute(argv).stdout

    def list_agents(self) -> tuple[AgentInfo, ...]:
        return self._query(self._argv("agent", "list"), _AgentList).agents

    def get_agent(self, target: str, *, timeout_s: float | None = None) -> AgentInfo:
        return self._query(
            self._argv("agent", "get", _check_value(target, "target")),
            _AgentFound,
            timeout_s=_observation_timeout_s(timeout_s),
        ).agent

    def explain_agent(self, target: str, *, timeout_s: float | None = None) -> AgentExplanation:
        argv = self._argv("agent", "explain", _check_value(target, "target"), "--json")
        stdout = self._execute(argv, timeout_s=_observation_timeout_s(timeout_s)).stdout
        try:
            payload = json.loads(stdout, parse_constant=_reject_constant)
        except ValueError:
            raise _invalid(argv, "stdout を JSON として解釈できません") from None
        try:
            return AgentExplanation.model_validate(payload)
        except ValidationError as error:
            raise _invalid(argv, f"応答が想定した型に合いません: {_describe(error)}") from None

    def wait_agent(self, target: str, *, timeout_ms: int, until: AgentStatus | None = None) -> AgentInfo:
        condition = () if until is None else ("--until", until.value)
        timeout = _check_positive(timeout_ms, "timeout_ms")
        argv = self._argv("agent", "wait", _check_value(target, "target"), *condition, "--timeout", timeout)
        agent = self._query(argv, _AgentFound, timeout_s=_wait_timeout_s(timeout_ms)).agent
        return _expect_status(argv, agent, SETTLED_STATUSES if until is None else frozenset({until}))

    def rename_agent(self, target: str, name: str) -> AgentInfo:
        argv = self._argv("agent", "rename", _check_value(target, "target"), _check_value(name, "name"))
        agent = self._query(argv, _AgentFound).agent
        if agent.name != name:
            raise _invalid(argv, "名前を付けたエージェントの名前が、指定した名前と一致しません")
        return agent

    def prompt_agent(self, target: str, text: str, *, timeout_ms: int) -> AgentInfo:
        # 送信の回避手順は持たない（モジュールの docstring を参照）。herdr の実行は1回だけ
        timeout = _check_positive(timeout_ms, "timeout_ms")
        argv = self._argv(
            "agent",
            "prompt",
            _check_value(target, "target"),
            _check_text(text, "text"),
            "--wait",
            "--timeout",
            timeout,
        )
        _reject_leading_dash(argv, text, "指示")
        agent = self._query(argv, _AgentPrompted, timeout_s=_wait_timeout_s(timeout_ms)).agent
        return _expect_status(argv, agent, SETTLED_STATUSES)

    def notify(self, title: str, *, body: str) -> None:
        # body は起動失敗の端末出力の末尾を含むため改行を許す。argv に渡せない NUL だけを拒否する
        if "\x00" in body:
            raise ValueError("body must not contain NUL")
        argv = self._argv(
            "notification", "show", _check_value(title, "title"), "--body", body, "--sound", NOTIFICATION_SOUND
        )
        self._query(argv, _NotificationShown)

    def _argv(self, *args: str) -> tuple[str, ...]:
        return (self._executable, *args)

    def _execute(self, argv: tuple[str, ...], *, timeout_s: float = DEFAULT_COMMAND_TIMEOUT_S) -> CommandResult:
        """herdr を1回実行し、0 で終了した結果を返す。runner が送出した HerdrError はそのまま通す。"""
        try:
            result = self._runner(argv, timeout_s=timeout_s)
        except subprocess.TimeoutExpired as error:
            message = f"herdr が {timeout_s:g} 秒以内に終了しませんでした"
            raise HerdrError(HerdrErrorCode.TIMEOUT, message, argv=argv) from error
        except (OSError, subprocess.SubprocessError) as error:
            reason = (error.strerror if isinstance(error, OSError) else None) or type(error).__name__
            raise HerdrError(
                HerdrErrorCode.EXECUTION_FAILED, f"herdr を実行できません: {reason}", argv=argv
            ) from error
        if result.exit_code != 0:
            raise _failure(argv, result)
        return result

    def _query[R: _Result](
        self, argv: tuple[str, ...], model: type[R], *, timeout_s: float = DEFAULT_COMMAND_TIMEOUT_S
    ) -> R:
        """JSON を返すコマンドを実行し、result を model で検証する。"""
        stdout = self._execute(argv, timeout_s=timeout_s).stdout
        try:
            envelope = json.loads(stdout, parse_constant=_reject_constant)
        except ValueError as error:
            raise _invalid(argv, f"stdout を JSON として解釈できません: {error}") from error
        if not isinstance(envelope, dict) or "result" not in envelope:
            raise _invalid(argv, "stdout が result を持つ JSON の object ではありません")
        try:
            return model.model_validate(envelope["result"])
        except ValidationError as error:
            raise _invalid(argv, f"応答が想定した型に合いません: {_describe(error)}") from error
