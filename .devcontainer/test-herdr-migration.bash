#!/bin/bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ZSHRC_TEMPLATE="${REPO_ROOT}/.devcontainer/zshrc.txt"
INSTALLER="${REPO_ROOT}/.devcontainer/install_beforehand.bash"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf -- "${TEST_ROOT:?}"' EXIT
# herdrstart が選ぶワークスペースのルート。実在の /workspaces の中身に左右されないよう、
# 子ディレクトリが 1 つだけのルートを使う（複数あると fzf の選択待ちになる）。
LAUNCH_WORKSPACE_ROOT="${TEST_ROOT}/launch-workspaces"
LAUNCH_WORKSPACE_DIR="${LAUNCH_WORKSPACE_ROOT}/repo"
mkdir -p "$LAUNCH_WORKSPACE_DIR"

# 利用者が export した本物のキーを、子の環境を書き出すログに残さない。どのテストも親の環境を引き継ぐので、
# 除外リストに頼らず、最初にダミー値へ置き換える（#1613）。
export FIREWORKS_API_KEY=POLLUTED_FIREWORKS_API_KEY
fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }
extract_cc_launcher_unsets() {
    sed -n '/^typeset -a cc_launcher_unsets=(/,/^)/p' "$1" \
        | rg -o -- '-u [A-Z0-9_]+' \
        | sort -u \
        | sed 's/^-u //'
}
# zshrc テンプレートを隔離環境で実行する共通部。$@ で追加の VAR=value を渡せる。
run_zshrc_code() {
    local test_home="$1"
    local zsh_code="$2"
    shift 2
    env -u TMUX -u HERDR_ENV -u HERDR_SOCKET_PATH \
        HOME="$test_home" \
        PATH="$test_home/bin:/usr/bin:/bin" \
        HERDR_TEST_LOG="$test_home/herdr.log" \
        ZSHRC_TEMPLATE="$ZSHRC_TEMPLATE" \
        "$@" /usr/bin/zsh -f -c "$zsh_code" </dev/null >/dev/null
}
run_zshrc() {
    local test_home="$1"
    shift
    run_zshrc_code "$test_home" 'source "$ZSHRC_TEMPLATE"' "$@"
}
run_zshrc_tty() {
    local test_home="$1"
    # 呼び出し元の cwd に左右されないよう、HOME から起動する
    local zsh_command='cd "$HOME" && /usr/bin/zsh -f -c '\''source "$ZSHRC_TEMPLATE"'\'' 2>"$HERDR_TEST_STDERR"'
    shift
    env -u TMUX -u HERDR_ENV -u HERDR_SOCKET_PATH \
        HOME="$test_home" \
        PATH="$test_home/bin:/usr/bin:/bin" \
        HERDR_TEST_LOG="$test_home/herdr.log" \
        HERDR_TEST_STDERR="$test_home/stderr.log" \
        HERDR_WORKSPACE_ROOT="$LAUNCH_WORKSPACE_ROOT" \
        ZSHRC_TEMPLATE="$ZSHRC_TEMPLATE" \
        "$@" script -qec "$zsh_command" /dev/null
}
# herdr / starship のスタブと空ログを用意する。
# herdr のスタブは、起動された時点の session.json を herdr.log.session へ写す。
make_stub_home() {
    local dir="$1"
    mkdir -p "$dir/bin" "$dir/.local/bin"
    install -m 0644 "${REPO_ROOT}/.devcontainer/claude-launcher-env.sh" "$dir/.local/bin/claude-launcher-env.sh"
    printf '%s\n' '#!/bin/sh' 'exit 0' > "$dir/bin/starship"
    printf '%s\n' '#!/bin/sh' \
        'if [ "${1:-} ${2:-} ${3:-}" = "status server --json" ]; then' \
        '    printf "%s\n" "${HERDR_TEST_STATUS_JSON:-{\"running\":false\}}"' \
        '    exit 0' \
        'fi' \
        'printf "called\\n" >> "$HERDR_TEST_LOG"' \
        'cp "$HOME/.config/herdr/session.json" "$HERDR_TEST_LOG.session" 2>/dev/null || :' \
        > "$dir/bin/herdr"
    chmod +x "$dir/bin/starship" "$dir/bin/herdr"
    # set -e 下で `wc -l < 不在ファイル` が無言終了しないよう先に空で作る
    : > "$dir/herdr.log"
}

# zshrc.txt の claude-ollama / ccdol が呼ぶ claude-ollama-exec を、install_beforehand.bash と同じく
# テスト用 HOME の ~/.local/bin に置く。zshrc.txt は ~/.local/bin があれば PATH の先頭に足す。
install_ollama_exec() {
    local dir="$1"
    mkdir -p "$dir/.local/bin"
    install -m 0755 "${REPO_ROOT}/.devcontainer/claude-ollama-exec" "$dir/.local/bin/claude-ollama-exec"
}

