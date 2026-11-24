#!/bin/bash
set -e

# 写真の受け口（#1347）。利用者は受け口を Windows の写真フォルダへの symlink にしてよい。
# 下の mkdir -p はディレクトリへ解決する symlink と実ディレクトリを既に受け入れるので、
# ここでは mkdir -p の前に、ディレクトリへ解決しない symlink（切れたリンク、ファイルへの
# リンク、権限で解決できないリンク）と、ディレクトリでも symlink でもないものだけを止める。
# リンク・リンク先・既存のファイルは変更しない（壊れたリンクを空ディレクトリで置き換えない）。
# 移行・mount・umount・保存先の探索はしない。手順は README の「写真の受け口を Windows
# フォルダへの symlink にする」を参照。
photos_dir="${HOME}/.local/share/agent-workspace/resonite/photos"
photos_hint='See "写真の受け口を Windows フォルダへの symlink にする" in .devcontainer/README.md, then retry with "Dev Containers: Rebuild Container" (or: bash .devcontainer/initialize.bash).'

photos_fail() {
    printf '[initialize-photos] ERROR: %s\n' "$1" >&2
    printf '[initialize-photos] %s\n' "${photos_hint}" >&2
    exit 1
}

# symlink はたどる前に判定する（-L を先に見る）。
if [ -L "${photos_dir}" ]; then
    if [ ! -d "${photos_dir}" ]; then
        # 参照先は末尾の改行も含めて表示する。$(...) は末尾の改行を全て失うため、
        # readlink -n の出力に印を付けて受け取り、印だけを取り除く。
        if photos_link="$(readlink -n -- "${photos_dir}" && printf x)"; then
            photos_link="${photos_link%x}"
        else
            photos_link="(unreadable)"
        fi
        photos_fail "${photos_dir} is a symlink to '${photos_link}', which does not resolve to a directory; leaving the link and its target untouched. Check that the Windows drive is mounted in WSL, that the photo folder exists, and that you can access it. To stop using photos, remove only the link (rm -- \"${photos_dir}\"; the photos it points to stay untouched) and retry: an empty receiving directory will be created."
    fi
elif [ -e "${photos_dir}" ] && [ ! -d "${photos_dir}" ]; then
    photos_fail "${photos_dir} exists and is neither a directory nor a symlink to one; leaving it untouched. Move it away and retry."
fi

# Create required directories
mkdir -p \
  "${HOME}/.codex" \
  "${HOME}/.gemini" \
  "${HOME}/.claude" \
  "${HOME}/.agents" \
  "${HOME}/.config/gh" \
  "${HOME}/.pi" \
  "${HOME}/.cursor" \
  "${HOME}/.config/gcloud" \
  "${HOME}/.local/share/devin" \
  "${HOME}/.config/devin" \
  "${HOME}/.config/cursor" \
  "${HOME}/.local/share/cursor-agent" \
  "${HOME}/.local/share/agent-workspace/resonite/photos" \
  "${HOME}/.local/share/agent-workspace/resonite/managed"

# Create required files
touch \
  "${HOME}/.claude.json"

# XRift 認証ディレクトリの準備（#1203）。devcontainer.json のマウント元
# ~/.agent-workspace-xrift-mount は管理リンクで、参照先は ~/.xrift（正常）と
# ~/.agent-workspace-xrift-fallback（異常）の 2 つの絶対パスだけを使う。
# ~/.xrift が通常ファイル・symlink（切れたリンク・実ディレクトリ向けリンクを含む）の
# 場合は、たどらず・上書きせず、空の 0500 の fallback へ振り替える。fallback は
# 所有者に書込権が無いため、コンテナ内のログインが認証情報をそこへ保存しない。
# 補助パス（管理リンク・fallback）の衝突は上書きせず、理由と復旧の案内を stderr に
# 出して非 0 で止める。固定 mount が未知の参照先を開かないようにするためである。
# 既存の実ディレクトリ ~/.xrift の内容・モードは変えない。
xrift_dir="${HOME}/.xrift"
xrift_mount="${HOME}/.agent-workspace-xrift-mount"
xrift_fallback="${HOME}/.agent-workspace-xrift-fallback"
xrift_target=""

xrift_rebuild_hint='Fix the host path, then retry with "Dev Containers: Rebuild Container" (or: bash .devcontainer/initialize.bash).'

xrift_warn() {
    printf '[initialize-xrift] WARNING: %s\n' "$1" >&2
    printf '[initialize-xrift] %s\n' "${xrift_rebuild_hint}" >&2
}

xrift_fail() {
    printf '[initialize-xrift] ERROR: %s\n' "$1" >&2
    printf '[initialize-xrift] %s\n' "${xrift_rebuild_hint}" >&2
    exit 1
}

