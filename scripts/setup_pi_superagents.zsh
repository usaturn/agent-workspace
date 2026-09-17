#!/usr/bin/env zsh

set -euo pipefail

#
# pi-superagents のランチャー別 model tier 設定をセットアップする
#
# 冪等なセットアップスクリプト
#
# 作成するもの:
#   ~/.pi/agent/extensions/subagent/               bwrap の bind 先（空のまま）
#   ~/.pi/agent/extensions/subagent.d/<launcher>/  ランチャー別の config.json
#   ~/.local/bin/pi-superagents-exec.zsh           ランチャー共通ヘルパ
#
# リポジトリの .devcontainer/pi-superagents/<launcher>.json が正。tier 表を
# 変更したときは、このスクリプトを実行して実環境へ反映する。
# install_beforehand.bash は --if-absent で呼ぶため、rebuild だけでは既存の
# config は更新されない。
#
# 使い方:
#   zsh scripts/setup_pi_superagents.zsh              置き直す（既存はバックアップ）
#   zsh scripts/setup_pi_superagents.zsh --if-absent  無いものだけ置く
#

readonly REPO_ROOT="${0:A:h}/.."
readonly SOURCE_DIR="${REPO_ROOT}/.devcontainer/pi-superagents"
readonly HELPER_SOURCE="${REPO_ROOT}/.devcontainer/pi-superagents-exec.zsh"

#
# bind 先は必ず HOME から組み立てる。pi-superagents は os.homedir() を直接
# 使っており PI_CODING_AGENT_DIR を参照しないため、ここで PI_CODING_AGENT_DIR を
# 使うと配置先が拡張の読み先とずれる。
#
readonly EXT_DIR="${HOME}/.pi/agent/extensions"
readonly SHARED_DIR="${EXT_DIR}/subagent"
readonly LAUNCHER_ROOT="${EXT_DIR}/subagent.d"
readonly BIN_DIR="${HOME}/.local/bin"

readonly LAUNCHERS=(pigo pigod pigou piccg piccd)

typeset if_absent=0
if [[ "${1:-}" == "--if-absent" ]]; then
    if_absent=1
elif [[ -n "${1:-}" ]]; then
    print -ru2 -- "usage: setup_pi_superagents.zsh [--if-absent]"
    exit 2
fi

if ! command -v bwrap >/dev/null 2>&1; then
    print -ru2 -- "ERROR: bwrap (bubblewrap) が見つかりません。"
    print -ru2 -- ""
    print -ru2 -- "ランチャーごとの設定分離に必要です:"
    print -ru2 -- ""
    print -ru2 -- "  sudo apt install -y bubblewrap"
    exit 1
fi

mkdir -p "${SHARED_DIR}" "${BIN_DIR}"

install -m 0644 "${HELPER_SOURCE}" "${BIN_DIR}/pi-superagents-exec.zsh"
print -r -- "helper: ${BIN_DIR}/pi-superagents-exec.zsh"

typeset launcher source dest
for launcher in "${LAUNCHERS[@]}"; do
    source="${SOURCE_DIR}/${launcher}.json"
    dest="${LAUNCHER_ROOT}/${launcher}/config.json"

    if [[ ! -f "${source}" ]]; then
        print -ru2 -- "ERROR: ${source} が見つかりません。"
        exit 1
    fi

    mkdir -p "${LAUNCHER_ROOT}/${launcher}"

    if [[ -f "${dest}" ]]; then
        if (( if_absent )); then
            print -r -- "${launcher}: 既存の設定を保持しました"
            continue
        fi
        if cmp -s "${source}" "${dest}"; then
            print -r -- "${launcher}: 変更なし"
            continue
        fi
        # 退避名の基本形は従来どおり <dest>.bak.YYYYMMDD-HHMMSS。同一秒に再実行
        # して基本名が既に存在する場合は、既存世代を上書きしないよう .1, .2, …
        # と空いている名前まで連番を増やす。
        typeset base backup i=0
        base="${dest}.bak.$(date +%Y%m%d-%H%M%S)"
        backup="${base}"
        while [[ -e "${backup}" ]]; do
            i=$(( i + 1 ))
            backup="${base}.${i}"
        done
        cp "${dest}" "${backup}"
        print -r -- "${launcher}: 既存の設定を ${backup:t} へ退避しました"
    fi

    install -m 0644 "${source}" "${dest}"
    print -r -- "${launcher}: ${dest} を配置しました"
done

