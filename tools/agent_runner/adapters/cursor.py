"""Cursor CLI (`agent -p`) adapter: stream-json events for identity and results."""

import json
import re
from pathlib import Path
from typing import cast

from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.adapters.json_result import first_json_object as _json_object
from tools.agent_runner.adapters.json_result import json_object_reason, request_prompt
from tools.agent_runner.adapters.ndjson import lines
from tools.agent_runner.adapters.skills import prompt_lines, verified_versions
from tools.agent_runner.models import Identity, Receipt, State

_AUTHENTICATION = re.compile(
    r"(?i)(not logged in|login required|please log in|unauthorized|invalid api key|api key is invalid|"
    r"authentication (?:required|failed)|token expired)"
)
_APPROVAL = re.compile(r"(?i)(workspace trust required|trust the contents|approval required)")
_SKILL_FILE = re.compile(r"(/[^\s\"'\\]+/skills/[^\s\"'\\]+/SKILL\.md)")


def _prompt(context: AdapterContext) -> str:
    parts = [request_prompt(context.request.prompt, context.request.result_shape)]
    parts.extend(prompt_lines(context.work_dir, context.agent.skill_sources, context.role.skills))
    return "\n\n".join(parts)


def _event(line: str) -> dict[str, object] | None:
    try:
        value: object = json.loads(line)
    except json.JSONDecodeError:
        return None
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _read(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _read_evidence(event: dict[str, object]) -> list[tuple[str, str]]:
    """Complete untruncated readToolCall completions with their returned content.

    Evidence must come from the result (returned path and content), never from
    the call arguments. Partial ranges, exceeded limits, and missing content
    stay unknown.
    """
    if event.get("type") != "tool_call" or event.get("subtype") != "completed":
        return []
    tool_call = event.get("tool_call")
    if not isinstance(tool_call, dict):
        return []
    read = cast(dict[str, object], tool_call).get("readToolCall")
    if not isinstance(read, dict):
        return []
    result = cast(dict[str, object], read).get("result")
    if not isinstance(result, dict):
        return []
    read_result = cast(dict[str, object], result)
    success = read_result.get("success")
    if "error" in read_result or not isinstance(success, dict):
        return []
    read_success = cast(dict[str, object], success)
    path = read_success.get("path")
    content = read_success.get("content")
    if not isinstance(path, str) or not isinstance(content, str):
        return []
    if read_success.get("exceededLimit") is not False or read_success.get("isEmpty") is True:
        return []
    read_range = read_success.get("readRange")
    if not isinstance(read_range, dict):
        return []
    read_range = cast(dict[str, object], read_range)
    start = read_range.get("startLine")
    end = read_range.get("endLine")
    total = read_success.get("totalLines")
    if type(start) is not int or type(end) is not int or type(total) is not int:
        return []
    if start != 1 or end != total:
        return []
    return [(path, content)]


def _skill_versions(text: str) -> dict[str, str]:
    """Version map from completed reads whose returned content still equals the present bytes."""
    evidence: list[tuple[str, str]] = []
    for line in lines(text):
        event = _event(line)
        if event is None:
            continue
        for item in _read_evidence(event):
            if not _SKILL_FILE.fullmatch(item[0]):
                continue
            evidence.append(item)
    return verified_versions(evidence)


def _assistant_texts(events: list[dict[str, object]]) -> list[str]:
    """assistant イベントごとの本文（``message.content`` の text ブロックの連結）。"""
    texts: list[str] = []
    for event in events:
        if event.get("type") != "assistant":
            continue
        message = event.get("message")
        content = cast(dict[str, object], message).get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        texts.append(
            "".join(
                cast(str, block_map["text"])
                for block in cast(list[object], content)
                if isinstance(block, dict)
                and (block_map := cast(dict[str, object], block)).get("type") == "text"
                and isinstance(block_map.get("text"), str)
            )
        )
    return texts


def _diagnostics(stdout: str, stderr: str) -> str:
    """CLI-emitted diagnostics: stderr, non-JSON stdout lines, and failure events.

    A failed result whose ``result`` equals the model's assistant text in the same
    stream is matched without that field; anything else is matched as the whole line.
    """
    rows = [(line, _event(line)) for line in lines(stdout) if line.strip()]
    texts = _assistant_texts([event for _, event in rows if event is not None])
    bodies = {"".join(texts).strip(), texts[-1].strip()} if texts else set[str]()
    parts = [stderr]
    for line, event in rows:
        if event is None or event.get("type") == "error":
            parts.append(line)
        elif event.get("type") == "result" and event.get("is_error") is True:
            result = event.get("result")
            if isinstance(result, str) and result.strip() in bodies:
                parts.append(json.dumps({key: value for key, value in event.items() if key != "result"}))
            else:
                parts.append(line)
    return "\n".join(parts)


class _CursorAdapter:
    capabilities = Capabilities()

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        agent = context.agent
        model = agent.model if agent.effort is None else f"{agent.model}[effort={agent.effort}]"
        argv = [*agent.command, "-p", "--output-format", "stream-json", "--trust"]
        # writes=false is only an instruction (#752): --mode ask/plan reject shell commands, and Cursor's sandbox
        # blocks the review helpers' writes outside the worktree, so read-only roles get the shell with it off
        argv += ["-f"] if context.role.writes else ["-f", "--sandbox", "disabled"]
        argv += ["--model", model, *agent.args]
        return LaunchSpec(tuple(argv), _prompt(context).encode("utf-8"))

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        stdout = _read(stdout_path)
        stderr = _read(stderr_path)
        events = [e for e in (_event(line) for line in lines(stdout)) if e is not None]

        session_id: str | None = None
        model: str | None = None
        for event in events:
            if event.get("type") == "system" and event.get("subtype") == "init":
                sid = event.get("session_id")
                if isinstance(sid, str):
                    session_id = sid
                observed = event.get("model")
                if isinstance(observed, str):
                    model = observed
                break
        identity = Identity(model=model, session_id=session_id, skill_versions=_skill_versions(stdout))

        def failed(state: State) -> AdapterOutcome:
            return AdapterOutcome(identity=identity, state=state)

        result: str | None = None
        errored = False
        for event in events:
            if event.get("type") != "result":
                continue
            if event.get("is_error") is True:
                errored = True
            candidate = event.get("result")
            if isinstance(candidate, str):
                result = candidate
        sink = context.response_sink
        sink.text = result
        if result is None:
            sink.error = "response_missing"
        elif errored:
            sink.error = "response_not_completed"

        diagnostics = _diagnostics(stdout, stderr)
        if _AUTHENTICATION.search(diagnostics):
            return failed("awaiting_authentication")
        if _APPROVAL.search(diagnostics):
            return failed("awaiting_approval")
        if errored or result is None:
            return failed("response_failed")
        if context.request.result_shape == "json":
            payload = _json_object(result)
            if payload is None:
                sink.error = "json_object"
                sink.json_reason = json_object_reason(result, first=True)
                return failed("response_failed")
        else:
            if not result.strip():
                sink.error = "response_empty"
                return failed("response_failed")
            payload = result
        request = context.request
        receipt = Receipt(
            run_id=request.run_id,
            request_id=request.request_id,
            agent_id=request.agent_id,
            role=request.role,
            status="success",
            payload=payload,
        )
        return AdapterOutcome(receipt=receipt, identity=identity)


ADAPTER = _CursorAdapter()
