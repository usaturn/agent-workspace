from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import pytest

import tools.public_sync.operations as operations
from tools.public_sync.git import RepositoryError
from tools.public_sync.model import ExitCode, Manifest
from tools.public_sync.operations import prepare_bootstrap_export
from tools.public_sync.safety import ScannerUnavailableError, SecretLeakError
from tools.public_sync.snapshot import UnsafeEntryError
from tools.public_sync.tests.conftest import RepoPair


@pytest.fixture
def unborn_public(tmp_path: Path, repo_pair: RepoPair) -> Path:
    destination = tmp_path / "unborn-public"
    subprocess.run(
        ["git", "init", "--initial-branch=main", str(destination)],
        check=True,
    )
    repo_pair.git(
        destination,
        "remote",
        "add",
        "origin",
        repo_pair.public_remote.as_uri(),
    )
    return destination


@dataclass
class FakeScanner:
    paths: list[Path] = field(default_factory=list[Path])

    def __call__(self, path: Path, *_args: object, **_kwargs: object) -> None:
        # Accept config/runner extras so the production scan_generated_tree signature works.
        self.paths.append(path.resolve())


@pytest.fixture
def fake_scanner(monkeypatch: pytest.MonkeyPatch) -> FakeScanner:
    scanner = FakeScanner()
    monkeypatch.setattr(operations, "scan_generated_tree", scanner)
    return scanner


def _seed_parent_shared(repo_pair: RepoPair) -> None:
    """Track a shared file so bootstrap has something to materialize and stage."""
    repo_pair.commit_parent("README.rst", "shared from parent\n")


def test_unborn_public_fixture_is_unborn(repo_pair: RepoPair, unborn_public: Path) -> None:
    assert repo_pair.git(unborn_public, "symbolic-ref", "HEAD") == "refs/heads/main"
    assert repo_pair.git(unborn_public, "rev-list", "--all") == ""


