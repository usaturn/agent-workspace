#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

git ls-files --error-unmatch -- .gitignore books.toml game.toml scripts/check_metadata.py >/dev/null
# 下の判定は作業ツリーの .gitignore を読む。無いと、何も見つけずに成功する。
if [[ ! -f .gitignore ]]; then
    printf '.gitignore が作業ツリーにありません。\n' >&2
    exit 1
fi

# Git に入れないものは .gitignore にだけ書く。利用者の設定で結果が変わらないよう、リポジトリ内の規則だけを使う。
forbidden="$(git -c core.quotePath=false ls-files --cached --ignored --exclude-per-directory=.gitignore)"
if [[ -n "$forbidden" ]]; then
    printf 'Git に入れないファイルが追跡されています:\n%s\n' "$forbidden" >&2
    printf 'git rm --cached で外してください。commit 済みなら、push の前に履歴からも取り除いてください。\n' >&2
    exit 1
fi

git diff --check "$(git hash-object -t tree /dev/null)"
uv run --no-project --python '>=3.14' python scripts/check_metadata.py
