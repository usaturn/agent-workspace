"""DSH launch isolation and strict headless event handling; no live API calls."""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import environ
from tools.agent_runner.adapters import (
    AdapterContext,
    AdapterOutcome,
    LaunchSpec,
    load_adapter,
)
from tools.agent_runner.models import (
    Agent,
    Payload,
    ReceiptStatus,
    Request,
    ResultShape,
    Role,
)
from tools.test_support.dsh import write_session


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AdapterContext:
    monkeypatch.setattr(
        environ,
        "_literal",
        {
            "COMMANDCODE_API_KEY": "credential-not-for-files",
            "PI_PROVIDER": "parent-provider",
            "PI_MODEL": "parent-model",
            "DSH_HOME": str(tmp_path / "shared-dsh"),
        },
    )
    work = tmp_path / "worktree"
    work.mkdir()
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    return AdapterContext(
        Request(
            run_id="run",
            request_id="request",
            agent_id="dsh-a",
            role="inspect",
            work_dir=work,
            prompt="一行目\n二行目 ☃\n",
            deadline_seconds=60.0,
            result_shape="json",
        ),
        Agent.model_validate(
            {
                "runtime": "dsh",
                "command": ["dsh"],
                "provider": "commandcode",
                "model": "a-model",
                "effort": "high",
                "env": ["COMMANDCODE_API_KEY"],
            }
        ),
        Role(writes=False, deadline_seconds=60.0, result_shape="json"),
        work,
        attempt / "receipt.json",
    )


def _patch(spec: LaunchSpec) -> dict[str, Any]:
    return {row["id"]: row for row in json.loads(Path(spec.argv[spec.argv.index("--patch") + 1]).read_text())}


def test_prepare_isolates_state_and_passes_config_not_credentials(context: AdapterContext) -> None:
    key = "COMMANDCODE_API_KEY"
    spec = load_adapter("dsh").prepare(context)
    assert all("credential-not-for-files" not in arg for arg in spec.argv)
    root = context.receipt_path.parent / "dsh"
    assert Path(spec.env["DSH_HOME"]).is_relative_to(root)
    assert Path(spec.env["HOME"]).is_relative_to(root)
    # Spills of large command output must land in the managed, retained tree,
    # never in the disposable HOME or an ambient temporary directory.
    tmpdir = Path(spec.env["TMPDIR"])
    assert tmpdir.is_relative_to(root) and not tmpdir.is_relative_to(spec.env["HOME"])
    assert tmpdir.stat().st_mode & 0o077 == 0
    patch = _patch(spec)
    assert "credential-not-for-files" not in json.dumps(patch)
    route = patch["llm-pi-ai"]["config"]["providers"]["commandcode"]
    assert route["apiKeyEnv"] != key  # no project .env / shared credential fallback
    assert spec.env[route["apiKeyEnv"]] == "credential-not-for-files"


def test_unallowlisted_key_is_not_inherited(context: AdapterContext) -> None:
    context.agent.env = []
    spec = load_adapter("dsh").prepare(context)
    route = _patch(spec)["llm-pi-ai"]["config"]["providers"]["commandcode"]
    assert spec.env[route["apiKeyEnv"]] == ""


def _stream(text: str = '{"ok":true}', reason: dict[str, object] | None = None) -> list[dict[str, Any]]:
    return [
        {"type": "session", "sessionId": "observed-session", "cwd": "/work"},
        {"type": "status", "phase": "turn_start", "turn": 1},
        {
            "type": "status",
            "phase": "turn_end",
            "turn": 1,
            "reason": reason or {"kind": "completed"},
        },
        {"type": "final", "text": text},
    ]


def _collect(context: AdapterContext, events: Iterable[object], stderr: str = "") -> AdapterOutcome:
    stdout_path = context.receipt_path.parent / "stdout.log"
    stdout_path.write_text("".join(event if isinstance(event, str) else json.dumps(event) + "\n" for event in events))
    stderr_path = context.receipt_path.parent / "stderr.log"
    stderr_path.write_text(stderr)
    return load_adapter("dsh").collect(context, stdout_path, stderr_path)


def test_collector_binds_stdout_session_to_observed_model(context: AdapterContext) -> None:
    write_session(
        context.receipt_path.parent / "dsh" / "state",
        context.work_dir,
        session_id="observed-session",
        provider="live-provider",
        model="live-model",
    )
    outcome = _collect(context, _stream())
    assert outcome.receipt is not None and outcome.receipt.status == "success"
    assert (outcome.identity.provider, outcome.identity.model, outcome.identity.effort) == (
        "live-provider",
        "live-model",
        "high",
    )


def _status(context: AdapterContext, events: Iterable[object]) -> ReceiptStatus:
    outcome = _collect(context, events)
    assert outcome.receipt is not None
    return outcome.receipt.status


@pytest.mark.parametrize(
    "shape,text,expected",
    [
        ("json", '{"ok":true}', {"ok": True}),
        ("json", '```json\n{"first":1}\n```\n```json\n{"second":2}\n```', {"first": 1}),
    ],
)
def test_success_payload_and_observed_identity_only(
    context: AdapterContext, shape: ResultShape, text: str, expected: Payload
) -> None:
    context.role.result_shape = shape
    outcome = _collect(context, _stream(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "success"
    assert outcome.receipt.payload == expected
    assert outcome.identity.session_id == "observed-session"
    assert outcome.identity.model is outcome.identity.provider is outcome.identity.effort is None
    assert outcome.identity.cli_version is None
    assert outcome.identity.skill_versions == {}


@pytest.mark.parametrize(
    "events",
    [
        [_stream()[0], "broken {\n", *_stream()[1:]],
        _stream(reason={"kind": "unknown"}),
    ],
)
def test_missing_malformed_or_inconsistent_stream_is_not_success(
    context: AdapterContext, events: list[object]
) -> None:
    assert _status(context, events) == "response_failed"


def test_error_reason_overrides_even_nonempty_final(context: AdapterContext) -> None:
    outcome = _collect(
        context,
        _stream(reason={"kind": "error", "error": {"code": "NETWORK_ERROR", "message": "diagnostic"}}),
    )
    assert outcome.receipt is not None
    assert outcome.receipt.status == "response_failed"
    assert outcome.receipt.payload is None


def test_approval_error_in_tool_result_is_not_success(context: AdapterContext) -> None:
    events = _stream()
    events.insert(
        2,
        {
            "type": "tool_result",
            "callId": "call",
            "status": "error",
            "result": 'the user rejected tool "bash"',
        },
    )
    assert _status(context, events) == "awaiting_approval"


def test_error_events_cannot_be_hidden_by_completed_final(context: AdapterContext) -> None:
    events = _stream()
    events.insert(2, {"type": "error", "message": "failed"})
    assert _status(context, events) == "response_failed"


def test_invalid_intermediate_event_is_not_ignored(context: AdapterContext) -> None:
    events = _stream()
    events.insert(2, {"type": "tool_result", "callId": "call", "status": "unknown", "result": "x"})
    assert _status(context, events) == "response_failed"
