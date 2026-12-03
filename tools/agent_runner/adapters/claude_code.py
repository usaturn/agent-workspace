"""Claude Code adapter: ``claude -p`` with ``--output-format stream-json``.

The prompt goes over stdin; stdout is NDJSON whose ``system``/``init`` event
reports the observed model, session, and CLI version, and whose ``result``
event carries the final text, error flag, and permission denials. Only local
parsing happens here; this module never starts a process.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import cast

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
from tools.agent_runner.models import Identity, Payload, Receipt, ReceiptStatus, Request, ResultShape, TokenUsage

_AUTH = re.compile(
    r"(?:not logged in|not authenticated|sign[ -]?in|log ?in|unauthorized|forbidden"
    r"|authentication|invalid api key|missing api key|no api key|api key is invalid"
    r"|oauth|\b40[13]\b|credentials? (?:missing|invalid|expired))",
    re.IGNORECASE,
)
_APPROVAL = re.compile(
    r"(?:workspace trust|trust this|awaiting approval|requires? approval"
    r"|permission (?:denied|required)|grant access|confirm(?:ed)? (?:to )?continue)",
    re.IGNORECASE,
)
_INTERRUPT = re.compile(r"interrupt|abort|cancel", re.IGNORECASE)
_SKILL_FILE = "SKILL.md"
_SKILL_ROOTS = (".claude/skills", ".agents/skills", ".devin/skills")


def _events(path: Path) -> Iterator[dict[str, object]]:
    try:
        data = path.read_bytes()
    except OSError:
        return
    for line in lines(data.decode("utf-8", errors="replace")):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            value: object = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            yield cast(dict[str, object], value)


def _text(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _payload(text: str, shape: ResultShape, sink: ResponseSink) -> tuple[ReceiptStatus, Payload]:
    if shape == "text":
        if text.strip():
            return "success", text
        sink.error = "response_empty"
    else:
        parsed = json_object(text)
        if parsed is not None:
            return "success", parsed
        sink.error = "json_object"
        sink.json_reason = json_object_reason(text, first=False)
    return "response_failed", None


def _failure_status(*texts: str) -> ReceiptStatus | None:
    combined = "\n".join(text for text in texts if text)
    if not combined.strip():
        return None
    if _AUTH.search(combined):
        return "awaiting_authentication"
    if _APPROVAL.search(combined):
        return "awaiting_approval"
    return None


def _receipt(request: Request, status: ReceiptStatus, payload: Payload = None) -> Receipt:
    return Receipt(
        run_id=request.run_id,
        request_id=request.request_id,
        agent_id=request.agent_id,
        role=request.role,
        status=status,
        payload=payload,
    )


def _skill_md(name: str, work_dir: Path, sources: Iterable[str]) -> Path | None:
    text = name.strip().strip("'\"")
    if not text:
        return None
    candidates: list[Path] = []
    direct = Path(text)
    if direct.is_absolute():
        candidates.extend((direct, direct / _SKILL_FILE))
    else:
        for source in sources:
            base = Path(source)
            candidates.extend((base / direct, base / direct / _SKILL_FILE, base / direct.name / _SKILL_FILE))
        candidates.extend(work_dir / root / text / _SKILL_FILE for root in _SKILL_ROOTS)
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _skill_versions(names: Iterable[str], work_dir: Path, sources: Iterable[str]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for name in dict.fromkeys(names):
        path = _skill_md(name, work_dir, sources)
        if path is None:
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
        versions.setdefault(path.parent.name, f"sha256:{digest}")
    return versions


def _message(event: dict[str, object]) -> dict[str, object] | None:
    message = event.get("message")
    return cast(dict[str, object], message) if isinstance(message, dict) else None


def _used_skills(events: list[dict[str, object]]) -> list[str]:
    """Skill names actually invoked through a Skill tool_use block."""
    names: list[str] = []
    for event in events:
        if event.get("type") != "assistant":
            continue
        message = _message(event)
        if message is None:
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in cast(list[object], content):
            if not isinstance(block, dict):
                continue
            block_map = cast(dict[str, object], block)
            if block_map.get("type") != "tool_use" or block_map.get("name") != "Skill":
                continue
            inputs = block_map.get("input")
            if isinstance(inputs, dict) and isinstance(cast(dict[str, object], inputs).get("skill"), str):
                names.append(cast(str, cast(dict[str, object], inputs)["skill"]))
    return names


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _identity(events: list[dict[str, object]], names: list[str], context: AdapterContext) -> Identity:
    empty: dict[str, object] = {}
    init = next(
        (event for event in events if event.get("type") == "system" and event.get("subtype") == "init"),
        empty,
    )
    model = _str(init.get("model"))
    for event in events:
        if event.get("type") != "assistant":
            continue
        message = _message(event)
        if message is not None and isinstance(message.get("model"), str):
            model = cast(str, message["model"])
    return Identity(
        model=model,
        session_id=_str(init.get("session_id")),
        cli_version=_str(init.get("claude_code_version")),
        skill_versions=_skill_versions(names, context.work_dir, context.agent.skill_sources),
    )


_SYNTHETIC_MODEL = "<synthetic>"


def _event_text(event: dict[str, object]) -> str:
    message = _message(event)
    content = message.get("content") if message is not None else None
    if not isinstance(content, list):
        return ""
    return "".join(
        cast(str, block_map["text"])
        for block in cast(list[object], content)
        if isinstance(block, dict)
        and (block_map := cast(dict[str, object], block)).get("type") == "text"
        and isinstance(block_map.get("text"), str)
    )


def _cli_authored(event: dict[str, object]) -> bool | None:
    """assistant イベントの出所。True は CLI が作った、False はモデルが書いた、None は見分けられない。"""
    message = _message(event)
    model = message.get("model") if message is not None else None
    error = event.get("error")
    if event.get("is_api_error_message") is True or (isinstance(error, str) and error) or model == _SYNTHETIC_MODEL:
        return True
    return False if isinstance(model, str) else None


def _cli_fields(event: dict[str, object], *names: str) -> list[str]:
    """CLI が書いた構造化フィールドの文字列（モデルの本文を含まない）。"""
    fields: list[str] = []
    for name in names:
        value = event.get(name)
        if isinstance(value, str):
            fields.append(value)
        elif type(value) is int:
            fields.append(str(value))
    return fields


def _diagnostic_texts(events: list[dict[str, object]], result: dict[str, object] | None) -> list[str]:
    """認証・承認の判定に渡す文字列。モデルの本文だと確かめられた文字列だけを外す。"""
    texts: list[str] = []
    assistants = [event for event in events if event.get("type") == "assistant"]
    if assistants and _cli_authored(assistants[-1]) is True:
        texts.extend(_cli_fields(assistants[-1], "error", "api_error_type", "api_error_status"))
        texts.append(_event_text(assistants[-1]))
    author = next((event for event in reversed(assistants) if _event_text(event).strip()), None)
    body = _event_text(author) if author is not None else ""
    from_model = author is not None and _cli_authored(author) is False
    if result is None:
        if not from_model:
            texts.append(body)
        return texts
    texts.extend(_cli_fields(result, "api_error_type", "api_error_status"))
    text = _str(result.get("result")) or ""
    if not (from_model and text.strip() == body.strip()):
        texts.append(text)
    return texts


def _classify(context: AdapterContext, events: list[dict[str, object]], stderr: str) -> tuple[ReceiptStatus, Payload]:
    sink = context.response_sink
    result = next((event for event in reversed(events) if event.get("type") == "result"), None)
    if result is None:
        sink.error = "response_missing"
        return _failure_status(stderr, *_diagnostic_texts(events, None)) or "response_failed", None
    text = _str(result.get("result"))
    sink.text = text
    completed = result.get("subtype") == "success" and not result.get("is_error")
    if text is None:
        sink.error = "response_missing"
    elif not completed:
        sink.error = "response_not_completed"
    else:
        status, payload = _payload(text, context.role.result_shape, sink)
        # A completed, well-shaped result is kept even when denials were observed.
        if status == "success":
            return status, payload
    if result.get("permission_denials"):
        return "awaiting_approval", None
    if completed:
        return "response_failed", None
    if _INTERRUPT.search(str(result.get("subtype", ""))):
        return "interrupted", None
    return _failure_status(*_diagnostic_texts(events, result), stderr) or "response_failed", None


def _denied_tools(events: list[dict[str, object]]) -> list[str]:
    """Tool names from the last result's permission_denials; tool_input is never recorded."""
    result = next((event for event in reversed(events) if event.get("type") == "result"), None)
    denials = result.get("permission_denials") if result is not None else None
    if not isinstance(denials, list):
        return []
    names: list[str] = []
    for denial in cast(list[object], denials):
        entry = cast(dict[str, object], denial) if isinstance(denial, dict) else {}
        name = entry.get("tool_name")
        names.append(name if isinstance(name, str) else "unknown")
    return names


