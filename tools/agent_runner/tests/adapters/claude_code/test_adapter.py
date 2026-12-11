"""claude-code adapter: launch spec shape and stream-json collection."""

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tools.agent_runner.adapters import AdapterContext
from tools.agent_runner.adapters.claude_code import ADAPTER

if TYPE_CHECKING:
    from tools.agent_runner.adapters import AdapterOutcome


def _init(model: str = "claude-opus-5-5") -> dict[str, object]:
    return {
        "type": "system",
        "subtype": "init",
        "claude_code_version": "2.1.291",
        "model": model,
        "session_id": "session-1",
        "tools": [],
        "skills": [],
        "slash_commands": [],
    }


def _assistant(text: str, model: str = "claude-opus-5-5") -> dict[str, object]:
    return {
        "type": "assistant",
        "message": {"role": "assistant", "model": model, "content": [{"type": "text", "text": text}]},
    }


def _result(
    text: str = '{"ok": true}',
    *,
    subtype: str = "success",
    is_error: bool = False,
    denials: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "type": "result",
        "subtype": subtype,
        "is_error": is_error,
        "result": text,
        "permission_denials": denials or [],
        "session_id": "session-1",
        "num_turns": 1,
    }


def _stream(events: Iterable[dict[str, object]]) -> str:
    return "".join(json.dumps(event) + "\n" for event in events)


def _write_stdout(context: AdapterContext, *events: dict[str, object]) -> Path:
    path = context.receipt_path.parent / "stdout.log"
    path.write_text(_stream(events), encoding="utf-8")
    return path


def _write_stderr(context: AdapterContext, text: str) -> Path:
    path = context.receipt_path.parent / "stderr.log"
    path.write_text(text, encoding="utf-8")
    return path


def _collect(context: AdapterContext, *events: dict[str, object], stderr: str = "") -> AdapterOutcome:
    return ADAPTER.collect(context, _write_stdout(context, *events), _write_stderr(context, stderr))


def test_collect_success_extracts_identity_and_json_payload(context: AdapterContext) -> None:
    outcome = _collect(context, _init(), _assistant('{"ok": true}'), _result())
    receipt = outcome.receipt
    assert receipt is not None and receipt.status == "success"
    assert receipt.payload == {"ok": True}
    assert (receipt.run_id, receipt.request_id, receipt.agent_id, receipt.role) == (
        context.request.run_id,
        context.request.request_id,
        context.request.agent_id,
        context.request.role,
    )
    assert outcome.identity.model == "claude-opus-5-5"
    assert outcome.identity.session_id == "session-1"
    assert outcome.identity.cli_version == "2.1.291"
    assert outcome.identity.provider is None and outcome.identity.effort is None


def test_assistant_model_overrides_init_model(context: AdapterContext) -> None:
    outcome = _collect(context, _init("router-alias"), _assistant("{}", "claude-opus-5-5"), _result("{}"))
    assert outcome.identity.model == "claude-opus-5-5"


def test_permission_denials_do_not_discard_a_completed_result(context: AdapterContext) -> None:
    denials: list[dict[str, object]] = [
        {"tool_name": "Bash", "tool_use_id": "toolu_1", "tool_input": {"command": "rm -rf build"}},
        {"tool_name": "Write", "tool_use_id": "toolu_2", "tool_input": {"file_path": "/x"}},
    ]
    outcome = _collect(context, _init(), _result(denials=denials))
    receipt = outcome.receipt
    assert receipt is not None and receipt.status == "success"
    assert receipt.payload == {"ok": True}
    assert outcome.denied_tools == ["Bash", "Write"]


@pytest.mark.parametrize(
    ("subtype", "is_error"),
    [("error_during_execution", False), ("success", True)],
    ids=["error-subtype", "is-error"],
)
def test_error_result_is_not_success(context: AdapterContext, subtype: str, is_error: bool) -> None:
    outcome = _collect(context, _init(), _result('{"ok": true}', subtype=subtype, is_error=is_error))
    assert outcome.receipt is not None and outcome.receipt.status != "success"