# ~/.xrift は symlink をたどらずに分類する（-L を先に判定する）。
if [ -L "${xrift_dir}" ]; then
    xrift_warn "${xrift_dir} is a symlink; leaving it and its target untouched and mounting the read-only fallback instead."
    xrift_target="${xrift_fallback}"
elif [ -d "${xrift_dir}" ]; then
    xrift_target="${xrift_dir}"
elif [ -e "${xrift_dir}" ]; then
    xrift_warn "${xrift_dir} is not a directory; leaving it untouched and mounting the read-only fallback instead."
    xrift_target="${xrift_fallback}"
elif mkdir -m 0700 -- "${xrift_dir}"; then
    xrift_target="${xrift_dir}"
else
    xrift_warn "Failed to create ${xrift_dir}; mounting the read-only fallback instead."
    xrift_target="${xrift_fallback}"
fi

# fallback は空・0500 の実ディレクトリだけを使う。既存の内容・モードは変えない。
if [ "${xrift_target}" = "${xrift_fallback}" ]; then
    if [ -L "${xrift_fallback}" ]; then
        xrift_fail "${xrift_fallback} is a symlink; refusing to mount it. Remove the link (its target stays untouched) and retry."
    elif [ -e "${xrift_fallback}" ] && [ ! -d "${xrift_fallback}" ]; then
        xrift_fail "${xrift_fallback} exists and is not a directory; refusing to mount it. Remove the conflicting path and retry."
    elif [ -d "${xrift_fallback}" ]; then
        # 空かどうかは名前の出力でなくエントリの有無で判定する（改行だけのバイトの
        # 名前のファイルでも空と誤判定しない）。読めないディレクトリは find が失敗する。
        if ! xrift_probe="$(find "${xrift_fallback}" -mindepth 1 -maxdepth 1 -printf 'x' -quit 2>/dev/null)"; then
            xrift_fail "Cannot inspect ${xrift_fallback}; refusing to mount it. Check its ownership and permissions and retry."
        elif [ -n "${xrift_probe}" ]; then
            xrift_fail "${xrift_fallback} is not empty; refusing to mount it. Empty it (keeping mode 0500) or remove it and retry."
        elif [ "$(stat -c '%a' -- "${xrift_fallback}" 2>/dev/null)" != "500" ]; then
            xrift_fail "${xrift_fallback} does not have mode 0500; refusing to mount it. Fix its mode or remove it and retry."
        fi
    elif ! mkdir -m 0500 -- "${xrift_fallback}"; then
        xrift_fail "Failed to create ${xrift_fallback}."
    fi
fi

# 管理リンクは既知の 2 つの絶対パスの間だけ切り替える。一時リンクの rename（mv -T）で
# 置き換え、中途半端な参照先を残さない。未知の参照先・リンク以外の実体は上書きせず、
# 非 0 で止める。
if [ -L "${xrift_mount}" ]; then
    # 参照先は末尾の改行も含めてそのまま比較する。$(...) は末尾の改行を全て失うため、
    # readlink -n の出力に印を付けて受け取り、印だけを取り除く。
    if ! xrift_current="$(readlink -n -- "${xrift_mount}" && printf x)"; then
        xrift_fail "Cannot read the managed link ${xrift_mount}; refusing to continue with an unverified mount source."
    fi
    xrift_current="${xrift_current%x}"
    if [ "${xrift_current}" != "${xrift_dir}" ] && [ "${xrift_current}" != "${xrift_fallback}" ]; then
        xrift_fail "${xrift_mount} points to an unmanaged destination; leaving it untouched. Remove the link or point it to ${xrift_dir} or ${xrift_fallback}, then retry."
    fi
    if [ "${xrift_current}" != "${xrift_target}" ]; then
        xrift_tmp="${xrift_mount}.tmp.$$"
        if ! ln -s -- "${xrift_target}" "${xrift_tmp}"; then
            xrift_fail "Failed to prepare switching ${xrift_mount} to ${xrift_target}."
        fi
        if ! mv -T -- "${xrift_tmp}" "${xrift_mount}"; then
            rm -f -- "${xrift_tmp}"
            xrift_fail "Failed to switch ${xrift_mount} to ${xrift_target}."
        fi
    fi
elif [ -e "${xrift_mount}" ]; then
    xrift_fail "${xrift_mount} exists and is not a symlink; leaving it untouched. Remove the conflicting path and retry."
elif ! ln -s -- "${xrift_target}" "${xrift_mount}"; then
    xrift_fail "Failed to create the managed link ${xrift_mount}."
fi

# 最終的な管理リンクが、選んだ実ディレクトリへ解決することを確かめる。
# 参照先は末尾の改行も含めてそのまま比較する（readlink の失敗は印だけの出力になり不一致）。
if [ "$(readlink -n -- "${xrift_mount}" 2>/dev/null; printf x)" != "${xrift_target}x" ] || [ ! -d "${xrift_mount}" ]; then
    xrift_fail "${xrift_mount} does not resolve to the expected real directory ${xrift_target}."
fi
