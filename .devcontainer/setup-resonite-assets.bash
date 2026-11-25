#!/bin/bash
# Resonite の写真の受け口と managed DLL を WSL ホストに配置する（#1376）。
#
# WSL ホストの通常ユーザー（Docker daemon と同じ WSL）が、対象のコンテナを停止してから
# 明示的に実行する。コンテナの中・initialize.bash からは呼ばない。
#
#   bash .devcontainer/setup-resonite-assets.bash photos  <写真フォルダの WSL 絶対パス>
#   bash .devcontainer/setup-resonite-assets.bash managed <FrooxEngine.dll のあるディレクトリの WSL 絶対パス>
#
# 受け口は devcontainer.json が読み取り専用で bind する固定のディレクトリだけを扱う。
# 既存のリンク・ファイル・ディレクトリ・mount は変更せずに止まり、sudo・mount/umount・
# 探索・ダウンロード・コンテナの停止や再構築はしない。手順は README の
# 「配置スクリプト（#1376）」を参照。
set -euo pipefail

base="${HOME}/.local/share/agent-workspace/resonite"

fail() {
    printf '[setup-resonite-assets] ERROR: %s\n' "$1" >&2
    exit 1
}

usage() {
    printf 'usage: %s photos <photos_source_dir>\n       %s managed <dll_source_dir>\n' "$0" "$0" >&2
    exit 2
}

# realpath の結果を末尾の改行も含めて返す。$(...) は末尾の改行を全て落とすので、
# 出力に印を付けて受け取り、印と realpath が足した最後の改行だけを取り除く。
# 結果は変数 REPLY に入れる（呼び出し側で $(...) を使わないため）。
real_path() {
    local out
    out="$(realpath "$1" -- "$2" && printf x)" || return 1
    out="${out%x}"
    REPLY="${out%$'\n'}"
}

