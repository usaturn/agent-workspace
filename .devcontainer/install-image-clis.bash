#!/usr/bin/env bash

# Dockerfile から vscode として実行する。作成したコンテナで更新できるよう、
# launcher・本体ともにユーザー所有のまま置く。
set -euo pipefail

bin_dir="${HOME}/.local/bin"
mkdir -p "$bin_dir"
export PATH="${bin_dir}:${PATH}"

installer_dir="$(mktemp -d)"
trap 'rm -rf -- "${installer_dir:?}"' EXIT
installer="${installer_dir}/install.sh"

install_cli() {
    local cli="$1" url="$2"
    shift 2
    printf 'Installing %s\n' "$cli"
    if ! (curl -fsSL "$url" -o "$installer" && "$@" </dev/null); then
        printf 'Failed to install %s into the Dev Container image.\n' "$cli" >&2
        exit 1
    fi
}

check_cli() {
    local cli="$1"
    if ! "${bin_dir}/${cli}" --version </dev/null; then
        printf 'The installed %s did not start.\n' "$cli" >&2
        exit 1
    fi
}

install_cli claude https://claude.ai/install.sh bash "$installer"
check_cli claude

# agy と Muse の診断は認証情報を含み得るため、失敗した CLI 名だけを出す。
if ! (install_cli agy https://antigravity.google/cli/install.sh bash "$installer" --dir "$bin_dir"
      check_cli agy) >/dev/null 2>&1; then
    printf 'Failed to install or start agy in the Dev Container image.\n' >&2
    exit 1
fi

# 公式 installer は launcher を配置し、その launcher を起動して本体も取得する。
if ! (install_cli muse https://dev.meta.ai/install.sh \
          env MUSE_LOGIN=0 MUSE_NO_MODIFY_PATH=1 MUSE_INSTALL_DIR="$bin_dir" bash "$installer"
      MUSE_NO_AUTO_UPDATE=1 check_cli muse) >/dev/null 2>&1; then
    printf 'Failed to install or start Muse Code in the Dev Container image.\n' >&2
    exit 1
fi

install_cli uv https://astral.sh/uv/install.sh \
    env UV_NO_MODIFY_PATH=1 UV_INSTALL_DIR="$bin_dir" sh "$installer"
check_cli uv

install_cli herdr https://herdr.dev/install.sh env HERDR_INSTALL_DIR="$bin_dir" sh "$installer"
check_cli herdr
