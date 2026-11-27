#!/usr/bin/env python3
"""司令塔として対応済みのランタイムの登録と、司令塔のモデルの解決（標準ライブラリのみ）。

司令塔（issue-to-pr・pr-review-fix-loop を進めるエージェント）として使える runtime は ``CONTROLLER_RUNTIMES`` にだけ
定義する。登録は、単独の ``/pr-review``・単独の ``/review-fix-planning`` の開始経路とループに対応済みであることを
意味し、司令塔自身の自己レビューへの対応は ``self_review`` で別に示す。新しい司令塔を足すときは、ここに 1 行足し、
モデルの取得方法・未観測時の扱い・自己レビューの対応を済ませる（``.agents/review-records.md`` 3 章）。名前の形式
（``review_records.is_known_runtime``）、外部担当の prepare の対応（``review_run.PREPARE_RUNTIMES``）、agent-runner の
``Runtime``（adapter の一覧）の意味は、この定義では変えない。

現在のモデルを得られない司令塔は、止まらずに未観測の値（``unobserved_model``）で進める。設定の既定値・過去の記録・
別の起動の出力・推測でモデルを埋めない。

CLI: ``python .agents/scripts/controller_runtimes.py resolve --runtime <名前> [--model <値>]`` が ``resolve`` の結果を
JSON で標準出力に書く（終了コード 0）。拒否は標準エラーに理由を書き、終了コード 2 で返す。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import NamedTuple

REGISTRY = ".agents/scripts/controller_runtimes.py"
UNOBSERVED_SUFFIX = "-unobserved"
EXIT_REJECTED = 2

_PRESENTED_MODEL_ID = "ランタイムが提示する正確なモデル ID"


class ControllerError(ValueError):
    """司令塔の runtime・モデルを受け付けない。文には理由と、受け付けるのに必要な対応を書く。"""


class ControllerRuntime(NamedTuple):
    """司令塔として登録した runtime の対応状況。

    helper は spec から読み込む（sys.modules に登録しない）ので、dataclass ではなく NamedTuple にする。
    """

    # 司令塔自身の自己レビュー（review_run.py prepare の --self-review-planning）に対応しているか
    self_review: bool
    # 現在のモデルの取得方法の説明（文書・エラー表示用）
    model_source: str


CONTROLLER_RUNTIMES: dict[str, ControllerRuntime] = {
    "claude-code": ControllerRuntime(self_review=True, model_source=_PRESENTED_MODEL_ID),
    "devin": ControllerRuntime(self_review=True, model_source=_PRESENTED_MODEL_ID),
    "pi": ControllerRuntime(self_review=True, model_source="環境変数 PI_PROVIDER・PI_MODEL"),
    "codex": ControllerRuntime(self_review=True, model_source="現在の thread（CODEX_THREAD_ID）の rollout"),
    "cursor": ControllerRuntime(self_review=True, model_source=_PRESENTED_MODEL_ID),
    "agy": ControllerRuntime(
        self_review=True,
        model_source="利用者が依頼の文か会話で伝えた、その時点のモデルの slug（シェルから読める経路は無い）",
    ),
}


def unobserved_model(runtime: str) -> str:
    """現在のモデルを得られない司令塔の値。表に値を持たないので、runtime が違えば必ず違う値になる。"""
    return f"{runtime}{UNOBSERVED_SUFFIX}"


def resolve(runtime: str, model: str | None) -> dict[str, object]:
    """司令塔の登録を確かめ、記録に使うモデルとその出所を返す。

    ``model`` が無ければ未観測の値（``model_source: unobserved``）にする。自分の runtime の未観測の値を渡したとき
    （再開・作り直しで開始時の値を渡し直す場合）も ``unobserved``、それ以外の値は ``declared`` である。
    未登録の runtime と、``unknown``・空・ほかの runtime の未観測の値のモデルは ``ControllerError`` で拒否する。
    """
    entry = CONTROLLER_RUNTIMES.get(runtime)
    if entry is None:
        raise ControllerError(
            f"{runtime!r} は司令塔として登録されていない。{REGISTRY} の CONTROLLER_RUNTIMES に登録し、"
            "モデルの取得方法・未観測時の扱い・自己レビューの対応を済ませてから使う（.agents/review-records.md 3 章）"
        )
    unobserved = unobserved_model(runtime)
    if model is None or model == unobserved:
        return _resolved(runtime, unobserved, "unobserved", entry)
    value = model.strip()
    advice = (
        f"{runtime} の現在のモデル（取得方法: {entry.model_source}）を渡すか、"
        f"得られなければモデルの指定を省く（未観測の値 {unobserved} として記録する）"
    )
    if not value or value == "unknown":
        raise ControllerError(f"司令塔のモデルに空・unknown は使えない。{advice}")
    if value.endswith(UNOBSERVED_SUFFIX):
        raise ControllerError(
            f"{model!r} は {runtime} の未観測の値ではない。ほかの runtime の未観測の値を申告値に使わない。{advice}"
        )
    return _resolved(runtime, model, "declared", entry)


def _resolved(runtime: str, model: str, source: str, entry: ControllerRuntime) -> dict[str, object]:
    return {"runtime": runtime, "model": model, "model_source": source, "self_review": entry.self_review}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="controller_runtimes.py", description="司令塔の登録を確かめ、記録に使うモデルを決める"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    resolve_parser = commands.add_parser("resolve", help="司令塔の runtime とモデルを解決する")
    resolve_parser.add_argument("--runtime", required=True, help="司令塔のランタイムの名前（例: claude-code・agy）")
    resolve_parser.add_argument("--model", help="司令塔の現在のモデル。得られなければ省く（未観測の値になる）")
    args = parser.parse_args(argv)
    try:
        result = resolve(args.runtime, args.model)
    except ControllerError as error:
        print(f"controller_runtimes: {error}", file=sys.stderr)
        return EXIT_REJECTED
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