#
# pi-superagents は子 Pi のスキル探索で node_modules 配下の Pi パッケージしか
# 見ないため、git パッケージとして導入した Superpowers
# (~/.pi/agent/git/.../skills) のスキルを解決できない。その状態では
# /sp-implement などが次のエラーで停止する。
#
#   Error: Superpowers entry skill could not be resolved: using-superpowers
#
# Pi のユーザー設定の skills エントリは同じ探索対象に含まれるため、そちらから
# 見えるようにする。既存の設定は保持し、エントリが無いときだけ追加する。
# upstream が git パッケージを探索するようになったら、この手順は削除できる。
#
readonly SETTINGS_FILE="${HOME}/.pi/agent/settings.json"
readonly SUPERPOWERS_SKILLS_ENTRY="git/github.com/obra/superpowers/skills"

ensure_superpowers_skills_path() {
    if ! command -v python3 >/dev/null 2>&1; then
        print -ru2 -- "python3 が見つかりません。"
        return 1
    fi

    typeset output
    typeset stamp
    stamp="$(date +%Y%m%d-%H%M%S)"
    if ! output="$(python3 - "${SETTINGS_FILE}" "${SUPERPOWERS_SKILLS_ENTRY}" "${stamp}" <<'PY'
import json
import os
import shutil
import sys
import tempfile

path, entry, stamp = sys.argv[1], sys.argv[2], sys.argv[3]
data = {}

if os.path.exists(path):
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read().strip()
    except OSError as error:
        raise SystemExit(f"{path} を読めません: {error}")
    if text:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise SystemExit(f"{path} を JSON として読めません: {error}")

if not isinstance(data, dict):
    raise SystemExit(f"{path} のルートがオブジェクトではありません")

skills = data.get("skills") or []
if not isinstance(skills, list):
    raise SystemExit(f"{path} の skills が配列ではありません")

if entry in skills:
    print(f"変更なし: {path}")
    raise SystemExit(0)

backup = ""
if os.path.exists(path):
    # 退避名の基本形は <path>.bak.YYYYMMDD-HHMMSS。同一秒に再実行して基本名が既に
    # 存在する場合は、既存世代を上書きしないよう .1, .2, … と空いている名前まで
    # 連番を増やす（launcher config 側の退避と同じ作法）。
    base = f"{path}.bak.{stamp}"
    backup = base
    generation = 0
    while os.path.exists(backup):
        generation += 1
        backup = f"{base}.{generation}"
    shutil.copyfile(path, backup)

# 既存の項目はそのまま残し、skills にエントリを 1 つ足すだけにする。
data["skills"] = [*skills, entry]
directory = os.path.dirname(path)
os.makedirs(directory, exist_ok=True)

# ~/.pi は devcontainer.json でホストの ~/.pi を bind mount しているため、書き込みが
# 途中で失敗するとホスト側の Pi 設定を壊す。保存先を直接 truncate せず、同じ
# ディレクトリの一時ファイルへ書いてから os.replace で置き換えて、settings.json が
# 更新前か更新後のどちらかしか観測されないようにする（add_pi_skills_setting.py と
# 同じ方式）。
fd, tmp_path = tempfile.mkstemp(dir=directory, prefix="settings.json.", suffix=".tmp")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    if os.path.exists(path):
        shutil.copymode(path, tmp_path)
    os.replace(tmp_path, path)
except BaseException:
    if os.path.exists(tmp_path):
        os.unlink(tmp_path)
    raise

suffix = f" (退避: {os.path.basename(backup)})" if backup else ""
print(f"{entry} を追加しました: {path}{suffix}")
PY
)"; then
        print -ru2 -- "${SETTINGS_FILE} の skills エントリを更新できませんでした。"
        return 1
    fi

    print -r -- "skills: ${output}"
    return 0
}

if ! ensure_superpowers_skills_path; then
    print -ru2 -- ""
    print -ru2 -- "WARNING: Superpowers スキルの探索パスを設定できませんでした。"
    print -ru2 -- "/sp-implement などが次のエラーで停止する可能性があります:"
    print -ru2 -- ""
    print -ru2 -- "  Error: Superpowers entry skill could not be resolved: using-superpowers"
fi

print -r -- "shared bind target: ${SHARED_DIR}"

if command -v pi >/dev/null 2>&1; then
    typeset installed
    installed="$(pi list 2>/dev/null || true)"
    if print -r -- "${installed}" | grep -q "pi-subagents"; then
        print -ru2 -- ""
        print -ru2 -- "WARNING: npm:pi-subagents がまだ登録されています。"
        print -ru2 -- "pi-superagents の subagent tool と競合するため、削除してください:"
        print -ru2 -- ""
        print -ru2 -- "  pi remove npm:pi-subagents"
    fi
    if ! print -r -- "${installed}" | grep -q "@teelicht/pi-superagents"; then
        print -ru2 -- ""
        print -ru2 -- "WARNING: npm:@teelicht/pi-superagents が未導入です:"
        print -ru2 -- ""
        print -ru2 -- "  pi install --approve npm:@teelicht/pi-superagents"
    fi
fi
