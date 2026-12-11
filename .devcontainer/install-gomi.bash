#!/bin/bash

set -euo pipefail

source "$(dirname -- "${BASH_SOURCE[0]}")/tool-releases.bash"
version="$(github_release_version babarot/gomi)"
echo "Installing gomi ${version}..."
install_github_binary babarot/gomi "$version" gomi "gomi_Linux_x86_64.tar.gz"
"${HOME}/.local/bin/gomi" --version
