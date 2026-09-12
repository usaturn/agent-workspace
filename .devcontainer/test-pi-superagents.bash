#!/bin/bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HELPER="${REPO_ROOT}/.devcontainer/pi-superagents-exec.zsh"
TEST_ROOT="$(mktemp -d)"
ZSH_BIN="$(command -v zsh)"
trap 'rm -rf "${TEST_ROOT}"' EXIT

fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }

assert_eq() {
    local actual="$1" expected="$2" msg="$3"
    [ "$actual" = "$expected" ] || fail "$msg: expected='$expected' actual='$actual'"
}

assert_contains() {
    local haystack="$1" needle="$2" msg="$3"
    case "$haystack" in
        *"$needle"*) ;;
        *) fail "$msg: '$needle' not found in '$haystack'" ;;
    esac
}

# ランチャー用の一時 HOME を作る。config を置くかどうかを引数で選ぶ。
make_home() {
    local name="$1" with_config="$2"
    local home="${TEST_ROOT}/${name}"
    mkdir -p "${home}/.pi/agent/extensions/subagent"
    if [ "$with_config" = "with-config" ]; then
        mkdir -p "${home}/.pi/agent/extensions/subagent.d/${name}"
        printf '{"superagents":{"modelTiers":{}}}\n' \
            > "${home}/.pi/agent/extensions/subagent.d/${name}/config.json"
    fi
    printf '%s' "$home"
}

# ヘルパを source して pi_superagents_exec を dry-run で呼ぶ。
run_helper() {
    local home="$1" launcher="$2"; shift 2
    env HOME="$home" PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
        "${ZSH_BIN}" -c "source '${HELPER}'; pi_superagents_exec '${launcher}' \"\$@\"" _ "$@"
}

test_helper_exists() {
    [ -f "$HELPER" ] || fail "pi-superagents-exec.zsh missing"
}

test_dry_run_emits_bwrap_command() {
    local home out
    home="$(make_home pigo with-config)"
    out="$(run_helper "$home" pigo --provider opencode-go --model muse-spark-1.3-contributor)"
    assert_eq "$(printf '%s\n' "$out" | sed -n 1p)" "bwrap" "argv[0]"
    assert_contains "$out" "--dev-bind" "dev-bind option"
    assert_contains "$out" "--die-with-parent" "die-with-parent option"
    assert_contains "$out" "${home}/.pi/agent/extensions/subagent.d/pigo" "bind source"
    assert_contains "$out" "${home}/.pi/agent/extensions/subagent" "bind target"
    assert_contains "$out" "pi" "pi command"
    assert_contains "$out" "--provider" "passthrough of pi args"
    assert_contains "$out" "muse-spark-1.3-contributor" "passthrough of pi args"
}

test_bind_target_ignores_pi_coding_agent_dir() {
    # 拡張は os.homedir() を直接見るので、PI_CODING_AGENT_DIR を設定しても
    # bind 先は HOME 基準でなければならない。
    local home out
    home="$(make_home pigo with-config)"
    out="$(env PI_CODING_AGENT_DIR="${TEST_ROOT}/elsewhere" \
        HOME="$home" PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
        "${ZSH_BIN}" -c "source '${HELPER}'; pi_superagents_exec pigo")"
    assert_contains "$out" "${home}/.pi/agent/extensions/subagent" "bind target must follow HOME"
    case "$out" in
        *"${TEST_ROOT}/elsewhere"*) fail "bind target must not follow PI_CODING_AGENT_DIR" ;;
    esac
}

test_missing_config_fails_closed() {
    local home status out
    home="$(make_home pigod without-config)"
    set +e
    out="$(run_helper "$home" pigod 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "missing config must exit 1"
    assert_contains "$out" "setup_pi_superagents.zsh" "must point at the setup script"
    assert_contains "$out" "pigod" "must name the launcher"
}

test_missing_bwrap_fails_closed() {
    # command -v bwrap を失敗させるため PATH を空にする。zsh 自体は絶対パスで
    # 起動するので、PATH 制限は zsh プロセス側だけに効く。
    local home status out
    home="$(make_home piccg with-config)"
    mkdir -p "${TEST_ROOT}/emptybin"
    set +e
    out="$(env HOME="$home" PATH="${TEST_ROOT}/emptybin" \
        PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
        "${ZSH_BIN}" -c "source '${HELPER}'; pi_superagents_exec piccg" 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "missing bwrap must exit 1"
    assert_contains "$out" "bwrap" "must name bwrap"
}

CONFIG_DIR="${REPO_ROOT}/.devcontainer/pi-superagents"
PI_MODELS="${REPO_ROOT}/.devcontainer/pi-models.json"

