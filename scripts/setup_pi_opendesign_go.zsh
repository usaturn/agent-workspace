#!/usr/bin/env zsh
set -euo pipefail

# 引数なしなら provider と拡張を設定する。--extension-only は推論拡張だけを置く。
if (( $# == 0 )); then
    zsh "${0:A:h}/setup_pi_provider.zsh" opendesign-go piodg
elif (( $# != 1 )) || [[ "$1" != --extension-only ]]; then
    print -ru2 -- "usage: setup_pi_opendesign_go.zsh [--extension-only]"
    exit 2
fi

# OpenDesign Go は過去の assistant の思考を reasoning_content でしか受け付けない。
# piodg と子 Pi が読む拡張を、リビルド時の install_beforehand.bash と同じ先へ置く。
typeset -r extension_source="${0:A:h}/../.devcontainer/pi-opendesign-go-reasoning.ts"
typeset -r extension_target="${HOME}/.local/bin/pi-opendesign-go-reasoning.ts"
install_reasoning_extension() (
    local temp
    mkdir -p "${extension_target:h}"
    temp="$(mktemp -- "${extension_target}.XXXXXX")"
    trap 'rm -f -- "${temp:?}"' EXIT
    install -m 0644 "${extension_source}" "${temp}"
    mv -fT -- "${temp}" "${extension_target}"
    print -r -- "Extension: ${extension_target}"
)
install_reasoning_extension

if (( $# == 0 )); then
    print -r -- '起動前に OPENDESIGN_GO_API_KEY を設定してください。'
fi
