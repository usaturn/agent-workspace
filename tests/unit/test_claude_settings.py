"""`.claude/settings.json` のプラグイン／マーケットプレイス整合ガード.

``enabledPlugins`` は ``<plugin>@<marketplace>`` 形式でプラグインを参照する。
外部ソースのプラグインは、そのマーケットプレイスが ``extraKnownMarketplaces``
に登録されている（または Claude Code 組み込みである）環境でなければ解決できず、
新規環境では黙ってロードされない（Claude Code v2.1.195 以降の仕様）。
"""

from __future__ import annotations

import json
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = REPOSITORY_ROOT / ".claude" / "settings.json"

# Claude Code に組み込みで、登録を要しないマーケットプレイス。
BUILTIN_MARKETPLACES = frozenset({"claude-plugins-official"})


def test_every_enabled_plugin_marketplace_is_registered() -> None:
    settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))

    enabled_plugins = settings.get("enabledPlugins", {})
    registered = set(settings.get("extraKnownMarketplaces", {})) | BUILTIN_MARKETPLACES
    missing = sorted({key.rsplit("@", 1)[1] for key in enabled_plugins if "@" in key} - registered)

    assert not missing, (
        f"enabledPlugins references unregistered marketplaces: {missing}. "
        "Register them in extraKnownMarketplaces so fresh environments can resolve the plugins."
    )
