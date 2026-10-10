"""git の読み取りと、GitHub の URL の解析。"""

import re
import subprocess
from pathlib import Path

from tools.workspace.errors import WorkspaceError

_GITHUB_URL = re.compile(
    r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/(?P<name>[A-Za-z0-9._-]+?)(?:\.git)?/?"
)


def run_git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise WorkspaceError(f"git {' '.join(args)} に失敗した（{cwd}）: {result.stderr.strip()}")
    return result.stdout.strip()


def main_worktree(anchor: Path) -> Path:
    """`anchor` を含むリポジトリの main worktree を返す。"""
    common = Path(run_git(anchor, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    if common.name != ".git":
        raise WorkspaceError(f"main worktree の .git ではない: {common}")
    return common.parent


def toplevel(path: Path) -> Path:
    return Path(run_git(path, "rev-parse", "--show-toplevel")).resolve()


def origin_url(checkout: Path) -> str:
    """設定した origin の URL を返す。

    `git remote get-url` と違って `url.<base>.insteadOf` を展開しない。ローカルの mirror に
    insteadOf で向けた checkout でも、設定した GitHub の URL で登録先を判定できる。
    """
    result = subprocess.run(
        ["git", "-C", str(checkout), "config", "--get", "remote.origin.url"],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if result.returncode or not result.stdout.strip():
        raise WorkspaceError(f"origin が設定されていない: {checkout}")
    return result.stdout.strip()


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
