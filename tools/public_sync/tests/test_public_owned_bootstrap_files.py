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
    assert (checkout / ".git").exists(), (
        "public submodule is not initialized; run: "
        "git submodule update --init public"
    )
    path = checkout / Path(*PurePosixPath(relative).parts)
    return path.read_text(encoding="utf-8")


def test_public_gitignore_does_not_ignore_product_roots() -> None:
    text = _public_file(".gitignore")
    for required in ("uv.lock", "LICENSE", "scripts", "src", "tests", "docs"):
        # Product roots must remain trackable; only docs/_build/ is excluded.
        assert not re.search(rf"(?m)^{re.escape(required)}/?$", text)
    assert "docs/_build/" in text
    assert "uv.lock" not in text
    assert "LICENSE" not in text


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
