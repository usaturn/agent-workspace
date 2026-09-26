"""共通型と API 定数（v1）。

TypeSafe System One（Jev）を使うレビュートリアージ PoC の全レーンが共有する型。
純粋なデータ定義だけを持ち、ネットワーク・Git・ファイル探索は行わない。
出典: https://docs.typesafe.ai/api.md, /models.md, /confidence, /primitives/noul（2026-09-26 時点）。
"""

import enum
import json
import re
from typing import Annotated, Literal, Protocol, Self, TypedDict

from pydantic import BaseModel, ConfigDict, Field, model_validator

API_ENDPOINT = "https://api.typesafe.ai/v1/systemone"
DEFAULT_MODEL_ID = "jev-latest"  # 常に最新を使う（人間の指示 2026-09-26）。公式の版固定推奨は採用しない
STATE_CHAR_LIMIT = 24_000  # 公式上限「state + 最長質問 32k tokens」に対する保守的な文字数上限
REQUEST_BYTE_LIMIT = 200_000  # 公式上限「1 リクエスト 64k tokens」に対する保守的なバイト上限
CHOICE_MAX_OPTIONS = 255
SCORE_MIN_LEVELS = 2
SCORE_MAX_LEVELS = 10
QUESTION_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
SECTION_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_HEX12 = r"^[0-9a-f]{12}$"
_SHA256 = r"^[0-9a-f]{64}$"


class _Strict(BaseModel):
    """本ツールが生成する型。未知フィールド・NaN・inf を拒否し、生成後は変更できない。"""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class _FromApi(BaseModel):
    """TypeSafe 応答由来の型。公式仕様に無いフィールドを ``model_extra`` に保持する。"""

    model_config = ConfigDict(extra="allow", frozen=True, allow_inf_nan=False)


class Repository(enum.StrEnum):
    PARENT = "usaturn/maatlog-poc"
    PUBLIC = "usaturn/maatlog"


