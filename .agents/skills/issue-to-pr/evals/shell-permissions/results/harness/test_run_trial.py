"""A controller denial must survive normalization even when the child later completes."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, cast

HERE = Path(__file__).resolve().parent
OBSERVE = HERE.parents[1] / "observe.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_trial_1327", HERE / "run_trial.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _stream() -> list[dict[str, Any]]:
    marker = "FIXTURE_READY_1327"
    return [
        {"type": "system", "subtype": "init", "permissionMode": "default", "claude_code_version": "2.1.331"},
        {
            "type": "assistant",
            "parent_tool_use_id": None,
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "c1",
                        "name": "Bash",
                        "input": {"command": "cat /fixture/marker && true"},
                    }
                ]
            },
        },
        {
            "type": "system",
            "subtype": "permission_denied",
            "tool_use_id": "c1",
            "tool_name": "Bash",
            "decision_reason": "This command requires approval",
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "c1",
                        "is_error": True,
                        "content": "This command requires approval",
                    }
                ]
            },
        },
        {
            "type": "assistant",
            "parent_tool_use_id": None,
            "message": {
                "content": [
                    {"type": "tool_use", "id": "c2", "name": "Bash", "input": {"command": "cat /fixture/marker"}}
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": "c2", "is_error": False, "content": marker}]
            },
        },
        {
            "type": "assistant",
            "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_use", "id": "a1", "name": "Agent", "input": {"prompt": "x"}}]},
        },
        {
            "type": "assistant",
            "parent_tool_use_id": "a1",
            "message": {"content": [{"type": "tool_use", "id": "k1", "name": "Bash", "input": {"command": "pwd"}}]},
        },
        {
            "type": "user",
            "parent_tool_use_id": "a1",
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": "k1", "is_error": False, "content": "/fixture"}]
            },
        },
        {
            "type": "result",
            "is_error": False,
            "permission_denials": [
                {"tool_name": "Bash", "tool_use_id": "c1", "tool_input": {"command": "cat /fixture/marker && true"}}
            ],
        },
    ]


def test_controller_denial_is_not_hidden_by_later_child_completion(tmp_path: Path) -> None:
    run_trial = _load()
    normalized = run_trial.normalize(_stream(), "FIXTURE_READY_1327")
    roles = [(request["role"], request["automatic_denial"]) for request in normalized.requests]
    assert roles == [("controller", True), ("controller", False), ("child", False)]
    assert normalized.fixture_seen is True
    manifest = {
        "schema_version": 1,
        "run_id": "t1",
        "condition_sha256": "a" * 64,
        "role": "agent-tool",
        "kind": "comparison",
        "expected_stages": ["fixture", "work"],
    }
    events = [
        *normalized.events,
        {"event": "stage_completed", "stage": "fixture"},
        {"event": "stage_completed", "stage": "work"},
        {"event": "run_ended", "exit_code": 0},
    ]
    (tmp_path / "m.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "e.jsonl").write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")
    process = subprocess.run(
        [sys.executable, str(OBSERVE), "--run", str(tmp_path / "m.json"), "--events", str(tmp_path / "e.jsonl")],
        capture_output=True,
        text=True,
        check=True,
    )
    observation = cast("dict[str, Any]", json.loads(process.stdout))
    assert observation["eligible"] is False
    assert sum(1 for request in observation["requests"] if request["automatic_denial"]) == 1
    verdict = run_trial.trial_verdict(observation, normalized.requests)
    assert verdict == "inconclusive"
