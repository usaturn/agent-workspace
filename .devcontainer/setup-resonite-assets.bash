#!/bin/bash
# Resonite の写真と managed DLL の受け口を、Windows 側のフォルダへの symlink にする（#1376・#1403）。
#
# WSL ホストの通常ユーザー（Docker daemon と同じ WSL）が実行する。コンテナの中では実行しない。
#
#   bash .devcontainer/setup-resonite-assets.bash auto
#       initialize.bash が呼ぶ。未設定の受け口だけ、明示設定 → 速い探索 → 初回の全ドライブ探索の
#       順に探し、一意に決まればリンクする。決まらなければ空の受け口を用意して続ける。
#   bash .devcontainer/setup-resonite-assets.bash photos  <写真フォルダの WSL 絶対パス>
#   bash .devcontainer/setup-resonite-assets.bash managed <FrooxEngine.dll のあるディレクトリの WSL 絶対パス>
#       受け口を指定したフォルダへの symlink にする（対象のコンテナを停止してから実行する）。
#   bash .devcontainer/setup-resonite-assets.bash set <photos|managed> <WSL 絶対パス|off|auto>
#       明示設定（assets.conf）を書き換えるだけ。既存のリンクは変えない。
#   bash .devcontainer/setup-resonite-assets.bash rescan <photos|managed>
#       全ドライブ探索で採用できなかった記録を消すだけ。
#
# 既存のリンク・非空のディレクトリ・mount とリンク先の中身は変えない。sudo・mount/umount・
# コピー・ダウンロード・コンテナの停止や再構築はしない。手順は README の
# 「Resonite 資材の読み取り専用 mount（#1194）」を参照。
set -euo pipefail

base="${HOME}/.local/share/agent-workspace/resonite"
conf="${base}/assets.conf"
self="${BASH_SOURCE[0]}"
# 探索全体（子プロセス discover）の上限（秒）。Issue #1403 の推奨値。
scan_limit=60
# PowerShell の呼び出しの上限（秒）。全探索の時間を残すため短くする。
ps_limit=20
kinds=(photos managed)

interop=0
win_pictures=()
win_onedrive=()
win_profile=()
win_steam=()
win_drives=()
libs=()
protected=()
cands=()
cand_ids=()
full_kinds=()
LINK_ERR=""
LINK_SAME=0

log() { printf '[setup-resonite-assets] %s\n' "$1" >&2; }
warn() { printf '[setup-resonite-assets] WARNING: %s\n' "$1" >&2; }
err() { printf '[setup-resonite-assets] ERROR: %s\n' "$1" >&2; }
fail() {
    err "$1"
    exit 1
}

usage() {
    printf 'usage: %s auto\n       %s photos <photos_source_dir>\n       %s managed <dll_source_dir>\n       %s set <photos|managed> <absolute_path|off|auto>\n       %s rescan <photos|managed>\n' \
        "$0" "$0" "$0" "$0" "$0" >&2
    exit 2
}

check_kind() {
    case "$1" in
        photos | managed) ;;
        *) usage ;;
    esac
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

same_dir() {
    local first
    real_path -e "$1" || return 1
    first="$REPLY"
    real_path -e "$2" || return 1
    [ "$REPLY" = "$first" ]
}

# 手動の引数が、一覧・探索できるディレクトリの絶対パスであることを確かめ、実パスを REPLY に入れる。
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

# --- 明示設定（assets.conf）---------------------------------------------------
# 1 行 1 件の photos=<値>・managed=<値>。source せず 1 行ずつ読む。値は REPLY に入れる（無ければ空）。
conf_get() {
    local line key
    REPLY=""
    if [ ! -f "$conf" ]; then
        return 0
    fi
    while IFS= read -r line || [ -n "$line" ]; do
        if [ -z "$line" ] || [ "${line:0:1}" = "#" ]; then
            continue
        fi
        key="${line%%=*}"
        if [ "$key" = "$line" ]; then
            warn "Ignoring a line without '=' in ${conf}."
        elif [ "$key" = "$1" ]; then
            REPLY="${line#*=}"
        elif [ "$key" != photos ] && [ "$key" != managed ]; then
            warn "Ignoring the unknown key '${key}' in ${conf}."
        fi
    done < "$conf"
    return 0
}