# cod が呼ぶ codex の fake。Codex の共有デーモン接続を模擬する（#963）。
# --no-daemon が無いときは、事前に用意した古いデーモン側の環境（HERDR_TEST_DAEMON_ENV に書いた
# HERDR_PANE_ID / HERDR_ENV）を報告し、あるときは起動元から継承した値を報告する。
# 報告は HERDR_TEST_CODEX_DUMP へ追記する。CLI の意味を模擬するために関連オプションだけを読む。
install_fake_codex() {
    local dir="$1"
    cat > "$dir/bin/codex" <<'FAKE_CODEX'
#!/bin/sh
no_daemon=0
for arg in "$@"; do
    if [ "$arg" = "--" ]; then
        break
    fi
    if [ "$arg" = "--no-daemon" ]; then
        no_daemon=1
    fi
done
if [ "$no_daemon" -eq 1 ]; then
    pane="${HERDR_PANE_ID-}"
    herdr_env="${HERDR_ENV-}"
else
    pane="$(sed -n 's/^HERDR_PANE_ID=//p' "$HERDR_TEST_DAEMON_ENV")"
    herdr_env="$(sed -n 's/^HERDR_ENV=//p' "$HERDR_TEST_DAEMON_ENV")"
fi
printf 'HERDR_PANE_ID=%s\n' "$pane" >> "$HERDR_TEST_CODEX_DUMP"
printf 'HERDR_ENV=%s\n' "$herdr_env" >> "$HERDR_TEST_CODEX_DUMP"
exit 0
FAKE_CODEX
    chmod +x "$dir/bin/codex"
}

