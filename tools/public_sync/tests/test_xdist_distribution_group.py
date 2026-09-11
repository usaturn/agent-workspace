"""Guard: every test touching the shared repo-root dist/ must share one xdist group.

`quick` runs pytest with `--dist loadgroup` (issue #263). Two module-scoped
`built_wheel` fixtures run `uv build --out-dir dist --clear` against the same
repo-root `dist/`, so they must land on one worker. xdist joins *every*
`xdist_group` mark on an item into the effective group name, so an extra group
added later would silently split them again while a mere presence check passed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GROUP = "distribution"
SEARCH_ROOTS = ("tests", "tools", ".agents")

# A module that *defines* the shared dist directory, or *invokes* the build into
# it. The argv-list form is what the fixtures actually run; matching it keeps
# this from firing on modules that merely assert on the command as a string
# (tools/public_sync/tests/test_shared_quality_entrypoint.py does exactly that).
_DIST_DIR_RE = re.compile(r"(?m)^DIST_DIR\s*=")
_BUILD_RE = re.compile(r'"--out-dir",\s*"dist"')

# Group names are opaque strings: "" and "a,b" are legal, and xdist keeps
# them distinct from "distribution". JSON preserves them without delimiter loss.
_DUMP_PLUGIN = """
import json
import os


def pytest_collection_modifyitems(items):
    payload = {}
    for item in items:
        payload[item.nodeid] = sorted(
            str(mark.args[0] if mark.args else mark.kwargs.get("name", "default"))
            for mark in item.iter_markers("xdist_group")
        )
    with open(os.environ["XDIST_GROUP_DUMP"], "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
"""


def _modules_touching_shared_dist() -> list[str]:
    found: list[str] = []
    for search_root in SEARCH_ROOTS:
        base = ROOT / search_root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("test_*.py")):
            if "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            if _DIST_DIR_RE.search(text) or _BUILD_RE.search(text):
                found.append(path.relative_to(ROOT).as_posix())
    return found


def _effective_groups(tmp_path: Path, modules: list[str]) -> dict[str, set[str]]:
    plugin_dir = tmp_path / "plugin"
    plugin_dir.mkdir()
    (plugin_dir / "_xdist_group_dump.py").write_text(_DUMP_PLUGIN, encoding="utf-8")
    dump = tmp_path / "groups.json"

    env = dict(os.environ)
    env["XDIST_GROUP_DUMP"] = str(dump)
    env["PYTHONPATH"] = str(plugin_dir)
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "_xdist_group_dump",
            *modules,
        ],
        cwd=str(ROOT),
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        pytest.fail(f"collection failed:\n{completed.stdout}\n{completed.stderr}")

    return {nodeid: set(names) for nodeid, names in json.loads(dump.read_text(encoding="utf-8")).items()}


def test_scan_finds_the_known_dist_touching_modules() -> None:
    """The scan must actually reach both known modules.

    A predicate that silently matched nothing would make the guard below vacuous.
    """
    modules = _modules_touching_shared_dist()
    assert "tests/acceptance/test_distribution.py" in modules
    assert "tools/public_sync/tests/test_distribution_gate.py" in modules


def test_dist_touching_tests_share_exactly_one_xdist_group(tmp_path: Path) -> None:
    modules = _modules_touching_shared_dist()
    groups = _effective_groups(tmp_path, modules)
    assert groups, "collected no items from the dist-touching modules"

    wrong = {nodeid: names for nodeid, names in groups.items() if names != {GROUP}}
    assert not wrong, (
        "every test touching the shared repo-root dist/ must have the effective "
        f"xdist group {{{GROUP!r}}}; xdist joins all xdist_group marks on an item, "
        f"so these would be scheduled onto other workers: {wrong}"
    )


def test_effective_groups_preserves_empty_and_comma_names(tmp_path: Path) -> None:
    module = tmp_path / "test_extra_groups.py"
    module.write_text(
        """
import pytest

pytestmark = pytest.mark.xdist_group("distribution")


@pytest.mark.xdist_group("")
def test_empty_group():
    pass


@pytest.mark.xdist_group("distribution,")
def test_comma_group():
    pass
""",
        encoding="utf-8",
    )
    groups = {
        nodeid.rsplit("::", 1)[-1]: names for nodeid, names in _effective_groups(tmp_path, [str(module)]).items()
    }
    assert groups == {
        "test_empty_group": {"", "distribution"},
        "test_comma_group": {"distribution", "distribution,"},
    }
