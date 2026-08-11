from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from tools.public_sync.model import (
    AckResult,
    ExitCode,
    Manifest,
    PreparedWorktree,
    SyncState,
)
from tools.public_sync.tests.conftest import RepoPair

EXPECTED_STATUS_KEYS = {
    "state",
    "gitlink",
    "public_head",
    "reason",
    "next_action",
}

EXPECTED_OPERATION_KEYS = {
    "command",
    "worktree",
    "branch",
    "staged_paths",
    "base_oid",
    "target_oid",
    "next_action",
}


@pytest.fixture
def cli_repo(repo_pair: RepoPair) -> RepoPair:
    """Parent whose shared tree matches public, ready for CLI status checks."""
    repo_pair.commit_parent("README.rst", "public initial\n")
    return repo_pair


def run_cli(argv: list[str], *, parent: Path) -> ExitCode:
    from tools.public_sync.cli import run_cli as _run_cli

    return _run_cli(argv, parent=parent)


def _install_manifest(repo_pair: RepoPair, remote: str) -> None:
    """Write and commit the fixture manifest so the parent stays clean."""
    sync_dir = repo_pair.parent / "sync"
    sync_dir.mkdir(exist_ok=True)
    path = sync_dir / "public-files.toml"
    path.write_text(
        f'version = 1\npublic_remote = "{remote}"\n'
        'public_path = "public"\n'
        "[paths]\n"
        'shared = ["README.rst", "src", "scripts/ci/verify.sh"]\n'
        'parent = [".superpowers", "public", "sync", "tools"]\n'
        'public = [".github", ".gitignore"]\n',
        encoding="utf-8",
    )
    repo_pair.git(repo_pair.parent, "add", "sync/public-files.toml")
    repo_pair.git(repo_pair.parent, "commit", "-m", "parent: install sync manifest")


def test_status_synchronized_prints_json_and_exits_zero(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)

    exit_code = run_cli(["status"], parent=cli_repo.parent)
    captured = capsys.readouterr()

    assert exit_code is ExitCode.OK
    assert captured.out.endswith("\n")
    payload = json.loads(captured.out)
    assert set(payload) == EXPECTED_STATUS_KEYS
    assert payload["state"] == SyncState.SYNCHRONIZED.value
    assert payload["gitlink"] == cli_repo.public_oid
    assert payload["public_head"] == cli_repo.public_oid
    assert payload["next_action"] is None
    assert captured.err == ""


