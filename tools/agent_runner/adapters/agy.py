"""agy の単発 stream-json 入力と、完了・モデルを検査するローカル collector。"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec, ResponseSink, skills
from tools.agent_runner.adapters.json_result import json_object, json_object_reason, request_prompt
from tools.agent_runner.agy_identity import parse_init_identity
from tools.agent_runner.models import (
    CollectionDiagnostic,
    CollectionReason,
    CollectionTerminal,
    Identity,
    Receipt,
    ResultShape,
    State,
)

_AUTH = re.compile(
    r"not logged in|not authenticated|authentication (?:is )?(?:required|failed|failure|error|timed out)"
    r"|(?:missing|invalid|expired) credentials?|credentials? (?:are )?(?:missing|invalid|expired|required)",
    re.IGNORECASE,
)
_APPROVAL = re.compile(
    r"awaiting approval|requires? approval|approval required|permission (?:denied|required)|workspace trust",
    re.IGNORECASE,
)


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return cast(dict[str, object], value)


def _nonblank(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected nonblank text")
    return value


def _reject_constant(value: str) -> object:
    raise ValueError("nonstandard JSON constant")


def _empty(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


class _Rejected(Exception):
    """最初に拒否した検査の有限分類。例外本文は分類値に使わない。"""

    reason: CollectionReason

    def __init__(self, reason: CollectionReason) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass
class _Stream:
    conversation: str | None = None
    model: str | None = None
    steps: dict[int, tuple[str, str]] = field(default_factory=dict[int, tuple[str, str]])
    result: dict[str, object] | None = None

    def add(self, event: dict[str, object]) -> None:
        if self.result is not None:
            raise _Rejected("event_after_result")
        match event.get("event"):
            case "init":
                if self.conversation is not None:
                    raise _Rejected("duplicate_init")
                try:
                    identity = parse_init_identity(event)
                except ValueError:
                    raise _Rejected("invalid_init") from None
                self.conversation = identity.session_id
                self.model = identity.model
            case "step_update":
                if self.conversation is None:
                    raise _Rejected("step_before_init")
                try:
                    step = _object(event.get("step_update"))
                except ValueError:
                    raise _Rejected("invalid_step_shape") from None
                self._step(step)
            case "result":
                # Keep typed error diagnostics even for the init-less ERROR envelope.
                try:
                    result = _object(event.get("result"))
                except ValueError:
                    raise _Rejected("invalid_result") from None
                self.result = result
                if self.conversation is None:
                    raise _Rejected("missing_init")
                try:
                    conversation = _nonblank(result.get("conversation_id"))
                except ValueError:
                    raise _Rejected("invalid_result") from None
                if conversation != self.conversation:
                    raise _Rejected("conversation_mismatch")
            case _:
                raise _Rejected("unsupported_event")

    def _step(self, step: dict[str, object]) -> None:
        try:
            conversation = _nonblank(step.get("conversation_id"))
        except ValueError:
            raise _Rejected("invalid_step_shape") from None
        if conversation != self.conversation:
            raise _Rejected("conversation_mismatch")
        index = step.get("step_index")
        if type(index) is not int or index < 0:
            raise _Rejected("invalid_step_index")
        try:
            kind = _nonblank(step.get("step_type"))
        except ValueError:
            raise _Rejected("invalid_step_shape") from None
        state = step.get("state")
        if state not in ("ACTIVE", "DONE", "ERROR"):
            raise _Rejected("invalid_step_state")
        if state == "ERROR" and kind != "tool":
            raise _Rejected("invalid_step_error_type")
        previous = self.steps.get(index)
        if previous is None:
            if not self.steps and kind != "user_input":
                raise _Rejected("invalid_step_start")
            if index <= max(self.steps, default=-1):
                raise _Rejected("invalid_step_order")
        elif previous[0] != kind or previous[1] in ("DONE", "ERROR"):
            raise _Rejected("invalid_step_transition")
        self.steps[index] = (kind, cast(str, state))

    def completed_result(self) -> dict[str, object]:
        if self.result is None or self.model is None or not self.steps:
            raise _Rejected("incomplete_stream")
        done = {index: kind for index, (kind, state) in self.steps.items() if state == "DONE"}
        errors = {index for index, (_, state) in self.steps.items() if state == "ERROR"}
        kinds = list(done.values())
        completed = len(done) + len(errors) == len(self.steps)
        if not completed or kinds.count("user_input") != 1 or "agent_response" not in kinds:
            raise _Rejected("incomplete_steps")
        if errors and not any(kind == "agent_response" and index > max(errors) for index, kind in done.items()):
            raise _Rejected("incomplete_steps")
        return self.result


def _payload(result: dict[str, object], shape: ResultShape, sink: ResponseSink) -> dict[str, object] | str:
    if result.get("status") != "SUCCESS" or not _empty(result.get("error")):
        raise _Rejected("unsuccessful_result")
    if result.get("finished_reason") not in (None, ""):
        raise _Rejected("unsupported_finished_reason")
    response = result.get("response")
    if not isinstance(response, str):
        raise _Rejected("invalid_response")
    if shape == "text":
        if not response.strip():
            sink.error = "response_empty"
            raise _Rejected("invalid_response")
        return response
    try:
        payload = json_object(response)
    except ValueError:
        raise _Rejected("invalid_response") from None
    if payload is None:
        sink.error = "json_object"
        sink.json_reason = json_object_reason(response, first=False)
    if not payload:
        raise _Rejected("invalid_response")
    return payload


def _terminal(text: str | None) -> CollectionTerminal:
    """生出力の result が宣言した status を有限分類にする。検証済みの成功ではない。

    重複・形の不正・判読できない出力は区別し、成功の証明にしない。入力本文は保持しない。
    """
    if text is None:
        return "unreadable"
    observed: list[CollectionTerminal] = []
    uncertain = False
    for line in text.split("\n"):
        if not line.strip():
            continue
        try:
            raw = json.loads(line, parse_constant=_reject_constant)
        except ValueError, RecursionError:
            # 深い入れ子は RecursionError になる。判読できない行は成功の証拠に
            # しないが、診断用の走査をそこで止めない。
            uncertain = True
            continue
        if not isinstance(raw, dict):
            continue
        event = cast(dict[str, object], raw)
        if event.get("event") != "result":
            continue
        declared = event.get("result")
        if not isinstance(declared, dict):
            observed.append("ambiguous")
            continue
        status: object = cast(dict[str, object], declared).get("status")
        match status:
            case "SUCCESS":
                observed.append("success")
            case "ERROR":
                observed.append("error")
            case str():
                observed.append("other")
            case _:
                observed.append("ambiguous")
    if len(observed) > 1:
        return "ambiguous"
    if observed:
        return observed[0]
    return "unreadable" if uncertain else "absent"


def _observed_terminal(text: str | None) -> CollectionTerminal:
    """診断用の走査だけを隔離し、その失敗を既存の collection 判定へ波及させない。"""
    try:
        return _terminal(text)
    except Exception:
        return "unreadable"


def _diagnostic_state(result: dict[str, object] | None, stderr_path: Path) -> State | None:
    error = result.get("error") if result is not None else None
    try:
        stderr = stderr_path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        stderr = ""
    # Never classify authentication/approval from a response or text_delta.
    diagnostics = "\n".join((error if isinstance(error, str) else "", stderr))
    if _AUTH.search(diagnostics):
        return "awaiting_authentication"
    if _APPROVAL.search(diagnostics):
        return "awaiting_approval"
    return None


def _skill_path(name: str, work_dir: Path) -> Path:
    path = Path(name)
    path = path if path.is_absolute() else work_dir / path
    if path.is_dir():
        path /= "SKILL.md"
    if path.name != "SKILL.md" or not path.is_file():
        raise ValueError("required skill path is not an existing SKILL.md")
    return path.resolve()


def _skill_lines(context: AdapterContext) -> list[str]:
    names: list[str] = []
    explicit: list[Path] = []
    for name in context.role.skills:
        path = Path(name)
        if path.is_absolute() or "/" in name or name in (".", "..") or path.name == "SKILL.md":
            explicit.append(_skill_path(name, context.work_dir))
        else:
            names.append(name)
    resolved = skills.configured_skill_paths(context.work_dir, context.agent.skill_sources, names)
    # A bare relative directory is also an explicit path when it really exists;
    # this does not search native skill roots for an unresolved required name.
    explicit.extend(_skill_path(name, context.work_dir) for name in names if name not in resolved)
    names = [name for name in names if name in resolved]
    return [
        *skills.prompt_lines(context.work_dir, context.agent.skill_sources, names),
        *(f"Read and use the required skill at: {path}." for path in explicit),
    ]


class Agy:
    capabilities = Capabilities()

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        prompt = "\n".join(
            [request_prompt(context.request.prompt, context.request.result_shape), *_skill_lines(context)]
        )
        return LaunchSpec(
            argv=(
                *context.agent.command,
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--model",
                context.agent.model,
                "--dangerously-skip-permissions",
                *context.agent.args,
            ),
            stdin=(json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n").encode(
                "utf-8"
            ),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        stream = _Stream()
        sink = context.response_sink
        sink.error = "response_missing"
        receipt: Receipt | None = None
        reason: CollectionReason | None = None
        try:
            text: str | None = stdout_path.read_bytes().decode("utf-8")
        except OSError, UnicodeError:
            text = None
            reason = "unreadable_output"
        if text is not None:
            for line in text.split("\n"):
                if not line.strip():
                    continue
                try:
                    stream.add(_object(json.loads(line, parse_constant=_reject_constant)))
                except _Rejected as error:
                    reason = error.reason
                    break
                except ValueError:
                    reason = "malformed_json"
                    break
                finally:
                    # add() retains a result envelope even if its validation rejects it.
                    if stream.result is not None and isinstance(response := stream.result.get("response"), str):
                        sink.text = response
                        sink.error = None
            else:
                try:
                    result = stream.completed_result()
                    if stream.model != context.agent.model:
                        raise _Rejected("model_mismatch")
                    receipt = Receipt(
                        run_id=context.request.run_id,
                        request_id=context.request.request_id,
                        agent_id=context.request.agent_id,
                        role=context.request.role,
                        status="success",
                        payload=_payload(result, context.request.result_shape, sink),
                    )
                except _Rejected as error:
                    reason = error.reason
                except ValueError:
                    reason = "invalid_response"
        diagnostic = _diagnostic_state(stream.result, stderr_path)
        state: State = diagnostic or ("success" if receipt is not None else "response_failed")
        try:
            # lstat also sees dangling symlinks; agy never owns a receipt file.
            context.receipt_path.lstat()
        except FileNotFoundError:
            pass
        except OSError:
            state = "response_failed"
            reason = reason or "receipt_unavailable"
        else:
            state = "response_failed"
            reason = reason or "receipt_present"
        reported: State = (
            "success"
            if stream.result is not None and stream.result.get("status") == "SUCCESS"
            else diagnostic or "response_failed"
        )
        return AdapterOutcome(
            receipt=receipt if state == "success" else None,
            identity=Identity(model=stream.model, session_id=stream.conversation),
            state=state,
            reported_state=reported,
            collection_diagnostic=CollectionDiagnostic(reason=reason, terminal=_observed_terminal(text)),
        )


ADAPTER = Agy()
