#!/usr/bin/env bash
set -euo pipefail
usage() {
    printf 'usage: %s [--pytest-workers <auto|positive integer>]\n' "$0" >&2
    exit 64
}
# 並列の指定は引数で受け取る。環境変数と違って子プロセスに継承されないので、
# このスクリプトを呼ぶテスト（tools/devenv/tests/test_verify_devenv.py）の中の pytest は直列のまま動く。
pytest_workers=""
while (($# > 0)); do
    case "$1" in
        --pytest-workers)
            (($# >= 2)) || usage
            [[ -z "$pytest_workers" ]] || usage
            [[ "$2" == auto || "$2" =~ ^[1-9][0-9]*$ ]] || usage
            pytest_workers="$2"
            shift 2
            ;;
        *)
            usage
            ;;
    esac
done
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

TIMEFORMAT='ty: %3R s'
time uv run --project "$project" --no-sync ty check --config-file "$root/ty.toml"

pytest_parallel=()
if [[ -n "$pytest_workers" ]]; then
    # --dist loadgroup は xdist_group の印の無いテストを既定の load と同じに分配する。
    pytest_parallel=(-n "$pytest_workers" --dist loadgroup)
fi
TIMEFORMAT='pytest: %3R s'
time uv run --project "$project" --no-sync pytest -c "$project/pyproject.toml" --rootdir "$root" "${pytest_parallel[@]}" tools/devenv/tests tools/devenv_migration/tests tools/review_triage/tests tools/agent_runner/tests tools/test_support/tests tools/workspace/tests tools/review_eval/tests .agents
