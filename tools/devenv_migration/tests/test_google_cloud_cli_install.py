"""Google Cloud CLI 導入を再実行しても設定を増殖・上書きしないことを確かめる。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

INSTALLER = Path(__file__).resolve().parents[3] / ".devcontainer/install-google-cloud-cli.bash"


def test_reinstall_preserves_apt_sources_and_user_configuration(tmp_path: Path) -> None:
    # source を追記する、または version 確認で実ユーザーの設定を使う変更を検出する。
    # root コマンドとネットワークだけを fake にし、配置・再実行・HOME の保持は実物を通す。
    root = tmp_path / "isolated system"
    home = tmp_path / "利用者 home"
    config = home / ".config/gcloud"
    config.mkdir(parents=True)
    (config / "configurations").mkdir()
    (config / "configurations/config_default").write_text("[core]\nproject = keep-me\n")
    (config / "credentials.db").write_bytes(b"existing credentials fixture")
    before = {p.relative_to(home): p.read_bytes() for p in home.rglob("*") if p.is_file()}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stubs = {
        "apt-get": "exit 0\n",
        "curl": """\
while [ "$#" -gt 0 ]; do
    if [ "$1" = -o ]; then
        printf 'test public key\n' > "$2"
        exit 0
    fi
    shift
done
exit 1
""",
        "gpg": """\
output=''
while [ "$#" -gt 0 ]; do
    case "$1" in
        --output) shift; output="$1" ;;
        --*) ;;
        *) input="$1" ;;
    esac
    shift
done
cp -- "${input:?}" "${output:?}"
""",
        "install": """\
args=("$@")
last=$((${#args[@]} - 1))
case "${args[$last]}" in
    /etc/*|/usr/*) args[$last]="${FAKE_SYSTEM_ROOT:?}${args[$last]}" ;;
    *) exit 1 ;;
esac
mkdir -p -- "$(dirname -- "${args[$last]}")"
exec /usr/bin/install "${args[@]}"
""",
        "gcloud": """\
# gcloud の初期化・ログ書き込みを模擬し、version 確認も既存 HOME から隔離させる。
config="${CLOUDSDK_CONFIG:-${HOME}/.config/gcloud}"
mkdir -p -- "$config/logs"
printf 'version check\n' > "$config/logs/startup"
printf 'fake gcloud version\n'
""",
    }
    for name, body in stubs.items():
        path = bin_dir / name
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o755)
    env = {
        **os.environ,
        "HOME": str(home),
        "CLOUDSDK_CONFIG": str(config),
        "FAKE_SYSTEM_ROOT": str(root),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
    }
    installed: dict[Path, bytes] | None = None
    for _ in range(2):
        result = subprocess.run(["bash", str(INSTALLER)], env=env, capture_output=True, text=True)
        assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        sources = root / "etc/apt/sources.list.d"
        current = {p.relative_to(sources): p.read_bytes() for p in sources.rglob("*") if p.is_file()}
        assert current
        if installed is not None:
            assert current == installed
        installed = current
        assert {p.relative_to(home): p.read_bytes() for p in home.rglob("*") if p.is_file()} == before
