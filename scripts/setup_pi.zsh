#!/usr/bin/env zsh

set -euo pipefail

#
# Pi + DeepInfra setup
#
# 冪等なセットアップスクリプト
#
# 作成・更新するもの:
#   ~/.pi/agent/models.json                                  deepinfra プロバイダの定義
#   ~/.local/bin/pidid                                       Pi ランチャー（DeepSeek-V4.1-Flash-1017）
#   ~/.local/bin/pi-superagents-exec.zsh                     ランチャー共通ヘルパ
#   ~/.pi/agent/extensions/subagent.d/pidid/config.json      pidid の tier 設定（無い場合のみ）
#
# 既存の models.json を持つ環境は、install_beforehand.bash の再実行（リビルド）では
# models.json が更新されない。新しいモデルを反映するときにこのスクリプトを実行する。
#
PROVIDERS=("deepinfra")

#
# PI_CODING_AGENT_DIR が設定されている場合も考慮する。~ と ~/ は pidid と同じく
# HOME へ展開する（展開しないと cwd に "~" ディレクトリを作る）。
#
PI_DIR="${PI_CODING_AGENT_DIR:-${HOME}/.pi/agent}"
if [[ "${PI_DIR}" == "~" ]]; then
  PI_DIR="${HOME}"
elif [[ "${PI_DIR}" == "~/"* ]]; then
  PI_DIR="${HOME}/${PI_DIR#'~/'}"
fi
MODELS_JSON="${PI_DIR}/models.json"

# モデル定義の正は .devcontainer/pi-models.json とする。
# ここに定義を埋め込むと install_beforehand.bash が配置する内容とずれる。
# ランチャーも .devcontainer/ のものをそのまま配置する。
DEVCONTAINER_DIR="${0:A:h}/../.devcontainer"
MODELS_SOURCE="${DEVCONTAINER_DIR}/pi-models.json"
LAUNCHER_SOURCE="${DEVCONTAINER_DIR}/pidid"
BIN_DIR="${HOME}/.local/bin"

echo "=== Pi + DeepInfra setup ==="

#
# 1. API token check
#
if [[ -z "${DEEPINFRA_TOKEN:-}" ]]; then
  echo "ERROR: DEEPINFRA_TOKEN is not set."
  echo
  echo 'Run:'
  echo '  export DEEPINFRA_TOKEN="your-token"'
  exit 1
fi

echo "DEEPINFRA_TOKEN: SET"

if [[ ! -f "${MODELS_SOURCE}" ]]; then
  echo "ERROR: Model definition source not found: ${MODELS_SOURCE}"
  exit 1
fi

echo "Model source: ${MODELS_SOURCE}"

if [[ ! -f "${LAUNCHER_SOURCE}" ]]; then
  echo "ERROR: Launcher source not found: ${LAUNCHER_SOURCE}"
  exit 1
fi

#
# 2. Pi config directory
#
mkdir -p "${PI_DIR}"

echo "Pi config dir: ${PI_DIR}"

#
# 3. Backup
#
if [[ -f "${MODELS_JSON}" ]]; then
  # 退避名の基本形は <models.json>.bak.YYYYMMDD-HHMMSS。同一秒に再実行して基本名が
  # 既に存在する場合は、既存の退避を上書きしないよう .1, .2, … と空いている名前まで
  # 連番を増やす（setup_pi_superagents.zsh と同じ方法）。
  typeset base backup i=0
  base="${MODELS_JSON}.bak.$(date +%Y%m%d-%H%M%S)"
  backup="${base}"
  while [[ -e "${backup}" ]]; do
    i=$(( i + 1 ))
    backup="${base}.${i}"
  done
  cp "${MODELS_JSON}" "${backup}"
  echo "Backup: ${backup}"
fi

#
# 4. Add/update the DeepInfra provider
#
# 定義は .devcontainer/pi-models.json から読み取る。
# deepinfra 以外のプロバイダはそのまま保持する。
#
python3 - "${MODELS_JSON}" "${MODELS_SOURCE}" "${PROVIDERS[@]}" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
source = Path(sys.argv[2])
requested = sys.argv[3:]

try:
    source_providers = json.loads(source.read_text()).get("providers", {})
except json.JSONDecodeError as e:
    print(f"ERROR: Invalid JSON in {source}: {e}", file=sys.stderr)
    sys.exit(1)

definitions = {}
for provider in requested:
    definition = source_providers.get(provider)
    if definition is None:
        print(
            f"ERROR: Provider {provider!r} is not defined in {source}",
            file=sys.stderr,
        )
        sys.exit(1)
    definitions[provider] = definition

if path.exists():
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        print(f"ERROR: Invalid JSON in {path}: {e}", file=sys.stderr)
        sys.exit(1)
else:
    data = {}

providers = data.setdefault("providers", {})

for provider, definition in definitions.items():
    providers[provider] = definition

path.write_text(
    json.dumps(data, ensure_ascii=False, indent=2) + "\n"
)

print(f"Updated: {path}")
PY

#
# 5. Validate JSON
#
python3 -m json.tool "${MODELS_JSON}" >/dev/null

echo "models.json JSON validation: OK"

#
# 6. Install ~/.local/bin/pidid
#
# install_beforehand.bash がリビルドで置くものと同じファイルを置く。
# ~/.local/bin への PATH は zshrc.txt が通す。
#
mkdir -p "${BIN_DIR}"
install -m 0755 "${LAUNCHER_SOURCE}" "${BIN_DIR}/pidid"

echo "Launcher: ${BIN_DIR}/pidid"

#
# 7. pi-superagents の共通ヘルパと pidid の tier 設定
#
# --if-absent は既存の tier 設定（他のランチャーのものを含む）を保持し、
# 無いものだけを置く。共通ヘルパは毎回更新する。
#
zsh "${0:A:h}/setup_pi_superagents.zsh" --if-absent

#
# 8. Result
#
echo
echo "=== Setup complete ==="
echo "Providers: ${PROVIDERS[*]}"
echo "Config   : ${MODELS_JSON}"
echo "Launcher : ${BIN_DIR}/pidid"
echo
echo "Verify with:"
echo "  pi --list-models deepinfra"
echo
echo "Run:"
echo '  export DEEPINFRA_TOKEN="..."'
echo "  pidid"
echo
echo "pidid の tier 設定を .devcontainer/pi-superagents/pidid.json に合わせて置き直すときは:"
echo "  zsh scripts/setup_pi_superagents.zsh"
