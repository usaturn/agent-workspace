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
if [[ -z "$forbidden" ]]; then
    # 作業ツリーで規則を外しても、次の commit に入る .gitignore の規則で検査する。
    tmp="$(mktemp -d)"
    trap 'rm -rf -- "${tmp:?}"' EXIT
    git ls-files --cached -z -- ':(glob)**/.gitignore' |
        git checkout-index --ignore-skip-worktree-bits --prefix="$tmp/" -z --stdin
    forbidden="$(git --work-tree="$tmp" ls-files --cached --ignored --exclude-per-directory=.gitignore)"
fi
if [[ -n "$forbidden" ]]; then
    printf '.gitignore の対象なのに追跡されているファイルがあります:\n%s\n' "$forbidden" >&2
    exit 1
fi
