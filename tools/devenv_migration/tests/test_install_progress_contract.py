"""インストーラ（`.devcontainer/install_beforehand.bash`）の、表に出ない失敗の仕様テスト。

- 失敗しても後で気付けない導入物（Claude Code のプラグイン・Pi の拡張・スキル）の導入の失敗を
  成功扱いにせず、exit 非ゼロで打ち切る
- 利用者が編集したランチャーの設定、共有の設定（`~/.claude.json`・`~/.codex`）、bind mount の配下を
  書き換えない
- 一度きりの撤去（pi-distill・pi-lens）が、マニフェストだけの残存や一覧の失敗を成功扱いにしない

完走と打ち切りは、`sudo` / `apt` / `npm` / `curl` / `pi` などを fake に差し替えた一時 HOME で
実際にスクリプトを走らせて検証する。`scripts/setup_pi_superagents.zsh` は実物の zsh で走らせる
（Dev Container と同じく bwrap が要る）。スクリプトは `tools.test_support` のワークスペースの fixture に
`.devcontainer` と `scripts` を写して実行し、この checkout の root（旧 `public/` の撤去の対象）では実行しない。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.test_support.repos import create_workspace

DEVCONTAINER_DIR = Path(__file__).resolve().parents[3] / ".devcontainer"
INSTALL_SCRIPT = DEVCONTAINER_DIR / "install_beforehand.bash"


def _install_text() -> str:
    return INSTALL_SCRIPT.read_text()


# --- 実行の検証（fake ツール + 一時 HOME） ------------------------------------


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


# FAKE_FAIL_ON に「コマンド名 引数」の一部を指定すると、一致した呼び出しだけを失敗させ、
# 当たったことを FAKE_FAIL_HIT のファイルで残す。
FAIL_HOOK = """\
if [ -n "${FAKE_FAIL_ON:-}" ] && [[ "${0##*/} $*" == *"${FAKE_FAIL_ON}"* ]]; then
    printf 'injected failure: %s %s\\n' "${0##*/}" "$*" >&2
    : > "${FAKE_FAIL_HIT}"
    exit 1
fi
"""

# chown は実権限の代わりに「所有者の代わりに mode を変える chmod」に置き換え、chown の成功が
# もたらす「書き込み可能」状態を再現する。オプション（-R・--recursive）はそのまま chmod に渡るので、
# 再帰すれば配下の mode も変わる。
SUDO = """\
#!/bin/bash
# root とネットワークを必要とする専用導入処理は、その処理の隔離テストで確かめる。
if [ "${1:-}" = "bash" ] && [ "${2:-}" = ".devcontainer/install-google-cloud-cli.bash" ]; then
    exit 0
