#!/bin/bash
#
# .devcontainer/herdr-pr-review.bash
#
# ~/bin/herdr-pr-review（install_beforehand.bash が置く symlink）の実体（#451）。
# symlink を解決した実体の checkout の tools/herdr_pr_review を、tools/devenv の uv 環境で実行する。
# 呼び出し元の cwd は変えず、CLI オプション（--loop 等）はそのまま渡す。CLI が cwd から親リポジトリのメインの作業ツリーを求めるためである。
# python -P は -m の実行で cwd を sys.path に入れないため、別の checkout の中でも、この checkout のコードが動く。
# 使い方は .devcontainer/README.md の「PR レビューの一括起動（herdr-pr-review）」を参照する。

set -u

script="$(readlink -f -- "${BASH_SOURCE[0]}")" || exit 1
root="$(cd -- "$(dirname -- "$script")/.." && pwd -P)" || exit 1
PYTHONPATH="${root}${PYTHONPATH:+:${PYTHONPATH}}"
export PYTHONPATH
exec uv run --project "${root}/tools/devenv" --locked --quiet python -P -m tools.herdr_pr_review "$@"
