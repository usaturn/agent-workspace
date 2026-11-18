"""Machine CLI behavior without invoking any installed agent runtime."""

import json
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from tools.agent_runner import cli, hooks
from tools.agent_runner.models import BatchResult, Config

pytest_plugins = ("tools.test_support.plugin",)
# Only fake agents are launched here; drop AGENT_RUNNER_DEPTH inside each test so a runner agent can run them
pytestmark = pytest.mark.usefixtures("outside_runner")

_TEMPLATE = """schema_version = 1
[agents.a]
runtime = "pi"
command = ["never-invoke-this-command"]
model = "model-a"
[agents.b]
runtime = "codex"
command = ["never-invoke-this-command"]
model = "model-b"
[roles.inspect]
writes = false
deadline_seconds = 5
result_shape = "json"
[workflows.audit.assignments.inspect]
agents = ["a"]
fallback = ["b"]
"""


@pytest.fixture
def template(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("AGENT_RUNNER_CONFIG", str(tmp_path / "absent-personal.toml"))
    path = tmp_path / "template.toml"
    path.write_text(_TEMPLATE)
    return path


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "--allow-empty",
            "-qm",
            "fixture",
        ],
        check=True,
        capture_output=True,
    )
    return repo


def document(output: str) -> dict[str, object]:
    return cast(dict[str, object], json.loads(output))


def test_explicit_missing_and_auto_broken_personal_are_errors(
    template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert cli.main(["--template", str(template), "--config", str(tmp_path / "missing"), "check"]) == 2
    broken = tmp_path / "broken"
    broken.symlink_to(tmp_path / "missing")
    monkeypatch.setenv("AGENT_RUNNER_CONFIG", str(broken))
    assert cli.main(["--template", str(template), "list"]) == 2


def test_partial_success_run_exits_with_one(template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("task")
    artifact = tmp_path / "new-run"

    def fake_run(config: Config, workflow: str, text: str, repository: Path, **kwargs: object) -> BatchResult:
        artifact.mkdir()
        return BatchResult(
            run_id="test-run",
            state="partial_success",
            assignments={"inspect": ["a"]},
            results=[],
            outside_changes=[],
            elapsed_seconds=0.0,
            artifact_dir=artifact,
        )

    monkeypatch.setattr(cli, "run_workflow", fake_run)
    code = cli.main(
        [
            "--template",
            str(template),
            "run",
            "--workflow",
            "audit",
            "--repository",
            str(tmp_path),
            "--prompt-file",
            str(prompt),
            "--output-dir",
            str(artifact),
        ]
    )
    assert code == 1


def test_cli_overlay_assignment_priority_preserves_fallback(
    template: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    personal = tmp_path / "personal.toml"
    personal.write_text('[workflows.audit.assignments.inspect]\nagents = ["b"]\nfallback = ["a"]\n')
    prompt = tmp_path / "prompt"
    prompt.write_text("task")
    seen: list[list[str]] = []

    def fake_run(config: Config, workflow: str, text: str, repository: Path, **kwargs: object) -> BatchResult:
        assignment = config.workflows[workflow].assignments["inspect"]
        seen.append(assignment.agents)
        assert assignment.fallback == ["a"]
        artifact = tmp_path / f"run-{len(seen)}"
        artifact.mkdir()
        return BatchResult(
            run_id=f"run-{len(seen)}",
            state="self",
            assignments={"inspect": assignment.agents},
            results=[],
            outside_changes=[],
            elapsed_seconds=0.0,
            artifact_dir=artifact,
        )

    monkeypatch.setattr(cli, "run_workflow", fake_run)
    base = [
        "--template",
        str(template),
        "--config",
        str(personal),
        "run",
        "--workflow",
        "audit",
        "--repository",
        str(tmp_path),
        "--prompt-file",
        str(prompt),
    ]
    assert cli.main(base) == 0
    assert cli.main([*base, "--assign", "inspect=self"]) == 0
    assert seen == [["b"], ["self"]]
    assert len(capsys.readouterr().out.splitlines()) == 2


# --- after_run（Issue #601） ---------------------------------------------------------------------------------------


def add_after_run(template: Path, *commands: list[str]) -> None:
    template.write_text(template.read_text() + "[workflows.audit]\nafter_run = " + json.dumps(list(commands)) + "\n")


def run_audit(template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[int, Path]:
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("task")
    artifact = tmp_path / "new-run"

    def fake_run(config: Config, workflow: str, text: str, repository: Path, **kwargs: object) -> BatchResult:
        artifact.mkdir()
        return BatchResult(
            run_id="test-run",
            state="success",
            assignments={"inspect": ["a"]},
            results=[],
            outside_changes=[],
            elapsed_seconds=0.0,
            artifact_dir=artifact,
        )

    monkeypatch.setattr(cli, "run_workflow", fake_run)
    argv = ["--template", str(template), "run", "--workflow", "audit", "--repository", str(tmp_path)]
    code = cli.main([*argv, "--prompt-file", str(prompt), "--output-dir", str(artifact)])
    return code, artifact


def test_failed_after_run_hook_is_not_reported_as_success(
    template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    add_after_run(template, [sys.executable, "-c", "raise SystemExit(3)"])
    code, _artifact = run_audit(template, tmp_path, monkeypatch)
    assert code == 0
    reports = cast(list[dict[str, object]], document(capsys.readouterr().out)["after_run"])
    assert reports[0]["state"] != "success"


def test_after_run_timeout_is_reported_without_changing_the_exit_code(
    template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(hooks, "AFTER_RUN_DEADLINE_SECONDS", 0.5)
    add_after_run(template, [sys.executable, "-c", "import time; time.sleep(30)"])
    code, _artifact = run_audit(template, tmp_path, monkeypatch)
    assert code == 0
    report = cast(list[dict[str, object]], document(capsys.readouterr().out)["after_run"])[0]
    assert report["state"] == "timed_out" and report["stop_confirmed"] is True


_REFUSED_ONLY = (
    "import sys\n"
    "from tools.agent_runner.config import ConfigError, check_depth\n"
    "try:\n"
    "    check_depth()\n"
    "except ConfigError:\n"
    "    sys.exit(0)\n"
    "sys.exit(3)\n"
)


def test_after_run_cannot_start_a_nested_runner(
    template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The hook exits 0 only when the runner would refuse to start.
    add_after_run(template, [sys.executable, "-c", _REFUSED_ONLY])
    code, _artifact = run_audit(template, tmp_path, monkeypatch)
    assert code == 0
    report = cast(list[dict[str, object]], document(capsys.readouterr().out)["after_run"])[0]
    assert report["state"] == "success"
