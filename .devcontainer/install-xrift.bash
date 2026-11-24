#!/bin/bash

set -u

# XRift CLI の固定版の導入（#1203）。呼び出し元（install_beforehand.bash）は失敗を warn で
# 吸収してコンテナ作成を続けるため、このスクリプト自身は失敗を成功扱いしない:
# 固定版の取得と `xrift --version` の完全一致の両方が成功したときだけ exit 0。
# npm と xrift の生の出力は認証情報を含みうるため診断へ流さず、失敗した段階・期待する版・
# 再実行のコマンドだけを出す。後続の XRift スキルはこの入口の内部だけを拡張する。
readonly XRIFT_VERSION=0.26.0

fail() {
    printf '[install-xrift] ERROR: %s\n' "$*" >&2
    printf '[install-xrift] Retry with: bash .devcontainer/install-xrift.bash\n' >&2
    exit 1
}

if ! npm install -g "@xrift/cli@${XRIFT_VERSION}" >/dev/null 2>&1; then
    fail "Failed to fetch @xrift/cli@${XRIFT_VERSION} (npm install -g)."
fi
# 取得の失敗時は fail でここまで来ない（xrift を一切呼ばない）。
# npm の成功後も、PATH 上の xrift を確かめてから版を照合する。
if ! command -v xrift >/dev/null 2>&1; then
    fail "xrift is not on PATH after installing @xrift/cli@${XRIFT_VERSION}."
fi
# xrift --version は HOME 配下の更新確認キャッシュ（~/.xrift/version-cache.json）を読み、
# 新しい版があると版の前に更新通知を stdout へ出す。完全一致を守るため、版照合だけを
# 空の一時 HOME（mktemp の 0700）で実行する。利用者のキャッシュ・認証情報は読み書きしない。
# 一時 HOME は成否にかかわらず終了時に削除する。
version_home="$(mktemp -d)" || fail "Failed to create a temporary HOME for xrift --version."
trap 'rm -rf -- "${version_home:?}"' EXIT
if ! version="$(env HOME="${version_home}" xrift --version </dev/null 2>/dev/null)"; then
    fail "Failed to run xrift --version after installing @xrift/cli@${XRIFT_VERSION}."
fi
if [ "${version}" != "${XRIFT_VERSION}" ]; then
    fail "xrift --version does not match the pinned ${XRIFT_VERSION}; refusing to treat the install as successful."
fi
# 成功の表示は版照合の後だけ。診断には版の生出力でなく期待版を記す。
printf '[install-xrift] Installed xrift %s\n' "${XRIFT_VERSION}"

# XRift 公式スキルの最新化（#1204）。CLI の導入が成功したときだけ走る。失敗は入口の失敗として返し
# （呼び出し元は warn で吸収して続ける）、スキル固有の理由と単独の再実行の方法を先に出す。
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)" || fail "Cannot resolve .devcontainer."
if ! bash "${script_dir}/install-xrift-skills.bash"; then
    printf '[install-xrift] WARN: xrift %s is installed, but the XRift official skills were not updated.\n' \
        "${XRIFT_VERSION}" >&2
    printf '[install-xrift] Retry the skills with: bash .devcontainer/install-xrift-skills.bash\n' >&2
    exit 1
fi
