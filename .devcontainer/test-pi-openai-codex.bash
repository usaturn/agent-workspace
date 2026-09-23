#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf "${TEST_ROOT}"' EXIT
unset PI_CODING_AGENT_DIR
cd "$REPO_ROOT"

fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }
assert_eq() {
    [ "$1" = "$2" ] || fail "$3: expected='$2' actual='$1'"
}
setup_for_home() {
    local output
    output="$(env HOME="$1" zsh "${REPO_ROOT}/scripts/setup_pi_superagents.zsh" 2>&1)" \
        || fail "pi-superagents setup failed: ${output}"
}

test_setup_places_independent_gpt6_tiers() {
    local home="${TEST_ROOT}/setup" launcher model tier config
    mkdir -p "$home"
    setup_for_home "$home"

    for launcher in piga pigs pigl; do
        case "$launcher" in
            piga) model=gpt-6-astra ;;
            pigs) model=gpt-6-sol ;;
            pigl) model=gpt-6-luna ;;
        esac
        config="${home}/.pi/agent/extensions/subagent.d/${launcher}/config.json"
        [ -f "$config" ] || fail "setup did not place ${launcher} config"
        for tier in cheap balanced max; do
            python3 - "$config" "$tier" "openai-codex/${model}" <<'PY' || fail "${launcher}.${tier} must use ${model} at max thinking"
import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    tier = json.load(source)["superagents"]["modelTiers"][sys.argv[2]]
assert tier == {"model": sys.argv[3], "thinking": "max"}
PY
        done
    done
}

test_launchers_select_models_and_forward_arguments() {
    local home="${TEST_ROOT}/launch" launcher model output args expected
    mkdir -p "${home}/.pi/agent"
    printf '%s\n' '{"openai-codex":{"type":"oauth","access":"test-access","refresh":"test-refresh","expires":9999999999999}}' \
        > "${home}/.pi/agent/auth.json"
    setup_for_home "$home"

    for launcher in piga pigs pigl; do
        case "$launcher" in
            piga) model=gpt-6-astra ;;
            pigs) model=gpt-6-sol ;;
            pigl) model=gpt-6-luna ;;
        esac
        [ -x "${REPO_ROOT}/.devcontainer/${launcher}" ] || fail "${launcher} must be executable"
        output="$(env HOME="$home" PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
            zsh "${REPO_ROOT}/.devcontainer/${launcher}" --resume)"
        args="$(printf '%s\n' "$output" | awk 'seen { print } $0 == "pi" { seen = 1 }')"
        expected="$(printf '%s\n' --provider openai-codex --model "$model" --thinking max --resume)"
        assert_eq "$args" "$expected" "${launcher} Pi arguments"
        printf '%s\n' "$output" | grep -Fxq "${home}/.pi/agent/extensions/subagent.d/${launcher}" \
            || fail "${launcher} must use its own tier config"
    done
}

test_launchers_accept_tilde_agent_dir() {
    local home="${TEST_ROOT}/tilde-auth" launcher model agent_dir output args expected
    mkdir -p "${home}/.pi/agent"
    printf '%s\n' '{"openai-codex":{"type":"oauth","access":"test-access","refresh":"test-refresh","expires":9999999999999}}' \
        > "${home}/.pi/agent/auth.json"
    printf '%s\n' '{"openai-codex":{"type":"oauth","access":"test-access","refresh":"test-refresh","expires":9999999999999}}' \
        > "${home}/auth.json"
    setup_for_home "$home"

    for launcher in piga pigs pigl; do
        case "$launcher" in
            piga) model=gpt-6-astra ;;
            pigs) model=gpt-6-sol ;;
            pigl) model=gpt-6-luna ;;
        esac
        expected="$(printf '%s\n' --provider openai-codex --model "$model" --thinking max --resume)"
        for agent_dir in "${home}/.pi/agent" '~/.pi/agent' '~'; do
            output="$(env HOME="$home" PI_CODING_AGENT_DIR="$agent_dir" \
                PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
                zsh "${REPO_ROOT}/.devcontainer/${launcher}" --resume 2>&1)" \
                || fail "${launcher} rejected ${agent_dir}: ${output}"
            args="$(printf '%s\n' "$output" | awk 'seen { print } $0 == "pi" { seen = 1 }')"
            assert_eq "$args" "$expected" "${launcher} Pi arguments with ${agent_dir}"
        done
    done
}

test_missing_oauth_guides_login_without_requesting_api_key() {
    local home="${TEST_ROOT}/no-oauth" launcher output status
    mkdir -p "$home"
    setup_for_home "$home"

    for launcher in piga pigs pigl; do
        set +e
        output="$(env HOME="$home" PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
            zsh "${REPO_ROOT}/.devcontainer/${launcher}" 2>&1)"
        status=$?
        set -e
        assert_eq "$status" "1" "${launcher} must stop without OAuth"
        printf '%s\n' "$output" | grep -Fq '/login openai-codex' \
            || fail "${launcher} must explain direct Codex OAuth login"
        case "$output" in
            *'ChatGPT Plus/Pro (Codex)'*) fail "${launcher} must not name a nonexistent login choice" ;;
            *OPENAI_API_KEY*) fail "${launcher} must not request OPENAI_API_KEY" ;;
        esac
    done
}

test_install_places_all_three_launchers() {
    local home="${TEST_ROOT}/install" launcher
    mkdir -p "$home"
    {
        printf '%s\n' 'step() { :; }' 'fail() { printf "%s\n" "$1" >&2; exit 1; }'
        awk '/^step "Placing the launchers / { copy = 1 } /^step "Writing the pi-superagents / { copy = 0 } copy' \
            "${REPO_ROOT}/.devcontainer/install_beforehand.bash"
    } | env HOME="$home" bash -e

    for launcher in piga pigs pigl; do
        [ -x "${home}/.local/bin/${launcher}" ] || fail "install did not place executable ${launcher}"
        cmp -s "${REPO_ROOT}/.devcontainer/${launcher}" "${home}/.local/bin/${launcher}" \
            || fail "installed ${launcher} differs from the source"
    done
}

test_live_openai_codex_models() {
    [ "${PI_CODEX_LIVE_CHECK:-0}" = 1 ] || return 0

    local version model output
    version="$(pi --version)" || fail "pi --version failed"
    dpkg --compare-versions "$version" ge 0.87.1 \
        || fail "Pi 0.87.1 or newer is required (installed: ${version})"

    for model in gpt-6-astra gpt-6-sol gpt-6-luna; do
        output="$(pi --list-models "$model")" || fail "pi --list-models ${model} failed"
        printf '%s\n' "$output" | awk -v model="$model" \
            '$1 == "openai-codex" && $2 == model { found = 1 } END { exit !found }' \
            || fail "openai-codex/${model} is unavailable; log in with /login or update Pi"
    done
}

test_setup_places_independent_gpt6_tiers
test_launchers_select_models_and_forward_arguments
test_launchers_accept_tilde_agent_dir
test_missing_oauth_guides_login_without_requesting_api_key
test_install_places_all_three_launchers
test_live_openai_codex_models
printf 'OK test-pi-openai-codex\n'
