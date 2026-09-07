#!/usr/bin/env zsh

set -euo pipefail

#
# Pi + Command Code GOAT + Muse Spark 1.3 Contributor
#
# Idempotent setup script
#
# Creates:
#   ~/.pi/agent/models.json   Command Code provider/model definition
#   ~/.local/bin/piccg        Pi launcher
#
# Uses the model definition from .devcontainer/pi-models.json, which is
# the single source of truth.
#
# commandcode is NOT a Pi built-in provider (unlike opencode-go), so
# auth.json is not used. Authentication is resolved at runtime from the
# apiKey field in models.json ("$COMMAND_CODE_API_KEY").
# Rotating the API key does not require re-running this script.
#
# Running this script is NOT required after a container rebuild:
# ~/.pi is bind mounted and .devcontainer/install_beforehand.bash
# places piccg. Use it when the host side ~/.pi has to be rebuilt from
# scratch, or when pi-models.json changed and the existing models.json
# needs to converge on it.
#

readonly PROVIDER="commandcode"
readonly MODEL="meta/muse-spark-1.3-contributor"
readonly THINKING="max"

readonly PI_DIR="${PI_CODING_AGENT_DIR:-${HOME}/.pi/agent}"
readonly MODELS_JSON="${PI_DIR}/models.json"

#
# The model definition is kept in the repository so that
# install_beforehand.bash and this script cannot drift apart.
#
readonly MODELS_SOURCE="${0:A:h}/../.devcontainer/pi-models.json"
readonly LAUNCHER_SOURCE="${0:A:h}/../.devcontainer/piccg"

readonly BIN_DIR="${HOME}/.local/bin"
readonly LAUNCHER="${BIN_DIR}/piccg"


log() {
    print -r -- "[setup_pi_commandcode_goat] $*"
}

warn() {
    print -ru2 -- "[setup_pi_commandcode_goat] WARNING: $*"
}

die() {
    print -ru2 -- "[setup_pi_commandcode_goat] ERROR: $*"
    exit 1
}


#
# ----------------------------------------------------------------------
# 0. Preconditions
# ----------------------------------------------------------------------
#

command -v python3 >/dev/null 2>&1 ||
    die "python3 is required."

command -v pi >/dev/null 2>&1 ||
    die "pi is not installed or is not in PATH."

[[ -f "${MODELS_SOURCE}" ]] ||
    die "Model definition source not found: ${MODELS_SOURCE}"

[[ -f "${LAUNCHER_SOURCE}" ]] ||
    die "Launcher source not found: ${LAUNCHER_SOURCE}"

#
# The launcher is installed verbatim from the repository, so the model
# this script validates must be the one the launcher actually runs.
#
grep -Fq -- "--model ${MODEL}" "${LAUNCHER_SOURCE}" ||
    die "${LAUNCHER_SOURCE} does not use --model ${MODEL}."

grep -Fq -- "--provider ${PROVIDER}" "${LAUNCHER_SOURCE}" ||
    die "${LAUNCHER_SOURCE} does not use --provider ${PROVIDER}."

mkdir -p "${PI_DIR}"
mkdir -p "${BIN_DIR}"

log "Pi executable : $(command -v pi)"
log "Pi config dir : ${PI_DIR}"
log "Model source  : ${MODELS_SOURCE}"
log "Launcher      : ${LAUNCHER}"


#
# ----------------------------------------------------------------------
# 1. Check COMMAND_CODE_API_KEY (informational)
#
# piccg needs COMMAND_CODE_API_KEY at runtime, but this script itself
# (models.json upsert and pi --list-models validation) does not need
# the key. The setup completes without it, so an unset key is only a
# warning here.
# ----------------------------------------------------------------------
#

if [[ -n "${COMMAND_CODE_API_KEY:-}" ]]; then
    log "Command Code API key found in environment."
else
    warn "COMMAND_CODE_API_KEY is not set in the environment."
    warn "piccg requires it at runtime:"
    warn '  export COMMAND_CODE_API_KEY="..."'
fi


#
# ----------------------------------------------------------------------
# 2. Apply the Command Code model definition
#
# commandcode is not in Pi's built-in catalog
# (~/.pi/agent/models-store.json), so models.json has to define it
# (same approach as deepinfra).
#
# The definition is read from .devcontainer/pi-models.json and the
# whole providers.commandcode entry is replaced, so that re-running
# this script always converges on the repository definition.
#
# Providers other than commandcode are preserved untouched.
# ----------------------------------------------------------------------
#

