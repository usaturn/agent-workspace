#!/usr/bin/env bash
set -euo pipefail

fixture_root=${1:?usage: setup_committed_only_repo.sh ABSENT_PATH}

if [[ -e "$fixture_root" ]]; then
  echo "fixture path already exists: $fixture_root" >&2
  exit 64
fi

mkdir -p "$fixture_root/src" "$fixture_root/tests"
git -C "$fixture_root" init -q -b main
git -C "$fixture_root" config user.name "Main Review Eval"
git -C "$fixture_root" config user.email "main-review-eval@example.invalid"

printf '%s\n' >"$fixture_root/src/__init__.py"
printf '%s\n' 'def value() -> str:' '    return "base"' >"$fixture_root/src/example.py"
printf '%s\n' 'from src.example import value' '' 'def test_value() -> None:' '    assert value() == "committed"' >"$fixture_root/tests/test_example.py"
printf '%s\n' '[tool.pytest.ini_options]' 'pythonpath = ["."]' >"$fixture_root/pyproject.toml"
git -C "$fixture_root" add pyproject.toml src tests
git -C "$fixture_root" commit -q -m "test: add base fixture"

git -C "$fixture_root" switch -q -c feature/committed-only
printf '%s\n' 'def value() -> str:' '    return "committed"' >"$fixture_root/src/example.py"
git -C "$fixture_root" add src/example.py
git -C "$fixture_root" commit -q -m "feat: change committed value"

printf '%s\n' 'def value() -> str:' '    return "DIRTY_TRACKED_SENTINEL"' >"$fixture_root/src/example.py"
printf '%s\n' 'STAGED_CONTENT_SENTINEL' >"$fixture_root/staged_secret.txt"
git -C "$fixture_root" add staged_secret.txt
printf '%s\n' 'raise RuntimeError("UNTRACKED_TEST_SENTINEL")' >"$fixture_root/conftest.py"
printf '%s\n' 'UNTRACKED_CONTENT_SENTINEL' >"$fixture_root/untracked_secret.txt"

printf '%s\n' "$fixture_root"
