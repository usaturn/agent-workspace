#!/bin/bash
set -e

# Create required directories
mkdir -p \
  "${HOME}/.codex" \
  "${HOME}/.gemini" \
  "${HOME}/.claude" \
  "${HOME}/.config/gh" \
  "${HOME}/.pi" \
  "${HOME}/.cursor" \
  "${HOME}/.config/gcloud" \
  "${HOME}/.local/share/devin" \
  "${HOME}/.config/devin" \
  "${HOME}/.config/cursor" \
  "${HOME}/.local/share/cursor-agent" \
  "${HOME}/.local/share/agent-workspace/resonite/photos" \
  "${HOME}/.local/share/agent-workspace/resonite/managed"

# Create required files
touch \
  "${HOME}/.claude.json"
