"""Parent-only distribution gate: built archives must not ship parent-private paths."""

from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path

import pytest
from fixtures.distribution import DistributionArtifacts

ROOT = Path(__file__).resolve().parents[3]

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


@pytest.mark.parametrize(
    "private_member",
    (
        "maatlog-0.6.0/sync/gitleaks.toml",
        "maatlog-0.6.0/tools/devenv_migration/tests/test_root_contract.py",
    ),
)
def test_distribution_gate_rejects_parent_only_tooling(private_member: str) -> None:
    names = {"maatlog-0.6.0/LICENSE", private_member}

    with pytest.raises(AssertionError):
        _assert_no_parent_only_members(names)


def test_wheel_has_no_parent_only_paths(distribution_artifacts: DistributionArtifacts) -> None:
    with zipfile.ZipFile(distribution_artifacts.wheel) as archive:
        _assert_no_parent_only_members(set(archive.namelist()))


def test_sdist_has_no_parent_only_paths(distribution_artifacts: DistributionArtifacts) -> None:
    with tarfile.open(distribution_artifacts.sdist, "r:gz") as archive:
        _assert_no_parent_only_members(set(archive.getnames()))
