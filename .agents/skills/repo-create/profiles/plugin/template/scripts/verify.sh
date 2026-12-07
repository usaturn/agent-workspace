#!/bin/sh
set -eu
ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"
NAME='{{name}}'

git diff --check HEAD
ignored=$(git ls-files -ci --exclude-standard)
if [ -n "$ignored" ]; then
    printf 'tracked files are ignored by .gitignore:\n%s\n' "$ignored" >&2
    exit 1
fi
if ! resoloop help 2>/dev/null | grep -q 'plugin install'; then
    echo 'resoloop with plugin support (>= 0.2.0, plugin install) is required' >&2
    exit 1
fi
case "$ROOT" in
    *[!A-Za-z0-9._/-]*)
        echo "cannot build a file:// URL for $ROOT (only A-Za-z0-9._/- are supported)" >&2
        exit 1
        ;;
esac

TMP=$(mktemp -d)
trap 'rm -rf -- "$TMP"' EXIT
resoloop init "$TMP/local" >/dev/null
resoloop plugin install "$ROOT" --project "$TMP/local" >/dev/null
resoloop --project "$TMP/local" "$NAME" >/dev/null
resoloop uix recipe describe "$NAME:card" --project "$TMP/local" >/dev/null
resoloop init "$TMP/git" >/dev/null
resoloop plugin install "file://$ROOT" --ref "$(git rev-parse HEAD)" --project "$TMP/git" >/dev/null
resoloop --project "$TMP/git" "$NAME" >/dev/null
echo "verify: ok"
