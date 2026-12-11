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
def template(tmp_path: Path) -> Path:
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


def test_run_ignores_retired_personal_configs(template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    retired = (
        "[roles.inspect]\n"
        "deadline_seconds = 999\n"
        "[workflows.audit.assignments.inspect]\n"
        'agents = ["b"]\n'
        "fallback = []\n"
    )
    home = tmp_path / "home"
    xdg = tmp_path / "xdg"
    explicit = tmp_path / "explicit.toml"
    for path in (
        home / ".config/agent-runner/config.toml",
        xdg / "agent-runner/config.toml",
        explicit,
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(retired)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setenv("AGENT_RUNNER_CONFIG", str(explicit))

    prompt = tmp_path / "prompt.txt"
    prompt.write_text("task")
    artifact = tmp_path / "new-run"
    seen: list[Config] = []

    def fake_run(config: Config, workflow: str, text: str, repository: Path, **kwargs: object) -> BatchResult:
        seen.append(config)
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
    assert code == 0
    assert len(seen) == 1
    config = seen[0]
    assert config.roles["inspect"].deadline_seconds == 5
    assert config.workflows["audit"].assignments["inspect"].agents == ["a"]
    assert config.workflows["audit"].assignments["inspect"].fallback == ["b"]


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


def test_cli_assignment_override_preserves_template_fallback(
    template: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    prompt = tmp_path / "prompt"
    prompt.write_text("task")
    seen: list[list[str]] = []

    def fake_run(config: Config, workflow: str, text: str, repository: Path, **kwargs: object) -> BatchResult:
        assignment = config.workflows[workflow].assignments["inspect"]
        seen.append(assignment.agents)
        assert assignment.fallback == ["b"]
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
        "run",
        "--workflow",
        "audit",
        "--repository",
        str(tmp_path),
        "--prompt-file",
        str(prompt),
    ]
    assert cli.main([*base, "--assign", "inspect=self"]) == 0
    assert cli.main(base) == 0
    assert seen == [["self"], ["a"]]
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
