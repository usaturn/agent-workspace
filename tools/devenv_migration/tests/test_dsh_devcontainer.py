"""Issue #282 の仕様テスト: Dev Container に DeepSeek Harness（dsh）を追加する。

`.devcontainer/` の次の仕様を固定する。

- `.devcontainer/dsh-settings.yaml` が OpenCode Go と Command Code の設定を持ち、
  API key の値ではなく環境変数名だけを参照する
- `.devcontainer/dsh-cordis.patch.yml` が `plugin-package-inventory-deepseek` を
  無効化する。この plugin は settings の section を登録しないため、`settings.yaml`
  ではなく cordis の patch 層で無効化しなければ効かない
- `devcontainer.json` が `~/.dsh` を bind mount し、Web UI の port 3080 を forward する
- `initialize.bash` がホスト側の `~/.dsh` を作る
- `install_beforehand.bash` が dsh と Command Code plugin を Issue 指定の版に固定し、
  初回だけ settings.yaml を配置する
- 既存の pi / pigo / pigod / pigou / piccg / piccd / piga / pigs / pigl / pixg の導線を壊さない

`install_deepseek_harness()` は fake の npm / dsh を PATH に置いて挙動も検証する。
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

DEVCONTAINER_DIR = Path(__file__).resolve().parents[3] / ".devcontainer"
DEVCONTAINER_JSON = DEVCONTAINER_DIR / "devcontainer.json"
INITIALIZE_SCRIPT = DEVCONTAINER_DIR / "initialize.bash"
INSTALL_SCRIPT = DEVCONTAINER_DIR / "install_beforehand.bash"
DSH_SETTINGS = DEVCONTAINER_DIR / "dsh-settings.yaml"
DSH_CORDIS_PATCH = DEVCONTAINER_DIR / "dsh-cordis.patch.yml"
README = DEVCONTAINER_DIR / "README.md"

DSH_VERSION = "0.2.0-rc.2"
DSH_PI_TUI_VERSION = "0.5.0"
COMMANDCODE_PROVIDER_VERSION = "0.12.2"
DSH_NATIVE_SCRIPT_ALLOWLIST = "@deepseek-ai/dsh-subprocess-local,koffi,node-pty"
DSH_TERMINAL_PROFILE = "pi-tui"

DSH_HOME_MOUNT = "source=${localEnv:HOME}/.dsh,target=/home/vscode/.dsh,type=bind,consistency=cached"
PI_MOUNT = "source=${localEnv:HOME}/.pi,target=/home/vscode/.pi,type=bind,consistency=cached"


# --- devcontainer.json -------------------------------------------------------


def test_devcontainer_json_forwards_the_dsh_web_port() -> None:
    text = DEVCONTAINER_JSON.read_text()
    match = re.search(r'(?m)^\s*"forwardPorts"\s*:\s*\[([^\]]*)\]', text)
    assert match is not None, "forwardPorts not found in devcontainer.json"
    ports = {int(value) for value in re.findall(r"\d+", match.group(1))}
    assert {8000, 3080} <= ports, f"forwardPorts must keep 8000 and add 3080: {ports}"


def test_devcontainer_json_pins_pnpm_version() -> None:
    # dsh plugin は PATH 上の pnpm を直接 spawn する。plugin 0.10.6 との組み合わせは
    # pnpm 12.4.1 で隔離検証済みなので、その版に固定する。
    text = DEVCONTAINER_JSON.read_text()
    match = re.search(r'"pnpmVersion"\s*:\s*"([^"]+)"', text)
    assert match is not None, "pnpmVersion not found in devcontainer.json"
    assert match.group(1) == "12.4.1"


def test_devcontainer_json_bind_mounts_dsh_home() -> None:
    assert DSH_HOME_MOUNT in DEVCONTAINER_JSON.read_text(), "~/.dsh must be bind mounted"


def test_devcontainer_json_keeps_pi_mount() -> None:
    assert PI_MOUNT in DEVCONTAINER_JSON.read_text(), "~/.pi mount must be kept"


# --- initialize.bash ---------------------------------------------------------


def test_initialize_creates_dsh_home_directory() -> None:
    text = INITIALIZE_SCRIPT.read_text()
    assert '"${HOME}/.dsh"' in text, "initialize.bash must create the host ~/.dsh directory"


def test_devcontainer_shell_scripts_pass_syntax_check() -> None:
    for script in (INITIALIZE_SCRIPT, INSTALL_SCRIPT):
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, f"{script}: {result.stderr}"


# --- dsh-settings.yaml -------------------------------------------------------


def _settings_section(key: str) -> str:
    text = DSH_SETTINGS.read_text()
    match = re.search(rf"^{re.escape(key)}:\n((?:[ \t][^\n]*\n|\n)*)", text, re.MULTILINE)
    assert match is not None, f"{key} section not found in dsh-settings.yaml"
    return match.group(1)


def test_settings_route_open_code_go_through_llm_deepseek() -> None:
    section = _settings_section("llm-deepseek")
    assert "apiKeyEnv: OPENCODE_API_KEY" in section
    assert "baseURL: https://opencode.ai/zen/go/v1" in section
    assert "reasoningEffort: max" in section
    assert "- id: deepseek-v4.1-flash" in section
    assert "contextWindow: 1000000" in section
    assert "- text" in section


def test_settings_omit_the_package_inventory_section() -> None:
    # plugin-package-inventory-deepseek は settings.installSection を呼ばないため、
    # settings.yaml に書いても無視される。効かない設定を残すと「ここで無効化して
    # いる」と誤読されるので、この雛形には置かない。
    assert "plugin-package-inventory-deepseek" not in DSH_SETTINGS.read_text()


def test_settings_enable_commandcode_without_web_search() -> None:
    section = _settings_section("llm-commandcode")
    assert "apiKeyEnv: COMMANDCODE_API_KEY" in section
    assert "webSearch: false" in section


def test_settings_default_to_the_open_code_go_model_with_max_reasoning() -> None:
    section = _settings_section("agent-default-model")
    assert "provider: deepseek-official" in section
    assert "model: deepseek-v4.1-flash" in section
    assert "reasoningEffort: max" in section


def test_settings_contain_no_credentials() -> None:
    text = DSH_SETTINGS.read_text()
    assert "apiKeyEnv" in text
    assert "apiKey:" not in text, "settings must reference apiKeyEnv, not store apiKey"
    assert "Bearer " not in text
    assert not re.search(r"(?i)\b(sk|cc|key)-[A-Za-z0-9]{12,}", text), "literal credential found"


# --- dsh-cordis.patch.yml ----------------------------------------------------


def test_cordis_patch_disables_the_deepseek_package_inventory_for_the_gateway() -> None:
    # OpenAI-compatible gateway へ送る dsh_plugin_packages を止める。id 指定の
    # config 上書きなので、entry と config の順序まで含めて固定する。
    text = DSH_CORDIS_PATCH.read_text()
    match = re.search(
        r"(?m)^- id: plugin-package-inventory-deepseek\n  config:\n    enabled: false$",
        text,
    )
    assert match is not None, "cordis.patch.yml must disable plugin-package-inventory-deepseek"


def test_cordis_patch_is_a_top_level_patch_list() -> None:
    # cordis の patch 層は loader patch entry の配列である。map にすると読み込みが失敗する。
    body = [line for line in DSH_CORDIS_PATCH.read_text().splitlines() if line and not line.startswith("#")]
    assert body, "cordis.patch.yml must not be comments only"
    assert body[0].startswith("- "), f"cordis.patch.yml must start with a list entry: {body[0]!r}"


# --- install_beforehand.bash -------------------------------------------------


def _install_text() -> str:
    return INSTALL_SCRIPT.read_text()


def _dsh_function_text() -> str:
    match = re.search(r"^install_deepseek_harness\(\) \{\n.*?^\}\n", _install_text(), re.MULTILINE | re.DOTALL)
    assert match is not None, "install_deepseek_harness() not found in install_beforehand.bash"
    return match.group(0)


def _writable_dir_helper_text() -> str:
    match = re.search(
        r"^ensure_user_writable_dir\(\) \{\n.*?^\}\n",
        _install_text(),
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, "ensure_user_writable_dir() not found in install_beforehand.bash"
    return match.group(0)


def _terminal_assert_helper_text() -> str:
    match = re.search(
        r"^assert_dsh_terminal_profile_entries\(\) \{\n.*?^\}\n",
        _install_text(),
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, "assert_dsh_terminal_profile_entries() not found in install_beforehand.bash"
    return match.group(0)


def test_install_script_pins_dsh_version() -> None:
    text = _install_text()
    assert f'readonly DSH_VERSION="{DSH_VERSION}"' in text
    assert f'readonly DSH_NATIVE_SCRIPT_ALLOWLIST="{DSH_NATIVE_SCRIPT_ALLOWLIST}"' in text
    assert 'npm install -g --allow-scripts="${DSH_NATIVE_SCRIPT_ALLOWLIST}" "@deepseek-ai/dsh@${DSH_VERSION}"' in text
    assert "@deepseek-ai/dsh@latest" not in text


def test_install_script_pins_the_pi_tui_version_into_the_terminal_profile() -> None:
    text = _install_text()
    assert f'readonly DSH_PI_TUI_VERSION="{DSH_PI_TUI_VERSION}"' in text
    assert f'readonly DSH_TERMINAL_PROFILE="{DSH_TERMINAL_PROFILE}"' in text
    expected = 'dsh plugin --profile "${DSH_TERMINAL_PROFILE}" -- add "@xmoon76/dsh-pi-tui@${DSH_PI_TUI_VERSION}"'
    assert expected in text
    assert "@xmoon76/dsh-pi-tui@latest" not in text


def test_install_script_adds_the_commandcode_provider_to_both_profiles() -> None:
    text = _install_text()
    web = 'dsh plugin --profile web add "@mars-sea/dsh-commandcode-provider@${DSH_COMMANDCODE_PROVIDER_VERSION}"'
    terminal = 'dsh plugin --profile "${DSH_TERMINAL_PROFILE}" -- add "@mars-sea/dsh-commandcode-provider@${DSH_COMMANDCODE_PROVIDER_VERSION}"'
    assert web in text
    assert terminal in text
    assert "@mars-sea/dsh-commandcode-provider@latest" not in text


def test_install_script_verifies_the_terminal_profile_bundle() -> None:
    function = _dsh_function_text()
    assert '--profile "${DSH_TERMINAL_PROFILE}" --dump-config' in function
    assert "assert_dsh_terminal_profile_entries" in function
    assert "@xmoon76/dsh-pi-tui" in function
    assert "@mars-sea/dsh-commandcode-provider" in function


def test_install_script_pins_commandcode_provider_version() -> None:
    text = _install_text()
    assert f'readonly DSH_COMMANDCODE_PROVIDER_VERSION="{COMMANDCODE_PROVIDER_VERSION}"' in text
    expected = 'dsh plugin --profile web add "@mars-sea/dsh-commandcode-provider@${DSH_COMMANDCODE_PROVIDER_VERSION}"'
    assert expected in text
    assert "@mars-sea/dsh-commandcode-provider@latest" not in text


def test_install_script_verifies_the_installed_version() -> None:
    function = _dsh_function_text()
    assert "dsh --version" in function
    assert re.search(r'!= "\$\{DSH_VERSION\}"', function) is not None


def test_install_script_places_settings_only_when_absent() -> None:
    function = _dsh_function_text()
    guard = re.search(r'if \[ ! -f "\$\{HOME\}/\.dsh/settings\.yaml" \]; then', function)
    assert guard is not None, "settings.yaml must be guarded by an existence check"
    copy = 'cp .devcontainer/dsh-settings.yaml "${HOME}/.dsh/settings.yaml"'
    assert copy in function
    assert guard.start() < function.index(copy)


def test_install_script_places_the_cordis_patch_only_when_absent() -> None:
    function = _dsh_function_text()
    guard = re.search(r'if \[ ! -f "\$\{HOME\}/\.dsh/cordis\.patch\.yml" \]; then', function)
    assert guard is not None, "cordis.patch.yml must be guarded by an existence check"
    copy = 'cp .devcontainer/dsh-cordis.patch.yml "${HOME}/.dsh/cordis.patch.yml"'
    assert copy in function
    assert guard.start() < function.index(copy)


def test_install_script_verifies_the_package_inventory_is_disabled() -> None:
    # if-absent では既存の cordis.patch.yml を持つ環境に無効化が入らない。効いて
    # いないことを silent に通さないよう、解決後の構成を見て fail-loud にする。
    function = _dsh_function_text()
    assert "dsh --profile web --dump-config" in function
    assert "- id: plugin-package-inventory-deepseek" in function
    assert "enabled: false" in function


def test_install_script_keeps_the_existing_pi_workflow() -> None:
    text = _install_text()
    for launcher in ("pigo", "pigod", "pigou", "piccg", "piccd", "piga", "pigs", "pigl", "pixg"):
        assert f"install -m 0755 .devcontainer/{launcher}" in text
    assert "install_pi_extensions" in text
    assert "zsh scripts/setup_pi_superagents.zsh --if-absent" in text


# --- install_deepseek_harness() behaviour ------------------------------------


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


DISABLED_DUMP_CONFIG = """\
- id: agent
  name: '@deepseek-ai/dsh-agent'
