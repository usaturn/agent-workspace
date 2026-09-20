"""Integration-suite fixtures (issue #364)."""

from __future__ import annotations

import pytest
from fixtures.integration_builds import BuiltProjects


@pytest.fixture(scope="session")
def built_projects(tmp_path_factory: pytest.TempPathFactory) -> BuiltProjects:
    """Worker-local shared builds: one manager per test process."""
    return BuiltProjects(tmp_path_factory.mktemp("integration-builds"))
