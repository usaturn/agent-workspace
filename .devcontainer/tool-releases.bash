#!/bin/bash

# 各入口は配布元を一度だけ照会し、確定した版で取得と照合を行う。
github_release_version() {
    curl -fsSL "https://api.github.com/repos/$1/releases/latest" |
        jq -er 'select(.draft == false and .prerelease == false) |
            .tag_name | capture("^v(?<version>[0-9]+\\.[0-9]+\\.[0-9]+)\\z").version'
}

install_github_binary() (
    set -euo pipefail
    local repo="$1" version="$2" binary="$3" archive="$4" work url digest
    url="https://github.com/${repo}/releases/download/v${version}"
    work="$(mktemp -d)"
    trap 'rm -rf -- "${work:?}"' EXIT
    cd -- "$work"
    curl -fsSL -o checksums.txt "${url}/${binary}_${version}_checksums.txt"
    # 検査対象は今回のアーカイブ 1 件だけ。欠落・重複・不正な digest も拒否する。
    if ! digest="$(awk -v file="$archive" '
        $2 == file || $2 == "*" file {
            matches++
            if (NF != 2 || length($1) != 64 || $1 ~ /[^[:xdigit:]]/) invalid = 1
            hash = $1
        }
        END { if (matches != 1 || invalid) exit 1; print hash }
    ' checksums.txt)"; then
        echo "No unique SHA-256 for ${archive} in ${binary} ${version} checksums" >&2
        exit 1
    fi
    curl -fsSL -o "$archive" "${url}/${archive}"
    printf '%s  %s\n' "$digest" "$archive" | sha256sum -c -
    tar -xzf "$archive" -C "$work" "$binary"
    mkdir -p -- "${HOME}/.local/bin"
    install -m 0755 "$binary" "${HOME}/.local/bin/${binary}"
)

npm_latest_version() {
    local package="$1"
    # npm view は通信に失敗するとホストに残った古いメタデータを使う場合がある。
    curl -fsSL "https://registry.npmjs.org/${package//\//%2f}/latest" |
        jq -er --arg package "$package" 'select(.name == $package) | .version | strings |
            select(test("^[0-9]+\\.[0-9]+\\.[0-9]+(-[0-9A-Za-z.-]+)?(\\+[0-9A-Za-z.-]+)?\\z"))'
}