fi
if [ "${1:-}" = "install" ] && [[ "${!#}" == /etc/apt/apt.conf.d/* ]]; then
    exit 0
fi
if [ "${1:-}" = "chown" ] && [ -n "${FAKE_SUDO_FIX_CHOWN:-}" ]; then
    shift
    options=()
    while [ "$#" -gt 0 ] && [ "${1#-}" != "$1" ]; do
        options+=("$1")
        shift
    done
    shift
    exec chmod "${options[@]}" 0755 "$@"
fi
exec "$@"
"""

NOOP = """\
#!/bin/bash
exit 0
"""

# uv は従来どおり exit 0。workspace prepare の呼び出しだけマーカーを残す。
UV = """\
#!/bin/bash
if [ -n "${FAKE_UV_PREPARE_HIT:-}" ] && [[ "$*" == *"python -m tools.workspace prepare"* ]]; then
    : > "${FAKE_UV_PREPARE_HIT}"
fi
exit 0
"""

# nanaism/yomiyasu・GoogleChrome/modern-web-guidance を含む呼び出しだけ、skills CLI のそのスキルの導入を
# 模擬する（実体・Claude Code 向け・導入記録・JSON を一時 HOME に作る。yomiyasu は scripts/・references/、
# modern-web-guidance は guides/ を持つ）。導入記録は実物と同じく XDG_STATE_HOME があればその配下へ書く。
# FAKE_SKILLS_CLAUDE_MODE=copy で Claude Code 向けを実ディレクトリの写しに、FAKE_SKILLS_DROP_OTHERS=1 で
# 導入するスキル以外の記録を消して書き戻す。herdr・find-skills の呼び出しは今までどおり何もせず 0 を返す。
# 既定の commit は呼び出しごとに変える（再取得は上流が進んだ模擬。固定値だと再実行の記録が写した
# バイト列と同一になり、user-skills の事後確認が「記録を更新していない」として止める）。
NPX = (
    "#!/bin/bash\n"
    + FAIL_HOOK
    + """\
skill_name=""
if [[ "$*" == *nanaism/yomiyasu* ]]; then
    skill_name="yomiyasu"
elif [[ "$*" == *GoogleChrome/modern-web-guidance* ]]; then
    skill_name="modern-web-guidance"
fi
if [ -n "${skill_name}" ]; then
    if [ -n "${FAKE_SKILLS_HIT:-}" ]; then
        : > "${FAKE_SKILLS_HIT}"
    fi
    FAKE_SKILL_NAME="${skill_name}" python3 - <<'SKILL'
import json
import os
import shutil
from pathlib import Path

name = os.environ["FAKE_SKILL_NAME"]
source = {"yomiyasu": "nanaism/yomiyasu", "modern-web-guidance": "GoogleChrome/modern-web-guidance"}[name]
home = Path(os.environ["HOME"])
skill = home / ".agents/skills" / name
if os.path.lexists(skill):
    if skill.is_symlink() or not skill.is_dir():
        skill.unlink()
    else:
        shutil.rmtree(skill)
skill.mkdir(parents=True)
(skill / "SKILL.md").write_text(f"fake {name}\\n")
if name == "yomiyasu":
    (skill / "scripts").mkdir()
    (skill / "references").mkdir()
    (skill / "references/notes.md").write_text("fake reference\\n")
    check = skill / "scripts/yomiyasu_check.py"
    check.write_text(
        "#!/usr/bin/env python3\\n"
        "import os\\n"
        "from pathlib import Path\\n"
        'Path(os.environ["HOME"], "yomiyasu-check-ran").touch()\\n'
    )
    check.chmod(0o755)
else:
    (skill / "guides").mkdir()
    (skill / "guides/guide.md").write_text("fake guide\\n")
claude = home / ".claude/skills" / name
claude.parent.mkdir(parents=True, exist_ok=True)
if os.path.lexists(claude):
    if claude.is_symlink() or not claude.is_dir():
        claude.unlink()
    else:
        shutil.rmtree(claude)
if os.environ.get("FAKE_SKILLS_CLAUDE_MODE") == "copy":
    shutil.copytree(skill, claude)
else:
    claude.symlink_to(f"../../.agents/skills/{name}")
state = os.environ.get("XDG_STATE_HOME")
lock = Path(state) / "skills/.skill-lock.json" if state else home / ".agents/.skill-lock.json"
data = json.loads(lock.read_text()) if lock.exists() else {"version": 3, "skills": {}}
skills = {} if os.environ.get("FAKE_SKILLS_DROP_OTHERS") == "1" else data["skills"]
skills[name] = {
    "source": source,
    "sourceType": "github",
    "commit": os.environ.get("FAKE_SKILLS_COMMIT", f"fake-commit-{os.getpid()}"),
}
data["skills"] = skills
lock.parent.mkdir(parents=True, exist_ok=True)
lock.write_text(json.dumps(data))
print(json.dumps([{"name": name, "status": "installed", "mode": "symlink"}]))
SKILL
fi
exit 0
"""
)

# npm は @xrift/cli に要求された版を「導入された版」として記録する。fake xrift はこの版を
# 報告するので、テストは installer の固定版の値を写さない。
NPM = (
    "#!/bin/bash\n"
    + FAIL_HOOK
    + """\
if [ -n "${FAKE_XRIFT_INSTALLED_VERSION:-}" ]; then
    for arg in "$@"; do
        case "$arg" in
        @xrift/cli@*)
            printf '%s\\n' "${arg#@xrift/cli@}" > "${FAKE_XRIFT_INSTALLED_VERSION}"
            ;;
        esac
    done
fi
if [ -n "${FAKE_XRIFT_SENTINEL:-}" ]; then
    printf '%s\\n' "${FAKE_XRIFT_SENTINEL}" >&2
fi
exit 0
"""
)

# 実行されたことをマーカーに残し、--version には npm が記録した版を報告する。
# FAKE_XRIFT_VERSION_SUFFIX を付けると要求版と異なる版になり、版の不一致を再現する。
XRIFT = """\
#!/bin/bash
if [ -n "${FAKE_XRIFT_HIT:-}" ]; then
    : > "${FAKE_XRIFT_HIT}"
fi
case "${1:-}" in
--version | -v)
    if [ -n "${FAKE_XRIFT_SENTINEL:-}" ]; then
        printf '%s\\n' "${FAKE_XRIFT_SENTINEL}" >&2
    fi
    if [ -f "${FAKE_XRIFT_INSTALLED_VERSION:-}" ]; then
        printf '%s%s\\n' "$(cat "${FAKE_XRIFT_INSTALLED_VERSION}")" "${FAKE_XRIFT_VERSION_SUFFIX:-}"
    else
        exit 1
    fi
    ;;
esac
exit 0
"""

PI = (
    "#!/bin/bash\n"
    + FAIL_HOOK
    + """\
if [ "${1:-}" = "list" ]; then
    printf 'npm:@teelicht/pi-superagents\\n'
fi
exit 0
"""
)

# 実物の ctx7 setup は共有の設定へ MCP の設定を書き込む。fake も同じく書き込む。
CTX7 = """\
#!/bin/bash
case "${1:-}" in
-v | --version)
    printf '0.0.0-fake\\n'
    exit 0
    ;;
setup)
    printf '{"mcpServers":{"context7":{}}}\\n' > "${HOME}/.claude.json"
    mkdir -p "${HOME}/.codex"
    printf '[mcp_servers.context7]\\n' >> "${HOME}/.codex/config.toml"
    ;;
esac
exit 0
"""

# curl はインストーラ本体を stdout へ流す。実インストーラの代わりに、必要な
# 実行ファイルだけを作るスタブを流す。
CURL = """\
#!/bin/bash
output=""
url=""
while [ "$#" -gt 0 ]; do
    case "$1" in
    -o)
        shift
        output="$1"
        ;;
    http*)
        url="$1"
        ;;
    esac
    shift
done
case "${url}" in
*/releases/latest) printf '{"tag_name":"v2.4.0","draft":false,"prerelease":false}\\n' ;;
*/gitleaks_*_checksums.txt | */gomi_*_checksums.txt)
    case "${url}" in
        */gitleaks_*) archive=gitleaks_2.4.0_linux_x64.tar.gz ;;
        *) archive=gomi_Linux_x86_64.tar.gz ;;
    esac
    digest="$(printf 'dummy archive\\n' | sha256sum)"
    printf '%s  %s\\n' "${digest%% *}" "$archive" > "$output"
    ;;
