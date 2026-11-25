#!/bin/bash

set -u
set -o pipefail

# ResoLoop を更新するときは、その版の src/RLoop.Flux/FluxCompatibility.cs の
# SupportedSeries に Flux-SDK の版を合わせる。
readonly RESOLOOP_VERSION=0.2.0
readonly FLUX_SDK_VERSION=1.9.0
readonly BLENDER_PACKAGES=(blender python3-numpy libegl1 libgl1)
readonly BIN_DIR=/usr/local/bin

log() {
    printf '[resoloop-toolchain] %s\n' "$@"
}

warn() {
    log "WARN: $*" >&2
}

case "$#:${1-}" in
    0:) check_only=0 ;;
    1:--check) check_only=1 ;;
    *)
        printf 'usage: install-resoloop-toolchain.bash [--check]\n' >&2
        exit 2
        ;;
esac
readonly check_only

if (( EUID == 0 )); then
    log 'ERROR: run without sudo; the script uses sudo only for apt, dpkg --configure -a and the wrappers in /usr/local/bin' >&2
    exit 2
fi

readonly TOOLS_DIR="${HOME}/.dotnet/tools"
exec </dev/null
export DOTNET_NOLOGO=1 DOTNET_CLI_TELEMETRY_OPTOUT=1

log_lines() {
    local line
    while IFS= read -r line || [[ -n "$line" ]]; do
        log "$line"
    done
}

run_logged() {
    "$@" 2>&1 | log_lines
}

check_dotnet() {
    local list line sdk has_2xx=0 has_other_10=0
    if ! location="$(command -v dotnet)"; then
        reason='dotnet not found on PATH'
        return 1
    fi
    if ! list="$(dotnet --list-sdks 2>/dev/null)"; then
        reason='dotnet --list-sdks failed'
        return 1
    fi
    while IFS= read -r line; do
        [[ "$line" == *' '* ]] || continue
        sdk="${line%% *}"
        version="${version:+$version, }$sdk"
        case "$sdk" in
            10.0.2[0-9][0-9]) has_2xx=1 ;;
            10.0.2[0-9][0-9]-*) ;; # 同じ系列のプレビュー版は別系列に数えない
            10.0.*) has_other_10=1 ;;
        esac
    done <<< "$list"
    if (( ! has_2xx || ! has_other_10 )); then
        reason='requires a 10.0.2xx SDK and another 10.0 SDK'
        return 1
    fi
}

check_dotnet_runtime_11() {
    local list line
    location="$(command -v dotnet)" || location='dotnet not found on PATH'
    if ! list="$(dotnet --list-runtimes 2>/dev/null)"; then
        reason='dotnet --list-runtimes failed'
        return 1
    fi
    # Resonite 2026.11.24.1272 以降の managed DLL は .NET 11 を参照する（#1373）。
    # 一覧は版の昇順なので、最後に見つかった 11 の版を表示する。
    while IFS= read -r line; do
        if [[ "$line" == 'Microsoft.NETCore.App 11.'* ]]; then
            line="${line#Microsoft.NETCore.App }"
            version="${line%% *}"
        fi
    done <<< "$list"
    if [[ -z "$version" ]]; then
        reason='requires the .NET 11 runtime (Microsoft.NETCore.App 11.x); rebuild the Dev Container'
        return 1
    fi
}

dpkg_needs_recovery() {
    local audit
    # コマンド置換が末尾の改行を落としても、出力の有無を区別する。
    audit="$(dpkg --audit 2>/dev/null && printf '.')" || return 0
    [[ "$audit" != . ]]
}

install_blender() {
    if ! run_logged sudo apt-get update; then
        reason='apt-get update failed'
        return 1
    fi
    if ! run_logged sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --download-only "${BLENDER_PACKAGES[@]}"; then
        reason='apt-get install --download-only failed'
        return 1
    fi
    if run_logged sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "${BLENDER_PACKAGES[@]}"; then
        return 0
    fi

    reason='apt-get install failed'
    if dpkg_needs_recovery; then
        run_logged sudo dpkg --configure -a || warn 'dpkg --configure -a failed'
        if dpkg_needs_recovery; then
            reason+='; dpkg has unfinished packages; run: sudo dpkg --configure -a && sudo apt-get -f install'
        fi
    fi
    return 1
}

check_blender() {
    if (( ! check_only )) && ! install_blender; then
        return 1
    fi
    if ! location="$(command -v blender)"; then
        reason='blender not found on PATH'
        return 1
    fi
    if ! run_logged blender --background --factory-startup --python-exit-code 1 \
        --python-expr 'import bpy, numpy, ctypes; assert bpy.app.background; ctypes.CDLL("libEGL.so.1"); ctypes.CDLL("libGL.so.1")'; then
        reason='blender headless check failed (bpy, NumPy, EGL or GL)'
        return 1
    fi
    local output line
    if output="$(blender --version 2>/dev/null)"; then
        while IFS= read -r line; do
            if [[ "$line" == 'Blender '* ]]; then
                version="$line"
                return 0
            fi
        done <<< "$output"
    fi
    reason='could not determine the Blender version'
    return 1
}

has_pinned_tool() {
    local package="$1" pinned="$2" list id installed
    list="$(dotnet tool list --global 2>/dev/null)" || return 1
    while IFS=$' \t' read -r id installed _; do
        if [[ "${id,,}" == "${package,,}" && "$installed" == "$pinned" ]]; then
            return 0
        fi
    done <<< "$list"
    return 1
}

