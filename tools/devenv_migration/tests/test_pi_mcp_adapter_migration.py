"""組み込み MCP への移行で起きた掃除・事後確認・探索先の不具合を固定する。"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
INSTALL_SCRIPT = ROOT / ".devcontainer/install_beforehand.bash"
# 既定の場所（空の値）と、指定した場所の ~ の展開。どちらかを誤るとマニフェストだけの残存を見逃す。
AGENT_DIR_KINDS = ("empty", "tilde")

# 実 pi のネットワーク・npm 操作だけを置き換える。設定とマニフェストは実ファイルを使う。
FAKE_PI = """\
#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

root = Path(os.environ["FAKE_ROOT"])
agent = Path(os.environ["FAKE_AGENT_DIR"])
settings = agent / "settings.json"
removed = root / "removed"
data = json.loads(settings.read_text(encoding="utf-8-sig"))
packages = data.get("packages", [])
if sys.argv[1:] == ["list"]:
    if removed.exists() and os.environ.get("FAKE_FAIL_RELIST") == "1":
        print("injected pi list failure", file=sys.stderr)
        sys.exit(7)
    print("\\n".join(packages))
    sys.exit(0)
if sys.argv[1:] == ["remove", "npm:pi-mcp-adapter"]:
    removed.touch()
    registered = "npm:pi-mcp-adapter" in packages
    if os.environ.get("FAKE_KEEP_MANIFEST") != "1":
        for name in ("package.json", "package-lock.json"):
            manifest = agent / "npm" / name
            if manifest.exists():
                manifest.write_text("{}\\n")
    if os.environ.get("FAKE_KEEP_REGISTRATION") == "1":
        sys.exit(1)
    data["packages"] = [entry for entry in packages if entry != "npm:pi-mcp-adapter"]
    settings.write_text(json.dumps(data))
    sys.exit(0 if registered else 1)
print("unexpected pi arguments: " + repr(sys.argv[1:]), file=sys.stderr)
sys.exit(99)
"""


@dataclass(frozen=True)
class MigrationHarness:
    root: Path
    home: Path
    agent_dir: Path
    agent_setting: str | None

    @property
    def settings(self) -> Path:
        return self.agent_dir / "settings.json"

    def seed_settings(self, *, registered: bool = False) -> None:
        self.agent_dir.mkdir(parents=True, exist_ok=True)
        packages = ["keep-package"]
        if registered:
            packages.append("npm:pi-mcp-adapter")
        self.settings.write_text(
            json.dumps(
                {
                    "packages": packages,
                    "extensions": ["-builtin:mcp", "keep-local", "-builtin:mcp"],
                    "theme": "dark",
                }
            )
        )
        self.settings.chmod(0o600)

    def seed_manifest(self) -> Path:
        manifest = self.agent_dir / "npm" / "package.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text('{"dependencies":{"pi-mcp-adapter":"5.0.0"}}')
        return manifest

    def run(self, **flags: str) -> subprocess.CompletedProcess[str]:
        text = INSTALL_SCRIPT.read_text()
        start = text.index("remove_pi_mcp_adapter() {\n")
        end = text.index("\nremove_pi_mcp_adapter\n", start)
        fragment = self.root / "fragment.bash"
        fragment.write_text(text[start:end] + "\nremove_pi_mcp_adapter\n")
        env = dict(os.environ)
        env.pop("PI_CODING_AGENT_DIR", None)
        if self.agent_setting is not None:
            env["PI_CODING_AGENT_DIR"] = self.agent_setting
        env.update(
            HOME=str(self.home),
            PATH=f"{self.root / 'bin'}:{os.environ['PATH']}",
            FAKE_ROOT=str(self.root),
            FAKE_AGENT_DIR=str(self.agent_dir),
            FAKE_FAIL_RELIST="0",
            FAKE_KEEP_MANIFEST="0",
            FAKE_KEEP_REGISTRATION="0",
        )
        env.update(flags)
        return subprocess.run(["bash", str(fragment)], cwd=ROOT, env=env, text=True, capture_output=True, timeout=15)


def _harness(tmp_path: Path, kind: str = "unset") -> MigrationHarness:
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "pi"
    fake.write_text(FAKE_PI)
    fake.chmod(0o755)
    if kind == "unset":
        agent_dir, setting = home / ".pi/agent", None
    elif kind == "empty":
        agent_dir, setting = home / ".pi/agent", ""
    elif kind == "tilde":
        agent_dir, setting = home / "custom-agent", "~/custom-agent"
    else:
        raise ValueError(kind)
    return MigrationHarness(tmp_path, home, agent_dir, setting)


def test_cleanup_runs_without_adapter_and_preserves_other_settings(tmp_path: Path) -> None:
    # adapter を手で pi remove した環境でも -builtin:mcp だけを取り除き、他の設定は保つ。
    harness = _harness(tmp_path)
    harness.seed_settings()

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert json.loads(harness.settings.read_text()) == {
        "packages": ["keep-package"],
        "extensions": ["keep-local"],
        "theme": "dark",
    }


def test_relist_failure_is_not_treated_as_removed(tmp_path: Path) -> None:
    # F2: pi list の非ゼロを grep の不一致と混同すると成功扱いになる。
    harness = _harness(tmp_path)
    harness.seed_settings(registered=True)
    harness.seed_manifest()

    result = harness.run(FAKE_FAIL_RELIST="1", FAKE_KEEP_REGISTRATION="1")

    assert result.returncode != 0


@pytest.mark.parametrize("kind", AGENT_DIR_KINDS)
def test_manifest_only_removal_uses_selected_agent_dir(tmp_path: Path, kind: str) -> None:
    # F3: 固定 HOME を探索すると、空の設定・~/ の manifest-only 残存を見逃す。
    harness = _harness(tmp_path, kind)
    harness.seed_settings()
    manifest = harness.seed_manifest()

    result = harness.run()

    assert result.returncode == 0, result.stderr
    assert "pi-mcp-adapter" not in manifest.read_text()
    assert json.loads(harness.settings.read_text())["extensions"] == ["keep-local"]


def test_manifest_left_after_removal_is_rejected(tmp_path: Path) -> None:
    # F3: 事後検査が別ディレクトリ（固定の HOME など）を見ると、残存した manifest を成功扱いする。
    harness = _harness(tmp_path, "tilde")
    harness.seed_settings(registered=True)
    harness.seed_manifest()

    result = harness.run(FAKE_KEEP_MANIFEST="1")

    assert result.returncode != 0
