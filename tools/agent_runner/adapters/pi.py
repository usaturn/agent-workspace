"""Pi adapter: ``pi --print --mode json`` over a launcher such as piccd/pigs.

The prompt goes over stdin; stdout is NDJSON events. ``session`` reports the
session id, ``agent_end`` carries the final assistant message (model,
provider, thinkingLevel, stopReason, text parts), and ``agent_settled`` marks
clean completion. A zero exit code without a complete event stream is still a
failure. Only local parsing happens here; this module never starts a process.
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
_SKILL_FILE = "SKILL.md"
_SKILL_ROOTS = (".claude/skills", ".agents/skills", ".devin/skills")
_SKILL_PATH = re.compile(r"[^\s\"'`]*SKILL\.md")
_STOP_OK = {"stop", "endturn", "end_turn", "completed", "complete", "finished", "normal"}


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


def _cli_lines(text: str) -> str:
    """stdout の行のうち、JSON のイベントでない行（CLI・launcher 自身の出力）。"""
    return "\n".join(stripped for raw in lines(text) if (stripped := raw.strip()) and not stripped.startswith("{"))


def _event_assistant(event: dict[str, object]) -> dict[str, object] | None:
    """イベントの ``message``、または ``messages`` の最後の assistant message。"""
    message = event.get("message")
    if isinstance(message, dict) and cast(dict[str, object], message).get("role") == "assistant":
        return cast(dict[str, object], message)
    return _last_assistant(event.get("messages"))


def _terminal_error(events: list[dict[str, object]]) -> str:
    """イベント列を順に読み、最後に残った失敗の文字列を返す（無ければ空文字列）。

    正常系の assistant・再試行の通知は、それまでの失敗を回復したものとして捨てる。
    モデルの本文・ツールの出力・利用者の入力はここに入らない。
    """
    terminal = ""
    for event in events:
        kind, subtype = event.get("type"), event.get("subtype")
        if (message := _event_assistant(event)) is not None:
            reason = str(message.get("stopReason") or message.get("rawStopReason") or "").lower()
            error = message.get("errorMessage")
            terminal = "" if reason in _STOP_OK else error if isinstance(error, str) else ""
        elif kind == "error":
            error = event.get("error")
            candidate = (
                cast(dict[str, object], error).get("message") if isinstance(error, dict) else event.get("message")
            )
            terminal = candidate if isinstance(candidate, str) else ""
        elif (
            isinstance(kind, str)
            and "retry" in kind.lower()
            or isinstance(subtype, str)
            and "retry" in subtype.lower()
        ):
            terminal = ""
            if event.get("success") is False:
                error = event.get("finalError")
                terminal = error if isinstance(error, str) else ""
    return terminal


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


def _strings(node: object) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in cast(dict[str, object], node).values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in cast(list[object], node):
            yield from _strings(value)


def _skill_md(target: str, work_dir: Path, sources: Iterable[str]) -> Path | None:
    text = target.strip().strip("'\"")
    if not text:
        return None
    candidates: list[Path] = []
    direct = Path(text)
    if direct.is_absolute():
        candidates.extend((direct, direct / _SKILL_FILE))
    else:
        if direct.name == _SKILL_FILE:
            candidates.append(work_dir / direct)
        for source in sources:
            base = Path(source)
            candidates.extend((base / direct, base / direct / _SKILL_FILE, base / direct.name / _SKILL_FILE))
        candidates.extend(work_dir / root / text / _SKILL_FILE for root in _SKILL_ROOTS)
        candidates.append(work_dir / direct)
        if direct.name != _SKILL_FILE:
            candidates.append(work_dir / direct / _SKILL_FILE)
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _skill_versions(targets: Iterable[str], work_dir: Path, sources: Iterable[str]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for target in dict.fromkeys(targets):
        path = _skill_md(target, work_dir, sources)
        if path is None:
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
        versions.setdefault(path.parent.name, f"sha256:{digest}")
    return versions


def _last_assistant(messages: object) -> dict[str, object] | None:
    if not isinstance(messages, list):
        return None
    for message in reversed(cast(list[object], messages)):
        if isinstance(message, dict) and cast(dict[str, object], message).get("role") == "assistant":
            return cast(dict[str, object], message)
    return None


def _final_text(message: dict[str, object]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(
        cast(str, part_map["text"])
        for part in cast(list[object], content)
        if isinstance(part, dict)
        and (part_map := cast(dict[str, object], part)).get("type") == "text"
        and isinstance(part_map.get("text"), str)
    )


def _skill_targets(events: list[dict[str, object]], sources: Iterable[str]) -> list[str]:
    """``--skill`` sources plus SKILL.md paths observed inside tool calls."""
    targets = list(sources)
    for event in events:
        for text in _strings(event):
            targets.extend(_SKILL_PATH.findall(text))
    return targets


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _classify(
    context: AdapterContext, events: list[dict[str, object]], *diagnostics: str
) -> tuple[ReceiptStatus, Payload, dict[str, object] | None]:
    types = {event.get("type") for event in events}
    end = next((event for event in reversed(events) if event.get("type") == "agent_end"), None)
    message = _last_assistant(end.get("messages")) if end is not None else None
    sink = context.response_sink
    text = _final_text(message) if message is not None else None
    sink.text = text
    hint = _failure_status(*diagnostics)
    if message is None or text is None:
        sink.error = "response_missing"
        return hint or "response_failed", None, None
    if "agent_settled" not in types:
        sink.error = "response_not_completed"
        return hint or "response_failed", None, None
    reason = str(message.get("stopReason") or message.get("rawStopReason") or "").lower()
    if reason in _STOP_OK:
        status, payload = _payload(text, context.role.result_shape, sink)
        if status != "success" and hint is not None:
            return hint, None, message
        return status, payload, message
    sink.error = "response_not_completed"
    if "interrupt" in reason or "abort" in reason or "cancel" in reason:
        return "interrupted", None, message
    return hint or "response_failed", None, message


def _identity(events: list[dict[str, object]], message: dict[str, object] | None, context: AdapterContext) -> Identity:
    empty: dict[str, object] = {}
    session = next((event for event in events if event.get("type") == "session"), empty)
    message = message or empty
    return Identity(
        model=_str(message.get("model")),
        provider=_str(message.get("provider")),
        effort=_str(message.get("thinkingLevel")),
        session_id=_str(session.get("id")),
        skill_versions=_skill_versions(
            _skill_targets(events, context.agent.skill_sources),
            context.work_dir,
            context.agent.skill_sources,
        ),
    )


# From the Pi 1.7.0 docs/json.md event tables. Compaction, automatic retry,
# summarization retry and undocumented events can hide model calls and are excluded.
# entry_appended can carry a usage entry, so its entry is checked separately.
_USAGE_NEUTRAL_EVENTS: frozenset[str] = frozenset(
    {
        "session",
        "agent_start",
        "agent_end",
        "agent_settled",
        "turn_start",
        "turn_end",
        "message_start",
        "message_update",
        "message_end",
        "tool_execution_start",
        "tool_execution_update",
        "tool_execution_end",
        "queue_update",
        "entry_appended",
        "session_info_changed",
        "thinking_level_changed",
    }
)

# Pi 1.7.0 docs/session-format.md: usage records non-assistant calls such as cache warming;
# compaction and branch_summary can carry usage from generating a summary.
_USAGE_ENTRY_TYPES: frozenset[str] = frozenset({"usage", "compaction", "branch_summary"})

# Terminal stop reasons from Pi 1.7.0 docs/message-types.md. error, aborted and deferred
# responses can carry partial or zero usage, and pending never ends a message.
_COMPLETE_STOP_REASONS: frozenset[str] = frozenset({"stop", "length", "toolUse"})


def _token_usage(events: list[dict[str, object]]) -> TokenUsage:
    unmeasured = TokenUsage(unmeasured_reason="not_reported")
    try:
        if not events or events[-1].get("type") != "agent_settled" or events[-1].get("aborted") is not False:
            return unmeasured
        totals = dict.fromkeys(("input", "output", "cacheRead", "cacheWrite"), 0)
        measured = False
        for event in events:
            event_type = _str(event.get("type"))
            if event_type is None or event_type not in _USAGE_NEUTRAL_EVENTS:
                return unmeasured
            if event_type == "entry_appended":
                entry = event.get("entry")
                if isinstance(entry, dict):
                    entry_map = cast(dict[str, object], entry)
                    if _str(entry_map.get("type")) in _USAGE_ENTRY_TYPES or "usage" in entry_map:
                        return unmeasured
                continue
            if event_type != "message_end":
                continue
            message = event.get("message")
            if not isinstance(message, dict):
                continue
            message_map = cast(dict[str, object], message)
            if message_map.get("role") != "assistant":
                if "usage" in message_map:
                    return unmeasured
                continue
            if message_map.get("stopReason") not in _COMPLETE_STOP_REASONS:
                return unmeasured
            usage = cast(dict[str, object], message_map["usage"])
            counts: dict[str, int] = {}
            for key in totals:
                count = token_count(usage[key])
                if count is None:
                    return unmeasured
                counts[key] = count
            # Pi 1.7.0 docs/json.md: usage stays at zero when the provider does not report it.
            if not any(counts.values()):
                return unmeasured
            for key in totals:
                totals[key] += counts[key]
            measured = True
        if not measured:
            return unmeasured
        return TokenUsage(
            input_tokens=totals["input"] + totals["cacheRead"] + totals["cacheWrite"],
            output_tokens=totals["output"],
            cache_read_tokens=totals["cacheRead"],
            cache_write_tokens=totals["cacheWrite"],
        )
    except Exception:
        return unmeasured


class Pi:
    capabilities = Capabilities()

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        agent = context.agent
        argv = [*agent.command, "--print", "--mode", "json", "--no-session", "--no-approve"]
        if agent.provider is not None:
            argv.extend(("--provider", agent.provider))
        argv.extend(("--model", agent.model))
        if agent.effort is not None:
            argv.extend(("--thinking", agent.effort))
        for source in agent.skill_sources:
            argv.extend(("--skill", source))
        argv.extend(agent.args)
        return LaunchSpec(
            argv=tuple(argv),
            stdin=request_prompt(context.request.prompt, context.request.result_shape).encode("utf-8"),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        stdout_text = _text(stdout_path)
        events = list(_events(stdout_path))
        status, payload, message = _classify(
            context, events, _text(stderr_path), _cli_lines(stdout_text), _terminal_error(events)
        )
        return AdapterOutcome(
            receipt=_receipt(context.request, status, payload),
            identity=_identity(events, message, context),
            token_usage=_token_usage(events),
        )


ADAPTER = Pi()
