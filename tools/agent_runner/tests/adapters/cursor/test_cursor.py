"""Cursor CLI (`agent -p`) adapter: stream-json events and failure classification."""

import hashlib
import json
from pathlib import Path

from tools.agent_runner.adapters import AdapterContext
from tools.agent_runner.adapters.cursor import ADAPTER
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
        agent_id="cursor",
        role="inspect",
        work_dir=base / "worktree",
        prompt=prompt,
        deadline_seconds=60.0,
        result_shape=result_shape,  # ty: ignore[invalid-argument-type]  # テスト用ヘルパーは str を受け取る
    )
    agent = Agent(
        runtime="cursor",
        command=["agent"],
        model="auto",
        effort=effort,
        args=list(args),
        skill_sources=list(sources),
    )
    role = Role(
        skills=list(skills),
        writes=writes,
        deadline_seconds=60.0,
        result_shape=result_shape,  # ty: ignore[invalid-argument-type]  # テスト用ヘルパーは str を受け取る
    )
    attempt = base / "attempt"
    attempt.mkdir(parents=True, exist_ok=True)
    return AdapterContext(request, agent, role, base / "worktree", attempt / "receipt.json")


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _stdout_events(tmp_path: Path, *events: dict[str, object]) -> Path:
    return _write(tmp_path / "stdout.log", "".join(json.dumps(e) + "\n" for e in events))


# #752: write roles keep the user's Cursor sandbox setting; only read-only roles get arguments that turn it off
def test_prepare_write_role_does_not_get_read_only_role_sandbox_arguments(tmp_path: Path) -> None:
    read = ADAPTER.prepare(_context(tmp_path / "read", writes=False, effort="high", args=("--flag",))).argv
    write = ADAPTER.prepare(_context(tmp_path / "write", writes=True, effort="high", args=("--flag",))).argv
    assert [a for a in read if a not in write]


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
        {"type": "result", "subtype": "success", "is_error": True, "result": '{"findings": []}'},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is None
    assert outcome.state == "response_failed"


def test_collect_failure_state_ignores_the_model_body_but_keeps_cli_errors(tmp_path: Path) -> None:
    context = _context(tmp_path)

    def state(body: str, stderr: str = "") -> str | None:
        stdout = _stdout_events(
            tmp_path,
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": body}]}},
            {"type": "result", "subtype": "success", "is_error": True, "result": body},
        )
        return ADAPTER.collect(context, stdout, _write(tmp_path / "stderr.log", stderr)).state

    ordinary = "ordinary review text"
    worded = (
        "Review: the sample handles HTTP 401 Unauthorized and approval required.\n"
        "日本語の説明: 認証と承認の実装を確認した。"
    )
    # 本文の語だけでは状態を変えない
    assert state(worded) == state(ordinary) == "response_failed"
    # CLI が stderr に出した未ログイン（2026.11.19 の実出力）は隠さない
    unauthenticated = (
        "Error: Authentication required. Please run 'agent login' first, or set CURSOR_API_KEY environment variable."
    )
    assert state(ordinary, unauthenticated) == "awaiting_authentication"


def test_collect_nested_json_result_returns_outer_object(tmp_path: Path) -> None:
    stdout = _stdout_events(
        tmp_path,
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": 'Result:\n{"findings": [{"id": "F1"}], "count": 1}\nDone.',
        },
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is not None
    assert outcome.receipt.payload == {"findings": [{"id": "F1"}], "count": 1}


def test_collect_skill_versions_from_successful_read_completion(tmp_path: Path) -> None:
    skill_dir = tmp_path / "skills" / "pr-review"
    skill_dir.mkdir(parents=True)
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text("skill body", encoding="utf-8")
    stdout = _stdout_events(
        tmp_path,
        {"type": "system", "subtype": "init", "session_id": "s1"},
        {
            "type": "tool_call",
            "subtype": "completed",
            "tool_call": {
                "readToolCall": {
                    "args": {"path": str(skill_md)},
                    "result": {
                        "success": {
                            "content": "skill body",
                            "isEmpty": False,
                            "exceededLimit": False,
                            "totalLines": 1,
                            "fileSize": 10,
                            "path": str(skill_md),
                            "readRange": {"startLine": 1, "endLine": 1},
                            "relatedCursorRulePaths": [],
                            "relatedCursorRules": [],
                        }
                    },
                }
            },
        },
        {"type": "result", "subtype": "success", "is_error": False, "result": '{"a": 1}'},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    expected = hashlib.sha256(b"skill body").hexdigest()
    assert outcome.identity.skill_versions == {"pr-review": expected}


def test_collect_reading_skill_backup_does_not_record_unread_skill(tmp_path: Path) -> None:
    skill = tmp_path / "skills" / "alpha" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_bytes(b"unread current skill")
    backup = skill.with_suffix(".md.bak")
    backup.write_bytes(b"read backup")
    stdout = _stdout_events(
        tmp_path,
        {
            "type": "tool_call",
            "subtype": "completed",
            "tool_call": {
                "readToolCall": {
                    "args": {"path": str(backup)},
                    "result": {
                        "success": {
                            "content": "read backup",
                            "isEmpty": False,
                            "exceededLimit": False,
                            "totalLines": 1,
                            "fileSize": 11,
                            "path": str(backup),
                            "readRange": {"startLine": 1, "endLine": 1},
                            "relatedCursorRulePaths": [],
                            "relatedCursorRules": [],
                        }
                    },
                }
            },
        },
        {"type": "result", "subtype": "success", "is_error": False, "result": '{"ok": true}'},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is not None
    assert outcome.identity.skill_versions == {}
