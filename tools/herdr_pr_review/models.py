"""herdr-pr-review の共通型（v1）。

個人設定・書式表・PR の指定・実行結果の型と、時刻の Protocol を持つ。
herdr の型は herdr.py、設定の読み込みは config.py、指示の組み立ては instructions.py にある。
型・署名・意味の定義元は interfaces.rst。
"""

import enum
import re
import time
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_REVIEWERS = 8
DEFAULT_DETECT_TIMEOUT_SECONDS = 120
MAX_DETECT_TIMEOUT_SECONDS = 3600
DEFAULT_REVIEW_TIMEOUT_SECONDS = 3600
MAX_REVIEW_TIMEOUT_SECONDS = 86400
KIND_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*$")
UNKNOWN_KIND = "unknown"
_PLACEHOLDER_PATTERN = re.compile(r"\{[^{}]*\}")
_ALL_PLACEHOLDERS = frozenset({"skill", "args"})
_OVERRIDE_REQUIRED = frozenset({"args"})


def contains_control_character(value: str) -> bool:
    """改行・タブを含む制御文字（Unicode の Cc）を含むか。"""
    return any(unicodedata.category(char) == "Cc" for char in value)


def _check_text(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    if contains_control_character(value):
        raise ValueError("must not contain control characters")
    return value


def _check_template(value: str, *, required: frozenset[str]) -> str:
    _check_text(value)
    names = {match.group(0)[1:-1] for match in _PLACEHOLDER_PATTERN.finditer(value)}
    if names - _ALL_PLACEHOLDERS:
        # 置換欄の中身は利用者の入力なので、エラーの表示に含めない
        raise ValueError("only {skill} and {args} placeholders are allowed")
    if missing := required - names:
        raise ValueError(f"missing placeholders: {sorted(missing)}")
    rest = _PLACEHOLDER_PATTERN.sub("", value)
    if "{" in rest or "}" in rest:
        raise ValueError("braces are allowed only in {skill} and {args}")
    return value


def _normalized_command(command: str) -> str:
    """重複の判定に使う起動コマンド。前後と連続する空白の違いを除く。"""
    return " ".join(command.split())


class StrictModel(BaseModel):
    """本ツールが生成・検証する型の基底。未知のフィールド・NaN・inf を拒否し、生成後は変更できない。"""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class HerdrPrReviewError(Exception):
    """herdr-pr-review のすべての例外の基底。"""


class RunConflictError(HerdrPrReviewError):
    """同じ名前のタブまたはエージェントがすでにある。何も作らずに停止したことを表す。"""

    def __init__(self, *, tab_label: str | None, agent_names: Sequence[str]) -> None:
        names = tuple(agent_names)
        if tab_label is None and not names:
            raise ValueError("RunConflictError needs a tab label or agent names")
        parts = ([f"タブ {tab_label}"] if tab_label is not None else []) + [f"エージェント {name}" for name in names]
        message = "同じ名前のタブまたはエージェントがすでにあるため、何も作らずに停止しました: "
        super().__init__(message + "、".join(parts))
        self.tab_label = tab_label
        self.agent_names = names


class Repository(enum.StrEnum):
    """レビュー対象として受け付けるリポジトリ。"""

    PARENT = "usaturn/maatlog-poc"
    PUBLIC = "usaturn/maatlog"


class PullRequestTarget(StrictModel):
    """レビュー対象の PR。"""

    repository: Repository
    number: int = Field(ge=1, strict=True)


class AgentEntry(StrictModel):
    """起動するエージェント1件。起動コマンドと、任意の指示の上書き欄を持つ。"""

    command: str
    instruction: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _accept_command_string(cls, data: object) -> object:
        return {"command": data} if isinstance(data, str) else data

    @field_validator("command")
    @classmethod
    def _check_command(cls, value: str) -> str:
        return _check_text(value)

    @field_validator("instruction")
    @classmethod
    def _check_instruction(cls, value: str | None) -> str | None:
        return None if value is None else _check_template(value, required=_OVERRIDE_REQUIRED)


class LoopSettings(StrictModel):
    """PR 修正ループの個人設定。model_fields_set で明示指定と既定値を区別する。"""

    max_iterations: int = Field(default=3, ge=1, strict=True)
    hold_action: Literal["skip", "fix"] = "skip"


class ReviewConfig(StrictModel):
    """利用者の個人設定。起動コマンドの既定値は持たない。"""

    reviewers: tuple[AgentEntry, ...] = Field(min_length=1, max_length=MAX_REVIEWERS)
    planner: AgentEntry
    loop: LoopSettings = Field(default_factory=LoopSettings)
    detect_timeout_seconds: int = Field(
        default=DEFAULT_DETECT_TIMEOUT_SECONDS, ge=1, le=MAX_DETECT_TIMEOUT_SECONDS, strict=True
    )
    review_timeout_seconds: int = Field(
        default=DEFAULT_REVIEW_TIMEOUT_SECONDS, ge=1, le=MAX_REVIEW_TIMEOUT_SECONDS, strict=True
    )

    @field_validator("reviewers")
    @classmethod
    def _reject_same_commands(cls, value: tuple[AgentEntry, ...]) -> tuple[AgentEntry, ...]:
        positions: dict[str, list[int]] = {}
        for position, entry in enumerate(value, start=1):
            positions.setdefault(_normalized_command(entry.command), []).append(position)
        groups = ["・".join(map(str, group)) + " 番目" for group in positions.values() if len(group) > 1]
        if groups:
            # 起動コマンドは環境変数の代入などで秘密を含みうるため、位置だけを示す
            raise ValueError(
                f"同じ起動コマンドのレビュアーがいます（{'、'.join(groups)}）。"
                "同じモデルのレビューは同じ <モデル名>.md に保存されるため、"
                "後から保存する側は pr-review に拒否され、レビュー待ちの上限の後に失敗します。"
                "別のモデルを起動するコマンドに変えるか、重複するレビュアーを外してください"
            )
        return value


class SkillSyntax(StrictModel):
    """herdr が判定した種別ごとのスキル呼び出しの書式表（skill_syntax.toml の [skill_syntax]）。"""

    formats: dict[str, str] = Field(min_length=1)

    @field_validator("formats")
    @classmethod
    def _check_formats(cls, value: dict[str, str]) -> dict[str, str]:
        for kind, template in value.items():
            if kind == UNKNOWN_KIND or not KIND_PATTERN.fullmatch(kind):
                raise ValueError(f"invalid agent kind key: {kind!r}")
            _check_template(template, required=_ALL_PLACEHOLDERS)
        return value


class Clock(Protocol):
    """orchestrator が待機と経過時間の計測に使う時計。"""

    def monotonic(self) -> float:
        """経過時間の計測に使う単調増加の秒数。"""
        ...

    def sleep(self, seconds: float) -> None:
        """seconds 秒待つ。"""
        ...


class SystemClock:
    """実時間の Clock。"""

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class SlotRole(enum.StrEnum):
    REVIEWER = "reviewer"
    PLANNER = "planner"


class SlotStatus(enum.StrEnum):
    """スロット（1つのペインのエージェント）の最終状態。"""

    COMPLETED = "completed"
    LAUNCH_FAILED = "launch_failed"
    KIND_UNRESOLVED = "kind_unresolved"
    PROMPT_FAILED = "prompt_failed"
    BLOCKED = "blocked"
    TIMED_OUT = "timed_out"


class SlotResult(StrictModel):
    """1つのスロットの結果。レビュアーの completed は成果物を必須とする。"""

    role: SlotRole
    position: int | None = None
    command: str = Field(min_length=1)
    status: SlotStatus
    pane_id: str | None = None
    agent_name: str | None = None
    kind: str | None = None
    artifact: Path | None = None
    detail: str = ""

    @model_validator(mode="after")
    def _check_role(self) -> Self:
        if self.role is SlotRole.REVIEWER:
            if self.position is None or self.position < 1:
                raise ValueError("reviewer position must be 1 or greater")
            if self.status is SlotStatus.COMPLETED and self.artifact is None:
                raise ValueError("completed reviewer requires an artifact")
        else:
            if self.position is not None:
                raise ValueError("planner position must be None")
            if self.artifact is not None:
                raise ValueError("planner artifact must be None")
        return self


class RunStatus(enum.StrEnum):
    PLANNING_STARTED = "planning_started"
    REVIEW_FAILED = "review_failed"
    PLANNING_FAILED = "planning_failed"


class RunResult(StrictModel):
    """run_review の結果。status とスロットの結果が食い違う組み合わせを拒否する。"""

    target: PullRequestTarget
    tab_id: str = Field(min_length=1)
    status: RunStatus
    reviewers: tuple[SlotResult, ...] = Field(min_length=1)
    planner: SlotResult | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if any(slot.role is not SlotRole.REVIEWER for slot in self.reviewers):
            raise ValueError("reviewers must have the reviewer role")
        if [slot.position for slot in self.reviewers] != list(range(1, len(self.reviewers) + 1)):
            raise ValueError("reviewer positions must be 1..n in order")
        if self.planner is not None and self.planner.role is not SlotRole.PLANNER:
            raise ValueError("planner must have the planner role")
        reviewed = all(slot.status is SlotStatus.COMPLETED for slot in self.reviewers)
        planned = self.planner is not None and self.planner.status is SlotStatus.COMPLETED
        expected = {
            RunStatus.PLANNING_STARTED: reviewed and planned,
            RunStatus.REVIEW_FAILED: not reviewed and self.planner is None,
            RunStatus.PLANNING_FAILED: reviewed and self.planner is not None and not planned,
        }
        if not expected[self.status]:
            raise ValueError(f"status {self.status} is inconsistent with the slot results")
        return self