# kind の行を value に置き換える（value が空なら行を消す）。一時ファイルに書いてから mv で置き換える。
conf_set() {
    local kind="$1" value="$2" tmpf line key
    mkdir -p -- "$base"
    tmpf="$(mktemp -- "${base}/.assets.conf.XXXXXX")"
    if ! {
        if [ -f "$conf" ]; then
            while IFS= read -r line || [ -n "$line" ]; do
                key="${line%%=*}"
                if [ "$key" != "$line" ] && [ "$key" = "$kind" ]; then
                    continue
                fi
                printf '%s\n' "$line"
            done < "$conf"
        fi
        if [ -n "$value" ]; then
            printf '%s=%s\n' "$kind" "$value"
        fi
    } > "$tmpf" || ! mv -f -- "$tmpf" "$conf"; then
        rm -f -- "$tmpf"
        fail "Failed to save ${conf}."
    fi
}

# --- 探索の記録（<kind>.full-scan）--------------------------------------------
record_scan() {
    local kind="$1" reason="$2" file="${base}/$1.full-scan" tmpf=""
    if mkdir -p -- "$base" && tmpf="$(mktemp -- "${file}.XXXXXX")" &&
        printf '%s %s\n' "$reason" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$tmpf" &&
        mv -f -- "$tmpf" "$file"; then
        return 0
    fi
    if [ -n "$tmpf" ]; then
        rm -f -- "$tmpf"
    fi
    warn "Could not save ${file}; the full-drive search for ${kind} will run again next time."
}

# --- 公開範囲 -------------------------------------------------------------------
# 実パス $1 が、ドライブ・ユーザー・ピクチャ・OneDrive・Steam ライブラリなど、資材専用ではない
# 広いフォルダなら 0 を返す。パスの形と、PowerShell から得た起点（protected）で判定する。
is_protected() {
    local p="$1" o hit=1
    local shape='^/mnt/[^/]+(/Users(/[^/]+(/Pictures|/OneDrive(/[^/]+)?)?)?)?$'
    shopt -s nocasematch
    if [[ "$p" =~ $shape ]] || [[ "$p" == */steamapps ]] || [[ "$p" == */steamapps/common ]]; then
        hit=0
    fi
    shopt -u nocasematch
    if [ "$hit" = 0 ] || [ -d "$p/steamapps" ]; then
        return 0
    fi
    for o in "${protected[@]}"; do
        if [ "$p" = "$o" ]; then
            return 0
        fi
    done
    return 1
}

