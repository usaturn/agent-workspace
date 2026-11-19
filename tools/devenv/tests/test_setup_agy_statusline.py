"""scripts/setup_agy_statusline.py が agy の settings.json を失わせないことを、一時 HOME で実行して確かめる。

agy の settings.json には、agy 自身が書いた設定（trustedWorkspaces など）が入っている。
ほかのキーを落としたり、壊れたファイルを上書きしたりしても、エラーにならずに設定だけが消える。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "setup_agy_statusline.py"


def run_setup(home: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        env={**os.environ, "HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )


def test_keeps_other_settings_keys(tmp_path: Path) -> None:
    settings_path = tmp_path / ".gemini" / "antigravity-cli" / "settings.json"
    settings_path.parent.mkdir(parents=True)
    others = {
        "model": "Gemini 4 Hydrogen (Medium)",
        "trustedWorkspaces": ["/workspaces/agent-workspace", "/workspaces/作業"],
        "gcp": {"project": "example", "location": "global"},
    }
    settings_path.write_text(
        json.dumps({**others, "statusLine": {"type": "", "command": "", "enabled": True}}, ensure_ascii=False),
        encoding="utf-8",
    )

    result = run_setup(tmp_path)

    assert result.returncode == 0, result.stderr
    after = json.loads(settings_path.read_text(encoding="utf-8"))
    assert {key: value for key, value in after.items() if key != "statusLine"} == others


def test_broken_settings_is_left_untouched(tmp_path: Path) -> None:
    agy_dir = tmp_path / ".gemini" / "antigravity-cli"
    agy_dir.mkdir(parents=True)
    settings_path = agy_dir / "settings.json"
    broken = b'{"model": "Gemini 4 Hydrogen (Medium)",\n'
    settings_path.write_bytes(broken)

    result = run_setup(tmp_path)

    assert result.returncode == 1
    assert settings_path.read_bytes() == broken
    assert list(agy_dir.iterdir()) == [settings_path]
