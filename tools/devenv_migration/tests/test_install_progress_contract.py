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
fake に差し替えた一時 HOME で実際にスクリプトを走らせて検証する。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

DEVCONTAINER_DIR = Path(__file__).resolve().parents[3] / ".devcontainer"
INSTALL_SCRIPT = DEVCONTAINER_DIR / "install_beforehand.bash"


def _load_application_checkout() -> ModuleType:
    # pytest の importlib mode はこの tests ディレクトリを sys.path に載せないため、
    # 兄弟モジュールはファイルパスから読み込む。
    path = Path(__file__).with_name("test_application_checkout.py")
    spec = importlib.util.spec_from_file_location("test_application_checkout_fixture", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


make_submodule_fixture: Callable[[Path], tuple[Path, Path]] = _load_application_checkout().make_submodule_fixture

# 進捗ログの仕様。順序も含めて固定する。
STEP_LABELS = (
    "Ensuring user-writable directories under ~",
    "Preparing the public application checkout",
    "Rewriting the apt sources to HTTPS and updating the package index",
    "Installing the base packages",
    "Generating the Japanese locale",
    "Installing Claude Code",
    "Installing the Claude Code plugins",
    "Installing the Codex CLI",
    "Installing Grok Build",
    "Installing the Cursor CLI",
    "Installing the Devin CLI",
    "Installing pi",
    "Replacing npm:pi-subagents with @teelicht/pi-superagents",
    "Removing npm:pi-mcp-adapter (superseded by built-in MCP)",
    "Removing npm:pi-distill (distillation retired)",
    "Installing the pi extensions",
    "Placing ~/.pi/agent/models.json",
    "Placing the launchers (pigo / pigod / piccg / piccd / piga / pigs / pigl / pixg / pigemf / pigemp)",
    "Writing the pi-superagents launcher configs",
    "Installing DeepSeek Harness",
    "Placing the DSH launchers (dshccd / dshgo)",
    "Installing the shared skills (herdr / find-skills)",
    "Installing uv",
    "Installing Starship",
    "Placing the Herdr helper scripts in ~/bin",
    "Cleaning up stale workspace debris",
    "Installing the pinned Gitleaks",
    "Appending the shell setup to ~/.zshrc",
    "Installing Herdr",
    "Installing the Playwright browsers",
)
STEP_TOTAL = len(STEP_LABELS)

# 以前は戻り値を見ていなかった外部コマンド。fail-loud の内側にあることを固定する。
FAIL_LOUD_COMMANDS = (
    "sudo apt install -y vim tig ripgrep fzf bubblewrap libglib2.0-0t64",
    "sudo locale-gen",
    "https://claude.ai/install.sh",
    "npm install -g @openai/codex@latest",
    "https://x.ai/cli/install.sh",
    "https://cursor.com/install",
    "npm install -g --ignore-scripts @earendil-works/pi-coding-agent",
    'pi install --approve "${extension}"',
    "npx -y skills add herdrdev/herdr --skill herdr -g -y -a claude-code -a pi -a grok",
    "npx -y skills add vercel-labs/skills@find-skills -g -y -a claude-code -a pi -a grok",
    "https://astral.sh/uv/install.sh",
    "https://starship.rs/install.sh",
    'cp .devcontainer/starship.toml "${HOME}/.config/starship.toml"',
    "cat .devcontainer/zshrc.txt >>${HOME}/.zshrc",
)


def _install_text() -> str:
    return INSTALL_SCRIPT.read_text()


# --- スクリプトの構造 ---------------------------------------------------------


def test_step_total_matches_the_number_of_step_calls() -> None:
    text = _install_text()
    declared = re.search(r"(?m)^readonly STEP_TOTAL=(\d+)$", text)
    assert declared is not None, "STEP_TOTAL must be declared in install_beforehand.bash"
    calls = re.findall(r"(?m)^step ", text)
    assert int(declared.group(1)) == len(calls), (
        f"STEP_TOTAL={declared.group(1)} does not match the {len(calls)} step calls; "
        "update the constant when adding or removing a step"
    )


def test_step_labels_match_the_documented_order() -> None:
    labels = re.findall(r'(?m)^step "([^"]+)"$', _install_text())
    assert labels == list(STEP_LABELS)


def test_devcontainer_files_contain_no_tmux_references() -> None:
    # tmux 撤去（#305）の再混入防止。.devcontainer/test-*.bash は CI で実行
    # されないため、CI で強制される側のガードをここに置く。
    assert "tmux" not in _install_text().lower()
    zshrc = DEVCONTAINER_DIR / "zshrc.txt"
    assert "tmux" not in zshrc.read_text().lower()


def _guard_covering(text: str, needle: str) -> None:
    """needle の実行が fail-loud な `if ! ...` ブロックの内側にあることを確認する。"""
    index = text.index(needle)
    guard = text.rindex("if ! ", 0, index)
    closers = [text.find(marker, guard) for marker in ("\nfi\n", "); then")]
    closers = [closer for closer in closers if closer != -1]
    assert closers, f"no closing marker after the guard that contains {needle!r}"
    assert index < min(closers), f"{needle!r} must run inside a fail-loud guard"


def test_every_external_command_runs_inside_a_fail_loud_guard() -> None:
    text = _install_text()
    for needle in FAIL_LOUD_COMMANDS:
        _guard_covering(text, needle)


# --- 実行の検証（fake ツール + 一時 HOME） ------------------------------------


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


# inventory は無効のまま、provider 設定と terminal bundle は解決済みという
# happy-path の dump。install script の fail-loud 検証を通過させる。
DUMP_CONFIG_DISABLED = """\
- id: agent
  name: '@deepseek-ai/dsh-agent'
- id: plugin-package-inventory-deepseek
  name: '@deepseek-ai/dsh-plugin-package-inventory-deepseek'
  config:
    enabled: false
# == @xmoon76/dsh-pi-tui
- id: tui-app
  name: '@xmoon76/dsh-pi-tui'
# == @mars-sea/dsh-commandcode-provider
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

SUDO = """\
#!/bin/bash
printf 'sudo %s\\n' "$*" >> "${FAKE_CALLS}"
if [ "${1:-}" = "chown" ] && [ -n "${FAKE_SUDO_FIX_CHOWN:-}" ]; then
    # 実権限の代わりに、chown 成功がもたらす「書き込み可能」状態を再現する。
    chmod 0755 "${3:-}"
    exit 0
fi
exec "$@"
"""

NOOP = """\
#!/bin/bash
exit 0
"""

NPM = """\
#!/bin/bash
printf 'npm %s\\n' "$*" >> "${FAKE_CALLS}"
if [ -n "${FAKE_NPM_FAIL_ON:-}" ] && [[ " $* " == *" ${FAKE_NPM_FAIL_ON} "* ]]; then
    printf 'injected npm failure: %s\\n' "$*" >&2
    exit 1
fi
exit 0
"""

PI = """\
#!/bin/bash
printf 'pi %s\\n' "$*" >> "${FAKE_CALLS}"
if [ "${1:-}" = "list" ]; then
    printf 'npm:@teelicht/pi-superagents\\n'
fi
exit 0
"""

# Playwright 導入は public/ の locked 環境で行う仕様のため、uv の呼び出し cwd と
# 引数を記録し、FAKE_UV_FAIL で失敗を注入できるようにする。
UV = """\
#!/bin/bash
printf 'uv cwd=%s args=%s\\n' "$PWD" "$*" >> "${FAKE_CALLS}"
if [ -n "${FAKE_UV_FAIL:-}" ]; then
    printf 'injected uv failure: %s\\n' "$*" >&2
    exit 1
fi
exit 0
"""

DSH = """\
#!/bin/bash
printf 'dsh %s\\n' "$*" >> "${FAKE_CALLS}"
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

# 指定したコピー先だけ失敗させ、ヘルパ配置の途中失敗が成功扱いにならないことを固定する。
CP = """\
#!/bin/bash
dst="${@: -1}"
if [ -n "${FAKE_CP_FAIL_ON:-}" ]; then
    case "${dst}" in
    *"${FAKE_CP_FAIL_ON}")
        printf 'injected cp failure: %s\\n' "${dst}" >&2
        exit 1
        ;;
    esac
fi
exec /bin/cp "$@"
"""


def _stub(tool: str) -> str:
    return f"""\
mkdir -p "${{HOME}}/.local/bin"
printf '#!/bin/bash\\nexit 0\\n' > "${{HOME}}/.local/bin/{tool}"
chmod +x "${{HOME}}/.local/bin/{tool}"
"""


def _run_installer(
    tmp_path: Path,
    *,
    install_script: Path = INSTALL_SCRIPT,
    cwd: Path | None = None,
    uv_fail: bool = False,
    npm_fail_on: str | None = None,
    cp_fail_on: str | None = None,
    sudo_fix_chown: bool = False,
) -> subprocess.CompletedProcess[str]:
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
        ("npx", NOOP),
        ("uv", UV),
        ("zsh", NOOP),
        ("claude", NOOP),
        ("npm", NPM),
        ("pi", PI),
        ("dsh", DSH),
        ("cp", CP),
    ):
        _write_executable(bin_dir / name, body)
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
    dsh_version = re.search(r'(?m)^readonly DSH_VERSION="([^"]+)"$', _install_text())
    assert dsh_version is not None, "DSH_VERSION must be declared"

    env = {
        **os.environ,
        "HOME": str(home),
        "PI_CODING_AGENT_DIR": str(home / ".pi" / "agent"),
        # herdr-pr-review の雛形の配置先を一時 HOME に固定する（呼び出し元の XDG_CONFIG_HOME へ書かない）。
        "XDG_CONFIG_HOME": str(home / ".config"),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_CALLS": str(tmp_path / "calls.log"),
        "FAKE_STUB_DIR": str(stub_dir),
        "FAKE_DSH_VERSION": dsh_version.group(1),
        "FAKE_DSH_DUMP_CONFIG": str(dump_config),
        # workspace cleanup は dry-run に固定し、テストから実ファイルを消させない。
        "MAATLOG_CLEANUP_TMP_ROOT": str(tmp_path / "cleanup"),
        "MAATLOG_CLEANUP_MIN_AGE_DAYS": "0",
        "MAATLOG_CLEANUP_DRY_RUN": "1",
    }
    if uv_fail:
        env["FAKE_UV_FAIL"] = "1"
    if npm_fail_on is not None:
        env["FAKE_NPM_FAIL_ON"] = npm_fail_on
    if cp_fail_on is not None:
        env["FAKE_CP_FAIL_ON"] = cp_fail_on
    if sudo_fix_chown:
        env["FAKE_SUDO_FIX_CHOWN"] = "1"
    return subprocess.run(
        ["bash", str(install_script)],
        cwd=str(cwd) if cwd is not None else install_script.parent.parent,
        env=env,
        capture_output=True,
        text=True,
    )


