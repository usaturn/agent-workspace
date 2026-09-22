from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "current_pi_model.py"

SELECTED_PROVIDER = "commandcode"
SELECTED_MODEL = "deepseek/deepseek-v4.1-flash"
OBSERVED_AT = "2026-09-22T12:31:00.000Z"
SELECTED_AT = "2026-09-22T12:30:49.981Z"


def load_script() -> Any:
    """Load the CLI module the way the repository loads sibling skill scripts."""
    spec = importlib.util.spec_from_file_location("current_pi_model", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cli = load_script()


def project_dir(tmp_path: Path) -> str:
    """Create the directory whose sessions are searched and return its resolved path."""
    path = tmp_path / "project"
    path.mkdir(parents=True, exist_ok=True)
    return str(path.resolve())


def write_session(
    path: Path,
    *,
    cwd: str,
    provider: str = SELECTED_PROVIDER,
    model: str = SELECTED_MODEL,
    selected_at: str = SELECTED_AT,
    reasoning: str | None = "max",
    observed: tuple[str, str] | None = None,
    observed_at: str = OBSERVED_AT,
    extra: str | None = None,
) -> Path:
    """Write a minimal pi session JSONL and return its path.

    ``observed`` overrides the provider/model of the last assistant message;
    when omitted the last reply is attributed to the selected model.
    """
    observed_provider, observed_model = observed if observed is not None else (provider, model)
    records: list[dict[str, Any]] = [
        {"type": "session", "version": 3, "id": "session-under-test", "timestamp": selected_at, "cwd": cwd},
        {"type": "model_change", "id": "m1", "timestamp": selected_at, "provider": provider, "modelId": model},
    ]
    if reasoning is not None:
        records.append({"type": "thinking_level_change", "id": "t1", "timestamp": selected_at, "level": reasoning})
    records.append(
        {
            "type": "message",
            "id": "a1",
            "timestamp": observed_at,
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "ok"}],
                "api": "openai-completions",
                "provider": observed_provider,
                "model": observed_model,
            },
        }
    )
    if extra is not None:
        records.append(
            {
                "type": "message",
                "id": "a2",
                "timestamp": observed_at,
                "message": {"role": "assistant", "content": [{"type": "toolCall", "name": "bash", "text": extra}]},
            }
        )
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    return path


def run_cli(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    base_env = {"PATH": os.environ.get("PATH", "")}
    if env is not None:
        base_env.update(env)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=base_env,
        check=False,
    )


