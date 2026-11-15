#!/usr/bin/env zsh
set -euo pipefail
zsh "${0:A:h}/setup_pi_provider.zsh" opendesign-go piodg
print -r -- '起動前に OPENDESIGN_GO_API_KEY を設定してください。'
