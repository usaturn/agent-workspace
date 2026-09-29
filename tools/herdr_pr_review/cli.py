"""herdr-pr-review の入口（#451）: PR の指定と環境を確かめ、run_review を実行して結果を表示する。

~/bin/herdr-pr-review（.devcontainer/herdr-pr-review.bash への symlink）から python -m で呼ばれる。
各ペインの cwd は、実行した場所にかかわらず親リポジトリのメインの作業ツリーにそろえる。
pr-review はペインの toplevel に成果物を保存し、linked worktree には public/ が無いためである。
表示には起動コマンドと origin の URL を含めない（秘密を含みうるため）。
"""

import re
import subprocess
from pathlib import Path

from tools.herdr_pr_review.models import HerdrPrReviewError

_PARENT_ORIGIN = re.compile(
    r"(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)usaturn/maatlog-poc(?:\.git)?/?",
    re.IGNORECASE,
)


class RepoRootError(HerdrPrReviewError):
    """親リポジトリのメインの作業ツリーを決められない。"""


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", str(cwd), *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise RepoRootError(f"git を実行できません: {error.strerror or type(error).__name__}") from error


def resolve_repo_root(cwd: Path) -> Path:
    """親リポジトリのメインの作業ツリー。

    public/ の submodule の中なら superproject から、linked worktree の中ならメインの作業ツリーへ寄せる。
    """
    superproject = _git(cwd, "rev-parse", "--show-superproject-working-tree")
    if superproject.returncode != 0:
        raise RepoRootError(f"git の作業ツリーの中で実行してください: {cwd}")
    start = Path(superproject.stdout.rstrip("\n")) if superproject.stdout.strip() else cwd
    listing = _git(start, "worktree", "list", "--porcelain", "-z")
    if listing.returncode != 0:
        raise RepoRootError(f"作業ツリーの一覧を取得できません: {start}")
    fields = listing.stdout.split("\0\0", 1)[0].split("\0")  # 最初の記録がメインの作業ツリー
    if not fields[0].startswith("worktree ") or "bare" in fields[1:]:
        raise RepoRootError(f"メインの作業ツリーがありません: {start}")
    root = Path(fields[0].removeprefix("worktree "))
    origin = _git(root, "remote", "get-url", "origin")
    if origin.returncode != 0 or not _PARENT_ORIGIN.fullmatch(origin.stdout.strip()):
        # origin の URL は資格情報を含みうるため表示しない
        raise RepoRootError(f"親リポジトリ usaturn/maatlog-poc の checkout の中で実行してください: {root}")
    return root
