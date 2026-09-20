import subprocess
from pathlib import Path, PurePosixPath

import pytest

from tools.public_sync.manifest import ManifestError, load_manifest
from tools.public_sync.model import Ownership, RepositorySide

ROOT = Path(__file__).resolve().parents[3]


def test_repository_manifest_classifies_exact_paths() -> None:
    manifest = load_manifest(Path("sync/public-files.toml"))
    assert manifest.public_remote == "https://github.com/usaturn/maatlog.git"
    assert manifest.public_path == PurePosixPath("public")
    assert manifest.classify(PurePosixPath("src/maatlog/config.py"), RepositorySide.PUBLIC) is Ownership.SHARED
    assert manifest.classify(PurePosixPath(".github/workflows/ci.yml"), RepositorySide.PUBLIC) is Ownership.PUBLIC
    assert manifest.classify(PurePosixPath(".github/workflows/ci.yml"), RepositorySide.PARENT) is Ownership.PARENT
    assert manifest.classify(PurePosixPath(".agents/skills/x/SKILL.md"), RepositorySide.PARENT) is Ownership.PARENT
    assert manifest.classify(PurePosixPath(".devin/skills/x/SKILL.md"), RepositorySide.PARENT) is Ownership.PARENT
    assert manifest.classify(PurePosixPath(".pi/APPEND_SYSTEM.md"), RepositorySide.PARENT) is Ownership.PARENT
    assert manifest.classify(PurePosixPath("unknown.txt"), RepositorySide.PUBLIC) is None


def test_every_tracked_parent_path_is_classified() -> None:
    # Regression for issue #287: a new tracked file missing from both `shared`
    # and `parent` must fail here at PR time, not as `unsafe` during release.
    # `git ls-files` reports the `public` submodule as its gitlink entry
    # (classified under `parent`); paths below it belong to the public checkout.
    manifest = load_manifest(ROOT / "sync" / "public-files.toml")
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, text=True
    ).stdout.split("\0")
    unclassified = [
        name
        for name in tracked
        if name
        and not name.startswith("public/")
        and manifest.classify(PurePosixPath(name), RepositorySide.PARENT) is None
    ]
    assert not unclassified, f"unclassified parent paths: {unclassified}"


@pytest.mark.parametrize("bad", ["../secret", "/absolute", "src/../secret", "."])
def test_rejects_unsafe_path(tmp_path: Path, bad: str) -> None:
    config = tmp_path / "manifest.toml"
    config.write_text(
        'version = 1\npublic_remote = "https://github.com/usaturn/maatlog.git"\n'
        'public_path = "public"\n[paths]\nshared = ["' + bad + '"]\n'
        'parent = [".agents"]\npublic = [".github"]\n'
    )
    with pytest.raises(ManifestError):
        load_manifest(config)


def test_rejects_cross_ownership_overlap(tmp_path: Path) -> None:
    config = tmp_path / "manifest.toml"
    config.write_text(
        'version = 1\npublic_remote = "https://github.com/usaturn/maatlog.git"\n'
        'public_path = "public"\n[paths]\nshared = ["docs"]\n'
        'parent = ["docs/private"]\npublic = [".github"]\n'
    )
    with pytest.raises(ManifestError, match="overlap"):
        load_manifest(config)
