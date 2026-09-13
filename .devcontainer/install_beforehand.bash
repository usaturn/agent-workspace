#!/bin/bash

set -u

readonly GITLEAKS_VERSION="8.30.1"
readonly GITLEAKS_ARCHIVE_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
# DeepSeek Harness は Developer Preview のため、Issue #282 指定の版に固定する。
readonly DSH_VERSION="0.1.5-rc.1"
readonly DSH_COMMANDCODE_PROVIDER_VERSION="0.10.6"

install_pinned_gitleaks() {
    echo "Installing Gitleaks ${GITLEAKS_VERSION}..."
    gitleaks_tmp="$(mktemp -d)" || return 1
    trap 'rm -rf "$gitleaks_tmp"' EXIT
    archive="${gitleaks_tmp}/gitleaks.tar.gz"
    curl -fL -o "$archive" \
        "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" ||
        return 1
    printf '%s  %s\n' "$GITLEAKS_ARCHIVE_SHA256" "$archive" | sha256sum -c - || return 1
    tar -xzf "$archive" -C "$gitleaks_tmp" gitleaks || return 1
    mkdir -p "${HOME}/.local/bin" || return 1
    install -m 0755 "${gitleaks_tmp}/gitleaks" "${HOME}/.local/bin/gitleaks" || return 1
    export PATH="${HOME}/.local/bin:${PATH}"
    gitleaks version || return 1
}

cp .devcontainer/tmux.conf ${HOME}/.tmux.conf
sudo perl -pi -e 's@http://archive\.ubuntu\.com@https://archive.ubuntu.com@g; s@http://security\.ubuntu\.com@https://security.ubuntu.com@g' /etc/apt/sources.list.d/ubuntu.sources && sudo apt update
sudo apt update && sudo apt install -y tmux vim tig ripgrep fzf bubblewrap libglib2.0-0t64
echo "Setting up Japanese locale..."
sudo perl -pi -e 's/# ja_JP\.UTF-8/ja_JP.UTF-8/' /etc/locale.gen
sudo locale-gen
echo "Locale setup completed."

echo "Installing Claude Code..."
if ! (
    set -o pipefail
    curl -fsSL https://claude.ai/install.sh | bash
); then
    echo "Claude Code installation failed." >&2
    exit 1
fi
# 各 CLI インストーラは rc ファイルへ PATH を追記するだけで、実行中のシェルへは export しない。
# postCreateCommand の /bin/bash は非対話・非ログインで rc を読まないため、
# 以降の claude / uv 呼び出しのためにここで一度だけ PATH を通す。
export PATH="${HOME}/.local/bin:${PATH}"
if ! command -v claude >/dev/null 2>&1; then
    echo "Claude Code installation completed without placing claude on PATH." >&2
    exit 1
fi

if ! claude plugin marketplace add dashed/claude-marketplace; then
    echo "Adding alberto-marketplace failed." >&2
    exit 1
fi
for plugin in \
    example-skills@anthropic-agent-skills \
    web-quality-skills@addy-web-quality-skills \
    ripgrep@alberto-marketplace; do
    if ! claude plugin install "$plugin"; then
        echo "Installing plugin ${plugin} failed." >&2
        exit 1
    fi
done

echo "Installing Codex CLI..."
npm install -g @openai/codex@latest

echo "Installing Grok Build..."
curl -fsSL https://x.ai/cli/install.sh | bash

echo "Installing Cursor CLI..."
curl https://cursor.com/install -fsS | bash

echo "Installing pi..."
# ~/.pi は devcontainer.json で bind mount している。ホスト側に存在しない場合は
# Docker が root 所有で作成するため、以降の pi install が書き込めるよう所有権を直す。
mkdir -p "${HOME}/.pi" 2>/dev/null || sudo mkdir -p "${HOME}/.pi"
if [ ! -w "${HOME}/.pi" ]; then
    sudo chown "$(id -u):$(id -g)" "${HOME}/.pi"
