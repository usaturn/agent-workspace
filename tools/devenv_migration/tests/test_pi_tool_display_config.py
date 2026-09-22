"""The Pi setup keeps distillation while restoring built-in Bash ownership."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SETUP_SCRIPT = ROOT / "scripts/setup_pi_tool_display.py"
INSTALL_SCRIPT = ROOT / ".devcontainer/install_beforehand.bash"


def _run_setup(agent_dir: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(agent_dir)
    return subprocess.run(
        [sys.executable, str(SETUP_SCRIPT)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_creates_only_bash_override_when_config_is_missing(tmp_path: Path) -> None:
    agent_dir = tmp_path / "custom-pi-agent"

    result = _run_setup(agent_dir)

    assert result.returncode == 0, result.stderr
    config_path = agent_dir / "extensions/pi-tool-display/config.json"
    assert json.loads(config_path.read_text()) == {"registerToolOverrides": {"bash": False}}


def test_preserves_existing_tool_display_preferences(tmp_path: Path) -> None:
    agent_dir = tmp_path / "agent"
    config_path = agent_dir / "extensions/pi-tool-display/config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        json.dumps(
            {
                "enabled": True,
                "bashOutputMode": "preview",
                "registerToolOverrides": {"bash": True, "read": False},
                "customPreference": {"nested": "keep"},
            }
        )
    )

    result = _run_setup(agent_dir)

    assert result.returncode == 0, result.stderr
    assert json.loads(config_path.read_text()) == {
        "enabled": True,
        "bashOutputMode": "preview",
        "registerToolOverrides": {"bash": False, "read": False},
        "customPreference": {"nested": "keep"},
    }


def test_rejects_invalid_json_without_overwriting_it(tmp_path: Path) -> None:
    agent_dir = tmp_path / "agent"
    config_path = agent_dir / "extensions/pi-tool-display/config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text('{"registerToolOverrides":')

    result = _run_setup(agent_dir)

    assert result.returncode != 0
    assert "Invalid" in result.stderr
    assert config_path.read_text() == '{"registerToolOverrides":'


def test_rejects_nonstandard_json_numbers_without_overwriting_them(tmp_path: Path) -> None:
    agent_dir = tmp_path / "agent"
    config_path = agent_dir / "extensions/pi-tool-display/config.json"
    config_path.parent.mkdir(parents=True)
    original = '{"previewLines":NaN,"registerToolOverrides":{"bash":true}}\n'
    config_path.write_text(original)

    result = _run_setup(agent_dir)

    assert result.returncode != 0
    assert "Invalid JSON" in result.stderr
    assert config_path.read_text() == original


def test_does_not_rewrite_config_when_bash_is_already_disabled(tmp_path: Path) -> None:
    agent_dir = tmp_path / "agent"
    config_path = agent_dir / "extensions/pi-tool-display/config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text('{"registerToolOverrides":{"bash":false}}\n')
    os.utime(config_path, (1_700_000_000, 1_700_000_000))
    original_stat = config_path.stat()

    result = _run_setup(agent_dir)

    assert result.returncode == 0, result.stderr
    assert config_path.read_text() == '{"registerToolOverrides":{"bash":false}}\n'
    assert config_path.stat().st_mtime_ns == original_stat.st_mtime_ns


def test_keeps_symlinked_user_config_in_place(tmp_path: Path) -> None:
    agent_dir = tmp_path / "agent"
    config_path = agent_dir / "extensions/pi-tool-display/config.json"
    config_path.parent.mkdir(parents=True)
    target_path = tmp_path / "dotfiles/tool-display.json"
    target_path.parent.mkdir()
    target_path.write_text('{"registerToolOverrides":{"bash":true}}\n')
    config_path.symlink_to(target_path)

    result = _run_setup(agent_dir)

    assert result.returncode == 0, result.stderr
    assert config_path.is_symlink()
    assert json.loads(target_path.read_text()) == {"registerToolOverrides": {"bash": False}}


def _run_pi_install_step(agent_dir: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    script = INSTALL_SCRIPT.read_text()
    install_step = script.split('step "Installing the pi extensions"\n', 1)[1].split(
        '\nstep "Placing ~/.pi/agent/models.json"', 1
    )[0]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_pi = bin_dir / "pi"
    fake_pi.write_text("#!/bin/sh\nexit 0\n")
    fake_pi.chmod(0o755)
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(agent_dir)
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    return subprocess.run(
        ["bash", "-c", 'fail() { echo "$*" >&2; exit 1; }\n' + install_step],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_pi_install_step_disables_bash_override(tmp_path: Path) -> None:
    agent_dir = tmp_path / "agent"

    result = _run_pi_install_step(agent_dir, tmp_path)

    assert result.returncode == 0, result.stderr
    config_path = agent_dir / "extensions/pi-tool-display/config.json"
    assert json.loads(config_path.read_text()) == {"registerToolOverrides": {"bash": False}}


def test_pi_install_step_reports_invalid_config(tmp_path: Path) -> None:
    agent_dir = tmp_path / "agent"
    config_path = agent_dir / "extensions/pi-tool-display/config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("invalid JSON")

    result = _run_pi_install_step(agent_dir, tmp_path)

    assert result.returncode != 0
    assert "Invalid JSON" in result.stderr
    assert config_path.read_text() == "invalid JSON"
