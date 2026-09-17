#!/bin/bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HELPER="${REPO_ROOT}/.devcontainer/pi-superagents-exec.zsh"
TEST_ROOT="$(mktemp -d)"
ZSH_BIN="$(command -v zsh)"
trap 'rm -rf "${TEST_ROOT}"' EXIT

# 呼び出し側の PI_CODING_AGENT_DIR で結果が変わらないよう、スイート全体で
# 無効化する。必要なテストは呼び出し単位で明示的に設定する。
unset PI_CODING_AGENT_DIR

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
    # bind 元・重ね先を位置で固定する。これらは argv 配列の 7 番目 (src) と
    # 8 番目 (dst) に並ぶ。部分一致だけでは重ね先が bind 元の部分文字列に
    # なるため、SRC/DEST が逆でも通ってしまう。
    assert_eq "$(printf '%s\n' "$out" | sed -n 7p)" \
        "${home}/.pi/agent/extensions/subagent.d/pigo" "bind src must be argv[7]"
    assert_eq "$(printf '%s\n' "$out" | sed -n 8p)" \
        "${home}/.pi/agent/extensions/subagent" "bind dst must be argv[8]"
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
    # 重ね先 (argv[8]) を HOME 基準の共有ディレクトリに位置で固定する。
    assert_eq "$(printf '%s\n' "$out" | sed -n 8p)" \
        "${home}/.pi/agent/extensions/subagent" "bind dst must equal HOME-based shared dir"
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

# ------------------------------------------------------------------ dry-run 判定
# PI_SUPERAGENTS_LAUNCHER_DRY_RUN が文字列 "1" のときだけ argv 表示になり、
# それ以外（未設定 / "" / "0" / "false"）は本当に bwrap を起動する。本当の
# bwrap を起動しないよう、PATH 先頭に呼び出しを記録する fake bwrap を置く。
BWRAP_SHIM_DIR="${TEST_ROOT}/bwrapbin"
FAKE_BWRAP_LOG="${TEST_ROOT}/bwrap-state/log"

make_bwrap_shim() {
    mkdir -p "$BWRAP_SHIM_DIR" "${TEST_ROOT}/bwrap-state"
    cat > "${BWRAP_SHIM_DIR}/bwrap" <<'BWRAP_SHIM_EOF'
#!/bin/bash
printf 'bwrap invoked with %s args\n' "$#" >> "${FAKE_BWRAP_LOG:?}"
printf '%s\n' "$@" >> "${FAKE_BWRAP_LOG:?}"
BWRAP_SHIM_EOF
    chmod +x "${BWRAP_SHIM_DIR}/bwrap"
}

# ヘルパを指定の dry-run 値で呼ぶ。PATH 先頭に fake bwrap を載せ、実環境の
# bwrap に影響を与えない。
run_helper_dry_run() {
    local home="$1" launcher="$2" drv="$3"; shift 3
    env HOME="$home" PATH="${BWRAP_SHIM_DIR}:${PATH}" FAKE_BWRAP_LOG="$FAKE_BWRAP_LOG" \
        PI_SUPERAGENTS_LAUNCHER_DRY_RUN="$drv" \
        "${ZSH_BIN}" -c "source '${HELPER}'; pi_superagents_exec '${launcher}' \"\$@\"" _ "$@"
}

test_dry_run_one_prints_argv_without_exec() {
    # =1 は argv を表示するだけで、fake bwrap を呼ばない。
    local home out
    home="$(make_home dry1 with-config)"
    make_bwrap_shim
    rm -f "$FAKE_BWRAP_LOG"
    out="$(run_helper_dry_run "$home" dry1 1 --provider opencode-go)"
    assert_eq "$(printf '%s\n' "$out" | sed -n 1p)" "bwrap" "argv[0]"
    assert_contains "$out" "--dev-bind" "dev-bind option"
    [ ! -e "$FAKE_BWRAP_LOG" ] || fail "dry-run (=1) must not exec bwrap"
}

test_dry_run_zero_execs_bwrap() {
    # =0 は通常起動と同じく fake bwrap を exec する。
    local home log
    home="$(make_home dry0 with-config)"
    make_bwrap_shim
    rm -f "$FAKE_BWRAP_LOG"
    run_helper_dry_run "$home" dry0 0 --provider opencode-go
    log="$(cat "$FAKE_BWRAP_LOG")"
    assert_contains "$log" "bwrap invoked with" "=0 must exec bwrap"
    assert_contains "$log" "--dev-bind" "=0 must pass the bind args to bwrap"
    assert_contains "$log" "--provider" "=0 must pass user args to bwrap"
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
        "pigou:opencode-go/union-alpha:opencode-go/union-alpha:opencode-go/union-alpha"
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
    for launcher in pigo pigod pigou; do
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
        PI_CODING_AGENT_DIR="${home}/.pi/agent" \
        COMMANDCODE_API_KEY="dummy-for-dry-run" \
        OPENCODE_API_KEY="dummy-for-dry-run" \
        PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
        zsh "${REPO_ROOT}/.devcontainer/${launcher}" "$@"
}

