"""setup が文字列の ~ の PI_CODING_AGENT_DIR で cwd に資格情報を書かないことを確かめる（#1134）。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SETUP = ROOT / "scripts" / "setup_pi_opencode_go.zsh"


# Break caught: the setup keeps "~/.pi/agent" as a cwd-relative path, writes the API
# key to ./~/.pi/agent/auth.json (not ignored by git) and still exits 0.
def test_setup_writes_credential_under_home_not_cwd(tmp_path: Path) -> None:
    home = tmp_path / "home"
    cwd = tmp_path / "cwd"
    bin_dir = tmp_path / "bin"
    for directory in (home, cwd, bin_dir):
        directory.mkdir()
    fake_pi = bin_dir / "pi"
    # --list-models <model> には「opencode-go <model>」を返す（モデル名の一覧をテストに写さない）。
    fake_pi.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "args = sys.argv[1:]\n"
        "if args[:1] == ['--list-models'] and len(args) > 1:\n"
        "    print('opencode-go', args[1])\n"
    )
    fake_pi.chmod(0o755)
    env = {
        "HOME": str(home),
        "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "PI_CODING_AGENT_DIR": "~/.pi/agent",
        "OPENCODE_API_KEY": "synthetic-opencode-key",
    }
    result = subprocess.run(
        ["zsh", str(SETUP)], cwd=cwd, env=env, capture_output=True, text=True, timeout=120, check=False
    )
    assert result.returncode == 0, result.stderr
    assert list(cwd.iterdir()) == []
    agent = home / ".pi" / "agent"
    assert "synthetic-opencode-key" in (agent / "auth.json").read_text()
    assert (agent / "models.json").is_file()
