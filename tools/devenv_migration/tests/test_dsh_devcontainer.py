"""DSH の導入テスト: 利用者の cordis patch を黙って壊さないこと。

- `install_beforehand.bash` の `install_deepseek_harness()` が、既存の `~/.dsh/cordis.patch.yml` の
  利用者の entry・コメントを残し、managed block を一度だけ足す（再ビルドで足し直さない）
- 段階 2（#628）より前の区切りを持つ patch に block を足し直さない
- 旧 settings.yaml を消さない。inventory の判定はブロックの境界を見る。違う版の dsh では続けない
- README の移行手順も、利用者の内容と移行前の退避（`.bak`）を残す

`install_deepseek_harness()` は fake の npm / dsh を PATH に置いて実行する。期待値に marker や雛形を
写さず、入力が残ること・2 回目の実行で内容が変わらないことで確かめる。
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

DEVCONTAINER_DIR = Path(__file__).resolve().parents[3] / ".devcontainer"
INSTALL_SCRIPT = DEVCONTAINER_DIR / "install_beforehand.bash"
README = DEVCONTAINER_DIR / "README.md"


def _script_constant(name: str) -> str:
    match = re.search(rf'(?m)^readonly {name}="([^"]+)"$', INSTALL_SCRIPT.read_text())
    assert match is not None, f"{name} must be declared in install_beforehand.bash"
    return match.group(1)


# fake の dsh が返す版は install_beforehand.bash の宣言から読む（テストに写さない）。
DSH_VERSION = _script_constant("DSH_VERSION")


def _comment_lines(text: str) -> str:
    """入力のうち行全体のコメントの行（改行付き）。"""
    return "".join(line + "\n" for line in text.splitlines() if line.lstrip().startswith("#"))


def _yaml_lines(text: str) -> list[str]:
    """コメントでない行（利用者の YAML）。"""
    return [line for line in text.splitlines() if not line.lstrip().startswith("#")]


# --- install_beforehand.bash -------------------------------------------------


def _install_text() -> str:
    return INSTALL_SCRIPT.read_text()


def _function_text(name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", _install_text(), re.MULTILINE | re.DOTALL)
    assert match is not None, f"{name}() not found in install_beforehand.bash"
    return match.group(0)


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


PROVIDER_DUMP_CONFIG_WEB = """\
- id: agent
  name: '@deepseek-ai/dsh-agent'
- id: plugin-package-inventory-deepseek
  name: '@deepseek-ai/dsh-plugin-package-inventory-deepseek'
  config:
    enabled: false
- id: llm-pi-ai
  config:
    providers:
      opencode-go:
        apiKeyEnv: OPENCODE_API_KEY
        models:
          - id: deepseek-v4.1-flash
- id: llm-commandcode
  config:
    apiKeyEnv: COMMANDCODE_API_KEY
    apiBase: https://api.commandcode.ai
    webSearch: false
- id: agent-default-model
  config:
    provider: opencode-go
    model: deepseek-v4.1-flash
    reasoningEffort: max
"""


def _run_install_function(
    tmp_path: Path,
    *,
    reported_version: str = DSH_VERSION,
    dump_config_web: str = PROVIDER_DUMP_CONFIG_WEB,
    existing_settings: str | None = None,
    existing_cordis_patch: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path]:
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
    _write_executable(bin_dir / "npm", "#!/bin/bash\nexit 0\n")
    _write_executable(
        bin_dir / "dsh",
        f"""#!/bin/bash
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
# この環境では Web 以外の profile / plugin は利用できない。
if [ "$profile" != "web" ]; then
    printf 'Only the web profile is available: %s\\n' "$*" >&2
    exit 64
fi
for arg in "$@"; do
    if [ "$arg" = "--dump-config" ]; then
        cat "$FAKE_DUMP_CONFIG_WEB"
        exit 0
    fi
