#!/bin/bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HELPER="${REPO_ROOT}/.devcontainer/pi-superagents-exec.zsh"
TEST_ROOT="$(mktemp -d)"
ZSH_BIN="$(command -v zsh)"
trap 'rm -rf -- "${TEST_ROOT:?}"' EXIT

# 呼び出し側の PI_CODING_AGENT_DIR で結果が変わらないよう、スイート全体で
# 無効化する。必要なテストは呼び出し単位で明示的に設定する。
unset PI_CODING_AGENT_DIR

fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }

assert_eq() {
    local actual="$1" expected="$2" msg="$3"
    [ "$actual" = "$expected" ] || fail "$msg: expected='$expected' actual='$actual'"
}

CONFIG_DIR="${REPO_ROOT}/.devcontainer/pi-superagents"
PI_MODELS="${REPO_ROOT}/.devcontainer/pi-models.json"

# ランチャーは .devcontainer/pi-superagents/<launcher>.json の tier 設定と 1 対 1 に対応する。
# 一覧をテストへ書き写さず、設定ファイルから導く。
mapfile -t LAUNCHERS < <(find "$CONFIG_DIR" -maxdepth 1 -name '*.json' -printf '%f\n' \
    | sed 's/\.json$//' | LC_ALL=C sort)
[ "${#LAUNCHERS[@]}" -gt 0 ] || fail "no launcher configs in ${CONFIG_DIR}"

