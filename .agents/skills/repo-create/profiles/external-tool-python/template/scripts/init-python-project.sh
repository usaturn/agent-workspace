#!/usr/bin/env bash
# repo-create の post_generate が生成時に 1 回だけ実行する。最後に自分を消す。
# リポジトリ名は helper の展開時に下の {{name}} が置き換わる（post_generate の引数は置き換わらない）。
set -euo pipefail

repo_name='{{name}}'

# 配布名: 末尾の区切り文字を除く（先頭は helper が英数字に限っている）。
dist="$(printf '%s' "$repo_name" | sed -E 's/[._-]+$//')"

# import 名: 小文字にして区切り文字を _ に変え、数字始まりを補正する。
module="$(printf '%s' "$dist" | tr '[:upper:]' '[:lower:]' | tr '.-' '__')"
case "$module" in
    [0-9]*) module="tool_$module" ;;
esac

# 仮の配布名で依存を解決し、プロジェクト自身を入れずに検証用の依存だけを入れる。
# 仮の pyproject.toml は下で雛形から作り直し、検査用の .venv は一時ディレクトリごと消す。
probe="$(mktemp -d)"
trap 'rm -rf -- "${probe:?}"' EXIT
probe_dist=external-tool-name-probe
sed -e "s/@DIST@/$probe_dist/g" -e 's/@MODULE@/package/g' pyproject.toml.in > pyproject.toml
uv lock --quiet
UV_PROJECT_ENVIRONMENT="$probe/.venv" uv sync --quiet --locked --no-install-project

# 生成中のソースや利用者の Python 設定を名前の判定に含めない。
root="$PWD"
lock="$root/uv.lock"
names="$(
    cd -- "$probe" && .venv/bin/python -I - "$root" "$lock" "$probe_dist" "$dist" "$module" <<'PY'
import importlib.util
import keyword
import re
import sys
import tomllib
from pathlib import Path

root, lock, probe_dist, dist, module = sys.argv[1:]
# 雛形自身の最上位のディレクトリ（tests/ など）は pytest が名前空間パッケージとして読むことがある。
top_dirs = {path.name for path in Path(root).iterdir() if path.is_dir()}
with Path(lock).open("rb") as file:
    dependencies = {pkg["name"] for pkg in tomllib.load(file)["package"]} - {probe_dist}

while re.sub(r"[-_.]+", "-", dist).lower() in dependencies:
    dist += "-tool"

while (
    keyword.iskeyword(module)
    or keyword.issoftkeyword(module)
    or module in {"sitecustomize", "usercustomize"}
    or module in top_dirs
    or importlib.util.find_spec(module) is not None
):
    module += "_tool"

print(dist, module)
PY
)"
read -r dist module <<< "$names"

if [[ "$module" != package ]]; then
    mv -- src/package "src/$module"
fi
while IFS= read -r -d '' file; do
    mv -- "$file" "${file%.in}"
done < <(find . -path ./.git -prune -o -name '*.in' -type f -print0)

while IFS= read -r -d '' file; do
    sed -i -e "s/@DIST@/$dist/g" -e "s/@MODULE@/$module/g" "$file"
done < <(find pyproject.toml docs src tests -type f \( -name '*.py' -o -name '*.md' -o -name '*.toml' \) -print0)

# 置き換え後の import 名の長さに合わせ、生成した pyproject.toml の設定で整形する。
"$probe/.venv/bin/ruff" check --no-cache --fix --select I src tests
"$probe/.venv/bin/ruff" format --no-cache src tests

uv lock --quiet
rm -- "$0"
