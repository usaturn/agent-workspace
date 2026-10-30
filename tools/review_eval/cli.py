"""review-eval の CLI。終了コード: 0 成功、1 処理としての失敗、2 入力・設定の誤り。"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from tools.review_eval import shim
from tools.review_eval.config import Config, ConfigError, check_registered, load_config
from tools.review_eval.models import Observation
from tools.review_eval.store import Store, StoreError


def _config_check(args: argparse.Namespace) -> int:
    path: Path | None = Path(args.config).expanduser() if args.config else shim.config_path()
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


def _load_store(args: argparse.Namespace) -> tuple[Config, Store] | int:
    path = Path(args.config).expanduser() if args.config else shim.config_path()
    if path is None or not path.is_file():
        print("review-eval: config: 設定ファイルが無い", file=sys.stderr)
        return 2
    try:
        config = load_config(path)
        return config, Store.open(config.store)
    except (ConfigError, StoreError) as exc:
        print(f"review-eval: {exc}", file=sys.stderr)
        return 2


def _store_init(args: argparse.Namespace) -> int:
    try:
        store = Store.init(Path(args.store).expanduser())
    except StoreError as exc:
        print(f"review-eval: store: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"store": str(store.root)}, ensure_ascii=False))
    return 0


def _status(args: argparse.Namespace) -> int:
    path = Path(args.config).expanduser() if args.config else shim.config_path()
    if path is None or not path.is_file():
        print(json.dumps({"enabled": False}))
        return 0
    loaded = _load_store(args)
    if isinstance(loaded, int):
        return loaded
    config, store = loaded
    pending = [
        {"id": failure_id, "kind": failure.kind, "at": failure.at, "reason": failure.reason}
        for failure_id, failure, is_pending in store.failures()
        if is_pending
    ]
    report = {
        "enabled": config.enabled,
        "store": str(store.root),
        "observations": len(store.observations()),
        "blob_bytes": store.blob_bytes_total(),
        "pending_failures": pending,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if pending else 0


def _verify(args: argparse.Namespace) -> int:
    loaded = _load_store(args)
    if isinstance(loaded, int):
        return loaded
    problems = loaded[1].verify()
    print(json.dumps({"problems": problems}, ensure_ascii=False, indent=2))
    return 1 if problems else 0


def _restore(args: argparse.Namespace) -> int:
    loaded = _load_store(args)
    if isinstance(loaded, int):
        return loaded
    store = loaded[1]
    selected: list[Observation]
    if args.observation:
        selected = [o for o in store.observations() if o.observation_id == args.observation]
    else:
        selected = store.observations(args.repo, args.pr)
    if not selected:
        print("review-eval: restore: 対象の observation が無い", file=sys.stderr)
        return 2
    try:
        results = store.restore(selected, Path(args.dest).expanduser())
    except StoreError as exc:
        print(f"review-eval: restore: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 1 if any(r["status"] != "restored" for r in results) else 0


def _failures_ack(args: argparse.Namespace) -> int:
    loaded = _load_store(args)
    if isinstance(loaded, int):
        return loaded
    try:
        loaded[1].ack_failure(args.id, by=args.by, reason=args.reason)
    except StoreError as exc:
        print(f"review-eval: failures: {exc}", file=sys.stderr)
        return 2
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="review-eval")
    sub = parser.add_subparsers(dest="command", required=True)
    config_parser = sub.add_parser("config")
    config_sub = config_parser.add_subparsers(dest="config_command", required=True)
    check = config_sub.add_parser("check")
    check.add_argument("--config", default=None)
    check.set_defaults(handler=_config_check)
    init_parser = sub.add_parser("store").add_subparsers(dest="store_command", required=True).add_parser("init")
    init_parser.add_argument("--store", required=True)
    init_parser.set_defaults(handler=_store_init)
    for name, handler in (("status", _status), ("verify", _verify)):
        simple = sub.add_parser(name)
        simple.add_argument("--config", default=None)
        simple.set_defaults(handler=handler)
    restore = sub.add_parser("restore")
    restore.add_argument("--dest", required=True)
    target = restore.add_mutually_exclusive_group(required=True)
    target.add_argument("--observation")
    target.add_argument("--repo")
    restore.add_argument("--pr", type=int, default=None)
    restore.add_argument("--config", default=None)
    restore.set_defaults(handler=_restore)
    ack = sub.add_parser("failures").add_subparsers(dest="failures_command", required=True).add_parser("ack")
    ack.add_argument("id")
    ack.add_argument("--by", required=True)
    ack.add_argument("--reason", required=True)
    ack.add_argument("--config", default=None)
    ack.set_defaults(handler=_failures_ack)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    return args.handler(args)