# --- リンク配置（写真・managed・手動・auto で共有）------------------------------
# 受け口 $base/$1 を実パス $2 への symlink にする。成功は 0（同じリンクが既にあれば LINK_SAME=1）、
# 変えずに失敗は 1、空の受け口に戻せなかったときは 2。理由は LINK_ERR に入れる。
link_receiver() {
    local kind="$1" src="$2" recv="${base}/$1" parent_real recv_pos removed=0
    LINK_ERR=""
    LINK_SAME=0
    if [ -L "$recv" ]; then
        if [ -d "$recv" ] && real_path -e "$recv" && [ "$REPLY" = "$src" ]; then
            LINK_SAME=1
            rm -f -- "${base}/${kind}.full-scan"
            return 0
        fi
        LINK_ERR="${recv} is a symlink to another place or a broken link; leaving it and its target untouched. Remove only the link (rm -- \"${recv}\") if you want to replace it, then retry."
        return 1
    fi

    # リンクを置く位置を、何も作らずに求めて循環を検査する。
    if ! real_path -m "$base"; then
        LINK_ERR="Cannot resolve ${base}."
        return 1
    fi
    parent_real="$REPLY"
    recv_pos="${parent_real%/}/${kind}"
    if [ "$src" = "$recv_pos" ] || [[ "$src" == "$recv_pos"/* ]] ||
        [ "$src" = / ] || [[ "$recv_pos" == "$src"/* ]]; then
        LINK_ERR="'${src}' is the receiving directory itself, inside it, or one of its ancestors; refusing to create a looping or over-broad link."
        return 1
    fi
    if is_protected "$src"; then
        LINK_ERR="'${src}' is a whole drive, user, Pictures, OneDrive or Steam folder; refusing to expose all of it. Create a subfolder only for ${kind} (for example .../Pictures/Resonite) and pass that instead."
        return 1
    fi
    if [ "$kind" = managed ] && { [ -L "${src}/FrooxEngine.dll" ] || [ ! -f "${src}/FrooxEngine.dll" ]; }; then
        LINK_ERR="'${src}' has no regular file FrooxEngine.dll directly under it; pass the directory that contains FrooxEngine.dll."
        return 1
    fi

    if [ -d "$recv" ]; then
        if mountpoint -q -- "$recv"; then
            LINK_ERR="${recv} is a mount point (an old bind?); leaving it untouched. Check it with: findmnt --mountpoint \"${recv}\". Unmount it yourself only if it is the bind you set up, then retry."
            return 1
        fi
        if ! rmdir -- "$recv" 2> /dev/null; then
            LINK_ERR="${recv} is not empty; leaving it untouched. Check and move its contents out of ${base} yourself, then retry."
            return 1
        fi
        removed=1
    elif [ -e "$recv" ]; then
        LINK_ERR="${recv} exists and is not a directory; leaving it untouched."
        return 1
    elif ! mkdir -p -- "$base"; then
        LINK_ERR="Failed to create ${base}."
        return 2
    fi

    if ! ln -sT -- "$src" "$recv"; then
        LINK_ERR="Failed to create the link ${recv}."
        if [ "$removed" = 1 ] && ! mkdir -- "$recv"; then
            return 2
        fi
        return 1
    fi
    if [ ! -d "$recv" ] || ! real_path -e "$recv" || [ "$REPLY" != "$src" ]; then
        LINK_ERR="${recv} does not resolve to ${src} after linking; removed the new link."
        rm -f -- "$recv"
        if ! mkdir -- "$recv"; then
            return 2
        fi
        return 1
    fi
    rm -f -- "${base}/${kind}.full-scan"
    return 0
}

# --- Windows の値（子プロセス discover の中でだけ呼ぶ）----------------------------
# ASCII だけで書き、-EncodedCommand で渡す（.ps1 を実行しないので実行ポリシーに左右されない）。
# 値の取得だけをさせ、ファイルの列挙など長い処理はさせない（打ち切っても Windows 側に残さない）。
ps_script='$ErrorActionPreference = "SilentlyContinue"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
function Out-Kv($k, $v) { if ($v) { [Console]::Out.Write($k + "`t" + $v + "`n") } }
Out-Kv "pictures" ([Environment]::GetFolderPath("MyPictures"))
Out-Kv "onedrive" $env:OneDrive
Out-Kv "profile" $env:USERPROFILE
Out-Kv "steam" (Get-ItemProperty -Path "HKCU:\Software\Valve\Steam").SteamPath
Out-Kv "steam" (Get-ItemProperty -Path "HKLM:\SOFTWARE\WOW6432Node\Valve\Steam").InstallPath
Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object { Out-Kv "drive" ($_.DeviceID + "\") }
[Console]::Out.Write("done`n")
[Console]::Out.Flush()'

# PowerShell から起点を得て、wslpath で WSL のパスへ直す。done まで受け取れたときだけ interop=1。
# PowerShell は PATH のものを使い、PATH に無いときだけ Windows 標準の配置を見る（#1413）。
win_values() {
    local ps enc out line tag value wsl ok=0
    local -a pictures=() onedrive=() profile=() steam=() drives=()
    interop=0
    if ! command -v wslpath > /dev/null 2>&1; then
        return 0
    fi
    if ! ps="$(command -v powershell.exe 2> /dev/null)"; then
        if ! ps="$(wslpath -u 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' 2> /dev/null)" \
            || [ -z "$ps" ] || [ ! -f "$ps" ] || [ ! -x "$ps" ]; then
            return 0
        fi
    fi
    enc="$(printf '%s' "$ps_script" | iconv -f UTF-8 -t UTF-16LE | base64 -w0)" || return 0
    out="$(timeout --kill-after=2 "$ps_limit" "$ps" -NoProfile -NonInteractive -EncodedCommand "$enc" < /dev/null 2> /dev/null)" || return 0
    while IFS= read -r line; do
        line="${line%$'\r'}"
        if [ "$line" = done ]; then
            ok=1
            continue
        fi
        tag="${line%%$'\t'*}"
        value="${line#*$'\t'}"
        if [ "$tag" = "$line" ] || [ -z "$value" ]; then
            continue
        fi
        if ! wsl="$(wslpath -u "$value" 2> /dev/null)" || [ -z "$wsl" ]; then
            warn "Could not convert the Windows path '${value}' (${tag}) to a WSL path; not using it."
            continue
        fi
        case "$tag" in
            pictures) pictures+=("$wsl") ;;
            onedrive) onedrive+=("$wsl") ;;
            profile) profile+=("$wsl") ;;
            steam) steam+=("$wsl") ;;
            drive) drives+=("$wsl") ;;
        esac
    done <<< "$out"
    if [ "$ok" = 1 ]; then
        interop=1
        win_pictures=("${pictures[@]}")
        win_onedrive=("${onedrive[@]}")
        win_profile=("${profile[@]}")
        win_steam=("${steam[@]}")
        win_drives=("${drives[@]}")
    fi
}

# Steam のインストール先と、libraryfolders.vdf の "path" 行のライブラリを libs に入れる。
# interop が無いときは既定のインストール先だけを使う。
steam_libraries() {
    local root vdf line p wsl
    local path_re='^[[:space:]]*"path"[[:space:]]+"(.*)"[[:space:]]*$'
    libs=()
    if [ "$interop" = 0 ]; then
        libs=("/mnt/c/Program Files (x86)/Steam")
        return 0
    fi
    for root in "${win_steam[@]}"; do
        libs+=("$root")
        vdf="${root}/steamapps/libraryfolders.vdf"
        if [ ! -f "$vdf" ]; then
            continue
        fi
        while IFS= read -r line || [ -n "$line" ]; do
            line="${line%$'\r'}"
            if [[ "$line" =~ $path_re ]]; then
                p="${BASH_REMATCH[1]}"
                p="${p//'\\'/'\'}"
                if wsl="$(wslpath -u "$p" 2> /dev/null)" && [ -n "$wsl" ]; then
                    libs+=("$wsl")
                fi
            fi
        done < "$vdf"
    done
}

# 公開範囲の確認に使う起点の実パスを protected に入れる。
collect_origins() {
    local d
    local -a raw=()
    protected=()
    for d in "${win_pictures[@]}" "${win_drives[@]}"; do
        raw+=("$d")
    done
    for d in "${win_onedrive[@]}" "${win_profile[@]}"; do
        raw+=("$d" "${d}/Pictures")
    done
    for d in "${libs[@]}"; do
        raw+=("$d" "${d}/steamapps" "${d}/steamapps/common")
    done
    for d in "${raw[@]}"; do
        if [ -d "$d" ] && real_path -e "$d"; then
            protected+=("$REPLY")
        fi
    done
}

# --- 候補 -------------------------------------------------------------------------
valid_source() {
    case "$2" in
        /*) ;;
        *) return 1 ;;
    esac
    if [ ! -d "$2" ] || [ ! -r "$2" ] || [ ! -x "$2" ]; then
        return 1
    fi
    if [ "$1" = managed ] && { [ -L "$2/FrooxEngine.dll" ] || [ ! -f "$2/FrooxEngine.dll" ]; }; then
        return 1
    fi
    return 0
}

# 検証に通った候補を、同じ実体（デバイスと inode）をまとめて cands に足す。
add_cand() {
    local kind="$1" p="$2" id c
    if ! valid_source "$kind" "$p" || ! real_path -e "$p"; then
        return 0
    fi
    p="$REPLY"
    if is_protected "$p"; then
        warn "Not using ${p} for ${kind}: it is a whole drive, user, Pictures, OneDrive or Steam folder. Create a subfolder only for ${kind} and set it with: bash .devcontainer/setup-resonite-assets.bash set ${kind} '<subfolder>'"
        return 0
    fi
    if ! id="$(stat -L -c '%d:%i' -- "$p" 2> /dev/null)"; then
        return 0
    fi
    for c in "${cand_ids[@]}"; do
        if [ "$c" = "$id" ]; then
            return 0
        fi
    done
    cand_ids+=("$id")
    cands+=("$p")
}

emit() { printf 'result\t%s\t%s\t%s\n' "$1" "$2" "${3-}"; }

# cands が 1 件なら found、複数なら ambiguous を出して 0 を返す。0 件なら 1 を返す。
pick() {
    local kind="$1" where="$2" c
    if [ "${#cands[@]}" -eq 1 ]; then
        emit "$kind" found "${cands[0]}"
        return 0
    fi
    if [ "${#cands[@]}" -gt 1 ]; then
        warn "Found more than one ${kind} folder in ${where}; not choosing one automatically:"
        for c in "${cands[@]}"; do
            printf '[setup-resonite-assets]   %s\n' "$c" >&2
        done
        warn "Choose one with: bash .devcontainer/setup-resonite-assets.bash set ${kind} '<path>', then run Dev Containers: Rebuild Container."
        emit "$kind" ambiguous
        return 0
    fi
    return 1
}

fast_search() {
    local d f
    if [ "$1" = photos ]; then
        for d in "${win_pictures[@]}"; do
            add_cand photos "${d}/Resonite"
        done
        for d in "${win_onedrive[@]}" "${win_profile[@]}"; do
            add_cand photos "${d}/Pictures/Resonite"
        done
        return 0
    fi
    for d in "${libs[@]}"; do
        d="${d}/steamapps/common/Resonite"
        if [ ! -d "$d" ]; then
            continue
        fi
        while IFS= read -r -d '' f; do
            add_cand managed "${f%/*}"
        done < <(find -P "$d" -xdev -maxdepth 4 -type f -name FrooxEngine.dll -print0 2> /dev/null)
    done
}

discover_kind() {
    local kind="$1" value
    conf_get "$kind"
    value="$REPLY"
    cands=()
    cand_ids=()
    if [ "$value" = off ]; then
        emit "$kind" off
        return 0
    fi
    if [ -n "$value" ]; then
        add_cand "$kind" "$value"
        if [ "${#cands[@]}" -eq 1 ]; then
            emit "$kind" found "${cands[0]}"
        else
            warn "The explicit setting ${kind}=${value} in ${conf} cannot be used (missing, unreadable, without FrooxEngine.dll, or a whole drive/user/Pictures/Steam folder); not searching elsewhere. Fix it with: bash .devcontainer/setup-resonite-assets.bash set ${kind} <path|off|auto>"
            emit "$kind" invalid
        fi
        return 0
    fi
    fast_search "$kind"
    if pick "$kind" "the known ${kind} folders"; then
        return 0
    fi
    # 全探索で選べなかった記録は全探索だけを止める（速い探索は毎回行う）。
    if [ -e "${base}/${kind}.full-scan" ]; then
        log "Not searching the fixed drives for ${kind}: an earlier full-drive search could not choose a folder. Set it with 'set ${kind} <path>' or search again with 'rescan ${kind}', then rebuild."
        emit "$kind" none
    elif [ "$interop" = 1 ] && [ "${#win_drives[@]}" -gt 0 ]; then
        full_kinds+=("$kind")
    else
        if [ "$interop" = 1 ]; then
            warn "Windows reported no fixed drive that WSL can use; the full-drive search for ${kind} was not done."
        fi
        emit "$kind" none
    fi
}

# 対象の資材をまとめて、固定ドライブごとに 1 回だけ find する。
full_scan() {
    local kind drive root f d n i skipped=0
    local -a hits=() photo_dirs=() dll_dirs=() dirs=() roots=()
    local -A seen=()
    # WSL から見えて一覧できるドライブだけを走査する。それ以外は診断に出す。
    for drive in "${win_drives[@]}"; do
        root="${drive%/}"
        if [ -n "$root" ] && [ -d "$root" ] && [ -r "$root" ] && [ -x "$root" ]; then
            roots+=("$root")
        else
            warn "The fixed drive ${drive} is not visible or not readable in WSL (not mounted?); it is not searched."
        fi
    done
    # 1 台も走査できなければ、全探索を始めていない扱いにする（full-start を出さないので記録されない）。
    if [ "${#roots[@]}" -eq 0 ]; then
        warn "No fixed drive could be searched; the full-drive search will be tried again next time."
        for kind in "${full_kinds[@]}"; do
            emit "$kind" none
        done
        return 0
    fi
    for kind in "${full_kinds[@]}"; do
        printf 'full-start\t%s\n' "$kind"
    done
    log "Searching the fixed drives once for: ${full_kinds[*]} (the whole search stops after ${scan_limit} seconds)."
    for root in "${roots[@]}"; do
        # 読めないフォルダがあっても、見つかった候補と終了コードの両方を返す。
        mapfile -d '' -t hits < <(
            rc=0
            find -P "$root" -xdev \( -path "${root}/Windows" -o -path "${root}/\$Recycle.Bin" -o -path "${root}/System Volume Information" \) -prune \
                -o -type f \( -name FrooxEngine.dll -o -iname 'Resonite_*.png' -o -iname 'Resonite_*.jpg' -o -iname 'Resonite_*.jpeg' -o -iname 'Resonite_*.webp' \) \
                -print0 2> /dev/null || rc=$?
            printf 'rc=%s\0' "$rc"
        )
        n=$((${#hits[@]} - 1))
        if [ "$n" -lt 0 ] || [ "${hits[$n]}" != rc=0 ]; then
            skipped=1
        fi
        for ((i = 0; i < n; i++)); do
            f="${hits[$i]}"
            if [ "${f##*/}" = FrooxEngine.dll ]; then
                dll_dirs+=("${f%/*}")
            else
                photo_dirs+=("${f%/*}")
            fi
        done
    done
    if [ "$skipped" = 1 ]; then
        warn "Some folders could not be read and were skipped; the result covers only what could be read."
    fi
    for kind in "${full_kinds[@]}"; do
        cands=()
        cand_ids=()
        seen=()
        if [ "$kind" = photos ]; then
            dirs=("${photo_dirs[@]}")
        else
            dirs=("${dll_dirs[@]}")
        fi
        for d in "${dirs[@]}"; do
            if [ -n "${seen["$d"]-}" ]; then
                continue
            fi
            seen["$d"]=1
            add_cand "$kind" "$d"
        done
        if ! pick "$kind" "the fixed drives"; then
            warn "No ${kind} folder was found on the fixed drives. Set it with: bash .devcontainer/setup-resonite-assets.bash set ${kind} '<path>'"
            emit "$kind" none
        fi
    done
}

# 子プロセス: 受け口を変えずに探索だけを行い、結果を標準出力の行で返す。
#   origin<TAB>実パス / full-start<TAB>kind / result<TAB>kind<TAB>状態<TAB>実パス / origins<TAB>ok|unavailable
cmd_discover() {
    local origins_only=0 kind o
    if [ "${1-}" = --origins-only ]; then
        origins_only=1
        shift
    fi
    win_values
    steam_libraries
    collect_origins
    for o in "${protected[@]}"; do
        printf 'origin\t%s\n' "$o"
    done
    if [ "$origins_only" = 1 ]; then
        if [ "$interop" = 1 ]; then
            printf 'origins\tok\n'
        else
            printf 'origins\tunavailable\n'
        fi
        return 0
    fi
    if [ "$interop" = 0 ]; then
        warn "Windows interop (powershell.exe) is not available; checking only the explicit settings and the default Steam folder."
    fi
    full_kinds=()
    for kind in "$@"; do
        check_kind "$kind"
        discover_kind "$kind"
    done
    if [ "${#full_kinds[@]}" -gt 0 ]; then
        full_scan
    fi
}

# --- auto ------------------------------------------------------------------------
ensure_empty() {
    if [ ! -d "${base}/$1" ] && ! mkdir -p -- "${base}/$1"; then
        fail "Failed to create the empty receiving directory ${base}/$1."
    fi
}

# 受け口を分類し、REPLY に target（自動設定の対象）か keep を入れる。使えない受け口なら理由を出して 1。
classify() {
    local kind="$1" recv="${base}/$1" link probe value
    if [ -L "$recv" ]; then
        if [ ! -d "$recv" ]; then
            # 参照先は末尾の改行も含めて表示する。
            if link="$(readlink -n -- "$recv" && printf x)"; then
                link="${link%x}"
            else
                link="(unreadable)"
            fi
            err "${recv} is a symlink to '${link}', which does not resolve to a directory; leaving the link and its target untouched. Check that the Windows drive is mounted in WSL, that the folder exists, and that you can access it. To stop using it: stop the container, run 'bash .devcontainer/setup-resonite-assets.bash set ${kind} off', remove only the link (rm -- \"${recv}\"), and rebuild."
            return 1
        fi
        if [ "$kind" = managed ] && { [ -L "${recv}/FrooxEngine.dll" ] || [ ! -f "${recv}/FrooxEngine.dll" ]; }; then
            warn "${recv} links to a folder without the regular file FrooxEngine.dll; keeping it. Flux check/build will report the missing library."
        fi
        conf_get "$kind"
        value="$REPLY"
        if [ -n "$value" ] && [ "$value" != off ] && ! same_dir "$value" "$recv"; then
            warn "${recv} links to a different folder than ${kind}=${value} in ${conf}; keeping the link. To switch: stop the container, remove only the link, and rebuild."
        fi
        rm -f -- "${base}/${kind}.full-scan"
        REPLY=keep
        return 0
    fi
    if [ -d "$recv" ]; then
        if mountpoint -q -- "$recv"; then
            REPLY=keep
            return 0
        fi
        if ! probe="$(find "$recv" -mindepth 1 -maxdepth 1 -printf x -quit 2> /dev/null)"; then
            err "Cannot inspect ${recv}; leaving it untouched. Check its ownership and permissions and retry."
            return 1
        fi
        if [ -n "$probe" ]; then
            if [ "$kind" = managed ]; then
                warn "${recv} is a real folder with files (the old copied DLL set?); keeping it. To link it to your Resonite installation instead: stop the container, move the folder out of ${base}, and rebuild."
            fi
            REPLY=keep
            return 0
        fi
        REPLY=target
        return 0
    fi
    if [ -e "$recv" ]; then
        err "${recv} exists and is neither a directory nor a symlink to one; leaving it untouched. Move it away and retry."
        return 1
    fi
    REPLY=target
}

apply_result() {
    local kind="$1" rc="$2" st="$3" path="$4" full="$5" lrc=0
    case "$st" in
        found)
            link_receiver "$kind" "$path" || lrc=$?
            case "$lrc" in
                0) log "Linked ${base}/${kind} -> ${path}" ;;
                1)
                    warn "${LINK_ERR} Leaving ${base}/${kind} empty."
                    ensure_empty "$kind"
                    ;;
                *) fail "${LINK_ERR} Could not restore the empty receiving directory ${base}/${kind}." ;;
            esac
            ;;
        none | ambiguous)
            if [ "$full" = 1 ]; then
                if [ "$st" = none ]; then
                    record_scan "$kind" not_found
                else
                    record_scan "$kind" ambiguous
                fi
            fi
            ensure_empty "$kind"
            ;;
        off | invalid) ensure_empty "$kind" ;;
        "")
            if [ "$rc" = 124 ] || [ "$rc" = 137 ]; then
                if [ "$full" = 1 ]; then
                    warn "The full-drive search for ${kind} did not finish within ${scan_limit} seconds; not choosing anything. It will not run again until: bash .devcontainer/setup-resonite-assets.bash rescan ${kind}"
                    record_scan "$kind" timeout
                else
                    warn "The search for ${kind} did not finish within ${scan_limit} seconds; not choosing anything. It will be tried again next time."
                fi
            else
                warn "The search for ${kind} stopped with exit code ${rc} before giving a result; not choosing anything. It will be tried again next time."
            fi
            ensure_empty "$kind"
            ;;
        *)
            warn "Unexpected search result '${st}' for ${kind}; not choosing anything."
            ensure_empty "$kind"
            ;;
    esac
}

