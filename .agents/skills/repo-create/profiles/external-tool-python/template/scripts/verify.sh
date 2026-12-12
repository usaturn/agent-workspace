#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

./scripts/check-common.sh

uv sync --locked
uv run --locked --no-sync ruff check .
uv run --locked --no-sync ruff format --check .
uv run --locked --no-sync ty check
uv run --locked --no-sync pytest

# 配布物を作れることを確かめる。生成物は作業ツリーに残さない。
out="$(mktemp -d)"
trap 'rm -rf -- "${out:?}"' EXIT
uv build --out-dir "$out"
