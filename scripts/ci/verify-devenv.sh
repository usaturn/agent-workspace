#!/usr/bin/env bash
set -euo pipefail
if (($# != 0)); then
    printf 'usage: %s\n' "$0" >&2
    exit 64
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
project="$root/tools/devenv"
for required in "$project/pyproject.toml" "$project/uv.lock" "$root/tools/devenv/tests" "$root/tools/devenv_migration/tests" "$root/.agents"; do
    if [[ ! -e "$required" ]]; then
        printf 'missing: %s\n' "$required" >&2
        exit 66
    fi
done
cd -- "$root"
uv sync --project "$project" --locked
uv run --project "$project" --no-sync ruff check --config "$project/pyproject.toml" tools/devenv tools/devenv_migration .agents
uv run --project "$project" --no-sync ruff format --check --config "$project/pyproject.toml" tools/devenv tools/devenv_migration .agents
uv run --project "$project" --no-sync pyright --project "$project/pyproject.toml"
uv run --project "$project" --no-sync pytest -c "$project/pyproject.toml" tools/devenv/tests tools/devenv_migration/tests .agents
