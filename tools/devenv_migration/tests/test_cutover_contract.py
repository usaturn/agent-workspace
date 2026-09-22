from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FORBIDDEN = (
    "src",
    "tests",
    "docs",
    "README.rst",
    "README.ja.rst",
    "pyproject.toml",
    "uv.lock",
    "LICENSE",
    "NOTICE",
    "scripts/ci/verify.sh",
    ".nvmrc",
    ".prettierignore",
    "eslint.config.mjs",
    "package-lock.json",
    "package.json",
    "prettier.config.mjs",
    "stylelint.config.mjs",
    "tsconfig.json",
    "tools/public_sync",
    "sync",
)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def test_no_parent_app_or_sync_paths_are_tracked() -> None:
    tracked = set(git("ls-files", "-z").split("\0"))
    remaining = {name for name in tracked for root in FORBIDDEN if name == root or name.startswith(root + "/")}
    assert not remaining


def test_public_submodule_configuration_is_preserved() -> None:
    assert git("config", "-f", ".gitmodules", "--get", "submodule.public.path") == "public"
    assert (
        git("config", "-f", ".gitmodules", "--get", "submodule.public.url") == "https://github.com/usaturn/maatlog.git"
    )
    assert git("config", "-f", ".gitmodules", "--get", "submodule.public.branch") == "main"
    assert not subprocess.run(
        ["git", "config", "-f", ".gitmodules", "--get", "submodule.public.ignore"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    ).stdout
