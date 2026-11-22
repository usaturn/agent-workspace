#!/usr/bin/env bash
# 言語に依らない共通の検査。scripts/verify.sh が最初に実行する。
set -euo pipefail
cd "$(dirname "$0")/.."

empty_tree="$(git hash-object -t tree /dev/null)"
git diff --check "$empty_tree" HEAD
git diff --check --cached
git diff --check HEAD

# .gitignore の対象なのに追跡されているファイル（git add -f で入れた認証情報・state・生成物）を拒否する。
# 個人の設定で結果が変わらないよう、リポジトリ内の .gitignore だけを使う。
forbidden="$(git ls-files --cached --ignored --exclude-per-directory=.gitignore)"
if [[ -n "$forbidden" ]]; then
    printf '.gitignore の対象なのに追跡されているファイルがあります:\n%s\n' "$forbidden" >&2
    exit 1
fi
