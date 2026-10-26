"""実環境の形をしたワークスペース・親 repository と owned worktree の factory。

`create_workspace` は今の実環境の形（ワークスペースと、一覧に登録した `projects/<name>` の通常の
clone）を作る。`create_parent_repo` は段階 2（#628）より前の形（`public` submodule の gitlink を
持つ親）を作り、旧 `public/` の移行と、汎用の submodule の扱いのテストに使う。どちらも
ローカルの bare remote 経由の clone として作り、HEAD は実 checkout と同じく `origin/main` の
detached HEAD で、ローカルの `main` ブランチは無い。いずれもネットワークを使わない。
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from tools.test_support.registry import point_origin, write_registry

_GIT_FLAGS = (
    "-c",
    "protocol.file.allow=always",
    "-c",
    "user.name=Test",
    "-c",
    "user.email=test@example.invalid",
    "-c",
    "commit.gpgsign=false",
    # global の clone.defaultRemoteName に左右されず、親と submodule の clone の remote 名を
    # 実 checkout と同じ origin にする。コマンドラインの -c は submodule update が起動する clone にも伝わる。
    "-c",
    "clone.defaultRemoteName=origin",
)


class TestSupportError(Exception):
    """fixture の構築結果が期待する実環境の形と一致しないときに送出する。"""

    # 名前が `Test*` に一致するため、import した test module で pytest が収集しないようにする。
    __test__ = False


class SubmoduleState(Enum):
    """`create_parent_repo` が作る submodule の状態。利用側が `submodule_state` で明示する。"""

    PINNED = auto()  # 初期化済み・HEAD が gitlink と一致（`git submodule status` の先頭が ' '）


@dataclass(frozen=True, slots=True)
class ParentRepo:
    """`create_parent_repo` が作る親 repository の checkout とその remote。"""

    root: Path
    origin: Path


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *_GIT_FLAGS, "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    # 先頭の空白は `submodule status` の PINNED 記号（' '）を壊すため strip は末尾改行だけ。
    return result.stdout.rstrip("\n")


def _assert_public_pinned(root: Path) -> None:
    status_lines = _git(root, "submodule", "status").splitlines()
    public_line = next((line for line in status_lines if " public" in line), None)
    if public_line is None:
        raise TestSupportError(f"no public submodule in {root}")
    if public_line[0] != " ":
        raise TestSupportError(f"public submodule marker {public_line[0]!r} != ' ' in {root}")
    if _git(root, "ls-files", "-s", "public").split()[0] != "160000":
        raise TestSupportError(f"public is not a gitlink (mode 160000) in {root}")


def create_parent_repo(base_dir: Path, *, submodule_state: SubmoduleState) -> ParentRepo:
    """ローカルの bare remote を持つ、段階 2（#628）より前の形の親 repository の clone を `base_dir` に作る。

    親は `public` gitlink を tracked に持ち、clone の repo config には
    `user.name`/`user.email`/`protocol.file.allow=always`/`commit.gpgsign=false`
    を設定済みとする。`public` は初期化済みで、gitlink が指す commit（ルートに `pyproject.toml`・
    `uv.lock`（placeholder）を持つ）を checkout した状態（`submodule_state` の `PINNED`）で作る。
    clone は実 checkout と同じく `origin/main` の detached HEAD で、ローカルの `main` ブランチを
    持たない（`origin/HEAD` は `origin/main` を指す）。ブランチが必要な利用者は自分で作る。
    """
    if base_dir.exists() and any(base_dir.iterdir()):
        raise TestSupportError(f"base_dir is not empty: {base_dir}")
    base_dir.mkdir(parents=True, exist_ok=True)

    public_src = base_dir / "public-src"
    public_origin = base_dir / "public-origin.git"
    parent_src = base_dir / "parent-src"
    parent_origin = base_dir / "parent-origin.git"
    root = base_dir / "parent"

    _git(base_dir, "init", "-q", "-b", "main", str(public_src))
    (public_src / "README.md").write_text("# fixture public repository\n", encoding="utf-8")
    # 実 public と同じくルートにアプリの project の 2 ファイルを置く。内容は最小の placeholder で、uv は実行できない。
    (public_src / "pyproject.toml").write_text('[project]\nname = "maatlog"\nversion = "0.0.0"\n', encoding="utf-8")
    (public_src / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    _git(public_src, "add", "README.md", "pyproject.toml", "uv.lock")
    _git(public_src, "commit", "-qm", "public commit")
    _git(base_dir, "clone", "-q", "--bare", str(public_src), str(public_origin))

    _git(base_dir, "init", "-q", "-b", "main", str(parent_src))
    (parent_src / "README.md").write_text("# fixture parent repository\n", encoding="utf-8")
    _git(parent_src, "add", "README.md")
    _git(parent_src, "submodule", "add", "-q", str(public_origin), "public")
    _git(parent_src, "commit", "-qm", "parent with public submodule")

    _git(base_dir, "clone", "-q", "--bare", str(parent_src), str(parent_origin))
    _git(base_dir, "clone", "-q", str(parent_origin), str(root))
    for key, value in (
        ("user.name", "Test"),
        ("user.email", "test@example.invalid"),
        ("protocol.file.allow", "always"),
        ("commit.gpgsign", "false"),
    ):
        _git(root, "config", key, value)
    # 実 checkout と同じく origin/main の detached HEAD にし、ローカルの main（と branch.main.* の設定）を消す。
    # global の submodule.recurse=true でも submodule に触れないよう --no-recurse-submodules を付ける。
    _git(root, "checkout", "-q", "--no-recurse-submodules", "--detach", "origin/main")
    _git(root, "branch", "-q", "-D", "main")
    _git(root, "submodule", "update", "--init", "-q")

    _assert_public_pinned(root)
    return ParentRepo(root=root, origin=parent_origin)


WORKSPACE_REPO = "usaturn/maatlog-poc"


@dataclass(frozen=True, slots=True)
class ProjectClone:
    """`create_workspace` が `projects/<name>` に作る clone とその remote。"""

    repo: str
    path: Path
    origin: Path


@dataclass(frozen=True, slots=True)
class Workspace:
    """`create_workspace` が作るワークスペースの checkout と、登録した clone。"""

    root: Path
    origin: Path
    registry: Path
    projects: dict[str, ProjectClone]


def _commit_files(repo: Path, files: dict[str, str], message: str) -> None:
    for name, text in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    _git(repo, "add", *files)
    _git(repo, "commit", "-qm", message)


def _detached_clone(origin: Path, dest: Path) -> None:
    """実 checkout と同じく origin/main の detached HEAD にし、ローカルの main を消す。"""
    _git(dest.parent, "clone", "-q", str(origin), str(dest))
    for key, value in (
        ("user.name", "Test"),
        ("user.email", "test@example.invalid"),
        ("protocol.file.allow", "always"),
        ("commit.gpgsign", "false"),
    ):
        _git(dest, "config", key, value)
    _git(dest, "checkout", "-q", "--detach", "origin/main")
    _git(dest, "branch", "-q", "-D", "main")


def create_workspace(base_dir: Path, *, projects: Sequence[str] = ("maatlog",)) -> Workspace:
    """ローカルの bare remote を持つワークスペースの clone と、`projects/<name>` の clone を `base_dir` に作る。

    ワークスペースは `.gitignore`（`/projects/`・`/.claude/worktrees/`）と `projects.toml`（各プロジェクトは
    既定の path、repo は `usaturn/<name>`）を tracked に持つ。
    各 checkout は `origin/main` の detached HEAD でローカルの branch を持たず、origin は GitHub の URL
    （fetch は insteadOf でローカルの bare remote）。プロジェクトの commit はルートに
    `pyproject.toml`・`uv.lock`（placeholder。uv は実行できない）を持つ。
    """
    if base_dir.exists() and any(base_dir.iterdir()):
        raise TestSupportError(f"base_dir is not empty: {base_dir}")
    base_dir.mkdir(parents=True, exist_ok=True)

    src = base_dir / "workspace-src"
    _git(base_dir, "init", "-q", "-b", "main", str(src))
    # 実ワークスペースの .gitignore と同じく、登録した clone と worktree の置き場所を ignore する
    files = {"README.md": "# fixture workspace\n", ".gitignore": "/projects/\n/.claude/worktrees/\n"}
    write_registry(
        src / "projects.toml",
        workspace_repo=WORKSPACE_REPO,
        projects={name: {"repo": f"usaturn/{name}", "verify": "./scripts/ci/verify.sh"} for name in projects},
    )
    files["projects.toml"] = (src / "projects.toml").read_text(encoding="utf-8")
    _commit_files(src, files, "fixture workspace")
    origin = base_dir / "workspace-origin.git"
    _git(base_dir, "clone", "-q", "--bare", str(src), str(origin))
    root = base_dir / "workspace"
    _detached_clone(origin, root)
    point_origin(root, github_repo=WORKSPACE_REPO)
    root = root.resolve()

    clones: dict[str, ProjectClone] = {}
    for name in projects:
        project_src = base_dir / f"{name}-src"
        _git(base_dir, "init", "-q", "-b", "main", str(project_src))
        _commit_files(
            project_src,
            {
                "README.md": f"# fixture {name}\n",
                "pyproject.toml": f'[project]\nname = "{name}"\nversion = "0.0.0"\n',
                "uv.lock": "version = 1\n",
            },
            f"fixture {name}",
        )
        project_origin = base_dir / f"{name}-origin.git"
        _git(base_dir, "clone", "-q", "--bare", str(project_src), str(project_origin))
        path = root / "projects" / name
        path.parent.mkdir(exist_ok=True)
        _detached_clone(project_origin, path)
        point_origin(path, github_repo=f"usaturn/{name}")
        clones[name] = ProjectClone(f"usaturn/{name}", path, project_origin)
    return Workspace(root, origin, root / "projects.toml", clones)


def create_owned_worktree(repo_root: Path, dest_parent: Path, *, name: str = "worktree") -> Path:
    """`git worktree add --detach` で `<dest_parent>/<name>` を作り、`.venv` が無いことを確認して返す。"""
    dest_parent.mkdir(parents=True, exist_ok=True)
    worktree = dest_parent / name
    _git(repo_root, "worktree", "add", "--detach", str(worktree), "HEAD")
    if (worktree / ".venv").exists():
        raise TestSupportError(f"owned worktree unexpectedly has .venv: {worktree}")
    return worktree
