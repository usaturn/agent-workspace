#!/bin/bash

set -u

# postCreate の出力は、途中でコンテナが止まると残らない。どのステップまで進んだかを
# 後から追えるよう、各ステップの開始を必ず1行で出し、失敗は ERROR 行を残して
# 打ち切る（2026-09-13 のリビルド中断インシデント）。継続してよい処理
# （workspace cleanup、ResoLoop の開発ツールの導入）だけを明示的に続行させるため、
# スクリプト全体には set -e を付けない。ResoLoop の導入に失敗した場合は最後に ERROR で終える。
readonly STEP_TOTAL=36
STEP_NUMBER=0
RESOLOOP_TOOLCHAIN_FAILED=0

# 各ステップの所要時間と合計を出す（#1507）。postCreate の出力は途中で止まると残らないため、
# 直前のステップの所要時間は次のステップの開始時に、最後のステップと合計は EXIT trap で都度出す。
# 所要時間は単調時計（BASH_MONOSECONDS）の差で測り、リビルド中の時計の補正を混ぜない。
INSTALL_STARTED_AT=${BASH_MONOSECONDS}
STEP_STARTED_AT=0
STEP_LABEL=""
DURATION_TEXT=""

format_duration() {
    printf -v DURATION_TEXT '%dm%02ds' "$(($1 / 60))" "$(($1 % 60))"
}

report_step_duration() {
    [ "${STEP_NUMBER}" -gt 0 ] || return 0
    format_duration "$((BASH_MONOSECONDS - STEP_STARTED_AT))"
    printf '[install_beforehand] [%2d/%2d] took %s: %s\n' "${STEP_NUMBER}" "${STEP_TOTAL}" "${DURATION_TEXT}" "${STEP_LABEL}"
}

step() {
    report_step_duration
    STEP_NUMBER=$((STEP_NUMBER + 1))
    STEP_LABEL="$*"
    STEP_STARTED_AT=${BASH_MONOSECONDS}
    printf '[install_beforehand] [%2d/%2d] %s (started %(%H:%M:%S)T)\n' "${STEP_NUMBER}" "${STEP_TOTAL}" "${STEP_LABEL}" -1
}

# exit を呼ばずに戻るので、スクリプトは元の終了コードで終わる。サブシェル（( ... )・$( ... )）は
# この trap を引き継がないため、サブシェル関数の中の fail や trap ... EXIT は計測に影響しない。
report_timing_at_exit() {
    local status=$?
    [ "${STEP_NUMBER}" -gt 0 ] || return 0
    report_step_duration
    format_duration "$((BASH_MONOSECONDS - INSTALL_STARTED_AT))"
    printf '[install_beforehand] Total: %s for %d steps (exit status %d)\n' "${DURATION_TEXT}" "${STEP_NUMBER}" "${status}"
}
trap report_timing_at_exit EXIT

fail() {
    printf '[install_beforehand] ERROR: %s\n' "$@" >&2
    exit 1
}

warn() {
    printf '[install_beforehand] WARN: %s\n' "$@" >&2
}

# --after-create は devcontainer.json の postCreateCommand だけが付ける（#1087）。
# ResoLoop の開発ツールはこの引数があるときだけ導入する。
# 手で再実行するときは付けない。それ以外の引数は usage を出して何もせず終了する。
AFTER_CREATE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --after-create)
            AFTER_CREATE=1
            ;;
        *)
            echo "usage: install_beforehand.bash [--after-create]" >&2
            exit 2
            ;;
    esac
    shift
done
readonly AFTER_CREATE

