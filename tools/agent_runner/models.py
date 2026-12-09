"""Strict configuration and wire models for the noninteractive runner."""

import math
import re
from pathlib import Path
from typing import Annotated, Literal, Self, cast

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from tools.agent_runner.worktree_git import PreparationReason as PreparationReason

Runtime = Literal["claude-code", "devin", "pi", "codex", "cursor", "agy", "muse"]
ResultShape = Literal["json", "text"]
State = Literal[
    "success",
    "self",
    "unsupported",
    "launch_failed",
    "awaiting_authentication",
    "awaiting_approval",
    "response_failed",
    "missing_result",
    "invalid_result",
    "timed_out",
    "interrupted",
]
ReceiptStatus = Literal["success", "awaiting_authentication", "awaiting_approval", "response_failed", "interrupted"]
BatchState = Literal["success", "self", "partial_success", "failed"]
Payload = dict[str, object] | str | None

# 収集を最初に拒否した検査の有限分類。例外本文・入力・出力の本文は値にしない。
CollectionReason = Literal[
    "unreadable_output",
    "malformed_json",
    "unsupported_event",
    "event_after_result",
    "duplicate_init",
    "step_before_init",
    "missing_init",
    "invalid_init",
    "invalid_step",
    "invalid_step_shape",
    "invalid_step_index",
    "invalid_step_state",
    "invalid_step_error_type",
    "invalid_step_start",
    "invalid_step_order",
    "invalid_step_transition",
    "invalid_result",
    "conversation_mismatch",
    "incomplete_stream",
    "incomplete_steps",
    "model_mismatch",
    "unsuccessful_result",
    "unsupported_finished_reason",
    "invalid_response",
    "receipt_present",
    "receipt_unavailable",
]
# 生出力に現れた result の status 宣言の有限分類。検証済みの成功を意味しない。
CollectionTerminal = Literal["success", "error", "other", "ambiguous", "absent", "unreadable"]

PreparationStage = Literal["attempt_directory", "worktree"]

ResultCheck = Literal[
    "adapter_state",
    "collect_exception",
    "receipt_invalid",
    "receipt_missing",
    "receipt_preexisting",
    "receipt_mismatch",
    "payload_empty",
    "payload_shape",
    "payload_check",
    "response_missing",
    "json_object",
    "response_empty",
    "response_not_completed",
    "exit_code",
    "process_state",
    "collection",
    "stop_unconfirmed",
    "redaction_failed",
]


def _identifier(value: object) -> object:
    if isinstance(value, str) and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value):
        raise ValueError("invalid identifier")
    return value


def _nonblank(value: object) -> object:
    if isinstance(value, str) and (not value.strip() or "\x00" in value):
        raise ValueError("text must be nonblank and contain no NUL")
    return value


def _argument(value: object) -> object:
    if isinstance(value, str) and "\x00" in value:
        raise ValueError("argument must contain no NUL")
    return value


Identifier = Annotated[str, BeforeValidator(_identifier)]
Nonblank = Annotated[str, BeforeValidator(_nonblank)]
Argument = Annotated[str, BeforeValidator(_argument)]
PositiveSeconds = Annotated[float, Field(gt=0)]
Command = Annotated[list[Argument], Field(min_length=1)]
ElapsedSeconds = Annotated[float, Field(ge=0)]


