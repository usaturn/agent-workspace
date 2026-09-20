"""Guard: tests requesting ``distribution_artifacts`` share one xdist group.

``quick`` runs its single browser-less pytest with ``--dist loadgroup``
(issues #263, #360), so the distribution-marked tests share that run: the
group pins them to one worker, whose session fixture builds the wheel/sdist
pair once into that worker's basetemp while the other workers proceed.
``full`` instead builds the archives into the repo-root ``dist/`` and runs the
group serially against them. Since issue #318 the pair comes from the shared
``distribution_artifacts`` session fixture (tests/fixtures/distribution.py):
each pytest process builds once into its own basetemp, so workers can never
race on a shared repo-root ``dist/``. ``loadgroup`` is what keeps every item
of the group on one worker so the pair is built once per run instead of once
per worker. xdist joins *every* ``xdist_group`` mark on an item into the
effective group name, so an extra group added later would silently split them
again while a mere presence check passed.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
GROUP = "distribution"
FIXTURE = "distribution_artifacts"
SEARCH_ROOTS = ("tests", "tools", ".agents")

# A test/fixture signature that takes the fixture as a parameter — `[^)]*`
# spans multi-line signatures — or a usefixtures mark naming it. This is a
# cheap candidate-module scan and can also match code embedded in a string;
# collection metadata below identifies the items that really request the fixture.
_FIXTURE_REQUEST_RE = re.compile(
    rf"(?m)^\s*(?:async\s+)?def\s+\w+\s*\([^)]*\b{FIXTURE}\b"
    rf'|usefixtures\([^)]*["\']{FIXTURE}["\']'
)


def _dynamic_fixture_request_lines(text: str) -> list[int]:
    tree = ast.parse(text)
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "getfixturevalue"
        and any(
            isinstance(value, ast.Constant) and value.value == FIXTURE
            for value in [
                *node.args[:1],
                *(keyword.value for keyword in node.keywords if keyword.arg == "argname"),
            ]
        )
    )


# Group names are opaque strings: "" and "a,b" are legal, and xdist keeps
# them distinct from "distribution". JSON preserves them without delimiter loss.
# The dump also records whether each item requests the fixture, because the
# guard below constrains only those items — other tests in a scanned module
# are free to stay ungrouped.
_DUMP_PLUGIN = """
import json
import os


def pytest_collection_modifyitems(items):
    payload = {}
    for item in items:
        payload[item.nodeid] = {
            "groups": sorted(
                str(mark.args[0] if mark.args else mark.kwargs.get("name", "default"))
                for mark in item.iter_markers("xdist_group")
            ),
            "requests_artifacts": "distribution_artifacts" in getattr(item, "fixturenames", ()),
        }
    with open(os.environ["XDIST_GROUP_DUMP"], "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
"""


def _modules_using_distribution_fixture() -> list[str]:
    found: list[str] = []
    for search_root in SEARCH_ROOTS:
        base = ROOT / search_root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("test_*.py")):
            if "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            relative = path.relative_to(ROOT).as_posix()
            dynamic_lines = _dynamic_fixture_request_lines(text)
            if dynamic_lines:
                locations = ", ".join(f"{relative}:{line}" for line in dynamic_lines)
                raise AssertionError(
                    f"{locations}: getfixturevalue({FIXTURE!r}) bypasses automatic distribution/xdist markers; "
                    "request the fixture through a function parameter or pytest.mark.usefixtures"
                )
            if _FIXTURE_REQUEST_RE.search(text):
                found.append(relative)
    return found


def _collected_items(tmp_path: Path, modules: list[str]) -> dict[str, dict[str, Any]]:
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

    return dict(json.loads(dump.read_text(encoding="utf-8")))


def test_scan_finds_the_known_dist_touching_modules() -> None:
    """The scan must actually reach both known fixture-using modules.

    A predicate that silently matched nothing would make the guard below vacuous.
    """
    modules = _modules_using_distribution_fixture()
    assert "tests/acceptance/test_distribution.py" in modules
    assert "tools/public_sync/tests/test_distribution_gate.py" in modules


@pytest.mark.parametrize(
    "call_template",
    [
        'request.getfixturevalue("{}")',
        'request.getfixturevalue(argname="{}")',
    ],
)
def test_scan_rejects_dynamic_fixture_requests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    call_template: str,
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    fixture_name = "distribution_" + "artifacts"
    call = call_template.format(fixture_name)
    (tests / "test_dynamic.py").write_text(
        f"""\
def test_dynamic(request):
    {call}
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)

    with pytest.raises(AssertionError, match="getfixturevalue"):
        _modules_using_distribution_fixture()


def test_fixture_requesting_tests_share_exactly_one_xdist_group(tmp_path: Path) -> None:
    modules = _modules_using_distribution_fixture()
    items = _collected_items(tmp_path, modules)
    requesting = {nodeid: set(entry["groups"]) for nodeid, entry in items.items() if entry["requests_artifacts"]}
    assert requesting, "collected no items requesting the distribution_artifacts fixture"

    wrong = {nodeid: names for nodeid, names in requesting.items() if names != {GROUP}}
    assert not wrong, (
        "every test requesting the distribution_artifacts fixture must have the effective "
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
        nodeid.rsplit("::", 1)[-1]: set(entry["groups"])
        for nodeid, entry in _collected_items(tmp_path, [str(module)]).items()
    }
    assert groups == {
        "test_empty_group": {"", "distribution"},
        "test_comma_group": {"distribution", "distribution,"},
    }