# dry-run 出力から pi へ渡る引数だけを取り出す（"--" の次の "pi" より後ろ）。
pi_args_of() {
    printf '%s\n' "$1" | awk 'seen { print } $0 == "pi" { seen = 1 }'
}

# run_launcher は zsh 経由で起動するため実行ビットを必要としない。
# リポジトリからの直接実行を案内するランチャーの git モード落ちをここで検出する。
test_launcher_files_are_executable() {
    local launcher
    for launcher in pigo pigod pigou piccg piccd; do
        [ -x "${REPO_ROOT}/.devcontainer/${launcher}" ] \
            || fail ".devcontainer/${launcher} must be executable (git mode 100755)"
    done
}

test_launchers_wrap_pi_with_their_own_config() {
    local launcher home out
    for launcher in pigo pigod pigou piccg piccd; do
        home="$(make_home "$launcher" with-config)"
        out="$(run_launcher "$home" "$launcher")"
        assert_eq "$(printf '%s\n' "$out" | sed -n 1p)" "bwrap" "${launcher} argv[0]"
        assert_contains "$out" "${home}/.pi/agent/extensions/subagent.d/${launcher}" \
            "${launcher} bind source"
        # 重ね先 (argv[8]) を固定。部分一致だと bind 元の部分文字列に化けて通るため。
        assert_eq "$(printf '%s\n' "$out" | sed -n 8p)" \
            "${home}/.pi/agent/extensions/subagent" "${launcher} bind dst"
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

    home="$(make_home pigou with-config)"
    args="$(pi_args_of "$(run_launcher "$home" pigou)")"
    assert_contains "$args" "opencode-go" "pigou provider"
    assert_contains "$args" "union-alpha" "pigou model"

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

test_pigou_missing_model_def_fails_with_guidance() {
    local home status out
    # 専用の home を使う。make_home pigou で同名の home を再利用すると、ここで
    # 置く models.json が他の pigou テストへ漏れる。
    home="${TEST_ROOT}/pigou-stale-models"
    mkdir -p "${home}/.pi/agent/extensions/subagent" \
        "${home}/.pi/agent/extensions/subagent.d/pigou"
    printf '{"superagents":{"modelTiers":{}}}\n' \
        > "${home}/.pi/agent/extensions/subagent.d/pigou/config.json"
    # union-alpha を含まない既存 models.json（このランチャー追加前の環境）を再現する。
    printf '%s\n' '{"providers":{"opencode-go":{"models":[{"id":"muse-spark-1.3-contributor"}]}}}' \
        > "${home}/.pi/agent/models.json"
    set +e
    out="$(run_launcher "$home" pigou 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "pigou must exit 1 when union-alpha is undefined"
    assert_contains "$out" 'model "union-alpha" is not defined' "must name the missing model"
    assert_contains "$out" "setup_pi_opencode_go.zsh" "must point at the setup script"

    printf '%s\n' '{"providers":{"opencode-go":{"models":[{"id":"union-alpha"}]}}}' \
        > "${home}/.pi/agent/models.json"
    out="$(run_launcher "$home" pigou)"
    assert_contains "$out" "union-alpha" "defined model must reach argv"
}

test_pigou_missing_provider_def_fails_with_guidance() {
    local home status out
    # providers.opencode-go 自体を持たない models.json（commandcode だけを
    # セットアップした環境）では、モデル欠落ではなくプロバイダ欠落を案内する。
    home="${TEST_ROOT}/pigou-no-provider-models"
    mkdir -p "${home}/.pi/agent"
    printf '%s\n' '{"providers":{"commandcode":{"models":[{"id":"meta/muse-spark-1.3"}]}}}' \
        > "${home}/.pi/agent/models.json"
    set +e
    out="$(run_launcher "$home" pigou 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "pigou must exit 1 when opencode-go provider is absent"
    assert_contains "$out" 'provider "opencode-go" is not defined' "must name the missing provider"
    assert_contains "$out" "setup_pi_opencode_go.zsh" "must point at the setup script"

    # providers キー自体を持たない models.json でも union-alpha は確実に
    # 未定義なので、スキップではなく同じ案内で止まる。
    printf '%s\n' '{}' > "${home}/.pi/agent/models.json"
    set +e
    out="$(run_launcher "$home" pigou 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "pigou must exit 1 when providers key is absent"
    assert_contains "$out" 'provider "opencode-go" is not defined' "must name the missing provider"
    assert_contains "$out" "setup_pi_opencode_go.zsh" "must point at the setup script"
}

test_run_launcher_ignores_external_pi_coding_agent_dir() {
    local home foreign status out
    # 呼び出し側で PI_CODING_AGENT_DIR を export していても、run_launcher は
    # テスト用 home 配下へ固定する。実環境側の models.json を読んで誤って
    # 成功扱いになることを防ぐ（test_bind_target_ignores_pi_coding_agent_dir
    # と対になるランチャー側の観点）。
    home="${TEST_ROOT}/pigou-env-isolation"
    foreign="${TEST_ROOT}/pigou-env-isolation-foreign"
    mkdir -p "${home}/.pi/agent/extensions/subagent" \
        "${home}/.pi/agent/extensions/subagent.d/pigou" "$foreign"
    printf '{"superagents":{"modelTiers":{}}}\n' \
        > "${home}/.pi/agent/extensions/subagent.d/pigou/config.json"
    printf '%s\n' '{"providers":{"opencode-go":{"models":[{"id":"muse-spark-1.3-contributor"}]}}}' \
        > "${home}/.pi/agent/models.json"
    # 外部環境側は union-alpha 定義済み。こちらを読まれると exit 0 になる。
    printf '%s\n' '{"providers":{"opencode-go":{"models":[{"id":"union-alpha"}]}}}' \
        > "${foreign}/models.json"
    set +e
    out="$(PI_CODING_AGENT_DIR="$foreign" run_launcher "$home" pigou 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "run_launcher must pin PI_CODING_AGENT_DIR to the test home"
    assert_contains "$out" 'model "union-alpha" is not defined' "must read the test home's models.json"
}

test_pigou_models_json_uses_home_fallback() {
    local home status out
    # run_launcher は PI_CODING_AGENT_DIR をテスト用 home へ固定するため、
    # それ経由では pigou の PI_DIR 解決が ${HOME}/.pi/agent へのフォールバックを
    # 通らない。env -u で直接起動し、フォールバック経路の models.json 判定を
    # 被覆する。
    home="${TEST_ROOT}/pigou-home-fallback"
    mkdir -p "${home}/.pi/agent/extensions/subagent" \
        "${home}/.pi/agent/extensions/subagent.d/pigou"
    printf '{"superagents":{"modelTiers":{}}}\n' \
        > "${home}/.pi/agent/extensions/subagent.d/pigou/config.json"
    # union-alpha を含まない models.json がフォールバック先にある環境。
    printf '%s\n' '{"providers":{"opencode-go":{"models":[{"id":"muse-spark-1.3-contributor"}]}}}' \
        > "${home}/.pi/agent/models.json"
    set +e
    out="$(env -u PI_CODING_AGENT_DIR HOME="$home" \
        PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
        zsh "${REPO_ROOT}/.devcontainer/pigou" 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "pigou must exit 1 via the HOME fallback PI_DIR"
    assert_contains "$out" 'model "union-alpha" is not defined' \
        "must read models.json under HOME/.pi/agent"

    # フォールバック先の定義が正しく読まれることも確認する。
    printf '%s\n' '{"providers":{"opencode-go":{"models":[{"id":"union-alpha"}]}}}' \
        > "${home}/.pi/agent/models.json"
    out="$(env -u PI_CODING_AGENT_DIR HOME="$home" \
        PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1 \
        zsh "${REPO_ROOT}/.devcontainer/pigou")"
    assert_contains "$out" "union-alpha" "defined model must reach argv via fallback"
}

SETUP="${REPO_ROOT}/scripts/setup_pi_superagents.zsh"

run_setup() {
    local home="$1"; shift
    env HOME="$home" zsh "$SETUP" "$@"
}

test_setup_places_all_launcher_configs() {
    local home launcher
    home="${TEST_ROOT}/setup-fresh"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    for launcher in pigo pigod pigou piccg piccd; do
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

# 固定時刻の date shim。PATH の先頭に載せて setup_pi_superagents.zsh から見える
# ようにする。実時刻に依存せず、同一 "秒" での退避衝突を再現できるようにする。
DATE_SHIM_DIR="${TEST_ROOT}/dateshim"

make_date_shim() {
    local ts="$1"
    mkdir -p "$DATE_SHIM_DIR"
    cat > "${DATE_SHIM_DIR}/date" <<DATE_SHIM_EOF
#!/bin/bash
if [ "\$1" = "+%Y%m%d-%H%M%S" ]; then
    printf '%s\n' '$ts'
    exit 0
fi
exec /usr/bin/date "\$@"
DATE_SHIM_EOF
    chmod +x "${DATE_SHIM_DIR}/date"
}

# date shim を PATH に載せて setup を実行する。
run_setup_shim() {
    local home="$1"; shift
    env HOME="$home" PATH="${DATE_SHIM_DIR}:${PATH}" zsh "$SETUP" "$@"
}

test_setup_preserves_prior_generation_on_name_collision() {
    # 固定時刻の date shim で「同一秒」の退避名衝突を作る。内容の異なる config を
    # 2 回退避させ、2 世代が別ファイル (.bak.<ts> と .bak.<ts>.1) に残り、
    # それぞれの世代の内容が上書きされず保存されることを内容まで検証する。
    local ts home config dir gen1 gen2 backups base
    ts='20260912-094438'
    make_date_shim "$ts"
    home="${TEST_ROOT}/setup-collision"
    mkdir -p "$home"
    run_setup_shim "$home" >/dev/null
    dir="${home}/.pi/agent/extensions/subagent.d/pigo"
    config="${dir}/config.json"
    gen1='{"superagents":{"modelTiers":{"gen":"one"}}}'
    gen2='{"superagents":{"modelTiers":{"gen":"two"}}}'
    printf '%s\n' "$gen1" > "$config"
    run_setup_shim "$home" >/dev/null
    printf '%s\n' "$gen2" > "$config"
    run_setup_shim "$home" >/dev/null

    backups="$(find "$dir" -name 'config.json.bak.*' | sort)"
    assert_eq "$(printf '%s\n' "$backups" | wc -l)" "2" \
        "two generations must be preserved, not overwritten"
    base="config.json.bak.${ts}"
    assert_contains "$backups" "${base}" "generation 1 must keep the base name"
    assert_contains "$backups" "${base}.1" "generation 2 must be saved as .1 on collision"
    grep -q '"gen":"one"' "${dir}/${base}" \
        || fail "generation 1 content must be preserved in ${base}"
    grep -q '"gen":"two"' "${dir}/${base}.1" \
        || fail "generation 2 content must be preserved in ${base}.1"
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
    for launcher in pigo pigod pigou piccg piccd; do
        assert_contains "$out" "$launcher" "setup report must mention ${launcher}"
    done
}

# pi-superagents のスキル探索は git パッケージを見ないため、setup は Pi の
# ユーザー設定 skills に Superpowers の skills を足す。
test_setup_adds_superpowers_skills_path() {
    local home settings
    home="${TEST_ROOT}/setup-skills"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    settings="${home}/.pi/agent/settings.json"
    [ -f "$settings" ] || fail "setup did not create ${settings}"
    python3 - "$settings" <<'PY' || fail "setup did not add the Superpowers skills path"
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)

assert "git/github.com/obra/superpowers/skills" in data["skills"], data
PY
}

test_setup_keeps_existing_settings_keys() {
    local home settings
    home="${TEST_ROOT}/setup-skills-existing"
    mkdir -p "${home}/.pi/agent"
    printf '{\n  "packages": ["npm:x"],\n  "theme": "dark"\n}\n' \
        > "${home}/.pi/agent/settings.json"
    run_setup "$home" >/dev/null
    settings="${home}/.pi/agent/settings.json"
    python3 - "$settings" <<'PY' || fail "setup must preserve existing settings keys"
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)

assert data["packages"] == ["npm:x"], data
assert data["theme"] == "dark", data
assert "git/github.com/obra/superpowers/skills" in data["skills"], data
PY
    local backups
    backups="$(find "${home}/.pi/agent" -maxdepth 1 -name 'settings.json.bak.*' | wc -l)"
    [ "$backups" -ge 1 ] || fail "setup must back up a modified settings file"
}