_MODEL_USAGE_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")


def _token_usage(events: list[dict[str, object]]) -> TokenUsage:
    try:
        result = next(event for event in reversed(events) if event.get("type") == "result")
        usage = cast(dict[str, object], result["usage"])
        input_tokens = token_count(usage["input_tokens"])
        output_tokens = token_count(usage["output_tokens"])
        cache_read = token_count(usage["cache_read_input_tokens"])
        cache_write = token_count(usage["cache_creation_input_tokens"])
        if input_tokens is None or output_tokens is None or cache_read is None or cache_write is None:
            raise ValueError("incomplete token counts")
        if (models := result.get("modelUsage")) is not None:
            # usage covers only the main loop; modelUsage also counts subagents and compaction.
            whole = [0, 0, 0, 0]
            for model in cast(dict[str, dict[str, object]], models).values():
                for index, key in enumerate(_MODEL_USAGE_KEYS):
                    if (count := token_count(model[key])) is None:
                        raise ValueError("incomplete model usage")
                    whole[index] += count
            if whole != [input_tokens, output_tokens, cache_read, cache_write]:
                raise ValueError("usage omits calls outside the main loop")
        return TokenUsage(
            input_tokens=input_tokens + cache_read + cache_write,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
        )
    except Exception:
        return TokenUsage(unmeasured_reason="not_reported")


class ClaudeCode:
    capabilities = Capabilities()

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        agent = context.agent
        argv = [
            *agent.command,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--model",
            agent.model,
        ]
        if agent.effort is not None:
            argv.extend(("--effort", agent.effort))
        argv.extend(("--dangerously-skip-permissions", *agent.args))
        return LaunchSpec(
            argv=tuple(argv),
            stdin=request_prompt(context.request.prompt, context.request.result_shape).encode("utf-8"),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        events = list(_events(stdout_path))
        names = _used_skills(events)
        status, payload = _classify(context, events, _text(stderr_path))
        return AdapterOutcome(
            receipt=_receipt(context.request, status, payload),
            identity=_identity(events, names, context),
            denied_tools=_denied_tools(events),
            token_usage=_token_usage(events),
        )


ADAPTER = ClaudeCode()
