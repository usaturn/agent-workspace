#!/usr/bin/env zsh

set -euo pipefail

#
# Pi + Alibaba Cloud Model Studio Token Plan setup
#
# 冪等なセットアップスクリプト
#
# 作成・更新するもの:
#   ~/.pi/agent/models.json                                  alibaba プロバイダの定義
#   ~/.local/bin/piaq                                        Pi ランチャー（Qwen4 Max Preview）
#   ~/.local/bin/pi-superagents-exec.zsh                     ランチャー共通ヘルパ
#   ~/.pi/agent/extensions/subagent.d/piaq/config.json       piaq の tier 設定（無い場合のみ）
#
# 既存の models.json を持つ環境は、install_beforehand.bash の再実行（リビルド）では
# models.json が更新されない。新しいモデルを反映するときにこのスクリプトを実行する。
#
# 設定のコピーに MAAS_ANTHROPIC_TOKEN は使わないため、key が無くても止めない。
# key は piaq の起動時に必要になる（最後に export の案内を出す）。
#
PROVIDERS=("alibaba")

#
# PI_CODING_AGENT_DIR が設定されている場合も考慮する。~ と ~/ は pidid・piaq と同じく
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
LAUNCHER_SOURCE="${DEVCONTAINER_DIR}/piaq"
BIN_DIR="${HOME}/.local/bin"

echo "=== Pi + Alibaba Cloud Model Studio Token Plan setup ==="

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
# 1. Pi config directory
#
mkdir -p "${PI_DIR}"

echo "Pi config dir: ${PI_DIR}"

#
# 2. Backup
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
# 3. Add/update the Alibaba provider
#
# 定義は .devcontainer/pi-models.json から読み取る。
# alibaba 以外のプロバイダはそのまま保持する。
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
# 4. Validate JSON
#
python3 -m json.tool "${MODELS_JSON}" >/dev/null

echo "models.json JSON validation: OK"

#
# 5. Install ~/.local/bin/piaq
#
# install_beforehand.bash がリビルドで置くものと同じファイルを置く。
# ~/.local/bin への PATH は zshrc.txt が通す。
#
mkdir -p "${BIN_DIR}"
install -m 0755 "${LAUNCHER_SOURCE}" "${BIN_DIR}/piaq"

echo "Launcher: ${BIN_DIR}/piaq"

#
# 6. pi-superagents の共通ヘルパと piaq の tier 設定
#
# --if-absent は既存の tier 設定（他のランチャーのものを含む）を保持し、
# 無いものだけを置く。共通ヘルパは毎回更新する。
#
zsh "${0:A:h}/setup_pi_superagents.zsh" --if-absent

#
# 7. Result
#
echo
echo "=== Setup complete ==="
echo "Providers: ${PROVIDERS[*]}"
echo "Config   : ${MODELS_JSON}"
echo "Launcher : ${BIN_DIR}/piaq"
echo
echo "Verify with (MAAS_ANTHROPIC_TOKEN が未設定だと一覧に出ません):"
echo "  pi --list-models alibaba"
echo
echo "Run:"
echo '  export MAAS_ANTHROPIC_TOKEN="..."'
echo "  piaq"
echo
echo "piaq の tier 設定を .devcontainer/pi-superagents/piaq.json に合わせて置き直すときは:"
echo "  zsh scripts/setup_pi_superagents.zsh"