fi
npm install -g --ignore-scripts @earendil-works/pi-coding-agent
# --approve は project trust の確認を自動承認する（.agents/skills があると対話プロンプトで止まる）
# npm:pi-subagents は @teelicht/pi-superagents の subagent tool と競合する。
# ~/.pi は bind mount なので、既存環境の settings.json に残った登録も消す。
# この置換は必須なので、失敗を成功扱いしない（fail-loud）。その他の Pi 拡張の
# 失敗処理は指摘外のため変更しない。関数化は隔離テスト（test-pi-superagents.bash）
# が install_pi_extensions だけを取り出して fake pi で実行できるようにするため。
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

pi install --approve npm:pi-distill
pi install --approve npm:@jc4649/notify
pi install --approve npm:@upstash/context7-pi
pi install --approve npm:pi-safe-search
pi install --approve npm:pi-diet-ripgrep
pi install --approve git:github.com/obra/superpowers
pi install --approve npm:pi-mcp-adapter
pi install --approve npm:pi-lens
pi install --approve npm:pi-simplify
pi install --approve npm:@howaboua/pi-skill-skill-creator

# models.json は bind mount した ~/.pi 側を正とし、無い場合のみ雛形を配置する。
# 毎回上書きすると、ホスト側で加えたモデル定義の変更がリビルドで失われる。
mkdir -p "${HOME}/.pi/agent"
if [ ! -f "${HOME}/.pi/agent/models.json" ]; then
    if ! cp .devcontainer/pi-models.json "${HOME}/.pi/agent/models.json"; then
        echo "Failed to place pi models.json." >&2
        exit 1
    fi
fi

# pigo / pigod / piccg / piccd は ~/.local/bin に置く。ここは bind mount の
# 対象外でリビルドのたびに失われるため、models.json と違い毎回上書きで配置する。
mkdir -p "${HOME}/.local/bin"
if ! install -m 0755 .devcontainer/pigo "${HOME}/.local/bin/pigo"; then
    echo "Failed to place pigo." >&2
    exit 1
fi
if ! install -m 0755 .devcontainer/pigod "${HOME}/.local/bin/pigod"; then
    echo "Failed to place pigod." >&2
    exit 1
fi
if ! install -m 0755 .devcontainer/piccg "${HOME}/.local/bin/piccg"; then
    echo "Failed to place piccg." >&2
    exit 1
fi
if ! install -m 0755 .devcontainer/piccd "${HOME}/.local/bin/piccd"; then
    echo "Failed to place piccd." >&2
    exit 1
fi

# pi-superagents のランチャー別 model tier 設定を配置する。既存の config は
# 保持する。tier 表を変更したときは、リポジトリのルートで
# zsh scripts/setup_pi_superagents.zsh を実行して反映する。
if ! zsh scripts/setup_pi_superagents.zsh --if-absent; then
    echo "Failed to set up pi-superagents launcher configs." >&2
    exit 1
fi