*/registry.npmjs.org/@xrift%2fcli/latest) printf '{"name":"@xrift/cli","version":"2.4.0"}\\n' ;;
*/registry.npmjs.org/skills/latest) printf '{"name":"skills","version":"2.4.0"}\\n' ;;
*cursor.com*) cat "${FAKE_STUB_DIR}/cursor.sh" ;;
*devin.ai*) cat "${FAKE_STUB_DIR}/devin.sh" > "${output}" ;;
*)
    if [ -n "${output}" ]; then
        if [ -n "${FAKE_ARCHIVE_REQUEST:-}" ]; then
            : > "${FAKE_ARCHIVE_REQUEST}"
        fi
        printf '%s\\n' "${FAKE_ARCHIVE_CONTENT:-dummy archive}" > "${output}"
    fi
    ;;
esac
exit 0
"""

# Gitleaks と gomi の tarball は展開せず、指定されたメンバー名で
# バージョンを表示する実行可能なスクリプトを置く。
TAR = """\
#!/bin/bash
set -e
directory="."
member=""
while [ "$#" -gt 0 ]; do
    case "$1" in
    -C)
        shift
        directory="$1"
        ;;
    *)
        member="$1"
        ;;
    esac
    shift
done
printf '#!/bin/bash\\nprintf "0.0.0\\\\n"\\n' > "${directory}/${member:?}"
chmod 0755 "${directory}/${member:?}"
"""


def test_gitleaks_rejects_unverified_archive(tmp_path: Path) -> None:
    # checksum ガードを外すと、偽の archive から未検証バイナリを導入・実行して成功してしまう。
    # curl と tar だけを fake にし、checksum と導入は実物を通す。版・SHA はテストへ写さない。
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(bin_dir / "curl", CURL)
    _write_executable(bin_dir / "tar", TAR)
    home = tmp_path / "isolated home"
    home.mkdir()

    result = subprocess.run(
        [str(DEVCONTAINER_DIR / "install-gitleaks.bash")],
        cwd=tmp_path,
        env={
            **os.environ,
            "FAKE_ARCHIVE_CONTENT": "damaged archive",
            "FAKE_ARCHIVE_REQUEST": str(tmp_path / "downloaded"),
            "HOME": str(home),
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
        },
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert (tmp_path / "downloaded").exists()
    assert not (home / ".local/bin/gitleaks").exists()


# postCreate の agy が出す診断を、同じ sentinel で確かめる。
AGY = (
    "#!/bin/bash\n"
    + """\
while [ "${1:-}" = --dangerously-skip-permissions ]; do shift; done
"""
    + FAIL_HOOK
    + """\
case "${1:-}" in
--version)
    printf '%s\\n' "${FAKE_AGY_SENTINEL}"
    printf '%s\\n' "${FAKE_AGY_SENTINEL}" >&2
    ;;
models)
    : > "${FAKE_AGY_MODELS_MARKER}"
    printf '%s\\n' "${FAKE_AGY_SENTINEL}"
    printf '%s\\n' "${FAKE_AGY_SENTINEL}" >&2
    case "${FAKE_AGY_AUTH}" in
    authenticated) exit 0 ;;
    unauthenticated)
        printf '%s\\n' \\
            'Error: Please sign in to view available models. Launch the CLI without arguments to sign in.' >&2
        exit 1 ;;
    timeout) sleep 10 ;;
    *) exit 1 ;;
    esac
    ;;
plugin)
    : > "${FAKE_AGY_PLUGIN_MARKER}"
    case "${2:-}" in
    list) printf '[]\\n' ;;
    install) exit 0 ;;
    *) exit 64 ;;
    esac
    ;;
