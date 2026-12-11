"""Exercise disposable ownership across real Git processes and independent fixtures."""

import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from typing import Unpack

    from disposable_worktree import Issued

SCRIPT = Path(__file__).resolve().parents[1] / "disposable_worktree.py"


def cli(cwd: Path, *args: str | Path, code: int = 0) -> dict[str, Any]:
    result = subprocess.run([sys.executable, SCRIPT, *args], cwd=cwd, capture_output=True)
    assert result.returncode == code, (result.stdout, result.stderr)
    if code == 2:
        assert not result.stdout and result.stderr and os.fsencode(cwd) not in result.stderr
        return {}
    if code == 0:
        assert not result.stderr
    return json.loads(result.stdout)


def git(repo: Path, *args: str | Path) -> bytes:
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True).stdout


def issue(base: Path, kind: str, source: Path | None = None) -> tuple[Path, Path]:
    manifest = base / f"{kind}.json"
    args = ["--source", str(source)] if source is not None else []
    cli(base, "create", "--parent", base, "--kind", kind, "--manifest", manifest, *args)
    info = json.loads(manifest.read_bytes())
    return manifest, Path(info["resources"][-1]["path"])


def seed(base: Path) -> Path:
    _, source = issue(base, "empty")
    git(source, "init", "-b", "main")
    (source / ".gitignore").write_text("diagnostic.log\n")
    git(source, "add", ".gitignore")
    git(source, "-c", "user.name=Fixture", "-c", "user.email=test@example.org", "commit", "-m", "initial")
    return source


def test_registrations_protect_clone_until_linked_checkout_is_released(tmp_path: Path) -> None:
    base = tmp_path / "空 '白\n試験"
    base.mkdir()
    source = seed(base)
    manifest, clone = issue(base, "owned-clone", source)
    linked_manifest, linked = issue(base, "linked-checkout", clone)
    inspection = cli(base, "inspect", "--manifest", manifest)
    assert str(linked) in inspection["outside_registrations"] and not inspection["safe_to_cleanup"]
    assert cli(base, "cleanup", "--manifest", manifest, code=1)["retained"]
    assert clone.is_dir() and (linked / ".git").is_file()

    (linked / "diagnostic.log").write_text("role output")
    assert cli(base, "cleanup", "--manifest", linked_manifest, code=1)["retained"]
    assert (linked / "diagnostic.log").read_text() == "role output"
    (linked / "diagnostic.log").unlink()
    cli(base, "cleanup", "--manifest", linked_manifest)
    assert not linked.exists() and os.fsencode(linked) not in git(clone, "worktree", "list", "--porcelain", "-z")
    cli(base, "cleanup", "--manifest", manifest)
    assert not clone.parent.exists() and base.is_dir() and source.is_dir()


def test_only_original_manifest_and_root_can_authorize_removal(tmp_path: Path) -> None:
    manifest, root = issue(tmp_path, "empty")
    copy = tmp_path / "copy"
    shutil.copy2(manifest, copy)
    cli(tmp_path, "cleanup", "--manifest", copy, code=2)
    kept = root.rename(root.with_suffix(".saved"))
    root.symlink_to(kept, target_is_directory=True)
    cli(tmp_path, "cleanup", "--manifest", manifest, code=1)
    assert root.is_symlink() and kept.is_dir()
    root.unlink()
    kept.rename(root)
    cli(tmp_path, "cleanup", "--manifest", manifest)
    root.mkdir()
    assert not cli(tmp_path, "cleanup", "--manifest", manifest)["removed"]
    assert root.is_dir()


def test_local_commit_and_read_only_admin_are_preserved(tmp_path: Path) -> None:
    source = seed(tmp_path)
    manifest, linked = issue(tmp_path, "linked-checkout", source)
    admin = Path(os.fsdecode(git(linked, "rev-parse", "--absolute-git-dir").removesuffix(b"\n")))
    mode = admin.stat().st_mode
    admin.chmod(0o555)
    try:
        cli(tmp_path, "cleanup", "--manifest", manifest, code=1)
        assert admin.is_dir() and linked.is_dir()
    finally:
        admin.chmod(mode)
    git(
        linked, "-c", "user.name=Fixture", "-c", "user.email=test@example.org", "commit", "--allow-empty", "-m", "work"
    )
    before = git(linked, "rev-parse", "HEAD")
    cli(tmp_path, "cleanup", "--manifest", manifest, code=1)
    assert git(linked, "rev-parse", "HEAD") == before and admin.is_dir()


def test_partial_cleanup_can_retry_after_parent_removal_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = seed(tmp_path)
    manifest, linked = issue(tmp_path, "linked-checkout", source)
    root = linked.parent
    original = Path.rmdir

    def busy(path: Path) -> None:
        if path == root:
            raise OSError("busy")
        original(path)

    monkeypatch.setattr(sys, "path", [str(SCRIPT.parent), *sys.path])
    module = importlib.import_module("disposable_worktree")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "rmdir", busy)
        assert module.main(["cleanup", "--manifest", str(manifest)]) == 1
    assert root.is_dir() and not linked.exists()
    cli(tmp_path, "cleanup", "--manifest", manifest)
    assert not root.exists()


def test_clone_keeps_diagnostic_created_after_inspection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = seed(tmp_path)
    manifest, clone = issue(tmp_path, "owned-clone", source)
    monkeypatch.setattr(sys, "path", [str(SCRIPT.parent), *sys.path])
    module = importlib.import_module("disposable_worktree")
    inspect = module.assess

    def after_inspection(*args: "Unpack[tuple[Issued, Issued | None, list[str]]]") -> object:
        result = inspect(*args)
        (clone / "diagnostic.log").write_text("new")
        return result

    monkeypatch.setattr(module, "assess", after_inspection)
    assert module.main(["cleanup", "--manifest", str(manifest)]) == 1
    assert (clone / "diagnostic.log").read_text() == "new"
    assert git(clone, "rev-parse", "HEAD") == git(source, "rev-parse", "HEAD")


def test_progress_must_be_writable_before_releasing_root(tmp_path: Path) -> None:
    manifest, root = issue(tmp_path, "empty")
    manifest.chmod(0o400)
    try:
        cli(tmp_path, "cleanup", "--manifest", manifest, code=1)
        assert root.is_dir()
    finally:
        manifest.chmod(0o600)
    cli(tmp_path, "cleanup", "--manifest", manifest)
    assert not root.exists()


def test_linked_release_rechecks_for_a_late_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = seed(tmp_path)
    manifest, linked = issue(tmp_path, "linked-checkout", source)
    monkeypatch.setattr(sys, "path", [str(SCRIPT.parent), *sys.path])
    module = importlib.import_module("disposable_worktree")
    inspect = module.assess

    def after_inspection(*args: "Unpack[tuple[Issued, Issued | None, list[str]]]") -> object:
        result = inspect(*args)
        git(
            linked,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.org",
            "commit",
            "--allow-empty",
            "-m",
            "work",
        )
        return result

    monkeypatch.setattr(module, "assess", after_inspection)
    assert module.main(["cleanup", "--manifest", str(manifest)]) == 1
    assert git(linked, "rev-parse", "HEAD") != git(source, "rev-parse", "HEAD")
