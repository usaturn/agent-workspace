"""Field counts retain subagent decisions, missing requests, and unreadable lines."""

import json
import subprocess
import sys
from pathlib import Path


def test_counts_subagent_safety_check_missing_and_unreadable(tmp_path: Path) -> None:
    def result(tool_use_id: str, decision: dict[str, str] | None = None) -> dict[str, object]:
        record: dict[str, object] = {
            "type": "user",
            "message": {"content": [{"type": "tool_result", "tool_use_id": tool_use_id, "content": "ok"}]},
        }
        if decision is not None:
            record["permissionDecision"] = decision
        return record

    temporary_accept = {
        "decision": "accept",
        "source": "user_temporary",
        "grantScope": "once",
        "reasonCode": "unknown",
    }
    main_path = tmp_path / "-proj" / "s.jsonl"
    main_path.parent.mkdir()
    main_records: list[dict[str, object]] = [
        {
            "type": "assistant",
            "version": "2.1.332",
            "permissionMode": "default",
            "entrypoint": "cli",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "u1", "name": "Bash", "input": {"command": "echo SECRET_COMMAND"}},
                    {"type": "tool_use", "id": "u2", "name": "Bash", "input": {"command": "true"}},
                    {"type": "tool_use", "id": "u3", "name": "AskUserQuestion", "input": {}},
                ]
            },
        },
        result("u1"),
        result("u1", {"decision": "accept", "source": "config", "reasonType": "mode"}),
        result("u3", temporary_accept),
    ]
    main_path.write_text(
        "\n".join(json.dumps(record) for record in main_records) + "\n\n{not json\n", encoding="utf-8"
    )

    subagent_path = main_path.with_suffix("") / "subagents" / "agent-x.jsonl"
    subagent_path.parent.mkdir(parents=True)
    subagent_records: list[dict[str, object]] = [
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "s1", "name": "Bash"},
                    {"type": "tool_use", "id": "s2", "name": "Read"},
                ]
            },
        },
        result(
            "s1",
            {
                "decision": "reject",
                "source": "config",
                "reasonCode": "safetyCheck",
                "circuitBreaker": "dangerousRemoval",
            },
        ),
        result("s2", temporary_accept),
    ]
    subagent_path.write_text("".join(json.dumps(record) + "\n" for record in subagent_records), encoding="utf-8")

    script = Path(__file__).resolve().parent / "field_records.py"
    completed = subprocess.run(
        [sys.executable, "-I", str(script), str(main_path)], capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
    session = json.loads(completed.stdout)["sessions"][0]
    assert session["requests"] == {"safety_check": 1, "prompt": 1, "auto": 1, "missing": 1}
    assert session["bash_missing"] == 1
    assert session["unreadable_lines"] == 1
    assert session["files"] == 2
    assert "u1" not in completed.stdout
    assert "SECRET_COMMAND" not in completed.stdout
    assert str(tmp_path) not in completed.stdout