*) exit 64 ;;
esac
"""
)


def _stub(tool: str) -> str:
    # インストーラが置く CLI にも失敗注入を付ける（例: `claude plugin install`）。
    return (
        'mkdir -p "${HOME}/.local/bin"\n'
        f"cat > \"${{HOME}}/.local/bin/{tool}\" <<'STUB'\n"
        "#!/bin/bash\n" + FAIL_HOOK + "exit 0\nSTUB\n"
        f'chmod +x "${{HOME}}/.local/bin/{tool}"\n'
    )


def _fixture_root(base: Path) -> Path:
    """ワークスペースの fixture に、この checkout の `.devcontainer` と `scripts` を写した root。"""
    root = create_workspace(base).root
    shutil.copytree(DEVCONTAINER_DIR, root / ".devcontainer")
    shutil.copytree(DEVCONTAINER_DIR.parent / "scripts", root / "scripts")
    return root


def _prepare_installer(tmp_path: Path) -> Path:
    install_script = _fixture_root(tmp_path / "fixture") / ".devcontainer" / "install_beforehand.bash"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub_dir = tmp_path / "stubs"
    stub_dir.mkdir()
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)

    # zsh は fake にしない。`scripts/setup_pi_superagents.zsh` を実物の zsh で走らせる。
    for name, body in (
        ("sudo", SUDO),
        ("apt", NOOP),
        ("perl", NOOP),
        ("locale-gen", NOOP),
        ("curl", CURL),
        ("tar", TAR),
        ("npx", NPX),
        ("starship", NOOP),
        ("npm", NPM),
        ("xrift", XRIFT),
        ("pi", PI),
        ("ctx7", CTX7),
    ):
        _write_executable(bin_dir / name, body)
    for name, tool in (
        ("cursor.sh", "cursor-agent"),
        ("devin.sh", "devin"),
    ):
        (stub_dir / name).write_text(_stub(tool))
    # postCreate に入る前に、イメージのユーザー用 CLI が配置されている。
    # uv は prepare の呼び出しを記録し、実際の clone は行わない。
    image_bin = home / ".local/bin"
    image_bin.mkdir(parents=True)
    for name, body in (
        ("claude", "#!/bin/bash\n" + FAIL_HOOK + "exit 0\n"),
        ("agy", AGY),
        ("muse", NOOP),
        ("uv", UV),
        ("herdr", NOOP),
    ):
        _write_executable(image_bin / name, body)
    return install_script


def _exec_installer(
    tmp_path: Path,
    install_script: Path,
    *,
    fail_on: str | None = None,
    sudo_fix_chown: bool = False,
    agy_auth: str = "authenticated",
    agy_sentinel: str = "",
) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    stub_dir = tmp_path / "stubs"
    home = tmp_path / "home"

    env = {
        **os.environ,
        "HOME": str(home),
        "PI_CODING_AGENT_DIR": str(home / ".pi" / "agent"),
        # 削除先を一時 HOME に固定する（呼び出し元の XDG の下を消させない）。
        "XDG_CONFIG_HOME": str(home / ".config"),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_STUB_DIR": str(stub_dir),
        "HERDR_ENV": "0",
        "FAKE_AGY_AUTH": agy_auth,
        "FAKE_AGY_SENTINEL": agy_sentinel,
        "FAKE_AGY_MODELS_MARKER": str(tmp_path / "agy-models-hit"),
        "FAKE_AGY_PLUGIN_MARKER": str(tmp_path / "agy-plugin-hit"),
        "FAKE_XRIFT_HIT": str(tmp_path / "xrift-hit"),
        "FAKE_XRIFT_INSTALLED_VERSION": str(tmp_path / "xrift-installed-version"),
        "FAKE_UV_PREPARE_HIT": str(tmp_path / "uv-prepare-hit"),
        # workspace cleanup は dry-run に固定し、テストから実ファイルを消させない。
        "AGENT_WORKSPACE_CLEANUP_TMP_ROOT": str(tmp_path / "cleanup"),
        "AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS": "0",
        "AGENT_WORKSPACE_CLEANUP_DRY_RUN": "1",
    }
    if fail_on is not None:
        env["FAKE_FAIL_ON"] = fail_on
        env["FAKE_FAIL_HIT"] = str(tmp_path / "fail-hit")
    if sudo_fix_chown:
        env["FAKE_SUDO_FIX_CHOWN"] = "1"
    return subprocess.run(
        ["bash", str(install_script)],
        cwd=install_script.parent.parent,
        env=env,
        capture_output=True,
        text=True,
    )


def _run_installer(
    tmp_path: Path,
    *,
    fail_on: str | None = None,
    sudo_fix_chown: bool = False,
    agy_auth: str = "authenticated",
    agy_sentinel: str = "",
) -> subprocess.CompletedProcess[str]:
    install_script = _prepare_installer(tmp_path)
    return _exec_installer(
        tmp_path,
        install_script,
        fail_on=fail_on,
        sudo_fix_chown=sudo_fix_chown,
        agy_auth=agy_auth,
        agy_sentinel=agy_sentinel,
    )


def test_run_isolates_pi_agent_dir_from_the_caller_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # install 中に agent dir を書き換える処理（pi-mcp-adapter 撤去で settings.json の
    # -builtin:mcp を取り除く掃除）は、テストが隔離した PI_CODING_AGENT_DIR 側へ
    # 向かい、呼び出し元が指していた同名ファイルは無改変でなければならない。
    caller_agent_dir = tmp_path / "caller-agent"
    caller_settings = caller_agent_dir / "settings.json"
    caller_agent_dir.mkdir(parents=True)
    original = '{"extensions":["-builtin:mcp"],"keep":"caller"}\n'
    caller_settings.write_text(original)
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(caller_agent_dir))

    isolated_agent_dir = tmp_path / "home/.pi/agent"
    isolated_agent_dir.mkdir(parents=True)
    isolated_settings = isolated_agent_dir / "settings.json"
    isolated_settings.write_text('{"extensions":["-builtin:mcp"]}\n')

    result = _run_installer(tmp_path)

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert caller_settings.read_text() == original
    assert json.loads(isolated_settings.read_text()) == {"extensions": []}


def test_run_skips_agy_plugins_when_signed_out_without_leaking_diagnostics(tmp_path: Path) -> None:
    sentinel = f"private-diagnostic-{tmp_path.name}"
    result = _run_installer(tmp_path, agy_auth="unauthenticated", agy_sentinel=sentinel)

    assert (tmp_path / "agy-models-hit").exists()
    assert not (tmp_path / "agy-plugin-hit").exists()
    assert result.returncode == 0
    assert sentinel not in result.stdout
    assert sentinel not in result.stderr


# 失敗しても後で気付けない導入物だけに、1 か所ずつ失敗を注入する。値は fake が受け取る「コマンド名 引数」の一部。
# 使った時点の command not found や直後の確認で止まる導入物は対象にしない。
FAIL_LOUD_INJECTIONS = (
    "claude plugin install",
    "agy plugin install",
    "pi install --approve git:",
    "herdrdev/herdr",
    "vercel-labs/skills@find-skills",
    "nanaism/yomiyasu",
    "GoogleChrome/modern-web-guidance",
)


@pytest.mark.parametrize("fail_on", FAIL_LOUD_INJECTIONS)
def test_run_fails_when_an_install_fails(tmp_path: Path, fail_on: str) -> None:
    # 失敗を成功扱いにすると、プラグイン・Pi の拡張・スキルが黙って無いまま動く。
    result = _run_installer(tmp_path, fail_on=fail_on)
    assert (tmp_path / "fail-hit").exists(), f"no call matched {fail_on!r}:\n{result.stderr}"
    assert result.returncode != 0, result.stderr


def test_run_keeps_edited_launcher_configs(tmp_path: Path) -> None:
    # ~/.pi は bind mount でリビルドの後も残る。利用者が編集したランチャーの tier 設定を置き換えず、
    # 無いものだけを置く。
    sources = sorted((DEVCONTAINER_DIR / "pi-superagents").glob("*.json"))
    assert len(sources) >= 2
    launcher_root = tmp_path / "home/.pi/agent/extensions/subagent.d"
    edited: dict[Path, bytes] = {}
    for source in sources[1:]:
        config = launcher_root / source.stem / "config.json"
        config.parent.mkdir(parents=True)
        config.write_text('{"edited": true}\n')
        edited[config] = config.read_bytes()

    result = _run_installer(tmp_path)

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    # 置かなかった 1 件は雛形で置かれる（setup が実際に走ったことの確認）。
    assert (launcher_root / sources[0].stem / "config.json").read_bytes() == sources[0].read_bytes()
    assert {path: path.read_bytes() for path in edited} == edited


def test_run_keeps_the_shared_configs_from_ctx7_setup(tmp_path: Path) -> None:
    # ctx7 setup は bind mount した共有の ~/.claude.json・~/.codex へ MCP の設定を書き込む（fake も同じ）。
    home = tmp_path / "home"
    claude_json = home / ".claude.json"
    codex_config = home / ".codex" / "config.toml"
    codex_config.parent.mkdir(parents=True)
    claude_json.write_text('{"keep": "user"}\n')
    codex_config.write_text('model = "user"\n')

    result = _run_installer(tmp_path)

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert claude_json.read_text() == '{"keep": "user"}\n'
    assert codex_config.read_text() == 'model = "user"\n'


@pytest.mark.skipif(
    os.geteuid() == 0,
    reason="test -w returns true regardless of mode under euid 0",
)
def test_run_recovers_non_writable_dirs_without_changing_children(tmp_path: Path) -> None:
    # 対象ディレクトリだけを chown して回復する。再帰すると、配下のホスト側データの
    # 所有者まで変わる。fake の chown は再帰なら配下の mode も変える。
    directories = [tmp_path / "home/.local/share", tmp_path / "home/.gemini"]
    for directory in directories:
        host_data = directory / "host-data"
        host_data.mkdir(parents=True)
        host_file = host_data / "data.txt"
        host_file.write_text("host\n")
        host_file.chmod(0o444)
        host_data.chmod(0o555)
        directory.chmod(0o555)
    try:
        result = _run_installer(tmp_path, sudo_fix_chown=True)
        assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        for directory in directories:
            assert os.access(directory, os.W_OK)
            assert stat.S_IMODE((directory / "host-data").stat().st_mode) == 0o555
            assert stat.S_IMODE((directory / "host-data/data.txt").stat().st_mode) == 0o444
            assert (directory / "host-data/data.txt").read_text() == "host\n"
    finally:
        for directory in directories:
            (directory / "host-data").chmod(0o755)
            directory.chmod(0o755)


# --- pi-distill 撤去（関数単体 + fake pi） -------------------------------------


def _function_script(tmp_path: Path, name: str) -> Path:
    """install_beforehand.bash から関数 `name` の定義だけを取り出し、呼び出しを足したスクリプト。"""
    # test-pi-superagents.bash の awk と同じく、定義行から最初の行頭 } までを取り出す。
    definition = re.search(rf"(?ms)^{name}\(\) \{{$.*?^\}}", _install_text())
    assert definition is not None, f"{name}() must be defined in install_beforehand.bash"
    script = tmp_path / f"{name}.bash"
    script.write_text(f"{definition.group(0)}\n{name}\n")
    return script


# settings に未登録（一覧は空）の状態を再現する。remove は実物と同じく、管理マニフェスト
# から記載を取り除いたうえで「No matching package found」相当の exit 1 を返す。
DISTILL_PI = """\
#!/bin/bash
if [ "${1:-}" = "remove" ]; then
    for manifest in "${FAKE_NPM_DIR}/package.json" "${FAKE_NPM_DIR}/package-lock.json"; do
        [ -f "${manifest}" ] || continue
        grep -v -- "${2#npm:}" "${manifest}" > "${manifest}.tmp" || true
        mv "${manifest}.tmp" "${manifest}"
    done
    exit 1
