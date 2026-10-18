"""インストーラの進捗ログと fail-loud の仕様テスト。

Dev Container の rebuild 中に VS Code のウィンドウを閉じるとコンテナが停止し、
postCreate のプロセスはその場で kill される。次に同じコンテナを開いても
postCreate は再実行されないため、どのステップまで進んだのかが出力に残っていないと
復旧の手掛かりが無くなる（2026-09-13 の実インシデント）。

`.devcontainer/install_beforehand.bash` について次を固定する。

- 各ステップの開始が `[install_beforehand] [n/total] <label>` の1行で出る
- 失敗したステップは `ERROR` 行を残して exit 非ゼロで打ち切り、後続ステップを走らせない
- 外部コマンドを呼ぶステップは必ず失敗判定を持つ（失敗を成功扱いにする経路を残さない）

完走と打ち切りの両方は、`sudo` / `apt` / `npm` / `curl` / `pi` / `dsh` などを
fake に差し替えた一時 HOME で実際にスクリプトを走らせて検証する。スクリプトは
`tools.test_support` のワークスペースの fixture に `.devcontainer` と `scripts` を写して
実行し、この checkout の root（旧 `public/` の撤去の対象）では実行しない。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.test_support.repos import create_workspace

DEVCONTAINER_DIR = Path(__file__).resolve().parents[3] / ".devcontainer"
INSTALL_SCRIPT = DEVCONTAINER_DIR / "install_beforehand.bash"


def _install_text() -> str:
    return INSTALL_SCRIPT.read_text()


def _pinned_version(name: str) -> str:
    """スクリプトが `readonly <name>="..."` で固定した版（版の値はテストに写さない）。"""
    match = re.search(rf'(?m)^readonly {name}="([^"]+)"$', _install_text())
    assert match is not None, f"{name} must be declared"
    return match.group(1)


def _declared_step_labels() -> list[str]:
    """スクリプトの `step "..."` 呼び出しの順に並んだ手順名（手順名と総数はテストに写さない）。"""
    labels = re.findall(r'(?m)^step "([^"]+)"$', _install_text())
    assert labels, "install_beforehand.bash must announce its steps with step"
    return labels


def _launchers() -> list[Path]:
    """`.devcontainer/` にある拡張子の無い実行ファイル（pi のランチャー）。"""
    launchers = sorted(
        path for path in DEVCONTAINER_DIR.iterdir() if path.is_file() and not path.suffix and os.access(path, os.X_OK)
    )
    assert launchers, "no launcher found in .devcontainer"
    return launchers


# --- 実行の検証（fake ツール + 一時 HOME） ------------------------------------


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


# inventory は無効のまま、Web の provider 設定は解決済みという
# happy-path の dump。install script の fail-loud 検証を通過させる。
DUMP_CONFIG_DISABLED = """\
- id: agent
  name: '@deepseek-ai/dsh-agent'
- id: plugin-package-inventory-deepseek
  name: '@deepseek-ai/dsh-plugin-package-inventory-deepseek'
  config:
    enabled: false
- id: llm-commandcode
  name: '@mars-sea/dsh-commandcode-provider'
  config:
    apiKeyEnv: COMMANDCODE_API_KEY
    apiBase: https://api.commandcode.ai
    webSearch: false
- id: llm-pi-ai
  config:
    providers:
      opencode-go:
        apiKeyEnv: OPENCODE_API_KEY
        models:
          - id: deepseek-v4.1-flash
- id: agent-default-model
  config:
    provider: opencode-go
    model: deepseek-v4.1-flash
    reasoningEffort: max
"""

# FAKE_FAIL_ON に「コマンド名 引数」の一部を指定すると、一致した呼び出しだけを失敗させる。
FAIL_HOOK = """\
if [ -n "${FAKE_FAIL_ON:-}" ] && [[ "${0##*/} $*" == *"${FAKE_FAIL_ON}"* ]]; then
    printf 'injected failure: %s %s\\n' "${0##*/}" "$*" >&2
    exit 1
fi
"""

SUDO = (
    "#!/bin/bash\n"
    + FAIL_HOOK
    + """\