def _announced_steps(stdout: str) -> list[tuple[int, int, str]]:
    pattern = r"(?m)^\[install_beforehand\] \[\s*(\d+)/(\d+)\] (.+)$"
    return [(int(index), int(total), label) for index, total, label in re.findall(pattern, stdout)]


def test_run_from_other_cwd_uses_public_locked_environment(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = _run_installer(tmp_path, cwd=elsewhere)
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    calls = (tmp_path / "calls.log").read_text()
    assert (
        f"uv cwd={DEVCONTAINER_DIR.parent / 'public'} args=run --locked playwright install --with-deps chromium"
    ) in calls


def test_playwright_failure_stops_with_error(tmp_path: Path) -> None:
    result = _run_installer(tmp_path, uv_fail=True)
    assert result.returncode != 0
    assert "ERROR: Playwright chromium install failed." in result.stderr
    assert _announced_steps(result.stdout)[-1][2] == "Installing the Playwright browsers"


def test_root_without_app_project_completes(tmp_path: Path) -> None:
    # 親 root にアプリ用 project が無くても、複製した .devcontainer・scripts と local
    # submodule で初期化が完走し、Playwright は public/ の locked 環境で
    # 呼ばれることを見る。
    root, _ = make_submodule_fixture(tmp_path)
    shutil.copytree(DEVCONTAINER_DIR, root / ".devcontainer")
    shutil.copytree(DEVCONTAINER_DIR.parent / "scripts", root / "scripts")
    assert not any((root / name).exists() for name in ("pyproject.toml", "uv.lock", "package.json"))
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    result = _run_installer(run_dir, install_script=root / ".devcontainer" / "install_beforehand.bash")
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert (
        f"uv cwd={root / 'public'} args=run --locked playwright install --with-deps chromium"
        in (run_dir / "calls.log").read_text()
    )


def test_run_announces_every_step_and_completes(tmp_path: Path) -> None:
    result = _run_installer(tmp_path)
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    announced = _announced_steps(result.stdout)
    assert [(index, total) for index, total, _ in announced] == [
        (index, STEP_TOTAL) for index in range(1, STEP_TOTAL + 1)
    ]
    assert [label for _, _, label in announced] == list(STEP_LABELS)
    assert "ERROR:" not in result.stderr
    # 関数単体だけでなく postCreate の完走でも runtime assets が配置されること。
    for name in ("dshccd", "dshgo", "dsh-launcher.bash", "dshccd.patch.yml", "dshgo.patch.yml", "pigemf", "pigemp"):
        assert (tmp_path / "home/.local/bin" / name).read_bytes() == (DEVCONTAINER_DIR / name).read_bytes()
    # #577: モデル事実を渡すプラグインと、その配置先を指す patch も配置される。
    plugin = tmp_path / "home/.local/share/maatlog/dsh-model-env.mjs"
    assert plugin.read_bytes() == (DEVCONTAINER_DIR / "dsh-model-env.mjs").read_bytes()
    model_env_patch = tmp_path / "home/.local/bin/dsh-model-env.patch.yml"
    assert model_env_patch.read_text() == (DEVCONTAINER_DIR / "dsh-model-env.patch.yml").read_text().replace(
        "__PLUGIN_PATH__", str(plugin)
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
    # pi-distill / pi-tool-display の撤去後は、installer が拡張の override 設定を
    # 作らないこともこのテストで固定する。
    assert not (isolated_agent_dir / "extensions/pi-distill").exists()
    assert not (isolated_agent_dir / "extensions/pi-tool-display").exists()


def test_run_stops_at_the_failing_step(tmp_path: Path) -> None:
    # pi 本体の導入で npm を失敗させる。後続ステップが走らないことを見る。
    failing_step = STEP_LABELS.index("Installing pi") + 1
    result = _run_installer(tmp_path, npm_fail_on="@earendil-works/pi-coding-agent")
    assert result.returncode != 0
    announced = _announced_steps(result.stdout)
    assert [index for index, _, _ in announced] == list(range(1, failing_step + 1))
    assert f"{STEP_LABELS[failing_step - 1]}" in announced[-1][2]
    assert "ERROR:" in result.stderr
    assert "pi installation failed." in result.stderr


def test_run_stops_when_a_herdr_helper_copy_fails(tmp_path: Path) -> None:
    # 配置するファイルの 1 つだけ cp を失敗させる。最後の chmod が成功しても
    # そのステップを成功扱いにせず、ERROR 行で打ち切ることを見る。
    failing_step = STEP_LABELS.index("Placing the Herdr helper scripts in ~/bin") + 1
    result = _run_installer(tmp_path, cp_fail_on="herdr-git-status.bash")
    assert result.returncode != 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    announced = _announced_steps(result.stdout)
    assert [index for index, _, _ in announced] == list(range(1, failing_step + 1))
    assert STEP_LABELS[failing_step - 1] in announced[-1][2]
    assert "ERROR:" in result.stderr
    assert "Failed to place the Herdr helper scripts in ~/bin." in result.stderr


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
        assert announced[0][2] == STEP_LABELS[0]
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
        assert [(index, total) for index, total, _ in announced] == [
            (index, STEP_TOTAL) for index in range(1, STEP_TOTAL + 1)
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
        assert [(index, total) for index, total, _ in announced] == [
            (index, STEP_TOTAL) for index in range(1, STEP_TOTAL + 1)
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
    # `pi update --extensions` での復活を許す。関数だけを取り出して検証する
    # （.devcontainer/test-*.bash は CI で実行されないため、CI 側にもガードを置く）。
    # test-pi-superagents.bash の awk と同じく、定義行から最初の行頭 } までを取り出す。
    definition = re.search(r"(?ms)^remove_pi_distill\(\) \{$.*?^\}", _install_text())
    assert definition is not None, "remove_pi_distill() must be defined in install_beforehand.bash"
    fragment = tmp_path / "remove-pi-distill.bash"
    fragment.write_text(f"{definition.group(0)}\nremove_pi_distill\n")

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
