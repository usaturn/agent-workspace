"""agy の単発 stream-json 入力と、完了・モデルを検査するローカル collector。"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec, skills
from tools.agent_runner.adapters.json_result import json_object, request_prompt
from tools.agent_runner.agy_identity import parse_init_identity
from tools.agent_runner.models import Identity, Receipt, ResultShape, State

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


@dataclass
class _Stream:
    conversation: str | None = None
    model: str | None = None
    steps: dict[int, tuple[str, str]] = field(default_factory=dict[int, tuple[str, str]])
    result: dict[str, object] | None = None

    def add(self, event: dict[str, object]) -> None:
        if self.result is not None:
            raise ValueError("event after result")
        match event.get("event"):
            case "init":
                if self.conversation is not None:
                    raise ValueError("duplicate init")
                identity = parse_init_identity(event)
                self.conversation = identity.session_id
                self.model = identity.model
            case "step_update":
                if self.conversation is None:
                    raise ValueError("step before init")
                self._step(_object(event.get("step_update")))
            case "result":
                # Keep typed error diagnostics even for the init-less ERROR envelope.
                self.result = _object(event.get("result"))
                if self.conversation is None or _nonblank(self.result.get("conversation_id")) != self.conversation:
                    raise ValueError("result conversation mismatch")
            case _:
                raise ValueError("unsupported event")

    def _step(self, step: dict[str, object]) -> None:
        if _nonblank(step.get("conversation_id")) != self.conversation:
            raise ValueError("step conversation mismatch")
        index = step.get("step_index")
        if type(index) is not int or index < 0:
            raise ValueError("invalid step index")
        kind = _nonblank(step.get("step_type"))
        state = step.get("state")
        if state not in ("ACTIVE", "DONE"):
            raise ValueError("unsupported step state")
        previous = self.steps.get(index)
        if previous is None:
            if not self.steps and kind != "user_input":
                raise ValueError("first step must be input")
            if index <= max(self.steps, default=-1):
                raise ValueError("new step must follow existing steps")
        elif previous[0] != kind or previous[1] == "DONE":
            raise ValueError("step type changed or updated after completion")
        self.steps[index] = (kind, cast(str, state))

    def completed_result(self) -> dict[str, object]:
        if self.result is None or self.model is None or not self.steps:
            raise ValueError("incomplete stream")
        kinds = [kind for kind, state in self.steps.values() if state == "DONE"]
        if len(kinds) != len(self.steps) or kinds.count("user_input") != 1 or "agent_response" not in kinds:
            raise ValueError("incomplete steps or not a single request")
        return self.result


def _payload(result: dict[str, object], shape: ResultShape) -> dict[str, object] | str:
    if result.get("status") != "SUCCESS" or not _empty(result.get("error")):
        raise ValueError("unsuccessful terminal result")
    if result.get("finished_reason") not in (None, ""):
        raise ValueError("unsupported finished reason")
    response = _nonblank(result.get("response"))
    if shape == "text":
        return response
    payload = json_object(response)
    if not payload:
        raise ValueError("expected nonempty result object")
    return payload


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
        receipt: Receipt | None = None
        try:
            for line in stdout_path.read_bytes().decode("utf-8").split("\n"):
                if line.strip():
                    stream.add(_object(json.loads(line, parse_constant=_reject_constant)))
            result = stream.completed_result()
            if stream.model != context.agent.model:
                raise ValueError("observed model mismatch")
            receipt = Receipt(
                run_id=context.request.run_id,
                request_id=context.request.request_id,
                agent_id=context.request.agent_id,
                role=context.request.role,
                status="success",
                payload=_payload(result, context.request.result_shape),
            )
        except OSError, UnicodeError, ValueError:
            pass
        diagnostic = _diagnostic_state(stream.result, stderr_path)
        state: State = diagnostic or ("success" if receipt is not None else "response_failed")
        try:
            # lstat also sees dangling symlinks; agy never owns a receipt file.
            context.receipt_path.lstat()
        except FileNotFoundError:
            pass
        except OSError:
            state = "response_failed"
        else:
            state = "response_failed"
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
        )


ADAPTER = Agy()
