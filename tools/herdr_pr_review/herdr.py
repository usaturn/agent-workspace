"""herdr を操作するインターフェースと、herdr の状態・エラー・応答の型。

型の根拠は herdr_behavior.rst と tests/fixtures/herdr/ の観測（herdr 0.9.1、protocol 22）。
実クライアント CliHerdrClient は herdr_cli.py（#449）、fake は fake_herdr.py にある。
"""

import enum
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from tools.herdr_pr_review.models import HerdrPrReviewError, StrictModel

AGENT_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


class AgentStatus(enum.StrEnum):
    IDLE = "idle"
    WORKING = "working"
    BLOCKED = "blocked"
    DONE = "done"
    UNKNOWN = "unknown"


SETTLED_STATUSES: frozenset[AgentStatus] = frozenset({AgentStatus.IDLE, AgentStatus.DONE, AgentStatus.BLOCKED})
INPUT_READY_STATUSES: frozenset[AgentStatus] = frozenset({AgentStatus.IDLE, AgentStatus.DONE})


class SplitDirection(enum.StrEnum):
    RIGHT = "right"
    DOWN = "down"


class HerdrErrorCode(enum.StrEnum):
    """既知の error code。herdr が返す7値と、クライアントが作る3値（cli_usage 以降）。"""

    AGENT_NOT_FOUND = "agent_not_found"
    PANE_NOT_FOUND = "pane_not_found"
    INVALID_AGENT_NAME = "invalid_agent_name"
    AGENT_NAME_TAKEN = "agent_name_taken"
    TIMEOUT = "timeout"
    AGENT_PROMPT_STALLED = "agent_prompt_stalled"
    AGENT_BLOCKED = "agent_blocked"
    CLI_USAGE = "cli_usage"
    INVALID_RESPONSE = "invalid_response"
    EXECUTION_FAILED = "execution_failed"


class HerdrError(HerdrPrReviewError):
    """herdr の操作の失敗。code は列挙に無い値もそのまま保持する。"""

    def __init__(self, code: str, message: str, *, argv: Sequence[str] = (), exit_code: int | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.argv = tuple(argv)
        self.exit_code = exit_code


class _FromHerdr(BaseModel):
    """herdr の応答に由来する型。版や時点で増減するキーを model_extra に保持する。"""

    model_config = ConfigDict(extra="allow", frozen=True)


class AgentInfo(_FromHerdr):
    """agent get・wait・rename・prompt の result.agent と agent list の要素。agent は種別。"""

    agent: str
    agent_status: AgentStatus
    pane_id: str
    tab_id: str
    workspace_id: str
    name: str | None = None
    cwd: str | None = None


class MatchedRule(_FromHerdr):
    id: str
    state: AgentStatus
    region: str


class AgentExplanation(_FromHerdr):
    agent: str
    state: AgentStatus
    matched_rule: MatchedRule | None
    visible_idle: bool = Field(strict=True)
    screen_detection_skipped: bool = Field(strict=True)
    skip_state_update: bool = Field(strict=True)
    fallback_reason: str | None


class TabInfo(_FromHerdr):
    tab_id: str
    workspace_id: str
    label: str | None = None


class PaneInfo(_FromHerdr):
    pane_id: str
    tab_id: str
    workspace_id: str


class CreatedTab(_FromHerdr):
    tab: TabInfo
    root_pane: PaneInfo


class CommandResult(StrictModel):
    """herdr の1回の実行結果。probe の fixture の envelope と同じ4項目。"""

    argv: tuple[str, ...]
    exit_code: int
    stdout: str
    stderr: str


class CommandRunner(Protocol):
    """herdr を実行する差し替え口。herdr-cli の試験では fixture を再生する。"""

    def __call__(self, argv: Sequence[str], *, timeout_s: float | None) -> CommandResult: ...


class HerdrClient(Protocol):
    """herdr の操作。呼び出し側の誤りは ValueError、ほかの失敗は HerdrError で表す。意味の定義元は interfaces.rst。"""

    def create_tab(self, *, label: str, cwd: Path) -> CreatedTab:
        """構築時の workspace に、フォーカスを移さずにタブを作る。"""
        ...

    def list_tabs(self) -> tuple[TabInfo, ...]:
        """構築時の workspace のタブ。"""
        ...

    def list_panes(self) -> tuple[PaneInfo, ...]:
        """構築時の workspace に属する現在のペイン。"""
        ...

    def close_pane(self, pane_id: str) -> None:
        """指定したペインを閉じる。所有確認は呼び出し側が行う。"""
        ...

    def close_tab(self, tab_id: str) -> None:
        """指定したタブを閉じる。所有確認は呼び出し側が行う。"""
        ...

    def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
        """フォーカスを移さずにペインを分割する。"""
        ...

    def run_in_pane(self, pane_id: str, command: str) -> None:
        """ペインのシェルにコマンドと Enter を送る。"""
        ...

    def read_pane(self, pane_id: str, *, lines: int) -> str:
        """ペインの最近の出力（端末のテキスト）。"""
        ...

    def list_agents(self) -> tuple[AgentInfo, ...]:
        """稼働中の全エージェント。"""
        ...

    def get_agent(self, target: str, *, timeout_s: float | None = None) -> AgentInfo:
        """pane ID または名前でエージェントを取得する。判定前・起動失敗・不在はどれも agent_not_found。"""
        ...

    def explain_agent(self, target: str, *, timeout_s: float | None = None) -> AgentExplanation: ...

    def wait_agent(self, target: str, *, timeout_ms: int, until: AgentStatus | None = None) -> AgentInfo:
        """until（省略時は SETTLED_STATUSES のどれか）になるまで待つ。上限を超えたら timeout。"""
        ...

    def rename_agent(self, target: str, name: str) -> AgentInfo:
        """エージェントに名前を付ける。"""
        ...

    def prompt_agent(self, target: str, text: str, *, timeout_ms: int) -> AgentInfo:
        """指示を送り、落ち着くまで待つ。timeout でも文字列は届いている可能性があるため再送しない。"""
        ...

    def notify(self, title: str, *, body: str) -> None:
        """利用者に通知する。"""
        ...
