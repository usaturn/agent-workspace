from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_DEV_DEPENDENCIES = {
    "@eslint/js": "10.0.1",
    "axe-core": "4.13.0",
    "browserslist": "4.28.8",
    "eslint": "10.9.1",
    "eslint-plugin-compat": "7.0.2",
    "globals": "17.11.0",
    "prettier": "3.9.6",
    "stylelint": "17.14.1",
    "stylelint-config-standard": "40.0.0",
    "typescript": "7.0.2",
}


def _json(relative: str) -> dict[str, Any]:
    value = json.loads((ROOT / relative).read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def _is_ignored(relative: str) -> bool:
    completed = subprocess.run(
        ["git", "check-ignore", "--quiet", "--", relative],
        cwd=ROOT,
        check=False,
    )
    assert completed.returncode in {0, 1}
    return completed.returncode == 0


def test_node_runtime_dependencies_and_lock_are_reproducible() -> None:
    assert (ROOT / ".nvmrc").read_text(encoding="utf-8") == "24\n"
    package = _json("package.json")
    assert package["private"] is True
    assert package["type"] == "module"
    assert package["engines"] == {"node": ">=24 <25"}
    assert package["devDependencies"] == EXPECTED_DEV_DEPENDENCIES

    lock = _json("package-lock.json")
    root_package = lock["packages"][""]
    assert root_package["engines"] == package["engines"]
    assert root_package["devDependencies"] == EXPECTED_DEV_DEPENDENCIES


def test_frontend_generated_files_are_ignored_but_lock_is_tracked() -> None:
    assert _is_ignored("node_modules/example/index.js")
    assert _is_ignored(".eslintcache")
    assert _is_ignored(".stylelintcache")
    assert not _is_ignored("package-lock.json")
