"""Muse Code adapter: file-based prompts and run-scoped JSONL collection."""

import json
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from tools.agent_runner.adapters import (
    AdapterContext,
    AdapterOutcome,
    Capabilities,
    LaunchSpec,
    ResponseSink,
    token_count,
)
from tools.agent_runner.adapters.json_result import json_object, json_object_reason, request_prompt
from tools.agent_runner.adapters.ndjson import lines
from tools.agent_runner.adapters.skills import prompt_lines
from tools.agent_runner.attempt_output import completed_stdout_lines
from tools.agent_runner.models import Identity, Payload, Receipt, ResultShape, TokenUsage

_Record = dict[str, object]
_RunKey = tuple[str, str]


def _mapping(value: object) -> _Record:
    return cast(_Record, value) if isinstance(value, dict) else {}


def _reject_constant(value: str) -> object:
    raise ValueError("nonstandard JSON constant")


def _read_events(path: Path) -> list[_Record] | None:
    events: list[_Record] = []
    try:
        stdout = path.read_bytes().decode("utf-8", errors="replace")
        for line in lines(stdout):
            if not line.strip():
                continue
            event: object = json.loads(line, parse_constant=_reject_constant)
            if not isinstance(event, dict):
                return None
            events.append(cast(_Record, event))
    except OSError, ValueError, RecursionError:
        return None
    return events


def _nonempty_string(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _run_key(event: _Record) -> _RunKey | None:
    session = _nonempty_string(_mapping(event.get("stream")).get("id"))
    payload = _mapping(event.get("payload"))
    run = _nonempty_string(_mapping(payload.get("run_stream")).get("id"))
    return (session, run) if session is not None and run is not None else None


def _target_run(events: list[_Record]) -> _RunKey | None:
    starts = [event for event in events if event.get("payload_type") == "run.lifecycle.started"]
    return _run_key(starts[0]) if len(starts) == 1 else None


def observe_muse_identity(request_path: Path, *, work_dir: Path, timeout_seconds: float = 2.0) -> Identity:
    """Read the configured identity of the first run that started in this attempt."""
    configured: list[_Record] = []
    with completed_stdout_lines(request_path, work_dir=work_dir, timeout_seconds=timeout_seconds) as stream:
        for line in stream:
            event: object = json.loads(line, parse_constant=_reject_constant)
            if not isinstance(event, dict):
                raise ValueError("Muse attempt stdout has a non-object event")
            record = cast(_Record, event)
            event_type = record.get("payload_type")
            if event_type == "run.model.configured":
                configured.append(record)
            elif event_type == "run.lifecycle.started":
                target = _run_key(record)
                if target is None or any(not part.strip() or part == "unknown" for part in target):
                    raise ValueError("Muse start has no usable session and run ID")
                matches = [item for item in configured if _run_key(item) == target]
                if len(matches) != 1:
                    raise ValueError("Muse start requires exactly one configured model event for the same run")
                model = _nonempty_string(_mapping(matches[0].get("payload")).get("model_id"))
                if model is None or not model.strip() or model == "unknown":
                    raise ValueError("Muse configured event has no usable model ID")
                return Identity(model=model, session_id=target[0])
    raise ValueError("Muse run start did not complete before the observation deadline")


def _response_payload(events: list[_Record], shape: ResultShape, sink: ResponseSink) -> Payload:
    payloads = (_mapping(event.get("payload")) for event in events)
    terminals = [payload for payload in payloads if payload.get("kind") == "run_terminal"]
    if len(terminals) != 1:
        sink.error = "response_not_completed" if terminals else "response_missing"
        return None
    terminal = terminals[0]
    text = terminal.get("text")
    if terminal.get("terminal") != "completed":
        sink.text = _nonempty_string(text)
        sink.error = "response_not_completed" if sink.text is not None else "response_missing"
        return None
    if not isinstance(text, str):
        sink.error = "response_missing"
        return None
    sink.text = text
    if shape == "json":
        payload = json_object(text)
        if payload is None:
            sink.error = "json_object"
            sink.json_reason = json_object_reason(text, first=False)
        return payload
    if not text.strip():
        sink.error = "response_empty"
        return None
    return text


def _usage_models(events: list[_Record]) -> list[_Record]:
    reports = [event for event in events if event.get("payload_type") == "run.usage"]
    if len(reports) != 1:
        return []
    models = _mapping(reports[0].get("payload")).get("models")
    return [_mapping(entry) for entry in cast(list[object], models)] if isinstance(models, list) else []


def _token_usage(models: list[_Record]) -> TokenUsage:
    input_tokens = output_tokens = cached_tokens = 0
    for entry in models:
        input_count = token_count(entry.get("input_tokens"))
        output_count = token_count(entry.get("output_tokens"))
        cached_count = token_count(entry.get("cached_tokens"))
        if input_count is None or output_count is None or cached_count is None:
            return TokenUsage(unmeasured_reason="not_reported")
        input_tokens += input_count
        output_tokens += output_count
        cached_tokens += cached_count
    try:
        return TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens, cache_read_tokens=cached_tokens)
    except ValidationError:
        return TokenUsage(unmeasured_reason="not_reported")


class _MuseAdapter:
    capabilities = Capabilities()

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        agent = context.agent
        request = context.request
        prompt_file = context.receipt_path.parent / "prompt.txt"
        parts = [request_prompt(request.prompt, request.result_shape)]
        parts.extend(prompt_lines(context.work_dir, agent.skill_sources, context.role.skills))
        prompt_file.write_text("\n\n".join(parts), encoding="utf-8")
        argv = (
            *agent.command,
            "--model",
            agent.model,
            "--contributor-mode",
            "on",
            "--yolo",
            "--json",
            "--prompt-file",
            str(prompt_file),
        )
        if agent.effort is not None:
            argv += ("--reasoning-effort", agent.effort)
        return LaunchSpec(argv=(*argv, *agent.args), stdin=b"")

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        sink = context.response_sink
        sink.text = sink.error = sink.json_reason = None
        events = _read_events(stdout_path)
        target = _target_run(events) if events is not None else None
        if events is None or target is None:
            sink.error = "response_missing"
            return AdapterOutcome(state="response_failed", token_usage=TokenUsage(unmeasured_reason="not_reported"))

        matched = [event for event in events if _run_key(event) == target]
        request = context.request
        payload = _response_payload(matched, request.result_shape, sink)
        models = _usage_models(matched)
        names = {_nonempty_string(entry.get("model")) for entry in models}
        identity = Identity(session_id=target[0], model=names.pop() if len(names) == 1 else None)
        usage = _token_usage(models)
        if payload is None:
            return AdapterOutcome(identity=identity, state="response_failed", token_usage=usage)
        receipt = Receipt(
            run_id=request.run_id,
            request_id=request.request_id,
            agent_id=request.agent_id,
            role=request.role,
            status="success",
            payload=payload,
        )
        return AdapterOutcome(receipt=receipt, identity=identity, token_usage=usage)


ADAPTER = _MuseAdapter()
