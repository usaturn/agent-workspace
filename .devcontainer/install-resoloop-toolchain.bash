#!/bin/bash

set -u
set -o pipefail

# 既定の ResoLoop は usaturn/resoloop のこの branch をビルドして入れる（#1484）。
# 指定した ref の src/RLoop.Flux/FluxCompatibility.cs の SupportedSeries は、
# 導入のたびに実際に起動した Flux-SDK の系列と照合する。
readonly RESOLOOP_REPOSITORY=https://github.com/usaturn/resoloop.git
readonly RESOLOOP_DEFAULT_REF=main
readonly RESOLOOP_PUBLISHED_VERSION=0.2.0
readonly NUGET_SOURCE=https://api.nuget.org/v3/index.json
readonly BIN_DIR=/usr/local/bin

log() {
    printf '[resoloop-toolchain] %s\n' "$@"
}

warn() {
    log "WARN: $*" >&2
}

usage() {
    printf 'usage: install-resoloop-toolchain.bash [--check | --ref <branch> | --published]\n' >&2
    exit 2
}

mode=install
resoloop_ref="$RESOLOOP_DEFAULT_REF"
case "$#:${1-}" in
    0:) ;;
    1:--check) mode=check ;;
    1:--published) mode=published ;;
    2:--ref)
        resoloop_ref="$2"
        if [[ -z "$resoloop_ref" ]] || ! git check-ref-format --branch "$resoloop_ref" >/dev/null 2>&1; then
            usage
        fi
        ;;
    *) usage ;;
esac
readonly mode resoloop_ref
check_only=0
if [[ "$mode" == check ]]; then
    check_only=1
fi
readonly check_only

if (( EUID == 0 )); then
    log 'ERROR: run without sudo; the script uses sudo only for the wrappers in /usr/local/bin' >&2
    exit 2
fi

readonly TOOLS_DIR="${HOME}/.dotnet/tools"
readonly RESOLOOP_RECORD="${HOME}/.local/state/resoloop-toolchain/resoloop"
readonly RESOLOOP_CACHE_DIR="${HOME}/.cache/resoloop-toolchain"
build_dir=''
# 自分で mktemp -d で作ったビルド用のディレクトリだけを消す。
trap 'if [[ -n "$build_dir" ]]; then rm -rf -- "$build_dir"; fi' EXIT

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
    local list line sdk has_2xx=0 has_other_10=0 has_11_1xx=0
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
            11.0.1[0-9][0-9]) has_11_1xx=1 ;;
        esac
    done <<< "$list"
    if (( ! has_2xx || ! has_other_10 || ! has_11_1xx )); then
        reason='requires the 11.0.1xx SDK, the 10.0.2xx SDK and another 10.0 SDK'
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

check_blender() {
    # Blender は Dev Container のイメージ（.devcontainer/Dockerfile）で入れる（#1509）。ここでは確認だけを行う。
    if ! location="$(command -v blender)"; then
        reason='blender not found on PATH; it is installed in the Dev Container image (.devcontainer/Dockerfile), rebuild the Dev Container without cache (Dev Containers: Rebuild Container Without Cache)'
        return 1
    fi
    if ! run_logged blender --background --factory-startup --python-exit-code 1 \
        --python-expr 'import bpy, numpy, ctypes; assert bpy.app.background; ctypes.CDLL("libEGL.so.1"); ctypes.CDLL("libGL.so.1")'; then
        reason='blender headless check failed (bpy, NumPy, EGL or GL); these come from the Dev Container image (.devcontainer/Dockerfile), rebuild the Dev Container without cache (Dev Containers: Rebuild Container Without Cache)'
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
    output="$("$1" --version 2>&1)" || [[ $? == 2 ]] || return 1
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

latest_flux_version() {
    local search
    search="$(curl -fsSL "$NUGET_SOURCE" |
        jq -er '[.resources[] | select(."@type" == "SearchQueryService/3.5.0") | ."@id"] | first | strings')" || return 1
    # NuGet の検索結果の version は、listed の版のうち条件に合う最新版。
    curl -fsSG "$search" --data-urlencode 'q=packageid:Papaltine.FluxSDK' \
        --data prerelease=false --data semVerLevel=2.0.0 --data take=1 |
        jq -er '.data[] | select((.id | ascii_downcase) == "papaltine.fluxsdk") | .version |
            select(test("^[0-9]+\\.[0-9]+(\\.[0-9]+){0,2}(\\+[0-9A-Za-z.-]+)?\\z")) | split("+")[0]'
}