# <launcher> <tier> の model 文字列を取り出す。
tier_model() {
    python3 -c '
import json, sys
data = json.load(open(sys.argv[1]))
print(data["superagents"]["modelTiers"][sys.argv[2]]["model"])
' "${CONFIG_DIR}/$1.json" "$2"
}

tier_thinking() {
    python3 -c '
import json, sys
data = json.load(open(sys.argv[1]))
print(data["superagents"]["modelTiers"][sys.argv[2]]["thinking"])
' "${CONFIG_DIR}/$1.json" "$2"
}

test_tier_tables() {
    local launcher tier expected
    # Issue #272 の表。launcher:cheap:balanced:max
    local -a rows=(
        "pigo:opencode-go/muse-spark-1.3-contributor:opencode-go/muse-spark-1.3-contributor:opencode-go/deepseek-v4.1-flash"
        "pigod:opencode-go/muse-spark-1.3-contributor:opencode-go/deepseek-v4.1-flash:opencode-go/deepseek-v4.1-flash"
        "piccg:commandcode/meta/muse-spark-1.3-contributor:commandcode/meta/muse-spark-1.3-contributor:commandcode/deepseek/deepseek-v4.1-flash"
        "piccd:commandcode/meta/muse-spark-1.3-contributor:commandcode/deepseek/deepseek-v4.1-flash:commandcode/deepseek/deepseek-v4.1-flash"
    )
    local row
    for row in "${rows[@]}"; do
        IFS=: read -r launcher cheap balanced max <<< "$row"
        [ -f "${CONFIG_DIR}/${launcher}.json" ] || fail "${launcher}.json missing"
        assert_eq "$(tier_model "$launcher" cheap)" "$cheap" "${launcher} cheap"
        assert_eq "$(tier_model "$launcher" balanced)" "$balanced" "${launcher} balanced"
        assert_eq "$(tier_model "$launcher" max)" "$max" "${launcher} max"
        for tier in cheap balanced max; do
            assert_eq "$(tier_thinking "$launcher" "$tier")" "max" "${launcher} ${tier} thinking"
        done
    done
}

test_commandcode_models_are_defined_in_pi_models() {
    # commandcode は Pi の built-in provider ではないので、models.json に
    # 定義が無いモデルを tier に置くと子 Pi が起動時に解決できない。
    python3 -c '
import json, sys

models = json.load(open(sys.argv[1]))
defined = {
    entry["id"]
    for entry in models["providers"]["commandcode"]["models"]
}
missing = []
for launcher in ("piccg", "piccd"):
    cfg = json.load(open(f"{sys.argv[2]}/{launcher}.json"))
    for tier, spec in cfg["superagents"]["modelTiers"].items():
        model = spec["model"]
        provider, _, model_id = model.partition("/")
        if provider != "commandcode":
            missing.append(f"{launcher}.{tier}: {model} is not a commandcode model")
        elif model_id not in defined:
            missing.append(f"{launcher}.{tier}: {model_id} not in pi-models.json")
if missing:
    print("\n".join(missing))
    sys.exit(1)
' "$PI_MODELS" "$CONFIG_DIR" || fail "commandcode tier models are not defined in pi-models.json"
}