# ランチャーを fake の pi まで届かせる環境を $1 の下に作る。実物の SDK を再 export する fake の
# パッケージ・pi-superagents の配置・tier を空にした設定を置き、起動前の tier の確認（#758・#764）を
# 通す。fake の pi は PI_CALLED_MARK が設定されていればそのパスを作る。
# 共有の場所には別の内容を置き、ランチャー固有の設定が重ならなければ見分けられるようにする。
# auth.json と models.json は HOME とは別の agent dir に置く（bind 先が PI_CODING_AGENT_DIR に従えば共有の内容が見える）。
make_launcher_env() {
    local root="$1"
    local home="${root}/home" agent="${root}/agent" pkg="${root}/pi" bin="${root}/bin"
    local catalog="node_modules/@earendil-works/pi-ai/dist/providers/data/google-vertex.json"
    local real_pkg launcher superagents
    # Vertex の起動前の確認は pi の実体から catalog を辿るので、実物の catalog を fake の pi と同じ場所に置く。
    real_pkg="$(dirname "$(dirname "$(dirname "$(readlink -f "$(command -v pi)")")")")"
    mkdir -p "${pkg}/${catalog%/*}" "$bin" "$agent" "${home}/.pi/agent/extensions/subagent"
    cp "${real_pkg}/${catalog}" "${pkg}/${catalog}"
    cat > "${pkg}/cli" <<'PI_EOF'
#!/bin/bash
if [ -n "${PI_CALLED_MARK:-}" ]; then touch "${PI_CALLED_MARK}"; fi
cat "${HOME}/.pi/agent/extensions/subagent/config.json"
printf '\0'
if [ -w "${PI_CODING_AGENT_DIR:?}/auth.json" ]; then printf 'writable\0'; else printf 'readonly\0'; fi
printf '%s\0' "$@"
PI_EOF
    chmod +x "${pkg}/cli"
    ln -s "${pkg}/cli" "${bin}/pi"
    # CLI は fake で、起動前の tier の確認が読む SDK は実物を再 export する。
    printf '%s\n' '{"name":"@earendil-works/pi-coding-agent","type":"module","main":"sdk.mjs"}' > "${pkg}/package.json"
    node -e '
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const [real, out] = process.argv.slice(1);
const manifest = JSON.parse(fs.readFileSync(path.join(real, "package.json"), "utf8"));
const exported = manifest.exports?.["."];
const entry = (typeof exported === "string" ? exported : exported?.import) ?? manifest.main;
fs.writeFileSync(path.join(out, "sdk.mjs"), `export * from ${JSON.stringify(pathToFileURL(path.join(real, entry)).href)};\n`);
' "$real_pkg" "$pkg"
    # 確認は親 Pi が読み込む pi-superagents の同梱の tier も確かめる（#764）。pi install と同じ配置に、
    # 同梱の tier が空のものを置く。
    superagents="${agent}/npm/node_modules/@teelicht/pi-superagents"
    mkdir -p "$superagents"
    printf '%s\n' '{"packages":["npm:@teelicht/pi-superagents"]}' > "${agent}/settings.json"
    printf '%s\n' '{"name":"@teelicht/pi-superagents","version":"1.0.0","type":"module","pi":{"extensions":["./index.ts"]}}' \
        > "${superagents}/package.json"
    printf 'export default function () {}\n' > "${superagents}/index.ts"
    printf '%s\n' '{"superagents":{"modelTiers":{}}}' > "${superagents}/default-config.json"
    printf '{"shared":"must not be used"}\n' > "${home}/.pi/agent/extensions/subagent/config.json"
    for launcher in "${LAUNCHERS[@]}"; do
        mkdir -p "${home}/.pi/agent/extensions/subagent.d/${launcher}"
        # tier を空にし（同梱の tier も空）、起動前の tier の確認（#758・#764）で確かめる tier を無くす。
        printf '{"superagents":{"modelTiers":{}},"launcher":"%s"}\n' "$launcher" \
            > "${home}/.pi/agent/extensions/subagent.d/${launcher}/config.json"
    done
    # piodg の子 Pi は配置先の reasoning 拡張を読む。
    python3 - "${CONFIG_DIR}/piodg.json" "${home}/.pi/agent/extensions/subagent.d/piodg/config.json" <<'PY'
import json
import sys

with open(sys.argv[1]) as source, open(sys.argv[2], "w") as target:
    extensions = json.load(source)["superagents"]["extensions"]
    json.dump({"superagents": {"modelTiers": {}, "extensions": extensions}, "launcher": "piodg"}, target)
    target.write("\n")
PY
    mkdir -p "${home}/.local/bin"
    cp "${REPO_ROOT}/.devcontainer/pi-opendesign-go-reasoning.ts" "${home}/.local/bin/"
    printf '%s\n' \
        '{"openai-codex":{"type":"oauth","access":"test-access","refresh":"test-refresh","expires":9999999999999},"xai":{"type":"oauth","access":"test-access","refresh":"test-refresh","expires":9999999999999}}' \
        > "${agent}/auth.json"
    cp "$PI_MODELS" "${agent}/models.json"
}

