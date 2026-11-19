"""ランチャー起動セッションで、runner の agent が使う key だけが子プロセスに届くこと。"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WRAPPER = ROOT / "tools/agent_runner/with_keys.py"


def test_wrapper_fills_only_listed_names(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    # 関数の中の展開を含む行は読み飛ばし、export された literal だけを補う。
    (home / ".zshrc").write_text(
        'fake_launcher() {\n  OLLAMA_API_KEY="${OLLAMA_API_KEY-}"\n}\n'
        'export OLLAMA_API_KEY="fake-ollama-value"\n'
        'export MESHY_API_KEY="fake-meshy-value"\n'
    )
    # 廃止された旧設定ファイルがあっても読まない。
    legacy_dir = home / ".config/agent-runner"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "keys.env").write_text("OPENCODE_GO_API_KEY=fake-keys-env-value\n")
    # 雛形の claude-code_ollama_* が OLLAMA_API_KEY を env に持つ。
    child = "import json, os; print(json.dumps(dict(os.environ)))"
    completed = subprocess.run(
        [sys.executable, str(WRAPPER), "--", sys.executable, "-c", child],
        env={"HOME": str(home), "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    environment = json.loads(completed.stdout)
    assert environment["OLLAMA_API_KEY"] == "fake-ollama-value"
    # どの agent の env にも無い名前は、読み元にあっても子に渡さない。
    assert "MESHY_API_KEY" not in environment
    # 廃止された旧ファイルの値は、agent の env にある名前でも子に渡さない。
    assert "OPENCODE_GO_API_KEY" not in environment
    # stderr には補った名前と読み元だけを出し、値は出さない。
    assert "fake-ollama-value" not in completed.stderr
    assert "fake-keys-env-value" not in completed.stderr