test_setup_skills_entry_is_idempotent() {
    local home settings first second
    home="${TEST_ROOT}/setup-skills-idempotent"
    mkdir -p "$home"
    run_setup "$home" >/dev/null
    settings="${home}/.pi/agent/settings.json"
    first="$(cat "$settings")"
    run_setup "$home" >/dev/null
    second="$(cat "$settings")"
    assert_eq "$second" "$first" "setup must not rewrite an unchanged settings file"
    assert_eq "$(grep -c 'superpowers/skills' "$settings")" "1" "skills entry must not be duplicated"
}

test_setup_survives_broken_settings_json() {
    local home out
    home="${TEST_ROOT}/setup-skills-broken"
    mkdir -p "${home}/.pi/agent"
    printf '{ broken\n' > "${home}/.pi/agent/settings.json"
    if ! out="$(run_setup "$home" 2>&1)"; then
        fail "broken settings.json must not abort setup"
    fi
    assert_contains "$out" "WARNING: Superpowers スキルの探索パスを設定できませんでした" \
        "broken settings must warn about the missing skills path"
    assert_eq "$(cat "${home}/.pi/agent/settings.json")" "{ broken" \
        "broken settings must be left untouched"
}

# settings.json の退避も、launcher config と同じく同一秒の名前衝突で前世代を失って
# はならない。固定時刻の date shim で「同一秒」を作り、内容の異なる settings.json を
# 2 回退避させ、2 世代が別ファイル (.bak.<ts> と .bak.<ts>.1) に内容ごと残ることを
# 検証する。エントリがある状態では退避が走らないため、世代の間で skills を外す。
test_setup_settings_backup_preserves_prior_generation_on_name_collision() {
    local ts home settings base dir backups
    ts='20260913-112233'
    make_date_shim "$ts"
    home="${TEST_ROOT}/setup-skills-collision"
    mkdir -p "${home}/.pi/agent"
    dir="${home}/.pi/agent"
    settings="${dir}/settings.json"
    printf '{\n  "gen": "one"\n}\n' > "$settings"
    run_setup_shim "$home" >/dev/null
    printf '{\n  "gen": "two"\n}\n' > "$settings"
    run_setup_shim "$home" >/dev/null

    backups="$(find "$dir" -maxdepth 1 -name 'settings.json.bak.*' | sort)"
    assert_eq "$(printf '%s\n' "$backups" | wc -l)" "2" \
        "two settings generations must be preserved, not overwritten"
    base="settings.json.bak.${ts}"
    assert_contains "$backups" "${base}" "generation 1 must keep the base name"
    assert_contains "$backups" "${base}.1" "generation 2 must be saved as .1 on collision"
    grep -q '"gen": "one"' "${dir}/${base}" \
        || fail "generation 1 content must be preserved in ${base}"
    grep -q '"gen": "two"' "${dir}/${base}.1" \
        || fail "generation 2 content must be preserved in ${base}.1"
}

