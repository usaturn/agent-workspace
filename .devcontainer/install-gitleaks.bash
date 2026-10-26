#!/bin/bash

set -euo pipefail

readonly GITLEAKS_VERSION="8.30.1"
readonly GITLEAKS_ARCHIVE_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"

echo "Installing Gitleaks ${GITLEAKS_VERSION}..."
gitleaks_tmp="$(mktemp -d)"
trap 'rm -rf -- "${gitleaks_tmp:?}"' EXIT
archive="${gitleaks_tmp}/gitleaks.tar.gz"
curl -fL -o "$archive" \
    "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
printf '%s  %s\n' "$GITLEAKS_ARCHIVE_SHA256" "$archive" | sha256sum -c -
tar -xzf "$archive" -C "$gitleaks_tmp" gitleaks
mkdir -p "${HOME}/.local/bin"
install -m 0755 "${gitleaks_tmp}/gitleaks" "${HOME}/.local/bin/gitleaks"
"${HOME}/.local/bin/gitleaks" version