def test_env_variables_are_the_runtime_statement(tmp_path: Path) -> None:
    result = run_cli(
        ["--session-dir", str(tmp_path / "sessions"), "--cwd", str(tmp_path)],
        env={"PI_PROVIDER": "opencode-go", "PI_MODEL": "muse-spark-1.3-contributor", "PI_REASONING_LEVEL": "high"},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "model: opencode-go/muse-spark-1.3-contributor" in result.stdout
    assert "source: shell-env" in result.stdout
    assert "reasoning: high" in result.stdout


def test_session_file_supplies_selected_and_observed_model(tmp_path: Path) -> None:
    path = write_session(tmp_path / "session.jsonl", cwd=project_dir(tmp_path))
    result = run_cli(["--session-file", str(path), "--json"])
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["provider"] == SELECTED_PROVIDER
    assert payload["model"] == SELECTED_MODEL
    assert payload["source"] == "session-file-explicit"
    assert payload["selected"]["model"] == SELECTED_MODEL
    assert payload["observed"]["model"] == SELECTED_MODEL
    assert payload["reasoning_level"] == "max"
    assert payload["conflicts"] == []


def test_observed_model_that_differs_from_the_selection_is_a_conflict(tmp_path: Path) -> None:
    path = write_session(
        tmp_path / "session.jsonl",
        cwd=project_dir(tmp_path),
        observed=("openai", "gpt-5.1"),
        observed_at="2026-09-22T12:32:00.000Z",
    )
    result = run_cli(["--session-file", str(path), "--json"])
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert any("last assistant reply" in conflict for conflict in payload["conflicts"])


def test_observed_reply_older_than_the_selection_is_only_a_warning(tmp_path: Path) -> None:
    path = write_session(
        tmp_path / "session.jsonl",
        cwd=project_dir(tmp_path),
        observed=("openai", "gpt-5.1"),
        observed_at="2026-09-22T12:00:00.000Z",
    )
    result = run_cli(["--session-file", str(path), "--json"])
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["conflicts"] == []
    assert any("predates the current model selection" in warning for warning in payload["warnings"])


def test_environment_and_session_disagreement_is_a_conflict(tmp_path: Path) -> None:
    path = write_session(tmp_path / "session.jsonl", cwd=project_dir(tmp_path))
    result = run_cli(
        ["--session-file", str(path), "--json"],
        env={"PI_PROVIDER": "openai", "PI_MODEL": "gpt-5.1"},
    )
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["model"] == "gpt-5.1"
    assert payload["source"] == "shell-env"
    assert any("session file selected" in conflict for conflict in payload["conflicts"])


def test_newest_session_is_reported_as_inferred_not_confirmed(tmp_path: Path) -> None:
    project = project_dir(tmp_path)
    sessions = tmp_path / "sessions" / "slug"
    sessions.mkdir(parents=True)
    older = write_session(sessions / "older.jsonl", cwd=project)
    newer = write_session(sessions / "newer.jsonl", cwd=project, model="openai/gpt-5.1")
    now = time.time()
    os.utime(older, (now - 120, now - 120))
    os.utime(newer, (now - 60, now - 60))
    result = run_cli(["--session-dir", str(tmp_path / "sessions"), "--cwd", project, "--json"])
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["source"] == "session-file-inferred"
    assert payload["model"] == "openai/gpt-5.1"
    assert [Path(candidate["file"]).name for candidate in payload["candidates"]] == ["older.jsonl"]


def test_command_line_match_beats_the_newest_session(tmp_path: Path) -> None:
    project = project_dir(tmp_path)
    sessions = tmp_path / "sessions" / "slug"
    sessions.mkdir(parents=True)
    marker = "--self-identify-marker-8f3a1c"
    evidence = write_session(
        sessions / "with-marker.jsonl",
        cwd=project,
        model="commandcode/deepseek/deepseek-v4.1-flash",
        extra=f"bash -lc 'python3 current_pi_model.py {marker}'",
    )
    newer = write_session(sessions / "newer.jsonl", cwd=project, model="openai/gpt-5.1")
    now = time.time()
    os.utime(evidence, (now - 120, now - 120))
    os.utime(newer, (now - 60, now - 60))
    command = " ".join(
        [
            "python3",
            str(SCRIPT),
            "--session-dir",
            str(tmp_path / "sessions"),
            "--cwd",
            project,
            "--json",
        ]
    )
    env = {"PATH": os.environ.get("PATH", "")}
    # Keep bash alive (a trailing `:`) so the command line stays in an ancestor's argv.
    result = subprocess.run(
        ["bash", "-c", f"{command} ; : # {marker}"], capture_output=True, text=True, check=False, env=env
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["source"] == "session-file-self-identified"
    assert Path(payload["session_file"]).name == "with-marker.jsonl"
    assert payload["model"] == "commandcode/deepseek/deepseek-v4.1-flash"


def test_no_candidate_session_is_unresolved(tmp_path: Path) -> None:
    result = run_cli(["--session-dir", str(tmp_path / "sessions"), "--cwd", str(tmp_path), "--json"])
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["model"] is None
    assert payload["source"] == ""


def test_session_that_stopped_hours_ago_is_not_used(tmp_path: Path) -> None:
    project = project_dir(tmp_path)
    sessions = tmp_path / "sessions" / "slug"
    sessions.mkdir(parents=True)
    stale = write_session(sessions / "stale.jsonl", cwd=project)
    old = time.time() - 2 * 24 * 3600
    os.utime(stale, (old, old))
    result = run_cli(["--session-dir", str(tmp_path / "sessions"), "--cwd", project, "--json"])
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["model"] is None
    assert payload["session_file"] is None


def test_text_output_reports_the_session_path_and_id(tmp_path: Path) -> None:
    path = write_session(tmp_path / "session.jsonl", cwd=project_dir(tmp_path))
    result = run_cli(["--session-file", str(path)])
    assert result.returncode == 0, result.stdout + result.stderr
    assert str(path) in result.stdout
    assert "id=session-under-test" in result.stdout


@pytest.mark.parametrize("flag", ["--json", "--session-file", "--session-dir", "--cwd", "--recent-window"])
def test_documented_flags_exist(flag: str) -> None:
    result = run_cli(["--help"])
    assert result.returncode == 0
    assert flag in result.stdout