# /usr/local/bin の入口の内容。Resonite の managed DLL が .NET 11 を参照するので（#1373）、
# global tool を入っている最新のメジャー版のランタイムで起動する。
tool_wrapper() {
    printf '#!/bin/bash\n'
    printf '# install-resoloop-toolchain.bash が生成する（#1373）。Resonite の managed DLL が .NET 11 を参照するので、\n'
    printf '# この global tool を入っている最新のメジャー版のランタイムで動かす。\n'
    printf 'export DOTNET_ROLL_FORWARD=LatestMajor\n'
    printf 'exec %q "$@"\n' "$1"
}

check_tool_entry() {
    local target="$1" expected content destination
    expected="$(tool_wrapper "$target")"
    if [[ ! -e "$location" && ! -L "$location" ]]; then
        if (( check_only )); then
            reason="$location is missing; expected the wrapper for $target"
            return 1
        fi
        if [[ ! -f "$target" || ! -x "$target" ]]; then
            reason="$target is not executable"
            return 1
        fi
        # noclobber の下の > は O_EXCL で開くので、確認の後に現れたファイルも置き換えない。
        # 自分で作った後に書き込みか chmod が失敗したときだけ、作ったファイルを消す。
        # スクリプトの標準入力は /dev/null なので、内容は明示したパイプで渡す。
        if ! printf '%s\n' "$expected" | sudo bash -c \
            'set -o noclobber; exec 3>"$1" || exit 1; cat >&3 && exec 3>&- && chmod 0755 -- "$1" || { rm -f -- "$1"; exit 1; }' \
            bash "$location"; then
            reason="could not write the wrapper $location"
            return 1
        fi
    fi

    if [[ -L "$location" ]]; then
        if destination="$(readlink -- "$location" 2>/dev/null)" && [[ "$destination" == "$target" ]]; then
            reason="$location is a symlink to $target from before #1373 and does not run on .NET 11; rebuild the Dev Container"
        else
            reason="$location (symlink to ${destination:-an unreadable target}); expected the wrapper for $target; check it and move it away, then rerun"
        fi
        return 1
    fi
    if [[ -f "$location" ]] && content="$(cat -- "$location" 2>/dev/null)" && [[ "$content" == "$expected" ]]; then
        return 0
    fi
    reason="$location is not the expected wrapper for $target; check it and move it away, then rerun"
    return 1
}

trim_space() {
    local text="$1"
    text="${text#"${text%%[![:space:]]*}"}"
    printf '%s' "${text%"${text##*[![:space:]]}"}"
}

read_resoloop_version() {
    local output line
    output="$("$1" --version 2>/dev/null)" || return 1
    while IFS= read -r line; do
        line="$(trim_space "$line")"
        if [[ -n "$line" ]]; then
            trim_space "${line%%+*}"
            return 0
        fi
    done <<< "$output"
    return 1
}

read_flux_sdk_version() {
    local output line
    # Flux-SDK は版を表示した後に usage を出し、終了コード 2 を返す。
    output="$("$1" --version 2>&1)" || :
    while IFS= read -r line; do
        if [[ "$line" == 'Flux SDK Version:'* ]]; then
            line="${line#Flux SDK Version:}"
            trim_space "${line%%+*}"
            return 0
        fi
    done <<< "$output"
    return 1
}

check_tool_path() {
    local name="$1" path resolved entry
    if ! path="$(command -v "$name")"; then
        reason="$name is not found on PATH"
        return 1
    fi
    if ! resolved="$(realpath -e -- "$path" 2>/dev/null)"; then
        reason="could not resolve the real path of $path"
        return 1
    fi
    if ! entry="$(realpath -e -- "$location" 2>/dev/null)"; then
        reason="could not resolve the real path of $location"
        return 1
    fi
    log "$name: PATH resolves to $resolved"
    if [[ "$resolved" != "$entry" ]]; then
        warn "another $name comes first on PATH: $path"
    fi
}

check_dotnet_tool() {
    local name="$1" package="$2" pinned="$3" read_version="$4"
    if (( ! dotnet_ready )); then
        reason='dotnet is not usable'
        return 1
    fi
    location="$BIN_DIR/$name"
    if (( ! check_only )) && ! run_logged dotnet tool update --global "$package" --version "$pinned" --allow-downgrade; then
        if ! has_pinned_tool "$package" "$pinned"; then
            reason="dotnet tool update failed and $package $pinned is not installed"
            return 1
        fi
        warn "dotnet tool update failed; using installed $package $pinned"
    fi
    check_tool_entry "$TOOLS_DIR/$name" || return 1
    if [[ ! -f "$location" || ! -x "$location" ]]; then
        reason="$location is not executable"
        return 1
    fi
    if ! version="$("$read_version" "$location")" || [[ -z "$version" ]]; then
        reason="could not determine the version of $location"
        return 1
    fi
    if [[ "$version" != "$pinned" ]]; then
        reason="expected $name $pinned, found $version"
        if [[ "$name" == resoloop ]] && (( check_only )); then
            warn "$reason"
        else
            return 1
        fi
    fi
    check_tool_path "$name"
}

summaries=()
exit_code=0
run_component() {
    local component="$1"
    shift
    # 各部品の関数は、Bash の動的スコープでこの実行分の結果だけを書き込む。
    local version='' location='' reason=''
    log "$component: starting"
    if "$@"; then
        summaries+=("$component: OK $version ($location)")
    else
        summaries+=("$component: FAILED ($reason)")
        exit_code=1
        return 1
    fi
}

dotnet_ready=0
if run_component dotnet check_dotnet; then
    dotnet_ready=1
fi
run_component dotnet-runtime-11 check_dotnet_runtime_11
run_component blender check_blender
run_component resoloop check_dotnet_tool resoloop ResoLoop "$RESOLOOP_VERSION" read_resoloop_version
run_component flux-sdk check_dotnet_tool flux-sdk Papaltine.FluxSDK "$FLUX_SDK_VERSION" read_flux_sdk_version
log "${summaries[@]}"
exit "$exit_code"
