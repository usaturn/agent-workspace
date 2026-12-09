#!/bin/bash

# Google 公式の Debian / Ubuntu 向け APT 手順。postCreate から sudo bash で実行する。
# https://docs.cloud.google.com/sdk/docs/install-sdk#deb
set -euo pipefail

# --apt-index-fresh は、直前に呼び出し元が apt の一覧を更新済みのときだけ付ける（postCreate、#1508）。
# 付けると前提パッケージの導入前の apt-get update を省く。Google の source 追加後の更新は常に行う。
apt_index_fresh=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --apt-index-fresh)
            apt_index_fresh=1
            ;;
        *)
            echo "usage: install-google-cloud-cli.bash [--apt-index-fresh]" >&2
            exit 2
            ;;
    esac
    shift
done

export DEBIAN_FRONTEND=noninteractive
if [ "$apt_index_fresh" -eq 0 ]; then
    apt-get update
fi
apt-get install -y --no-install-recommends ca-certificates curl gnupg

work_dir="$(mktemp -d)"
trap 'rm -rf -- "${work_dir:?}"' EXIT
curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg -o "$work_dir/google-cloud.asc"
gpg --batch --yes --dearmor --output "$work_dir/google-cloud.gpg" "$work_dir/google-cloud.asc"
install -m 0644 "$work_dir/google-cloud.gpg" /usr/share/keyrings/cloud.google.gpg
# tee -a で追記せず、再実行しても同じ source が増えないよう専用ファイルを置き換える。
printf '%s\n' 'deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main' \
    > "$work_dir/google-cloud-sdk.list"
install -m 0644 "$work_dir/google-cloud-sdk.list" /etc/apt/sources.list.d/google-cloud-sdk.list
apt-get update
apt-get install -y --no-install-recommends google-cloud-cli

# bind mount 済みのユーザー設定を参照・更新せず、認証無しで起動だけを確認する。
env CLOUDSDK_CONFIG="$work_dir/gcloud-config" CLOUDSDK_CORE_DISABLE_PROMPTS=1 gcloud --version