# settings.json は ~/.pi 経由でホストと共有されるため、書き込みが失敗しても既存の
# 内容を失ってはならない。json.dumps を失敗させる sitecustomize を PYTHONPATH に
# 載せて書き込み失敗を注入し、警告を出して setup が続くこと、既存ファイルがバイト
# 単位で無傷であること、一時ファイルが残らないことを検証する。
test_setup_settings_write_failure_keeps_original() {
    local home dir settings shim before after out leftovers
    home="${TEST_ROOT}/setup-skills-write-failure"
    dir="${home}/.pi/agent"
    mkdir -p "$dir"
    settings="${dir}/settings.json"
    printf '{\n  "packages": ["npm:x"],\n  "theme": "dark"\n}\n' > "$settings"
    before="$(cksum < "$settings")"

    shim="${TEST_ROOT}/write-failure-shim"
    mkdir -p "$shim"
    cat > "${shim}/sitecustomize.py" <<'SHIM_EOF'
import json

_original_dumps = json.dumps


def dumps(*args, **kwargs):
    # setup の書き込みだけを失敗させる。読み取り側は json.loads を使う。
    if kwargs.get("indent") == 2:
        raise OSError(28, "No space left on device")
    return _original_dumps(*args, **kwargs)


json.dumps = dumps
SHIM_EOF

    if ! out="$(env HOME="$home" PYTHONPATH="$shim" zsh "$SETUP" 2>&1)"; then
        fail "a failed settings write must not abort setup"
    fi
    assert_contains "$out" "WARNING: Superpowers スキルの探索パスを設定できませんでした" \
        "a failed settings write must warn about the missing skills path"

    after="$(cksum < "$settings")"
    assert_eq "$after" "$before" "a failed settings write must leave the original untouched"
    leftovers="$(find "$dir" -maxdepth 1 -name 'settings.json.*.tmp' | wc -l)"
    assert_eq "$leftovers" "0" "a failed settings write must not leave a temporary file"
}