cmd_auto() {
    local kind bad=0 out rc=0 tag a b c
    local -a want=()
    local -A target=() state=() found=() started=()
    for kind in "${kinds[@]}"; do
        if classify "$kind"; then
            target["$kind"]="$REPLY"
        else
            bad=1
        fi
    done
    if [ "$bad" = 1 ]; then
        exit 1
    fi
    for kind in "${kinds[@]}"; do
        if [ "${target["$kind"]}" != target ]; then
            continue
        fi
        conf_get "$kind"
        if [ "$REPLY" = off ]; then
            log "Automatic setup of ${kind} is off in ${conf}; leaving ${base}/${kind} empty."
            ensure_empty "$kind"
        else
            want+=("$kind")
        fi
    done
    if [ "${#want[@]}" -eq 0 ]; then
        return 0
    fi
    out="$(timeout --kill-after=5 "$scan_limit" bash "$self" discover "${want[@]}")" || rc=$?
    protected=()
    while IFS=$'\t' read -r tag a b c; do
        case "$tag" in
            origin) protected+=("$a") ;;
            full-start) started["$a"]=1 ;;
            result)
                state["$a"]="$b"
                found["$a"]="$c"
                ;;
        esac
    done <<< "$out"
    for kind in "${want[@]}"; do
        apply_result "$kind" "$rc" "${state["$kind"]-}" "${found["$kind"]-}" "${started["$kind"]-}"
    done
}

