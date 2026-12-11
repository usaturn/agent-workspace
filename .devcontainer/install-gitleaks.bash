#!/bin/bash

set -euo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/tool-releases.bash"
version="$(github_release_version gitleaks/gitleaks)"
echo "Installing gitleaks ${version}..."
install_github_binary gitleaks/gitleaks "$version" gitleaks "gitleaks_${version}_linux_x64.tar.gz"
"${HOME}/.local/bin/gitleaks" version
