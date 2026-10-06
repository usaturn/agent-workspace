"""Cursor CLI (`agent -p`) adapter: stream-json events and failure classification."""

import hashlib
import json
from pathlib import Path

from tools.agent_runner.adapters import AdapterContext, runtime_supported
from tools.agent_runner.adapters.cursor import ADAPTER
from tools.agent_runner.models import Agent, Request, Role


def _context(
    base: Path,
    *,
    writes: bool = False,
    effort: str | None = None,
    args: tuple[str, ...] = (),
    skills: tuple[str, ...] = (),
    result_shape: str = "json",
    prompt: str = "PROMPT-UNIQUE-TEXT",
) -> AdapterContext:
    request = Request(
        run_id="run1",
        request_id="req1",
        agent_id="cursor",
        role="inspect",
        work_dir=base / "worktree",
        prompt=prompt,
        deadline_seconds=60.0,
        result_shape=result_shape,  # type: ignore[arg-type]
    )
    agent = Agent(
        runtime="cursor",
        command=["agent"],
        model="auto",
        effort=effort,
        args=list(args),
    )
    role = Role(skills=list(skills), writes=writes, deadline_seconds=60.0, result_shape=result_shape)  # type: ignore[arg-type]
    attempt = base / "attempt"
    attempt.mkdir(parents=True, exist_ok=True)
    return AdapterContext(request, agent, role, base / "worktree", attempt / "receipt.json")


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _stdout_events(tmp_path: Path, *events: dict[str, object]) -> Path:
    return _write(tmp_path / "stdout.log", "".join(json.dumps(e) + "\n" for e in events))


def test_prepare_reads_prompt_from_stdin_and_trusts_worktree(tmp_path: Path) -> None:
    spec = ADAPTER.prepare(_context(tmp_path))
    assert spec.argv[:2] == ("agent", "-p")
    assert spec.argv[spec.argv.index("--output-format") + 1] == "stream-json"
    assert "--trust" in spec.argv
    assert spec.argv[spec.argv.index("--mode") + 1] == "ask"
    assert spec.argv[spec.argv.index("--model") + 1] == "auto"
    assert all("PROMPT-UNIQUE-TEXT" not in argument for argument in spec.argv)
    assert "PROMPT-UNIQUE-TEXT" in spec.stdin.decode()


def test_prepare_write_role_forces_and_effort_uses_bracket(tmp_path: Path) -> None:
    spec = ADAPTER.prepare(_context(tmp_path, writes=True, effort="high", args=("--flag",)))
    assert "-f" in spec.argv
    assert "--mode" not in spec.argv
    assert spec.argv[spec.argv.index("--model") + 1] == "auto[effort=high]"
    assert "--flag" in spec.argv


def test_prepare_appends_json_shape_and_skill_instruction(tmp_path: Path) -> None:
    spec = ADAPTER.prepare(_context(tmp_path, skills=("pr-review",)))
    text = spec.stdin.decode()
    assert "JSON" in text
    assert "pr-review" in text


def test_collect_success_builds_receipt_and_identity(tmp_path: Path) -> None:
    session_id = "a6b41ff6-7ad3-4d07-a21d-1a4fa2ca3b47"
    stdout = _stdout_events(
        tmp_path,
        {
            "type": "system",
            "subtype": "init",
            "apiKeySource": "login",
            "session_id": session_id,
            "model": "Grok 4.7 256K Extra High",
            "permissionMode": "default",
        },
        {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "partial"}]}},
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": '{"findings": []}',
            "session_id": session_id,
            "duration_ms": 10,
        },
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.state is None
    assert outcome.receipt is not None
    assert outcome.receipt.status == "success"
    assert outcome.receipt.payload == {"findings": []}
    assert outcome.identity.session_id == session_id
    assert outcome.identity.model == "Grok 4.7 256K Extra High"
    assert outcome.identity.provider is None
    assert outcome.identity.cli_version is None


def test_collect_result_is_error_is_response_failed(tmp_path: Path) -> None:
    stdout = _stdout_events(
        tmp_path,
        {"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "failed hard"},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is None
    assert outcome.state == "response_failed"


def test_collect_trust_required_is_awaiting_approval(tmp_path: Path) -> None:
    stdout = _write(tmp_path / "stdout.log", "\nWorkspace Trust Required\n\n  Run 'agent' interactively to decide\n")
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is None
    assert outcome.state == "awaiting_approval"


def test_collect_authentication_is_awaiting_authentication(tmp_path: Path) -> None:
    stdout = _write(tmp_path / "stdout.log", "")
    stderr = _write(tmp_path / "stderr.log", "Error: not logged in. Run 'agent login' to authenticate.\n")
    outcome = ADAPTER.collect(_context(tmp_path), stdout, stderr)
    assert outcome.receipt is None
    assert outcome.state == "awaiting_authentication"


def test_collect_missing_result_event_is_response_failed(tmp_path: Path) -> None:
    stdout = _stdout_events(
        tmp_path,
        {"type": "system", "subtype": "init", "session_id": "s1", "model": "m"},
        {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "hi"}]}},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is None
    assert outcome.state == "response_failed"
    assert outcome.identity.session_id == "s1"
    assert outcome.identity.model == "m"


def test_collect_non_dict_json_shape_is_response_failed(tmp_path: Path) -> None:
    stdout = _stdout_events(tmp_path, {"type": "result", "subtype": "success", "is_error": False, "result": "nope"})
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is None
    assert outcome.state == "response_failed"


def test_collect_text_shape_returns_raw_text(tmp_path: Path) -> None:
    stdout = _stdout_events(
        tmp_path, {"type": "result", "subtype": "success", "is_error": False, "result": "free form"}
    )
    outcome = ADAPTER.collect(_context(tmp_path, result_shape="text"), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is not None
    assert outcome.receipt.payload == "free form"


def test_collect_skill_versions_from_tool_events(tmp_path: Path) -> None:
    skill_dir = tmp_path / "skills" / "pr-review"
    skill_dir.mkdir(parents=True)
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text("skill body", encoding="utf-8")
    stdout = _stdout_events(
        tmp_path,
        {"type": "system", "subtype": "init", "session_id": "s1"},
        {
            "type": "tool_call",
            "subtype": "started",
            "tool_call": {"readToolCall": {"args": {"path": str(skill_md)}}},
        },
        {"type": "result", "subtype": "success", "is_error": False, "result": '{"a": 1}'},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    expected = hashlib.sha256(b"skill body").hexdigest()
    assert outcome.identity.skill_versions == {"pr-review": expected}


def test_runtime_supported() -> None:
    assert runtime_supported("cursor") is True
