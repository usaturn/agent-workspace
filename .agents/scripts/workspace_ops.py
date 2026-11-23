"""登録先の照会と作業用 worktree の確認。"""

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Never

TOOL_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOL_ROOT))

from tools.workspace.errors import WorkspaceError  # noqa: E402
from tools.workspace.git import reject_git_location_overrides  # noqa: E402
from tools.workspace.locate import working_root  # noqa: E402
from tools.workspace.registry import load_registry  # noqa: E402


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.exit(2, "workspace-ops: 引数が不正\n")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(add_help=False, allow_abbrev=False, description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    route = subcommands.add_parser("route", add_help=False, allow_abbrev=False)
    route.add_argument("--registry", type=Path, required=True)
    route.add_argument("query", choices=("which", "show"))
    route.add_argument("target")

    check = subcommands.add_parser("assert-working-root", add_help=False, allow_abbrev=False)
    check.add_argument("--cwd", type=Path, required=True)
    check.add_argument("--name", required=True)
    return parser


def _route(registry: Path, query: str, target: str) -> None:
    reject_git_location_overrides()
    if not registry.is_absolute() or (query == "which" and not Path(target).is_absolute()):
        raise WorkspaceError("絶対パスが必要")
    if target.startswith("-"):
        raise WorkspaceError("登録先の指定が不正")
    result = subprocess.run(
        [sys.executable, "-m", "tools.workspace", "--registry", str(registry), query, target],
        capture_output=True,
    )
    if result.returncode or result.stderr:
        raise WorkspaceError("登録先の照会に失敗")
    sys.stdout.buffer.write(result.stdout)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if Path.cwd() != TOOL_ROOT:
            raise WorkspaceError("TOOL_ROOT からの実行が必要")
        if args.command == "route":
            _route(args.registry, args.query, args.target)
        else:
            if not args.cwd.is_absolute():
                raise WorkspaceError("絶対パスが必要")
            working_root(load_registry(TOOL_ROOT / "projects.toml"), args.cwd, args.name)
    except OSError, ValueError, WorkspaceError:
        print(f"workspace-ops: {args.command} の確認に失敗", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
