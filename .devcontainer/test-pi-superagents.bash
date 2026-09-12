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

test_helper_exists
test_dry_run_emits_bwrap_command
test_bind_target_ignores_pi_coding_agent_dir
test_missing_config_fails_closed
test_missing_bwrap_fails_closed
printf 'OK test-pi-superagents (task1)\n'
