"""`.claude/settings.json` のプラグイン／マーケットプレイス整合ガード.

``enabledPlugins`` は ``<plugin>@<marketplace>`` 形式でプラグインを参照する。
参照するマーケットプレイスが ``extraKnownMarketplaces`` に登録されていない
プラグインは、新規環境では黙ってロードされない（Claude Code v2.1.195 以降の仕様）。
自動登録は対話的な初回起動時にしか行われず、非対話環境やポリシーで
ブロックされたことのある環境では登録が欠けたままになるため、
公式マーケットプレイスを含め全ての登録を要求する。
"""

from __future__ import annotations

import json
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SETTINGS_PATH = REPOSITORY_ROOT / ".claude" / "settings.json"


def test_every_enabled_plugin_marketplace_is_registered() -> None:
    settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))

    enabled_plugins = settings.get("enabledPlugins", {})
    registered = set(settings.get("extraKnownMarketplaces", {}))
    missing = sorted({key.rsplit("@", 1)[1] for key in enabled_plugins if "@" in key} - registered)

    assert not missing, (
        f"enabledPlugins references unregistered marketplaces: {missing}. "
        "Register them in extraKnownMarketplaces so fresh environments can resolve the plugins."
    )