# 段階 2（#628）より前の public/ submodule の checkout を、失うものが無い場合だけ消す。
# 消さない場合は理由を WARN で出して残す（後続の prepare は止めない）。手で消す手順は .devcontainer/README.md。
remove_legacy_public_checkout() {
    local legacy="${WORKSPACE_ROOT}/public"
    local gitlink top worktrees changes stashes unpushed ignored entry unrecoverable="" git_dir modules
    if [ ! -e "$legacy" ] && [ ! -L "$legacy" ]; then
        return 0
    fi
    if ! gitlink="$(git -C "$WORKSPACE_ROOT" ls-files --stage -- public)"; then
        warn "Kept the legacy public: cannot read the workspace index."
        return 0
    fi
    # gitlink がある間は submodule のまま（段階 2 より前の checkout）なので触らない
    [ -z "$gitlink" ] || return 0
    if [ -L "$legacy" ] || [ ! -d "$legacy" ]; then
        warn "Kept the legacy public: it is not a directory."
        return 0
    fi
    if [ -z "$(find "$legacy" -mindepth 1 -maxdepth 1 -print -quit)" ]; then
        rmdir -- "${legacy:?}" || warn "Could not remove the empty legacy public directory."
        return 0
    fi
    if [ ! -e "${legacy}/.git" ] || ! top="$(git -C "$legacy" rev-parse --show-toplevel)" || [ "$top" != "$legacy" ]; then
        warn "Kept the legacy public: it is not a Git checkout of its own."
        return 0
    fi
    if ! worktrees="$(git -C "$legacy" worktree list --porcelain)" ||
        ! changes="$(git -C "$legacy" status --porcelain --untracked-files=all)" ||
        ! stashes="$(git -C "$legacy" stash list)" ||
        ! unpushed="$(git -C "$legacy" rev-list -n 1 HEAD --branches --tags --not --remotes)" ||
        ! ignored="$(git -C "$legacy" status --porcelain --ignored=matching --untracked-files=normal)"; then
        warn "Kept the legacy public: cannot inspect it with git."
        return 0
    fi
    if [ "$(printf '%s\n' "$worktrees" | grep -c '^worktree ')" -ne 1 ]; then
        warn "Kept the legacy public: worktrees created from it remain (git -C public worktree list)."
        return 0
    fi
    if [ -n "$changes" ] || [ -n "$stashes" ]; then
        warn "Kept the legacy public: it has uncommitted changes or stash entries."
        return 0
    fi
    if [ -n "$unpushed" ]; then
        warn "Kept the legacy public: it has commits that are not on any remote-tracking branch."
        return 0
    fi
    # ignore の規則に一致したパス（`!! `）が作り直せるもの（venv・キャッシュ）だけなら消してよい。
    # reviews/ などは残す。引用符で囲まれたパス（空白・非 ASCII）は一致しないので残す側に倒れる
    while IFS= read -r entry; do
        case "$entry" in
        '!! '*) entry="${entry#'!! '}" ;;
        *) continue ;;
        esac
        case "/${entry%/}/" in
        */.venv/* | */__pycache__/* | */.ruff_cache/* | */.pytest_cache/* | */node_modules/*) ;;
        *) unrecoverable="${unrecoverable:+${unrecoverable}, }${entry}" ;;
        esac
    done <<<"$ignored"
    if [ -n "$unrecoverable" ]; then
        warn "Kept the legacy public: ignored files that cannot be recreated remain (${unrecoverable}). Check them, then remove public by hand (.devcontainer/README.md)."
        return 0
    fi
    if ! git_dir="$(git -C "$legacy" rev-parse --absolute-git-dir)" ||
        ! modules="$(git -C "$WORKSPACE_ROOT" rev-parse --absolute-git-dir)/modules"; then
        warn "Kept the legacy public: cannot locate its Git directory."
        return 0
    fi
    case "$git_dir" in
    "${modules}"/*) ;;
    "${legacy}/.git") git_dir="" ;;
    *)
        warn "Kept the legacy public: its Git directory is outside the workspace (${git_dir})."
        return 0
        ;;
    esac
    if ! rm -rf -- "${legacy:?}"; then
        warn "Failed to remove the legacy public checkout."
        return 0
    fi
    if [ -n "$git_dir" ] && ! rm -rf -- "${git_dir:?}"; then
        warn "Failed to remove the Git directory of the legacy public: ${git_dir}"
    fi
    git -C "$WORKSPACE_ROOT" config --remove-section submodule.public 2>/dev/null || true
    echo "Removed the legacy public checkout (nothing to lose: no worktree, change, stash, unpushed commit or unrecoverable ignored file)."
}

# 一覧（projects.toml）のプロジェクトを projects/<name> に clone し、clone の root で setup を実行する。
prepare_projects() {
    remove_legacy_public_checkout
    uv run --project "${WORKSPACE_ROOT}/tools/devenv" --locked python -m tools.workspace prepare
}

# bind mount の target はホスト側に無いと Docker が root 所有で中間ディレクトリごと
# 作成する。書き込めない対象は、そのディレクトリだけを現在ユーザーへ chown して
# 復旧する。再帰しない（配下に bind mount があると、ホスト側データの所有権まで
# 変わるため）。
ensure_user_writable_dir() {
    local dir="$1"
    if ! mkdir -p "$dir" 2>/dev/null; then
        sudo mkdir -p "$dir" || return 1
    fi
    if [ ! -w "$dir" ]; then
        sudo chown "$(id -u):$(id -g)" "$dir" || return 1
    fi
    [ -w "$dir" ]
}

install_pinned_gitleaks() {
    bash "${WORKSPACE_ROOT}/.devcontainer/install-gitleaks.bash" || return 1
}

# スクリプトはどの cwd から呼ばれても親 workspace root を正とする。
# `.devcontainer/...` への相対参照と、旧 public/ の撤去・プロジェクトの準備を同一 root で行う。
WORKSPACE_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)" || fail "Cannot resolve workspace root."
readonly WORKSPACE_ROOT
cd -- "$WORKSPACE_ROOT" || fail "Cannot enter workspace root."

# #1139 で廃止した個人設定の 2 ファイル（config.toml・keys.env）だけを消す。
# 壊れた symlink を含むリンク自身だけを対象にし、ディレクトリ本体・参照先・ほかのファイルは触らない。
remove_retired_agent_runner_files() {
    local default_dir="${HOME%/}/.config"
    local -a config_dirs=("$default_dir")
    local xdg_config_home="${XDG_CONFIG_HOME:-}"
    case "$xdg_config_home" in
    /*)
        while [ "$xdg_config_home" != "/" ] && [ "${xdg_config_home%/}" != "$xdg_config_home" ]; do
            xdg_config_home="${xdg_config_home%/}"
        done
        if [ "$xdg_config_home" != "$default_dir" ]; then
            config_dirs+=("$xdg_config_home")
        fi
        ;;
    esac

    local config_dir dir name target
    for config_dir in "${config_dirs[@]}"; do
        dir="${config_dir%/}/agent-runner"
        if [ -L "$dir" ]; then
            printf 'Refusing to inspect symlinked agent-runner directory: %s\n' "$dir" >&2
            return 1
        fi
        if [ ! -d "$dir" ]; then
            continue
        fi
        for name in config.toml keys.env; do
            target="${dir}/${name}"
            if [ -L "$target" ] || [ -f "$target" ]; then
                if ! rm -f -- "${target:?}"; then
                    printf 'Failed to remove retired agent-runner file: %s\n' "$target" >&2
                    return 1
                fi
                printf 'Removed retired agent-runner file: %s\n' "$target"
            elif [ -e "$target" ]; then
                printf 'Refusing to remove non-file retired agent-runner path: %s\n' "$target" >&2
                return 1
            fi
        done
    done
}
step "Ensuring user-writable directories under ~"
# bind mount target の中間ディレクトリ（~/.local/share 等）と target 自体は、
# Docker が root 所有で作る・ホスト側に root 所有のまま残ることがある。
# 以降の全ステップが $HOME 配下へ書き込むため、最初に親から順に書き込み可能を
# 保証する（#296）。~/.claude.json はファイル mount のため対象外。
for dir in \
    "${HOME}/.local" \
    "${HOME}/.local/share" \
    "${HOME}/.local/share/devin" \
    "${HOME}/.local/share/cursor-agent" \
    "${HOME}/.local/bin" \
    "${HOME}/.config" \
    "${HOME}/.config/devin" \
    "${HOME}/.config/gh" \
    "${HOME}/.config/gcloud" \
    "${HOME}/.config/muse" \
    "${HOME}/.claude" \
    "${HOME}/.claude/skills" \
    "${HOME}/.codex" \
    "${HOME}/.gemini" \
    "${HOME}/.pi" \
    "${HOME}/.cursor" \
    "${HOME}/.agents" \
    "${HOME}/.agents/skills"; do
    if ! ensure_user_writable_dir "$dir"; then
        fail "Failed to prepare writable directory: ${dir}"
    fi
done

if ! remove_retired_agent_runner_files; then
    fail "Failed to remove the retired agent-runner files."
fi

step "Configuring apt, rewriting the apt sources to HTTPS and updating the package index"
# 通信の Timeout と取得失敗の扱いを、以降のすべての apt より前に置く（#1508）。
# 専用ファイルを置き換えるので、再実行しても設定は重複しない。
if ! sudo install -m 0644 .devcontainer/apt-network.conf /etc/apt/apt.conf.d/80agent-workspace-network; then
    fail "Failed to install /etc/apt/apt.conf.d/80agent-workspace-network."
fi
if ! sudo perl -pi -e 's@http://archive\.ubuntu\.com@https://archive.ubuntu.com@g; s@http://security\.ubuntu\.com@https://security.ubuntu.com@g' /etc/apt/sources.list.d/ubuntu.sources; then
    fail "Failed to rewrite /etc/apt/sources.list.d/ubuntu.sources."
fi
# 以降の基本パッケージと Google Cloud CLI の前提パッケージは、この一覧を使う（#1508）。
if ! sudo apt update; then
    fail "apt update failed."
fi

step "Installing the base packages"
# イメージ同梱の ca-certificates は古いまま残るため、侵害された中間 CA を信頼し続けないよう candidate へ上げる（#815）。
if ! sudo apt install -y ca-certificates vim tig ripgrep fzf bubblewrap libglib2.0-0t64; then
    fail "apt install of the base packages failed."
fi

step "Installing the Google Cloud CLI"
# 一覧は HTTPS への書き換え後に更新済みで、それ以降 source は変わらないので、前提パッケージ前の更新を省く（#1508）。
if ! sudo bash .devcontainer/install-google-cloud-cli.bash --apt-index-fresh; then
    fail "Google Cloud CLI installation failed."
fi

step "Generating the Japanese locale"
if ! sudo perl -pi -e 's/# ja_JP\.UTF-8/ja_JP.UTF-8/' /etc/locale.gen; then
    fail "Failed to enable ja_JP.UTF-8 in /etc/locale.gen."
fi
if ! sudo locale-gen; then
    fail "locale-gen failed."
fi

step "Installing Claude Code"
if ! (
    set -o pipefail
    curl -fsSL https://claude.ai/install.sh | bash
); then
    fail "Claude Code installation failed."
fi
# 各 CLI インストーラは rc ファイルへ PATH を追記するだけで、実行中のシェルへは export しない。
# postCreateCommand の /bin/bash は非対話・非ログインで rc を読まないため、
# 以降の claude / uv 呼び出しのためにここで一度だけ PATH を通す。
export PATH="${HOME}/.local/bin:${PATH}"
if ! command -v claude >/dev/null 2>&1; then
    fail "Claude Code installation completed without placing claude on PATH."
fi

step "Installing the Claude Code plugins"
if ! claude plugin marketplace add dashed/claude-marketplace; then
    fail "Failed to add the dashed/claude-marketplace marketplace."
fi
for plugin in \
    example-skills@anthropic-agent-skills \
    web-quality-skills@addy-web-quality-skills \
    ripgrep@alberto-marketplace; do
    if ! claude plugin install "$plugin"; then
        fail "Installing plugin ${plugin} failed."
    fi
done

step "Installing the Codex CLI"
if ! npm install -g @openai/codex@latest; then
    fail "Codex CLI installation failed."
fi
# XRift CLI（ワールド・アバターのアップロード用）は固定版で導入する（#1203）。
# 取得や版照合の失敗はコンテナ作成を止めない: warn で吸収して後続の prepare を続ける。
# 進捗番号は増やさず、この npm 導入区画に 1 ブロックだけ置く。再実行は単体スクリプト。
if ! bash .devcontainer/install-xrift.bash; then
    warn "XRift CLI installation failed; continuing. Retry with: bash .devcontainer/install-xrift.bash"
fi

step "Installing the Cursor CLI"
# ~/.local/share/cursor-agent は devcontainer.json で bind mount している。ホスト側に
# 存在しない場合は Docker が root 所有で作成するため、所有権を直す（~/.pi と同じ対応）。
# 認証情報と設定が入る ~/.cursor は既に bind mount 済み。
if ! ensure_user_writable_dir "${HOME}/.local/share/cursor-agent"; then
    fail "Failed to prepare writable directory: ${HOME}/.local/share/cursor-agent."
fi
if ! (
    set -o pipefail
    curl -fsSL https://cursor.com/install | bash
); then
    fail "Cursor CLI installation failed."
fi

step "Installing the Devin CLI"
# ~/.local/share/devin（認証情報と CLI 本体）と ~/.config/devin（設定）は
# devcontainer.json で bind mount し、リビルドでログインを失わないようにする。
# ホスト側に存在しない場合は Docker が root 所有で作成するため、install.sh と
# 以降の devin 呼び出しが書き込めるよう所有権を直す（~/.pi と同じ対応）。
install_devin_cli() {
    local devin_dir
    for devin_dir in "${HOME}/.local/share/devin" "${HOME}/.config/devin"; do
        ensure_user_writable_dir "${devin_dir}" || return 1
    done
    local installer
    installer="$(mktemp)" || return 1
    if ! curl -fsSL https://cli.devin.ai/install.sh -o "${installer}"; then
        rm -f "${installer}"
        return 1
    fi
    # install.sh の末尾は devin setup（対話ウィザード）を起動する。postCreate の実行には
    # TTY がなく、未ログインだとログイン選択プロンプトで停止するため stdin を閉じる。
    # 未ログイン時の setup は「Login canceled」で即失敗するが、バイナリの配置は setup
    # より前に完了しているため、終了コードではなく devin コマンドの存在で成否を判定する。
    bash "${installer}" </dev/null || true
    rm -f "${installer}"
    command -v devin >/dev/null 2>&1 || return 1
    # plugins install はログイン必須。bind mount でログインを永続化しても初回作成時は
    # 未ログインのことがあり、postCreate 中にログインする手段はないため、その場合は
    # 警告してスキップする。-y は install 前の確認プロンプトを自動承認する。
    # auth status は未ログインでも exit 0 で "Not logged in." を返すため終了コードでは
    # 判定できず、先頭が "Logged in" かで分岐する。実行失敗や想定外の出力は未ログインと
    # 区別して警告する。将来 CLI 側にプロンプトが追加されても postCreate が停止しない
    # よう、devin の各呼び出しは stdin を閉じる。
    local auth_status
    auth_status="$(devin auth status </dev/null 2>/dev/null || true)"
    case "${auth_status}" in
    [Ll]ogged\ in*)
        devin plugins install -y obra/superpowers </dev/null || return 1
        ;;
    Not\ logged\ in*)
        warn "devin is not logged in; skipping 'devin plugins install obra/superpowers'."
        warn "Run 'devin auth login' once, then re-run the plugin install."
        ;;
    *)
        warn "devin auth status returned an unexpected state; skipping 'devin plugins install obra/superpowers' (output: ${auth_status:-<empty>})."
        ;;
    esac
}
if ! install_devin_cli; then
    fail "Devin CLI installation failed."
fi

step "Installing the Antigravity CLI (agy)"
install_agy_cli() (
    # bootstrap は内部で agy install も呼ぶ。認証情報を含み得る診断は、version の
    # 確認まで両出力を抑え、失敗した段階だけを知らせる。
    local installer_dir
    installer_dir="$(mktemp -d)" || fail "Failed to create the agy installer directory."
    trap 'rm -rf -- "${installer_dir:?}"' EXIT
    if ! curl -fsSL https://antigravity.google/cli/install.sh -o "${installer_dir}/install.sh" >/dev/null 2>&1; then
        fail "Failed to download the agy installer."
    fi
    if ! bash "${installer_dir}/install.sh" --dir "${HOME}/.local/bin" </dev/null >/dev/null 2>&1; then
        fail "agy bootstrap installation failed."
    fi
    # PATH 上の別の agy だけで成功にしない。
    if [ ! -x "${HOME}/.local/bin/agy" ]; then
        fail "agy installation did not place an executable in the requested directory."
    fi
    if ! "${HOME}/.local/bin/agy" --version </dev/null >/dev/null 2>&1; then
        fail "agy version verification failed."
    fi
)
if ! install_agy_cli; then
    fail "Antigravity CLI installation failed."
fi

step "Installing Muse Code"
install_muse_code() (
    # 認証情報を含み得る診断は表示・記録せず、失敗した段階だけを知らせる。
    local installer_dir
    installer_dir="$(mktemp -d)" || fail "Failed to create the Muse Code installer directory."
    trap 'rm -rf -- "${installer_dir:?}"' EXIT
    if ! curl -fsSL https://dev.meta.ai/install.sh -o "${installer_dir}/install.sh" >/dev/null 2>&1; then
        fail "Failed to download the Muse Code installer."
    fi
    # MUSE_LOGIN=0 はデバイスログインを抑え、MUSE_NO_MODIFY_PATH=1 はシェル設定の変更を防ぐ。
    # ~/.local/bin は既存の PATH 設定にあり、認証と設定は ~/.config/muse の bind mount で保持する。
    if ! MUSE_LOGIN=0 MUSE_NO_MODIFY_PATH=1 bash "${installer_dir}/install.sh" </dev/null >/dev/null 2>&1; then
        fail "Muse Code installer failed."
    fi
    if [ ! -x "${HOME}/.local/bin/muse" ]; then
        fail "Muse Code installation did not place an executable in ~/.local/bin."
    fi
    if ! "${HOME}/.local/bin/muse" --version </dev/null >/dev/null 2>&1; then
        fail "Muse Code version verification failed."
    fi
)
if ! install_muse_code; then
    fail "Muse Code installation failed."
fi
printf '%s\n' \
    "Sign in with your browser on first use: run 'muse' interactively or run 'muse login'." \
    "Run 'env -u META_API_KEY muse usage' to check your subscription usage."

step "Installing pi"
# ~/.pi は devcontainer.json で bind mount している。ホスト側に存在しない場合は
# Docker が root 所有で作成するため、以降の pi install が書き込めるよう所有権を直す。
if ! ensure_user_writable_dir "${HOME}/.pi"; then
    fail "Failed to prepare writable directory: ${HOME}/.pi."
fi
if ! npm install -g --ignore-scripts @earendil-works/pi-coding-agent; then
    fail "pi installation failed."
fi

step "Replacing npm:pi-subagents with @teelicht/pi-superagents"
# --approve は project trust の確認を自動承認する（.agents/skills があると対話プロンプトで止まる）
# npm:pi-subagents は @teelicht/pi-superagents の subagent tool と競合する。
# ~/.pi は bind mount なので、既存環境の settings.json に残った登録も消す。
# この置換は必須なので、失敗を成功扱いしない（fail-loud）。
install_pi_extensions() {
    local legacy_manifests
    local legacy_listed

    # 1) 導入前の一覧を取得する。取得できないと置換の前提が崩れるので打ち切る。
    if ! before="$(pi list 2>&1)"; then
        echo "Failed to list pi extensions (pi list); aborting pi-superagents replacement." >&2
        exit 1
    fi
    # 2) 旧 npm:pi-subagents の残骸を探す。settings の一覧（pi list）だけでなく、
    #    pi が管理する npm マニフェストも見る。一覧が綺麗でもマニフェストに残って
    #    いると、`pi update --extensions`（zsh の update() が実行する）で node_modules
    #    ごと再構築されて復活し、subagent ツール名が @teelicht/pi-superagents と
    #    衝突して pigo / pigod が起動できなくなる（#289）。
    legacy_listed=0
    case "$before" in
    *"npm:pi-subagents"*) legacy_listed=1 ;;
    esac
    legacy_manifests="$(grep -l -e '"pi-subagents"' -e '"node_modules/pi-subagents"' \
        "${HOME}/.pi/agent/npm/package.json" \
        "${HOME}/.pi/agent/npm/package-lock.json" 2>/dev/null || true)"
    # 3) 登録済み、またはマニフェストに残っていれば削除する。pi remove は未登録の
    #    とき「No matching package found」で exit 1 を返すが、マニフェストの掃除自体は
    #    行う。そのため成否は終了コードではなく、掃除後の実体で判定する。
    if [ "${legacy_listed}" -eq 1 ] || [ -n "${legacy_manifests}" ]; then
        pi remove npm:pi-subagents 2>&1 || true
        # 存在しないパスが混ざると grep は一致していても exit 2 になるため、
        # 終了コードではなく一致したファイルの有無で判定する。
        legacy_manifests="$(grep -l -e '"pi-subagents"' -e '"node_modules/pi-subagents"' \
            "${HOME}/.pi/agent/npm/package.json" \
            "${HOME}/.pi/agent/npm/package-lock.json" 2>/dev/null || true)"
        if [ -n "${legacy_manifests}" ]; then
            echo "Failed to remove npm:pi-subagents from the pi managed npm manifest under ${HOME}/.pi/agent/npm." >&2
            exit 1
        fi
    fi
    # 4) 新拡張を導入する。導入失敗は対象を明示して打ち切る。
    if ! pi install --approve npm:@teelicht/pi-superagents 2>&1; then
        echo "Failed to install npm:@teelicht/pi-superagents." >&2
        exit 1
    fi
    # 5) 導入後に一覧を再取得し、事後条件（旧拡張が残らず新拡張が存在する）を確認する。
    if ! after="$(pi list 2>&1)"; then
        echo "Failed to re-list pi extensions after install." >&2
        exit 1
    fi
    case "$after" in
    *"npm:pi-subagents"*)
        echo "npm:pi-subagents is still registered after replacement." >&2
        exit 1
        ;;
    esac
    case "$after" in
    *"npm:@teelicht/pi-superagents"*)
        ;;
    *)
        echo "npm:@teelicht/pi-superagents is missing after replacement." >&2
        exit 1
        ;;
    esac
}
install_pi_extensions

step "Removing npm:pi-mcp-adapter (superseded by built-in MCP)"
# pi 1.0 の組み込み MCP 拡張（builtin:mcp）に一本化するため pi-mcp-adapter を外す。
# ~/.pi は bind mount なので、既存環境の settings.json には登録が残っている。
# adapter のインストーラは同じ settings.json に -builtin:mcp を書き込んで組み込み側を
# 無効化するため、パッケージ削除と併せてそのエントリも取り除く。
remove_pi_mcp_adapter() {
    local listed
    local after
    local agent_dir
    local adapter_manifests
    local adapter_listed=0

    # settings と npm マニフェストは同じ agent directory を参照する。
    if ! agent_dir="$(python3 - <<'PYEOF'
import os
from pathlib import Path

print(Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent").expanduser())
PYEOF
    )"; then
        echo "Failed to resolve the pi agent directory; aborting pi-mcp-adapter removal." >&2
        exit 1
    fi
    if ! listed="$(pi list 2>&1)"; then
        echo "Failed to list pi extensions (pi list); aborting pi-mcp-adapter removal." >&2
        exit 1
    fi
    # 一覧だけでなく pi 管理の npm マニフェストも見る。マニフェストに残っていると
    # pi update --extensions で node_modules ごと再構築されて復活する。
    adapter_manifests="$(grep -l -e '"pi-mcp-adapter"' -e '"node_modules/pi-mcp-adapter"' \
        "${agent_dir}/npm/package.json" \
        "${agent_dir}/npm/package-lock.json" 2>/dev/null || true)"
    case "$listed" in
    *"npm:pi-mcp-adapter"*) adapter_listed=1 ;;
    esac
    if [ "${adapter_listed}" -eq 1 ] || [ -n "${adapter_manifests}" ]; then
        # pi remove は未登録のとき「No matching package found」で exit 1 を返すが、
        # マニフェストの掃除自体は行う。成否は終了コードではなく掃除後の実体で判定する。
        pi remove npm:pi-mcp-adapter 2>&1 || true
        adapter_manifests="$(grep -l -e '"pi-mcp-adapter"' -e '"node_modules/pi-mcp-adapter"' \
            "${agent_dir}/npm/package.json" \
            "${agent_dir}/npm/package-lock.json" 2>/dev/null || true)"
        if [ -n "${adapter_manifests}" ]; then
            echo "Failed to remove npm:pi-mcp-adapter from the pi managed npm manifest under ${agent_dir}/npm." >&2
            exit 1
        fi
        if ! after="$(pi list 2>&1)"; then
            echo "Failed to re-list pi extensions (pi list) after pi-mcp-adapter removal." >&2
            exit 1
        fi
        case "$after" in
        *"npm:pi-mcp-adapter"*)
            echo "npm:pi-mcp-adapter is still registered after removal." >&2
            exit 1
            ;;
        esac
    fi
    # pi remove はパッケージ登録を消すだけで、adapter が書き込んだ extensions の
    # -builtin:mcp は settings.json に残る。そのままだと組み込み MCP が無効のまま
    # なので、該当エントリだけを取り除く。他の extensions エントリは保持する。
    if ! python3 - "$agent_dir" <<'PYEOF'
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

settings_path = Path(sys.argv[1]) / "settings.json"
if not settings_path.exists():
    sys.exit(0)
try:
    data = json.loads(settings_path.read_text(encoding="utf-8-sig"))
except (ValueError, UnicodeError) as error:
    print(f"Invalid JSON in {settings_path}: {error}", file=sys.stderr)
    sys.exit(1)
if not isinstance(data, dict):
    sys.exit(0)
extensions = data.get("extensions")
if not isinstance(extensions, list) or "-builtin:mcp" not in extensions:
    sys.exit(0)
data["extensions"] = [entry for entry in extensions if entry != "-builtin:mcp"]
fd, temp_name = tempfile.mkstemp(dir=settings_path.parent, prefix=".settings-", suffix=".tmp")
temp_path = Path(temp_name)
with os.fdopen(fd, "w", encoding="utf-8") as temp_file:
    json.dump(data, temp_file, ensure_ascii=False, indent=2)
    temp_file.write("\n")
os.chmod(temp_path, stat.S_IMODE(settings_path.stat().st_mode))
os.replace(temp_path, settings_path)
PYEOF
    then
        echo "Failed to clean -builtin:mcp from ${agent_dir}/settings.json." >&2
        exit 1
    fi
}
remove_pi_mcp_adapter

step "Removing npm:pi-distill (distillation retired)"
# pi-distill は廃止する（#508）。~/.pi は bind mount なので、インストール対象から
# 外すだけでは既存環境の settings.json 登録は消えない。依存の
# pi-extensions-tool-display / pi-extensions-i18n は通常 pi-distill の npm 依存と
# してのみ入るが、単独登録された環境では一緒に外す。
remove_pi_distill() {
    local agent_dir listed
    local distill_manifests
    local distill_listed=0 helpers_listed=0

    # settings.json の packages と npm マニフェストは同じ agent directory を参照する。
    # pi は PI_CODING_AGENT_DIR の先頭の ~ を展開するが、bash は変数値の ~ を展開しない。
    # remove_pi_mcp_adapter と同じ解決にそろえ、マニフェストの検査先を pi と一致させる。
    if ! agent_dir="$(python3 - <<'PYEOF'
import os
from pathlib import Path

print(Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent").expanduser())
PYEOF
    )"; then
        echo "Failed to resolve the pi agent directory; aborting pi-distill removal." >&2
        exit 1
    fi
    if ! listed="$(pi list 2>&1)"; then
        echo "Failed to list pi extensions (pi list); aborting pi-distill removal." >&2
        exit 1
    fi
    # 一覧が綺麗でも pi 管理の npm マニフェストに残っていると
    # `pi update --extensions`（zsh の update() が実行する）で node_modules ごと
    # 復活する（pi-subagents 撤去の #289 と同じ穴）。
    distill_manifests="$(grep -l -e '"pi-distill"' -e '"node_modules/pi-distill"' \
        "${agent_dir}/npm/package.json" \
        "${agent_dir}/npm/package-lock.json" 2>/dev/null || true)"
    case "$listed" in
    *"npm:pi-distill"*) distill_listed=1 ;;
    esac
    case "$listed" in
    *"npm:pi-extensions-tool-display"*|*"npm:pi-extensions-i18n"*) helpers_listed=1 ;;
    esac
    if [ "${distill_listed}" -eq 0 ] && [ -z "${distill_manifests}" ] && [ "${helpers_listed}" -eq 0 ]; then
        return 0
    fi
    # pi remove は未登録のとき「No matching package found」で exit 1 を返すが、
    # マニフェストの掃除自体は行う。成否は終了コードではなく掃除後の実体で判定する。
    if [ "${distill_listed}" -eq 1 ] || [ -n "${distill_manifests}" ]; then
        pi remove npm:pi-distill 2>&1 || true
    fi
    case "$listed" in
    *"npm:pi-extensions-tool-display"*)
        pi remove npm:pi-extensions-tool-display 2>&1 || true ;;
    esac
    case "$listed" in
    *"npm:pi-extensions-i18n"*)
        pi remove npm:pi-extensions-i18n 2>&1 || true ;;
    esac
    distill_manifests="$(grep -l -e '"pi-distill"' -e '"node_modules/pi-distill"' \
        "${agent_dir}/npm/package.json" \
        "${agent_dir}/npm/package-lock.json" 2>/dev/null || true)"
    if [ -n "${distill_manifests}" ]; then
        echo "Failed to remove npm:pi-distill from the pi managed npm manifest under ${agent_dir}/npm." >&2
        exit 1
    fi
    if ! listed="$(pi list 2>&1)"; then
        echo "Failed to re-list pi extensions (pi list) after pi-distill removal." >&2
        exit 1
    fi
    case "$listed" in
    *"npm:pi-distill"*|*"npm:pi-extensions-tool-display"*|*"npm:pi-extensions-i18n"*)
        echo "npm:pi-distill or its bundled extensions are still registered after removal." >&2
        exit 1
        ;;
    esac
}
remove_pi_distill

step "Removing npm:pi-lens (Pi extension retired)"
# pi-lens は廃止する（#684）。得ているものに比べて、整形による差分の混入・
# トークンと起動時間・回避策の保守の負担が大きい。~/.pi は bind mount なので、
# インストール対象から外すだけでは既存環境の登録は消えない。pi remove は共有の
# node_modules/pi-lens も消すため、ほかのコンテナの Pi を止めてから作り直す。
remove_pi_lens() {
    local agent_dir listed lens_manifests
    local lens_listed=0

    # remove_pi_distill と同じく、マニフェストの検査先を pi の agent directory の解決にそろえる。
    if ! agent_dir="$(python3 - <<'PYEOF'
import os
from pathlib import Path

print(Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent").expanduser())
PYEOF
    )"; then
        echo "Failed to resolve the pi agent directory; aborting pi-lens removal." >&2
        exit 1
    fi
    if ! listed="$(pi list 2>&1)"; then
        echo "Failed to list pi extensions (pi list); aborting pi-lens removal." >&2
        exit 1
    fi
    # 一覧が綺麗でも pi 管理の npm マニフェストに残っていると、
    # `pi update --extensions` で node_modules ごと復活する（#289）。
    lens_manifests="$(grep -l -e '"pi-lens"' -e '"node_modules/pi-lens"' \
        "${agent_dir}/npm/package.json" \
        "${agent_dir}/npm/package-lock.json" 2>/dev/null || true)"
    case "$listed" in
    *"npm:pi-lens"*) lens_listed=1 ;;
    esac
    if [ "${lens_listed}" -eq 0 ] && [ -z "${lens_manifests}" ]; then
        return 0
    fi
    # pi remove は未登録のとき「No matching package found」で exit 1 を返すが、
    # マニフェストの掃除自体は行う。成否は終了コードではなく掃除後の実体で判定する。
    pi remove npm:pi-lens 2>&1 || true
    lens_manifests="$(grep -l -e '"pi-lens"' -e '"node_modules/pi-lens"' \
        "${agent_dir}/npm/package.json" \
        "${agent_dir}/npm/package-lock.json" 2>/dev/null || true)"
    if [ -n "${lens_manifests}" ]; then
        echo "Failed to remove npm:pi-lens from the pi managed npm manifest under ${agent_dir}/npm." >&2
        exit 1
    fi
    if ! listed="$(pi list 2>&1)"; then
        echo "Failed to re-list pi extensions (pi list) after pi-lens removal." >&2
        exit 1
    fi
    case "$listed" in
    *"npm:pi-lens"*)
        echo "npm:pi-lens is still registered after removal." >&2
        exit 1
        ;;
    esac
}
remove_pi_lens

step "Installing the pi extensions"
# Context7 は ctx7 CLI と find-docs スキルで使い、npm:@upstash/context7-pi は導入しない（#725）。
# 共有の ~/.pi に残っていても、.pi/settings.json の autoload: false の項目でこのリポジトリでは
# 読み込まない。~/.pi を共有するほかのリポジトリが導入し続けるため、pi-lens のような撤去はしない。
for extension in \
    npm:@jc4649/notify \
    npm:@plannotator/pi-extension \
    npm:pi-safe-search \
    npm:pi-diet-ripgrep \
    git:github.com/obra/superpowers \
    npm:pi-simplify \
    npm:@howaboua/pi-skill-skill-creator; do
    if ! pi install --approve "${extension}"; then
        fail "Failed to install the pi extension ${extension}."
    fi
done

step "Placing ~/.pi/agent/models.json"
# models.json は bind mount した ~/.pi 側を正とし、無い場合のみ雛形を配置する。
# 毎回上書きすると、ホスト側で加えたモデル定義の変更がリビルドで失われる。
if ! mkdir -p "${HOME}/.pi/agent"; then
    fail "Failed to create ~/.pi/agent."
fi
if [ ! -f "${HOME}/.pi/agent/models.json" ]; then
    if ! cp .devcontainer/pi-models.json "${HOME}/.pi/agent/models.json"; then
        fail "Failed to place pi models.json."
    fi
fi

step "Placing the launchers (pigo / pigod / pidid / piaq / piga / pigt / pigs / pigl / pixg / pigemf / pigemp / pigema / claude-ollama-exec / claude-alibaba-exec)"
# Pi ランチャーと Claude Code のランチャー（claude-ollama-exec・claude-alibaba-exec）は
# ~/.local/bin に置く。ここは bind mount の
# 対象外でリビルドのたびに失われるため、models.json と違い毎回上書きで配置する。
if ! mkdir -p "${HOME}/.local/bin"; then
    fail "Failed to create ~/.local/bin."
fi
if ! install -m 0755 .devcontainer/pigo "${HOME}/.local/bin/pigo"; then
    fail "Failed to place pigo."
fi
if ! install -m 0755 .devcontainer/pigod "${HOME}/.local/bin/pigod"; then
    fail "Failed to place pigod."
fi
if ! install -m 0755 .devcontainer/pidid "${HOME}/.local/bin/pidid"; then
    fail "Failed to place pidid."
fi
if ! install -m 0755 .devcontainer/piaq "${HOME}/.local/bin/piaq"; then
    fail "Failed to place piaq."
fi
if ! install -m 0755 .devcontainer/piodg "${HOME}/.local/bin/piodg"; then
    fail "Failed to place piodg."
fi
if ! install -m 0644 .devcontainer/pi-opendesign-go-reasoning.ts "${HOME}/.local/bin/pi-opendesign-go-reasoning.ts"; then
    fail "Failed to place pi-opendesign-go-reasoning.ts."
fi
if ! install -m 0755 .devcontainer/piga "${HOME}/.local/bin/piga"; then
    fail "Failed to place piga."
fi
if ! install -m 0755 .devcontainer/pigt "${HOME}/.local/bin/pigt"; then
    fail "Failed to place pigt."
fi
if ! install -m 0755 .devcontainer/pigs "${HOME}/.local/bin/pigs"; then
    fail "Failed to place pigs."
fi
if ! install -m 0755 .devcontainer/pigl "${HOME}/.local/bin/pigl"; then
    fail "Failed to place pigl."
fi
if ! install -m 0755 .devcontainer/pixg "${HOME}/.local/bin/pixg"; then
    fail "Failed to place pixg."
fi

if ! install -m 0755 .devcontainer/pigemf "${HOME}/.local/bin/pigemf"; then
    fail "Failed to place pigemf."
fi
if ! install -m 0755 .devcontainer/pigemp "${HOME}/.local/bin/pigemp"; then
    fail "Failed to place pigemp."
fi
if ! install -m 0755 .devcontainer/pigema "${HOME}/.local/bin/pigema"; then
    fail "Failed to place pigema."
fi
if ! install -m 0755 .devcontainer/claude-ollama-exec "${HOME}/.local/bin/claude-ollama-exec"; then
    fail "Failed to place claude-ollama-exec."
fi
if ! install -m 0755 .devcontainer/claude-alibaba-exec "${HOME}/.local/bin/claude-alibaba-exec"; then
    fail "Failed to place claude-alibaba-exec."
fi
if ! install -m 0644 .devcontainer/claude-launcher-env.sh "${HOME}/.local/bin/claude-launcher-env.sh"; then
    fail "Failed to place claude-launcher-env.sh."
fi
if ! install -m 0755 .devcontainer/claude-opendesign-go-exec "${HOME}/.local/bin/claude-opendesign-go-exec"; then
    fail "Failed to place claude-opendesign-go-exec."
fi
if ! install -m 0644 .devcontainer/claude-opendesign-go-relay.py "${HOME}/.local/bin/claude-opendesign-go-relay.py"; then
    fail "Failed to place claude-opendesign-go-relay.py."
fi

step "Writing the pi-superagents launcher configs"
# pi-superagents のランチャー別 model tier 設定を配置する。既存の config は
# 保持する。tier 表を変更したときは、リポジトリのルートで
# zsh scripts/setup_pi_superagents.zsh を実行して反映する。
if ! zsh scripts/setup_pi_superagents.zsh --if-absent; then
    fail "Failed to set up pi-superagents launcher configs."
fi

# Context7 CLI（find-docs スキルが使う）は npm の latest を入れ、zsh の update() でも更新する（#813）。
# 再ビルドのたびに入る版が変わるので、どの版で問題が出たかを後から追えるよう、入れた版を 1 行出す。
# ctx7 setup は bind mount した共有の ~/.claude・~/.claude.json・~/.codex などへ MCP 設定や
# スキルを書き込み、find-docs とも重複するため実行しない（#725）。
install_ctx7_cli() {
    local version
    if ! npm install -g ctx7@latest; then
        echo "npm install -g ctx7@latest failed." >&2
        return 1
    fi
    if ! command -v ctx7 >/dev/null 2>&1; then
        echo "ctx7 is not on PATH after the install." >&2
        return 1
    fi
    if ! version="$(ctx7 --version)"; then
        echo "ctx7 --version failed." >&2
        return 1
    fi
    printf '[install_beforehand] Installed ctx7 %s\n' "${version}"
}
step "Installing the Context7 CLI (ctx7)"
if ! install_ctx7_cli; then
    fail "Context7 CLI installation failed."
fi

step "Installing the shared skills (herdr / find-skills)"
if ! install -m 0755 .devcontainer/user-skills.py "${HOME}/.local/bin/user-skills"; then
    fail "Failed to place user-skills."
fi
if ! "${HOME}/.local/bin/user-skills" guard herdr -- npx -y skills add herdrdev/herdr --skill herdr -g -y -a claude-code -a pi; then
    fail "Failed to install the herdr skill. Retry with: bash .devcontainer/install_beforehand.bash"
fi
if ! "${HOME}/.local/bin/user-skills" guard find-skills -- npx -y skills add vercel-labs/skills@find-skills -g -y -a claude-code -a pi; then
    fail "Failed to install the find-skills skill. Retry with: bash .devcontainer/install_beforehand.bash"
fi

step "Installing the yomiyasu skill"
if ! "${HOME}/.local/bin/user-skills" install-yomiyasu; then
    fail "Failed to install the yomiyasu skill (nanaism/yomiyasu). Retry with: user-skills install-yomiyasu"
fi

step "Installing the Modern Web Guidance skill"
if ! "${HOME}/.local/bin/user-skills" install-modern-web-guidance; then
    fail "Failed to install the modern-web-guidance skill (GoogleChrome/modern-web-guidance). Retry with: user-skills install-modern-web-guidance"
fi

step "Installing uv"
if ! (
    set -o pipefail
    curl -LsSf https://astral.sh/uv/install.sh | sh
); then
    fail "uv installation failed."
fi

step "Installing Starship"
if ! (
    set -o pipefail
    curl -fsSL https://starship.rs/install.sh | sh -s -- -y
); then
    fail "Starship installation failed."
fi
if ! mkdir -p "${HOME}/.config"; then
    fail "Failed to create ~/.config."
fi
if ! cp .devcontainer/starship.toml "${HOME}/.config/starship.toml"; then
    fail "Failed to place the Starship config."
fi

step "Placing the Herdr helper scripts in ~/bin"
# herdrstart は PATH 上の herdr-status-updater（拡張子なし）を呼ぶ。
# 各エージェントは PATH 上の herdr-agent-task（拡張子なし）を呼ぶ。
# zshrc.txt がシェル起動のたびに間引いて呼ぶための実体も ~/bin に置く（#146）。
# if ! ( set -e; ... ) では条件式の内側で errexit が無効になるため、
# install_pinned_gitleaks と同じく関数内の || return 1 で失敗を伝える。
place_herdr_helpers() {
    mkdir -p "${HOME}/bin" || return 1
    cp .devcontainer/herdr-git-status.bash "${HOME}/bin/herdr-git-status.bash" || return 1
    chmod +x "${HOME}/bin/herdr-git-status.bash" || return 1
    cp .devcontainer/herdr-status-updater.bash "${HOME}/bin/herdr-status-updater.bash" || return 1
    chmod +x "${HOME}/bin/herdr-status-updater.bash" || return 1
    cp .devcontainer/herdr-status-updater.bash "${HOME}/bin/herdr-status-updater" || return 1
    chmod +x "${HOME}/bin/herdr-status-updater" || return 1
    cp .devcontainer/herdr-agent-task.bash "${HOME}/bin/herdr-agent-task.bash" || return 1
    chmod +x "${HOME}/bin/herdr-agent-task.bash" || return 1
    cp .devcontainer/herdr-agent-task.bash "${HOME}/bin/herdr-agent-task" || return 1
    chmod +x "${HOME}/bin/herdr-agent-task" || return 1
    ln -sfnT -- "${WORKSPACE_ROOT}/.devcontainer/cleanup-workspace.bash" "${HOME}/bin/cleanup-workspace.bash" || return 1
}
if ! place_herdr_helpers; then
    fail "Failed to place the Herdr helper scripts in ~/bin."
fi
if ! mkdir -p "${HOME}/.local/bin"; then
    fail "Failed to create ~/.local/bin."
fi
export PATH="${HOME}/.local/bin:${PATH}"

step "Cleaning up stale workspace debris"
# コンテナ作成時点のディスクを圧迫する使い捨て debris を掃除する（#146。詳細は
# cleanup-workspace.bash を参照）。定期的な再発防止は zshrc.txt 側の間引き実行が
# 担う。失敗しても以降の必須処理は続ける（唯一の意図的なベストエフォート）。
# --after-create は devcontainer.json の postCreateCommand だけが付ける。手で
# 再実行するときは付けない（stop/start の後の再実行を作成直後と取り違えて、
# /tmp の worktree 登録を外さないため）。
cleanup_args=()
if [ "$AFTER_CREATE" = "1" ]; then
    cleanup_args+=(--after-create)
fi
if ! bash .devcontainer/cleanup-workspace.bash "${cleanup_args[@]}"; then
    warn "Workspace cleanup reported a problem; continuing."
fi

step "Installing the pinned Gitleaks"
if ! install_pinned_gitleaks; then
    fail "Gitleaks installation failed."
fi

step "Installing the pinned gomi"
if ! bash "${WORKSPACE_ROOT}/.devcontainer/install-gomi.bash"; then
    fail "gomi installation failed."
fi

step "Appending the shell setup to ~/.zshrc"
# 各 CLI インストーラが ~/.zshrc へ PATH を追記した後に zshrc.txt を連結する。
# Herdr の導入が失敗しても alias・環境変数・PATH 補助を利用できるよう、
# 失敗時に exit する Herdr block より前で行う。
if ! cat .devcontainer/zshrc.txt >>${HOME}/.zshrc; then
    fail "Failed to append .devcontainer/zshrc.txt to ~/.zshrc."
fi
if ! session_python="$(uv python find --system 3.14)"; then
    fail "Cannot find Python 3.14 for agent-time."
fi
if ! printf '\nagent-time() { %q %q "$@"; }\n' "$session_python" \
    "${WORKSPACE_ROOT}/.agents/scripts/agent_session.py" >> "${HOME}/.zshrc"; then
    fail "Failed to add agent-time to ~/.zshrc."
fi

step "Installing Herdr"
if ! (
    set -o pipefail
    curl -fsSL https://herdr.dev/install.sh | sh
); then
    fail "Herdr installation failed."
fi
if ! mkdir -p "${HOME}/.config/herdr"; then
    fail "Failed to create the Herdr config directory."
fi
if [ ! -f "${HOME}/.config/herdr/config.toml" ]; then
    if ! cp .devcontainer/herdr.toml "${HOME}/.config/herdr/config.toml"; then
        fail "Failed to place the Herdr config."
    fi
fi
if ! command -v herdr >/dev/null 2>&1; then
    fail "Herdr installation completed without placing herdr on PATH."
fi
if ! herdr --version; then
    fail "Herdr version verification failed."
fi

step "Preparing the projects (clone and setup)"
# 一覧のプロジェクトを projects/<name> に clone し、setup（Playwright の導入など）を実行する。
# 取得が大きくネットワークの失敗が多いため、gitleaks 等の必須処理の後で fail-loud にする。
if ! prepare_projects; then
    fail "Preparing the projects failed."
fi

step "Installing the ResoLoop toolchain (checking Blender / ResoLoop CLI from usaturn/resoloop main / Flux-SDK)"
# Blender はイメージ（.devcontainer/Dockerfile）で入るので、ここでは確認だけを行う（#1509）。
# ResoLoop の取得・ビルドが途中で失敗しても prepare に影響しないよう、prepare の後に置く。
# コンテナの停止・起動ではツールが残るため作成時だけ導入し、入れ直しには単体のスクリプトを使う。
if [ "$AFTER_CREATE" -eq 1 ]; then
    if ! bash .devcontainer/install-resoloop-toolchain.bash; then
        warn "The ResoLoop toolchain installation failed; continuing. Retry with: bash .devcontainer/install-resoloop-toolchain.bash (add --ref <branch> to build another usaturn/resoloop branch, or --published for the NuGet 0.2.0); if the blender line is FAILED, rebuild the Dev Container without cache instead (Dev Containers: Rebuild Container Without Cache) (Blender is installed in the image from .devcontainer/Dockerfile)"
        RESOLOOP_TOOLCHAIN_FAILED=1
    fi
else
    echo "Skipped (not at container creation). Install or repair with: bash .devcontainer/install-resoloop-toolchain.bash (add --ref <branch> to build another usaturn/resoloop branch, or --published for the NuGet 0.2.0)"
fi

step "Installing the agy superpowers plugin (if signed in)"
install_agy_superpowers() {
    local models_output models_status=0
    models_output="$(timeout 30s agy models </dev/null 2>&1)" || models_status=$?
    if [ "$models_status" -ne 0 ]; then
        # exit 1 かつ実 CLI の明確なサインイン要求の行がある場合だけ未認証とする。
        # timeout・未知の診断を未認証と取り違えず、生の出力もログへ出さない。
        if [ "$models_status" -eq 1 ] && grep -Fxq -- \
            'Error: Please sign in to view available models. Launch the CLI without arguments to sign in.' <<<"$models_output"; then
            warn "agy is not signed in; skipping the superpowers plugin installation."
            warn "Sign in by running agy, then re-run the plugin installation."
            return 0
        fi
        fail "agy authentication check failed."
    fi

    # 公開仕様の plugin list --json で既存導入を確認する。無効化済みのものも保持し、
    # Rebuild で既存プラグインの内容や設定を上書きしない。認証前には呼ばない。
    local plugins plugin_state
    if ! plugins="$(timeout 30s agy plugin list --json </dev/null 2>/dev/null)"; then
        fail "Failed to list agy plugins."
    fi
    if ! plugin_state="$(printf '%s' "$plugins" | python3 -c '
import json
import sys

plugins = json.load(sys.stdin)
if not isinstance(plugins, list) or any(
    not isinstance(plugin, dict) or not isinstance(plugin.get("name"), str)
    for plugin in plugins
):
    sys.exit(1)
print("installed" if any(plugin["name"] == "superpowers" for plugin in plugins) else "missing")
' 2>/dev/null)"; then
        fail "Failed to read the agy plugin list."
    fi
    if [ "$plugin_state" = installed ]; then
        echo "agy superpowers is already installed; keeping the existing plugin."
        return 0
    fi
    if ! timeout 120s agy --dangerously-skip-permissions plugin install https://github.com/obra/superpowers </dev/null >/dev/null 2>&1; then
        fail "agy superpowers plugin installation failed."
    fi
}
install_agy_superpowers

# agy の処理を止めず、ResoLoop の導入失敗を postCreate の成功扱いにしない。
if [ "$RESOLOOP_TOOLCHAIN_FAILED" -eq 1 ]; then
    fail "The ResoLoop toolchain installation failed (see the [resoloop-toolchain] lines above). Retry with: bash .devcontainer/install-resoloop-toolchain.bash (add --ref <branch> to build another usaturn/resoloop branch, or --published for the NuGet 0.2.0); if the blender line is FAILED, rebuild the Dev Container without cache instead (Dev Containers: Rebuild Container Without Cache) (Blender is installed in the image from .devcontainer/Dockerfile)"
fi
