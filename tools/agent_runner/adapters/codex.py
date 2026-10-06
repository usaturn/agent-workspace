"""Codex (`codex exec`) adapter: JSONL events plus session rollout identity."""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import cast

from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.models import Identity, Receipt, State

_AUTHENTICATION = re.compile(
    r"(?i)(not logged in|login required|please log in|please run ['\"`]?\S* login|"
    r"unauthorized|invalid api key|authentication (?:required|failed)|token expired)"
)
_SKILL_FILE = re.compile(r"(/[^\s\"'\\]+/skills/[^\s\"'\\]+/SKILL\.md)")


def _prompt(context: AdapterContext) -> str:
    parts = [context.request.prompt]
    if context.request.result_shape == "json":
        parts.append("Answer with a single JSON object as your final message.")
    if context.role.skills:
        names = ", ".join(f"${name}" for name in context.role.skills)
        parts.append(f"Use the following skills: {names}.")
    return "\n\n".join(parts)


def _event(line: str) -> dict[str, object] | None:
    try:
        value: object = json.loads(line)
    except json.JSONDecodeError:
        return None
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _json_object(text: str) -> dict[str, object] | None:
    stripped = text.strip()
    try:
        whole: object = json.loads(stripped)
    except json.JSONDecodeError:
        pass
    else:
        if isinstance(whole, dict) and whole:
            return cast(dict[str, object], whole)
    decoder = json.JSONDecoder()
    found: dict[str, object] | None = None
    for index, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and value:
            found = cast(dict[str, object], value)
    return found


def _skill_versions(*texts: str) -> dict[str, str]:
    versions: dict[str, str] = {}
    for text in texts:
        for match in _SKILL_FILE.finditer(text):
            path = Path(match.group(1))
            if not path.is_file():
                continue
            try:
                versions.setdefault(path.parent.name, hashlib.sha256(path.read_bytes()).hexdigest())
            except OSError:
                continue
    return versions


def _rollout(session_id: str | None) -> str:
    if not session_id:
        return ""
    homes: list[Path] = []
    if codex_home := os.environ.get("CODEX_HOME"):
        homes.append(Path(codex_home))
    if home := os.environ.get("HOME"):
        homes.append(Path(home) / ".codex")
    for root in homes:
        hits = sorted(root.glob(f"sessions/**/rollout-*{session_id}.jsonl"))
        if hits:
            return _read(hits[-1])
    return ""


def _rollout_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        record = _event(line)
        if record is None:
            continue
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        record_payload = cast(dict[str, object], payload)
        for key in ("cli_version", "model_provider", "model", "effort"):
            if key not in fields:
                value = record_payload.get(key)
                if isinstance(value, str) and value:
                    fields[key] = value
    return fields


class _CodexAdapter:
    capabilities = Capabilities()

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        agent = context.agent
        sandbox = "workspace-write" if context.role.writes else "read-only"
        argv = [*agent.command, "--json", "-s", sandbox, "-m", agent.model]
        if agent.effort is not None:
            argv += ["-c", f"model_reasoning_effort={agent.effort}"]
        argv += [*agent.args, "-"]
        return LaunchSpec(tuple(argv), _prompt(context).encode("utf-8"))

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        stdout = _read(stdout_path)
        stderr = _read(stderr_path)
        events = [e for e in (_event(line) for line in stdout.splitlines()) if e is not None]

        session_id: str | None = None
        for event in events:
            if event.get("type") == "thread.started":
                thread_id = event.get("thread_id")
                if isinstance(thread_id, str):
                    session_id = thread_id
                    break
        rollout_text = _rollout(session_id)
        fields = _rollout_fields(rollout_text)
        identity = Identity(
            model=fields.get("model"),
            provider=fields.get("model_provider"),
            effort=fields.get("effort"),
            session_id=session_id,
            cli_version=fields.get("cli_version"),
            skill_versions=_skill_versions(rollout_text, stdout),
        )

        def failed(state: State) -> AdapterOutcome:
            return AdapterOutcome(identity=identity, state=state)

        if _AUTHENTICATION.search(stdout) or _AUTHENTICATION.search(stderr):
            return failed("awaiting_authentication")
        if any(e.get("type") in {"error", "turn.failed"} for e in events):
            return failed("response_failed")
        text: str | None = None
        for event in reversed(events):
            if event.get("type") != "item.completed":
                continue
            item = event.get("item")
            if not isinstance(item, dict):
                continue
            entry = cast(dict[str, object], item)
            if entry.get("type") != "agent_message":
                continue
            candidate = entry.get("text")
            if isinstance(candidate, str):
                text = candidate
                break
        if text is None:
            return failed("response_failed")
        if context.request.result_shape == "json":
            payload = _json_object(text)
            if payload is None:
                return failed("response_failed")
        else:
            if not text.strip():
                return failed("response_failed")
            payload = text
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


ADAPTER = _CodexAdapter()
