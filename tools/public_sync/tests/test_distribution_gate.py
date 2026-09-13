"""Parent-only distribution gate: built archives must not ship parent-private paths."""

from __future__ import annotations

import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

# This module and tests/acceptance/test_distribution.py both run
# `uv build --out-dir dist --clear` against the same repo-root dist/ from a
# module-scoped fixture. Under `quick`'s `--dist loadgroup` (issue #263) this
# keeps them on one worker, so the builds are serial instead of concurrent.
pytestmark = pytest.mark.xdist_group("distribution")

ROOT = Path(__file__).resolve().parents[3]
DIST_DIR = ROOT / "dist"
WHEEL_NAME = "maatlog-0.5.0-py3-none-any.whl"
SDIST_NAME = "maatlog-0.5.0.tar.gz"

# Parent-only directory names that must never ship in public distribution archives.
_PRIVATE_DISTRIBUTION_PARTS = frozenset(
    {
        ".agents",
        ".claude",
        ".codex",
        ".devcontainer",
        ".pi",
        "devenv",
        "docs_draft",
        "reviews",
        "sync",
        "tools",
    }
)


def _assert_no_parent_only_members(names: set[str]) -> None:
    parts = {part for name in names for part in Path(name).parts}
    leaked = sorted(parts.intersection(_PRIVATE_DISTRIBUTION_PARTS))
    assert not leaked, f"parent-only paths leaked into distribution archive: {leaked}"


@pytest.fixture(scope="module")
def built_wheel() -> Path:
    completed = subprocess.run(
        ["uv", "build", "--out-dir", "dist", "--clear"],
        cwd=str(ROOT),
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        pytest.fail(f"uv build failed:\n{completed.stdout}\n{completed.stderr}")
    return DIST_DIR / WHEEL_NAME


def _sdist() -> Path:
    return DIST_DIR / SDIST_NAME


@pytest.mark.parametrize(
    "private_member",
    (
        "maatlog-0.5.0/sync/gitleaks.toml",
        "maatlog-0.5.0/tools/devenv_migration/tests/test_root_contract.py",
    ),
)
def test_distribution_gate_rejects_parent_only_tooling(private_member: str) -> None:
    names = {"maatlog-0.5.0/LICENSE", private_member}

    with pytest.raises(AssertionError):
        _assert_no_parent_only_members(names)


def test_wheel_has_no_parent_only_paths(built_wheel: Path) -> None:
    with zipfile.ZipFile(built_wheel) as archive:
        _assert_no_parent_only_members(set(archive.namelist()))


def test_sdist_has_no_parent_only_paths(built_wheel: Path) -> None:
    del built_wheel
    with tarfile.open(_sdist(), "r:gz") as archive:
        _assert_no_parent_only_members(set(archive.getnames()))