def test_failure_state_ignores_the_model_body_but_keeps_cli_errors(context: AdapterContext) -> None:
    def status(*events: dict[str, object], stderr: str = "") -> str:
        outcome = _collect(context, _init(), *events, stderr=stderr)
        assert outcome.receipt is not None
        return outcome.receipt.status

    ordinary = "ordinary review text"
    worded = (
        "Review: the sample handles HTTP 401 Unauthorized and permission denied.\n"
        "日本語の説明: 認証と承認の実装を確認した。"
    )
    # 本文の語だけでは状態を変えない: result 無しの経路と、本文の写しを持つ is_error の result の経路
    assert (
        status(_assistant(worded), stderr="API Error: 529 overloaded")
        == status(_assistant(ordinary), stderr="API Error: 529 overloaded")
        == "response_failed"
    )
    assert (
        status(_assistant(worded), _result(worded, is_error=True))
        == status(_assistant(ordinary), _result(ordinary, is_error=True))
        == "response_failed"
    )
    # CLI が作った認証失敗（2.1.330 の実出力の形）は、モデルの本文の後でも隠さない
    api_error: dict[str, object] = {"api_error_status": 401, "api_error_type": "authentication_error"}
    synthetic = (
        _assistant("Invalid API key · Fix external API key", model="<synthetic>")
        | {"error": "authentication_failed", "is_api_error_message": True}
        | api_error
    )
    failed = (
        _result("Invalid API key · Fix external API key", is_error=True) | {"terminal_reason": "api_error"} | api_error
    )
    assert status(_assistant(worded), synthetic, failed) == "awaiting_authentication"
    # CLI が書いたフィールドだけが手がかりの形も隠さない
    assert (
        status(_assistant(ordinary), _result(ordinary, is_error=True) | {"api_error_type": "authentication_error"})
        == "awaiting_authentication"
    )


def test_skill_tool_use_records_file_hash(context: AdapterContext) -> None:
    skill = context.work_dir / ".claude" / "skills" / "find-docs" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: find-docs\n---\nbody\n", encoding="utf-8")
    use: dict[str, object] = {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "model": "m",
            "content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "find-docs"}}],
        },
    }
    outcome = _collect(context, _init(), use, _result())
    expected = "sha256:" + hashlib.sha256(skill.read_bytes()).hexdigest()
    assert outcome.identity.skill_versions == {"find-docs": expected}


def test_init_skill_listing_is_not_load_evidence(context: AdapterContext) -> None:
    init = _init()
    init["skills"] = ["installed-but-not-read"]
    outcome = _collect(context, init, _result())
    assert outcome.identity.skill_versions == {}


