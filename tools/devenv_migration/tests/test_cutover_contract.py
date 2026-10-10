from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
# 親リポジトリに置かないアプリの公開内容（AGENTS.md の分担）。アプリの変更を親へ誤って commit
# していないかを検査する。アプリ側の構成を変えるときは、この一覧も合わせて更新する。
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
)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def test_no_parent_app_paths_are_tracked() -> None:
    tracked = set(git("ls-files", "-z").split("\0"))
    remaining = {name for name in tracked for root in FORBIDDEN if name == root or name.startswith(root + "/")}
    assert not remaining