# ------------------------------------------------------------------ 完了表示の起動経路
# 完了表示は、ランチャーが実際に Pi を起動する経路（bwrap wrapper 経由）を正しく
# 説明しなければならない。ランチャー自身の summary は provider/model/models/thinking
# をランチャーから Pi へ渡す引数として示し、その経路が pi-superagents の bwrap
# wrapper を通ることと、tier 設定が ~/.pi/agent/extensions/subagent.d/<launcher>/
# config.json にあることを含める。
SETUP_OPENCODE="${REPO_ROOT}/scripts/setup_pi_opencode_go.zsh"
SETUP_COMMANDCODE="${REPO_ROOT}/scripts/setup_pi_commandcode_goat.zsh"

# 両 setup スクリプトが command -v pi / pi --list-models / pi update --models を
# 使うため、PATH 先頭に置く fake pi。実環境の pi には影響を与えない。
make_setup_pi_fake() {
    mkdir -p "${TEST_ROOT}/setuppi"
    cat > "${TEST_ROOT}/setuppi/pi" <<'SETUP_PI_EOF'
#!/bin/bash
case "$1" in
    update)
        exit 0
        ;;
    --list-models)
        case "$2" in
            muse-spark-1.3-contributor)
                printf 'opencode-go muse-spark-1.3-contributor 128k\n'
                ;;
            deepseek-v4.1-flash)
                printf 'opencode-go deepseek-v4.1-flash 128k\n'
                ;;
            union-alpha)
                printf 'opencode-go union-alpha 262k\n'
                ;;
            *)
                printf 'No models matching "%s"\n' "$2"
                exit 0
                ;;
        esac
        exit 0
        ;;
esac
exit 0
SETUP_PI_EOF
    chmod +x "${TEST_ROOT}/setuppi/pi"
}

run_opencode_setup() {
    local home="$1"; shift
    env HOME="$home" PATH="${TEST_ROOT}/setuppi:${PATH}" \
        OPENCODE_API_KEY="dummy-opencode-key" zsh "$SETUP_OPENCODE" "$@"
}

run_commandcode_setup() {
    local home="$1"; shift
    # このテストはキー無し経路（models.json 直接検証）を意図する。外側の環境に
    # COMMANDCODE_API_KEY が残っているとキーあり経路に入り、fake pi が
    # --list-models commandcode に応答できず失敗するため、確実に除去する。
    env -u COMMANDCODE_API_KEY HOME="$home" PATH="${TEST_ROOT}/setuppi:${PATH}" \
        zsh "$SETUP_COMMANDCODE" "$@"
}

test_setup_opencode_go_completion_mentions_bwrap_and_subagent_d() {
    local home out
    make_setup_pi_fake
    home="${TEST_ROOT}/setup-ocgo-report"
    mkdir -p "$home"
    out="$(run_opencode_setup "$home")"
    assert_contains "$out" "bwrap" "opencode-go completion must explain the bwrap wrapper"
    # 部分一致の "subagent.d" ではなく、tier config の完全パスを要求する。
    for l in pigo pigod pigou; do
        assert_contains "$out" "~/.pi/agent/extensions/subagent.d/${l}/config.json" \
            "opencode-go completion must name the exact ${l} config path"
    done
}

