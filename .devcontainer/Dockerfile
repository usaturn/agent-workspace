# Dev Container のイメージ。リビルドのたびに取得すると時間がかかるものをこの層に入れ、
# Docker の build キャッシュで再利用する（#1509）。build context は .devcontainer/。
FROM mcr.microsoft.com/devcontainers/base:ubuntu26.04

# #1508 の apt のネットワーク設定を、この層の apt の間だけ使う。値は apt-network.conf だけで管理し、
# イメージには残さない（コンテナでは install_beforehand.bash が postCreate で配置する）。
COPY apt-network.conf /tmp/agent-workspace-apt-network.conf

# ResoLoop の Blender（#1184・#1509）。パッケージ集合の定義はここだけに置く。
# sources の HTTPS 化は install_beforehand.bash の「Configuring apt, rewriting the apt sources to HTTPS ...」と
# 同じ置換で、片方を変えたらもう片方も合わせる。HTTPS 済みの行には一致しないので、postCreate の置換は何も変えない。
# Blender の取得に失敗しても、ほかのプロジェクトの prepare を妨げないようにビルドを続ける。
# 展開・設定に失敗した場合は、dpkg が中途半端な状態のまま後続の apt に進まないように止める。
# Blender を更新・再取得するときは Dev Containers: Rebuild Container Without Cache で層を作り直す。
RUN set -eux; \
    packages='blender python3-numpy libegl1 libgl1'; \
    install -m 0644 /tmp/agent-workspace-apt-network.conf /etc/apt/apt.conf.d/80agent-workspace-network; \
    perl -pi -e 's@http://archive\.ubuntu\.com@https://archive.ubuntu.com@g; s@http://security\.ubuntu\.com@https://security.ubuntu.com@g' /etc/apt/sources.list.d/ubuntu.sources; \
    if apt-get update \
        && DEBIAN_FRONTEND=noninteractive apt-get install -y --download-only $packages; then \
        DEBIAN_FRONTEND=noninteractive apt-get install -y $packages; \
    else \
        echo 'WARNING: could not fetch Blender; building the image without it. Fix the network, then run Dev Containers: Rebuild Container Without Cache' >&2; \
    fi; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/80agent-workspace-network /tmp/agent-workspace-apt-network.conf

# CLI の取得を Blender と別の層に置く。CLI を取得し直すときは、同じ RUN で先に
# ca-certificates を更新する（#815）。HTTPS 化済みの sources と既存の apt 設定を使う。
COPY apt-network.conf install-image-clis.bash /tmp/agent-workspace-cli/
RUN set -eu; \
    install -m 0644 /tmp/agent-workspace-cli/apt-network.conf /etc/apt/apt.conf.d/80agent-workspace-network; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --only-upgrade ca-certificates; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/80agent-workspace-network; \
    echo 'Installing Starship'; \
    bash -o pipefail -c 'curl -fsSL https://starship.rs/install.sh | sh -s -- -y'; \
    /usr/local/bin/starship --version </dev/null; \
    runuser -u vscode -- bash /tmp/agent-workspace-cli/install-image-clis.bash </dev/null; \
    rm -rf /tmp/agent-workspace-cli
