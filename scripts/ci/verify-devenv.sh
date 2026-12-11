#!/usr/bin/env bash
set -euo pipefail
if (($# != 0)); then
    printf 'usage: %s\n' "$0" >&2
    exit 64
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
project="$root/tools/devenv"
for required in "$project/pyproject.toml" "$project/uv.lock" "$root/tools/devenv/tests" "$root/tools/devenv_migration/tests" "$root/tools/review_triage/tests" "$root/tools/agent_runner/tests" "$root/tools/test_support/tests" "$root/tools/workspace/tests" "$root/tools/review_eval/tests" "$root/.agents"; do
    if [[ ! -e "$required" ]]; then
        printf 'missing: %s\n' "$required" >&2
        exit 66
    fi
done
cd -- "$root"
uv sync --project "$project" --locked
ruff_paths=(tools/devenv tools/devenv_migration tools/review_triage tools/agent_runner tools/test_support tools/workspace tools/review_eval .agents)
TIMEFORMAT='Ruff: %3R s'
time {
    uv run --project "$project" --no-sync ruff check --config "$project/pyproject.toml" "${ruff_paths[@]}"
    uv run --project "$project" --no-sync ruff format --check --config "$project/pyproject.toml" "${ruff_paths[@]}"
}

TIMEFORMAT='Pyright: %3R s'
time uv run --project "$project" --no-sync pyright --project "$project/pyproject.toml"

TIMEFORMAT='pytest: %3R s'
time uv run --project "$project" --no-sync pytest -c "$project/pyproject.toml" --rootdir "$root" tools/devenv/tests tools/devenv_migration/tests tools/review_triage/tests tools/agent_runner/tests tools/test_support/tests tools/workspace/tests tools/review_eval/tests .agents
