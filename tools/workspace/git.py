"""git の読み取りと、GitHub の URL の解析。"""

import os
import re
import subprocess
from pathlib import Path

from tools.workspace.errors import WorkspaceError

_GITHUB_URL = re.compile(
    r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/(?P<name>[A-Za-z0-9._-]+?)(?:\.git)?/?"
)


def reject_git_location_overrides() -> None:
    if any(name in os.environ for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")):
        raise WorkspaceError("Git の作業場所を上書きする環境変数が設定されている")


def run_git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True)
    if result.returncode:
        raise WorkspaceError(f"git {' '.join(args)} に失敗した（{cwd}）: {os.fsdecode(result.stderr).strip()}")
    # Git はパスに続けて改行を 1 つ出す。パスの末尾の空白や改行は残す。
    return os.fsdecode(result.stdout.removesuffix(b"\n"))


def main_worktree(anchor: Path) -> Path:
    """`anchor` を含むリポジトリの main worktree を返す。"""
    common = Path(run_git(anchor, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    if common.name != ".git":
        raise WorkspaceError(f"main worktree の .git ではない: {common}")
    return common.parent


def toplevel(path: Path) -> Path:
    return Path(run_git(path, "rev-parse", "--show-toplevel")).resolve()


def is_linked_worktree(checkout: Path) -> bool:
    git_dir = Path(run_git(checkout, "rev-parse", "--path-format=absolute", "--git-dir")).resolve()
    common_dir = Path(run_git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    return git_dir != common_dir


def origin_url(checkout: Path) -> str:
    """リポジトリのローカル設定にある origin の URL を返す。

    `git remote get-url` と違って `url.<base>.insteadOf` を展開しない。ローカルの mirror に
    insteadOf で向けた checkout でも、設定した GitHub の URL で登録先を判定できる。
    """
    result = subprocess.run(
        [
            "git",
            "-C",
            str(checkout),
            "config",
            "--includes",
            "--show-scope",
            "--null",
            "--get-all",
            "remote.origin.url",
        ],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if result.returncode:
        raise WorkspaceError(f"origin の設定を読めない: {checkout}")

    fields = result.stdout.removesuffix("\0").split("\0")
    if not result.stdout.endswith("\0") or len(fields) % 2:
        raise WorkspaceError(f"origin の設定を解析できない: {checkout}")
    # include の設定も、それを読み込んだ local / worktree のスコープを持つ。
    urls = {
        value.strip() for scope, value in zip(fields[::2], fields[1::2], strict=True) if scope in {"local", "worktree"}
    }
    if len(urls) != 1:
        raise WorkspaceError(f"origin の URL をリポジトリの設定から一意に決められない: {checkout}")
    (url,) = urls
    if not url:
        raise WorkspaceError(f"origin が設定されていない: {checkout}")
    return url


_USERINFO = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*://)[^/@]*@")


def redact_url(url: str) -> str:
    """`scheme://user:token@host/...` の userinfo を伏せる。エラーメッセージに出す URL に使う。"""
    return _USERINFO.sub(r"\1***@", url)


def repo_from_url(url: str) -> str | None:
    """GitHub の URL から `owner/repo` を返す。GitHub の URL でなければ None。"""
    match = _GITHUB_URL.fullmatch(url)
    if match is None or match["name"] in {".", ".."}:
        return None
    return f"{match['owner']}/{match['name']}"