# 各ランチャーを実際の bwrap で起動し、fake の pi に見える tier 設定・auth.json の書き込み可否・引数を確かめる。
test_launchers_run_pi_with_their_own_config() {
    local root="${TEST_ROOT}/own"
    local home="${root}/home" agent="${root}/agent" bin="${root}/bin"
    local out="${TEST_ROOT}/own.out" launcher provider i offset expected
    local -a seen user_args=(--session 'session with spaces.jsonl' -- $'日本語\n次の行' '')
    make_launcher_env "$root"

    for launcher in "${LAUNCHERS[@]}"; do
        env -u PI_SUPERAGENTS_LAUNCHER_DRY_RUN -u GOOGLE_APPLICATION_CREDENTIALS \
            HOME="$home" PATH="${bin}:${PATH}" PI_CODING_AGENT_DIR="$agent" \
            COMMANDCODE_API_KEY=dummy OPENCODE_API_KEY=dummy DEEPINFRA_TOKEN=dummy \
            MAAS_ANTHROPIC_TOKEN=dummy OPENDESIGN_GO_API_KEY=dummy \
            "${ZSH_BIN}" "${REPO_ROOT}/.devcontainer/${launcher}" "${user_args[@]}" > "$out" \
            || fail "${launcher} must start Pi"
        mapfile -d '' -t seen < "$out"
        if [ "$launcher" = piodg ]; then
            expected="$(< "${home}/.pi/agent/extensions/subagent.d/${launcher}/config.json")"$'\n'
        else
            expected="{\"superagents\":{\"modelTiers\":{}},\"launcher\":\"${launcher}\"}"$'\n'
        fi
        assert_eq "${seen[0]}" "$expected" "${launcher} must show Pi its own tier config"
        provider=""
        for i in "${!seen[@]}"; do
            if [ "$i" -ge 2 ] && [ "${seen[$i]}" = --provider ]; then
                provider="${seen[$((i + 1))]}"
                break
            fi
        done
        if [ "$provider" = google-vertex ]; then
            assert_eq "${seen[1]}" readonly "${launcher} passes google-vertex and must overlay auth.json"
        else
            assert_eq "${seen[1]}" writable "${launcher} must keep the saved auth.json"
        fi
        offset=$(( ${#seen[@]} - ${#user_args[@]} ))
        [ "$offset" -gt 2 ] || fail "${launcher} passed too few Pi arguments"
        for i in "${!user_args[@]}"; do
            assert_eq "${seen[$((offset + i))]}" "${user_args[$i]}" "${launcher} user argument ${i}"
        done
    done
}

# key に可視文字が 1 つも無いまま Pi を起動すると、誤った認証のまま処理が進み、エラーで分からない。
# 各ランチャーは値を表示せずに止まり、fake の pi を呼ばない。同じ環境で可視文字のある key なら
# fake の pi まで届くことも先に確かめる（届かないと「起動しない」の確認が空振りになり、key の判定の
# 退行を検出できない）。定義の確認を通して key の判定まで届かせるため、PI_CODING_AGENT_DIR には
# リポジトリの models.json を置く。
test_launcher_refuses_blank_key() {
    local launcher="$1" key="$2"
    local root="${TEST_ROOT}/${launcher}"
    local home="${root}/home" agent="${root}/agent" bin="${root}/bin"
    local mark="${TEST_ROOT}/${launcher}-called" status
    make_launcher_env "$root"
    # 陽性の対照: key が正しければ、同じ環境で fake の pi まで届く。
    env -u PI_SUPERAGENTS_LAUNCHER_DRY_RUN -u GOOGLE_APPLICATION_CREDENTIALS \
        HOME="$home" PATH="${bin}:${PATH}" PI_CODING_AGENT_DIR="$agent" \
        PI_CALLED_MARK="$mark" "${key}=dummy" \
        "${ZSH_BIN}" "${REPO_ROOT}/.devcontainer/${launcher}" -p hi >/dev/null 2>&1 \
        || fail "${launcher} must start Pi when the key has visible characters"
    [ -e "$mark" ] || fail "${launcher} must reach Pi when the key has visible characters"
    rm -f -- "${mark:?}"
    set +e
    env -u PI_SUPERAGENTS_LAUNCHER_DRY_RUN -u GOOGLE_APPLICATION_CREDENTIALS \
        HOME="$home" PATH="${bin}:${PATH}" PI_CODING_AGENT_DIR="$agent" \
        PI_CALLED_MARK="$mark" "${key}=$(printf '\xe3\x80\x80')" \
        "${ZSH_BIN}" "${REPO_ROOT}/.devcontainer/${launcher}" -p hi >/dev/null 2>&1
    status=$?
    set -e
    [ ! -e "$mark" ] || fail "${launcher} must not start Pi with a key that has no visible characters"
    [ "$status" -ne 0 ] || fail "${launcher} must refuse a key that has no visible characters"
}

SETUP="${REPO_ROOT}/scripts/setup_pi_superagents.zsh"

run_setup() {
    local home="$1"; shift
    env HOME="$home" zsh "$SETUP" "$@"
}

# setup は各ランチャーへリポジトリの同名の設定を置き、利用者が編集した設定は退避してから置き直す。
test_setup_backs_up_modified_config() {
    local home config edited backup launcher
    home="${TEST_ROOT}/setup-backup"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    for launcher in "${LAUNCHERS[@]}"; do
        cmp -s "${CONFIG_DIR}/${launcher}.json" "${home}/.pi/agent/extensions/subagent.d/${launcher}/config.json" \
            || fail "setup must place the repository's ${launcher} config"
    done
    config="${home}/.pi/agent/extensions/subagent.d/pigo/config.json"
    edited='{"superagents":{"modelTiers":{"user":"edit"}}}'
    printf '%s\n' "$edited" > "$config"
    run_setup "$home" >/dev/null
    backup="$(find "${home}/.pi/agent/extensions/subagent.d/pigo" -name 'config.json.bak.*')"
    [ -n "$backup" ] || fail "setup must back up a modified config"
    assert_eq "$(cat "$backup")" "$edited" "the backup must keep the user's edit"
    cmp -s "${CONFIG_DIR}/pigo.json" "$config" || fail "setup must restore the repository content"
}

test_setup_if_absent_preserves_user_edits() {
    local home config
    home="${TEST_ROOT}/setup-if-absent"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    config="${home}/.pi/agent/extensions/subagent.d/piccd/config.json"
    printf '{"superagents":{"modelTiers":{"cheap":{"model":"x/y","thinking":"max"}}}}\n' > "$config"
    printf '# stale helper\n' > "${home}/.local/bin/pi-superagents-exec.zsh"
    printf '// stale guard\n' > "${home}/.pi/agent/extensions/subagent.d/pi-superagents-tier-guard.ts"
    run_setup "$home" --if-absent >/dev/null
    grep -q '"x/y"' "$config" || fail "--if-absent must not overwrite an existing config"
    cmp -s "$HELPER" "${home}/.local/bin/pi-superagents-exec.zsh" \
        || fail "--if-absent must refresh the helper while preserving configs"
    cmp -s "${REPO_ROOT}/.devcontainer/pi-superagents-tier-guard.ts" \
        "${home}/.pi/agent/extensions/subagent.d/pi-superagents-tier-guard.ts" \
        || fail "--if-absent must refresh the tier guard while preserving configs"
}

# 置き換える provider の古い定義と、ほかのプロバイダを持つ既存環境の models.json と、
# 利用者が編集した piccd の tier 設定を置く。
make_existing_environment_home() {
    local home="${TEST_ROOT}/$1"
    local provider="$2"
    mkdir -p "${home}/.pi/agent/extensions/subagent.d/piccd"
    python3 - "${home}/.pi/agent/models.json" "$provider" <<'PY'
import json
import sys

data = {
    "providers": {
        sys.argv[2]: {"models": [{"id": "old"}]},
        "deepinfra-distill": {
            "baseUrl": "https://api.deepinfra.com/v1/openai",
            "models": [{"id": "openai/gpt-oss-20b"}],
        },
    }
}
with open(sys.argv[1], "w") as file:
    json.dump(data, file)
    file.write("\n")
PY
    printf '%s\n' '{"user":"keep"}' > "${home}/.pi/agent/extensions/subagent.d/piccd/config.json"
    printf '%s' "$home"
}

# setup スクリプトは既存の models.json の対象プロバイダだけを置き換え、ほかのプロバイダと
# 他ランチャーの tier 設定を保ち、更新前の models.json を退避する。
# key を使わない setup は、環境に key が無くても成功することを確かめる。
test_setup_updates_existing_environment() {
    local script="$1" provider="$2"
    shift 2
    local home models original backups
    home="$(make_existing_environment_home "setup-existing-${provider}" "$provider")"
    models="${home}/.pi/agent/models.json"
    original="$(cat "$models")"
    env -u PI_CODING_AGENT_DIR -u DEEPINFRA_TOKEN -u MAAS_ANTHROPIC_TOKEN -u OPENDESIGN_GO_API_KEY \
        HOME="$home" "$@" zsh "$script" >/dev/null 2>&1 \
        || fail "${script##*/} must succeed on an existing environment"
    python3 - "$models" "$original" "$provider" <<'PY' || fail "${script##*/} must keep the providers other than ${provider}"
import json
import sys

actual = json.load(open(sys.argv[1]))["providers"]
original = json.loads(sys.argv[2])["providers"]
provider = sys.argv[3]
assert {name: value for name, value in actual.items() if name != provider} == {
    name: value for name, value in original.items() if name != provider
}, actual
PY
    backups="$(find "${home}/.pi/agent" -maxdepth 1 -name 'models.json.bak.*')"
    [ -n "$backups" ] || fail "${script##*/} must back up the existing models.json"
    assert_eq "$(cat "$backups")" "$original" "the backup must keep the previous models.json"
    assert_eq "$(cat "${home}/.pi/agent/extensions/subagent.d/piccd/config.json")" '{"user":"keep"}' \
        "${script##*/} must keep other launchers' tier configs"
}

# setup を短い間隔で再実行すると、退避名（秒単位）が同じになることがある。2 回目が
# 1 回目の退避を上書きすると、成功表示のまま更新前の models.json を失う。固定の時刻を返す
# fake の date で同じ秒の再実行を作り、最初の更新前の内容がどれかの退避に残ることを確かめる。
# 退避名の文字列は照合しない。
test_setup_keeps_backup_on_same_second_rerun() {
    local script="$1" provider="$2"
    shift 2
    local home bin models original backup found
    local -a backups
    home="${TEST_ROOT}/setup-same-second-${provider}"
    bin="${TEST_ROOT}/setup-same-second-${provider}-bin"
    mkdir -p "${home}/.pi/agent" "$bin"
    models="${home}/.pi/agent/models.json"
    original="${TEST_ROOT}/setup-same-second-${provider}-original.json"
    printf '{"providers":{"%s":{"models":[{"id":"user-original"}]},"deepinfra-distill":{"models":[{"id":"openai/gpt-oss-20b"}]}}}\n' "$provider" > "$models"
    cp "$models" "$original"
    cat > "${bin}/date" <<'DATE_EOF'
#!/bin/sh
printf '%s\n' '20261111-120000'
DATE_EOF
    chmod +x "${bin}/date"
    for _ in 1 2; do
        env -u PI_CODING_AGENT_DIR -u DEEPINFRA_TOKEN -u MAAS_ANTHROPIC_TOKEN -u OPENDESIGN_GO_API_KEY \
            HOME="$home" PATH="${bin}:${PATH}" "$@" zsh "$script" >/dev/null 2>&1 \
            || fail "${script##*/} must succeed when it reruns in the same second"
    done
    mapfile -t backups < <(find "${home}/.pi/agent" -maxdepth 1 -name 'models.json.bak.*')
    assert_eq "${#backups[@]}" 2 "each run must keep its own models.json backup"
    found=0
    for backup in "${backups[@]}"; do
        if cmp -s "$backup" "$original"; then
            found=1
            break
        fi
    done
    [ "$found" -eq 1 ] \
        || fail "${script##*/} must keep the first models.json backup when it reruns in the same second"
}

# opencode_go・commandcode_goat は定義が変わらないと退避を作らないので、同じ setup の再実行では
# 退避名はぶつからない。同じ models.json を退避する別の setup を同じ秒に続けて実行すると、
# 退避名（秒単位）が同じになり、2 つ目が 1 つ目の退避（最初の内容）を上書きすると、成功表示の
# まま最初の models.json を失う。固定の時刻を返す fake の date で同じ秒を作り、最初の内容が
# どれかの退避に残ることを確かめる。退避名の文字列は照合しない。
test_setups_keep_first_backup_when_run_back_to_back_in_same_second() {
    local home bin models original backup found
    local -a backups
    home="${TEST_ROOT}/setup-back-to-back"
    bin="${TEST_ROOT}/setup-back-to-back-bin"
    mkdir -p "${home}/.pi/agent" "$bin"
    models="${home}/.pi/agent/models.json"
    original="${TEST_ROOT}/setup-back-to-back-original.json"
    printf '%s\n' '{"providers":{"commandcode":{"models":[{"id":"user-original"}]},"opencode-go":{"models":[{"id":"user-original"}]},"deepinfra-distill":{"models":[{"id":"openai/gpt-oss-20b"}]}}}' > "$models"
    cp "$models" "$original"
    cat > "${bin}/date" <<'DATE_EOF'
#!/bin/sh
printf '%s\n' '20261111-120000'
DATE_EOF
    # opencode_go は `pi --list-models <model>` の出力で provider とモデルの列の一致を確かめる。
    cat > "${bin}/pi" <<'PI_EOF'
#!/bin/sh
if [ "${1:-}" = "--list-models" ]; then
    printf 'opencode-go %s\n' "${2:-}"
fi
exit 0
PI_EOF
    chmod +x "${bin}/date" "${bin}/pi"
    env -u PI_CODING_AGENT_DIR -u COMMANDCODE_API_KEY HOME="$home" PATH="${bin}:${PATH}" \
        zsh "${REPO_ROOT}/scripts/setup_pi_commandcode_goat.zsh" >/dev/null 2>&1 \
        || fail "setup_pi_commandcode_goat.zsh must succeed on an existing environment"
    env -u PI_CODING_AGENT_DIR HOME="$home" PATH="${bin}:${PATH}" OPENCODE_API_KEY=dummy \
        zsh "${REPO_ROOT}/scripts/setup_pi_opencode_go.zsh" >/dev/null 2>&1 \
        || fail "setup_pi_opencode_go.zsh must succeed after another setup in the same second"
    mapfile -t backups < <(find "${home}/.pi/agent" -maxdepth 1 -name 'models.json.bak.*')
    assert_eq "${#backups[@]}" 2 "each setup must keep its own models.json backup"
    found=0
    for backup in "${backups[@]}"; do
        if cmp -s "$backup" "$original"; then
            found=1
            break
        fi
    done
    [ "$found" -eq 1 ] \
        || fail "the first models.json must survive in a backup when another setup runs in the same second"
}

INSTALL_SCRIPT="${REPO_ROOT}/.devcontainer/install_beforehand.bash"

# ---------------------------------------------------------------- pi-distill 撤去
# install_beforehand.bash 全体は sudo apt 等を含みテストで実行できないため、
# remove_pi_distill() 関数だけを取り出し、fake pi を PATH に載せた独立スクリプトで実行して検証する。
# fake pi は環境変数で、remove の失敗と、除去後の再一覧にも残り続ける状態を演出する。
FAKE_PI="${TEST_ROOT}/bin/pi"
FAKE_LOG="${TEST_ROOT}/pi-state/log"

make_fake_pi() {
    mkdir -p "${TEST_ROOT}/bin" "${TEST_ROOT}/pi-state" "${TEST_ROOT}/fake-home"
    cat > "$FAKE_PI" <<'FAKE_PI_EOF'
#!/bin/bash
set -u
log="${PI_FAKE_LOG:?}"
cmd="${1:-}"
shift || true
case "$cmd" in
    list)
        if [ "${FAKE_PI_KEEP_DISTILL:-0}" = 1 ]; then
            printf 'npm:pi-distill\n'
        fi
        ;;
    remove)
        printf 'remove: %s\n' "$*" >> "$log"
        if [ "${FAKE_PI_FAIL_REMOVE:-0}" = 1 ]; then
            echo "fake pi: remove failed" >&2
            exit 1
        fi
        ;;
    *)
        echo "fake pi: unexpected subcommand: ${cmd}" >&2
        exit 1
        ;;
esac
FAKE_PI_EOF
    chmod +x "$FAKE_PI"
}