def test_collect_uses_corrected_json_result(context: AdapterContext) -> None:
    first: dict[str, object] = {"commands": []}
    corrected = {"commands": ["validation completed"], "details": {"note": "訂正後"}}
    text = (
        "```json\n" + json.dumps(first) + "\n```\n"
        "先ほどの報告は誤りです。訂正します。\n"
        "```json\n" + json.dumps(corrected, ensure_ascii=False) + "\n```"
    )
    outcome = _collect(context, _result(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "success"
    assert outcome.receipt.payload == corrected


def test_collect_rejects_result_before_malformed_array(context: AdapterContext) -> None:
    done: dict[str, object] = {
        "status": "DONE",
        "commit": None,
        "changed_files": [],
        "commands": [],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }
    blocked = {**done, "status": "BLOCKED", "incomplete": ["not complete"]}
    text = (
        json.dumps(done)
        + '\nTested on the [27" monitor] only.\nCorrection:\n[1, 3" label ]", '
        + json.dumps(blocked)
        + "]"
    )
    outcome = _collect(context, _result(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "response_failed"
    assert outcome.receipt.payload is None


def test_collect_rejects_complete_result_inside_malformed_wrapper(context: AdapterContext) -> None:
    inner: dict[str, object] = {
        "status": "DONE",
        "commit": None,
        "changed_files": [],
        "commands": [],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }
    result = json.dumps(inner)
    for text in (
        "```json\n" + "{note: src/* c } */ a:\u3000'}', result: " + result + "}\n```",
        "{// note: }\nresult: " + result + "}",
        "[1 // note\n" + result + "]",
        "[1\u3000\n,\u3000\n2\n, ']',\n\n" + result + "]",
        "[1, ']', /* c */\n" + result + "]",
    ):
        outcome = _collect(context, _result(text))
        assert outcome.receipt is not None
        assert outcome.receipt.status == "response_failed"
        assert outcome.receipt.payload is None


def test_collect_rejects_broken_correction_past_unclosed_quoted_example(context: AdapterContext) -> None:
    done: dict[str, object] = {
        "status": "DONE",
        "commit": None,
        "changed_files": [],
        "commands": [],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }
    text = "```json\n" + json.dumps(done) + '\n```\n> ```text\n> sample\n```json\n{"status": 123\n```\n> ```\n'
    outcome = _collect(context, _result(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "response_failed"
    assert outcome.receipt.payload is None


def test_collect_rejects_broken_correction_inside_fence_crossed_by_inline_span(context: AdapterContext) -> None:
    done: dict[str, object] = {
        "status": "DONE",
        "commit": None,
        "changed_files": [],
        "commands": [],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }
    text = (
        ">     ```json\n>     " + json.dumps(done) + "\n>     ```\n"
        'Fix `name is required:\n>     ```json\n>     {"status": 123\n>     ```\n'
        "Then `pytest` later."
    )
    outcome = _collect(context, _result(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "response_failed"
    assert outcome.receipt.payload is None


def test_collect_rejects_broken_correction_in_list_item_fence_crossed_by_inline_span(context: AdapterContext) -> None:
    done: dict[str, object] = {
        "status": "DONE",
        "commit": None,
        "changed_files": [],
        "commands": [],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }
    text = (
        "```json\n" + json.dumps(done) + "\n```\n"
        'Fix `name is required:\n> - ```json\n>   {"status": `BLOCKED`}\n>   ```\n'
        "Then `pytest` later."
    )
    outcome = _collect(context, _result(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "response_failed"
    assert outcome.receipt.payload is None


def test_collect_rejects_broken_correction_in_fence_after_unclosed_array_line(context: AdapterContext) -> None:
    done: dict[str, object] = {
        "status": "DONE",
        "commit": None,
        "changed_files": [],
        "commands": [],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }
    text = (
        "```json\n" + json.dumps(done) + "\n```\n"
        'Fix `name is required:\n[\n1. ```json\n   {"status": `BLOCKED`}\n   ```\n'
        "Then `pytest` later."
    )
    outcome = _collect(context, _result(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "response_failed"
    assert outcome.receipt.payload is None


def test_collect_rejects_result_nested_after_line_spanning_string_in_example(context: AdapterContext) -> None:
    done: dict[str, object] = {
        "status": "DONE",
        "commit": None,
        "changed_files": [],
        "commands": [],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }
    text = 'Example:\n\n```text\n{"a": "line one }\nline two", "inner": ' + json.dumps(done) + ' 27"\n}\n```\n'
    outcome = _collect(context, _result(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "response_failed"
    assert outcome.receipt.payload is None


def test_collect_rejects_sample_inside_line_spanning_quoted_value_in_example(context: AdapterContext) -> None:
    done: dict[str, object] = {
        "status": "DONE",
        "commit": None,
        "changed_files": [],
        "commands": [],
        "concerns": [],
        "incomplete": [],
        "retained_paths": [],
    }
    text = 'Example:\n\n```text\n{"note": /* 注記 */ "本文 }\n' + json.dumps(done) + '\n以上", "size": 27"\n```\n'
    outcome = _collect(context, _result(text))
    assert outcome.receipt is not None
    assert outcome.receipt.status == "response_failed"
    assert outcome.receipt.payload is None


def test_token_usage_counts_calls_outside_the_main_loop(context: AdapterContext) -> None:
    usage = {"input_tokens": 2, "output_tokens": 9, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 200}
    main = {"inputTokens": 2, "outputTokens": 9, "cacheReadInputTokens": 100, "cacheCreationInputTokens": 200}
    subagent = {"inputTokens": 3, "outputTokens": 21, "cacheReadInputTokens": 200, "cacheCreationInputTokens": 300}
    result = {**_result(), "usage": usage, "modelUsage": {"claude-opus-5-5": main, "claude-haiku-5-5": subagent}}

    token_usage = _collect(context, _init(), _assistant('{"ok": true}'), result).token_usage

    assert token_usage.unmeasured_reason is None
    assert (token_usage.input_tokens, token_usage.output_tokens) == (2 + 3 + 300 + 500, 9 + 21)
    assert (token_usage.cache_read_tokens, token_usage.cache_write_tokens) == (300, 500)


def test_startup_error_usage_of_zero_is_unmeasured(context: AdapterContext) -> None:
    result = {
        **_result(subtype="error_during_execution", is_error=True),
        "num_turns": 0,
        "usage": {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
        "modelUsage": {},
    }

    token_usage = _collect(context, _init(), result).token_usage

    assert token_usage.unmeasured_reason == "not_reported"
    assert token_usage.input_tokens is None and token_usage.output_tokens is None
