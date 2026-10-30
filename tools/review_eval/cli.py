"""review-eval の CLI。終了コード: 0 成功、1 処理としての失敗、2 入力・設定の誤り。"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from tools.review_eval import shim
from tools.review_eval.config import ConfigError, check_registered, load_config


def _config_check(args: argparse.Namespace) -> int:
    path: Path | None = Path(args.config) if args.config else shim.config_path()
    report: dict[str, object] = {"config_path": None if path is None else str(path), "enabled": False, "sources": []}
    if path is not None and path.is_file():
        try:
            config = load_config(path)
            if config.enabled:
                check_registered(config)
        except ConfigError as exc:
            print(f"review-eval: config: {exc}", file=sys.stderr)
            return 2
        report["enabled"] = config.enabled
        report["sources"] = [source.model_dump(mode="json") for source in config.sources]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="review-eval")
    sub = parser.add_subparsers(dest="command", required=True)
    config_parser = sub.add_parser("config")
    config_sub = config_parser.add_subparsers(dest="config_command", required=True)
    check = config_sub.add_parser("check")
    check.add_argument("--config", default=None)
    check.set_defaults(handler=_config_check)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    return args.handler(args)