run_remove_distill_fragment() {
    local src="${TEST_ROOT}/fragment-remove-distill.bash"
    awk '/^remove_pi_distill\(\) \{/{p=1} p{print} p && /^\}/{exit}' "$INSTALL_SCRIPT" > "$src"
    printf 'remove_pi_distill\n' >> "$src"
    env HOME="${TEST_ROOT}/fake-home" PATH="${TEST_ROOT}/bin:${PATH}" \
        PI_CODING_AGENT_DIR="${TEST_ROOT}/fake-home/.pi/agent" \
        PI_FAKE_LOG="$FAKE_LOG" \
        bash "$src"
}

seed_distill_manifests() {
    local npm_dir="${TEST_ROOT}/fake-home/.pi/agent/npm"
    mkdir -p "$npm_dir"
    printf '{\n  "dependencies": {\n    "pi-distill": "^1.9.2"\n  }\n}\n' > "${npm_dir}/package.json"
    printf '{\n  "packages": {\n    "node_modules/pi-distill": {}\n  }\n}\n' > "${npm_dir}/package-lock.json"
}

clear_distill_manifests() {
    rm -rf -- "${TEST_ROOT:?}/fake-home/.pi/agent/npm"
}

# 失敗を期待するテストが、関数を取り出せない・fake pi に届かないまま非 0 で通らないよう、
# fake pi の remove まで届いたことも確かめる。
test_remove_distill_fails_when_manifest_residue_remains() {
    # 一覧が綺麗でも npm マニフェストに残っていれば撤去を試み、remove に失敗してマニフェストに
    # 残るなら fail-loud。pi remove は未登録で exit 1 を返すため、成否は掃除後の実体で判定する。
    rm -f -- "${FAKE_LOG:?}"
    seed_distill_manifests
    local status
    set +e
    FAKE_PI_FAIL_REMOVE=1 run_remove_distill_fragment >/dev/null 2>&1
    status=$?
    set -e
    [ "$status" -ne 0 ] || fail "a surviving manifest residue must fail the removal"
    grep -q '^remove: ' "$FAKE_LOG" || fail "the removal must be tried through the fake pi"
    clear_distill_manifests
}

