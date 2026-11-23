#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

./scripts/check-common.sh

# 言語を決めたら、その言語の lint・型検査・テストをここに足す（docs/development.md）。
