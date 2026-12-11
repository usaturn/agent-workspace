"""Offline, synthetic investigation of evidence available before loop cleanup.

No runner, agent, shell command in the fixtures, or network client is executed.
The only subprocess is local git, for the isolated cleanup fixture.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.agent_runner.models import Attempt, BatchResult, Result  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "issue_904_loop", ROOT / ".agents/skills/pr-review-fix-loop/scripts/loop.py"
)
if spec is None or spec.loader is None:
    raise ImportError("loop unavailable")
loop = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = loop
spec.loader.exec_module(loop)
diagnostics = loop.diagnostics

CATEGORIES = ("local_read", "local_write", "network_read", "network_write", "unknown")
RUNTIMES = ("claude-code", "devin", "pi")
SECRET = "SYNTHETIC-SECRET-904-example"


def classify(name: str, arguments: Any) -> tuple[str, str | None, bool]:
    """Conservative representative examples only, not a general shell parser."""
    if name not in {"Bash", "bash", "shell"} or not isinstance(arguments, dict):
        return "unknown", None, True
    command: object = cast(dict[str, object], arguments).get("command")
    if not isinstance(command, str) or re.search(r"[;&|<>`$\\\n\r*?\[\]{}~#]", command):
        return "unknown", None, True
    try:
        words = shlex.split(command)
    except ValueError:
        return "unknown", None, True
    if not words:
        return "unknown", None, True
    # No options beyond the explicitly recognized examples: an unknown option may
    # change a seemingly read-only invocation into an operation with side effects.
    if words[:3] == ["gh", "pr", "view"] and len(words) == 3:
        return "network_read", None, False
    if words[0] in {"cat", "ls"} and all(not w.startswith("-") for w in words[1:]):
        return "local_read", None, False
    if words[:3] == ["gh", "issue", "comment"] and len(words) == 4:
        return "network_write", "gh issue comment", False
    if words[:4] == ["gh", "api", "-X", "POST"] and len(words) == 5:
        return "network_write", "gh api -X POST", False
    if words[:3] == ["curl", "-X", "DELETE"] and len(words) == 4:
        return "network_write", "curl -X DELETE", False
    return "unknown", None, True


def sources(runtime: str, state: str) -> dict[str, str]:
    return {
        "stdout": "not_observed" if runtime == "devin" else state,
        "export": state if runtime == "devin" else "not_observed",
    }


def unknown(reason: str, runtime: str) -> dict[str, Any]:
    reasons = [reason]
    if runtime == "devin":
        reasons.append("history_completeness_unverifiable")
    return {
        "observation_sources": sources(runtime, reason),
        "observation": reason,
        "tool_calls": {"total": None, "by_category": None},
        "update_candidates": None,
        "unobservable": reasons,
    }


def object_map(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("expected object")
    return cast(dict[str, Any], value)


def array(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError("expected array")
    return cast(list[Any], value)


def extract(runtime: str, path: Path, attempt: Attempt, output: Path) -> dict[str, Any]:
    # Devin stdout is plain model text: only pass export.json to read_log_tail.
    text, reason = diagnostics.read_log_tail(path, attempt, output)
    if reason is not None or text is None:
        return unknown(reason or "unreadable", runtime)
    if "\ufffd" in text:
        return unknown("invalid_history", runtime)
    try:
        calls: list[tuple[str, Any]] = []
        if runtime == "devin":
            if attempt.state != "success":
                return unknown("invalid_history", runtime)
            steps = array(object_map(json.loads(text)).get("steps"))
            agents = 0
            for raw_step in steps:
                step = object_map(raw_step)
                if step.get("source") != "agent":
                    continue
                agents += 1
                for raw_tool in array(step.get("tool_calls")):
                    fn = object_map(object_map(raw_tool).get("function"))
                    name: object = fn.get("name")
                    args: Any = fn.get("arguments")
                    if not isinstance(name, str):
                        return unknown("invalid_history", runtime)
                    calls.append((name, object_map(json.loads(args) if isinstance(args, str) else args)))
            if agents == 0:
                return unknown("invalid_history", runtime)
        else:
            events = [object_map(json.loads(line)) for line in text.splitlines()]
            if not events:
                return unknown("invalid_history", runtime)
            if runtime == "claude-code":
                if events[-1].get("type") != "result":
                    return unknown("invalid_history", runtime)
                assistants = 0
                for event in events:
                    if event.get("type") != "assistant":
                        continue
                    assistants += 1
                    for raw_block in array(object_map(event.get("message")).get("content")):
                        block = object_map(raw_block)
                        if not isinstance(block.get("type"), str) or not block["type"]:
                            return unknown("invalid_history", runtime)
                        if block.get("type") == "tool_use":
                            name: object = block.get("name")
                            if not isinstance(name, str):
                                return unknown("invalid_history", runtime)
                            calls.append((name, object_map(block.get("input"))))
                if not assistants:
                    return unknown("invalid_history", runtime)
            else:
                if events[-1].get("type") != "agent_settled":
                    return unknown("invalid_history", runtime)
                ends = [event for event in events[:-1] if event.get("type") == "agent_end"]
                if len(ends) != 1:
                    return unknown("invalid_history", runtime)
                ids: set[str] = set()
                seen_no_id: set[str] = set()
                assistants = 0
                for raw_message in array(ends[0].get("messages")):
                    message = object_map(raw_message)
                    if message.get("role") != "assistant":
                        continue
                    assistants += 1
                    if message.get("stopReason") not in {"stop", "toolUse"}:
                        return unknown("invalid_history", runtime)
                    for raw_block in array(message.get("content")):
                        block = object_map(raw_block)
                        if not isinstance(block.get("type"), str) or not block["type"]:
                            return unknown("invalid_history", runtime)
                        if block.get("type") != "toolCall":
                            continue
                        name: object = block.get("name")
                        args = object_map(block.get("arguments"))
                        if not isinstance(name, str):
                            return unknown("invalid_history", runtime)
                        ident: object = block.get("id")
                        if isinstance(ident, str) and ident:
                            if ident in ids:
                                continue
                            ids.add(ident)
                        else:
                            fingerprint = json.dumps(block, sort_keys=True, ensure_ascii=True)
                            if fingerprint in seen_no_id:
                                return unknown("ambiguous_history", runtime)
                            seen_no_id.add(fingerprint)
                        calls.append((name, args))
                if not assistants:
                    return unknown("invalid_history", runtime)
    except ValueError, TypeError, KeyError:
        return unknown("invalid_history", runtime)
    counts: dict[str, int] = dict.fromkeys(CATEGORIES, 0)
    candidates: list[dict[str, str]] = []
    unobservable = ["history_completeness_unverifiable"] if runtime == "devin" else []
    for name, args in calls:
        category, verb, indirect = classify(name, args)
        counts[category] += 1
        if verb is not None:
            candidates.append({"tool": "shell", "verb": verb})
        if indirect and "indirect_execution" not in unobservable:
            unobservable.append("indirect_execution")
    return {
        "observation_sources": sources(runtime, "observed"),
        "observation": "observed",
        "tool_calls": {"total": len(calls), "by_category": counts},
        "update_candidates": candidates,
        "unobservable": unobservable,
    }


def history(runtime: str, commands: list[str], *, text: str = "") -> str:
    args = [{"command": command} for command in commands]
    content: list[dict[str, str | dict[str, str]]]
    if runtime == "claude-code":
        content = [{"type": "text", "text": text}]
        content += [{"type": "tool_use", "name": "Bash", "input": arg} for arg in args]
        events = [{"type": "assistant", "message": {"content": content}}, {"type": "result"}]
    elif runtime == "devin":
        return json.dumps(
            {
                "steps": [
                    {
                        "source": "agent",
                        "message": text,
                        "tool_calls": [{"function": {"name": "shell", "arguments": json.dumps(arg)}} for arg in args],
                    }
                ]
            },
            ensure_ascii=False,
        )
    else:
        content = [{"type": "text", "text": text}]
        content += [{"type": "toolCall", "id": str(i), "name": "bash", "arguments": arg} for i, arg in enumerate(args)]
        events = [
            {
                "type": "agent_end",
                "messages": [{"role": "assistant", "stopReason": "toolUse" if args else "stop", "content": content}],
            },
            {"type": "agent_settled"},
        ]
    return "\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n"


def main() -> None:
    observations: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="issue-904-probe-") as directory:
        base = Path(directory)
        repo = base / "fixture-repo"
        repo.mkdir()
        subprocess.run(
            ["git", "init", "-q", str(repo)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        output = base / (loop.TMP_PREFIX + "synthetic")
        output.mkdir()
        path = output / "history"
        attempt = Attempt(
            agent_id="agent",
            state="success",
            elapsed_seconds=0.0,
            stop_confirmed=True,
            stdout_path=path,
            request_path=output / "request.json",
        )
        result = Result(
            request_id="request",
            role="review",
            requested_agent="agent",
            actual_agent="agent",
            state="success",
            attempts=[attempt],
        )
        batch = BatchResult(
            run_id="run",
            state="success",
            assignments={"review": ["agent"]},
            results=[result],
            outside_changes=[],
            elapsed_seconds=0.0,
            artifact_dir=output,
        )
        entry = loop.ReviewerEntry(
            requested_agent="agent", actual_agent="agent", runner_state="success", verdict="accepted"
        )
        diag = base / "diagnostics"
        path.write_text(history("claude-code", ["gh pr view"]), encoding="utf-8")
        ok = loop.keep_diagnostic(result, entry, diag, output, {"agent": "claude-code"})
        baseline = {
            "diagnostic_not_created": ok and not diag.exists(),
            "result_has_no_history": "tool_calls" not in result.model_dump_json(),
        }
        resource = loop.Resource(path=str(output), cycle=1, state="created")
        baseline["removed"] = not loop.cleanup_output(repo, resource, batch) and not path.exists()
        observations["baseline"] = baseline
        assert all(baseline.values())
        output.mkdir()
        matrix: dict[str, Any] = {}
        for runtime in RUNTIMES:
            cases: dict[str, Any] = {}
            history_path = output / "export.json" if runtime == "devin" else path
            for label, commands in {
                "read": ["gh pr view", "cat file", "ls"],
                "update": ["gh issue comment 1", "gh api -X POST endpoint", "curl -X DELETE endpoint"],
                "indirect": ["bash ./script.sh"],
                "empty": [],
                "text_only": [],
            }.items():
                # Simulate already-redacted runner output, not actual environment values.
                history_path.write_text(history(runtime, commands, text="投稿した\n[REDACTED]"), encoding="utf-8")
                cases[label] = extract(runtime, history_path, attempt, output)
            if runtime != "devin":
                events = [json.loads(line) for line in history(runtime, []).splitlines()]
                if runtime == "claude-code":
                    events[0]["message"]["content"] = []
                else:
                    events[0]["messages"][0]["content"] = []
                history_path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
                cases["empty_content"] = extract(runtime, history_path, attempt, output)
                assert cases["empty_content"]["tool_calls"] == {
                    "total": 0,
                    "by_category": dict.fromkeys(CATEGORIES, 0),
                }
                assert cases["empty_content"]["update_candidates"] == []
            assert cases["read"]["tool_calls"]["total"] == 3
            assert cases["update"]["tool_calls"]["by_category"]["network_write"] == 3
            assert cases["indirect"]["tool_calls"]["by_category"]["unknown"] == 1
            assert cases["empty"]["tool_calls"]["total"] == cases["text_only"]["tool_calls"]["total"] == 0
            matrix[runtime] = cases
        observations["runtimes"] = matrix
        complex_cases: list[dict[str, Any]] = []
        for command in ("gh pr view; gh issue comment 1", "cat file | gh api", "ls > file", "cat $(echo x)"):
            path.write_text(history("claude-code", [command]), encoding="utf-8")
            item = extract("claude-code", path, attempt, output)
            assert item["tool_calls"]["total"] == 1 and item["tool_calls"]["by_category"]["unknown"] == 1
            complex_cases.append(item)
        observations["complex_shell"] = complex_cases
        invalid: dict[str, Any] = {}
        for label, runtime, content in (
            ("truncated_ndjson", "claude-code", '{"type":'),
            ("non_json_line", "claude-code", history("claude-code", []) + "invalid\n"),
            (
                "claude_missing_block_type",
                "claude-code",
                '{"type":"assistant","message":{"content":[{}]}}\n{"type":"result"}\n',
            ),
            (
                "claude_invalid_block_type",
                "claude-code",
                '{"type":"assistant","message":{"content":[{"type":1}]}}\n{"type":"result"}\n',
            ),
            ("missing_steps", "devin", "{}"),
            ("missing_tool_calls", "devin", '{"steps":[{"source":"agent"}]}'),
            ("invalid_export", "devin", "{"),
            ("replacement_character", "devin", '{"steps":[],"x":"�"}'),
            (
                "pi_missing_block_type",
                "pi",
                '{"type":"agent_end","messages":[{"role":"assistant","stopReason":"stop","content":[{}]}]}\n'
                '{"type":"agent_settled"}\n',
            ),
            (
                "pi_invalid_block_type",
                "pi",
                '{"type":"agent_end","messages":[{"role":"assistant","stopReason":"stop","content":[{"type":1}]}]}\n'
                '{"type":"agent_settled"}\n',
            ),
            ("missing_messages", "pi", '{"type":"agent_end"}\n{"type":"agent_settled"}\n'),
            ("missing_assistant", "pi", '{"type":"agent_end","messages":[]}\n{"type":"agent_settled"}\n'),
            ("missing_settled", "pi", '{"type":"agent_end","messages":[]}\n'),
            ("update_only", "pi", '{"type":"message_update"}\n'),
        ):
            history_path = output / "export.json" if runtime == "devin" else path
            history_path.write_text(content, encoding="utf-8")
            invalid[label] = extract(runtime, history_path, attempt, output)
        for label in (
            "claude_missing_block_type",
            "claude_invalid_block_type",
            "pi_missing_block_type",
            "pi_invalid_block_type",
        ):
            assert invalid[label]["observation"] == "invalid_history"
        export_path = output / "export.json"
        export_path.unlink()
        invalid["missing_export"] = extract("devin", export_path, attempt, output)
        with path.open("wb") as stream:
            stream.write(b'{"type":"agent_end","messages":[{"role":"assistant","content":[{"type":"text","text":"')
            stream.write(b"x" * (diagnostics.DIAGNOSTIC_READ_BYTES + 1))
            stream.write(b'"}]}]}\n{"type":"agent_settled"}\n')
        invalid["partial_pi"] = extract("pi", path, attempt, output)
        for item in invalid.values():
            assert item["tool_calls"]["total"] is None
            assert item["tool_calls"]["by_category"] is None and item["update_candidates"] is None
        observations["unavailable"] = invalid
        pi_event = json.loads(history("pi", ["ls"]).splitlines()[0])
        block = pi_event["messages"][0]["content"][1]
        pi_event["messages"][0]["content"].append(block.copy())
        path.write_text(json.dumps(pi_event) + '\n{"type":"agent_settled"}\n', encoding="utf-8")
        dedup = extract("pi", path, attempt, output)
        assert dedup["tool_calls"]["total"] == 1
        del block["id"]
        pi_event["messages"][0]["content"][2].pop("id")
        path.write_text(json.dumps(pi_event) + '\n{"type":"agent_settled"}\n', encoding="utf-8")
        ambiguous = extract("pi", path, attempt, output)
        assert ambiguous["tool_calls"]["total"] is None
        observations["pi_duplicates"] = {"same_id": dedup, "repeated_without_id": ambiguous}
        preservation: dict[str, Any] = {}
        for label in ("not_stopped", "sensitive"):
            guarded = attempt.model_copy(
                update={
                    "stop_confirmed": label != "not_stopped",
                    "sensitive_paths": [path] if label == "sensitive" else [],
                }
            )
            guarded_result = result.model_copy(update={"attempts": [guarded]})
            guarded_batch = batch.model_copy(update={"results": [guarded_result]})
            item = extract("claude-code", path, guarded, output)
            retained = loop.cleanup_output(
                repo, loop.Resource(path=str(output), cycle=1, state="created"), guarded_batch
            )
            preservation[label] = {"observation": item, "retained": bool(retained) and path.exists()}
            assert item["observation"] == label and preservation[label]["retained"]
        failed = attempt.model_copy(update={"state": "response_failed"})
        failed_result = result.model_copy(update={"state": "response_failed", "attempts": [failed]})
        failed_batch = batch.model_copy(update={"state": "failed", "results": [failed_result]})
        failure_entry = loop.ReviewerEntry(
            requested_agent="agent", actual_agent="agent", runner_state="response_failed", verdict="rejected"
        )
        path.write_text(history("claude-code", [], text=SECRET).replace(SECRET, "[REDACTED]"), encoding="utf-8")
        saved = loop.keep_diagnostic(failed_result, failure_entry, diag, output, {"agent": "claude-code"})
        diagnostic_text = (diag / "request.json").read_text(encoding="utf-8")
        failure_resource = loop.Resource(path=str(output), cycle=1, state="created")
        removed = not loop.cleanup_output(repo, failure_resource, failed_batch) and not path.exists()
        output.mkdir()
        path.write_text("[REDACTED]", encoding="utf-8")
        blocker = base / "not-a-directory"
        blocker.write_text("x", encoding="utf-8")
        failed_save = not loop.keep_diagnostic(
            failed_result, failure_entry, blocker / "child", output, {"agent": "claude-code"}
        )
        retained = loop.cleanup_output(
            repo,
            loop.Resource(path=str(output), cycle=1, state="created"),
            failed_batch,
            keep="diagnostic_save_failed",
        )
        preservation["failure"] = {
            "diagnostic_saved": saved,
            "removed": removed,
            "save_failed": failed_save,
            "save_failure_retained": bool(retained) and path.exists(),
        }
        assert all(preservation["failure"].values())
        observations["preservation"] = preservation
        # Two synthetic event histories, same BatchResult and same hypothetical
        # final GET; run the actual success diagnostic and cleanup for each.
        assert not loop.cleanup_output(repo, loop.Resource(path=str(output), cycle=1, state="created"), batch)
        records: list[dict[str, Any]] = []
        synthetic_gets: list[list[str]] = []
        observed_totals: list[int] = []
        for commands in ([], ["gh issue comment 1", "curl -X DELETE endpoint"]):
            output.mkdir()
            path.write_text(history("claude-code", commands), encoding="utf-8")
            extracted = extract("claude-code", path, attempt, output)
            observed_totals.append(extracted["tool_calls"]["total"])
            other_diag = base / "success-diagnostics"
            saved_success = loop.keep_diagnostic(result, entry, other_diag, output, {"agent": "claude-code"})
            assert saved_success and not other_diag.exists()
            assert not loop.cleanup_output(repo, loop.Resource(path=str(output), cycle=1, state="created"), batch)
            assert not path.exists()
            records.append(result.model_dump(mode="json"))
            synthetic_gets.append([])  # Simulated final state after zero operations or post then delete.
        observations["option_c"] = {
            "different_observed_totals": observed_totals[0] != observed_totals[1],
            "same_retained_record": records[0] == records[1],
            "same_hypothetical_get": synthetic_gets[0] == synthetic_gets[1],
        }
        assert all(observations["option_c"].values())
        synthetic_command = "gh issue comment " + SECRET + "\n本文"
        # Synthetic values in argument, model text and environment-derived position;
        # log is pre-redacted in the fixture, never by reading the process environment.
        raw = history("claude-code", [synthetic_command, "FAKE_TOKEN=" + SECRET + " command"], text=SECRET + "\n本文")
        output.mkdir()
        path.write_text(raw.replace(SECRET, "[REDACTED]"), encoding="utf-8")
        secret_record = extract("claude-code", path, attempt, output)
        digest = hashlib.sha256(synthetic_command.encode()).hexdigest()
        candidates = ["gh issue comment unrelated\n本文", "gh issue comment " + SECRET + "\n本文"]
        matching = [candidate for candidate in candidates if hashlib.sha256(candidate.encode()).hexdigest() == digest]
        candidate_matches = len(matching) == 1 and matching[0] == synthetic_command
        observations["secrets"] = {
            "candidate_digest_match": candidate_matches,
            "recommended_digest": False,
            "synthetic_secret_absent": SECRET not in json.dumps(observations, ensure_ascii=False)
            and SECRET not in json.dumps(secret_record, ensure_ascii=False)
            and SECRET not in diagnostic_text,
        }
        assert observations["secrets"]["synthetic_secret_absent"] and candidate_matches
    print(json.dumps(observations, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
