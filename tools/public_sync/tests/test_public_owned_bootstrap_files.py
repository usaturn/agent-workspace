"""Contracts for the public-owned bootstrap files, checked against the mounted checkout.

These files live in the public repository (not the parent). They are verified here
against the actual ``public/`` submodule checkout, not against literals embedded in
this test.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[3]


def _public_file(relative: str) -> str:
    checkout = ROOT / "public"
    assert (checkout / ".git").exists(), "public submodule is not initialized; run: git submodule update --init public"
    path = checkout / Path(*PurePosixPath(relative).parts)
    return path.read_text(encoding="utf-8")


def test_public_gitignore_does_not_ignore_product_roots() -> None:
    text = _public_file(".gitignore")
    for required in ("uv.lock", "LICENSE", "scripts", "src", "tests", "docs"):
        # Product roots must remain trackable; only docs/_build/ is excluded.
        assert not re.search(rf"(?m)^{re.escape(required)}/?$", text)
    assert "docs/_build/" in text
    for generated in ("node_modules/", ".eslintcache", ".stylelintcache"):
        assert generated in text
    assert "package-lock.json" not in text


def test_public_workflow_permissions_are_contents_read_only() -> None:
    text = _public_file(".github/workflows/ci.yml")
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


def test_public_full_ci_pins_node_and_prepares_chromium() -> None:
    text = _public_file(".github/workflows/ci.yml")
    assert "actions/setup-node@820762786026740c76f36085b0efc47a31fe5020" in text
    assert 'node-version-file: ".nvmrc"' in text
    assert 'cache-dependency-path: "package-lock.json"' in text
    assert text.count("if: matrix.profile == 'full'") >= 2
    assert "uv sync --locked --all-groups" in text
    assert "uv run playwright install --with-deps chromium" in text
    assert text.index("Set up Node.js") < text.index("Install Chromium") < text.index("verify.sh")