check_flux_sdk() {
    local requested installed
    if (( ! dotnet_ready )); then
        reason='dotnet is not usable'
        return 1
    fi
    location="$BIN_DIR/flux-sdk"
    if (( ! check_only )); then
        if ! requested="$(latest_flux_version)" || [[ -z "$requested" ]]; then
            reason='could not resolve the latest stable Papaltine.FluxSDK on NuGet.org'
            return 1
        fi
        log "Installing Papaltine.FluxSDK $requested"
        if ! run_logged dotnet tool update --global Papaltine.FluxSDK --version "$requested" \
            --source "$NUGET_SOURCE" --framework net11.0 --allow-downgrade; then
            reason="dotnet tool update failed for Papaltine.FluxSDK $requested"
            return 1
        fi
    fi
    if ! installed="$(installed_tool_version Papaltine.FluxSDK)"; then
        reason='Papaltine.FluxSDK is not installed as a .NET global tool'
        return 1
    fi
    if (( ! check_only )) && [[ "$installed" != "$requested" ]]; then
        reason="expected Papaltine.FluxSDK $requested, found $installed"
        return 1
    fi
    check_tool_entry "$TOOLS_DIR/flux-sdk" || return 1
    if [[ ! -x "$location" ]] || ! version="$(read_flux_sdk_version "$location")" || [[ -z "$version" ]]; then
        reason="could not run $location and determine its version"
        return 1
    fi
    if [[ "$version" != "$installed" ]]; then
        reason="the installed package is $installed, but $location reports $version"
        return 1
    fi
    check_tool_path flux-sdk || return 1
    flux_actual="$version"
}

check_flux_series() {
    local ref="$1" series="$2" actual="$3"
    if [[ ! "$series" =~ ^[0-9]+\.[0-9]+$ ]]; then
        reason="could not determine SupportedSeries for $ref"
        return 1
    fi
    if [[ "$actual" != "$series" && "$actual" != "$series".* ]]; then
        reason="$ref supports Flux-SDK $series.x, but the installed Flux-SDK is $actual"
        return 1
    fi
}

# global tool のパッケージ版を出す。入っていなければ失敗する。
installed_tool_version() {
    local package="$1" list id installed
    list="$(dotnet tool list --global 2>/dev/null)" || return 1
    while IFS=$' \t' read -r id installed _; do
        if [[ "${id,,}" == "${package,,}" ]]; then
            printf '%s' "$installed"
            return 0
        fi
    done <<< "$list"
    return 1
}

declare -A record=()
# 記録を key=value の行として読む（source しない）。
read_record() {
    local line
    record=()
    [[ -f "$RESOLOOP_RECORD" ]] || return 1
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ "$line" == *=* && "$line" != =* ]] || continue
        record["${line%%=*}"]="${line#*=}"
    done < "$RESOLOOP_RECORD"
    [[ -n "${record[source]-}" && -n "${record[cli_version]-}" && -n "${record[package_version]-}" ]]
}

# 記録を一時ファイルに書いてから置き換え、途中の状態を残さない。
write_record() {
    local dir="${RESOLOOP_RECORD%/*}" tmp
    mkdir -p -- "$dir" || return 1
    tmp="$(mktemp "$dir/.resoloop.XXXXXX")" || return 1
    if printf '%s\n' "$@" > "$tmp" && mv -fT -- "$tmp" "$RESOLOOP_RECORD"; then
        return 0
    fi
    rm -f -- "$tmp"
    return 1
}

# 入っているパッケージ版・入口のラッパー・CLI の版を照合する。
verify_resoloop() {
    local cli="$1" package="$2" installed
    location="$BIN_DIR/resoloop"
    if ! installed="$(installed_tool_version ResoLoop)"; then
        reason='ResoLoop is not installed as a .NET global tool'
        return 1
    fi
    if [[ "$installed" != "$package" ]]; then
        reason="expected the ResoLoop package $package, found $installed"
        return 1
    fi
    check_tool_entry "$TOOLS_DIR/resoloop" || return 1
    if [[ ! -f "$location" || ! -x "$location" ]]; then
        reason="$location is not executable"
        return 1
    fi
    if ! version="$(read_resoloop_version "$location")" || [[ -z "$version" ]]; then
        reason="could not determine the version of $location"
        return 1
    fi
    if [[ "$version" != "$cli" ]]; then
        reason="expected resoloop $cli, found $version"
        return 1
    fi
    check_tool_path resoloop
}

# OK 行に出どころを足し、既定と違えば WARN を出す。
describe_record() {
    if [[ "${record[source]}" == git ]]; then
        version+=" ref ${record[ref]-} commit ${record[commit]-} package ${record[package_version]}"
        if [[ "${record[ref]-}" != "$RESOLOOP_DEFAULT_REF" ]]; then
            warn "resoloop is built from ref ${record[ref]-}, not the default $RESOLOOP_DEFAULT_REF; rerun without --ref to switch back"
        fi
    else
        version+=' published (NuGet)'
        warn "resoloop is the published NuGet package; rerun without arguments to install the default ($RESOLOOP_DEFAULT_REF)"
    fi
}

check_resoloop() {
    if (( ! dotnet_ready )); then
        reason='dotnet is not usable'
        return 1
    fi
    if ! read_record; then
        reason="no install record at $RESOLOOP_RECORD; rerun: bash .devcontainer/install-resoloop-toolchain.bash"
        return 1
    fi
    verify_resoloop "${record[cli_version]}" "${record[package_version]}" || return 1
    if [[ "${record[source]}" == git ]]; then
        if [[ -v record[flux_series] ]]; then
            check_flux_series "${record[ref]:-source build}" "${record[flux_series]}" "$1" || return 1
        else
            warn 'this source install record predates flux_series; Flux-SDK compatibility has not been checked'
        fi
    fi
    describe_record
}

