"""Codex adapter: argv/stdin construction and JSONL/rollout collection."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.agent_runner.adapters import AdapterContext
from tools.agent_runner.adapters.codex import ADAPTER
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
        agent_id="codex",
        role="inspect",
        work_dir=base / "worktree",
        prompt=prompt,
        deadline_seconds=60.0,
        result_shape=result_shape,  # ty: ignore[invalid-argument-type]  # テスト用ヘルパーは str を受け取る
    )
    agent = Agent(
        runtime="codex",
        command=["codex", "exec"],
        model="gpt-6.1-sol",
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


def _rollout(home: Path, thread_id: str, records: list[dict[str, object]]) -> None:
    session_dir = home / "sessions" / "2026" / "10" / "06"
    session_dir.mkdir(parents=True)
    body = "".join(json.dumps(r) + "\n" for r in records)
    (session_dir / f"rollout-2026-10-06T00-00-00-{thread_id}.jsonl").write_text(body, encoding="utf-8")


def test_prepare_read_only_role_cannot_write_under_codex_sandbox(tmp_path: Path) -> None:
    codex = shutil.which("codex")
    if codex is None:
        pytest.skip("codex is not installed")

    def probe_written(writes: bool, name: str) -> bool:
        argv = ADAPTER.prepare(_context(tmp_path / name, writes=writes)).argv
        mode = argv[argv.index("-s") + 1]
        probe_dir = tmp_path / f"{name}-probe"
        probe_dir.mkdir()
        subprocess.run(
            [codex, "sandbox", "-c", f'sandbox_mode="{mode}"', "--", "touch", "probe"],
            cwd=probe_dir,
            capture_output=True,
            timeout=60,
        )
        return (probe_dir / "probe").exists()

    assert probe_written(True, "write")  # control: the sandbox runs and the write role can write
    assert not probe_written(False, "read")


def test_collect_success_builds_receipt_and_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    thread_id = "01a11250-9702-73b2-aebb-2f8f7434d5d6"
    stdout = _stdout_events(
        tmp_path,
        {"type": "thread.started", "thread_id": thread_id},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"id": "item_0", "type": "reasoning", "text": "thinking"}},
        {"type": "item.completed", "item": {"id": "item_1", "type": "agent_message", "text": '{"answer": 1}'}},
        {"type": "turn.completed", "usage": {"input_tokens": 1}},
    )
    stderr = _write(tmp_path / "stderr.log", "")
    home = tmp_path / "codex-home"
    _rollout(
        home,
        thread_id,
        [
            {
                "type": "session_meta",
                "payload": {"session_id": thread_id, "cli_version": "0.160.1", "model_provider": "openai"},
            },
            {"type": "turn_context", "payload": {"model": "gpt-6.1-sol", "effort": "xhigh"}},
        ],
    )
    monkeypatch.setenv("CODEX_HOME", str(home))
    context = _context(tmp_path)
    outcome = ADAPTER.collect(context, stdout, stderr)
    assert outcome.state is None
    assert outcome.receipt is not None
    assert outcome.receipt.status == "success"
    assert outcome.receipt.payload == {"answer": 1}
    assert (outcome.receipt.run_id, outcome.receipt.request_id, outcome.receipt.agent_id, outcome.receipt.role) == (
        "run1",
        "req1",
        "codex",
        "inspect",
    )
    assert outcome.identity.session_id == thread_id
    assert outcome.identity.model == "gpt-6.1-sol"
    assert outcome.identity.effort == "xhigh"
    assert outcome.identity.provider == "openai"
    assert outcome.identity.cli_version == "0.160.1"


def test_collect_turn_failed_is_response_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "missing"))
    stdout = _stdout_events(
        tmp_path,
        {"type": "thread.started", "thread_id": "t1"},
        {"type": "turn.failed", "error": {"message": "boom"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": '{"answer": 1}'}},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is None
    assert outcome.state == "response_failed"


def test_collect_nested_json_object_returns_outer_object(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "missing"))
    text = 'Here is the result:\n```json\n{"findings": [{"id": "F1"}], "count": 1}\n```\nDone.'
    stdout = _stdout_events(
        tmp_path,
        {"type": "item.completed", "item": {"type": "agent_message", "text": text}},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is not None
    assert outcome.receipt.payload == {"findings": [{"id": "F1"}], "count": 1}


def test_collect_identity_fields_stay_null_without_rollout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "missing"))
    monkeypatch.delenv("HOME", raising=False)
    stdout = _stdout_events(
        tmp_path,
        {"type": "thread.started", "thread_id": "t-absent"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": '{"a": 1}'}},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.identity.session_id == "t-absent"
    assert outcome.identity.model is None
    assert outcome.identity.effort is None
    assert outcome.identity.cli_version is None


def test_collect_skill_versions_hash_successfully_read_skill_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill = tmp_path / "skills" / "pr-review"
    skill.mkdir(parents=True)
    skill_md = skill / "SKILL.md"
    skill_md.write_text("skill body", encoding="utf-8")
    thread_id = "t-skill"
    home = tmp_path / "codex-home"
    mentioned = tmp_path / "skills" / "mentioned-only"
    mentioned.mkdir(parents=True)
    (mentioned / "SKILL.md").write_text("mentioned body", encoding="utf-8")
    _rollout(
        home,
        thread_id,
        [
            {
                "type": "response_item",
                "payload": {"type": "message", "content": [{"text": f"see {mentioned / 'SKILL.md'}"}]},
            },
            {"type": "turn_context", "payload": {"model": "m1"}},
        ],
    )
    monkeypatch.setenv("CODEX_HOME", str(home))
    stdout = _stdout_events(
        tmp_path,
        {"type": "thread.started", "thread_id": thread_id},
        {
            "type": "item.completed",
            "item": {
                "type": "command_execution",
                "command": f"/bin/bash -lc 'cat {skill_md}'",
                "aggregated_output": "skill body",
                "exit_code": 0,
                "status": "completed",
            },
        },
        {"type": "item.completed", "item": {"type": "agent_message", "text": '{"a": 1}'}},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    expected = hashlib.sha256(b"skill body").hexdigest()
    assert outcome.identity.skill_versions == {"pr-review": expected}


def test_collect_skill_version_stays_unknown_when_observed_content_differs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill = tmp_path / "skills" / "alpha" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_bytes(b"present body")
    stdout = _stdout_events(
        tmp_path,
        {
            "type": "item.completed",
            "item": {
                "type": "command_execution",
                "command": f"/bin/bash -lc 'cat {skill}'",
                "aggregated_output": "observed body",
                "status": "completed",
                "exit_code": 0,
            },
        },
        {"type": "item.completed", "item": {"type": "agent_message", "text": '{"ok": true}'}},
    )
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is not None
    assert outcome.identity.skill_versions == {}


def test_collect_keeps_skill_evidence_with_raw_unicode_line_separator(tmp_path: Path) -> None:
    skill = tmp_path / "skills" / "alpha" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    body = "skill a\u2028b\n"
    skill.write_text(body, encoding="utf-8")
    events = [
        {
            "type": "item.completed",
            "item": {
                "type": "command_execution",
                "command": f"/bin/bash -lc 'cat {skill}'",
                "aggregated_output": body,
                "exit_code": 0,
                "status": "completed",
            },
        },
        {"type": "item.completed", "item": {"type": "agent_message", "text": '{"ok": true}'}},
    ]
    stdout = _write(tmp_path / "stdout.log", "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))
    outcome = ADAPTER.collect(_context(tmp_path), stdout, _write(tmp_path / "stderr.log", ""))
    assert outcome.receipt is not None and outcome.receipt.status == "success"
    assert outcome.identity.skill_versions == {"alpha": hashlib.sha256(body.encode()).hexdigest()}