class Severity(enum.StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"
    UNKNOWN = "unknown"


class FindingStatus(enum.StrEnum):
    ACTIVE = "active"
    RESOLVED = "resolved"
    PENDING = "pending"


class Marker(enum.StrEnum):
    VERIFIED = "verified"
    DESIGN_JUDGMENT = "design_judgment"
    CONFIRM_RECOMMENDED = "confirm_recommended"
    NONE = "none"


class Proposal(enum.StrEnum):
    FIX_NOW = "fix_now"
    SEPARATE_ISSUE = "separate_issue"
    REJECT = "reject"
    HUMAN_REVIEW = "human_review"


class ErrorKind(enum.StrEnum):
    NO_KEY = "no_key"
    NOT_ALLOWED = "not_allowed"
    TOO_LARGE = "too_large"
    CALL_BUDGET = "call_budget"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    TLS = "tls"
    REDIRECT = "redirect"
    AUTH = "auth"
    INVALID_REQUEST = "invalid_request"
    RATE_LIMIT = "rate_limit"
    SERVICE = "service"
    MALFORMED_RESPONSE = "malformed_response"
    UNEXPECTED_STATUS = "unexpected_status"


class ReportStatus(enum.StrEnum):
    ADVISORY = "advisory"
    FALLBACK = "fallback"
    UNCALIBRATED = "uncalibrated"


class NoulQuestion(_Strict):
    type: Literal["noul"] = "noul"
    instructions: str = Field(min_length=1)
    criteria: dict[Literal["true", "false"], str] | None = None


class ChoiceQuestion(_Strict):
    type: Literal["choice"] = "choice"
    instructions: str = Field(min_length=1)
    criteria: dict[str, str | None]

    @model_validator(mode="after")
    def _check_options(self) -> Self:
        if not 2 <= len(self.criteria) <= CHOICE_MAX_OPTIONS:
            raise ValueError(f"choice criteria must have 2..{CHOICE_MAX_OPTIONS} options, got {len(self.criteria)}")
        return self


class ScoreQuestion(_Strict):
    type: Literal["score"] = "score"
    instructions: str = Field(min_length=1)
    criteria: tuple[str, ...]

    @model_validator(mode="after")
    def _check_levels(self) -> Self:
        if not SCORE_MIN_LEVELS <= len(self.criteria) <= SCORE_MAX_LEVELS:
            raise ValueError(
                f"score criteria must have {SCORE_MIN_LEVELS}..{SCORE_MAX_LEVELS} levels, got {len(self.criteria)}"
            )
        return self


Question = Annotated[NoulQuestion | ChoiceQuestion | ScoreQuestion, Field(discriminator="type")]


class ApiPayload(TypedDict):
    """公式 API の request body。"""

    state: dict[str, str]
    model: str
    questions: dict[str, dict[str, object]]


class SystemOneRequest(_Strict):
    version: Literal[1] = 1
    model: str = Field(min_length=1)
    state: dict[str, str]
    questions: dict[str, Question]
    state_sha256: str = Field(pattern=_SHA256)
    question_set_version: str = Field(min_length=1)
    purpose: Literal["finding", "pair"]
    finding_ids: tuple[str, ...] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.state:
            raise ValueError("state must not be empty")
        for key in self.state:
            if not SECTION_KEY_PATTERN.match(key):
                raise ValueError(f"invalid state section key: {key!r}")
        if not self.questions:
            raise ValueError("questions must not be empty")
        for question_id in self.questions:
            if not QUESTION_ID_PATTERN.match(question_id):
                raise ValueError(f"invalid question id: {question_id!r}")
        if self.purpose == "pair" and len(self.finding_ids) != 2:
            raise ValueError("a pair request needs exactly two finding ids")
        return self

    def to_api_payload(self) -> ApiPayload:
        """公式 API の request body（state / model / questions だけ）を返す。``criteria=None`` は省く。"""
        questions: dict[str, dict[str, object]] = {
            question_id: question.model_dump(mode="json", exclude_none=True)
            for question_id, question in self.questions.items()
        }
        return {"state": dict(self.state), "model": self.model, "questions": questions}

    def payload_bytes(self) -> int:
        return len(json.dumps(self.to_api_payload(), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


class NoulAnswer(_FromApi):
    type: Literal["noul"]
    noul: float = Field(ge=0.0, le=1.0)


class ChoiceAnswer(_FromApi):
    type: Literal["choice"]
    choice: str
    probabilities: dict[str, float] | None = None
    confidence: float = Field(ge=0.0, le=1.0)


class ScoreAnswer(_FromApi):
    type: Literal["score"]
    score: float
    legend: dict[str, str] | None = None
    probabilities: dict[str, float] | None = None
    confidence: float = Field(ge=0.0, le=1.0)


Answer = Annotated[NoulAnswer | ChoiceAnswer | ScoreAnswer, Field(discriminator="type")]


class Usage(_FromApi):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class SystemOneResponse(_FromApi):
    model: str = Field(min_length=1)
    answers: dict[str, Answer]
    usage: Usage
    request_id: str | None = None

    def check_against(self, request: SystemOneRequest) -> tuple[str, ...]:
        """request の質問と answers の整合を検査し、問題を列挙する（空なら整合）。"""
        problems: list[str] = []
        for question_id, question in request.questions.items():
            answer = self.answers.get(question_id)
            if answer is None:
                problems.append(f"missing answer: {question_id}")
                continue
            if answer.type != question.type:
                problems.append(f"type mismatch: {question_id} expected {question.type} got {answer.type}")
                continue
            if isinstance(question, ChoiceQuestion) and isinstance(answer, ChoiceAnswer):
                if answer.choice not in question.criteria:
                    problems.append(f"choice outside criteria: {question_id} -> {answer.choice}")
        for question_id in self.answers:
            if question_id not in request.questions:
                problems.append(f"unknown answer: {question_id}")
        return tuple(problems)


class ClientError(_Strict):
    kind: ErrorKind
    http_status: int | None = None
    message: str = Field(max_length=200)  # サニタイズ済みの短い理由。キー・state・応答本文を含めない
    retryable: bool


class ClientOutcome(_Strict):
    version: Literal[1] = 1
    ok: bool
    response: SystemOneResponse | None = None
    error: ClientError | None = None
    model_requested: str = Field(min_length=1)
    request_sha256: str = Field(pattern=_SHA256)
    purpose: Literal["finding", "pair"]
    finding_ids: tuple[str, ...] = Field(min_length=1, max_length=2)
    elapsed_ms: int | None = Field(default=None, ge=0)
    calls_made: int = Field(ge=0)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.ok != (self.response is not None) or self.ok != (self.error is None):
            raise ValueError("ok must be True exactly when response is present and error is absent")
        return self


class HttpRequest(_Strict):
    method: Literal["POST"] = "POST"
    url: str = Field(min_length=1)
    headers: dict[str, str]
    body: bytes
    timeout_s: float = Field(gt=0)


class HttpResponse(_Strict):
    status: int = Field(ge=100, le=599)
    headers: dict[str, str]
    body: bytes
    final_url: str = Field(min_length=1)


class Transport(Protocol):
    """client が差し替える HTTP 層。redirect を追わず 3xx をそのまま返す。"""

    def send(self, request: HttpRequest) -> HttpResponse: ...