printf 'sudo %s\\n' "$*" >> "${FAKE_CALLS}"
if [ "${1:-}" = "chown" ] && [ -n "${FAKE_SUDO_FIX_CHOWN:-}" ]; then
    # 実権限の代わりに、chown 成功がもたらす「書き込み可能」状態を再現する。
    chmod 0755 "${3:-}"
    exit 0
fi
exec "$@"
"""
)

NOOP = """\
#!/bin/bash
exit 0
"""

NPM = (
    "#!/bin/bash\n"
    + FAIL_HOOK
    + """\
printf 'npm %s\\n' "$*" >> "${FAKE_CALLS}"
exit 0
"""
)

NPX = "#!/bin/bash\n" + FAIL_HOOK + "exit 0\n"

ZSH = "#!/bin/bash\n" + FAIL_HOOK + "exit 0\n"

CAT = "#!/bin/bash\n" + FAIL_HOOK + 'exec /bin/cat "$@"\n'

PI = (
    "#!/bin/bash\n"
    + FAIL_HOOK
    + """\
printf 'pi %s\\n' "$*" >> "${FAKE_CALLS}"
if [ "${1:-}" = "list" ]; then
    printf 'npm:@teelicht/pi-superagents\\n'
fi
exit 0
"""
)

# プロジェクトの準備は uv で tools.workspace prepare を呼ぶ仕様のため、uv の呼び出し cwd と引数を記録する。
UV = (
    "#!/bin/bash\n"
    + FAIL_HOOK
    + """\
printf 'uv cwd=%s args=%s\\n' "$PWD" "$*" >> "${FAKE_CALLS}"
exit 0
"""
)

DSH = """\
#!/bin/bash
printf 'dsh %s\\n' "$*" >> "${FAKE_CALLS}"
if [ "${1:-}" != "--version" ] && [[ "$*" != *"--profile web"* ]]; then
    printf 'Only the web profile is available: %s\\n' "$*" >&2
    exit 64
fi
for arg in "$@"; do
    case "${arg}" in
    --version)
        printf '%s\\n' "${FAKE_DSH_VERSION}"
        exit 0
        ;;
    --dump-config)
        cat "${FAKE_DSH_DUMP_CONFIG}"
        exit 0
        ;;
    esac
done
exit 0
"""

CTX7 = """\
#!/bin/bash
printf 'ctx7 %s\\n' "$*" >> "${FAKE_CALLS}"
for arg in "$@"; do
    case "${arg}" in
    --version)
        printf '%s\\n' "${FAKE_CTX7_VERSION}"
        exit 0
        ;;
    esac
done
exit 0
"""

# curl はインストーラ本体を stdout へ流す。実インストーラの代わりに、必要な
# 実行ファイルだけを作るスタブを流す。
CURL = (
    "#!/bin/bash\n"
    + FAIL_HOOK
    + """\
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
*claude.ai*) cat "${FAKE_STUB_DIR}/claude.sh" ;;
*x.ai*) cat "${FAKE_STUB_DIR}/grok.sh" ;;
*cursor.com*) cat "${FAKE_STUB_DIR}/cursor.sh" ;;
*devin.ai*) cat "${FAKE_STUB_DIR}/devin.sh" > "${output}" ;;
*herdr.dev*) cat "${FAKE_STUB_DIR}/herdr.sh" ;;
*)
    if [ -n "${output}" ]; then
        printf 'dummy archive\\n' > "${output}"
    fi
    ;;
esac
exit 0
"""
)

# gitleaks の tarball 展開だけは本物の tar を通せないので、中身の代わりに
# `gitleaks version` が成功するスクリプトを置く。
TAR = """\
#!/bin/bash
directory="."
while [ "$#" -gt 0 ]; do
    case "$1" in
    -C)
        shift
        directory="$1"
        ;;
    esac
    shift
