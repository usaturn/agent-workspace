"""Runner/process integration for DSH using real disposable repositories."""

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner import environ, runner
from tools.agent_runner.config import ConfigError, check_depth
from tools.agent_runner.models import Agent, Assignment, Config, Role, Workflow
from tools.agent_runner.process import ProcessResult
from tools.agent_runner.runner import run_workflow
from tools.test_support.repos import create_workspace

pytest_plugins = ("tools.test_support.plugin",)
# Only fake agents are launched here; drop AGENT_RUNNER_DEPTH inside each test so a runner agent can run them
pytestmark = pytest.mark.usefixtures("outside_runner")

FAKE = Path(__file__).with_name("fake_cli.py")


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    return create_workspace(tmp_path / "workspace", projects=()).root


@pytest.fixture
def ambient_tmp(tmp_path: Path) -> Path:
    path = tmp_path / "ambient-tmp"
    path.mkdir()
    return path


@pytest.fixture
def config(monkeypatch: pytest.MonkeyPatch, ambient_tmp: Path) -> Config:
    # An allowlisted ambient TMPDIR must not receive the runtime's temporary files.
    monkeypatch.setattr(
        environ,
        "_literal",
        {"COMMANDCODE_API_KEY": "private-test-credential", "PATH": os.defpath, "TMPDIR": str(ambient_tmp)},
    )
    return Config(
        agents={
            "a": Agent(
                runtime="dsh",
                command=[sys.executable, str(FAKE), "success"],
                model="fixture-model",
                provider="commandcode",
                env=["COMMANDCODE_API_KEY", "TMPDIR"],
            )
        },
        roles={"inspect": Role(writes=False, deadline_seconds=15.0, result_shape="json")},
        workflows={"test": Workflow(assignments={"inspect": Assignment(agents=["a"])})},
    )


