"""Issue #147 の契約テスト: Dev Container の CLI 導入を yarn から npm へ一本化する。

`.devcontainer/` 配下のスクリプトから yarn 呼び出しが消えていること、
Codex CLI の導入・更新が npm 経由になっていること、devcontainer.json が
yarn を apt 経由で導入しなくなっていることを固定する。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INSTALL_SCRIPT = ROOT / ".devcontainer/install_beforehand.bash"
ZSHRC = ROOT / ".devcontainer/zshrc.txt"
DEVCONTAINER_JSON = ROOT / ".devcontainer/devcontainer.json"
README = ROOT / ".devcontainer/README.md"

NPM_CODEX_INSTALL = "npm install -g @openai/codex@latest"


def test_install_script_has_no_yarn_references() -> None:
    text = INSTALL_SCRIPT.read_text()
    assert "yarn" not in text.lower()


def test_zshrc_has_no_yarn_references() -> None:
    text = ZSHRC.read_text()
    assert "yarn" not in text.lower()


def test_install_script_installs_codex_via_npm() -> None:
    text = INSTALL_SCRIPT.read_text()
    assert text.count(NPM_CODEX_INSTALL) == 1


def test_zshrc_update_function_uses_npm_for_codex() -> None:
    text = ZSHRC.read_text()
    match = re.search(r"function update\(\)\s*\{(.*?)\n\}", text, re.DOTALL)
    assert match is not None, "update() function not found in zshrc.txt"
    body = match.group(1)
    assert NPM_CODEX_INSTALL in body


def test_devcontainer_json_does_not_apt_install_yarn() -> None:
    text = DEVCONTAINER_JSON.read_text()
    match = re.search(r'"installYarnUsingApt"\s*:\s*(true|false)', text)
    assert match is not None, "installYarnUsingApt option not found"
    assert match.group(1) == "false"


def test_readme_documents_existing_environment_migration() -> None:
    text = README.read_text()
    assert "yarn" in text.lower()
    assert "npm install -g @openai/codex@latest" in text
    assert "Rebuild Container" in text
