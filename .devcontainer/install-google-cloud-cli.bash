#!/bin/bash

# Google 公式の Debian / Ubuntu 向け APT 手順。postCreate から sudo bash で実行する。
# https://docs.cloud.google.com/sdk/docs/install-sdk#deb
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update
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
