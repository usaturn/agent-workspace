"""review-eval の CLI。終了コード: 0 成功、1 処理としての失敗、2 入力・設定の誤り。"""

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from tools.review_eval import shim
from tools.review_eval.capture import (
    QUIET_STATUSES,
    CaptureError,
    VirtualRecord,
    collect,
    identify_review_dir,
    valid_virtual_path,
)
from tools.review_eval.config import ROUTES, Config, ConfigError, Route, check_registered, load_config
from tools.review_eval.inventory import inventory, reconcile, review_dirs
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


def _hook(args: argparse.Namespace) -> int:
    """保存点からの収集。`disabled`・`out_of_scope`・`captured` は 0、それ以外は 1。"""
    if (args.repo is None) != (args.pr is None):
        print("review-eval: hook: --repo と --pr は一緒に指定する", file=sys.stderr)
        return 2
    context: dict[str, object] | None = None
    if args.context_json is not None:
        try:
            value: object = json.loads(args.context_json)
        except ValueError:
            value = None
        if not isinstance(value, dict):
            print("review-eval: hook: --context-json は JSON のオブジェクトにする", file=sys.stderr)
            return 2
        context = cast(dict[str, object], value)
    records: list[VirtualRecord] = []
    for argument in args.record:
        vpath, separator, file = str(argument).partition("=")
        if not separator or not valid_virtual_path(vpath) or not file:
            print(
                "review-eval: hook: --record は @VPATH=FILE の形にする（VPATH は空・. 始まりの要素を含まない）",
                file=sys.stderr,
            )
            return 2
        try:
            records.append(VirtualRecord(vpath, Path(file).expanduser().read_bytes()))
        except OSError as exc:
            print(f"review-eval: failed: --record のファイルを読めない（{type(exc).__name__}）", file=sys.stderr)
            return 1
    report = collect(
        route=args.route,
        event=args.event,
        review_dir=None if args.review_dir is None else Path(args.review_dir).expanduser(),
        files=[Path(file).expanduser() for file in args.file],
        records=records,
        repository=args.repo,
        pr=args.pr,
        context=context,
        trigger="save",
    )
    return 0 if report.status in QUIET_STATUSES else 1


def _ingest_route(config: Config, directory: Path) -> Route:
    """経路の範囲の確認に使う経路（取ったファイルの経路はパスの規則で決まる）。"""
    try:
        repository, _, _ = identify_review_dir(config.workspace_root, directory)
    except CaptureError:
        return ROUTES[0]
    source = config.source_for(repository)
    return ROUTES[0] if source is None else source.routes[0]


def _ingest(args: argparse.Namespace) -> int:
    """手動の取り込み（trigger: manual）。結果を JSON で出し、`captured` 以外を含めば 1。"""
    path = Path(args.config).expanduser() if args.config else shim.config_path()
    if path is None or not path.is_file():
        print("review-eval: config: 設定ファイルが無い", file=sys.stderr)
        return 2
    try:
        config = load_config(path)
    except ConfigError as exc:
        print(f"review-eval: config: {exc}", file=sys.stderr)
        return 2
    if args.review_dir is not None:
        if args.pr is not None:
            print("review-eval: ingest: --pr は --repo と一緒に指定する", file=sys.stderr)
            return 2
        directories: list[Path] | None = [Path(args.review_dir).expanduser()]
    else:
        directories = review_dirs(config, args.repo, args.pr)
    if directories is None:
        print("review-eval: ingest: --repo は <owner>/<repo> の形にする", file=sys.stderr)
        return 2
    results: list[dict[str, object]] = []
    for directory in directories:
        report = collect(
            route=_ingest_route(config, directory),
            event="ingest",
            review_dir=directory,
            trigger="manual",
            config_path=path,
        )
        results.append({"review_dir": str(directory), **dataclasses.asdict(report)})
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(result["status"] in QUIET_STATUSES for result in results) else 1


def _inventory(args: argparse.Namespace) -> int:
    loaded = _load_store(args)
    if isinstance(loaded, int):
        return loaded
    print(json.dumps(inventory(loaded[1], args.repo, args.pr), ensure_ascii=False, indent=2))
    return 0


def _reconcile(args: argparse.Namespace) -> int:
    """未観測・未処理・失われた版のどれかが（`--apply` の後も）残れば 1。"""
    path = Path(args.config).expanduser() if args.config else shim.config_path()
    loaded = _load_store(args)
    if isinstance(loaded, int):
        return loaded
    config, store = loaded
    report = reconcile(store, config, repository=args.repo, apply=args.apply, config_path=path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["unobserved"] or report["pending_failures"] or report["lost_revisions"] else 0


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
    hook = sub.add_parser("hook")
    hook.add_argument("--route", required=True, choices=ROUTES)
    hook.add_argument("--event", required=True)
    hook.add_argument("--review-dir", default=None)
    hook.add_argument("--file", action="append", default=[])
    hook.add_argument("--record", action="append", default=[])
    hook.add_argument("--repo", default=None)
    hook.add_argument("--pr", type=int, default=None)
    hook.add_argument("--context-json", default=None)
    hook.set_defaults(handler=_hook)
    ingest = sub.add_parser("ingest")
    ingest_target = ingest.add_mutually_exclusive_group(required=True)
    ingest_target.add_argument("--review-dir")
    ingest_target.add_argument("--repo")
    ingest.add_argument("--pr", type=int, default=None)
    ingest.add_argument("--config", default=None)
    ingest.set_defaults(handler=_ingest)
    listing = sub.add_parser("inventory")
    listing.add_argument("--repo", required=True)
    listing.add_argument("--pr", type=int, required=True)
    listing.add_argument("--config", default=None)
    listing.set_defaults(handler=_inventory)
    check_missing = sub.add_parser("reconcile")
    check_missing.add_argument("--repo", default=None)
    check_missing.add_argument("--apply", action="store_true")
    check_missing.add_argument("--config", default=None)
    check_missing.set_defaults(handler=_reconcile)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    return args.handler(args)