- id: plugin-package-inventory-deepseek
  name: '@deepseek-ai/dsh-plugin-package-inventory-deepseek'
  config:
    enabled: false
- id: llm-deepseek
  name: '@deepseek-ai/dsh-llm-deepseek'
"""

# 当該 entry に config が無く、直後の別 entry が enabled: false を持つ形。
# ブロック境界を見ずに後続行を拾う実装だと、ここで誤って合格してしまう。
ENABLED_DUMP_CONFIG = """\
- id: agent
  name: '@deepseek-ai/dsh-agent'
- id: plugin-package-inventory-deepseek
  name: '@deepseek-ai/dsh-plugin-package-inventory-deepseek'
- id: some-other-plugin
  name: '@deepseek-ai/dsh-some-other-plugin'
  config:
    enabled: false
- id: llm-deepseek
  name: '@deepseek-ai/dsh-llm-deepseek'
"""


TERMINAL_DUMP_CONFIG = """\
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
"""


def _run_install_function(
    tmp_path: Path,
    *,
    reported_version: str = DSH_VERSION,
    npm_exit: int = 0,
    plugin_exit: int = 0,
    dump_config_web: str = DISABLED_DUMP_CONFIG,
    dump_config_pi_tui: str = TERMINAL_DUMP_CONFIG,
    dump_config_exit: int = 0,
    existing_settings: str | None = None,
    existing_cordis_patch: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    if existing_settings is not None or existing_cordis_patch is not None:
        dsh_dir = home / ".dsh"
        dsh_dir.mkdir()
        if existing_settings is not None:
            (dsh_dir / "settings.yaml").write_text(existing_settings)
        if existing_cordis_patch is not None:
            (dsh_dir / "cordis.patch.yml").write_text(existing_cordis_patch)
    dump_web = tmp_path / "dump-config-web.yml"
    dump_web.write_text(dump_config_web)
    dump_pi_tui = tmp_path / "dump-config-pi-tui.yml"
    dump_pi_tui.write_text(dump_config_pi_tui)
    log = tmp_path / "calls.log"
    _write_executable(
        bin_dir / "npm",
        f"""#!/bin/bash
