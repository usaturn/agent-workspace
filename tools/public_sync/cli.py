from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

from tools.public_sync.git import RepositoryError, gitlink_oid, run_git
from tools.public_sync.manifest import ManifestError, load_manifest
from tools.public_sync.model import (
    AckResult,
    BootstrapResult,
    ExitCode,
    Manifest,
    PreparedWorktree,
    StateReport,
    SyncState,
)
from tools.public_sync.operations import (
    AckRequired,
    MergeConflictError,
    UnsafeSyncError,
    bootstrap_failure_suffix,
)
from tools.public_sync.safety import ScannerUnavailableError, SecretLeakError
from tools.public_sync.snapshot import UnsafeEntryError
from tools.public_sync.state import classify_state

# Operation callables are module attributes so tests can monkeypatch them
# before operations.py is fully implemented (Tasks 6–7).
prepare_import: Callable[[Path, Manifest], PreparedWorktree]
prepare_export: Callable[[Path, Manifest], PreparedWorktree]
prepare_ack: Callable[[Path, Manifest], AckResult]
prepare_bootstrap_export: Callable[[Path, Path, Manifest], BootstrapResult]


def _missing_operation(name: str) -> Callable[..., Any]:
    def _raiser(*_args: object, **_kwargs: object) -> Any:
        raise RepositoryError(f"operation {name!r} is not available")

    return _raiser


try:
    from tools.public_sync import operations as _ops
except ImportError:  # pragma: no cover - operations land in Task 6+
    prepare_import = _missing_operation("import")
    prepare_export = _missing_operation("export")
    prepare_ack = _missing_operation("ack")
    prepare_bootstrap_export = _missing_operation("bootstrap_export")
else:
    prepare_import = _ops.prepare_import
    prepare_export = _ops.prepare_export
    prepare_ack = _ops.prepare_ack
    prepare_bootstrap_export = _ops.prepare_bootstrap_export

_DEFAULT_MANIFEST = Path("sync/public-files.toml")
_VERIFY_NEXT = (
    "Run the applicable test/lint/type-check/build checks in the prepared worktree, "
    "review staged changes, then commit and push manually."
)
_ACK_NEXT = "gitlink を commit してから status/export を再実行"


def _import_cleanup(worktree: Path) -> str:
    return f"git worktree remove {worktree.resolve()}"


def _export_cleanup(parent: Path, public_rel: PurePosixPath, worktree: Path) -> str:
    public = (parent / Path(*public_rel.parts)).resolve()
    return f"git -C {public} worktree remove {worktree.resolve()}"


def status_exit_code(state: SyncState, *, ci: bool = False) -> ExitCode:
    """Map a classified state to a process exit code.

    ``ci=True`` is reserved for Phase 3 ``status --ci`` (export-required is OK).
    """
    if ci:
        if state is SyncState.SYNCHRONIZED or state is SyncState.EXPORT_REQUIRED:
            return ExitCode.OK
        if state is SyncState.IMPORT_REQUIRED:
            return ExitCode.ACTION_REQUIRED
        return ExitCode.UNSAFE

    if state is SyncState.SYNCHRONIZED:
        return ExitCode.OK
    if state is SyncState.EXPORT_REQUIRED or state is SyncState.IMPORT_REQUIRED:
        return ExitCode.ACTION_REQUIRED
    return ExitCode.UNSAFE


def _next_action_for(report: StateReport) -> str | None:
    if report.state is SyncState.SYNCHRONIZED:
        return None
    if report.state is SyncState.EXPORT_REQUIRED:
        return "export"
    if report.state is SyncState.IMPORT_REQUIRED:
        if "ack allowed" in report.reason:
            return "ack"
        return "import"
    return "investigate"


def _status_payload(report: StateReport) -> dict[str, Any]:
    return {
        "state": report.state.value,
        "gitlink": report.refs.gitlink_oid if report.refs is not None else None,
        "public_head": (report.refs.remote_main_oid if report.refs is not None else None),
        "reason": report.reason,
        "next_action": _next_action_for(report),
    }


def _print_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _manifest_path(parent: Path) -> Path:
    return parent / _DEFAULT_MANIFEST


def _cmd_status(parent: Path, *, ci: bool = False) -> ExitCode:
    manifest = load_manifest(_manifest_path(parent))
    report = classify_state(parent, manifest)
    _print_json(_status_payload(report))
    return status_exit_code(report.state, ci=ci)


def _operation_payload_from_prepared(
    command: str,
    prepared: PreparedWorktree,
    *,
    cleanup: str,
) -> dict[str, Any]:
    return {
        "command": command,
        "worktree": str(prepared.path.resolve()),
        "branch": prepared.branch,
        "staged_paths": [path.as_posix() for path in prepared.staged_paths],
        "base_oid": prepared.base_oid,
        "target_oid": prepared.target_oid,
        "next_action": f"{_VERIFY_NEXT} Cleanup when finished: {cleanup}",
    }


