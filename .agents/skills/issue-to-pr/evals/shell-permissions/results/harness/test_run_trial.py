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


def _denied_child_stream(command: str) -> list[dict[str, Any]]:
    reason = "Contains simple_expansion: this command can't be checked before it runs"
    return [
        {"type": "system", "subtype": "init", "permissionMode": "default"},
        {
            "type": "assistant",
            "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_use", "id": "a1", "name": "Agent", "input": {"prompt": "x"}}]},
        },
        {
            "type": "assistant",
            "parent_tool_use_id": "a1",
            "message": {"content": [{"type": "tool_use", "id": "k1", "name": "Bash", "input": {"command": command}}]},
        },
        {"type": "system", "subtype": "permission_denied", "tool_use_id": "k1", "decision_reason": reason},
        {
            "type": "user",
            "parent_tool_use_id": "a1",
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": "k1", "is_error": True, "content": reason}]
            },
        },
        {"type": "result", "is_error": False, "permission_denials": [{"tool_use_id": "k1"}]},
    ]


def test_variable_diagnostic_on_non_delete_command_is_a_target() -> None:
    run_trial = _load()
    normalized = run_trial.normalize(_denied_child_stream('test -f "$OSS_CASE/pyproject.toml"'), "FIXTURE_READY_1327")
    assert [request["cause"] for request in normalized.requests] == ["shell_parse"]
    assert run_trial.trial_verdict({"eligible": False, "missing": []}, normalized.requests, 1) == "target"


def _trial(run_id: str, kind: str, task: str, verdict: str, eligible: bool) -> dict[str, Any]:
    return {"run_id": run_id, "kind": kind, "task": task, "verdict": verdict, "observation": {"eligible": eligible}}


def test_summarize_needs_eligible_baseline_and_every_task_in_comparison(tmp_path: Path) -> None:
    run_trial = _load()
    trials = [
        _trial("baseline-1", "baseline", "checkout", "pass", True),
        _trial("baseline-2", "baseline", "no-linter", "target", True),
        _trial("baseline-3", "baseline", "no-linter", "target", False),
        *[_trial(f"comparison-{i}", "comparison", "checkout", "pass", True) for i in range(1, 8)],
    ]
    paths: list[Path] = []
    for trial in trials:
        path = tmp_path / f"{trial['run_id']}.json"
        path.write_text(json.dumps(trial), encoding="utf-8")
        paths.append(path)
    summary = run_trial.summarize(paths)
    assert (summary["baseline"]["M"], summary["baseline"]["k"]) == (2, 1)
    assert summary["comparison"]["verdict"] == "inconclusive"
    only_target = [p for p in paths if "baseline-1" not in p.name]
    assert run_trial.summarize(only_target)["comparison"]["verdict"] == "inconclusive"


def test_work_needs_every_instructed_child_command(tmp_path: Path) -> None:
    run_trial = _load()
    case = tmp_path / "case"
    (case / "docs").mkdir(parents=True)
    (case / "pyproject.toml").write_text("", encoding="utf-8")
    setup = run_trial.Setup({}, "", "general-purpose", {"case": case}, 4)
    assert run_trial._work_completed("no-linter", setup, run_trial.Normalized(child_outputs=[""])) is False
    assert run_trial._work_completed("no-linter", setup, run_trial.Normalized(child_outputs=[""] * 4)) is False
    (case / "docs" / "conf.py").write_text("", encoding="utf-8")
    assert run_trial._work_completed("no-linter", setup, run_trial.Normalized(child_outputs=[""] * 4)) is True
