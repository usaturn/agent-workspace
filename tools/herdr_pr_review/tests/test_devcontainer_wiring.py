"""~/bin/herdr-pr-review のラッパー、個人設定の雛形、install_beforehand.bash の配置の試験（#451）。"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from tools.herdr_pr_review.config import load_config
from tools.herdr_pr_review.models import MAX_REVIEWERS

REPO_ROOT = Path(__file__).resolve().parents[3]
DEVCONTAINER = REPO_ROOT / ".devcontainer"
WRAPPER = DEVCONTAINER / "herdr-pr-review.bash"
LAUNCH_WRAPPER = DEVCONTAINER / "herdr-pr-review-launch.bash"
TEMPLATE = DEVCONTAINER / "herdr-pr-review.toml"
INSTALL_SCRIPT = DEVCONTAINER / "install_beforehand.bash"
PACKAGE = REPO_ROOT / "tools" / "herdr_pr_review"
CONFIG = Path(".config") / "herdr-pr-review" / "config.toml"

# 受けた cwd・PYTHONPATH・引数を記録し、FAKE_UV_EXIT で終了する偽の uv
FAKE_UV = """\
#!/bin/bash
{
    printf 'cwd=%s\\n' "$PWD"
    printf 'pythonpath=%s\\n' "${PYTHONPATH:-}"
    for arg in "$@"; do
        printf 'arg=%s\\n' "$arg"
    done
} >"${FAKE_UV_LOG}"
exit "${FAKE_UV_EXIT:-0}"
"""

# コピー先が FAKE_CP_FAIL_ON で終わる cp だけを失敗させる
FAKE_CP = """\
#!/bin/bash
dst="${@: -1}"
case "${dst}" in
*"${FAKE_CP_FAIL_ON:-/nonexistent}") exit 1 ;;
esac
exec /bin/cp "$@"
"""


def _executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_wrapper_is_an_executable_bash_script() -> None:
    assert os.access(WRAPPER, os.X_OK)
    subprocess.run(["bash", "-n", str(WRAPPER)], check=True)


@pytest.mark.parametrize(("inherited", "expected"), [(None, ""), ("/existing", ":/existing")])
def test_wrapper_runs_its_own_checkout_through_uv_without_changing_the_directory(
    tmp_path: Path, inherited: str | None, expected: str
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _executable(bin_dir / "uv", FAKE_UV)
    link = tmp_path / "home-bin" / "herdr-pr-review"
    link.parent.mkdir()
    link.symlink_to(WRAPPER)
    caller = tmp_path / "caller"
    caller.mkdir()
    log = tmp_path / "uv.log"
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_UV_LOG": str(log), "FAKE_UV_EXIT": "7"}
    env.pop("PYTHONPATH", None)
    if inherited is not None:
        env["PYTHONPATH"] = inherited

    result = subprocess.run(
        [str(link), "#445", "--extra"], cwd=caller, env=env, capture_output=True, text=True, check=False
    )

    assert result.returncode == 7, result.stderr
    lines = log.read_text(encoding="utf-8").splitlines()
    assert lines[:2] == [f"cwd={caller}", f"pythonpath={REPO_ROOT}{expected}"]
    assert [line.removeprefix("arg=") for line in lines[2:]] == [
        "run",
        "--project",
        f"{REPO_ROOT}/tools/devenv",
        "--locked",
        "--quiet",
        "python",
        "-P",
        "-m",
        "tools.herdr_pr_review",
        "#445",
        "--extra",
    ]


def test_launch_wrapper_is_an_executable_bash_script() -> None:
    assert os.access(LAUNCH_WRAPPER, os.X_OK)
    subprocess.run(["bash", "-n", str(LAUNCH_WRAPPER)], check=True)


def test_launch_wrapper_runs_the_launch_module_through_uv(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _executable(bin_dir / "uv", FAKE_UV)
    link = tmp_path / "home-bin" / "herdr-pr-review-launch"
    link.parent.mkdir()
    link.symlink_to(LAUNCH_WRAPPER)
    caller = tmp_path / "caller"
    caller.mkdir()
    log = tmp_path / "uv.log"
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_UV_LOG": str(log), "FAKE_UV_EXIT": "7"}
    env.pop("PYTHONPATH", None)

    result = subprocess.run([str(link), "509", "--check"], cwd=caller, env=env, capture_output=True, text=True)

    assert result.returncode == 7, result.stderr
    lines = log.read_text(encoding="utf-8").splitlines()
    assert lines[:2] == [f"cwd={caller}", f"pythonpath={REPO_ROOT}"]
    assert [line.removeprefix("arg=") for line in lines[2:]] == [
        "run",
        "--project",
        f"{REPO_ROOT}/tools/devenv",
        "--locked",
        "--quiet",
        "python",
        "-P",
        "-m",
        "tools.herdr_pr_review.launch",
        "509",
        "--check",
    ]


def test_template_is_a_valid_config_with_distinct_reviewer_commands() -> None:
    # 雛形の起動コマンドは運用で変わるため、値ではなく構造だけを検証する
    config = load_config(TEMPLATE)
    commands = [entry.command for entry in config.reviewers]
    assert 1 <= len(commands) <= MAX_REVIEWERS
    assert len(commands) == len(set(commands))
    assert config.planner.command


def test_package_code_does_not_hardcode_the_template_commands() -> None:
    config = load_config(TEMPLATE)
    commands = {entry.command for entry in config.reviewers} | {config.planner.command}
    for path in sorted(PACKAGE.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for command in commands:
            assert f'"{command}"' not in text, f"{path.name} に起動コマンド {command!r} が書かれている"


def _install_functions(*names: str) -> str:
    """install_beforehand.bash から関数の定義（行頭の `name() {` から行頭の `}` まで）を切り出す。"""
    text = INSTALL_SCRIPT.read_text(encoding="utf-8")
    parts: list[str] = []
    for name in names:
        match = re.search(rf"(?ms)^{name}\(\) \{{\n.*?^\}}\n", text)
        assert match is not None, f"{name} is not defined in install_beforehand.bash"
        parts.append(match.group(0))
    return "".join(parts)


def _place(tmp_path: Path, home: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    """place_herdr_helpers を、一時 HOME とこの checkout の WORKSPACE_ROOT で実行する。"""
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir(exist_ok=True)
    _executable(bin_dir / "cp", FAKE_CP)
    script = _install_functions("place_herdr_pr_review_config", "place_herdr_helpers") + "place_herdr_helpers\n"
    env = {
        **os.environ,
        "HOME": str(home),
        "WORKSPACE_ROOT": str(REPO_ROOT),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
    }
    env.pop("XDG_CONFIG_HOME", None)
    env.update(extra)
    return subprocess.run(["bash", "-c", script], cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    return path


def test_installer_links_the_wrapper_and_places_the_template(tmp_path: Path, home: Path) -> None:
    result = _place(tmp_path, home)

    assert result.returncode == 0, result.stderr
    link = home / "bin" / "herdr-pr-review"
    assert link.is_symlink()
    assert os.readlink(link) == str(WRAPPER)
    launch_link = home / "bin" / "herdr-pr-review-launch"
    assert launch_link.is_symlink()
    assert os.readlink(launch_link) == str(LAUNCH_WRAPPER)
    assert (home / CONFIG).read_bytes() == TEMPLATE.read_bytes()


def test_installer_keeps_an_existing_config(tmp_path: Path, home: Path) -> None:
    existing = home / CONFIG
    existing.parent.mkdir(parents=True)
    existing.write_text('reviewers = ["mine"]\nplanner = "mine"\n', encoding="utf-8")

    result = _place(tmp_path, home)

    assert result.returncode == 0, result.stderr
    assert existing.read_text(encoding="utf-8") == 'reviewers = ["mine"]\nplanner = "mine"\n'


def test_installer_keeps_a_dangling_config_symlink(tmp_path: Path, home: Path) -> None:
    link = home / CONFIG
    link.parent.mkdir(parents=True)
    target = tmp_path / "elsewhere" / "config.toml"
    link.symlink_to(target)

    result = _place(tmp_path, home)

    assert result.returncode == 0, result.stderr
    assert link.is_symlink()
    assert not target.exists()


def test_installer_follows_an_absolute_xdg_config_home(tmp_path: Path, home: Path) -> None:
    xdg = tmp_path / "xdg"

    result = _place(tmp_path, home, XDG_CONFIG_HOME=str(xdg))

    assert result.returncode == 0, result.stderr
    assert (xdg / "herdr-pr-review" / "config.toml").read_bytes() == TEMPLATE.read_bytes()
    assert not (home / CONFIG).exists()


def test_installer_ignores_a_relative_xdg_config_home(tmp_path: Path, home: Path) -> None:
    result = _place(tmp_path, home, XDG_CONFIG_HOME="relative")

    assert result.returncode == 0, result.stderr
    assert (home / CONFIG).read_bytes() == TEMPLATE.read_bytes()


def test_installer_reports_a_failed_template_copy(tmp_path: Path, home: Path) -> None:
    result = _place(tmp_path, home, FAKE_CP_FAIL_ON="herdr-pr-review/config.toml")

    assert result.returncode != 0
    assert not (home / CONFIG).exists()
