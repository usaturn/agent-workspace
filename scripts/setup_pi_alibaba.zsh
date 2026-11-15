#!/usr/bin/env zsh
set -euo pipefail
zsh "${0:A:h}/setup_pi_provider.zsh" alibaba piaq
print -r -- '起動前に MAAS_ANTHROPIC_TOKEN を設定してください。'
