"""herdr-pr-review の共通型（v1）。

個人設定・書式表・PR の指定・実行結果の型と、時刻の Protocol を持つ。
herdr の型は herdr.py、設定の読み込みは config.py、指示の組み立ては instructions.py にある。
型・署名・意味の定義元は interfaces.rst。
"""

import enum
import re
import unicodedata
from collections.abc import Sequence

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
    if unknown := names - _ALL_PLACEHOLDERS:
        raise ValueError(f"unknown placeholders: {sorted(unknown)}")
    if missing := required - names:
        raise ValueError(f"missing placeholders: {sorted(missing)}")
    rest = _PLACEHOLDER_PATTERN.sub("", value)
    if "{" in rest or "}" in rest:
        raise ValueError("braces are allowed only in {skill} and {args}")
    return value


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


class ReviewConfig(StrictModel):
    """利用者の個人設定。起動コマンドの既定値は持たない。"""

    reviewers: tuple[AgentEntry, ...] = Field(min_length=1, max_length=MAX_REVIEWERS)
    planner: AgentEntry
    detect_timeout_seconds: int = Field(
        default=DEFAULT_DETECT_TIMEOUT_SECONDS, ge=1, le=MAX_DETECT_TIMEOUT_SECONDS, strict=True
    )
    review_timeout_seconds: int = Field(
        default=DEFAULT_REVIEW_TIMEOUT_SECONDS, ge=1, le=MAX_REVIEW_TIMEOUT_SECONDS, strict=True
    )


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