test_remove_distill_fails_when_still_registered() {
    # 一覧に登録があれば撤去を試み、除去後の再一覧に pi-distill が残っていたら非 0。
    rm -f -- "${FAKE_LOG:?}"
    clear_distill_manifests
    local status
    set +e
    FAKE_PI_KEEP_DISTILL=1 run_remove_distill_fragment >/dev/null 2>&1
    status=$?
    set -e
    [ "$status" -ne 0 ] || fail "pi-distill remaining after removal must fail the removal"
    grep -q '^remove: ' "$FAKE_LOG" || fail "the removal must be tried through the fake pi"
}

test_launchers_run_pi_with_their_own_config
test_launcher_refuses_blank_key piaq MAAS_ANTHROPIC_TOKEN
test_launcher_refuses_blank_key piodg OPENDESIGN_GO_API_KEY
test_setup_backs_up_modified_config
test_setup_if_absent_preserves_user_edits
test_setup_updates_existing_environment "${REPO_ROOT}/scripts/setup_pi.zsh" deepinfra DEEPINFRA_TOKEN=dummy
test_setup_updates_existing_environment "${REPO_ROOT}/scripts/setup_pi_alibaba.zsh" alibaba
test_setup_keeps_backup_on_same_second_rerun "${REPO_ROOT}/scripts/setup_pi.zsh" deepinfra DEEPINFRA_TOKEN=dummy
test_setup_keeps_backup_on_same_second_rerun "${REPO_ROOT}/scripts/setup_pi_alibaba.zsh" alibaba
test_setups_keep_first_backup_when_run_back_to_back_in_same_second
make_fake_pi
test_remove_distill_fails_when_manifest_residue_remains
test_remove_distill_fails_when_still_registered
printf 'OK test-pi-superagents\n'
