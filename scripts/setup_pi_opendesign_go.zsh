#!/usr/bin/env zsh
set -euo pipefail
zsh "${0:A:h}/setup_pi_provider.zsh" opendesign-go piodg

# OpenDesign Go は過去の assistant の思考を reasoning_content でしか受け付けない。
# piodg が必ず読む拡張を、リビルド時の install_beforehand.bash と同じ先へ置く。
typeset -r extension_source="${0:A:h}/../.devcontainer/pi-opendesign-go-reasoning.ts"
typeset -r extension_target="${HOME}/.local/bin/pi-opendesign-go-reasoning.ts"
mkdir -p "${HOME}/.local/bin"
install -m 0644 "${extension_source}" "${extension_target}"
print -r -- "Extension: ${extension_target}"

print -r -- '起動前に OPENDESIGN_GO_API_KEY を設定してください。'