test_setup_commandcode_goat_completion_mentions_bwrap_and_subagent_d() {
    local home out
    make_setup_pi_fake
    home="${TEST_ROOT}/setup-ccgoat-report"
    mkdir -p "$home"
    out="$(run_commandcode_setup "$home")"
    assert_contains "$out" "bwrap" "commandcode-goat completion must explain the bwrap wrapper"
    # 部分一致の "subagent.d" ではなく、tier config の完全パスを要求する。
    for l in piccg piccd; do
        assert_contains "$out" "~/.pi/agent/extensions/subagent.d/${l}/config.json" \
            "commandcode-goat completion must name the exact ${l} config path"
    done
}

INSTALL_SCRIPT="${REPO_ROOT}/.devcontainer/install_beforehand.bash"
DEVCONTAINER_README="${REPO_ROOT}/.devcontainer/README.md"

test_install_script_drops_pi_subagents() {
    grep -q 'pi install --approve npm:pi-subagents' "$INSTALL_SCRIPT" \
        && fail "install_beforehand.bash must not install npm:pi-subagents"
    grep -q 'pi remove npm:pi-subagents' "$INSTALL_SCRIPT" \
        || fail "install_beforehand.bash must remove npm:pi-subagents"
    # 一覧（settings）だけでなく、pi が管理する npm マニフェストも見る（#289）。
    grep -q 'package-lock.json' "$INSTALL_SCRIPT" \
        || fail "install_beforehand.bash must inspect the managed npm manifests"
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

# ---------------------------------------------------------------- pi 置換の fail-loud 化
# install_beforehand.bash 全体は sudo apt 等を含みテストで実行できないため、
# pi-subagents → pi-superagents の置換だけを関数 install_pi_extensions() として
# 取り出し、fake pi を PATH に載せた独立スクリプトで実行して検証する。
# fake pi は TEST_ROOT 配下の registry を一覧として返し、環境変数で各失敗を演出する。
FAKE_PI="${TEST_ROOT}/bin/pi"
FAKE_STATE="${TEST_ROOT}/pi-state/registry"
FAKE_LOG="${TEST_ROOT}/pi-state/log"

make_fake_pi() {
    mkdir -p "${TEST_ROOT}/bin" "${TEST_ROOT}/pi-state" "${TEST_ROOT}/fake-home"
    cat > "$FAKE_PI" <<'FAKE_PI_EOF'
#!/bin/bash
set -u
state="${PI_FAKE_STATE:?}"
log="${PI_FAKE_LOG:?}"
cmd="${1:-}"
shift || true
case "$cmd" in
    list)
        if [ "${FAKE_PI_FAIL_LIST:-0}" = 1 ]; then
            echo "fake pi: list failed" >&2
            exit 1
        fi
        if [ "${FAKE_PI_KEEP_OLD:-0}" = 1 ]; then
            printf 'npm:pi-subagents\nnpm:@teelicht/pi-superagents\n'
            exit 0
        fi
        if [ "${FAKE_PI_MISSING_NEW:-0}" = 1 ]; then
            [ -f "$state" ] && grep -v '^npm:@teelicht/pi-superagents$' "$state" || true
            exit 0
        fi
        [ -f "$state" ] && cat "$state" || true
        ;;
    remove)
        printf 'remove: %s\n' "$*" >> "$log"
        if [ "${FAKE_PI_FAIL_REMOVE:-0}" = 1 ]; then
            echo "fake pi: remove failed" >&2
            exit 1
        fi
        registered=0
        if [ -f "$state" ] && [ -n "${1:-}" ]; then
            if grep -qx "${1}" "$state"; then
                registered=1
            fi
            # 全行を除去して空になるケースでも grep -v は 1 を返すため、成功として扱う。
            grep -v "^${1}$" "$state" > "${state}.tmp" || true
            mv "${state}.tmp" "$state"
        fi
        # 実物の pi remove は、settings に未登録でも管理マニフェストの記載は掃除し、
        # 「No matching package found」で exit 1 を返す。この差が #289 の論点なので、
        # fake でも同じ振る舞いを再現する。
        if [ -n "${PI_FAKE_NPM_DIR:-}" ]; then
            for manifest in "${PI_FAKE_NPM_DIR}/package.json" "${PI_FAKE_NPM_DIR}/package-lock.json"; do
                [ -f "$manifest" ] || continue
                grep -v 'pi-subagents' "$manifest" > "${manifest}.tmp" || true
                mv "${manifest}.tmp" "$manifest"
            done
        fi
        [ "$registered" = 1 ] || exit 1
        ;;
    install)
        printf 'install: %s\n' "$*" >> "$log"
        if [ "${FAKE_PI_FAIL_INSTALL:-0}" = 1 ]; then
            echo "fake pi: install failed" >&2
            exit 1
        fi
        touch "$state"
        if ! grep -qx "$2" "$state"; then
            printf '%s\n' "$2" >> "$state"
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

