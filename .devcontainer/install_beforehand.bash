#!/bin/bash

set -u

readonly GITLEAKS_VERSION="8.30.1"
readonly GITLEAKS_ARCHIVE_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"

install_pinned_gitleaks() {
    echo "Installing Gitleaks ${GITLEAKS_VERSION}..."
    gitleaks_tmp="$(mktemp -d)" || return 1
    trap 'rm -rf "$gitleaks_tmp"' EXIT
    archive="${gitleaks_tmp}/gitleaks.tar.gz"
    curl -fL -o "$archive" \
        "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" \
        || return 1
    printf '%s  %s\n' "$GITLEAKS_ARCHIVE_SHA256" "$archive" | sha256sum -c - || return 1
    tar -xzf "$archive" -C "$gitleaks_tmp" gitleaks || return 1
    mkdir -p "${HOME}/.local/bin" || return 1
    install -m 0755 "${gitleaks_tmp}/gitleaks" "${HOME}/.local/bin/gitleaks" || return 1
    export PATH="${HOME}/.local/bin:${PATH}"
    gitleaks version || return 1
}

cp .devcontainer/tmux.conf ${HOME}/.tmux.conf
sudo perl -pi -e 's@http://archive\.ubuntu\.com@https://archive.ubuntu.com@g; s@http://security\.ubuntu\.com@https://security.ubuntu.com@g' /etc/apt/sources.list.d/ubuntu.sources && sudo apt update
sudo apt update && sudo apt install -y tmux vim tig ripgrep fzf bubblewrap
echo "Setting up Japanese locale..."
sudo perl -pi -e 's/# ja_JP\.UTF-8/ja_JP.UTF-8/' /etc/locale.gen
sudo locale-gen
echo "Locale setup completed."

echo "Installing Claude Code..."
curl -fsSL https://claude.ai/install.sh | bash
echo "Installing Codex CLI..."
yarn global add @openai/codex@latest
echo "Installing Grok Build..."
curl -fsSL https://x.ai/cli/install.sh | bash
echo "Installing AntiGravity CLI..."
curl -fsSL https://antigravity.google/cli/install.sh | bash
echo "Installing OpenCode..."
curl -fsSL https://opencode.ai/install | bash
echo "Installing Qwen Code..."
curl -fsSL https://qwen-code-assets.oss-cn-hangzhou.aliyuncs.com/installation/install-qwen-standalone.sh | bash

YARN_GLOBAL_BIN="$(yarn global bin 2>/dev/null || true)"
if [ -n "$YARN_GLOBAL_BIN" ] && [ -d "$YARN_GLOBAL_BIN" ]; then
    export PATH="$YARN_GLOBAL_BIN:$PATH"
fi
export PATH="$HOME/.local/bin:$PATH"

YARN_GLOBAL_BIN="$(yarn global bin)"
export PATH="$YARN_GLOBAL_BIN:$HOME/.local/bin:$PATH"

curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://bun.com/install | bash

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
cp .devcontainer/tmux-git-status.bash "${HOME}/bin/tmux-git-status.bash"
chmod +x "${HOME}/bin/tmux-git-status.bash"
cp .devcontainer/tmux-url-copy.zsh "${HOME}/bin/tmux-url-copy.zsh"
chmod +x "${HOME}/bin/tmux-url-copy.zsh"
mkdir -p "${HOME}/.local/bin" && [ -d "${HOME}/.local/bin" ] && export PATH="${HOME}/.local/bin:${PATH}"

if ! install_pinned_gitleaks; then
    echo "Gitleaks installation failed." >&2
    exit 1
fi

# -------------------------------------------------------------------
# Headroom 専用独立 venv のセットアップ（システム Python 3.12 使用）
# 目的:
# - プロジェクトの Python 3.14 + uv 管理から完全に分離
# - PyO3 / maturin による 3.14 ビルドエラーを根本回避
# - headroom-ai[all] の重い依存（torch 等）をプロジェクト .venv に混入させない
# - uv を使わず古典的な venv + pip で管理（ユーザ指定の方式）
# -------------------------------------------------------------------
echo "Setting up isolated Headroom venv with system Python 3.12..."

HEADROOM_VENV="${HOME}/.headroom-venv"
HEADROOM_BIN="${HEADROOM_VENV}/bin/headroom"
WRAPPER_BIN="${HOME}/bin/headroom"

if [ ! -x "$HEADROOM_BIN" ]; then
    echo "Creating fresh headroom venv at ${HEADROOM_VENV} using $(python3 --version) ..."
    rm -rf "$HEADROOM_VENV"
    python3 -m venv "$HEADROOM_VENV"

    echo "Upgrading pip in headroom venv..."
    "$HEADROOM_VENV/bin/pip" install --upgrade pip setuptools wheel

    echo "Installing headroom-ai[all] (this may take several minutes and consume significant disk)..."
    "$HEADROOM_VENV/bin/pip" install "headroom-ai[all]"

    echo "Headroom venv created successfully."
else
    echo "Headroom venv already exists at ${HEADROOM_VENV}. Skipping creation."
fi

# ~/bin/headroom wrapper を作成（uv run headroom 時代と同じコマンド名で使えるようにする）
if [ ! -x "$WRAPPER_BIN" ]; then
    cat > "$WRAPPER_BIN" << 'EOF'
#!/bin/bash
# Wrapper for headroom (managed in ~/.headroom-venv with system Python 3.12)
# This allows `headroom` command to work without uv or activating the venv.
exec "$HOME/.headroom-venv/bin/headroom" "$@"
EOF
    chmod +x "$WRAPPER_BIN"
    echo "Created wrapper: $WRAPPER_BIN"
else
    echo "Wrapper already exists: $WRAPPER_BIN"
fi

echo "Headroom setup complete. Try: headroom --version"
# -------------------------------------------------------------------

# 各 CLI インストーラが ~/.zshrc へ PATH を追記した後に zshrc.txt を連結する。
# Herdr の導入が失敗しても alias・環境変数・PATH 補助を利用できるよう、
# 失敗時に exit する Herdr block より前で行う。
cat .devcontainer/zshrc.txt >> ${HOME}/.zshrc

echo "Installing Herdr..."
if ! (set -o pipefail; curl -fsSL https://herdr.dev/install.sh | sh); then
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