fi
exit 0
"""


def test_remove_pi_distill_expands_tilde_agent_dir(tmp_path: Path) -> None:
    # pi は PI_CODING_AGENT_DIR の先頭の ~ をホームへ展開する。installer が展開せずに
    # マニフェストを探すと、マニフェストにだけ残った pi-distill を見落として
    # `pi update --extensions` での復活を許す。関数だけを取り出して検証する。
    fragment = _function_script(tmp_path, "remove_pi_distill")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(bin_dir / "pi", DISTILL_PI)

    home = tmp_path / "home"
    npm_dir = home / ".pi" / "agent" / "npm"
    npm_dir.mkdir(parents=True)
    package_json = npm_dir / "package.json"
    package_lock = npm_dir / "package-lock.json"
    package_json.write_text('{\n  "dependencies": {\n    "pi-distill": "^1.9.2"\n  }\n}\n')
    package_lock.write_text('{\n  "packages": {\n    "node_modules/pi-distill": {}\n  }\n}\n')

    # cwd にはリテラルの ~ ディレクトリが無いので、展開しなければマニフェストは見つからない。
    result = subprocess.run(
        ["bash", str(fragment)],
        cwd=tmp_path,
        env={
            **os.environ,
            "HOME": str(home),
            "PI_CODING_AGENT_DIR": "~/.pi/agent",
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_NPM_DIR": str(npm_dir),
        },
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "pi-distill" not in package_json.read_text()
    assert "pi-distill" not in package_lock.read_text()


# --- pi-lens 撤去（関数単体 + fake pi） ----------------------------------------

# 一覧は FAKE_REGISTRY の行。remove は実物と同じく、一覧に無くても管理マニフェストから記載を
# 取り除いたうえで「No matching package found」相当の exit 1 を返す。FAKE_KEEP に registry か
# manifest を指定すると、その側だけ消さずに残す（撤去後も残る場合の再現）。
LENS_PI = """\
#!/bin/bash
case "${1:-}" in
list)
    [ -z "${FAKE_FAIL_LIST:-}" ] || exit 1
    cat "${FAKE_REGISTRY}"
    ;;