def test_real_process_state_and_stdin(
    config: Config, repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompt = "一行目\n二行目 ☃\n"
    result = run_workflow(config, "test", prompt, repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.state == "success"
    assert attempt.exit_code == 0
    assert attempt.stop_confirmed
    assert attempt.work_dir is not None
    assert attempt.request_path is not None
    capture = json.loads((attempt.request_path.parent / "dsh" / "state" / "capture.json").read_text())
    assert capture["prompt"].endswith(prompt)
    # A child must not be able to start a nested runner.
    monkeypatch.setenv("AGENT_RUNNER_DEPTH", capture["depth"])
    with pytest.raises(ConfigError):
        check_depth()
    assert Path(capture["home"]).is_relative_to(attempt.request_path.parent)
    assert Path(capture["tmpdir"]).is_relative_to(attempt.request_path.parent / "dsh")
    assert capture["parent_model"] is None
    assert isinstance(attempt.payload, dict)
    assert "private-test-credential" not in json.dumps(attempt.payload)


def test_explicit_provider_key_is_used_without_ambient_credentials(
    config: Config, repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(environ, "_literal", {"PATH": os.defpath})
    result = run_workflow(
        config,
        "test",
        "respond",
        repository,
        output_dir=tmp_path / "run",
        environment={"COMMANDCODE_API_KEY": "explicit-test-credential"},
    )
    assert result.state == "success"
    attempt = result.results[0].attempts[0]
    assert isinstance(attempt.payload, dict) and attempt.payload["secret"]
    assert "explicit-test-credential" not in result.model_dump_json()


def test_home_tool_caches_are_disposed_without_following_links(
    config: Config, repository: Path, tmp_path: Path
) -> None:
    config.agents["a"].command[-1] = "home-cache"
    result = run_workflow(config, "test", "respond", repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.state == "success" and attempt.stop_confirmed
    assert attempt.sensitive_paths == []
    assert attempt.request_path is not None and attempt.work_dir is not None
    root = attempt.request_path.parent / "dsh"
    assert not os.path.lexists(root / "home")  # links, FIFO, secrets and caches are not retained
    assert (root / "state" / "capture.json").is_file()
    assert (attempt.work_dir / "README.md").read_text() == "# fixture workspace\n"
    assert Path(sys.executable).exists()


def test_large_tmpdir_spill_is_kept_in_runtime_tree_and_redacted(
    config: Config, repository: Path, tmp_path: Path, ambient_tmp: Path
) -> None:
    config.agents["a"].command[-1] = "spill"
    result = run_workflow(config, "test", "respond", repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.state == "success" and attempt.sensitive_paths == []
    assert attempt.request_path is not None
    root = attempt.request_path.parent / "dsh"
    capture = json.loads((root / "state" / "capture.json").read_text())
    spill = Path(capture["spill"])
    assert spill.is_relative_to(root / "tmp")
    content = spill.read_text()
    assert len(content) > 70000
    assert "private-test-credential" not in content
    assert list(ambient_tmp.iterdir()) == []


def test_unsafe_runtime_files_are_reported_not_followed(config: Config, repository: Path, tmp_path: Path) -> None:
    config.agents["a"].command[-1] = "symlink"
    result = run_workflow(config, "test", "respond", repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.state == "response_failed"
    assert attempt.stop_confirmed
    assert attempt.sensitive_paths
    assert attempt.work_dir is not None and attempt.request_path is not None
    assert (attempt.work_dir / "README.md").read_text() == "# fixture workspace\n"
    # Retained records keep the strict policy: links and FIFOs are reported, never removed.
    managed = attempt.request_path.parent / "dsh" / "state"
    assert all(path.is_relative_to(managed) for path in attempt.sensitive_paths)
    assert os.path.lexists(attempt.sensitive_paths[0])
    assert attempt.sensitive_paths[0].is_symlink()


def test_scratch_links_and_fifos_are_unlinked_not_followed(config: Config, repository: Path, tmp_path: Path) -> None:
    config.agents["a"].command[-1] = "tmp-symlink"
    result = run_workflow(config, "test", "respond", repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.state == "success" and attempt.stop_confirmed
    assert attempt.sensitive_paths == []
    assert attempt.work_dir is not None and attempt.request_path is not None
    assert not os.path.lexists(attempt.request_path.parent / "dsh" / "tmp" / "foreign-link")
    assert (attempt.work_dir / "README.md").read_text() == "# fixture workspace\n"


def test_real_pytest_scratch_is_accepted(config: Config, repository: Path, tmp_path: Path) -> None:
    config.agents["a"].command[-1] = "pytest-fixtures"
    result = run_workflow(config, "test", "respond", repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.request_path is not None and attempt.work_dir is not None
    root = attempt.request_path.parent / "dsh"
    capture = json.loads((root / "state" / "capture.json").read_text())
    assert capture["pytest"]["exit"] == 0 and "1 passed" in capture["pytest"]["summary"][0]
    assert attempt.state == "success" and attempt.stop_confirmed
    assert attempt.sensitive_paths == []
    assert result.outside_changes == []
    leftovers = [
        path for path in (root / "tmp").rglob("*") if path.is_symlink() or not (path.is_dir() or path.is_file())
    ]
    assert leftovers == []
    # Regular files written by the test stay for diagnosis.
    assert [path.read_text() for path in (root / "tmp").rglob("clean.txt")] == ["synthetic clean fixture\n"]
    assert (attempt.work_dir / "README.md").read_text() == "# fixture workspace\n"
    # outside-dir pointed at the checkout; its own link was not reached through it.
    assert (attempt.work_dir / "sentinel-link").is_symlink()


@pytest.mark.parametrize("mode,replaced", [("home-link", "dsh/home"), ("root-link", "dsh"), ("tmp-link", "dsh/tmp")])
def test_replaced_home_or_root_link_is_reported_and_target_kept(
    config: Config, repository: Path, tmp_path: Path, mode: str, replaced: str
) -> None:
    config.agents["a"].command[-1] = mode
    result = run_workflow(config, "test", "respond", repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.state == "response_failed" and attempt.stop_confirmed
    assert attempt.request_path is not None and attempt.work_dir is not None
    link = attempt.request_path.parent / replaced
    assert link in attempt.sensitive_paths and link.is_symlink()
    assert (attempt.work_dir / "README.md").read_text() == "# fixture workspace\n"
    assert (attempt.work_dir / ".git").exists()
    if mode == "root-link":
        assert (attempt.work_dir / "home" / "keep.txt").read_text() == "keep\n"
    # Links behind a replaced root or TMPDIR are outside the scratch and stay.
    target = {"root-link": "tmp", "tmp-link": "scratch"}.get(mode)
    if target is not None:
        assert (attempt.work_dir / target / "keep-link").is_symlink()


def test_home_removal_failure_is_reported_not_success(
    config: Config, repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = shutil.rmtree

    def failing(path: Any, *, dir_fd: int | None = None) -> None:
        if Path(path).name == "home":
            raise PermissionError("injected removal failure")
        original(path, dir_fd=dir_fd)

    monkeypatch.setattr(shutil, "rmtree", failing)
    result = run_workflow(config, "test", "respond", repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.state == "response_failed" and attempt.stop_confirmed
    assert attempt.request_path is not None
    home = attempt.request_path.parent / "dsh" / "home"
    assert home in attempt.sensitive_paths
    # A HOME that could not be disposed is still strictly redacted, not skipped.
    assert "private-test-credential" not in (home / ".netrc").read_text()


def test_unconfirmed_stop_reports_runtime_root(
    config: Config, repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unconfirmed(*args: Any, **kwargs: Any) -> ProcessResult:
        (Path(kwargs["env"]["TMPDIR"]) / "live-link").symlink_to(kwargs["cwd"] / "README.md")
        return ProcessResult(None, 0, False, 0.0)

    monkeypatch.setattr(runner, "execute", unconfirmed)
    result = run_workflow(config, "test", "respond", repository, output_dir=tmp_path / "run")
    attempt = result.results[0].attempts[0]
    assert attempt.state == "response_failed" and not attempt.stop_confirmed
    assert attempt.request_path is not None
    root = attempt.request_path.parent / "dsh"
    assert root in attempt.sensitive_paths
    # Without stop evidence a live writer may still use HOME and TMPDIR; neither is removed nor read.
    assert (root / "home").is_dir()
    assert (root / "tmp" / "live-link").is_symlink()
