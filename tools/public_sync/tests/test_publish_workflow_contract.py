from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath

from tools.public_sync.manifest import load_manifest
from tools.public_sync.model import Ownership, RepositorySide

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_REL = Path(".github/workflows/publish-to-pypi.yml")
CHECKOUT_PIN = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
SETUP_UV_PIN = "astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9"
UPLOAD_PIN = "actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a"
DOWNLOAD_PIN = "actions/download-artifact@3e5f45b2cfb9172054b4087a40e8e0b5a5461e7c"
PUBLISH_PIN = "pypa/gh-action-pypi-publish@dc37677b2e1c63e2034f94d8a5b11f265b73ba33"


def _public_root() -> Path:
    override = os.environ.get("MAATLOG_PUBLIC_ROOT")
    if override:
        return Path(override)
    return ROOT / "public"


def _workflow_text() -> str:
    path = _public_root() / WORKFLOW_REL
    assert path.is_file(), f"missing publish workflow: {path}"
    return path.read_text(encoding="utf-8")


def _job_body(workflow: str, name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(name)}:\n(?P<body>.*?)(?=^  [a-z][a-z0-9-]*:\n|\Z)",
        workflow,
    )
    assert match is not None, name
    return match.group("body")


def test_parent_does_not_contain_public_publish_workflow() -> None:
    assert not (ROOT / WORKFLOW_REL).exists()
    parent_ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "publish-to-pypi.yml" not in parent_ci
    assert "id-token: write" not in parent_ci
    assert "pypa/gh-action-pypi-publish" not in parent_ci


def test_publish_workflow_path_is_public_owned() -> None:
    manifest = load_manifest(ROOT / "sync/public-files.toml")
    path = PurePosixPath(".github/workflows/publish-to-pypi.yml")
    assert manifest.classify(path, RepositorySide.PUBLIC) is Ownership.PUBLIC
    assert manifest.classify(path, RepositorySide.PARENT) is Ownership.PARENT


def test_publish_workflow_triggers_and_default_permissions() -> None:
    text = _workflow_text()
    assert text.startswith("name: Publish Python distribution\n")
    assert re.search(r"(?ms)^on:\n  workflow_dispatch:\n  push:\n    tags:\n      - \"v\*\"\n", text)
    on_match = re.search(r"(?ms)^on:\n.*?(?=^permissions:)", text)
    jobs_match = re.search(r"(?ms)^jobs:\n", text)
    perms_match = re.search(r"(?ms)^permissions:\n  contents: read\n", text)
    assert on_match is not None
    assert perms_match is not None
    assert jobs_match is not None
    assert on_match.end() <= perms_match.start() < jobs_match.start()
    assert "contents: write" not in text
    assert "packages: write" not in text
    assert "permissions: write-all" not in text


def test_build_job_has_no_publish_permission() -> None:
    body = _job_body(_workflow_text(), "build")
    assert "runs-on: ubuntu-latest" in body
    assert CHECKOUT_PIN in body
    assert SETUP_UV_PIN in body
    assert 'python-version: "3.14"' in body
    assert "uv build --out-dir dist --clear" in body
    assert "uvx twine check --strict dist/*" in body
    assert UPLOAD_PIN in body
    assert "name: python-package-distributions" in body
    assert "id-token: write" not in body
    assert PUBLISH_PIN not in body


def test_testpypi_job_is_workflow_dispatch_only() -> None:
    text = _workflow_text()
    body = _job_body(text, "publish-to-testpypi")
    assert "if: github.event_name == 'workflow_dispatch'" in body
    assert "needs:\n      - build\n" in body
    assert "name: testpypi\n" in body
    assert "url: https://test.pypi.org/p/maatlog\n" in body
    assert "id-token: write" in body
    assert DOWNLOAD_PIN in body
    assert "name: python-package-distributions" in body
    assert PUBLISH_PIN in body
    assert "repository-url: https://test.pypi.org/legacy/" in body
    assert "secrets." not in body
    assert "password:" not in body


def test_pypi_job_is_tag_push_only() -> None:
    body = _job_body(_workflow_text(), "publish-to-pypi")
    assert "if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/')" in body
    assert "github.event_name == 'workflow_dispatch'" not in body
    assert "needs:\n      - build\n" in body
    assert "name: pypi\n" in body
    assert "url: https://pypi.org/p/maatlog\n" in body
    assert "id-token: write" in body
    assert DOWNLOAD_PIN in body
    assert PUBLISH_PIN in body
    assert "repository-url:" not in body
    assert "test.pypi.org" not in body
    assert "secrets." not in body
    assert "password:" not in body