write_session_fixture() {
    local session_file="$1"
    local workspace_root="$2"
    local workspace_dir="$3"
    local worktree_dir="$4"
    mkdir -p "$(dirname "$session_file")" "$workspace_dir" "$worktree_dir"
    python3 - "$session_file" "$workspace_root" "$worktree_dir" <<'PY'
import json
import os
import sys

session_file, workspace_root, worktree_dir = sys.argv[1:]
data = {
    "version": 3,
    "unknown_top_level": {"keep": True},
    "workspaces": [{
        "id": "w1",
        "identity_cwd": "/home/vscode",
        "unknown_workspace_field": "keep",
        "tabs": [{
            "id": "w1:t1",
            "panes": {
                "0": {
                    "cwd": "/deleted/worktree",
                    "agent_session": {"provider": "codex", "id": "resume-me"},
                },
                "1": {"cwd": worktree_dir},
                "2": {"cwd": os.path.join(workspace_root, "deleted-repo")},
            },
        }],
    }],
}
with open(session_file, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
PY
}

write_multi_workspace_fixture() {
    local session_file="$1"
    local workspace_dir="$2"
    mkdir -p "$(dirname "$session_file")" "$workspace_dir"
    python3 - "$session_file" <<'PY'
import json
import sys

session_file = sys.argv[1]
data = {
    "version": 3,
    "workspaces": [
        {
            "id": "w1",
            "identity_cwd": "/home/vscode",
            "tabs": [{"id": "w1:t1", "panes": {"0": {"cwd": "/home/vscode"}}}],
        },
        {
            "id": "w2",
            "identity_cwd": "/home/vscode/other",
            "tabs": [{"id": "w2:t1", "panes": {"0": {"cwd": "/nonexistent/gone"}}}],
        },
    ],
}
with open(session_file, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
PY
}

run_session_repair() {
    local test_home="$1"
    local workspace_root="$2"
    local workspace_dir="$3"
    shift 3
    run_zshrc_code "$test_home" \
        'source "$ZSHRC_TEMPLATE"; herdr_repair_session_cwd "$HERDR_TEST_WORKSPACE"' \
        HERDR_WORKSPACE_ROOT="$workspace_root" \
        HERDR_TEST_WORKSPACE="$workspace_dir" \
        "$@"
}

# 端末の無い対話シェル（ツールが起動する zsh -i -c など）では herdr を起動しない。起動すると
# herdr が待ち続け、残ったシェルが session.json の cwd を汚す（devcontainer.json の userEnvProbe の注記）。
# TTY から起動したときに herdr のスタブが呼ばれることを対照にする。
test_launch_requires_tty() {
    local test_home="${TEST_ROOT}/home"
    make_stub_home "$test_home"

    run_zshrc_tty "$test_home"
    [ -s "$test_home/herdr.log" ] || fail 'herdrstart must launch herdr from a TTY'

    : > "$test_home/herdr.log"
    run_zshrc "$test_home"
    [ ! -s "$test_home/herdr.log" ] || fail 'non-TTY guard'
}

# herdrstart は session.json の cwd を修復してから herdr を起動する。herdr は起動時に
# 読んだ session.json で復元するため、起動後に修復しても効かない。
test_launch_repairs_session_before_herdr() {
    local test_home="${TEST_ROOT}/home-launch-repair"
    make_stub_home "$test_home"
    write_session_fixture "${test_home}/.config/herdr/session.json" \
        "$LAUNCH_WORKSPACE_ROOT" "$LAUNCH_WORKSPACE_DIR" "${LAUNCH_WORKSPACE_DIR}/.worktrees/feature"

    run_zshrc_tty "$test_home"
    [ "$(wc -l < "$test_home/herdr.log")" -eq 1 ] || fail 'herdr must be launched once'
    [ -f "$test_home/herdr.log.session" ] || fail 'herdr stub must see the session file'
    python3 - "$test_home/herdr.log.session" "$LAUNCH_WORKSPACE_DIR" <<'PY' \
        || fail 'session cwd must be repaired before herdr starts'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)
assert data["workspaces"][0]["identity_cwd"] == sys.argv[2]
PY
}

# セッション cwd 修復は guard 済みで、precmd 経路は存在しない（削除済み）。

test_session_cwd_repair() {
    local test_home="${TEST_ROOT}/home-repair"
    local workspace_root="${TEST_ROOT}/workspaces"
    local workspace_dir="${workspace_root}/maatlog"
    local worktree_dir="${workspace_dir}/.worktrees/feature"
    local session_file="${test_home}/.config/herdr/session.json"
    make_stub_home "$test_home"

    write_session_fixture "$session_file" "$workspace_root" "$workspace_dir" "$worktree_dir"
    run_session_repair "$test_home" "$workspace_root" "$workspace_dir" \
        HERDR_TEST_STATUS_JSON='{"running":false}'
    python3 - "$session_file" "$workspace_dir" "$worktree_dir" <<'PY'
import json
import sys

session_file, workspace_dir, worktree_dir = sys.argv[1:]
with open(session_file, encoding="utf-8") as handle:
    data = json.load(handle)
workspace = data["workspaces"][0]
panes = workspace["tabs"][0]["panes"]
assert workspace["identity_cwd"] == workspace_dir
assert panes["0"]["cwd"] == workspace_dir
assert panes["1"]["cwd"] == worktree_dir
assert panes["2"]["cwd"] == workspace_dir
assert panes["0"]["agent_session"] == {"provider": "codex", "id": "resume-me"}
assert workspace["unknown_workspace_field"] == "keep"
assert data["unknown_top_level"] == {"keep": True}
PY

    write_session_fixture "$session_file" "$workspace_root" "$workspace_dir" "$worktree_dir"
    cp "$session_file" "${session_file}.before"
    run_session_repair "$test_home" "$workspace_root" "$workspace_dir" \
        HERDR_TEST_STATUS_JSON='{"running":true}'
    cmp -s "$session_file" "${session_file}.before" \
        || fail 'running server must leave session unchanged'

    write_session_fixture "$session_file" "$workspace_root" "$workspace_dir" "$worktree_dir"
    python3 - "$session_file" <<'PY'
import json
import sys

session_file = sys.argv[1]
with open(session_file, encoding="utf-8") as handle:
    data = json.load(handle)
data["version"] = 4
with open(session_file, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
PY
    cp "$session_file" "${session_file}.before"
    run_session_repair "$test_home" "$workspace_root" "$workspace_dir" \
        HERDR_TEST_STATUS_JSON='{"running":false}'
    cmp -s "$session_file" "${session_file}.before" \
        || fail 'unknown session version must remain unchanged'

    # 修復先がワークスペースルート自身: fzf キャンセル相当。session を焼き付けない
    write_session_fixture "$session_file" "$workspace_root" "$workspace_dir" "$worktree_dir"
    cp "$session_file" "${session_file}.before"
    run_session_repair "$test_home" "$workspace_root" "$workspace_root" \
        HERDR_TEST_STATUS_JSON='{"running":false}'
    cmp -s "$session_file" "${session_file}.before" \
        || fail 'repair target equal to workspace root must leave session unchanged'
}

# 複数エントリの収束回避: 修復されるのは最大 1 エントリ。
test_session_cwd_repair_multi_workspace() {
    local test_home="${TEST_ROOT}/home-repair-multi"
    local workspace_root="${TEST_ROOT}/workspaces-multi"
    local workspace_dir="${workspace_root}/maatlog"
    local session_file="${test_home}/.config/herdr/session.json"
    make_stub_home "$test_home"

    # 修復先をまだ誰も持たない場合: 先頭の壊れたエントリだけを修復し、2 件目は触らない
    write_multi_workspace_fixture "$session_file" "$workspace_dir"
    run_session_repair "$test_home" "$workspace_root" "$workspace_dir" \
        HERDR_TEST_STATUS_JSON='{"running":false}'
    python3 - "$session_file" "$workspace_dir" <<'PY'
import json
import sys

session_file, workspace_dir = sys.argv[1:]
with open(session_file, encoding="utf-8") as handle:
    data = json.load(handle)
w1, w2 = data["workspaces"]
assert w1["identity_cwd"] == workspace_dir
assert w1["tabs"][0]["panes"]["0"]["cwd"] == workspace_dir
assert w2["identity_cwd"] == "/home/vscode/other"
assert w2["tabs"][0]["panes"]["0"]["cwd"] == "/nonexistent/gone"
PY

    # 修復先を既に identity_cwd に持つエントリがある場合: 壊れたエントリは無変更
    python3 - "$session_file" "$workspace_dir" <<'PY'
import json
import sys

session_file, workspace_dir = sys.argv[1:]
data = {
    "version": 3,
    "workspaces": [
        {"id": "w1", "identity_cwd": workspace_dir, "tabs": []},
        {
            "id": "w2",
            "identity_cwd": "/home/vscode/other",
            "tabs": [{"id": "w2:t1", "panes": {"0": {"cwd": "/nonexistent/gone"}}}],
        },
    ],
}
with open(session_file, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
PY
    cp "$session_file" "${session_file}.before"
    run_session_repair "$test_home" "$workspace_root" "$workspace_dir" \
        HERDR_TEST_STATUS_JSON='{"running":false}'
    cmp -s "$session_file" "${session_file}.before" \
        || fail 'workspace entry must remain unchanged when repair target is taken'

    # 健全な兄弟 identity + 壊れた pane: pane は兄弟 identity へ。起動中 workspace へ流れない
    local other_dir="${workspace_root}/other-project"
    mkdir -p "$other_dir"
    python3 - "$session_file" "$workspace_dir" "$other_dir" <<'PY'
import json
import sys

session_file, workspace_dir, other_dir = sys.argv[1:]
data = {
    "version": 3,
    "workspaces": [
        {
            "id": "w-other",
            "identity_cwd": other_dir,
            "tabs": [{
                "id": "w-other:t1",
                "panes": {
                    "0": {
                        "cwd": "/home/vscode",
                        "agent_session": {"provider": "codex", "id": "keep-me"},
                    },
                },
            }],
        },
        {
            "id": "w-current",
            "identity_cwd": workspace_dir,
            "tabs": [{"id": "w-current:t1", "panes": {"0": {"cwd": workspace_dir}}}],
        },
    ],
}
with open(session_file, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
PY
    run_session_repair "$test_home" "$workspace_root" "$workspace_dir" \
        HERDR_TEST_STATUS_JSON='{"running":false}'
    python3 - "$session_file" "$workspace_dir" "$other_dir" <<'PY'
import json
import sys

session_file, workspace_dir, other_dir = sys.argv[1:]
with open(session_file, encoding="utf-8") as handle:
    data = json.load(handle)
other, current = data["workspaces"]
assert other["identity_cwd"] == other_dir
assert other["tabs"][0]["panes"]["0"]["cwd"] == other_dir
assert other["tabs"][0]["panes"]["0"]["agent_session"] == {
    "provider": "codex",
    "id": "keep-me",
}
assert current["identity_cwd"] == workspace_dir
assert current["tabs"][0]["panes"]["0"]["cwd"] == workspace_dir
assert other["tabs"][0]["panes"]["0"]["cwd"] != workspace_dir
PY
}

# install_beforehand.bash から、指定したラベルの step 1 つ分（次の step の手前まで）を
# 取り出し、一時 HOME で実行する。
run_installer_step() {
    local home="$1" label="$2"
    shift 2
    local fragment="${home}/installer-step.bash"
    mkdir -p "$home"
    {
        printf '%s\n' 'step() { :; }' 'fail() { printf "%s\n" "$1" >&2; exit 1; }'
        awk -v start="step \"${label}\"" \
            '$0 == start { copy = 1; next } copy && /^step "/ { exit } copy' "$INSTALLER"
    } > "$fragment"
    [ "$(wc -l < "$fragment")" -gt 2 ] || fail "installer step not found: ${label}"
    (
        cd "$REPO_ROOT"
        env HOME="$home" XDG_CONFIG_HOME="${home}/.config" WORKSPACE_ROOT="$REPO_ROOT" \
            PATH="${home}/stub-bin:${home}/.local/bin:/usr/bin:/bin" \
            "$@" bash "$fragment"
    )
}

# イメージが提供する herdr を一時 HOME に置く。
place_image_herdr_stub() {
    local home="$1"
    mkdir -p "${home}/.local/bin"
    printf '%s\n' '#!/bin/sh' 'echo herdr-test' > "${home}/.local/bin/herdr"
    chmod +x "${home}/.local/bin/herdr"
}

test_installer_keeps_existing_herdr_config() {
    local home="${TEST_ROOT}/installer-herdr"
    local config="${home}/.config/herdr/config.toml"
    place_image_herdr_stub "$home"
    mkdir -p "$(dirname "$config")"
    printf '%s\n' '# user config' > "$config"
    run_installer_step "$home" 'Checking Herdr' >/dev/null \
        || fail 'Checking Herdr must succeed with an existing config'
    [ "$(cat "$config")" = '# user config' ] || fail 'installer must keep an existing herdr config'
}

# ccdd / ccddg / ccdol / ccdgo / ccda が、zshrc.txt の cc_launcher_unsets に載せた変数を子 claude へ渡さないことを確かめる。
# 一覧は期待値として写さず、zshrc.txt から取り出して入力に使う。各変数を親に POLLUTED_<名前> で置き、
# 子の環境に同じ値のまま届いた変数が無いことを見る（関数が自分で代入する変数は別の値になる）。
# ccdgo はさらに、子の ANTHROPIC_API_KEY・ANTHROPIC_AUTH_TOKEN が専用のキー（OPENCODE_GO_CLAUDE_API_KEY）の値に
# なることも確かめる。別のキーが選ばれると別のワークスペースのキーが黙って使われうる。
# ANTHROPIC_AUTH_TOKEN が空だと claude.ai の OAuth が接続先へ送られうる。
# ccda も子の ANTHROPIC_AUTH_TOKEN が MAAS_ANTHROPIC_TOKEN の値になることを確かめる。空なら同じく
# claude.ai の OAuth が接続先へ送られうる。ccdfw も FIREWORKS_API_KEY について同じことを確かめる。
# ccdol の子は claude-ollama-exec を経由するので、テスト用 HOME に実行可能ファイルを置く。
test_cc_launcher_env_unsets() {
    local test_home="${TEST_ROOT}/home-cc-launcher"
    make_stub_home "$test_home"
    install -m 0755 "${REPO_ROOT}/.devcontainer/claude-opencode-go-kimi-exec" "$test_home/.local/bin/"
    install_ollama_exec "$test_home"
    install -m 0755 "${REPO_ROOT}/.devcontainer/claude-opendesign-go-exec" "$test_home/.local/bin/claude-opendesign-go-exec"
    install -m 0755 "${REPO_ROOT}/.devcontainer/claude-fireworks-exec" "$test_home/.local/bin/"
    install -m 0644 "${REPO_ROOT}/.devcontainer/claude-launcher-env.sh" "$test_home/.local/bin/claude-launcher-env.sh"
    install -m 0644 "${REPO_ROOT}/.devcontainer/claude-opendesign-go-relay.py" "$test_home/.local/bin/claude-opendesign-go-relay.py"
    local dump_dir="${TEST_ROOT}/cc-launcher-env"
    mkdir -p "$dump_dir"

    printf '%s\n' \
        '#!/bin/sh' \
        'env | sort >> "$HERDR_TEST_CLAUDE_DUMP"' \
        'if [ -n "${HERDR_TEST_ARGS_DUMP:-}" ]; then printf "%s\\0" "$@" > "$HERDR_TEST_ARGS_DUMP"; fi' \
        > "$test_home/bin/claude"
    chmod +x "$test_home/bin/claude"

    local -a unset_vars
    mapfile -t unset_vars < <(extract_cc_launcher_unsets "${REPO_ROOT}/.devcontainer/claude-launcher-env.sh")
    [ "${#unset_vars[@]}" -gt 0 ] || fail 'no cc_launcher_unsets entries found in shared list'

    local -a env_args=()
    local v
    for v in "${unset_vars[@]}"; do
        env_args+=("${v}=POLLUTED_${v}")
    done
    # キーの変数を必ず別々の値で置き、テストを起動したシェルの本物のキーが残らないようにする。
    env_args+=(
        OPENCODE_GO_CLAUDE_API_KEY=POLLUTED_OPENCODE_GO_CLAUDE_API_KEY
        OPENCODE_API_KEY=POLLUTED_OPENCODE_API_KEY
        OPENCODE_GO_API_KEY=POLLUTED_OPENCODE_GO_API_KEY
        MAAS_ANTHROPIC_TOKEN=POLLUTED_MAAS_ANTHROPIC_TOKEN
        OPENDESIGN_GO_API_KEY=POLLUTED_OPENDESIGN_GO_API_KEY
    )
    # 親に BASH_ENV を置き、起動時に読まれるファイルが外した変数を export し直す状況にする。
    # claude-ollama-exec が bash -p で動かないと、外したはずの値が子に戻って検出される。
    local bash_env_file="${TEST_ROOT}/cc-launcher-bash-env.sh"
    : > "$bash_env_file"
    for v in "${unset_vars[@]}"; do
        printf 'export %s=POLLUTED_%s\n' "$v" "$v" >> "$bash_env_file"
    done
    env_args+=("BASH_ENV=${bash_env_file}")

    local fn log leaked code args_dump="${dump_dir}/args" offset
    local -a args_seen
    for fn in ccdd ccddg ccdol ccdgo ccdgok ccda ccdfw ccdodg claude-opendesign-go claude-opendesign-go-exec; do
        log="${dump_dir}/${fn}.log"
        : > "$log"
        code="source \"\$ZSHRC_TEMPLATE\" >/dev/null 2>&1; ${fn} \"\$HERDR_TEST_ARG\" \"\$HERDR_TEST_EXTRA\""
        run_zshrc_code "$test_home" "$code" \
            HERDR_TEST_CLAUDE_DUMP="$log" HERDR_TEST_ARGS_DUMP="$args_dump" \
            HERDR_TEST_ARG=$'日本語\n次の行' HERDR_TEST_EXTRA='argument with spaces' \
            META_API_KEY=OTHER_PROVIDER_KEY GOOGLE_CLOUD_API_KEY=OTHER_PROVIDER_KEY \
            OPENAI_API_KEY=OTHER_PROVIDER_KEY XAI_API_KEY=OTHER_PROVIDER_KEY \
            GEMINI_API_KEY=OTHER_PROVIDER_KEY VERTEX_AI_API_KEY=OTHER_PROVIDER_KEY \
            CURSOR_API_KEY=OTHER_PROVIDER_KEY \
            "${env_args[@]}"
        mapfile -d '' -t args_seen < "$args_dump"
        offset=$(( ${#args_seen[@]} - 2 ))
        [ "$offset" -ge 0 ] && [ "${args_seen[$offset]}" = $'日本語\n次の行' ] && \
            [ "${args_seen[$((offset + 1))]}" = 'argument with spaces' ] \
            || fail "${fn} must preserve user arguments"
        [ -s "$log" ] || fail "${fn} must start the child claude"
        leaked="$(awk '{ i = index($0, "="); if (i && substr($0, i + 1) == "POLLUTED_" substr($0, 1, i - 1)) print substr($0, 1, i - 1) }' "$log")"
        [ -z "$leaked" ] || fail "${fn} passed parent values to the child: ${leaked}"
        if [ "$fn" = ccdgo ]; then
            for v in ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN; do
                grep -qxF "${v}=POLLUTED_OPENCODE_GO_CLAUDE_API_KEY" "$log" \
                    || fail "ccdgo must pass OPENCODE_GO_CLAUDE_API_KEY to the child as ${v}"
            done
        fi
        if [ "$fn" = ccdgok ]; then
            grep -qxF 'ANTHROPIC_AUTH_TOKEN=POLLUTED_OPENCODE_GO_CLAUDE_API_KEY' "$log" \
                || fail "ccdgok must use the dedicated Go key as its bearer token"
            ! grep -q '^ANTHROPIC_API_KEY=' "$log" || fail "ccdgok must not send a second API key"
        fi
        if [[ "$fn" = ccdodg || "$fn" = claude-opendesign-go || "$fn" = claude-opendesign-go-exec ]]; then
            ! grep -qF 'POLLUTED_OPENDESIGN_GO_API_KEY' "$log" \
                || fail "${fn} leaked the OpenDesign Go key to the child"
            grep -qE '^ANTHROPIC_AUTH_TOKEN=.+' "$log" \
                || fail "${fn} must pass a nonempty token to the child"
            grep -q '^ANTHROPIC_BASE_URL=http://127\.0\.0\.1:' "$log" \
                || fail "${fn} must route the child through the local relay"
        fi
        if [ "$fn" = ccda ]; then
            grep -qxF "ANTHROPIC_AUTH_TOKEN=POLLUTED_MAAS_ANTHROPIC_TOKEN" "$log" \
                || fail "ccda must pass MAAS_ANTHROPIC_TOKEN to the child as ANTHROPIC_AUTH_TOKEN"
        fi
        if [ "$fn" = ccdfw ]; then
            grep -qxF 'ANTHROPIC_AUTH_TOKEN=POLLUTED_FIREWORKS_API_KEY' "$log" \
                || fail 'ccdfw must pass FIREWORKS_API_KEY to the child as ANTHROPIC_AUTH_TOKEN'
            ! grep -qF 'OTHER_PROVIDER_KEY' "$log" || fail 'ccdfw passed another provider key to the child'
        fi
    done
}

# ccdol は OLLAMA_API_KEY が無いとき、子 claude を起動せずに失敗することを確かめる。
# Claude Code は ANTHROPIC_AUTH_TOKEN が空か空白だけだと、保存済みの claude.ai の OAuth トークンを
# 接続先へ送る。このガードが外れると、claude.ai の認証情報が ollama.com に送られる。
# 入力は全角空白 1 文字にする。locale に依存する判定・空だけを止める判定・ASCII の空白だけを除く判定の
# どれも、この 1 件で止め損ねる誤りが分かる。ガードは claude-ollama-exec にある。
test_ollama_launcher_requires_key() {
    local test_home="${TEST_ROOT}/home-ollama-key"
    make_stub_home "$test_home"
    install_ollama_exec "$test_home"
    local log="${TEST_ROOT}/ollama-key-claude.log"
    : > "$log"
    printf '%s\n' '#!/bin/sh' 'echo started >> "$HERDR_TEST_CLAUDE_DUMP"' > "$test_home/bin/claude"
    chmod +x "$test_home/bin/claude"

    # runner の子と同じく locale を渡さず、実行可能ファイルを直接起動する。入力は全角空白 1 文字。
    # locale に依存する判定・空だけを止める判定・ASCII の空白だけを除く判定は、どれもこの key を通す。
    local rc=0
    env -i HOME="$test_home" PATH="$test_home/.local/bin:$test_home/bin:/usr/bin:/bin" \
        HERDR_TEST_CLAUDE_DUMP="$log" OLLAMA_API_KEY=$'\xe3\x80\x80' \
        "$test_home/.local/bin/claude-ollama-exec" probe 2>/dev/null || rc=$?
    [ "$rc" -ne 0 ] || fail 'claude-ollama-exec must fail when OLLAMA_API_KEY has no visible ASCII character'
    [ ! -s "$log" ] || fail 'claude-ollama-exec must not start claude when OLLAMA_API_KEY has no visible ASCII character'
}

# runner から直接起動する exec は Unicode 空白のキーを拒否する。空の Bearer で保存済み OAuth に
# 切り替わり、接続先へ認証情報が送られることを防ぐ。
test_exec_requires_key() {
    local executable="$1" key="$2"
    local test_home="${TEST_ROOT}/home-${executable}-key"
    make_stub_home "$test_home"
    install -m 0755 "${REPO_ROOT}/.devcontainer/${executable}" "$test_home/.local/bin/${executable}"
    local log="${TEST_ROOT}/${executable}-key-claude.log"
    : > "$log"
    printf '%s\n' '#!/bin/sh' 'echo started >> "$HERDR_TEST_CLAUDE_DUMP"' > "$test_home/bin/claude"
    chmod +x "$test_home/bin/claude"

    # runner の子と同じく locale を渡さず、実行可能ファイルを直接起動する。入力は全角空白 1 文字。
    # locale に依存する判定・空だけを止める判定・ASCII の空白だけを除く判定は、どれもこの key を通す。
    local rc=0
    env -i HOME="$test_home" PATH="$test_home/.local/bin:$test_home/bin:/usr/bin:/bin" \
        HERDR_TEST_CLAUDE_DUMP="$log" "${key}=$(printf '\xe3\x80\x80')" \
        "$test_home/.local/bin/${executable}" probe 2>/dev/null || rc=$?
    [ "$rc" -ne 0 ] || fail "${executable} must fail when the key has no visible ASCII character"
    [ ! -s "$log" ] || fail "${executable} must not start claude when the key has no visible ASCII character"
}

# ccdd / ccddg は DEEPINFRA_TOKEN が空白だけのとき、子 claude を起動せずに失敗することを確かめる。
# Claude Code は ANTHROPIC_AUTH_TOKEN が空か空白だけだと、保存済みの claude.ai の OAuth トークンを
# 接続先へ送る。このガードが外れると、claude.ai の認証情報が api.deepinfra.com に送られる。
# 入力は ASCII 空白 1 文字にする。空だけを止める書き方の誤りも、この値で分かる。
test_deepinfra_launcher_requires_key() {
    local test_home="${TEST_ROOT}/home-deepinfra-key"
    make_stub_home "$test_home"
    local fn log rc
    for fn in ccdd ccddg; do
        log="${TEST_ROOT}/deepinfra-key-${fn}.log"
        : > "$log"
        printf '%s\n' '#!/bin/sh' 'echo started >> "$HERDR_TEST_CLAUDE_DUMP"' > "$test_home/bin/claude"
        chmod +x "$test_home/bin/claude"
        rc=0
        run_zshrc_code "$test_home" \
            "source \"\$ZSHRC_TEMPLATE\" >/dev/null 2>&1; ${fn} probe" \
            HERDR_TEST_CLAUDE_DUMP="$log" \
            DEEPINFRA_TOKEN=' ' 2>/dev/null || rc=$?
        [ "$rc" -ne 0 ] || fail "${fn} must fail when DEEPINFRA_TOKEN is whitespace only"
        [ ! -s "$log" ] || fail "${fn} must not start claude when DEEPINFRA_TOKEN is whitespace only"
    done
}

# ccdgo と ccdgok は解決したキーが空白だけのとき、子 claude を起動せずに失敗することを確かめる。
# ガードが外れると、claude.ai の認証情報が opencode.ai に送られうる。
# 3 つの変数をすべて空白にするのは、テストを起動したシェルの本物のキーで結果が変わらないようにするため。
test_opencode_go_launcher_requires_key() {
    local test_home="${TEST_ROOT}/home-opencode-go-key"
    make_stub_home "$test_home"
    install -m 0755 "${REPO_ROOT}/.devcontainer/claude-opencode-go-kimi-exec" "$test_home/.local/bin/"
    local log="${TEST_ROOT}/opencode-go-key-claude.log"
    printf '%s\n' '#!/bin/sh' 'echo started >> "$HERDR_TEST_CLAUDE_DUMP"' > "$test_home/bin/claude"
    chmod +x "$test_home/bin/claude"

    local fn code rc
    for fn in ccdgo ccdgok; do
        code="source \"\$ZSHRC_TEMPLATE\" >/dev/null 2>&1; ${fn} probe"
        : > "$log"
        rc=0
        run_zshrc_code "$test_home" "$code" HERDR_TEST_CLAUDE_DUMP="$log" \
            OPENCODE_GO_CLAUDE_API_KEY=' ' OPENCODE_API_KEY=' ' OPENCODE_GO_API_KEY=' ' 2>/dev/null || rc=$?
        [ "$rc" -ne 0 ] || fail "$fn must fail when the OpenCode Go key is whitespace only"
        [ ! -s "$log" ] || fail "$fn started claude with a whitespace-only key"

        # コマンドが見つからずに失敗しただけのケースを除く。
        run_zshrc_code "$test_home" "$code" HERDR_TEST_CLAUDE_DUMP="$log" OPENCODE_GO_CLAUDE_API_KEY=synthetic
        [ -s "$log" ] || fail "$fn failed to start claude with a key"
    done
}

# ccda は MAAS_ANTHROPIC_TOKEN が空白だけのとき、子 claude を起動せずに失敗することを確かめる。
# Claude Code は ANTHROPIC_AUTH_TOKEN が空か空白だけだと、保存済みの claude.ai の OAuth トークンを
# 接続先へ送る。このガードが外れると、claude.ai の認証情報が maas.aliyuncs.com に送られる。
# 入力は ASCII 空白 1 文字にする。空だけを止める書き方の誤りも、この値で分かる。
test_alibaba_launcher_requires_key() {
    local test_home="${TEST_ROOT}/home-alibaba-key"
    make_stub_home "$test_home"
    local log="${TEST_ROOT}/alibaba-key-claude.log"
    : > "$log"
    printf '%s\n' '#!/bin/sh' 'echo started >> "$HERDR_TEST_CLAUDE_DUMP"' > "$test_home/bin/claude"
    chmod +x "$test_home/bin/claude"

    local rc=0
    run_zshrc_code "$test_home" \
        "source \"\$ZSHRC_TEMPLATE\" >/dev/null 2>&1; ccda probe" \
        HERDR_TEST_CLAUDE_DUMP="$log" \
        MAAS_ANTHROPIC_TOKEN=' ' 2>/dev/null || rc=$?
    [ "$rc" -ne 0 ] || fail 'ccda must fail when MAAS_ANTHROPIC_TOKEN is whitespace only'
    [ ! -s "$log" ] || fail 'ccda must not start claude when MAAS_ANTHROPIC_TOKEN is whitespace only'
}

# Herdr 内の cod は共有デーモンの古い環境ではなく起動元の環境を渡す（#963）。
test_cod_preserves_launch_env() {
    local test_home="${TEST_ROOT}/home-cod-env"
    make_stub_home "$test_home"
    install_fake_codex "$test_home"
    local daemon_env="${test_home}/daemon.env"
    printf '%s\n' 'HERDR_PANE_ID=pane-old' 'HERDR_ENV=1' > "$daemon_env"
    local log="${TEST_ROOT}/cod-env.log"
    : > "$log"
    local launch_pane='pane-current' launch_herdr_env='0'
    run_zshrc_code "$test_home" \
        'source "$ZSHRC_TEMPLATE" >/dev/null 2>&1; cod resume session-current' \
        HERDR_TEST_CODEX_DUMP="$log" \
        HERDR_TEST_DAEMON_ENV="$daemon_env" \
        CONTEXT7_API_KEY=cod-env-test \
        HERDR_ENV="$launch_herdr_env" \
        HERDR_SOCKET_PATH="${test_home}/herdr.sock" \
        HERDR_PANE_ID="$launch_pane"
    [ -s "$log" ] || fail 'cod must start the child codex'
    grep -qxF "HERDR_PANE_ID=${launch_pane}" "$log" \
        || fail 'cod must pass the launching pane to codex instead of the daemon pane'
    grep -qxF "HERDR_ENV=${launch_herdr_env}" "$log" \
        || fail 'cod must keep the launching HERDR_ENV instead of the daemon value'
}

# Muse の子に API キーが渡ると、ブラウザ認証より優先される。起動元のキーと引数は変えない。
test_muse_launchers_keep_meta_api_key_in_parent() {
    local test_home="${TEST_ROOT}/home-muse-launchers"
    make_stub_home "$test_home"
    printf '%s\n' \
        '#!/bin/sh' \
        'env | sort > "$HERDR_TEST_MUSE_DUMP"' \
        'printf "%s\0" "$@" > "$HERDR_TEST_ARGS_DUMP"' \
        > "$test_home/bin/muse"
    chmod +x "$test_home/bin/muse"

    local fn env_dump parent_dump args_dump
    local test_arg=$'日本語\n次の行'
    local -a args_seen
    for fn in musew musee; do
        env_dump="${test_home}/${fn}.env"
        parent_dump="${test_home}/${fn}.parent"
        args_dump="${test_home}/${fn}.args"
        run_zshrc_code "$test_home" \
            "source \"\$ZSHRC_TEMPLATE\" >/dev/null 2>&1; ${fn} \"\$HERDR_TEST_ARG\"; print -r -- \"\${META_API_KEY-unset}\" > \"\$HERDR_TEST_PARENT_DUMP\"" \
            META_API_KEY=POLLUTED_META_API_KEY HERDR_TEST_ARG="$test_arg" \
            HERDR_TEST_MUSE_DUMP="$env_dump" HERDR_TEST_PARENT_DUMP="$parent_dump" \
            HERDR_TEST_ARGS_DUMP="$args_dump"
        [ -s "$env_dump" ] || fail "${fn} must start the child muse"
        ! grep -q '^META_API_KEY=' "$env_dump" || fail "${fn} passed META_API_KEY to the child"
        grep -qxF 'POLLUTED_META_API_KEY' "$parent_dump" || fail "${fn} must keep META_API_KEY in the parent"
        mapfile -d '' -t args_seen < "$args_dump"
        [ "${#args_seen[@]}" -gt 0 ] && [ "${args_seen[-1]}" = "$test_arg" ] \
            || fail "${fn} must preserve the user argument"
    done
}

test_installer_keeps_existing_herdr_config
test_launch_requires_tty
test_launch_repairs_session_before_herdr
test_session_cwd_repair
test_session_cwd_repair_multi_workspace
test_cc_launcher_env_unsets
test_ollama_launcher_requires_key
test_exec_requires_key claude-alibaba-exec MAAS_ANTHROPIC_TOKEN
test_exec_requires_key claude-opendesign-go-exec OPENDESIGN_GO_API_KEY
test_exec_requires_key claude-fireworks-exec FIREWORKS_API_KEY
test_deepinfra_launcher_requires_key
test_opencode_go_launcher_requires_key
test_alibaba_launcher_requires_key
test_cod_preserves_launch_env
test_muse_launchers_keep_meta_api_key_in_parent
printf 'PASS: herdr Dev Container migration\n'