# DeepSeek Harness（dsh）は pi と並行して使う（#282）。dsh の plugin 管理は PATH 上の
# pnpm を直接 spawn するため、devcontainer.json の Node feature で pnpm を明示導入
# している（pnpmVersion "none" は導入省略）。
install_deepseek_harness() {
    echo "Installing DeepSeek Harness ${DSH_VERSION}..."
    if ! npm install -g "@deepseek-ai/dsh@${DSH_VERSION}"; then
        echo "DeepSeek Harness installation failed." >&2
        exit 1
    fi
    if ! command -v dsh >/dev/null 2>&1; then
        echo "DeepSeek Harness installation completed without placing dsh on PATH." >&2
        exit 1
    fi
    # 想定と違う版が入ると Developer Preview の仕様差を踏むため fail-loud にする。
    if ! dsh_version="$(dsh --version)"; then
        echo "dsh --version failed." >&2
        exit 1
    fi
    if [ "${dsh_version//[[:space:]]/}" != "${DSH_VERSION}" ]; then
        echo "Unexpected dsh version: ${dsh_version} (expected ${DSH_VERSION})." >&2
        exit 1
    fi
    # ~/.dsh は devcontainer.json で bind mount している。ホスト側に存在しない場合は
    # Docker が root 所有で作成するため、以降の dsh が書き込めるよう所有権を直す。
    mkdir -p "${HOME}/.dsh" 2>/dev/null || sudo mkdir -p "${HOME}/.dsh"
    if [ ! -w "${HOME}/.dsh" ]; then
        sudo chown "$(id -u):$(id -g)" "${HOME}/.dsh"
    fi
    # settings.yaml は bind mount 側を正とし、無い場合のみ雛形を配置する。
    # 毎回上書きすると、Web UI や利用者が更新した設定がリビルドで失われる。
    if [ ! -f "${HOME}/.dsh/settings.yaml" ]; then
        if ! cp .devcontainer/dsh-settings.yaml "${HOME}/.dsh/settings.yaml"; then
            echo "Failed to place dsh settings.yaml." >&2
            exit 1
        fi
    fi
    # cordis.patch.yml も settings.yaml と同じく無い場合のみ配置する。plugin の
    # 無効化を settings.yaml に書いても効かないため、この patch 層に置く（理由は
    # dsh-cordis.patch.yml のコメントを参照）。
    if [ ! -f "${HOME}/.dsh/cordis.patch.yml" ]; then
        if ! cp .devcontainer/dsh-cordis.patch.yml "${HOME}/.dsh/cordis.patch.yml"; then
            echo "Failed to place dsh cordis.patch.yml." >&2
            exit 1
        fi
    fi
    # Command Code plugin は web profile にだけ導入する。plugin add は導入済みなら
    # lockfile 一致で成功する（冪等）ため、rebuild のたびに実行して欠落を検出する。
    if ! dsh plugin --profile web add "@mars-sea/dsh-commandcode-provider@${DSH_COMMANDCODE_PROVIDER_VERSION}"; then
        echo "Failed to add the Command Code provider to the dsh web profile." >&2
        exit 1
    fi
    # 既に別内容の cordis.patch.yml を持つ環境では無効化が入らない。効いていない
    # 設定を silent に通すと「設定したつもり」を再生産するため、解決後の構成を見て
    # fail-loud にする。
    if ! dsh_config="$(dsh --profile web --dump-config)"; then
        echo "dsh --profile web --dump-config failed." >&2
        exit 1
    fi
    # 当該 entry のブロック内だけを見る。次の top-level entry（行頭の "- "）で
    # 抜けるので、隣の plugin の enabled で通ってしまうことがない。
    if ! printf '%s\n' "${dsh_config}" | awk '
        /^- id: plugin-package-inventory-deepseek$/ { inside = 1; next }
        inside && /^- / { inside = 0 }
        inside && /^[[:space:]]+enabled: false$/ { found = 1 }
        END { exit found ? 0 : 1 }
    '; then
        echo "dsh still enables plugin-package-inventory-deepseek; check ${HOME}/.dsh/cordis.patch.yml." >&2
        exit 1
    fi
}
install_deepseek_harness

npx -y skills add herdrdev/herdr --skill herdr -g -y -a claude-code -a pi -a grok
npx -y skills add vercel-labs/skills@find-skills -g -y -a claude-code -a pi -a grok

if ! (
    set -o pipefail
    curl -LsSf https://astral.sh/uv/install.sh | sh
); then
    echo "uv installation failed." >&2
    exit 1
fi

echo "Installing Starship..."
curl -sS https://starship.rs/install.sh | sh -s -- -y
mkdir -p "${HOME}/.config"
cp .devcontainer/starship.toml "${HOME}/.config/starship.toml"