install_resoloop_published() {
    local pinned="$RESOLOOP_PUBLISHED_VERSION"
    if ! run_logged dotnet tool update --global ResoLoop --version "$pinned" --allow-downgrade; then
        if [[ "$(installed_tool_version ResoLoop)" != "$pinned" ]]; then
            reason="dotnet tool update failed and ResoLoop $pinned is not installed"
            return 1
        fi
        warn "dotnet tool update failed; using installed ResoLoop $pinned"
    fi
    verify_resoloop "$pinned" "$pinned" || return 1
    if ! write_record source=published "cli_version=$pinned" "package_version=$pinned"; then
        reason="could not write $RESOLOOP_RECORD"
        return 1
    fi
    if ! read_record; then
        reason="could not read $RESOLOOP_RECORD"
        return 1
    fi
    describe_record
}

# usaturn/resoloop の branch を取得してビルドし、global tool として入れる（#1484）。
# 失敗したときは記録を書き換えず、公開版にも切り替えない。
install_resoloop_source() {
    local ref="$1" src head commit series cli hash package
    if ! mkdir -p -- "$RESOLOOP_CACHE_DIR" || ! build_dir="$(mktemp -d "$RESOLOOP_CACHE_DIR/build.XXXXXX")"; then
        build_dir=''
        reason="could not create a build directory under $RESOLOOP_CACHE_DIR"
        return 1
    fi
    src="$build_dir/src"
    if ! GIT_TERMINAL_PROMPT=0 run_logged git clone --depth 1 --single-branch --branch "$ref" -- "$RESOLOOP_REPOSITORY" "$src"; then
        reason="could not clone branch $ref of $RESOLOOP_REPOSITORY"
        return 1
    fi
    # --branch はタグも受け付けるので、branch を取得したことを確かめる。
    if ! head="$(git -C "$src" symbolic-ref -q HEAD)" || [[ "$head" != "refs/heads/$ref" ]]; then
        reason="$ref is not a branch of $RESOLOOP_REPOSITORY"
        return 1
    fi
    if ! commit="$(git -C "$src" rev-parse HEAD)"; then
        reason='could not read the cloned commit'
        return 1
    fi
    series="$(sed -n 's/.*SupportedSeries = "\([^"]*\)".*/\1/p' "$src/src/RLoop.Flux/FluxCompatibility.cs" 2>/dev/null | head -n 1)"
    check_flux_series "$ref" "$series" "$2" || return 1
    cli="$(sed -n 's:.*<Version>\([^<]*\)</Version>.*:\1:p' "$src/src/RLoop.Cli/RLoop.Cli.csproj" 2>/dev/null | head -n 1)"
    if [[ -z "$cli" ]]; then
        reason="could not read <Version> from $ref's src/RLoop.Cli/RLoop.Cli.csproj"
        return 1
    fi
    # パッケージの版だけを ref と commit の組ごとに一意にする。CLI の版はプラグインの互換性判定に使われるので変えない。
    hash="$(printf '%s\n%s' "$ref" "$commit" | sha256sum)" || {
        reason='sha256sum failed'
        return 1
    }
    package="$cli-dev.g${commit:0:12}.h${hash%% *}"
    if ! (cd -- "$src" && run_logged dotnet --version); then
        reason="the .NET SDK required by $ref's global.json is not installed; do not change devcontainer.json, report it as a blocker on #1484"
        return 1
    fi
    if ! (cd -- "$src" && run_logged dotnet pack src/RLoop.Cli/RLoop.Cli.csproj --configuration Release \
        "-p:PackageVersion=$package" --output "$build_dir/pkg"); then
        reason="dotnet pack failed for $ref ($commit)"
        return 1
    fi
    if ! run_logged dotnet tool update --global ResoLoop --version "$package" --add-source "$build_dir/pkg" --allow-downgrade; then
        reason="dotnet tool update failed for ResoLoop $package"
        return 1
    fi
    verify_resoloop "$cli" "$package" || return 1
    if ! write_record source=git "repository=$RESOLOOP_REPOSITORY" "ref=$ref" "commit=$commit" \
        "cli_version=$cli" "package_version=$package" "flux_series=$series"; then
        reason="could not write $RESOLOOP_RECORD"
        return 1
    fi
    if ! read_record; then
        reason="could not read $RESOLOOP_RECORD"
        return 1
    fi
    describe_record
}

run_resoloop() {
    if [[ "$mode" == check ]]; then
        check_resoloop "$flux_actual"
    elif [[ -z "$flux_actual" ]]; then
        reason='the installed Flux-SDK could not be verified; leaving ResoLoop in place'
        return 1
    elif [[ "$mode" == published ]]; then
        install_resoloop_published
    else
        install_resoloop_source "$resoloop_ref" "$flux_actual"
    fi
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
if ! run_component dotnet-runtime-11 check_dotnet_runtime_11; then
    dotnet_ready=0
fi
run_component blender check_blender
flux_actual=''
run_component flux-sdk check_flux_sdk
run_component resoloop run_resoloop
log "${summaries[@]}"
exit "$exit_code"
