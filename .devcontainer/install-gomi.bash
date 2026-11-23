#!/bin/bash

set -euo pipefail

readonly GOMI_VERSION="1.11.0"
readonly GOMI_ARCHIVE_SHA256="2f7562a82485e83953e7a047ac69b198703179970324ca3f67ae99f0247b7eb4"

echo "Installing gomi ${GOMI_VERSION}..."
gomi_tmp="$(mktemp -d)"
trap 'rm -rf -- "${gomi_tmp:?}"' EXIT
archive="${gomi_tmp}/gomi.tar.gz"
curl -fL -o "$archive" \
    "https://github.com/babarot/gomi/releases/download/v${GOMI_VERSION}/gomi_Linux_x86_64.tar.gz"
printf '%s  %s\n' "$GOMI_ARCHIVE_SHA256" "$archive" | sha256sum -c -
tar -xzf "$archive" -C "$gomi_tmp" gomi
mkdir -p "${HOME}/.local/bin"
install -m 0755 "${gomi_tmp}/gomi" "${HOME}/.local/bin/gomi"
"${HOME}/.local/bin/gomi" --version