done
exit 0
""",
    )
    fragment = tmp_path / "fragment.bash"
    # 関数が読む DSH の定数（版・managed block の区切り）を、名前を写さずにすべて取り出す。
    # 取り出し漏れは set -u の未定義の変数のエラーになる。
    constants = [line for line in _install_text().splitlines() if re.match(r"readonly DSH_[A-Z_]+=", line)]
    fragment.write_text(
        "\n".join(
            [
                "set -u",
                *constants,
                _function_text("ensure_user_writable_dir"),
                _function_text("ensure_dsh_cordis_patch"),
                _function_text("assert_dsh_provider_entries"),
                _function_text("install_deepseek_harness"),
                "install_deepseek_harness",
                "",
            ]
        )
    )
    env = {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_DUMP_CONFIG_WEB": str(dump_web),
    }
    result = subprocess.run(
        ["bash", str(fragment)], cwd=DEVCONTAINER_DIR.parent, env=env, capture_output=True, text=True
    )
    return result, home


def _install_with_patch(case_dir: Path, existing: str) -> str:
    """既存の patch を置いて導入し、導入後の patch を返す。"""
    case_dir.mkdir()
    result, home = _run_install_function(case_dir, existing_cordis_patch=existing)
    assert result.returncode == 0, result.stderr
    return (home / ".dsh/cordis.patch.yml").read_text()


def test_install_function_appends_the_managed_block_to_an_existing_patch(tmp_path: Path) -> None:
    existing = "# user comment\n- id: llm-deepseek\n  config:\n    streamIdleTimeoutMs: 1000\n"
    text = _install_with_patch(tmp_path / "first", existing)
    assert text.startswith(existing)
    # 再ビルド: managed block を足し直さない（後の block が利用者の編集を上書きしない）
    assert _install_with_patch(tmp_path / "rebuild", text) == text


def test_install_function_renames_legacy_markers_without_touching_the_block(tmp_path: Path) -> None:
    # 段階 2（#628）より前の区切りを持つ、実際に残っている旧ファイルの形。
    existing = (
        "- id: other\n"
        "# BEGIN maatlog managed provider config — rebuilds do not update this block.\n"
        "- id: agent-default-model\n  config:\n    model: user-choice\n"
        "# END maatlog managed provider config\n"
        "# trailing note\n"
    )
    text = _install_with_patch(tmp_path / "first", existing)
    # block を足さず、利用者の YAML（区切りの間の選択を含む）を変えない
    assert len(text.splitlines()) == len(existing.splitlines())
    assert _yaml_lines(text) == _yaml_lines(existing)
    assert _install_with_patch(tmp_path / "rebuild", text) == text


def test_install_function_keeps_comments_when_initializing_an_empty_patch(tmp_path: Path) -> None:
    existing = "# my notes\n# keep me\n"
    text = _install_with_patch(tmp_path / "first", existing)
    assert text.startswith(existing)
    assert _install_with_patch(tmp_path / "rebuild", text) == text


def test_install_function_preserves_comments_around_an_empty_patch_root(tmp_path: Path) -> None:
    existing = "# first note\n[]\n  # last note"
    text = _install_with_patch(tmp_path / "first", existing)
    assert text.startswith(_comment_lines(existing))
    assert _install_with_patch(tmp_path / "rebuild", text) == text


def test_install_function_keeps_an_existing_settings_file(tmp_path: Path) -> None:
    sentinel = "llm-deepseek:\n  reasoningEffort: low\n"
    result, home = _run_install_function(tmp_path, existing_settings=sentinel)
    assert result.returncode == 0, result.stderr
    assert (home / ".dsh/settings.yaml").read_text() == sentinel


def test_install_function_fails_loudly_when_the_package_inventory_stays_enabled(tmp_path: Path) -> None:
    # inventory の entry に config が無く、直後の別の entry が enabled: false を持つ形。provider の entry は
    # そろえ、ブロックの境界を見ない判定だけが通してしまう入力にする。
    dump_config = PROVIDER_DUMP_CONFIG_WEB.replace(
        "  name: '@deepseek-ai/dsh-plugin-package-inventory-deepseek'\n  config:\n    enabled: false\n",
        "  name: '@deepseek-ai/dsh-plugin-package-inventory-deepseek'\n"
        "- id: some-other-plugin\n  config:\n    enabled: false\n",
    )
    assert dump_config != PROVIDER_DUMP_CONFIG_WEB
    result, _ = _run_install_function(tmp_path, dump_config_web=dump_config)
    assert result.returncode != 0


def test_install_function_fails_loudly_on_version_mismatch(tmp_path: Path) -> None:
    result, _ = _run_install_function(tmp_path, reported_version="0.0.0")
    assert result.returncode != 0


# --- README ------------------------------------------------------------------


def _readme_bash_block(section: str, needle: str) -> str:
    text = README.read_text().split(f"### {section}\n", 1)[1].split("\n### ", 1)[0]
    blocks = [
        block for block in re.findall(r"^```bash\n(.*?)\n```$", text, re.MULTILINE | re.DOTALL) if needle in block
    ]
    assert len(blocks) == 1, f"expected one {section!r} block containing {needle!r}"
    return blocks[0]


def _readme_migration_target(case_dir: Path, existing: str) -> tuple[Path, Path]:
    """README の移行手順を実行する HOME と fake の dsh を用意し、(target, bin_dir) を返す。"""
    bin_dir = case_dir / "bin"
    bin_dir.mkdir(parents=True)
    _write_executable(bin_dir / "dsh", "#!/bin/bash\nprintf '%s\\n' '- id: llm-pi-ai'\n")
    target = case_dir / "home/.dsh/cordis.patch.yml"
    target.parent.mkdir(parents=True)
    target.write_text(existing)
    return target, bin_dir


def _run_readme_migration(target: Path, bin_dir: Path) -> str:
    script = _readme_bash_block("旧 settings.yaml からの移行", 'template=".devcontainer/dsh-cordis.patch.yml"')
    home = target.parent.parent
    result = subprocess.run(
        ["bash", "-eu", "-c", script],
        cwd=DEVCONTAINER_DIR.parent,
        env={**os.environ, "HOME": str(home), "PATH": f"{bin_dir}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return target.read_text()


def test_readme_migration_preserves_comments_around_an_empty_patch_root(tmp_path: Path) -> None:
    existing = "# first note\n[]\n  # last note\n"
    target, bin_dir = _readme_migration_target(tmp_path, existing)

    text = _run_readme_migration(target, bin_dir)
    assert text.startswith(_comment_lines(existing))

    # 2 回目の適用で内容も移行前の退避（.bak）も変えない
    assert _run_readme_migration(target, bin_dir) == text
    assert target.with_suffix(".yml.bak").read_text() == existing


def test_readme_migration_keeps_existing_content_on_repeated_application(tmp_path: Path) -> None:
    # 追記の分岐（利用者の entry）と、コメントだけの分岐
    for index, existing in enumerate(("- id: user-entry\n  config: {}\n", "# keep me\n")):
        target, bin_dir = _readme_migration_target(tmp_path / f"case-{index}", existing)
        text = _run_readme_migration(target, bin_dir)
        assert text.startswith(existing)
        assert _run_readme_migration(target, bin_dir) == text
        assert target.with_suffix(".yml.bak").read_text() == existing
