"""事前宣言した長時間 worker を監視し、継続・保存への移行・停止を判定する（Issue #598）。

判定は宣言（Policy）と観測（Observation）だけから決める。実質進捗は worker が追記する
JSONL の新しい項目で数え、heartbeat・同じ内容の繰り返し・ファイルの更新時刻は数えない。

Linux の /proc を前提にする。sandbox ではない。setsid で process group を抜けた子孫は観測しない。
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

SCHEMA_VERSION = 1
MAX_STOP_GRACE_SECONDS = 30.0
# 1 回のポーリングで読む進捗の上限。巨大な追記で watcher のメモリと時間を使い切らない。
READ_LIMIT_BYTES = 1024 * 1024

Decision = Literal["continue", "finalize", "stop", "hold", "stopped", "completed", "exited_incomplete"]
Reason = Literal[
    "",
    "safety",
    "deadline",
    "repeated_failure",
    "investigation_in_reserve",
    "no_progress",
    "operator",
    "launch_failed",
]
FailureClass = Literal["reliability", "safety"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Policy(_Strict):
    """起動前に宣言する監視と停止の方針。"""

    deadline_seconds: float = Field(gt=0)
    reserve_seconds: float = Field(default=0.0, ge=0)
    no_progress_seconds: float | None = Field(default=None, gt=0)
    progress_file: str | None = None
    result_file: str | None = None
    partial: tuple[str, ...] = ()
    stop: Literal["none", "INT", "TERM"]
    stop_grace_seconds: float = Field(default=MAX_STOP_GRACE_SECONDS, gt=0, le=MAX_STOP_GRACE_SECONDS)
    escalate_kill: bool = False
    max_repeated_failures: int = Field(default=2, ge=1)
    poll_seconds: float = Field(default=5.0, gt=0)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.reserve_seconds >= self.deadline_seconds:
            raise ValueError("reserve_seconds must be shorter than deadline_seconds")
        if self.no_progress_seconds is not None and self.progress_file is None:
            raise ValueError("no_progress_seconds requires progress_file")
        return self

    @property
    def research_deadline_seconds(self) -> float:
        """新規調査を終える時刻（開始からの秒数）。予約枠はここから絶対期限まで。"""
        return self.deadline_seconds - self.reserve_seconds


@dataclass(frozen=True, slots=True)
class Observation:
    elapsed: float
    exited: bool
    exit_code: int | None
    result_present: bool
    since_substantive: float
    safety_signature: str | None
    max_failure_count: int
    investigation_in_reserve: bool


def decide(policy: Policy, obs: Observation) -> tuple[Decision, Reason]:
    """宣言と観測から次の判定を返す。停止の理由は安全 → 期限 → 失敗 → 予約枠 → 無進捗の順。"""
    if obs.exited:
        done = obs.exit_code == 0 and (policy.result_file is None or obs.result_present)
        return ("completed" if done else "exited_incomplete"), ""
    reason = _stop_reason(policy, obs)
    if reason:
        # 停止を宣言していない対象には決してシグナルを送らない。理由を付けて保留にする。
        return ("hold" if policy.stop == "none" else "stop"), reason
    if policy.reserve_seconds > 0 and obs.elapsed >= policy.research_deadline_seconds:
        return "finalize", ""
    return "continue", ""


def _stop_reason(policy: Policy, obs: Observation) -> Reason:
    if obs.safety_signature is not None:
        return "safety"
    if obs.elapsed >= policy.deadline_seconds:
        return "deadline"
    if obs.max_failure_count >= policy.max_repeated_failures:
        return "repeated_failure"
    if obs.investigation_in_reserve:
        return "investigation_in_reserve"
    if (
        policy.no_progress_seconds is not None
        and obs.elapsed < policy.research_deadline_seconds
        and obs.since_substantive >= policy.no_progress_seconds
    ):
        return "no_progress"
    return ""


class _ProgressRecord(_Strict):
    kind: Literal["progress"]
    items: list[str]


class _HeartbeatRecord(_Strict):
    kind: Literal["heartbeat"]


class _FailureRecord(_Strict):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, populate_by_name=True)

    kind: Literal["failure"]
    failure_class: FailureClass = Field(alias="class")
    signature: str = Field(min_length=1)


class _SavedRecord(_Strict):
    kind: Literal["saved"]
    path: str = Field(min_length=1)

    @model_validator(mode="after")
    def _absolute(self) -> Self:
        if not os.path.isabs(self.path):
            raise ValueError("saved path must be absolute")
        return self


_RECORD = TypeAdapter[_ProgressRecord | _HeartbeatRecord | _FailureRecord | _SavedRecord](
    Annotated[_ProgressRecord | _HeartbeatRecord | _FailureRecord | _SavedRecord, Field(discriminator="kind")]
)


@dataclass(slots=True)
class FailureCount:
    failure_class: FailureClass
    count: int = 0


@dataclass(slots=True)
class ProgressState:
    """進捗ファイルから読み取った累積の状態。offset は処理済みの完全な行の末尾。"""

    offset: int = 0
    items: set[str] = field(default_factory=set[str])
    last_substantive: float = 0.0
    heartbeats: int = 0
    invalid_records: int = 0
    failures: dict[str, FailureCount] = field(default_factory=dict[str, FailureCount])
    safety_signature: str | None = None
    saved: list[str] = field(default_factory=list[str])
    investigation_in_reserve: bool = False

    @property
    def max_failure_count(self) -> int:
        return max((item.count for item in self.failures.values()), default=0)


def read_progress(path: Path | None, state: ProgressState, *, elapsed: float, finalize_active: bool) -> None:
    """改行で終わった新しい行だけを読み、state を更新する。

    通常ファイルでなければ読まない（FIFO で watcher を止めない）。finalize_active は、この呼び出しより
    前に保存への移行を求めていたかを示す。その後に新しい項目が来たら予約枠内の新規調査とみなす。
    """
    if path is None:
        return
    try:
        info = os.stat(path)
    except OSError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_size <= state.offset:
        return
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return
    with os.fdopen(descriptor, "rb") as stream:
        stream.seek(state.offset)
        chunk = stream.read(READ_LIMIT_BYTES)
    end = chunk.rfind(b"\n")
    if end < 0:
        return
    state.offset += end + 1
    for line in chunk[:end].split(b"\n"):
        _apply(line, state, elapsed=elapsed, finalize_active=finalize_active)


def _apply(line: bytes, state: ProgressState, *, elapsed: float, finalize_active: bool) -> None:
    try:
        record = _RECORD.validate_json(line)
    except ValidationError:
        state.invalid_records += 1
        return
    match record:
        case _ProgressRecord(items=items):
            new = {item.strip() for item in items if item.strip()} - state.items
            if not new:
                state.heartbeats += 1
                return
            state.items |= new
            state.last_substantive = elapsed
            if finalize_active:
                state.investigation_in_reserve = True
        case _HeartbeatRecord():
            state.heartbeats += 1
        case _FailureRecord(failure_class=failure_class, signature=signature):
            counted = state.failures.setdefault(signature, FailureCount(failure_class))
            counted.count += 1
            if failure_class == "safety" and state.safety_signature is None:
                state.safety_signature = signature
        case _SavedRecord(path=saved):
            state.saved.append(saved)
