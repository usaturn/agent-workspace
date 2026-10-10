"""python -m tools.workspace [--registry PATH] {list,which PATH,show KEY}。成功は JSON と終了コード 0、失敗は 2。"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from tools.workspace.errors import WorkspaceError
from tools.workspace.locate import which
from tools.workspace.registry import load_registry


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m tools.workspace", description=__doc__)
    parser.add_argument("--registry", type=Path, default=None, help="projects.toml（既定はこの checkout の root）")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="すべての登録先")
    which_parser = commands.add_parser("which", help="パスの checkout の登録先")
    which_parser.add_argument("path", type=Path)
    show_parser = commands.add_parser("show", help="名前か owner/repo の登録先")
    show_parser.add_argument("key")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        registry = load_registry(args.registry)
        payload: object
        if args.command == "list":
            payload = [entry.to_json() for entry in registry.entries]
        elif args.command == "which":
            located = which(registry, Path(args.path).absolute())
            payload = {**located.entry.to_json(), "checkout": str(located.checkout)}
        else:
            key: str = args.key
            entry = registry.find_repo(key) if "/" in key else registry.find_name(key)
            if entry is None:
                raise WorkspaceError(f"projects.toml に {key} が無い")
            payload = entry.to_json()
    except WorkspaceError as exc:
        print(f"workspace: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(payload, ensure_ascii=False))
    return 0