done
printf '#!/bin/bash\\nprintf "0.0.0\\\\n"\\n' > "${directory}/gitleaks"
exit 0
"""

CP = "#!/bin/bash\n" + FAIL_HOOK + 'exec /bin/cp "$@"\n'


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


def _run_installer(
    tmp_path: Path,
    *,
    install_script: Path | None = None,
    cwd: Path | None = None,
    fail_on: str | None = None,
    sudo_fix_chown: bool = False,
    merge_output: bool = False,
    ctx7_version: str | None = None,
    hide_ctx7: bool = False,
) -> subprocess.CompletedProcess[str]:
    if install_script is None:
        install_script = _fixture_root(tmp_path / "fixture") / ".devcontainer" / "install_beforehand.bash"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub_dir = tmp_path / "stubs"
    stub_dir.mkdir()
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)

    for name, body in (
        ("sudo", SUDO),
        ("apt", NOOP),
        ("perl", NOOP),
        ("locale-gen", NOOP),
        ("curl", CURL),
        ("tar", TAR),
        ("sha256sum", NOOP),
        ("npx", NPX),
        ("cat", CAT),
        ("uv", UV),
        ("zsh", ZSH),
        ("claude", NOOP),
        ("npm", NPM),
        ("pi", PI),
        ("dsh", DSH),
        ("cp", CP),
    ):
        _write_executable(bin_dir / name, body)
    base_path = os.environ["PATH"]
    if hide_ctx7:
        # 開発環境では実物の ctx7 が PATH の後ろにあり得る。そのディレクトリごと外して「PATH に無い」を再現する。
        base_path = os.pathsep.join(
            entry for entry in base_path.split(os.pathsep) if not os.access(Path(entry) / "ctx7", os.X_OK)
        )
    else:
        _write_executable(bin_dir / "ctx7", CTX7)
    for name, tool in (
        ("claude.sh", "claude"),
        ("grok.sh", "grok"),
        ("cursor.sh", "cursor-agent"),
        ("devin.sh", "devin"),
        ("herdr.sh", "herdr"),
    ):
        (stub_dir / name).write_text(_stub(tool))

    dump_config = tmp_path / "dump-config.yml"
    dump_config.write_text(DUMP_CONFIG_DISABLED)

    env = {
        **os.environ,
        "HOME": str(home),
        "PI_CODING_AGENT_DIR": str(home / ".pi" / "agent"),
        # agent-runner の雛形の配置先を一時 HOME に固定する（呼び出し元の XDG_CONFIG_HOME へ書かない）。
        "XDG_CONFIG_HOME": str(home / ".config"),
        "PATH": f"{bin_dir}:{base_path}",
        "FAKE_CALLS": str(tmp_path / "calls.log"),
        "FAKE_STUB_DIR": str(stub_dir),
        "FAKE_DSH_VERSION": _pinned_version("DSH_VERSION"),
        # fake の `ctx7 --version` の出力。既定はスクリプトが固定した版。
        "FAKE_CTX7_VERSION": ctx7_version if ctx7_version is not None else _pinned_version("CTX7_CLI_VERSION"),
        "FAKE_DSH_DUMP_CONFIG": str(dump_config),
        # workspace cleanup は dry-run に固定し、テストから実ファイルを消させない。
        "AGENT_WORKSPACE_CLEANUP_TMP_ROOT": str(tmp_path / "cleanup"),
        "AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS": "0",
        "AGENT_WORKSPACE_CLEANUP_DRY_RUN": "1",
    }
    if fail_on is not None:
        env["FAKE_FAIL_ON"] = fail_on
    if sudo_fix_chown:
        env["FAKE_SUDO_FIX_CHOWN"] = "1"
    # merge_output では stderr を stdout へ合流させ、手順の開始行と失敗の出力の前後関係を残す。
    return subprocess.run(
        ["bash", str(install_script)],
        cwd=str(cwd) if cwd is not None else install_script.parent.parent,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if merge_output else subprocess.PIPE,
        text=True,
    )


def _announced_steps(stdout: str) -> list[tuple[int, int, str]]:
    pattern = r"(?m)^\[install_beforehand\] \[\s*(\d+)/(\d+)\] (.+)$"
    return [(int(index), int(total), label) for index, total, label in re.findall(pattern, stdout)]


def test_run_from_other_cwd_prepares_projects_from_the_workspace_root(tmp_path: Path) -> None:
    # 親 root にアプリ用 project が無くても初期化が完走し、プロジェクトの準備は workspace root から
    # tools/devenv の locked 環境で tools.workspace prepare を呼ぶことを見る。
    root = _fixture_root(tmp_path / "repos")
    assert not any((root / name).exists() for name in ("pyproject.toml", "uv.lock", "package.json"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    result = _run_installer(run_dir, install_script=root / ".devcontainer" / "install_beforehand.bash", cwd=elsewhere)
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert (
        f"uv cwd={root} args=run --project {root / 'tools/devenv'} --locked python -m tools.workspace prepare"
        in (run_dir / "calls.log").read_text().splitlines()
    )


def test_run_announces_every_step_and_completes(tmp_path: Path) -> None:
    # リビルド前の古いランチャーを置いておき、毎回上書きで配置されることも確かめる。
    local_bin = tmp_path / "home/.local/bin"
    local_bin.mkdir(parents=True)
    for launcher in _launchers():
        (local_bin / launcher.name).write_text("# stale launcher\n")
    root = _fixture_root(tmp_path / "fixture")

    result = _run_installer(tmp_path, install_script=root / ".devcontainer" / "install_beforehand.bash")

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    labels = _declared_step_labels()
    assert _announced_steps(result.stdout) == [
        (index, len(labels), label) for index, label in enumerate(labels, start=1)
    ]
    assert "ERROR:" not in result.stderr
    # 拡張子の無い実行ファイルをランチャーとみなし、すべてが同じ内容で配置される（一覧は写さない）。
    for launcher in _launchers():
        placed = local_bin / launcher.name
        assert placed.read_bytes() == launcher.read_bytes(), launcher.name
        assert os.access(placed, os.X_OK), launcher.name
    # 掃除は checkout のスクリプトへの symlink から、指定した root に対して実行される。
    cleanup = tmp_path / "home/bin/cleanup-workspace.bash"
    assert cleanup.is_symlink()
    assert cleanup.resolve() == (root / ".devcontainer" / "cleanup-workspace.bash").resolve()
    assert f"(root={tmp_path / 'cleanup'})" in result.stdout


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


# 外部コマンドの呼び出しごとに 1 か所ずつ失敗を注入する。値は fake が受け取る「コマンド名 引数」の一部。
FAIL_LOUD_INJECTIONS = (
    "sudo apt install",
    "sudo locale-gen",
    "https://claude.ai/",
    "claude plugin marketplace add",
    "claude plugin install",
    "npm install -g @openai/codex",
    "https://x.ai/",
    "https://cursor.com/",
    "npm install -g --ignore-scripts @earendil-works/pi-coding-agent",
    "npm install -g ctx7@",
    "pi install --approve git:",
    # 引数まで含めて照合し、--if-absent（利用者が編集した tier 設定を上書きしない）も確かめる。
    "zsh scripts/setup_pi_superagents.zsh --if-absent",
    "herdrdev/herdr",
    "vercel-labs/skills@find-skills",
    "https://astral.sh/",
    "https://starship.rs/",
    "cp .devcontainer/starship.toml",
    "cp .devcontainer/herdr-git-status.bash",
    "cat .devcontainer/zshrc.txt",
    "cp .devcontainer/herdr.toml",
    "tools.workspace prepare",
)


@pytest.mark.parametrize("fail_on", FAIL_LOUD_INJECTIONS)
def test_run_stops_at_the_step_whose_command_fails(tmp_path: Path, fail_on: str) -> None:
    # 失敗を成功扱いにせず、ERROR 行を残して打ち切り、後続の手順を始めない。
    result = _run_installer(tmp_path, fail_on=fail_on, merge_output=True)
    lines = result.stdout.splitlines()
    injected = next((index for index, line in enumerate(lines) if line.startswith("injected failure: ")), None)
    assert injected is not None, f"no call matched {fail_on!r}:\n{result.stdout}"
    assert result.returncode != 0, result.stdout
    after = "\n".join(lines[injected + 1 :])
    assert _announced_steps(after) == [], result.stdout
    assert "[install_beforehand] ERROR: " in after, result.stdout


def test_run_installs_the_pinned_ctx7_without_running_its_setup(tmp_path: Path) -> None:
    result = _run_installer(tmp_path)
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert f"npm install -g ctx7@{_pinned_version('CTX7_CLI_VERSION')}" in calls
    # ctx7 setup は共有の ~/.claude・~/.claude.json・~/.codex などへ MCP 設定やスキルを書き込む。
    # セットアップは導入した版の確認にだけ ctx7 を呼ぶ。
    assert [line for line in calls if line.startswith("ctx7 ")] == ["ctx7 --version"]


@pytest.mark.parametrize(
    ("hide_ctx7", "ctx7_version"),
    [(True, None), (False, "0.0.0-unexpected")],
    ids=["not-on-path", "another-version"],
)
def test_run_stops_when_ctx7_is_missing_or_another_version(
    tmp_path: Path, hide_ctx7: bool, ctx7_version: str | None
) -> None:
    # npm install が成功しても、ctx7 が PATH に無い・固定した版でないときは、ERROR 行を残して打ち切る。
    result = _run_installer(tmp_path, hide_ctx7=hide_ctx7, ctx7_version=ctx7_version, merge_output=True)
    assert result.returncode != 0, result.stdout
    lines = result.stdout.splitlines()
    error = next((index for index, line in enumerate(lines) if line.startswith("[install_beforehand] ERROR: ")), None)
    assert error is not None, result.stdout
    assert _announced_steps("\n".join(lines[error + 1 :])) == [], result.stdout
    step_start = max(index for index, line in enumerate(lines[:error]) if _announced_steps(line))
    # 打ち切った手順の出力が、原因として ctx7 を挙げている。
    assert "ctx7" in "\n".join(lines[step_start + 1 : error + 1]), result.stdout
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert f"npm install -g ctx7@{_pinned_version('CTX7_CLI_VERSION')}" in calls


@pytest.mark.skipif(
    os.geteuid() == 0,
    reason="test -w returns true regardless of mode under euid 0",
)
def test_run_stops_when_local_share_is_not_writable(tmp_path: Path) -> None:
    share = tmp_path / "home" / ".local" / "share"
    share.mkdir(parents=True)
    share.chmod(0o555)
    try:
        result = _run_installer(tmp_path)
        assert result.returncode != 0
        announced = _announced_steps(result.stdout)
        assert [index for index, _, _ in announced] == [1]
        assert announced[0][2] == _declared_step_labels()[0]
        assert "ERROR:" in result.stderr
        assert str(share) in result.stderr
    finally:
        share.chmod(0o755)


@pytest.mark.skipif(
    os.geteuid() == 0,
    reason="test -w returns true regardless of mode under euid 0",
)
def test_run_recovers_a_non_writable_local_share(tmp_path: Path) -> None:
    share = tmp_path / "home" / ".local" / "share"
    share.mkdir(parents=True)
    share.chmod(0o555)
    try:
        result = _run_installer(tmp_path, sudo_fix_chown=True)
        assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        announced = _announced_steps(result.stdout)
        total = len(_declared_step_labels())
        assert [(index, step_total) for index, step_total, _ in announced] == [
            (index, total) for index in range(1, total + 1)
        ]
        calls = (tmp_path / "calls.log").read_text().splitlines()
        chown_calls = [line for line in calls if line.startswith("sudo chown")]
        assert chown_calls == [f"sudo chown {os.getuid()}:{os.getgid()} {share}"]
        assert not any("chown -R" in line or "chown --recursive" in line for line in calls)
    finally:
        share.chmod(0o755)


@pytest.mark.skipif(
    os.geteuid() == 0,
    reason="test -w returns true regardless of mode under euid 0",
)
def test_run_recovers_non_writable_mount_targets(tmp_path: Path) -> None:
    # bind mount target 自体（~/.claude や ~/.config/gh 等）がホスト側で root 所有
    # として残っている場合も、step 1 が非再帰 chown で復旧して完走することを見る。
    home = tmp_path / "home"
    targets = [
        home / ".config" / "gh",
        home / ".claude",
    ]
    for target in targets:
        target.mkdir(parents=True)
        target.chmod(0o555)
    try:
        result = _run_installer(tmp_path, sudo_fix_chown=True)
        assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        announced = _announced_steps(result.stdout)
        total = len(_declared_step_labels())
        assert [(index, step_total) for index, step_total, _ in announced] == [
            (index, total) for index in range(1, total + 1)
        ]
        calls = (tmp_path / "calls.log").read_text().splitlines()
        chown_calls = [line for line in calls if line.startswith("sudo chown")]
        # step 1 のリスト順（.config/gh が .claude より先）に chown される。
        assert chown_calls == [f"sudo chown {os.getuid()}:{os.getgid()} {target}" for target in targets]
        assert not any("chown -R" in line or "chown --recursive" in line for line in calls)
    finally:
        for target in targets:
            target.chmod(0o755)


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
printf 'pi %s\\n' "$*" >> "${FAKE_CALLS}"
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
    calls = tmp_path / "calls.log"

    # cwd にはリテラルの ~ ディレクトリが無いので、展開しなければマニフェストは見つからない。
    result = subprocess.run(
        ["bash", str(fragment)],
        cwd=tmp_path,
        env={
            **os.environ,
            "HOME": str(home),
            "PI_CODING_AGENT_DIR": "~/.pi/agent",
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_CALLS": str(calls),
            "FAKE_NPM_DIR": str(npm_dir),
        },
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "pi remove npm:pi-distill" in calls.read_text().splitlines()
    assert "pi-distill" not in package_json.read_text()
    assert "pi-distill" not in package_lock.read_text()


# --- pi-lens 撤去（関数単体 + fake pi） ----------------------------------------

# 一覧は FAKE_REGISTRY の行。remove は実物と同じく、一覧に無くても管理マニフェストから記載を
# 取り除いたうえで「No matching package found」相当の exit 1 を返す。FAKE_KEEP に registry か
# manifest を指定すると、その側だけ消さずに残す（撤去後も残る場合の再現）。
LENS_PI = """\
#!/bin/bash
printf 'pi %s\\n' "$*" >> "${FAKE_CALLS}"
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
    removes: list[str]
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
    calls = tmp_path / "calls.log"
    env = {
        **os.environ,
        "HOME": str(home),
        # pi は先頭の ~ をホームへ展開する。展開しないとマニフェストにだけ残った pi-lens を見落とす。
        "PI_CODING_AGENT_DIR": "~/.pi/agent",
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_CALLS": str(calls),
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
        removes=[line for line in calls.read_text().splitlines() if line.startswith("pi remove ")],
        registry=registry_file.read_text().splitlines(),
        manifests=[path.read_text() for path in sorted(npm_dir.glob("package*.json"))],
    )


