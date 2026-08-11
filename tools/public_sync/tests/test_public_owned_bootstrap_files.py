"""Contracts for the public-owned files created only on the first public commit.

These files live in the public repository (not the parent). The exact text is the
bootstrap source of truth until ``public/`` is mounted as a submodule.
"""

from __future__ import annotations

import re

# Exact public-owned product .gitignore for the initial public tree.
PUBLIC_GITIGNORE = """\
__pycache__/
*.py[cod]
.venv/
.pytest_cache/
.ruff_cache/
.coverage
.coverage.*
htmlcov/
coverage.xml
dist/
build/
*.egg-info/
docs/_build/
.DS_Store
.idea/
.vscode/
"""

# Exact independent public CI workflow (checkout does not request submodules).
PUBLIC_CI_YML = """\
name: CI

on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

permissions:
  contents: read

jobs:
  verify:
    name: verify (${{ matrix.profile }})
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        profile: [full, minimum, latest]
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9 # v9.0.0
        with:
          python-version: "3.14"
      - run: ./scripts/ci/verify.sh "${{ matrix.profile }}"
"""


def test_public_gitignore_does_not_ignore_product_roots() -> None:
    text = PUBLIC_GITIGNORE
    for required in ("uv.lock", "LICENSE", "scripts", "src", "tests", "docs"):
        # Product roots must remain trackable; only docs/_build/ is excluded.
        assert not re.search(rf"(?m)^{re.escape(required)}/?$", text)
    assert "docs/_build/" in text
    assert "uv.lock" not in text
    assert "LICENSE" not in text


def test_public_workflow_permissions_are_contents_read_only() -> None:
    text = PUBLIC_CI_YML
    # Parse as text so PyYAML cannot reinterpret the YAML ``on`` key.
    on_match = re.search(r"(?ms)^on:\n.*?(?=^permissions:)", text)
    jobs_match = re.search(r"(?ms)^jobs:\n", text)
    perms_match = re.search(r"(?ms)^permissions:\n  contents: read\n", text)
    assert on_match is not None
    assert perms_match is not None
    assert jobs_match is not None
    assert on_match.end() <= perms_match.start() < jobs_match.start()
    assert "permissions:\n  contents: read\n" in text
    # No broader or job-specific write permission.
    assert "contents: write" not in text
    assert "permissions: write" not in text
    assert "id-token: write" not in text
    assert "packages: write" not in text
    assert "submodules:" not in text
    assert "profile: [full, minimum, latest]" in text
