#!/usr/bin/env bash
# repo-create の post_generate が生成時に 1 回だけ実行する。最後に自分を消す。
# リポジトリ名は helper の展開時に下の {{name}} が置き換わる（post_generate の引数は置き換わらない）。
set -euo pipefail

repo_name='{{name}}'

# 配布名: 末尾の区切り文字を除く（先頭は helper が英数字に限っている）。
dist="$(printf '%s' "$repo_name" | sed -E 's/[._-]+$//')"

# import 名: 小文字にして区切り文字を _ に変える。数字始まり・予約語・標準ライブラリ名を補正する。
module="$(printf '%s' "$dist" | tr '[:upper:]' '[:lower:]' | tr '.-' '__')"
case "$module" in
    [0-9]*) module="tool_$module" ;;
esac
reserved="$(uv run --no-project --python 3.14 python -I -c '
import keyword
import sys

name = sys.argv[1]
print("yes" if keyword.iskeyword(name) or keyword.issoftkeyword(name) or name in sys.stdlib_module_names else "no")
' "$module")"
if [[ "$reserved" == yes ]]; then
    module="${module}_tool"
fi

if [[ "$module" != package ]]; then
    mv -- src/package "src/$module"
fi
while IFS= read -r -d '' file; do
    mv -- "$file" "${file%.in}"
done < <(find . -path ./.git -prune -o -name '*.in' -type f -print0)

while IFS= read -r -d '' file; do
    sed -i -e "s/@DIST@/$dist/g" -e "s/@MODULE@/$module/g" "$file"
done < <(find pyproject.toml docs src tests -type f \( -name '*.py' -o -name '*.md' -o -name '*.toml' \) -print0)

uv lock --quiet
rm -- "$0"