class StrictModel(BaseModel):
    """Reject extra keys, coercion, and nonfinite numbers at every boundary."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    @field_validator("schema_version", mode="before", check_fields=False)
    @classmethod
    def _schema_version(cls, value: object) -> object:
        # Literal[1] alone accepts True because bool is an int subclass.
        if type(value) is not int or value != 1:
            raise ValueError("unsupported schema version")
        return value

    @field_validator("payload", mode="before", check_fields=False)
    @classmethod
    def _payload(cls, value: object) -> object:
        """Accept only JSON values, including within an otherwise arbitrary object map."""
        active: set[int] = set()

        def visit(item: object) -> None:
            if item is None or type(item) in (str, bool, int):
                return
            if type(item) is float and math.isfinite(item):
                return
            item_id = id(item)
            if isinstance(item, (dict, list)):
                if item_id in active:
                    raise ValueError("payload must not contain cycles")
                active.add(item_id)
                if isinstance(item, dict):
                    for key, child in cast(dict[object, object], item).items():
                        if type(key) is not str:
                            raise ValueError("payload keys must be strings")
                        visit(child)
                else:
                    for child in cast(list[object], item):
                        visit(child)
                active.remove(item_id)
                return
            raise ValueError("payload must contain only JSON values")

        visit(value)
        return value


class CollectionDiagnostic(StrictModel):
    """A collector's finite classifications; never input text, exception text, or model output.

    reason is the first check that rejected collection (None when it completed).
    terminal is the status declaration observed in the raw stream, whether before or
    after that rejection; it is not verified and never used for acceptance.
    Existing instances are revalidated too: model_copy and model_construct bypass
    validation, so their values must still be one of the finite classifications.
    """

    model_config = ConfigDict(revalidate_instances="always")

    reason: CollectionReason | None = None
    terminal: CollectionTerminal


class PreparationDiagnostic(StrictModel):
    """Finite preparation-boundary classifications; never paths, stderr text, or secrets.

    Existing instances are revalidated too: model_copy and model_construct bypass
    validation, so their values must still be one of the finite classifications.
    """

    model_config = ConfigDict(revalidate_instances="always")

    stage: PreparationStage
    reason: PreparationReason


class Agent(StrictModel):
    runtime: Runtime
    command: list[Argument] = Field(min_length=1)
    model: Nonblank
    model_key: Nonblank | None = None
    provider: Nonblank | None = None
    effort: Nonblank | None = None
    approval: Literal["noninteractive"] = "noninteractive"
    skill_sources: list[Nonblank] = Field(default_factory=list)
    args: list[Argument] = Field(default_factory=list)
    env: list[str] = Field(default_factory=list)

    @field_validator("command")
    @classmethod
    def _executable(cls, value: list[str]) -> list[str]:
        _nonblank(value[0])
        return value

    @field_validator("env")
    @classmethod
    def _environment_names(cls, value: list[str]) -> list[str]:
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) for name in value):
            raise ValueError("environment entries must be variable names")
        return value


class Role(StrictModel):
    skills: list[Nonblank] = Field(default_factory=list)
    writes: bool
    deadline_seconds: PositiveSeconds
    result_shape: ResultShape


class Assignment(StrictModel):
    agents: list[Identifier] = Field(min_length=1)
    fallback: list[Identifier] = Field(default_factory=list)

    @field_validator("agents")
    @classmethod
    def _self_alone(cls, value: list[str]) -> list[str]:
        if "self" in value and value != ["self"]:
            raise ValueError("self must be the only assigned agent")
        return value

    @field_validator("fallback")
    @classmethod
    def _no_self_fallback(cls, value: list[str]) -> list[str]:
        if "self" in value:
            raise ValueError("self is not a fallback agent")
        return value


class Workflow(StrictModel):
    assignments: dict[Identifier, Assignment] = Field(min_length=1)
    exclude_same_model_as: dict[Identifier, Identifier] = Field(default_factory=dict)
    # CLI が result.json を保存した後に順に起動する argv（hooks.py）。結果の状態は変えない
    after_run: list[Command] = Field(default_factory=list[list[str]])

    @field_validator("after_run")
    @classmethod
    def _executables(cls, value: list[list[str]]) -> list[list[str]]:
        for command in value:
            _nonblank(command[0])
        return value


class Config(StrictModel):
    schema_version: Literal[1] = 1
    agents: dict[Identifier, Agent] = Field(default_factory=dict)
    roles: dict[Identifier, Role] = Field(default_factory=dict)
    workflows: dict[Identifier, Workflow] = Field(default_factory=dict)

    @field_validator("agents")
    @classmethod
    def _reserve_self(cls, value: dict[str, Agent]) -> dict[str, Agent]:
        if "self" in value:
            raise ValueError("self is reserved")
        return value


class Request(StrictModel):
    schema_version: Literal[1] = 1
    run_id: Identifier
    request_id: Identifier
    agent_id: Identifier
    role: Identifier
    work_dir: Path
    prompt: str
    deadline_seconds: PositiveSeconds
    result_shape: ResultShape


class Receipt(StrictModel):
    schema_version: Literal[1] = 1
    run_id: Identifier
    request_id: Identifier
    agent_id: Identifier
    role: Identifier
    status: ReceiptStatus
    payload: Payload = None


class Identity(StrictModel):
    model: str | None = None
    provider: str | None = None
    effort: str | None = None
    session_id: str | None = None
    cli_version: str | None = None
    skill_versions: dict[str, str] = Field(default_factory=dict)


class ResultError(StrictModel):
    check: ResultCheck
    field: str | None = None
    detail: str | None = None


class PayloadCheckDiagnostic(StrictModel):
    outcome: Literal["false", "exception", "problems", "other", "skipped"]
    exception_type: str | None = None
    problems: list[str] = Field(default_factory=list[str])


class ResultDiagnostic(StrictModel):
    response: str | None = None
    # UTF-8 byte count after redaction, before truncation.
    response_length: int | None = None
    response_truncated: bool = False
    errors: list[ResultError] = Field(default_factory=list[ResultError])
    payload_check: PayloadCheckDiagnostic | None = None


class ResponseRecord(StrictModel):
    state: Literal["saved", "skipped", "failed"]
    reason: (
        Literal[
            "stop_unconfirmed",
            "sensitive",
            "no_response",
            "not_in_template",
            "template_unreadable",
            "redaction_failed",
            "store_unavailable",
            "write_failed",
        ]
        | None
    ) = None
    path: Path | None = None


TokenUnmeasuredReason = Literal["not_supported", "not_reported", "not_collected"]
_TokenCount = Annotated[int, Field(ge=0)]


class TokenUsage(StrictModel):
    # Input includes cache reads and writes, when applicable.
    input_tokens: _TokenCount | None = None
    output_tokens: _TokenCount | None = None
    cache_read_tokens: _TokenCount | None = None
    cache_write_tokens: _TokenCount | None = None
    unmeasured_reason: TokenUnmeasuredReason | None = None

    @model_validator(mode="after")
    def _check_measurement(self) -> Self:
        counts = (self.input_tokens, self.output_tokens, self.cache_read_tokens, self.cache_write_tokens)
        if self.unmeasured_reason is not None:
            if any(count is not None for count in counts):
                raise ValueError("unmeasured usage must not contain token counts")
        elif self.input_tokens is None or self.output_tokens is None:
            raise ValueError("measured usage requires input and output token counts")
        # A completed model call uses input tokens, so two zeros are runtime defaults.
        # Adapters turn this validation error into not_reported.
        elif self.input_tokens == 0 and self.output_tokens == 0:
            raise ValueError("measured usage must not be all zero")
        return self


class Attempt(StrictModel):
    agent_id: Identifier
    state: State
    # Observed before adapter/runner checks replace state; diagnostic only.
    reported_state: State | None = None
    identity: Identity = Field(default_factory=Identity)
    exit_code: int | None = None
    elapsed_seconds: ElapsedSeconds
    stop_confirmed: bool
    work_dir: Path | None = None
    stdout_path: Path | None = None
    stderr_path: Path | None = None
    request_path: Path | None = None
    sensitive_paths: list[Path] = Field(default_factory=list[Path])
    payload: Payload = None
    # Tool names observed as denied; diagnostic only, never used for state or fallback.
    # Records written before the field existed read as empty.
    denied_tools: list[str] = Field(default_factory=list[str])
    # Finite collector classifications; diagnostic only, never used for state or fallback.
    # Records written before the field existed read as None.
    collection_diagnostic: CollectionDiagnostic | None = None
    # Finite preparation-boundary classifications; diagnostic only, never used for state or fallback.
    # Records written before the field existed read as None.
    preparation_diagnostic: PreparationDiagnostic | None = None
    # Failed result checks; diagnostic only, never used for state or fallback.
    result_diagnostic: ResultDiagnostic | None = None
    # Response retention; diagnostic only, never used for state or fallback.
    # Records written before the field existed read as None.
    response_record: ResponseRecord | None = None
    # Token usage is a reference record, never used for state or fallback.
    # Records written before the field existed read as None.
    token_usage: TokenUsage | None = None


class Result(StrictModel):
    request_id: Identifier
    role: Identifier
    requested_agent: Identifier
    actual_agent: Identifier
    state: State
    attempts: list[Attempt]
    fallback_exhausted: bool = False


# head_moved は古い記録の読み取りのために残す。監査は新しく出さない（#1099）。
AuditReason = Literal[
    "checkout_missing",
    "not_directory",
    "git_unavailable",
    "filesystem_unavailable",
    "audit_unavailable",
    "content_changed",
    "head_moved",
]


class CheckoutAudit(StrictModel):
    """Observations only: fixed reasons, no Git stderr or attribution to a worker.

    protected marks the checkout given to the run (every registration when the
    target is unknown). target marks a finding about the identified target itself;
    only unauditable registrations that are not the target block acceptance.
    Records written before protected existed read as protected; records written
    before target existed read as non-target, so they keep blocking acceptance.
    """

    path: str
    kind: Literal["unavailable_before", "unavailable_after", "content_changed", "removed", "head_moved"]
    reason: AuditReason
    locked: bool = False
    prunable: bool = False
    protected: bool = True
    target: bool = False


class BatchResult(StrictModel):
    """outside_changes blocks strict consumers; unprotected_changes is non-blocking.

    outside_changes holds unauditable registrations other than the identified
    target. unprotected_changes holds every other observation: content changes
    and removals of the target and other checkouts, and the target's own audit
    failures. Both come from checkout_audit (workspace.blocks_acceptance).
    Records written before unprotected_changes existed read it as empty.
    """

    schema_version: Literal[1] = 1
    run_id: Identifier
    state: BatchState
    assignments: dict[Identifier, list[Identifier]]
    results: list[Result]
    outside_changes: list[str]
    unprotected_changes: list[str] = Field(default_factory=list[str])
    checkout_audit: list[CheckoutAudit] = Field(default_factory=list[CheckoutAudit])
    elapsed_seconds: ElapsedSeconds
    artifact_dir: Path