printf 'npm %s\\n' "$*" >> "$FAKE_LOG"
exit {npm_exit}
""",
    )
    _write_executable(
        bin_dir / "dsh",
        f"""#!/bin/bash
printf 'dsh %s\\n' "$*" >> "$FAKE_LOG"
if [ "${{1:-}}" = "--version" ]; then
    printf '%s\\n' '{reported_version}'
    exit 0
fi
profile=""
prev=""
for arg in "$@"; do
    if [ "$prev" = "--profile" ]; then
        profile="$arg"
    fi
    prev="$arg"
done
for arg in "$@"; do
    if [ "$arg" = "--dump-config" ]; then
        if [ "$profile" = "{DSH_TERMINAL_PROFILE}" ]; then
            cat "$FAKE_DUMP_CONFIG_PI_TUI"
        else
            cat "$FAKE_DUMP_CONFIG_WEB"
        fi
        exit {dump_config_exit}
    fi
done
exit {plugin_exit}
""",
    )
    fragment = tmp_path / "fragment.bash"
    constants = [
        line
        for line in _install_text().splitlines()
        if re.match(
            r"readonly (DSH_VERSION|DSH_PI_TUI_VERSION|DSH_COMMANDCODE_PROVIDER_VERSION|DSH_NATIVE_SCRIPT_ALLOWLIST|DSH_TERMINAL_PROFILE)=",
            line,
        )
    ]
    assert len(constants) == 5, "expected the five DSH pins"
    fragment.write_text(
        "\n".join(
            [
                *["set -u", *constants],
                _writable_dir_helper_text(),
                _terminal_assert_helper_text(),
                _dsh_function_text(),
                "install_deepseek_harness",
                "",
            ]
        )
    )
    env = {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_LOG": str(log),
        "FAKE_DUMP_CONFIG_WEB": str(dump_web),
        "FAKE_DUMP_CONFIG_PI_TUI": str(dump_pi_tui),
    }
    result = subprocess.run(
        ["bash", str(fragment)], cwd=DEVCONTAINER_DIR.parent, env=env, capture_output=True, text=True
    )
    return result, home, log


def test_install_function_installs_the_pinned_versions_and_plugin(tmp_path: Path) -> None:
    result, home, log = _run_install_function(tmp_path)
    assert result.returncode == 0, result.stderr
    calls = log.read_text().splitlines()
    assert f"npm install -g --allow-scripts={DSH_NATIVE_SCRIPT_ALLOWLIST} @deepseek-ai/dsh@{DSH_VERSION}" in calls
    assert f"dsh plugin --profile web add @mars-sea/dsh-commandcode-provider@{COMMANDCODE_PROVIDER_VERSION}" in calls
    assert "dsh --profile web --dump-config" in calls
    assert (home / ".dsh/settings.yaml").read_text() == DSH_SETTINGS.read_text()
    assert (home / ".dsh/cordis.patch.yml").read_text() == DSH_CORDIS_PATCH.read_text()


def test_install_function_adds_the_pi_tui_plugins_and_checks_both_profiles(tmp_path: Path) -> None:
    result, _, log = _run_install_function(tmp_path)
    assert result.returncode == 0, result.stderr
    calls = log.read_text().splitlines()
    assert f"dsh plugin --profile {DSH_TERMINAL_PROFILE} -- add @xmoon76/dsh-pi-tui@{DSH_PI_TUI_VERSION}" in calls
    assert f"dsh plugin --profile {DSH_TERMINAL_PROFILE} -- add @mars-sea/dsh-commandcode-provider@{COMMANDCODE_PROVIDER_VERSION}" in calls
    assert "dsh --profile web --dump-config" in calls
    assert f"dsh --profile {DSH_TERMINAL_PROFILE} --dump-config" in calls


def test_install_function_fails_loudly_when_the_terminal_profile_is_missing_the_tui(tmp_path: Path) -> None:
    result, _, _ = _run_install_function(tmp_path, dump_config_pi_tui=DISABLED_DUMP_CONFIG)
    assert result.returncode != 0
    assert "@xmoon76/dsh-pi-tui" in result.stderr


def test_install_function_keeps_an_existing_settings_file(tmp_path: Path) -> None:
    sentinel = "llm-deepseek:\n  reasoningEffort: low\n"
    result, home, _ = _run_install_function(tmp_path, existing_settings=sentinel)
    assert result.returncode == 0, result.stderr
    assert (home / ".dsh/settings.yaml").read_text() == sentinel


def test_install_function_keeps_an_existing_cordis_patch(tmp_path: Path) -> None:
    sentinel = "- id: llm-deepseek\n  config:\n    streamIdleTimeoutMs: 1000\n"
    result, home, _ = _run_install_function(tmp_path, existing_cordis_patch=sentinel)
    assert result.returncode == 0, result.stderr
    assert (home / ".dsh/cordis.patch.yml").read_text() == sentinel


def test_install_function_fails_loudly_when_the_package_inventory_stays_enabled(tmp_path: Path) -> None:
    # 既存の cordis.patch.yml に無効化が入っていない環境を模す。
    result, _, _ = _run_install_function(
        tmp_path,
        dump_config_web=ENABLED_DUMP_CONFIG,
        existing_cordis_patch="[]\n",
    )
    assert result.returncode != 0
    assert "plugin-package-inventory-deepseek" in result.stderr


def test_install_function_fails_loudly_when_dump_config_fails(tmp_path: Path) -> None:
    result, _, _ = _run_install_function(tmp_path, dump_config_exit=1)
    assert result.returncode != 0
    assert "dump-config" in result.stderr


def test_install_function_fails_loudly_on_version_mismatch(tmp_path: Path) -> None:
    result, _, _ = _run_install_function(tmp_path, reported_version="0.0.0")
    assert result.returncode != 0
    assert "0.0.0" in result.stderr


def test_install_function_fails_loudly_when_npm_fails(tmp_path: Path) -> None:
    result, _, _ = _run_install_function(tmp_path, npm_exit=1)
    assert result.returncode != 0
    assert "DeepSeek Harness" in result.stderr


def test_install_function_fails_loudly_when_the_plugin_add_fails(tmp_path: Path) -> None:
    result, _, _ = _run_install_function(tmp_path, plugin_exit=1)
    assert result.returncode != 0
    assert "Command Code" in result.stderr


# --- README ------------------------------------------------------------------


def test_readme_documents_the_dsh_setup() -> None:
    text = README.read_text()
    for needle in (
        "## DeepSeek Harness",
        "@deepseek-ai/dsh@0.1.5-rc.1",
        "@mars-sea/dsh-commandcode-provider@0.10.6",
        "~/.dsh",
        "OPENCODE_API_KEY",
        "COMMANDCODE_API_KEY",
        "3080",
        "dsh --version",
        "Rebuild Container",
        "~/.dsh/cordis.patch.yml",
        "effort の設定項目が無く",
    ):
        assert needle in text, f"{needle} missing from .devcontainer/README.md"
