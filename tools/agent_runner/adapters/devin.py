"""Devin CLI adapter: ``devin -p`` with ``--prompt-file`` and ``--export``.

``devin -p`` does not read stdin, so ``prepare`` writes the prompt into the
attempt directory and passes it by path. The run's stdout is the final answer;
``--export`` leaves an ATIF export that reports the observed model, CLI
version, and session id. With ``--process-model daemon``, Devin runs the agent in a
background daemon shared by ``devin`` commands. When no daemon exists, this run's Devin
starts one itself, and after the CLI exits the runner's cleanup stops that daemon as an
observed descendant of this run, killing other Devins sharing it. So ``prepare`` passes
``--process-model in-process``, which starts and uses no daemon (Issue #1062, #1071).
Only local parsing happens here; this module never starts a process.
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
from tools.agent_runner.adapters.skills import skill_md_paths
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
_PROMPT_FILE = "prompt.txt"
_EXPORT_FILE = "export.json"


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


def _skill_targets(export: dict[str, object]) -> list[str]:
    """Skill evidence inside tool calls: SKILL.md paths and skill invocations."""
    targets: list[str] = []
    steps = export.get("steps")
    if not isinstance(steps, list):
        return targets
    for step in cast(list[object], steps):
        if not isinstance(step, dict):
            continue
        calls = cast(dict[str, object], step).get("tool_calls")
        if not isinstance(calls, list):
            continue
        for call in cast(list[object], calls):
            if not isinstance(call, dict):
                continue
            call_map = cast(dict[str, object], call)
            for text in _strings(call_map):
                targets.extend(skill_md_paths(text))
            function = call_map.get("function")
            name = cast(dict[str, object], function).get("name") if isinstance(function, dict) else None
            if isinstance(name, str) and "skill" in name.lower():
                arguments = cast(dict[str, object], function).get("arguments")
                if isinstance(arguments, str):
                    try:
                        parsed: object = json.loads(arguments)
                    except ValueError:
                        parsed = arguments
                    targets.extend(_strings(parsed))
    return targets


def _export(path: Path) -> dict[str, object] | None:
    try:
        value: object = json.loads(path.read_bytes())
    except OSError, ValueError:
        return None
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _final_agent_message(export: dict[str, object]) -> str | None:
    steps = export.get("steps")
    if not isinstance(steps, list):
        return None
    for step in reversed(cast(list[object], steps)):
        if not isinstance(step, dict) or cast(dict[str, object], step).get("source") != "agent":
            continue
        message = cast(dict[str, object], step).get("message")
        return message if isinstance(message, str) and message.strip() else None
    return None


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _identity(export: dict[str, object], context: AdapterContext) -> Identity:
    agent = export.get("agent")
    agent_map = cast(dict[str, object], agent) if isinstance(agent, dict) else {}
    return Identity(
        model=_str(agent_map.get("model_name")),
        session_id=_str(export.get("session_id")),
        cli_version=_str(agent_map.get("version")),
        skill_versions=_skill_versions(_skill_targets(export), context.work_dir, context.agent.skill_sources),
    )


def _token_usage(export: dict[str, object] | None) -> TokenUsage:
    try:
        metrics = cast(dict[str, object], (export or {})["final_metrics"])
        input_tokens = token_count(metrics["total_prompt_tokens"])
        output_tokens = token_count(metrics["total_completion_tokens"])
        if input_tokens is None or output_tokens is None:
            raise ValueError("incomplete token counts")
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=token_count(metrics.get("total_cached_tokens")),
        )
    except Exception:
        return TokenUsage(unmeasured_reason="not_reported")


class Devin:
    capabilities = Capabilities()

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        agent = context.agent
        attempt = context.receipt_path.parent
        prompt_file = attempt / _PROMPT_FILE
        prompt_file.write_text(request_prompt(context.request.prompt, context.request.result_shape), encoding="utf-8")
        argv = (
            *agent.command,
            "-p",
            "--prompt-file",
            str(prompt_file),
            "--export",
            str(attempt / _EXPORT_FILE),
            "--model",
            agent.model,
            "--permission-mode",
            "dangerous",
            "--respect-workspace-trust",
            "false",
            "--process-model",
            "in-process",
            *agent.args,
        )
        return LaunchSpec(argv=argv, stdin=b"")

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        stdout = _text(stdout_path)
        sink = context.response_sink
        sink.text = stdout or None
        stderr = _text(stderr_path)
        hint = _failure_status(stderr)
        export = _export(context.receipt_path.parent / _EXPORT_FILE)
        if not stdout:
            sink.error = "response_missing"
            status, payload = hint or "response_failed", None
        elif export is None or _final_agent_message(export) is None:
            sink.error = "response_not_completed"
            status, payload = hint or "response_failed", None
        else:
            status, payload = _payload(stdout, context.role.result_shape, sink)
            if status != "success" and hint is not None:
                status, payload = hint, None
        return AdapterOutcome(
            receipt=_receipt(context.request, status, payload),
            identity=_identity(export, context) if export is not None else Identity(),
            token_usage=_token_usage(export),
        )


ADAPTER = Devin()
