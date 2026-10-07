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


def test_public_gitlink_is_the_verified_checkpoint() -> None:
    # 通常の commit に public の gitlink が紛れ込むと、ここで失敗する。gitlink を進める
    # checkpoint commit では、検証済みの SHA に合わせてこの期待値も同じ commit で更新する。
    assert git("ls-tree", "HEAD", "public") == ("160000 commit 6d59e0c74efab56d66cf080ec81c7bab8d5b121d\tpublic")


def test_public_submodule_configuration_is_preserved() -> None:
    # path と url は分担（AGENTS.md）と repository-ownership の照合の前提。ignore を設定すると
    # `git diff --cached` が gitlink の stage を隠し、stage 済みの検出が効かなくなる。
    # これらを変えるときは、このテストも合わせて更新する。
    assert git("config", "-f", ".gitmodules", "--get", "submodule.public.path") == "public"
    assert (
        git("config", "-f", ".gitmodules", "--get", "submodule.public.url") == "https://github.com/usaturn/maatlog.git"
    )
    assert not subprocess.run(
        ["git", "config", "-f", ".gitmodules", "--get", "submodule.public.ignore"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    ).stdout
