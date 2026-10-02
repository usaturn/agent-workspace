#!/bin/bash
#
# .devcontainer/herdr-pr-review-launch.bash
#
# ~/bin/herdr-pr-review-launch（install_beforehand.bash が置く symlink）の実体（#510）。
# herdr-pr-review <PR> --loop の起動前チェック・デタッチ起動・監視を 1 コマンドで行う。
# symlink を解決した実体の checkout の tools/herdr_pr_review.launch を、tools/devenv の uv 環境で実行する。
# 呼び出し元の cwd は変えず、CLI オプションはそのまま渡す。起動するループは同じ checkout の
# .devcontainer/herdr-pr-review.bash に固定される（PATH に依存しない）。
# 使い方は .devcontainer/README.md の「PR レビューの一括起動（herdr-pr-review）」を参照する。

set -u

script="$(readlink -f -- "${BASH_SOURCE[0]}")" || exit 1
root="$(cd -- "$(dirname -- "$script")/.." && pwd -P)" || exit 1
PYTHONPATH="${root}${PYTHONPATH:+:${PYTHONPATH}}"
export PYTHONPATH
exec uv run --project "${root}/tools/devenv" --locked --quiet python -P -m tools.herdr_pr_review.launch "$@"