def test_bootstrap_stages_shared_files_without_committing(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    before_refs = repo_pair.remote_refs()
    assert repo_pair.git(unborn_public, "status", "--porcelain") == ""

    prepared = prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert (unborn_public / "README.rst").is_file()
    assert repo_pair.git(unborn_public, "rev-list", "--all") == ""
    assert repo_pair.remote_refs() == before_refs
    assert fake_scanner.paths == [unborn_public.resolve()]
    assert PurePosixPath("README.rst") in prepared.staged_paths


OPTIONAL_PUBLIC_FILES = (
    ".gitattributes",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
)


def test_bootstrap_does_not_invent_optional_public_files(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    prepared = prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)
    assert (unborn_public / "README.rst").is_file()
    assert PurePosixPath("README.rst") in prepared.staged_paths
    assert fake_scanner.paths == [unborn_public.resolve()]
    for relative in OPTIONAL_PUBLIC_FILES:
        assert not (unborn_public / relative).exists()


def test_bootstrap_cli_prints_contract(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from tools.public_sync.cli import run_cli

    _seed_parent_shared(repo_pair)
    before_refs = repo_pair.remote_refs()
    parent_head = repo_pair.parent_head()
    exit_code = run_cli(
        ["export", "--bootstrap-to", str(unborn_public.resolve())],
        parent=repo_pair.parent,
        manifest=manifest,
    )
    captured = capsys.readouterr()
    stdout = captured.out
    assert stdout.endswith("\n")
    payload = stdout[:-1]
    assert payload.startswith("{")
    assert payload.endswith("}")
    assert payload == payload.strip()
    report = json.loads(stdout)
    assert set(report) == {
        "command",
        "worktree",
        "branch",
        "staged_paths",
        "base_oid",
        "target_oid",
        "next_action",
    }
    assert report["command"] == "export"
    assert report["worktree"] == str(unborn_public.resolve())
    assert report["branch"] == "main"
    assert report["base_oid"] is None
    assert report["target_oid"] == parent_head
    assert exit_code is ExitCode.OK
    assert repo_pair.remote_refs() == before_refs
    assert fake_scanner.paths == [unborn_public.resolve()]


def test_bootstrap_rejects_destination_with_commit(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    (unborn_public / "seed.txt").write_text("seed\n")
    repo_pair.git(unborn_public, "add", "seed.txt")
    # Identity is required before the first commit in a fresh repo.
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=unborn_public,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=unborn_public,
        check=True,
        capture_output=True,
    )
    repo_pair.git(unborn_public, "commit", "-m", "seed")
    before_refs = repo_pair.remote_refs()

    with pytest.raises(RepositoryError, match="commit|HEAD|unborn"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert repo_pair.remote_refs() == before_refs
    assert fake_scanner.paths == []


def test_bootstrap_rejects_dirty_destination_untracked(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    (unborn_public / "stray.txt").write_text("untracked\n")
    before_refs = repo_pair.remote_refs()

    with pytest.raises(RepositoryError, match="dirty"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert repo_pair.remote_refs() == before_refs
    assert fake_scanner.paths == []


def test_bootstrap_rejects_wrong_remote(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    repo_pair.git(unborn_public, "remote", "set-url", "origin", "https://example.invalid/wrong.git")
    before_refs = repo_pair.remote_refs()

    with pytest.raises(RepositoryError, match="remote"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert repo_pair.remote_refs() == before_refs
    assert fake_scanner.paths == []


def test_bootstrap_rejects_non_absolute_destination(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    relative = Path(unborn_public.name)
    before_refs = repo_pair.remote_refs()

    with pytest.raises(RepositoryError, match="absolute"):
        prepare_bootstrap_export(repo_pair.parent, relative, manifest)

    assert repo_pair.remote_refs() == before_refs
    assert fake_scanner.paths == []
    assert repo_pair.git(unborn_public, "rev-list", "--all") == ""


def test_bootstrap_rejects_destination_inside_parent(
    repo_pair: RepoPair,
    manifest: Manifest,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    nested = repo_pair.parent / "nested-public"
    subprocess.run(
        ["git", "init", "--initial-branch=main", str(nested)],
        check=True,
    )
    repo_pair.git(
        nested,
        "remote",
        "add",
        "origin",
        repo_pair.public_remote.as_uri(),
    )
    # Nested init dirties the parent; bootstrap must refuse before relying on parent cleanliness.
    before_refs = repo_pair.remote_refs()

    with pytest.raises(RepositoryError, match="parent|inside|within"):
        prepare_bootstrap_export(repo_pair.parent, nested.resolve(), manifest)

    assert repo_pair.remote_refs() == before_refs
    assert fake_scanner.paths == []


def test_bootstrap_rejects_non_git_directory(
    repo_pair: RepoPair,
    manifest: Manifest,
    tmp_path: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    destination = tmp_path / "plain"
    destination.mkdir()

    with pytest.raises(RepositoryError, match=r"not a Git repository: .* \(fatal: not a git repository"):
        prepare_bootstrap_export(repo_pair.parent, destination.resolve(), manifest)

    assert fake_scanner.paths == []


@pytest.mark.parametrize("error_type", [ScannerUnavailableError, SecretLeakError])
def test_bootstrap_reports_modified_destination_after_scanner_failure(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[RuntimeError],
) -> None:
    _seed_parent_shared(repo_pair)

    def failing_scan(*_args: object, **_kwargs: object) -> None:
        raise error_type("gitleaks reported a problem")

    monkeypatch.setattr(operations, "scan_generated_tree", failing_scan)

    with pytest.raises(error_type, match="destination left modified.*clean unborn"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert repo_pair.git(unborn_public, "status", "--porcelain")
    assert repo_pair.git(unborn_public, "rev-list", "--all") == ""


def test_bootstrap_cli_maps_parent_head_failure_to_environment(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import tools.public_sync.cli as cli
    from tools.public_sync.model import BootstrapResult

    def fake_bootstrap(*_args: object) -> BootstrapResult:
        return BootstrapResult(destination=unborn_public, staged_paths=())

    monkeypatch.setattr(cli, "prepare_bootstrap_export", fake_bootstrap)

    def fail_head(*_args: object) -> str:
        raise RepositoryError("git rev-parse HEAD failed")

    monkeypatch.setattr(cli, "run_git", fail_head)

    exit_code = cli.run_cli(
        ["export", "--bootstrap-to", str(unborn_public.resolve())],
        parent=repo_pair.parent,
        manifest=manifest,
    )

    captured = capsys.readouterr()
    assert exit_code is ExitCode.ENVIRONMENT
    assert captured.out == ""
    assert "git rev-parse HEAD failed" in captured.err
    assert "bootstrap destination left modified" in captured.err


def test_bootstrap_reports_modified_destination_on_parity_failure(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_parent_shared(repo_pair)

    # pyright: ignore[reportPrivateUsage] -- accessing private _stage_shared_roots for parity test
    stage_shared_roots = operations._stage_shared_roots  # pyright: ignore[reportPrivateUsage]

    def corrupt_after_stage(worktree: Path, shared_roots: tuple[PurePosixPath, ...]) -> None:
        stage_shared_roots(worktree, shared_roots)
        (worktree / "README.rst").write_text("corrupted after staging\n")

    monkeypatch.setattr(operations, "_stage_shared_roots", corrupt_after_stage)

    with pytest.raises(RepositoryError, match="parity failed.*destination left modified.*clean unborn"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert fake_scanner.paths == []


@pytest.mark.parametrize("error_type", [UnsafeEntryError, OSError])
def test_bootstrap_reports_modified_destination_after_materialize_failure(
    repo_pair: RepoPair,
    manifest: Manifest,
    unborn_public: Path,
    fake_scanner: FakeScanner,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception],
) -> None:
    _seed_parent_shared(repo_pair)

    def failing_materialize(*_args: object, **_kwargs: object) -> None:
        raise error_type("materialize failed mid-write")

    monkeypatch.setattr(operations, "materialize", failing_materialize)

    with pytest.raises(error_type, match="destination left modified.*clean unborn"):
        prepare_bootstrap_export(repo_pair.parent, unborn_public.resolve(), manifest)

    assert fake_scanner.paths == []


def test_bootstrap_rejects_subdirectory_of_repository(
    repo_pair: RepoPair,
    manifest: Manifest,
    tmp_path: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    outer = tmp_path / "outer"
    subprocess.run(
        ["git", "init", "--initial-branch=main", str(outer)],
        check=True,
        capture_output=True,
    )
    destination = outer / "subdir"
    destination.mkdir()

    with pytest.raises(RepositoryError, match="not the repository root"):
        prepare_bootstrap_export(repo_pair.parent, destination.resolve(), manifest)

    assert fake_scanner.paths == []


def test_bootstrap_rejects_bare_repository(
    repo_pair: RepoPair,
    manifest: Manifest,
    tmp_path: Path,
    fake_scanner: FakeScanner,
) -> None:
    _seed_parent_shared(repo_pair)
    destination = tmp_path / "bare.git"
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(destination)],
        check=True,
        capture_output=True,
    )

    with pytest.raises(RepositoryError, match="not a Git work tree"):
        prepare_bootstrap_export(repo_pair.parent, destination.resolve(), manifest)

    assert fake_scanner.paths == []