remove)
    listed=0
    grep -qxF -- "$2" "${FAKE_REGISTRY}" && listed=1
    if [ "${FAKE_KEEP:-}" != registry ]; then
        grep -vxF -- "$2" "${FAKE_REGISTRY}" > "${FAKE_REGISTRY}.tmp" || true
        mv "${FAKE_REGISTRY}.tmp" "${FAKE_REGISTRY}"
    fi
    if [ "${FAKE_KEEP:-}" != manifest ]; then
        for manifest in "${FAKE_NPM_DIR}/package.json" "${FAKE_NPM_DIR}/package-lock.json"; do
            [ -f "${manifest}" ] || continue
            grep -v -- "${2#npm:}" "${manifest}" > "${manifest}.tmp" || true
            mv "${manifest}.tmp" "${manifest}"
        done
    fi
    [ "${listed}" -eq 1 ] || exit 1
    ;;
esac
exit 0
"""


@dataclass(frozen=True)
class _PiAfter:
    result: subprocess.CompletedProcess[str]
    registry: list[str]
    manifests: list[str]


def _run_remove_pi_lens(
    tmp_path: Path, *, registry: list[str], manifests: bool, keep: str | None = None, fail_list: bool = False
) -> _PiAfter:
    script = _function_script(tmp_path, "remove_pi_lens")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(bin_dir / "pi", LENS_PI)
    home = tmp_path / "home"
    npm_dir = home / ".pi" / "agent" / "npm"
    if manifests:
        npm_dir.mkdir(parents=True)
        (npm_dir / "package.json").write_text(
            '{\n  "dependencies": {\n    "pi-lens": "^4.4.3",\n    "pi-simplify": "^0.3.0"\n  }\n}\n'
        )
        (npm_dir / "package-lock.json").write_text(
            '{\n  "packages": {\n    "node_modules/pi-lens": {},\n    "node_modules/pi-simplify": {}\n  }\n}\n'
        )
    else:
        # 新しく作った環境。pi が管理する npm ディレクトリもまだ無い。
        home.mkdir()
    registry_file = tmp_path / "registry"
    registry_file.write_text("".join(f"{line}\n" for line in registry))
    env = {
        **os.environ,
        "HOME": str(home),
        # pi は先頭の ~ をホームへ展開する。展開しないとマニフェストにだけ残った pi-lens を見落とす。
        "PI_CODING_AGENT_DIR": "~/.pi/agent",
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_REGISTRY": str(registry_file),
        "FAKE_NPM_DIR": str(npm_dir),
    }
    if keep is not None:
        env["FAKE_KEEP"] = keep
    if fail_list:
        env["FAKE_FAIL_LIST"] = "1"
    # cwd にはリテラルの ~ ディレクトリが無いので、展開しなければマニフェストは見つからない。
    result = subprocess.run(["bash", str(script)], cwd=tmp_path, env=env, capture_output=True, text=True)
    return _PiAfter(
        result=result,
        registry=registry_file.read_text().splitlines(),
        manifests=[path.read_text() for path in sorted(npm_dir.glob("package*.json"))],
    )


def test_remove_pi_lens_clears_a_manifest_only_remnant(tmp_path: Path) -> None:
    # 一覧に無くマニフェストにだけ残った pi-lens も、実体で判定して撤去する。pi remove が exit 1 を
    # 返すので、終了コードで判定すると見落とす。ほかのパッケージには触らない。
    after = _run_remove_pi_lens(tmp_path, registry=["npm:pi-simplify"], manifests=True)

    assert after.result.returncode == 0, f"stdout:\n{after.result.stdout}\nstderr:\n{after.result.stderr}"
    assert after.registry == ["npm:pi-simplify"]
    assert len(after.manifests) == 2
    for text in after.manifests:
        assert "pi-lens" not in text
        assert "pi-simplify" in text


@pytest.mark.parametrize("keep", ["registry", "manifest"])
def test_remove_pi_lens_fails_when_pi_lens_remains(tmp_path: Path, keep: str) -> None:
    # 撤去後も一覧かマニフェストに残っていたら、Dev Container の作成を止める。
    after = _run_remove_pi_lens(tmp_path, registry=["npm:pi-simplify", "npm:pi-lens"], manifests=True, keep=keep)

    assert after.result.returncode != 0, after.result.stderr


def test_remove_pi_lens_fails_when_pi_list_fails(tmp_path: Path) -> None:
    # 一覧を取れないのを「登録なし」と取り違えると、登録だけに残った pi-lens を撤去せずに成功扱いにする。
    after = _run_remove_pi_lens(tmp_path, registry=["npm:pi-lens"], manifests=False, fail_list=True)

    assert after.result.returncode != 0, after.result.stderr


def test_run_removes_the_retired_agent_runner_files(tmp_path: Path) -> None:
    agent_runner_dir = tmp_path / "home" / ".config" / "agent-runner"
    agent_runner_dir.mkdir(parents=True)
    external_toml = tmp_path / "external.toml"
    external_toml.write_text("sentinel")
    config_toml = agent_runner_dir / "config.toml"
    keys_env = agent_runner_dir / "keys.env"
    other_txt = agent_runner_dir / "other.txt"
    config_toml.symlink_to(external_toml)
    keys_env.symlink_to(tmp_path / "missing.env")
    other_txt.write_text("keep\n")

    install_script = _prepare_installer(tmp_path)
    first = _exec_installer(tmp_path, install_script)

    assert first.returncode == 0, f"stdout:\n{first.stdout}\nstderr:\n{first.stderr}"
    assert not os.path.lexists(config_toml)
    assert not os.path.lexists(keys_env)
    assert external_toml.read_text() == "sentinel"
    assert other_txt.read_text() == "keep\n"
    assert agent_runner_dir.is_dir()

    second = _exec_installer(tmp_path, install_script)

    assert second.returncode == 0, f"stdout:\n{second.stdout}\nstderr:\n{second.stderr}"
    assert not os.path.lexists(config_toml)
    assert not os.path.lexists(keys_env)
    assert external_toml.read_text() == "sentinel"
    assert other_txt.read_text() == "keep\n"
    assert agent_runner_dir.is_dir()


# --- XRift CLI の導入（#1203） ----------------------------------------------


def test_xrift_installer_rejects_version_mismatch(tmp_path: Path) -> None:
    # 版照合が成功扱いになると、取得する版と異なる XRift が黙って使われる。fake npm の成功と
    # fake xrift の異なる版を注入し、版照合が実際に通った経路（fake xrift の呼び出し記録）を
    # 通って入口が非 0 になることを確かめる。入口が存在しないだけでは通さない。
    installer = DEVCONTAINER_DIR / "install-xrift.bash"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(bin_dir / "curl", CURL)
    _write_executable(bin_dir / "npm", NPM)
    _write_executable(bin_dir / "xrift", XRIFT)
    home = tmp_path / "home"
    home.mkdir()
    sentinel = f"private-diagnostic-{tmp_path.name}"

    result = subprocess.run(
        ["bash", str(installer)],
        cwd=tmp_path,
        env={
            **os.environ,
            "HOME": str(home),
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_XRIFT_HIT": str(tmp_path / "xrift-hit"),
            "FAKE_XRIFT_INSTALLED_VERSION": str(tmp_path / "xrift-installed-version"),
            "FAKE_XRIFT_VERSION_SUFFIX": "-mismatch",
            "FAKE_XRIFT_SENTINEL": sentinel,
        },
        capture_output=True,
        text=True,
    )

    assert (tmp_path / "xrift-hit").exists(), f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert result.returncode != 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    # npm・xrift の生の出力（秘密を含みうる）を診断へ流さない。
    assert sentinel not in result.stdout
    assert sentinel not in result.stderr


def test_xrift_fetch_failure_does_not_stop_prepare(tmp_path: Path) -> None:
    # XRift の取得失敗でコンテナ作成を止めない。npm の失敗マーカーが残り、失敗後に xrift を
    # 呼ばず（呼び出しマーカーが無い）、workspace prepare まで進んで全体は成功で終える。
    result = _run_installer(tmp_path, fail_on="npm install -g @xrift/cli")

    assert (tmp_path / "fail-hit").exists(), f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert not (tmp_path / "xrift-hit").exists(), f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert (tmp_path / "uv-prepare-hit").exists(), f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"


# --- user-skills（#856） ------------------------------------------------------

USER_SKILLS = DEVCONTAINER_DIR / "user-skills.py"

# プラグイン確認用の fake claude。一覧は空。
CLAUDE_NO_PLUGINS = """\
#!/bin/bash
printf '[]\\n'
exit 0
"""


def _run_user_skills(
    tmp_path: Path, args: list[str], *, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    _write_executable(bin_dir / "npx", NPX)
    _write_executable(bin_dir / "claude", CLAUDE_NO_PLUGINS)
    env = {k: v for k, v in os.environ.items() if k not in {"XDG_STATE_HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME"}}
    env.update(
        {
            "HOME": str(home),
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_SKILLS_HIT": str(tmp_path / "skills-hit"),
        }
    )
    if extra_env is not None:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(USER_SKILLS), *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )


def test_user_skills_refuses_unknown_same_name_skill(tmp_path: Path) -> None:
    # skills add -y は同名の導入先を確認なしで消して作り直す。導入記録が無く管理元を確かめられない
    # パスは、npx を呼ぶ前に止まり、利用者のファイルを残さなければならない。失敗は使い方誤り（2）では
    # なく失敗（1）で報告する（スクリプトが無いだけの状態と区別する）。
    skill_dir = tmp_path / "home/.agents/skills/yomiyasu"
    skill_dir.mkdir(parents=True)
    user_file = skill_dir / "SKILL.md"
    user_file.write_text("user's own skill\n")

    result = _run_user_skills(tmp_path, ["install-yomiyasu"])

    assert result.returncode == 1, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert not (tmp_path / "skills-hit").exists(), "npx must not be called"
    assert user_file.read_text() == "user's own skill\n"


def test_user_skills_rejects_copied_claude_entry(tmp_path: Path) -> None:
    # CLI が installed・終了コード 0 を返しても、Claude Code 向けがコピーだと実体の更新を
    # 追わないので、成功扱いにしない。
    result = _run_user_skills(tmp_path, ["install-yomiyasu"], extra_env={"FAKE_SKILLS_CLAUDE_MODE": "copy"})

    assert (tmp_path / "skills-hit").exists(), f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    # 使い方誤り（2）ではなく失敗（1）で報告する（成功する経路の事後確認で止まったことの切り分け）。
    assert result.returncode == 1, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"


def test_user_skills_refetches_managed_yomiyasu(tmp_path: Path) -> None:
    # 導入済みであることを理由に取得を飛ばすと、Rebuild・update() が黙って古い版を使い続ける。
    # 管理下の記録・実体・相対リンクがあっても npx を呼び、記録の commit を新しい値にする。
    home = tmp_path / "home"
    skill_dir = home / ".agents/skills/yomiyasu"
    (skill_dir / "scripts").mkdir(parents=True)
    (skill_dir / "references").mkdir()
    (skill_dir / "SKILL.md").write_text("managed skill\n")
    claude_skills = home / ".claude/skills"
    claude_skills.mkdir(parents=True)
    (claude_skills / "yomiyasu").symlink_to("../../.agents/skills/yomiyasu")
    lock = home / ".agents/.skill-lock.json"
    lock.write_text(
        json.dumps({"version": 3, "skills": {"yomiyasu": {"source": "nanaism/yomiyasu", "commit": "old"}}})
    )

    result = _run_user_skills(tmp_path, ["install-yomiyasu"], extra_env={"FAKE_SKILLS_COMMIT": "new"})

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert (tmp_path / "skills-hit").exists(), "the fetch must not be skipped"
    assert json.loads(lock.read_text())["skills"]["yomiyasu"]["commit"] == "new"


def test_user_skills_keeps_other_lock_records(tmp_path: Path) -> None:
    # CLI が元の記録を引き継げず、ほかのスキルの記録を消して書き戻した場合、それを反映すると
    # ホスト側のスキルの管理情報が黙って失われる。共有の記録のバイト列を変えない。
    # 失敗は使い方誤り（2）ではなく失敗（1）で報告する。マーカーで「npx の前に止まった」のではなく
    # 「CLI の書き戻しを保護が止めた」ことを区別する。
    lock = tmp_path / "home/.agents/.skill-lock.json"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"version": 3, "skills": {"other": {"source": "example/other", "commit": "keep"}}}))
    before = lock.read_bytes()

    result = _run_user_skills(tmp_path, ["install-yomiyasu"], extra_env={"FAKE_SKILLS_DROP_OTHERS": "1"})

    assert (tmp_path / "skills-hit").exists(), f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert result.returncode == 1, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert lock.read_bytes() == before