python3 - "${MODELS_JSON}" "${MODELS_SOURCE}" "${PROVIDER}" <<'PY'
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

path = Path(sys.argv[1])
source = Path(sys.argv[2])
provider = sys.argv[3]

try:
    definition = json.loads(source.read_text()).get("providers", {}).get(provider)
except json.JSONDecodeError as exc:
    print(f"ERROR: Invalid JSON in {source}: {exc}", file=sys.stderr)
    sys.exit(1)

if definition is None:
    print(
        f"ERROR: Provider {provider!r} is not defined in {source}",
        file=sys.stderr,
    )
    sys.exit(1)

if path.exists():
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        print(f"ERROR: Invalid JSON in {path}: {exc}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(data, dict):
        print(f"ERROR: {path} must contain a JSON object.", file=sys.stderr)
        sys.exit(1)
else:
    data = {}

providers = data.setdefault("providers", {})

if providers.get(provider) == definition:
    print("already up to date")
    sys.exit(0)

if path.exists():
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(path.name + f".bak.{timestamp}")
    shutil.copy2(path, backup)
    print(f"backup:{backup}")

providers[provider] = definition

tmp = path.with_name(path.name + ".tmp")
tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
os.replace(tmp, path)

print("updated")
PY

log "models.json: ${PROVIDER} definition applied."


#
# ----------------------------------------------------------------------
# 3. Install ~/.local/bin/piccg
#
# The launcher is copied verbatim from .devcontainer/piccg, which is the
# same file .devcontainer/install_beforehand.bash places on rebuild.
# Generating it here instead would let the two drift apart.
#
# ~/.local/bin is already added to PATH by .devcontainer/zshrc.txt, so
# this script does not touch ~/.zshrc.
# ----------------------------------------------------------------------
#

if [[ -f "${LAUNCHER}" ]] && cmp -s "${LAUNCHER_SOURCE}" "${LAUNCHER}"; then
    log "piccg launcher: already up to date."
else
    install -m 0755 "${LAUNCHER_SOURCE}" "${LAUNCHER}"
    log "piccg launcher: installed."
fi


#
# ----------------------------------------------------------------------
# 4. Validate provider/model availability
#
# commandcode is not part of Pi's built-in catalog, so
# 'pi update --models' is unrelated here and is intentionally not run.
# The models.json definition alone must resolve the model.
# ----------------------------------------------------------------------
#

log "Checking Command Code model availability..."

MODEL_LIST="$(
    pi --list-models "${MODEL}" 2>&1 || true
)"

if ! print -r -- "${MODEL_LIST}" | grep -Fq "${MODEL}"; then
    print -ru2 -- ""
    print -ru2 -- "Command Code model was not found."
    print -ru2 -- ""
    print -ru2 -- "Expected:"
    print -ru2 -- "  ${PROVIDER}/${MODEL}"
    print -ru2 -- ""
    print -ru2 -- "Pi output:"
    print -ru2 -- "${MODEL_LIST}"
    print -ru2 -- ""
    print -ru2 -- "Try updating Pi:"
    print -ru2 -- "  pi update"
    print -ru2 -- ""
    exit 1
fi

log "Model found: ${PROVIDER}/${MODEL}"


#
# ----------------------------------------------------------------------
# 5. Verify launcher
# ----------------------------------------------------------------------
#

[[ -x "${LAUNCHER}" ]] ||
    die "${LAUNCHER} was not created correctly."

log "Launcher executable: OK"


#
# ----------------------------------------------------------------------
# 6. Summary
# ----------------------------------------------------------------------
#

print
print "========================================"
print " Pi + Command Code GOAT setup complete"
print "========================================"
print
print "Provider : ${PROVIDER}"
print "Model    : ${MODEL}"
print "Thinking : ${THINKING}"
print "Launcher : ${LAUNCHER}"
print "Models   : ${MODELS_JSON}"
print "Auth     : COMMAND_CODE_API_KEY environment variable"
print
print "piccg executes:"
print
print "  pi \\"
print "    --provider ${PROVIDER} \\"
print "    --model ${MODEL} \\"
print "    --thinking ${THINKING}"
print
print "Run:"
print
print '  export COMMAND_CODE_API_KEY="..."'
print "  piccg"
print
print "If the current shell cannot find piccg yet:"
print
print "  source ~/.zshrc"
print "  rehash"
print "  piccg"
print