mkdir -p "${HOME}/bin"
cp .devcontainer/herdr-git-status.bash "${HOME}/bin/herdr-git-status.bash"
chmod +x "${HOME}/bin/herdr-git-status.bash"
cp .devcontainer/herdr-status-updater.bash "${HOME}/bin/herdr-status-updater.bash"
chmod +x "${HOME}/bin/herdr-status-updater.bash"
# herdrstart は PATH 上の herdr-status-updater（拡張子なし）を呼ぶ
cp .devcontainer/herdr-status-updater.bash "${HOME}/bin/herdr-status-updater"
chmod +x "${HOME}/bin/herdr-status-updater"
# 各エージェントは PATH 上の herdr-agent-task（拡張子なし）を呼ぶ
cp .devcontainer/herdr-agent-task.bash "${HOME}/bin/herdr-agent-task.bash"
chmod +x "${HOME}/bin/herdr-agent-task.bash"
cp .devcontainer/herdr-agent-task.bash "${HOME}/bin/herdr-agent-task"
chmod +x "${HOME}/bin/herdr-agent-task"
cp .devcontainer/tmux-git-status.bash "${HOME}/bin/tmux-git-status.bash"
chmod +x "${HOME}/bin/tmux-git-status.bash"
cp .devcontainer/tmux-url-copy.zsh "${HOME}/bin/tmux-url-copy.zsh"
chmod +x "${HOME}/bin/tmux-url-copy.zsh"
# zshrc.txt がシェル起動のたびに間引いて呼ぶための実体を ~/bin に置く（#146）。
cp .devcontainer/cleanup-workspace.bash "${HOME}/bin/cleanup-workspace.bash"
chmod +x "${HOME}/bin/cleanup-workspace.bash"
mkdir -p "${HOME}/.local/bin" && [ -d "${HOME}/.local/bin" ] && export PATH="${HOME}/.local/bin:${PATH}"

# コンテナ作成時点のディスクを圧迫する使い捨て debris を掃除する
# （#146。詳細は cleanup-workspace.bash を参照）。
# 定期的な再発防止は zshrc.txt 側の間引き実行が担う。失敗しても以降の必須処理は続ける。
echo "Cleaning up stale workspace debris..."
if ! bash .devcontainer/cleanup-workspace.bash; then
    echo "Workspace cleanup reported a problem; continuing." >&2
fi

if ! install_pinned_gitleaks; then
    echo "Gitleaks installation failed." >&2
    exit 1
fi

# 各 CLI インストーラが ~/.zshrc へ PATH を追記した後に zshrc.txt を連結する。
# Herdr の導入が失敗しても alias・環境変数・PATH 補助を利用できるよう、
# 失敗時に exit する Herdr block より前で行う。
cat .devcontainer/zshrc.txt >>${HOME}/.zshrc

echo "Installing Herdr..."
if ! (
    set -o pipefail
    curl -fsSL https://herdr.dev/install.sh | sh
); then
    echo "Herdr installation failed." >&2
    exit 1
fi

if ! mkdir -p "${HOME}/.config/herdr"; then
    echo "Failed to create Herdr config directory." >&2
    exit 1
fi
if [ ! -f "${HOME}/.config/herdr/config.toml" ]; then
    if ! cp .devcontainer/herdr.toml "${HOME}/.config/herdr/config.toml"; then
        echo "Failed to place Herdr config." >&2
        exit 1
    fi
fi

if ! command -v herdr >/dev/null 2>&1; then
    echo "Herdr installation completed without placing herdr on PATH." >&2
    exit 1
fi
if ! herdr --version; then
    echo "Herdr version verification failed." >&2
    exit 1
fi

# Playwright のブラウザ／OS 依存は取得サイズが大きくネットワーク失敗しやすい。
# 失敗しても gitleaks 等の必須処理が飛ばないよう、スクリプト末尾で fail-loud にする。
echo "Installing Playwright browsers..."
if ! uv run playwright install --with-deps chromium; then
    echo "Playwright chromium install failed." >&2
    exit 1
fi