# install_beforehand.bash の install_pi_extensions() 関数だけを取り出して実行する。
run_install_fragment() {
    local src="${TEST_ROOT}/fragment.bash"
    awk '/^install_pi_extensions\(\) \{/{p=1} p{print} p && /^\}/{exit}' "$INSTALL_SCRIPT" > "$src"
    printf 'install_pi_extensions\n' >> "$src"
    env HOME="${TEST_ROOT}/fake-home" PATH="${TEST_ROOT}/bin:${PATH}" \
        PI_FAKE_STATE="$FAKE_STATE" PI_FAKE_LOG="$FAKE_LOG" \
        PI_FAKE_NPM_DIR="${TEST_ROOT}/fake-home/.pi/agent/npm" \
        bash "$src"
}

test_install_removes_old_and_installs_new() {
    # 旧拡張が登録済み → 削除 → 新拡張導入 → 事後確認まで成功し exit 0 になる。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    printf 'npm:pi-subagents\n' >> "$FAKE_STATE"
    local status out
    set +e
    out="$(run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "0" "successful replacement must exit 0"
    grep -q '^remove: npm:pi-subagents$' "$FAKE_LOG" || fail "remove must be called"
    grep -q '^install: --approve npm:@teelicht/pi-superagents$' "$FAKE_LOG" \
        || fail "install of pi-superagents must be called"
    grep -q '^npm:@teelicht/pi-superagents$' "$FAKE_STATE" \
        || fail "pi-superagents must appear in the registry"
}

test_install_removal_failure_is_fail_loud() {
    # 旧拡張が登録済みなのに削除に失敗したら非 0 で、対象を stderr に示す。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    printf 'npm:pi-subagents\n' >> "$FAKE_STATE"
    local status out
    set +e
    out="$(FAKE_PI_FAIL_REMOVE=1 run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "failed remove must exit 1"
    assert_contains "$out" "npm:pi-subagents" "must name the extension whose removal failed"
}

test_install_new_failure_is_fail_loud() {
    # 新拡張の導入に失敗したら非 0 で、対象を stderr に示す。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    local status out
    set +e
    out="$(FAKE_PI_FAIL_INSTALL=1 run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "failed install must exit 1"
    assert_contains "$out" "npm:@teelicht/pi-superagents" "must name the failing extension"
}

test_install_skips_remove_when_old_absent() {
    # 旧拡張が未登録なら削除を呼ばず、事後確認まで成功して exit 0 になる。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    local status out
    set +e
    out="$(run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "0" "old-absent replacement must succeed"
    if grep -q '^remove: ' "$FAKE_LOG"; then
        fail "remove must not be called when the old extension is absent"
    fi
    grep -q '^install: --approve npm:@teelicht/pi-superagents$' "$FAKE_LOG" \
        || fail "install of pi-superagents must still be called"
}

test_install_removes_stale_manifest_residue() {
    # settings の一覧が綺麗でも、pi が管理する npm マニフェストに旧拡張が残っていれば
    # 削除を呼ぶ。残っていると `pi update --extensions`（zsh の update()）で
    # node_modules ごと復活し、subagent ツール名の衝突で pigo / pigod が起動できない（#289）。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    local npm_dir="${TEST_ROOT}/fake-home/.pi/agent/npm"
    mkdir -p "$npm_dir"
    printf '{\n  "dependencies": {\n    "pi-subagents": "^0.67.0"\n  }\n}\n' > "${npm_dir}/package.json"
    printf '{\n  "packages": {\n    "node_modules/pi-subagents": {}\n  }\n}\n' > "${npm_dir}/package-lock.json"
    local status out
    set +e
    out="$(run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "0" "cleaning a manifest-only residue must exit 0"
    grep -q '^remove: npm:pi-subagents$' "$FAKE_LOG" \
        || fail "remove must be called when the managed manifest still lists pi-subagents"
    if grep -q 'pi-subagents' "${npm_dir}/package.json" "${npm_dir}/package-lock.json"; then
        fail "the managed manifests must not keep pi-subagents after the replacement"
    fi
    rm -rf "$npm_dir"
}

test_install_removes_stale_lockfile_residue() {
    # package.json は綺麗で package-lock.json にだけ "node_modules/pi-subagents" が
    # 残っているときも削除を呼ぶ。json 側パターン '"pi-subagents"' は lock のキー
    # （直前が /）に一致しないため、lock 側パターンが無いとこの残骸は残る。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    local npm_dir="${TEST_ROOT}/fake-home/.pi/agent/npm"
    mkdir -p "$npm_dir"
    printf '{\n  "dependencies": {}\n}\n' > "${npm_dir}/package.json"
    printf '{\n  "packages": {\n    "node_modules/pi-subagents": {}\n  }\n}\n' > "${npm_dir}/package-lock.json"
    local status out
    set +e
    out="$(run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "0" "cleaning a lockfile-only residue must exit 0"
    grep -q '^remove: npm:pi-subagents$' "$FAKE_LOG" \
        || fail "remove must be called when package-lock.json still lists node_modules/pi-subagents"
    if grep -q 'pi-subagents' "${npm_dir}/package.json" "${npm_dir}/package-lock.json"; then
        fail "the managed manifests must not keep pi-subagents after the replacement"
    fi
    rm -rf "$npm_dir"
}

