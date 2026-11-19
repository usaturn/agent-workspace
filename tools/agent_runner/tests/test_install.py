"""Test removal of retired agent-runner personal files in a temporary HOME."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def run_remove(
    home: Path,
    *,
    xdg: str | None = None,
    agent_runner_config: str | None = None,
    path: str | None = None,
) -> subprocess.CompletedProcess[str]:
    source = (ROOT / ".devcontainer/install_beforehand.bash").read_text()
    start = source.index("remove_retired_agent_runner_files() {")
    function = source[start : source.index("\n}\n", start) + 3]
    env = {**os.environ, "HOME": str(home)}
    if xdg is None:
        env.pop("XDG_CONFIG_HOME", None)
    else:
        env["XDG_CONFIG_HOME"] = xdg
    if agent_runner_config is None:
        env.pop("AGENT_RUNNER_CONFIG", None)
    else:
        env["AGENT_RUNNER_CONFIG"] = agent_runner_config
    if path is not None:
        env["PATH"] = path
    return subprocess.run(
        ["bash", "-c", function + "\nremove_retired_agent_runner_files"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_removes_retired_files_under_an_absolute_xdg_config_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    xdg = tmp_path / "xdg"
    agent_runner_dir = xdg / "agent-runner"
    agent_runner_dir.mkdir(parents=True)
    config_toml = agent_runner_dir / "config.toml"
    keys_env = agent_runner_dir / "keys.env"
    config_toml.write_text("retired config")
    keys_env.write_text("KEY=value\n")

    outside = tmp_path / "outside"
    outside.mkdir()
    personal_toml = outside / "personal.toml"
    personal_toml.write_text("sentinel")

    result = run_remove(home, xdg=str(xdg), agent_runner_config=str(personal_toml))

    assert result.returncode == 0, result.stderr
    assert not os.path.lexists(config_toml)
    assert not os.path.lexists(keys_env)
    assert agent_runner_dir.is_dir()
    assert personal_toml.read_text() == "sentinel"


def test_refuses_a_symlinked_agent_runner_directory(tmp_path: Path) -> None:
    home = tmp_path / "home"
    config_dir = home / ".config"
    config_dir.mkdir(parents=True)

    other_tool = tmp_path / "other-tool"
    other_tool.mkdir()
    other_config = other_tool / "config.toml"
    other_keys = other_tool / "keys.env"
    other_config.write_text("sentinel")
    other_keys.write_text("sentinel")

    agent_runner_link = config_dir / "agent-runner"
    agent_runner_link.symlink_to(other_tool)

    result = run_remove(home)

    assert result.returncode != 0
    assert other_config.read_text() == "sentinel"
    assert other_keys.read_text() == "sentinel"
    assert agent_runner_link.is_symlink()


def test_refuses_a_directory_named_like_a_retired_file(tmp_path: Path) -> None:
    home = tmp_path / "home"
    config_dir = home / ".config/agent-runner/config.toml"
    config_dir.mkdir(parents=True)
    inner = config_dir / "inner"
    inner.write_text("keep")

    result = run_remove(home)

    assert result.returncode != 0
    assert inner.is_file()


def test_fails_when_rm_fails(tmp_path: Path) -> None:
    home = tmp_path / "home"
    agent_runner_dir = home / ".config/agent-runner"
    agent_runner_dir.mkdir(parents=True)
    config_toml = agent_runner_dir / "config.toml"
    config_toml.write_text("retired")

    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    fake_rm = fake_bin / "rm"
    fake_rm.write_text("#!/bin/sh\nexit 1\n")
    fake_rm.chmod(0o755)

    result = run_remove(home, path=f"{fake_bin}:{os.environ['PATH']}")

    assert result.returncode != 0
    assert config_toml.is_file()
