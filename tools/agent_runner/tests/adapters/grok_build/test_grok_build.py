"""Grok Build (`grok`) adapter: prompt-file launch and single-JSON collection."""

import json
from pathlib import Path

from tools.agent_runner.adapters import AdapterContext
from tools.agent_runner.adapters.grok_build import ADAPTER
from tools.agent_runner.models import Agent, Request, Role


def _context(
    base: Path,
    *,
    writes: bool = False,
    effort: str | None = None,
    args: tuple[str, ...] = (),
    skills: tuple[str, ...] = (),
    sources: tuple[str, ...] = (),
    result_shape: str = "json",
    prompt: str = "PROMPT-UNIQUE-TEXT",
) -> AdapterContext:
    request = Request(
        run_id="run1",
        request_id="req1",
        agent_id="grok-build",
        role="inspect",
        work_dir=base / "worktree",
        prompt=prompt,
        deadline_seconds=60.0,
        result_shape=result_shape,  # type: ignore[arg-type]
    )
    agent = Agent(
        runtime="grok-build",
        command=["grok"],
        model="grok-4.7",
        effort=effort,
        args=list(args),
        skill_sources=list(sources),
    )
    role = Role(skills=list(skills), writes=writes, deadline_seconds=60.0, result_shape=result_shape)  # type: ignore[arg-type]
    attempt = base / "attempt"
    attempt.mkdir(parents=True, exist_ok=True)
    return AdapterContext(request, agent, role, base / "worktree", attempt / "receipt.json")


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _result(tmp_path: Path, **fields: object) -> Path:
    body: dict[str, object] = {
        "text": '{"a": 1}',
        "stopReason": "end_turn",
        "sessionId": "6ff894db-518a-4db0-a3fe-f40377204bbd",
        "requestId": "9d4ca493",
        "modelUsage": {"grok-4.7-build": {"inputTokens": 1}},
    }
    body.update(fields)
    return _write(tmp_path / "stdout.log", json.dumps(body) + "\n")


def test_prepare_read_only_role_does_not_get_write_role_permission_mode(tmp_path: Path) -> None:
    def permission_mode(writes: bool, name: str) -> str:
        argv = ADAPTER.prepare(_context(tmp_path / name, writes=writes)).argv
        return argv[argv.index("--permission-mode") + 1]

    assert permission_mode(False, "read") != permission_mode(True, "write")


def test_collect_success_builds_receipt_and_identity(tmp_path: Path) -> None:
    stdout = _result(tmp_path)
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.state is None
    assert outcome.receipt is not None
    assert outcome.receipt.status == "success"
    assert outcome.receipt.payload == {"a": 1}
    assert outcome.identity.session_id == "6ff894db-518a-4db0-a3fe-f40377204bbd"
    assert outcome.identity.model == "grok-4.7-build"
    assert outcome.identity.effort is None
    assert outcome.identity.cli_version is None


def test_collect_stop_reason_other_than_end_turn_is_response_failed(tmp_path: Path) -> None:
    stdout = _result(tmp_path, stopReason="error")
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is None
    assert outcome.state == "response_failed"


def test_collect_nested_json_result_returns_outer_object(tmp_path: Path) -> None:
    stdout = _result(tmp_path, text='Result:\n{"findings": [{"id": "F1"}], "count": 1}\nDone.')
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is not None
    assert outcome.receipt.payload == {"findings": [{"id": "F1"}], "count": 1}


def test_collect_multiple_model_usage_keys_leaves_model_null(tmp_path: Path) -> None:
    stdout = _result(tmp_path, modelUsage={"grok-4.7-build": {}, "grok-4.6": {}})
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.identity.model is None
    assert outcome.identity.session_id == "6ff894db-518a-4db0-a3fe-f40377204bbd"
