"""Guard: every test touching the shared repo-root dist/ must share one xdist group.

`quick` runs pytest with `--dist loadgroup` (issue #263). Two module-scoped
`built_wheel` fixtures run `uv build --out-dir dist --clear` against the same
repo-root `dist/`, so they must land on one worker. xdist joins *every*
`xdist_group` mark on an item into the effective group name, so an extra group
added later would silently split them again while a mere presence check passed.
"""

from __future__ import annotations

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

# NOTE: this is plugin *source text* written to a file, so the escapes are
# doubled on purpose — `\\t` here becomes `\t` in the generated plugin, which
# Python then compiles to a tab. Do not "simplify" them.
_DUMP_PLUGIN = """
import os


def pytest_collection_modifyitems(items):
    with open(os.environ["XDIST_GROUP_DUMP"], "w", encoding="utf-8") as handle:
        for item in items:
            names = sorted(
                str(mark.args[0] if mark.args else mark.kwargs.get("name", "default"))
                for mark in item.iter_markers("xdist_group")
            )
            handle.write(f"{item.nodeid}\\t{','.join(names)}\\n")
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
    dump = tmp_path / "groups.tsv"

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

    groups: dict[str, set[str]] = {}
    for line in dump.read_text(encoding="utf-8").splitlines():
        nodeid, names = line.split("\t", 1)
        groups[nodeid] = {name for name in names.split(",") if name}
    return groups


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
