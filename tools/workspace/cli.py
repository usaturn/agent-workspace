"""python -m tools.workspace [--registry PATH] {list,which PATH,show KEY,prepare [NAME ...]}。

成功は JSON と終了コード 0、失敗は 2。prepare は、失敗した登録先があれば要約の JSON を出したうえで終了コード 2 にする。
名前を指定しない prepare は、auto_prepare = false の登録を準備せず deferred にする（失敗には数えない）。
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from tools.workspace.errors import WorkspaceError
from tools.workspace.locate import which
from tools.workspace.prepare import prepare_projects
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
    prepare_parser = commands.add_parser("prepare", help="プロジェクトの clone を用意し、setup を実行する")
    prepare_parser.add_argument(
        "names", nargs="*", metavar="NAME", help="プロジェクトの名前（既定は auto_prepare = false を除くすべて）"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        registry = load_registry(args.registry)
        payload: object
        if args.command == "prepare":
            outcomes = prepare_projects(registry, args.names or None)
            print(json.dumps([outcome.to_json() for outcome in outcomes], ensure_ascii=False))
            failed = [outcome.name for outcome in outcomes if outcome.state == "failed"]
            if failed:
                print(f"workspace: prepare: 失敗した登録先: {', '.join(failed)}", file=sys.stderr)
                return 2
            return 0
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