# 引数が、一覧・探索できるディレクトリの絶対パスであることを確かめ、実パスを REPLY に入れる。
source_dir() {
    case "$1" in
        /*) ;;
        *) fail "'$1' is not an absolute path; pass the WSL absolute path (for example /mnt/c/...)." ;;
    esac
    if [ ! -d "$1" ] || [ ! -r "$1" ] || [ ! -x "$1" ]; then
        fail "'$1' is not a directory you can list; check the path and that the Windows drive is mounted in WSL."
    fi
    real_path -e "$1" || fail "Cannot resolve '$1'."
}

# 受け口が mount point なら止まる（旧方式の bind）。解除はしない。
refuse_mountpoint() {
    if mountpoint -q -- "$1"; then
        fail "$1 is a mount point (an old bind?); leaving it untouched. Check it with: findmnt --mountpoint \"$1\". Unmount it yourself only if it is the bind you set up, then retry."
    fi
}

rebuild_hint() {
    printf '[setup-resonite-assets] Next: run "Dev Containers: Rebuild Container" for the stopped container.\n'
}

setup_photos() {
    local src_real recv="${base}/photos" parent_real recv_pos removed=0
    source_dir "$1"
    src_real="$REPLY"

    # 既存の symlink は循環の検査より先に判定する。同じ実ディレクトリなら何も変えない。
    if [ -L "$recv" ]; then
        if [ -d "$recv" ] && real_path -e "$recv" && [ "$REPLY" = "$src_real" ]; then
            printf '[setup-resonite-assets] %s already links to %s; nothing changed.\n' "$recv" "$src_real"
            rebuild_hint
            return 0
        fi
        fail "$recv is a symlink to another place or a broken link; leaving it and its target untouched. Remove only the link (rm -- \"$recv\") if you want to replace it, then retry."
    fi

    # 新しく作る経路: リンクを置く位置を、何も作らずに求めて循環を検査する。
    real_path -m "${base}" || fail "Cannot resolve ${base}."
    parent_real="$REPLY"
    recv_pos="${parent_real%/}/photos"
    if [ "$src_real" = "$recv_pos" ] || [[ "$src_real" == "$recv_pos"/* ]] \
        || [ "$src_real" = / ] || [[ "$recv_pos" == "$src_real"/* ]]; then
        fail "'$1' is the receiving directory itself, inside it, or one of its ancestors; refusing to create a looping or over-broad link."
    fi

    if [ -d "$recv" ]; then
        refuse_mountpoint "$recv"
        rmdir -- "$recv" 2>/dev/null || fail "$recv is not empty; leaving it untouched. Check and move its contents away yourself, then retry."
        removed=1
    elif [ -e "$recv" ]; then
        fail "$recv exists and is not a directory; leaving it untouched."
    else
        mkdir -p -- "${base}"
    fi

    if ! ln -sT -- "$src_real" "$recv"; then
        if [ "$removed" = 1 ]; then
            mkdir -- "$recv" || true
        fi
        fail "Failed to create the link $recv."
    fi
    if [ ! -d "$recv" ] || ! real_path -e "$recv" || [ "$REPLY" != "$src_real" ]; then
        fail "$recv does not resolve to $src_real after linking."
    fi
    printf '[setup-resonite-assets] Linked %s -> %s\n' "$recv" "$src_real"
    rebuild_hint
}

tmp=""
cleanup_tmp() {
    # この実行が mktemp -d で作った一時領域だけを消す。
    if [ -n "$tmp" ]; then
        rm -rf -- "${tmp:?}"
    fi
}

setup_managed() {
    local src_real recv="${base}/managed" recv_real dll
    local -a dlls
    source_dir "$1"
    src_real="$REPLY"

    real_path -m "$recv" || fail "Cannot resolve $recv."
    recv_real="$REPLY"
    if [ "$src_real" = "$recv_real" ] || [[ "$src_real" == "$recv_real"/* ]]; then
        fail "'$1' is the receiving directory or inside it; pass the directory of your Resonite installation."
    fi
    if [ -L "$src_real/FrooxEngine.dll" ] || [ ! -f "$src_real/FrooxEngine.dll" ]; then
        fail "'$1' has no regular file FrooxEngine.dll directly under it; pass the directory that contains FrooxEngine.dll."
    fi

    shopt -s nullglob
    dlls=("$src_real"/*.dll)
    shopt -u nullglob
    for dll in "${dlls[@]}"; do
        if [ -L "$dll" ] || [ ! -f "$dll" ]; then
            fail "$dll is not a regular file; nothing was copied."
        fi
    done

    # 受け口: symlink を先に判定する（切れたリンクは -e で存在しないと見えるため）。
    if [ -L "$recv" ]; then
        fail "$recv is a symlink; leaving it and its target untouched."
    elif [ -d "$recv" ]; then
        refuse_mountpoint "$recv"
        if [ -n "$(find "$recv" -mindepth 1 -maxdepth 1 -printf x -quit)" ]; then
            fail "$recv is not empty; leaving it untouched. Move the old DLL set away yourself, then retry."
        fi
    elif [ -e "$recv" ]; then
        fail "$recv exists and is not a directory; leaving it untouched."
    fi

    mkdir -p -- "${base}"
    trap cleanup_tmp EXIT
    tmp="$(mktemp -d -- "${base}/.managed.tmp.XXXXXX")"
    cp -- "${dlls[@]}" "$tmp/"
    chmod 0755 -- "$tmp"
    chmod 0644 -- "$tmp"/*.dll
    # rename で一括公開する。未作成か空のディレクトリだけを置き換え、非空なら失敗する。
    mv -T -- "$tmp" "$recv"
    tmp=""
    if [ -L "$recv/FrooxEngine.dll" ] || [ ! -f "$recv/FrooxEngine.dll" ]; then
        fail "$recv/FrooxEngine.dll is missing after placing the DLLs."
    fi
    printf '[setup-resonite-assets] Placed %d DLL(s) from %s in %s\n' "${#dlls[@]}" "$src_real" "$recv"
    rebuild_hint
}

[ $# -eq 2 ] || usage
case "$1" in
    photos) setup_photos "$2" ;;
    managed) setup_managed "$2" ;;
    *) usage ;;
esac