def test_status_export_required_exits_two(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    cli_repo.commit_parent("README.rst", "parent-only edit\n")

    exit_code = run_cli(["status"], parent=cli_repo.parent)
    payload = json.loads(capsys.readouterr().out)

    assert exit_code is ExitCode.ACTION_REQUIRED
    assert payload["state"] == SyncState.EXPORT_REQUIRED.value
    assert payload["next_action"] == "export"


def test_status_ci_export_required_exits_zero(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    cli_repo.commit_parent("README.rst", "parent-only edit\n")

    exit_code = run_cli(["status", "--ci"], parent=cli_repo.parent)
    payload = json.loads(capsys.readouterr().out)

    assert exit_code is ExitCode.OK
    assert payload["state"] == SyncState.EXPORT_REQUIRED.value
    assert payload["next_action"] == "export"


def test_status_ci_import_required_exits_two(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    advanced = cli_repo.commit_public("README.rst", "public advanced\n")

    exit_code = run_cli(["status", "--ci"], parent=cli_repo.parent)
    payload = json.loads(capsys.readouterr().out)

    assert exit_code is ExitCode.ACTION_REQUIRED
    assert payload["state"] == SyncState.IMPORT_REQUIRED.value
    assert payload["public_head"] == advanced
    assert payload["next_action"] == "import"


def test_status_import_required_exits_two(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    advanced = cli_repo.commit_public("README.rst", "public advanced\n")

    exit_code = run_cli(["status"], parent=cli_repo.parent)
    payload = json.loads(capsys.readouterr().out)

    assert exit_code is ExitCode.ACTION_REQUIRED
    assert payload["state"] == SyncState.IMPORT_REQUIRED.value
    assert payload["public_head"] == advanced
    assert payload["next_action"] == "import"


def test_status_public_only_next_action_is_ack(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    cli_repo.commit_public(".github/workflows/ci.yml", "name: public\n")

    exit_code = run_cli(["status"], parent=cli_repo.parent)
    payload = json.loads(capsys.readouterr().out)

    assert exit_code is ExitCode.ACTION_REQUIRED
    assert payload["state"] == SyncState.IMPORT_REQUIRED.value
    assert "ack allowed" in payload["reason"]
    assert payload["next_action"] == "ack"


def test_status_unclassified_before_remote_has_null_refs(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    cli_repo.commit_parent("scripts/release-private.sh", "private\n")

    exit_code = run_cli(["status"], parent=cli_repo.parent)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code is ExitCode.UNSAFE
    assert payload["state"] == SyncState.UNSAFE.value
    assert payload["gitlink"] is None
    assert payload["public_head"] is None
    assert "scripts/release-private.sh" in payload["reason"]


def test_status_environment_error_exits_four_without_traceback(
    cli_repo: RepoPair, capsys: pytest.CaptureFixture[str]
) -> None:
    # Missing manifest is an environment/precondition failure.
    exit_code = run_cli(["status"], parent=cli_repo.parent)
    captured = capsys.readouterr()

    assert exit_code is ExitCode.ENVIRONMENT
    assert captured.out == ""
    assert "Traceback" not in captured.err
    assert captured.err.strip() != ""


def test_import_unsafe_sync_error_exits_three(
    cli_repo: RepoPair,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.public_sync.cli as cli_mod
    from tools.public_sync.operations import UnsafeSyncError

    def prepare_import(_parent: Path, _manifest: Manifest) -> PreparedWorktree:
        raise UnsafeSyncError("unclassified parent paths: scripts/release-private.sh")

    monkeypatch.setattr(cli_mod, "prepare_import", prepare_import)
    _install_manifest(cli_repo, cli_repo.public_remote.as_uri())

    exit_code = run_cli(["import"], parent=cli_repo.parent)
    captured = capsys.readouterr()

    assert exit_code is ExitCode.UNSAFE
    assert captured.out == ""
    assert "Traceback" not in captured.err
    assert "unclassified parent paths" in captured.err


def test_import_ack_required_exits_two(
    cli_repo: RepoPair,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.public_sync.cli as cli_mod
    from tools.public_sync.operations import AckRequired

    def prepare_import(_parent: Path, _manifest: Manifest) -> PreparedWorktree:
        raise AckRequired("use ack instead of import")

    monkeypatch.setattr(cli_mod, "prepare_import", prepare_import)
    _install_manifest(cli_repo, cli_repo.public_remote.as_uri())

    exit_code = run_cli(["import"], parent=cli_repo.parent)
    captured = capsys.readouterr()

    assert exit_code is ExitCode.ACTION_REQUIRED
    assert captured.out == ""
    assert "Traceback" not in captured.err
    assert "ack" in captured.err.lower()


def test_import_merge_conflict_exits_three(
    cli_repo: RepoPair,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.public_sync.cli as cli_mod
    from tools.public_sync.merge import MergeConflict
    from tools.public_sync.operations import MergeConflictError

    def prepare_import(_parent: Path, _manifest: Manifest) -> PreparedWorktree:
        raise MergeConflictError((MergeConflict(PurePosixPath("README.rst"), "content"),))

    monkeypatch.setattr(cli_mod, "prepare_import", prepare_import)
    _install_manifest(cli_repo, cli_repo.public_remote.as_uri())

    exit_code = run_cli(["import"], parent=cli_repo.parent)
    captured = capsys.readouterr()

    assert exit_code is ExitCode.UNSAFE
    assert captured.out == ""
    assert "Traceback" not in captured.err
    assert "README.rst" in captured.err


@pytest.mark.parametrize("command", ["import", "export", "ack"])
def test_successful_operation_prints_one_json_object(
    command: str,
    cli_repo: RepoPair,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.public_sync.cli as cli_mod

    oid_a = "a" * 40
    oid_b = "b" * 40
    worktree = cli_repo.parent / ".worktrees" / f"stub-{command}"

    if command == "import":

        def prepare_import(parent: Path, manifest: Manifest) -> PreparedWorktree:
            return PreparedWorktree(
                path=worktree,
                branch=f"sync/import-public-{oid_b[:12]}",
                staged_paths=(PurePosixPath("README.rst"), PurePosixPath("public")),
                base_oid=oid_a,
                target_oid=oid_b,
            )

        monkeypatch.setattr(cli_mod, "prepare_import", prepare_import)
    elif command == "export":

        def prepare_export(parent: Path, manifest: Manifest) -> PreparedWorktree:
            return PreparedWorktree(
                path=worktree,
                branch=f"sync/export-parent-{oid_a[:12]}",
                staged_paths=(PurePosixPath("README.rst"),),
                base_oid=oid_a,
                target_oid=oid_b,
            )

        monkeypatch.setattr(cli_mod, "prepare_export", prepare_export)
    else:

        def prepare_ack(parent: Path, manifest: Manifest) -> AckResult:
            return AckResult(public_oid=oid_b, staged_path=PurePosixPath("public"))

        monkeypatch.setattr(cli_mod, "prepare_ack", prepare_ack)

    _install_manifest(cli_repo, cli_repo.public_remote.as_uri())

    exit_code = run_cli([command], parent=cli_repo.parent)
    captured = capsys.readouterr()
    stdout = captured.out
    assert stdout.endswith("\n")
    payload = stdout[:-1]
    assert payload.startswith("{")
    assert payload.endswith("}")
    assert payload == payload.strip()
    report: dict[str, Any] = json.loads(stdout)
    assert set(report) == EXPECTED_OPERATION_KEYS
    assert report["command"] == command
    assert exit_code is ExitCode.OK
    if command in {"import", "export"}:
        assert "scripts/ci/verify.sh" not in report["next_action"]
        assert "test/lint/type-check/build checks" in report["next_action"]


def test_export_cli_no_remote_mutation_and_cleanup_hint(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    cli_repo.commit_parent("README.rst", "export me\n")
    before_remote = cli_repo.remote_refs()

    exit_code = run_cli(["export"], parent=cli_repo.parent)
    captured = capsys.readouterr()
    report: dict[str, Any] = json.loads(captured.out)

    assert exit_code is ExitCode.OK
    assert set(report) == EXPECTED_OPERATION_KEYS
    assert report["command"] == "export"
    assert report["base_oid"] is not None
    assert report["target_oid"] is not None
    assert "worktree remove" in report["next_action"]
    assert str(cli_repo.public_checkout.resolve()) in report["next_action"]
    assert "git -C" in report["next_action"]
    assert Path(report["worktree"]).is_dir()
    assert cli_repo.remote_refs() == before_remote


def test_ack_cli_no_remote_mutation(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    public_oid = cli_repo.commit_public(".github/workflows/ci.yml", "name: ack-me\n")
    before_remote = cli_repo.remote_refs()

    exit_code = run_cli(["ack"], parent=cli_repo.parent)
    captured = capsys.readouterr()
    report: dict[str, Any] = json.loads(captured.out)

    assert exit_code is ExitCode.OK
    assert set(report) == EXPECTED_OPERATION_KEYS
    assert report["command"] == "ack"
    assert report["target_oid"] == public_oid
    assert report["base_oid"] == cli_repo.public_oid or report["base_oid"] is not None
    assert report["staged_paths"] == ["public"]
    assert report["next_action"] == "gitlink を commit してから status/export を再実行"
    assert cli_repo.remote_refs() == before_remote


def test_export_existing_worktree_cli_stderr_names_owner(
    cli_repo: RepoPair, manifest: Manifest, capsys: pytest.CaptureFixture[str]
) -> None:
    _install_manifest(cli_repo, manifest.public_remote)
    parent_head = cli_repo.commit_parent("README.rst", "export me\n")
    worktree = cli_repo.parent / ".worktrees" / f"public-export-{parent_head[:12]}"
    worktree.parent.mkdir(parents=True, exist_ok=True)
    worktree.mkdir()
    before_remote = cli_repo.remote_refs()

    exit_code = run_cli(["export"], parent=cli_repo.parent)
    captured = capsys.readouterr()

    assert exit_code is ExitCode.ENVIRONMENT
    assert captured.out == ""
    assert str(cli_repo.public_checkout.resolve()) in captured.err
    assert "worktree remove" in captured.err
    assert str(worktree.resolve()) in captured.err
    assert cli_repo.remote_refs() == before_remote


def test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr(
    cli_repo: RepoPair,
    manifest: Manifest,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tools.public_sync.operations as ops
    from tools.public_sync.git import RepositoryError

    _install_manifest(cli_repo, manifest.public_remote)
    parent_head = cli_repo.commit_parent("README.rst", "export me\n")
    worktree = cli_repo.parent / ".worktrees" / f"public-export-{parent_head[:12]}"
    public_abs = str(cli_repo.public_checkout.resolve())
    worktree_abs = str(worktree.resolve())
    before_remote = cli_repo.remote_refs()

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RepositoryError("simulated materialize failure")

    monkeypatch.setattr(ops, "materialize", boom)

    exit_code = run_cli(["export"], parent=cli_repo.parent)
    captured = capsys.readouterr()

    assert exit_code is ExitCode.ENVIRONMENT
    assert captured.out == ""
    assert "simulated materialize failure" in captured.err
    assert public_abs in captured.err
    assert "owner repository:" in captured.err
    assert f"git -C {public_abs} worktree remove {worktree_abs}" in captured.err
    assert worktree.is_dir()
    assert cli_repo.remote_refs() == before_remote
