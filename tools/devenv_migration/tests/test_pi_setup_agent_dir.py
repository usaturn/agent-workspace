"""Pi の OpenCode Go セットアップで、認証情報の保存先とモデルの取り違えを検査する。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SETUP = ROOT / "scripts" / "setup_pi_opencode_go.zsh"


def _run_setup(tmp_path: Path, *, other_provider_only: str = "") -> subprocess.CompletedProcess[str]:
    home = tmp_path / "home"
    cwd = tmp_path / "cwd"
    bin_dir = tmp_path / "bin"
    for directory in (home, cwd, bin_dir):
        directory.mkdir()
    fake_pi = bin_dir / "pi"
    fake_pi.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "args = sys.argv[1:]\n"
        "if args[:1] == ['--list-models'] and len(args) > 1:\n"
        f"    provider = 'opencode' if args[1] == {other_provider_only!r} else 'opencode-go'\n"
        "    print(provider, args[1])\n"
    )
    fake_pi.chmod(0o755)
    env = {
        "HOME": str(home),
        "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "PI_CODING_AGENT_DIR": "~/.pi/agent",
        "OPENCODE_API_KEY": "synthetic-opencode-key",
    }
    return subprocess.run(
        ["zsh", str(SETUP)], cwd=cwd, env=env, capture_output=True, text=True, timeout=120, check=False
    )


# Break caught: the setup keeps "~/.pi/agent" as a cwd-relative path, writes the API
# key to ./~/.pi/agent/auth.json (not ignored by git) and still exits 0.
def test_setup_writes_credential_under_home_not_cwd(tmp_path: Path) -> None:
    result = _run_setup(tmp_path)
    home = tmp_path / "home"
    cwd = tmp_path / "cwd"
    assert result.returncode == 0, result.stderr
    assert list(cwd.iterdir()) == []
    agent = home / ".pi" / "agent"
    assert "synthetic-opencode-key" in (agent / "auth.json").read_text()
    assert (agent / "models.json").is_file()


def test_setup_rejects_same_model_only_on_another_provider(tmp_path: Path) -> None:
    config = json.loads((ROOT / ".devcontainer/pi-superagents/pigok.json").read_text())
    model = config["superagents"]["modelTiers"]["balanced"]["model"].split("/", 1)[1]
    result = _run_setup(tmp_path, other_provider_only=model)
    assert result.returncode != 0
