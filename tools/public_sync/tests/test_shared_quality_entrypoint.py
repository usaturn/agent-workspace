import os
import re
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

import pytest

from tools.public_sync.manifest import load_manifest
from tools.public_sync.model import Ownership, RepositorySide

ROOT = Path(__file__).resolve().parents[3]

FRONTEND_SHARED_PATHS = (
    ".nvmrc",
    ".prettierignore",
    "eslint.config.mjs",
    "package-lock.json",
    "package.json",
    "prettier.config.mjs",
    "stylelint.config.mjs",
    "tsconfig.json",
)

FORBIDDEN_SHARED_TEXT = (
    "maatlog-devenv",
    "./devenv/",
    "/workspaces/maatlog/devenv/",
    "private Git submodule",
    "私有 Git サブモジュール",
    '"devenv",  # private サブモジュール',
    # Parent-only directory names must not leak into shared files (issue #16).
    '".agents"',
    '".claude"',
    '".codex"',
    '".devcontainer"',
    '".pi"',
    '"devenv",',
    '"docs_draft"',
    '"reviews"',
    "maatlog-0.1.0/sync/",
    "maatlog-0.1.0/tools/",
)


def test_shared_quality_entrypoint_is_public_safe() -> None:
    script = ROOT / "scripts/ci/verify.sh"
    assert script.is_file()
    assert script.stat().st_mode & 0o111
    text = script.read_text()
    assert "uv lock --check" in text
    assert "uv sync --locked --all-groups" in text
    assert "uv build --out-dir dist --clear" in text
    assert "uvx twine check --strict dist/*" in text
    assert re.search(r"(?m)^    uv build$", text) is None
    # The parent-only distribution gate runs only where the parent tooling exists.
    assert "uv run --no-sync pytest tools/public_sync/tests/test_distribution_gate.py -v" in text
    assert "if [[ -d tools/public_sync ]]; then" in text
    manifest = load_manifest(ROOT / "sync/public-files.toml")
    assert manifest.classify(PurePosixPath("scripts/ci/verify.sh"), RepositorySide.PUBLIC) is Ownership.SHARED


def test_shared_readmes_do_not_disclose_private_environment() -> None:
    text = (ROOT / "README.rst").read_text() + (ROOT / "README.ja.rst").read_text()
    for forbidden in (
        "maatlog-devenv",
        "./devenv/setup.sh",
        "private Git submodule",
        "私有 Git サブモジュール",
    ):
        assert forbidden not in text


def _run_quality_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    profile: str,
) -> list[tuple[str, str, str]]:
    script = ROOT / "scripts/ci/verify.sh"
    calls = tmp_path / f"{profile}.calls"
    stub = '#!/usr/bin/env bash\nprintf \'%s\\t%s\\t%s\\n\' "$(basename "$0")" "$PWD" "$*" >> "$QUALITY_CALLS"\n'
    for name in ("npm", "uv", "uvx"):
        fake = tmp_path / name
        fake.write_text(stub)
        fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("QUALITY_CALLS", str(calls))

    subprocess.run([str(script), profile], cwd=tmp_path, check=True)

    entries: list[tuple[str, str, str]] = []
    for line in calls.read_text().splitlines():
        tool, cwd, argv = line.split("\t", 2)
        entries.append((tool, cwd, argv))
    assert entries
    assert all(cwd == str(ROOT) for _tool, cwd, _argv in entries)
    return entries


def test_full_profile_installs_node_before_tests_and_runs_frontend_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries = _run_quality_profile(tmp_path, monkeypatch, "full")
    calls = [(tool, argv) for tool, _cwd, argv in entries]
    assert ("npm", "ci") in calls
    assert ("npm", "run check") in calls
    npm_ci = calls.index(("npm", "ci"))
    pytest_call = next(index for index, call in enumerate(calls) if call[0] == "uv" and "pytest -v" in call[1])
    frontend = calls.index(("npm", "run check"))
    build = next(index for index, call in enumerate(calls) if call == ("uv", "build --out-dir dist --clear"))
    assert npm_ci < pytest_call < frontend < build
    assert all("not browser" not in argv for tool, argv in calls if tool == "uv" and "pytest" in argv)
    # full プロファイルが Python 側の静的検査を実行することを固定する（呼び出し順は問わない）。
    uv_argv = "\n".join(argv for tool, argv in calls if tool == "uv")
    assert "run --no-sync ruff format --check src tests tools" in uv_argv
    assert "run --no-sync ruff check src tests tools" in uv_argv
    assert "run --no-sync pyright src tests tools" in uv_argv


@pytest.mark.parametrize("profile", ["minimum", "latest"])
def test_compatibility_profiles_skip_browser_and_node_tools(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    profile: str,
) -> None:
    entries = _run_quality_profile(tmp_path, monkeypatch, profile)
    calls = [(tool, argv) for tool, _cwd, argv in entries]
    assert all(tool != "npm" for tool, _argv in calls)
    pytest_calls = [argv for tool, argv in calls if tool == "uv" and "pytest" in argv]
    assert pytest_calls == ["run --no-sync pytest -m not browser -v tests tools/public_sync/tests"]


def test_shared_pyproject_references_only_public_present_paths() -> None:
    checkout = ROOT / "public"
    assert (checkout / ".git").exists(), "public submodule is not initialized; run: git submodule update --init public"
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pytest_options = data.get("tool", {}).get("pytest", {}).get("ini_options", {})
    referenced = [*pytest_options.get("testpaths", []), *pytest_options.get("pythonpath", [])]
    referenced.extend(data.get("tool", {}).get("pyright", {}).get("include", []))
    for relative in referenced:
        assert (checkout / relative).is_dir(), f"shared pyproject.toml references a parent-only path: {relative}"


def test_tracked_shared_text_is_public_safe() -> None:
    manifest = load_manifest(ROOT / "sync/public-files.toml")
    roots = tuple(root.as_posix() for root in manifest.shared)
    completed = subprocess.run(
        ["git", "ls-files", "-z", "--", *roots],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    for encoded in completed.stdout.split(b"\0"):
        if not encoded:
            continue
        path = ROOT / encoded.decode("utf-8")
        if not path.is_file() or path.is_symlink():
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        for forbidden in FORBIDDEN_SHARED_TEXT:
            assert forbidden not in text, path


def test_frontend_quality_root_files_are_public_shared() -> None:
    manifest = load_manifest(ROOT / "sync/public-files.toml")
    for relative in FRONTEND_SHARED_PATHS:
        assert manifest.classify(PurePosixPath(relative), RepositorySide.PUBLIC) is Ownership.SHARED