# --- 手動の操作 ------------------------------------------------------------------
# 手動の photos・managed でも、PowerShell の起点で公開範囲を確かめる。得られなければ警告する。
load_origins() {
    local out tag value status=""
    protected=()
    out="$(timeout --kill-after=5 "$scan_limit" bash "$self" discover --origins-only)" || out=""
    while IFS=$'\t' read -r tag value; do
        case "$tag" in
            origin) protected+=("$value") ;;
            origins) status="$value" ;;
        esac
    done <<< "$out"
    if [ "$status" != ok ]; then
        warn "Could not ask Windows for the Pictures, OneDrive and Steam folders; only the path-shape check guards against linking a whole folder."
    fi
}

cmd_link() {
    local kind="$1" src rc=0
    source_dir "$2"
    src="$REPLY"
    load_origins
    link_receiver "$kind" "$src" || rc=$?
    if [ "$rc" != 0 ]; then
        fail "$LINK_ERR"
    fi
    if [ "$LINK_SAME" = 1 ]; then
        log "${base}/${kind} already links to ${src}; nothing changed."
    else
        log "Linked ${base}/${kind} -> ${src}"
    fi
    log 'Next: run "Dev Containers: Rebuild Container" for the stopped container.'
}

cmd_set() {
    local kind="$1" value="$2"
    check_kind "$kind"
    case "$value" in
        *$'\n'*) fail "The value must not contain a newline." ;;
        off) ;;
        auto) value="" ;;
        /*) ;;
        *) fail "'${value}' is not an absolute WSL path, off, or auto." ;;
    esac
    conf_set "$kind" "$value"
    log "Saved ${kind}=${value:-auto} in ${conf}. It applies when ${base}/${kind} is empty, at the next Dev Containers: Rebuild Container; an existing link is not changed."
}

cmd_rescan() {
    check_kind "$1"
    if ! rm -f -- "${base}/$1.full-scan"; then
        fail "Failed to remove ${base}/$1.full-scan."
    fi
    log "The next Dev Containers: Rebuild Container searches for $1 again when ${base}/$1 is empty."
}

[ $# -ge 1 ] || usage
case "$1" in
    auto)
        [ $# -eq 1 ] || usage
        cmd_auto
        ;;
    discover)
        shift
        cmd_discover "$@"
        ;;
    photos | managed)
        [ $# -eq 2 ] || usage
        cmd_link "$1" "$2"
        ;;
    set)
        [ $# -eq 3 ] || usage
        cmd_set "$2" "$3"
        ;;
    rescan)
        [ $# -eq 2 ] || usage
        cmd_rescan "$2"
        ;;
    *) usage ;;
esac