test_install_fails_when_manifest_residue_remains() {
    # 掃除後もマニフェストに残っていれば fail-loud。pi remove は未登録のとき exit 1 を
    # 返すため、成否は終了コードではなく掃除後の実体で判定する。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    local npm_dir="${TEST_ROOT}/fake-home/.pi/agent/npm"
    mkdir -p "$npm_dir"
    printf '{\n  "dependencies": {\n    "pi-subagents": "^0.67.0"\n  }\n}\n' > "${npm_dir}/package.json"
    local status out
    set +e
    out="$(FAKE_PI_FAIL_REMOVE=1 run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "a surviving manifest residue must exit 1"
    assert_contains "$out" "pi-subagents" "must name the package that must be removed"
    assert_contains "$out" "manifest" "must point at the managed npm manifest"
    rm -rf "$npm_dir"
}

test_install_fails_when_old_remains_after() {
    # 導入後の一覧に旧拡張が残っていたら非 0 で、残っている拡張を stderr に示す。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    printf 'npm:pi-subagents\n' >> "$FAKE_STATE"
    local status out
    set +e
    out="$(FAKE_PI_KEEP_OLD=1 run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "old extension remaining after install must exit 1"
    assert_contains "$out" "npm:pi-subagents" "must name which extension still remains"
}

test_install_fails_when_new_missing_after() {
    # 導入後の一覧に新拡張が存在しなかったら非 0 で、不足している拡張を stderr に示す。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    printf 'npm:pi-subagents\n' >> "$FAKE_STATE"
    local status out
    set +e
    out="$(FAKE_PI_MISSING_NEW=1 run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "new extension missing after install must exit 1"
    assert_contains "$out" "npm:@teelicht/pi-superagents" "must name the missing extension"
}

test_install_fails_when_list_fails() {
    # 一覧取得自体に失敗したら非 0 で、理由を stderr に示す。
    rm -f "$FAKE_STATE" "$FAKE_LOG"
    local status out
    set +e
    out="$(FAKE_PI_FAIL_LIST=1 run_install_fragment 2>&1)"
    status=$?
    set -e
    assert_eq "$status" "1" "failed pi list must exit 1"
    assert_contains "$out" "pi list" "must mention the failing list command"
}

test_readme_documents_the_mechanism() {
    local launcher
    grep -q 'pi-superagents' "$DEVCONTAINER_README" \
        || fail "README must document pi-superagents"
    grep -q 'bwrap' "$DEVCONTAINER_README" \
        || fail "README must explain the bwrap bind"
    grep -q 'setup_pi_superagents.zsh' "$DEVCONTAINER_README" \
        || fail "README must document how to update tiers"
    for launcher in pigo pigod pigou piccg piccd; do
        grep -q "$launcher" "$DEVCONTAINER_README" \
            || fail "README must list ${launcher}"
    done
}

test_helper_exists
test_dry_run_emits_bwrap_command
test_bind_target_ignores_pi_coding_agent_dir
test_missing_config_fails_closed
test_missing_bwrap_fails_closed
test_dry_run_one_prints_argv_without_exec
test_dry_run_zero_execs_bwrap
test_tier_tables
test_commandcode_models_are_defined_in_pi_models
test_opencode_go_tiers_use_opencode_go
test_no_deepinfra_and_no_secrets
test_configs_are_minimal_partial_configs
test_launcher_files_are_executable
test_launchers_wrap_pi_with_their_own_config
test_launchers_preserve_parent_model_selection
test_launchers_forward_user_arguments
test_commandcode_key_check_runs_before_launch
test_launcher_missing_config_fails_closed
test_pigou_missing_model_def_fails_with_guidance
test_pigou_missing_provider_def_fails_with_guidance
test_run_launcher_ignores_external_pi_coding_agent_dir
test_pigou_models_json_uses_home_fallback
test_setup_places_all_launcher_configs
test_setup_backs_up_modified_config
test_setup_preserves_prior_generation_on_name_collision
test_setup_is_idempotent_without_changes
test_setup_if_absent_preserves_user_edits
test_setup_output_mentions_each_launcher
test_setup_adds_superpowers_skills_path
test_setup_keeps_existing_settings_keys
test_setup_skills_entry_is_idempotent
test_setup_survives_broken_settings_json
test_setup_settings_backup_preserves_prior_generation_on_name_collision
test_setup_settings_write_failure_keeps_original
test_setup_opencode_go_completion_mentions_bwrap_and_subagent_d
test_setup_commandcode_goat_completion_mentions_bwrap_and_subagent_d
test_install_script_drops_pi_subagents
test_install_script_installs_pi_superagents
test_install_script_seeds_launcher_configs
make_fake_pi
test_install_removes_old_and_installs_new
test_install_removal_failure_is_fail_loud
test_install_new_failure_is_fail_loud
test_install_skips_remove_when_old_absent
test_install_removes_stale_manifest_residue
test_install_removes_stale_lockfile_residue
test_install_fails_when_manifest_residue_remains
test_install_fails_when_old_remains_after
test_install_fails_when_new_missing_after
test_install_fails_when_list_fails
test_readme_documents_the_mechanism
printf 'OK test-pi-superagents (task5)\n'
