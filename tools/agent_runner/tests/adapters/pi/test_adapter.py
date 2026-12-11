"""pi adapter: launcher argv shape and NDJSON event collection."""

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, cast

from tools.agent_runner.adapters import AdapterContext
from tools.agent_runner.adapters.pi import ADAPTER

if TYPE_CHECKING:
    from tools.agent_runner.adapters import AdapterOutcome
    from tools.agent_runner.models import ReceiptStatus


def _session(session_id: str = "sess-1") -> dict[str, object]:
    return {"type": "session", "version": 3, "id": session_id, "timestamp": "t", "cwd": "/w"}


def _assistant(
    text: str = '{"ok": true}',
    *,
    model: str = "gpt-6.1-sol",
    provider: str = "openai-codex",
    thinking: str = "xhigh",
    stop_reason: str = "stop",
) -> dict[str, object]:
    return {
        "role": "assistant",
        "model": model,
        "provider": provider,
        "thinkingLevel": thinking,
        "stopReason": stop_reason,
        "content": [{"type": "thinking", "text": ""}, {"type": "text", "text": text}],
    }


def _agent_end(messages: list[dict[str, object]] | None = None) -> dict[str, object]:
    return {
        "type": "agent_end",
        "messages": messages
        or [
            {"role": "system", "content": [{"type": "text", "text": "sys"}]},
            {"role": "user", "content": [{"type": "text", "text": "THE PROMPT"}]},
            _assistant(),
        ],
    }


def _write_stdout(context: AdapterContext, lines: Iterable[str | dict[str, object]]) -> Path:
    path = context.receipt_path.parent / "stdout.log"
    path.write_text(
        "".join(line if isinstance(line, str) else json.dumps(line) + "\n" for line in lines),
        encoding="utf-8",
    )
    return path


def _write_stderr(context: AdapterContext, text: str) -> Path:
    path = context.receipt_path.parent / "stderr.log"
    path.write_text(text, encoding="utf-8")
    return path


def _collect(context: AdapterContext, lines: Iterable[str | dict[str, object]], stderr: str = "") -> AdapterOutcome:
    return ADAPTER.collect(context, _write_stdout(context, lines), _write_stderr(context, stderr))


def test_collect_success_extracts_identity_and_payload(context: AdapterContext) -> None:
    outcome = _collect(context, [_session(), {"type": "agent_start"}, _agent_end(), {"type": "agent_settled"}])
    receipt = outcome.receipt
    assert receipt is not None and receipt.status == "success"
    assert receipt.payload == {"ok": True}
    assert outcome.identity.model == "gpt-6.1-sol"
    assert outcome.identity.provider == "openai-codex"
    assert outcome.identity.effort == "xhigh"
    assert outcome.identity.session_id == "sess-1"
    assert outcome.identity.cli_version is None


def test_missing_agent_settled_is_response_failed(context: AdapterContext) -> None:
    outcome = _collect(context, [_session(), _agent_end()])
    assert outcome.receipt is not None and outcome.receipt.status == "response_failed"


def test_unknown_stop_reason_is_response_failed(context: AdapterContext) -> None:
    outcome = _collect(
        context,
        [_session(), _agent_end([_assistant(stop_reason="length")]), {"type": "agent_settled"}],
    )
    assert outcome.receipt is not None and outcome.receipt.status == "response_failed"


def test_failure_state_comes_from_the_terminal_error_not_the_body(context: AdapterContext) -> None:
    def run(tool_text: str, error: str) -> ReceiptStatus:
        tool: dict[str, object] = {
            "type": "tool_execution_end",
            "toolName": "read",
            "result": {"content": [{"type": "text", "text": tool_text}], "isError": False},
        }
        failed = _assistant("", stop_reason="error") | {"errorMessage": error, "content": cast(list[object], [])}
        outcome = _collect(context, [_session(), tool, _agent_end([failed]), {"type": "agent_settled"}])
        assert outcome.receipt is not None
        return outcome.receipt.status

    ordinary = run("ordinary source file", "429 Too Many Requests")
    # 本文の語だけでは状態を変えない（改行・日本語を含む）
    assert (
        run(
            "authentication implementation\n権限の説明: permission denied is a documented example",
            "429 Too Many Requests",
        )
        == ordinary
        == "response_failed"
    )
    # 終端の真正な認証要求は隠さない
    assert run("ordinary source file", "401 Unauthorized") == "awaiting_authentication"


def test_skill_source_and_observed_skill_md_are_hashed(context: AdapterContext, tmp_path: Path) -> None:
    loaded = tmp_path / "skills" / "loaded" / "SKILL.md"
    loaded.parent.mkdir(parents=True)
    loaded.write_text("loaded\n", encoding="utf-8")
    context.agent.skill_sources = [str(loaded.parent)]
    seen = context.work_dir / ".claude" / "skills" / "read-one" / "SKILL.md"
    seen.parent.mkdir(parents=True)
    seen.write_text("read\n", encoding="utf-8")
    tool_call: dict[str, object] = {
        "type": "message_update",
        "message": {
            "role": "assistant",
            "content": [{"type": "toolCall", "name": "read", "arguments": {"path": str(seen)}}],
        },
    }
    outcome = _collect(context, [_session(), tool_call, _agent_end(), {"type": "agent_settled"}])
    expected = {
        "loaded": "sha256:" + hashlib.sha256(loaded.read_bytes()).hexdigest(),
        "read-one": "sha256:" + hashlib.sha256(seen.read_bytes()).hexdigest(),
    }
    assert outcome.identity.skill_versions == expected