@pytest.mark.parametrize(
    ("registry", "manifests", "removes"),
    [
        pytest.param(["npm:pi-simplify", "npm:pi-lens"], True, ["pi remove npm:pi-lens"], id="registered"),
        pytest.param(["npm:pi-simplify"], True, ["pi remove npm:pi-lens"], id="manifest_only"),
        pytest.param(["npm:pi-simplify"], False, [], id="absent"),
    ],
)
def test_remove_pi_lens_clears_every_state(
    tmp_path: Path, registry: list[str], manifests: bool, removes: list[str]
) -> None:
    # 一覧とマニフェストの両方から外れたことを実体で判定する。manifest_only では pi remove が
    # exit 1 を返すので、終了コードで判定すると失敗扱いになる。ほかのパッケージには触らない。
    after = _run_remove_pi_lens(tmp_path, registry=registry, manifests=manifests)

    assert after.result.returncode == 0, f"stdout:\n{after.result.stdout}\nstderr:\n{after.result.stderr}"
    assert after.removes == removes
    assert after.registry == ["npm:pi-simplify"]
    assert len(after.manifests) == (2 if manifests else 0)
    for text in after.manifests:
        assert "pi-lens" not in text
        assert "pi-simplify" in text


@pytest.mark.parametrize("keep", ["registry", "manifest"])
def test_remove_pi_lens_fails_when_pi_lens_remains(tmp_path: Path, keep: str) -> None:
    # 撤去後も一覧かマニフェストに残っていたら、Dev Container の作成を止めて理由を出す。
    after = _run_remove_pi_lens(tmp_path, registry=["npm:pi-simplify", "npm:pi-lens"], manifests=True, keep=keep)

    assert after.result.returncode == 1, after.result.stderr
    assert after.removes == ["pi remove npm:pi-lens"]
    assert "pi-lens" in after.result.stderr


def test_remove_pi_lens_fails_when_pi_list_fails(tmp_path: Path) -> None:
    # 一覧を取れないと撤去の要否を判定できないので、何も消さずに止める。
    after = _run_remove_pi_lens(tmp_path, registry=["npm:pi-lens"], manifests=True, fail_list=True)

    assert after.result.returncode == 1, after.result.stderr
    assert after.removes == []
    assert "pi list" in after.result.stderr
