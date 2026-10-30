import os
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[3]


def tracked_test_dirs() -> list[str]:
    """実リポジトリで追跡している test_*.py のディレクトリ（root からの相対パス）。"""
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=SOURCE_ROOT, check=True, capture_output=True, text=True
    ).stdout.split("\0")
    return sorted(
        {
            Path(name).parent.as_posix()
            for name in tracked
            if Path(name).name.startswith("test_") and name.endswith(".py")
        }
    )


def make_minimal_parent_fixture(
    tmp_path: Path, failure: str | None = None, pytest_python: str | None = None
) -> tuple[Path, dict[str, str]]:
    root = tmp_path / "parent"
    for part in ("scripts/ci", "tools/devenv", *tracked_test_dirs()):
        (root / part).mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE_ROOT / "scripts/ci/verify-devenv.sh", root / "scripts/ci/verify-devenv.sh")
    shutil.copy2(SOURCE_ROOT / "tools/devenv/pyproject.toml", root / "tools/devenv/pyproject.toml")
    shutil.copy2(SOURCE_ROOT / "tools/devenv/uv.lock", root / "tools/devenv/uv.lock")
    # コピーした pyproject.toml の addopts が tools.test_support.isolation を pytest プラグインとして読み込むため、
    # フィクスチャ内の pytest が起動できるようにプラグインとその親パッケージも置く
    for plugin_file in ("tools/__init__.py", "tools/test_support/__init__.py", "tools/test_support/isolation.py"):
        (root / plugin_file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE_ROOT / plugin_file, root / plugin_file)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "uv"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        f"failure = {failure!r}\n"
        f"pytest_python = {pytest_python!r}\n"
        "args = sys.argv[1:]\n"
        "command = args[args.index('--no-sync') + 1:] if '--no-sync' in args else []\n"
        "stage = 'sync' if args[0] == 'sync' else ('ruff-' + command[1] if command[0] == 'ruff' else command[0])\n"
        "if stage == 'pytest' and pytest_python:\n"
        "    os.execv(pytest_python, [pytest_python, '-m', 'pytest', *command[1:]])\n"
        "sys.exit(23 if stage == failure else 0)\n"
    )
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    return root, env


def run_runner(root: Path, env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(root / "scripts/ci/verify-devenv.sh")],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_runner_propagates_a_failed_check(tmp_path: Path) -> None:
    # 途中の検査の失敗が、最後の pytest の終了コードに隠れて成功扱いにならない
    root, env = make_minimal_parent_fixture(tmp_path, failure="ruff-check")
    result = run_runner(root, env=env, cwd=tmp_path)
    assert result.returncode != 0


def test_runner_runs_every_tracked_test_directory(tmp_path: Path) -> None:
    # 対象のディレクトリを写さず、実リポジトリで追跡しているテストのディレクトリがすべて実行されることを確かめる
    root, env = make_minimal_parent_fixture(tmp_path, pytest_python=sys.executable)
    markers = tmp_path / "markers"
    markers.mkdir()
    directories = tracked_test_dirs()
    for index, relative in enumerate(directories):
        (root / relative / f"test_marker_{index}.py").write_text(
            "import os\nfrom pathlib import Path\n\n\n"
            f"def test_marker() -> None:\n    Path(os.environ['VERIFY_MARKERS'], {str(index)!r}).touch()\n"
        )
    result = run_runner(root, env={**env, "VERIFY_MARKERS": str(markers)}, cwd=root)
    assert result.returncode == 0, result.stdout + result.stderr
    assert sorted(int(path.name) for path in markers.iterdir()) == list(range(len(directories)))


def test_runner_scopes_conftest_fixtures_to_their_directory(tmp_path: Path) -> None:
    root, env = make_minimal_parent_fixture(tmp_path, pytest_python=sys.executable)
    # 自分のディレクトリのテストにだけ効くはずの autouse の fixture。nodeid が repo の root からのパスかも確かめる
    (root / "tools/agent_runner/tests/conftest.py").write_text(
        "import pytest\n\n\n"
        "@pytest.fixture(autouse=True)\n"
        "def agent_runner_only(request: pytest.FixtureRequest) -> None:\n"
        "    assert request.node.nodeid.startswith('tools/agent_runner/tests/'), request.node.nodeid\n"
    )
    (root / "tools/agent_runner/tests/test_inside.py").write_text("def test_inside() -> None:\n    pass\n")
    (root / "tools/workspace/tests/test_outside.py").write_text("def test_outside() -> None:\n    pass\n")
    result = run_runner(root, env=env, cwd=root)
    assert result.returncode == 0, result.stdout + result.stderr