def _operation_payload_from_ack(parent: Path, result: AckResult, *, base_oid: str | None) -> dict[str, Any]:
    branch_result = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=parent,
        check=False,
        capture_output=True,
        text=True,
    )
    branch = branch_result.stdout.strip() or None
    return {
        "command": "ack",
        "worktree": str(parent.resolve()),
        "branch": branch,
        "staged_paths": [result.staged_path.as_posix()],
        "base_oid": base_oid,
        "target_oid": result.public_oid,
        "next_action": _ACK_NEXT,
    }


def _cmd_import(parent: Path) -> ExitCode:
    manifest = load_manifest(_manifest_path(parent))
    prepared = prepare_import(parent, manifest)
    cleanup = _import_cleanup(prepared.path)
    _print_json(_operation_payload_from_prepared("import", prepared, cleanup=cleanup))
    return ExitCode.OK


def _operation_payload_from_bootstrap(
    prepared: BootstrapResult,
    *,
    target_oid: str,
) -> dict[str, Any]:
    return {
        "command": "export",
        "worktree": str(prepared.destination.resolve()),
        "branch": "main",
        "staged_paths": [path.as_posix() for path in prepared.staged_paths],
        "base_oid": None,
        "target_oid": target_oid,
        "next_action": _VERIFY_NEXT,
    }


def _resolve_manifest(parent: Path, manifest: Manifest | None) -> Manifest:
    if manifest is not None:
        return manifest
    return load_manifest(_manifest_path(parent))


def _cmd_export(
    parent: Path,
    *,
    bootstrap_to: Path | None = None,
    manifest: Manifest | None = None,
) -> ExitCode:
    loaded = _resolve_manifest(parent, manifest)
    if bootstrap_to is not None:
        prepared = prepare_bootstrap_export(parent, bootstrap_to, loaded)
        try:
            target_oid = run_git(parent, "rev-parse", "HEAD")
        except RepositoryError as error:
            raise RepositoryError(f"{error}; {bootstrap_failure_suffix(prepared.destination)}") from error
        _print_json(_operation_payload_from_bootstrap(prepared, target_oid=target_oid))
        return ExitCode.OK

    prepared = prepare_export(parent, loaded)
    cleanup = _export_cleanup(parent, loaded.public_path, prepared.path)
    _print_json(_operation_payload_from_prepared("export", prepared, cleanup=cleanup))
    return ExitCode.OK


def _cmd_ack(parent: Path, *, manifest: Manifest | None = None) -> ExitCode:
    loaded = _resolve_manifest(parent, manifest)
    # Capture gitlink before ack stages a new one, when available.
    try:
        base_oid: str | None = gitlink_oid(parent, loaded.public_path)
    except RepositoryError:
        base_oid = None
    result = prepare_ack(parent, loaded)
    _print_json(_operation_payload_from_ack(parent, result, base_oid=base_oid))
    return ExitCode.OK


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="public_sync")
    sub = parser.add_subparsers(dest="command", required=True)

    status_parser = sub.add_parser("status", help="Report public synchronization state")
    status_parser.add_argument(
        "--ci",
        action="store_true",
        help="CI exit mapping (export-required is success)",
    )

    sub.add_parser("import", help="Prepare public shared changes for parent import")
    export_parser = sub.add_parser("export", help="Prepare parent shared changes for public export")
    export_parser.add_argument(
        "--bootstrap-to",
        type=Path,
        default=None,
        metavar="ABSOLUTE_PATH",
        help="Materialize shared files into a clean unborn public clone (no commit/push)",
    )
    sub.add_parser("ack", help="Advance the public gitlink after validation")
    return parser


def run_cli(
    argv: list[str] | None = None,
    *,
    parent: Path | None = None,
    manifest: Manifest | None = None,
) -> ExitCode:
    parser = _build_parser()
    args = parser.parse_args(argv)
    root = parent if parent is not None else Path.cwd()

    try:
        if args.command == "status":
            return _cmd_status(root, ci=bool(args.ci))
        if args.command == "import":
            return _cmd_import(root)
        if args.command == "export":
            return _cmd_export(root, bootstrap_to=args.bootstrap_to, manifest=manifest)
        if args.command == "ack":
            return _cmd_ack(root, manifest=manifest)
        parser.error(f"unknown command: {args.command}")
    except AckRequired as error:
        print(f"error: {error}", file=sys.stderr)
        return ExitCode.ACTION_REQUIRED
    except (MergeConflictError, UnsafeSyncError, SecretLeakError) as error:
        print(f"error: {error}", file=sys.stderr)
        return ExitCode.UNSAFE
    except ScannerUnavailableError as error:
        print(f"error: {error}", file=sys.stderr)
        return ExitCode.ENVIRONMENT
    except (ManifestError, RepositoryError, UnsafeEntryError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return ExitCode.ENVIRONMENT

    return ExitCode.ENVIRONMENT  # pragma: no cover


def main(argv: list[str] | None = None) -> int:
    return int(run_cli(argv))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