test_opencode_go_tiers_use_opencode_go() {
    local launcher tier model
    for launcher in pigo pigod; do
        for tier in cheap balanced max; do
            model="$(tier_model "$launcher" "$tier")"
            case "$model" in
                opencode-go/*) ;;
                *) fail "${launcher}.${tier} must use opencode-go: ${model}" ;;
            esac
        done
    done
}

test_no_deepinfra_and_no_secrets() {
    local f
    for f in "${CONFIG_DIR}"/*.json; do
        if grep -qi "deepinfra" "$f"; then
            fail "$f must not reference DeepInfra"
        fi
        if grep -qiE "api[_-]?key|token|\\\$[A-Z_]*KEY" "$f"; then
            fail "$f must not contain credentials"
        fi
    done
}

test_configs_are_minimal_partial_configs() {
    # modelTiers だけを持つ部分 config にする。他のキーは bundled defaults から
    # deep-merge されるため、書くと更新に追従できなくなる。
    local f
    for f in "${CONFIG_DIR}"/*.json; do
        python3 -c '
import json, sys
data = json.load(open(sys.argv[1]))
assert list(data) == ["superagents"], list(data)
assert list(data["superagents"]) == ["modelTiers"], list(data["superagents"])
assert sorted(data["superagents"]["modelTiers"]) == ["balanced", "cheap", "max"]
' "$f" || fail "$f must contain only superagents.modelTiers with cheap/balanced/max"
    done
}

# ランチャーは install 後 ~/.local/bin に置かれるが、テストはリポジトリ内の
# 正本を直接叩く。ヘルパの探索がリポジトリ相対で解決できることも同時に見る。
run_launcher() {
    local home="$1" launcher="$2"; shift 2
    env HOME="$home" \
        COMMANDCODE_API_KEY="dummy-for-dry-run" \
        OPENCODE_API_KEY="dummy-for-dry-run" \
        PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
        zsh "${REPO_ROOT}/.devcontainer/${launcher}" "$@"
}

# dry-run 出力から pi へ渡る引数だけを取り出す（"--" の次の "pi" より後ろ）。
pi_args_of() {
    printf '%s\n' "$1" | awk 'seen { print } $0 == "pi" { seen = 1 }'
}

test_launchers_wrap_pi_with_their_own_config() {
    local launcher home out
    for launcher in pigo pigod piccg piccd; do
        home="$(make_home "$launcher" with-config)"
        out="$(run_launcher "$home" "$launcher")"
        assert_eq "$(printf '%s\n' "$out" | sed -n 1p)" "bwrap" "${launcher} argv[0]"
        assert_contains "$out" "${home}/.pi/agent/extensions/subagent.d/${launcher}" \
            "${launcher} bind source"
    done
}

test_launchers_preserve_parent_model_selection() {
    local home out args
    home="$(make_home pigo with-config)"
    args="$(pi_args_of "$(run_launcher "$home" pigo)")"
    assert_contains "$args" "opencode-go" "pigo provider"
    assert_contains "$args" "muse-spark-1.3-contributor" "pigo model"
    assert_contains "$args" "max" "pigo thinking"

    home="$(make_home pigod with-config)"
    args="$(pi_args_of "$(run_launcher "$home" pigod)")"
    assert_contains "$args" "opencode-go" "pigod provider"
    assert_contains "$args" "deepseek-v4.1-flash" "pigod model"

    home="$(make_home piccg with-config)"
    args="$(pi_args_of "$(run_launcher "$home" piccg)")"
    assert_contains "$args" "commandcode" "piccg provider"
    assert_contains "$args" "meta/muse-spark-1.3" "piccg model"

    home="$(make_home piccd with-config)"
    args="$(pi_args_of "$(run_launcher "$home" piccd)")"
    assert_contains "$args" "commandcode" "piccd provider"
    assert_contains "$args" "deepseek/deepseek-v4.1-flash" "piccd model"
}

test_launchers_forward_user_arguments() {
    local home args
    home="$(make_home pigo with-config)"
    args="$(pi_args_of "$(run_launcher "$home" pigo --resume)")"
    assert_contains "$args" "--resume" "user argument must reach pi"
}

test_commandcode_key_check_runs_before_launch() {
    local home status out
    home="$(make_home piccd with-config)"
    set +e
    out="$(env HOME="$home" PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
        COMMANDCODE_API_KEY= \
        zsh "${REPO_ROOT}/.devcontainer/piccd" 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "missing COMMANDCODE_API_KEY must exit 1"
    assert_contains "$out" "COMMANDCODE_API_KEY" "existing key check must still fire"
}

test_launcher_missing_config_fails_closed() {
    local home status out
    home="$(make_home pigo without-config)"
    # make_home は TEST_ROOT 配下を名前で再利用するため、先行する
    # with-config テストが置いた config.json が残りうる。確実に「config 無し」を
    # 作るため、このテストが使う launcher の config 一式を先に取り除く。
    rm -rf "${home}/.pi/agent/extensions/subagent.d/pigo"
    set +e
    out="$(run_launcher "$home" pigo 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "launcher must exit 1 without its config"
    assert_contains "$out" "setup_pi_superagents.zsh" "must point at the setup script"
}

SETUP="${REPO_ROOT}/scripts/setup_pi_superagents.zsh"

run_setup() {
    local home="$1"; shift
    env HOME="$home" zsh "$SETUP" "$@"
}

test_setup_places_all_four_configs() {
    local home launcher
    home="${TEST_ROOT}/setup-fresh"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    for launcher in pigo pigod piccg piccd; do
        [ -f "${home}/.pi/agent/extensions/subagent.d/${launcher}/config.json" ] \
            || fail "setup did not place ${launcher} config"
        diff -q "${CONFIG_DIR}/${launcher}.json" \
            "${home}/.pi/agent/extensions/subagent.d/${launcher}/config.json" >/dev/null \
            || fail "${launcher} config differs from the repository source"
    done
    [ -d "${home}/.pi/agent/extensions/subagent" ] || fail "setup did not create the shared dir"
    [ -f "${home}/.local/bin/pi-superagents-exec.zsh" ] || fail "setup did not place the helper"
}

test_setup_backs_up_modified_config() {
    local home config backups
    home="${TEST_ROOT}/setup-backup"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    config="${home}/.pi/agent/extensions/subagent.d/pigo/config.json"
    printf '{"superagents":{"modelTiers":{}}}\n' > "$config"
    run_setup "$home" >/dev/null
    backups="$(find "${home}/.pi/agent/extensions/subagent.d/pigo" -name 'config.json.bak.*' | wc -l)"
    [ "$backups" -ge 1 ] || fail "setup must back up a modified config"
    diff -q "${CONFIG_DIR}/pigo.json" "$config" >/dev/null \
        || fail "setup must restore the repository content"
}

test_setup_is_idempotent_without_changes() {
    local home backups
    home="${TEST_ROOT}/setup-idempotent"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    run_setup "$home" >/dev/null
    backups="$(find "${home}/.pi/agent/extensions/subagent.d" -name 'config.json.bak.*' | wc -l)"
    assert_eq "$backups" "0" "unchanged configs must not accumulate backups"
}

test_setup_if_absent_preserves_user_edits() {
    local home config
    home="${TEST_ROOT}/setup-if-absent"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    config="${home}/.pi/agent/extensions/subagent.d/piccd/config.json"
    printf '{"superagents":{"modelTiers":{"cheap":{"model":"x/y","thinking":"max"}}}}\n' > "$config"
    run_setup "$home" --if-absent >/dev/null
    grep -q '"x/y"' "$config" || fail "--if-absent must not overwrite an existing config"
}

test_setup_output_mentions_each_launcher() {
    local home out launcher
    home="${TEST_ROOT}/setup-report"
    mkdir -p "$home"
    out="$(run_setup "$home")"
    for launcher in pigo pigod piccg piccd; do
        assert_contains "$out" "$launcher" "setup report must mention ${launcher}"
    done
}

INSTALL_SCRIPT="${REPO_ROOT}/.devcontainer/install_beforehand.bash"
DEVCONTAINER_README="${REPO_ROOT}/.devcontainer/README.md"

test_install_script_drops_pi_subagents() {
    grep -q 'pi install --approve npm:pi-subagents' "$INSTALL_SCRIPT" \
        && fail "install_beforehand.bash must not install npm:pi-subagents"
    grep -q 'pi remove npm:pi-subagents' "$INSTALL_SCRIPT" \
        || fail "install_beforehand.bash must remove npm:pi-subagents"
    return 0
}

test_install_script_installs_pi_superagents() {
    grep -q 'pi install --approve npm:@teelicht/pi-superagents' "$INSTALL_SCRIPT" \
        || fail "install_beforehand.bash must install @teelicht/pi-superagents"
    grep -q 'git:github.com/obra/superpowers' "$INSTALL_SCRIPT" \
        || fail "superpowers must stay installed"
}

test_install_script_seeds_launcher_configs() {
    grep -q 'setup_pi_superagents.zsh --if-absent' "$INSTALL_SCRIPT" \
        || fail "install_beforehand.bash must seed launcher configs"
}

test_readme_documents_the_mechanism() {
    local launcher
    grep -q 'pi-superagents' "$DEVCONTAINER_README" \
        || fail "README must document pi-superagents"
    grep -q 'bwrap' "$DEVCONTAINER_README" \
        || fail "README must explain the bwrap bind"
    grep -q 'setup_pi_superagents.zsh' "$DEVCONTAINER_README" \
        || fail "README must document how to update tiers"
    for launcher in pigo pigod piccg piccd; do
        grep -q "$launcher" "$DEVCONTAINER_README" \
            || fail "README must list ${launcher}"
    done
}

test_helper_exists
test_dry_run_emits_bwrap_command
test_bind_target_ignores_pi_coding_agent_dir
test_missing_config_fails_closed
test_missing_bwrap_fails_closed
test_tier_tables
test_commandcode_models_are_defined_in_pi_models
test_opencode_go_tiers_use_opencode_go
test_no_deepinfra_and_no_secrets
test_configs_are_minimal_partial_configs
test_launchers_wrap_pi_with_their_own_config
test_launchers_preserve_parent_model_selection
test_launchers_forward_user_arguments
test_commandcode_key_check_runs_before_launch
test_launcher_missing_config_fails_closed
test_setup_places_all_four_configs
test_setup_backs_up_modified_config
test_setup_is_idempotent_without_changes
test_setup_if_absent_preserves_user_edits
test_setup_output_mentions_each_launcher
test_install_script_drops_pi_subagents
test_install_script_installs_pi_superagents
test_install_script_seeds_launcher_configs
test_readme_documents_the_mechanism
printf 'OK test-pi-superagents (task5)\n'
