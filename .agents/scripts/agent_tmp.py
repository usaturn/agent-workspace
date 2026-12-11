"""コミットしないファイルの置き場所（親の main worktree）を解決する helper。

Issue #333。AGENTS.md の「コミットしないファイルの置き場所」の規則を実装する。

- ``root``: 親リポジトリの main worktree の絶対パスを出力する
- ``mkdir <topic>``: ``<main worktree>/tmp/agents/<topic>.XXXXXX`` を作り、その絶対パスを出力する
- ``rm <path>...``: ``tmp/agents/`` のセッションディレクトリだけを作成時の形と照合して削除する（Issue #912）。
  対象の中（どの深さでも）に git worktree の登録があるときは拒否する（Issue #1078）

main worktree は呼び出し元の cwd ではなく、このスクリプト自身の置き場所から解決する。
``public/`` submodule の worktree やリリース worktree から呼ばれても、親の main worktree を返す。
"""

from __future__ import annotations

import argparse
import functools
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol, cast

AGENTS_DIR = Path("tmp/agents")
TOPIC_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
# tempfile.mkdtemp が生成する接尾辞（8 文字の [a-z0-9_]）を含む、作成時のセッション名。
SESSION_NAME_PATTERN = re.compile(rf"{TOPIC_PATTERN.pattern}\.[a-z0-9_]{{8}}")


class AgentTmpError(Exception):
    """置き場所を安全に決められないときに送出する。"""


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(cwd), *args], check=False, capture_output=True, text=True)


def resolve_main_root(anchor: Path) -> Path:
    """``anchor`` を含む checkout の main worktree を返す。"""
    common = _git(anchor, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common.returncode != 0:
        raise AgentTmpError(f"not inside a git checkout: {anchor}")
    common_dir = Path(common.stdout.strip()).resolve()
    if common_dir.name != ".git":
        raise AgentTmpError(f"git common dir is not the .git directory of a main worktree: {common_dir}")
    root = common_dir.parent
    toplevel = _git(root, "rev-parse", "--show-toplevel")
    if toplevel.returncode != 0 or Path(toplevel.stdout.strip()).resolve() != root:
        raise AgentTmpError(f"main worktree could not be confirmed: {root}")
    return root


def make_session_dir(main_root: Path, topic: str) -> Path:
    """``<main_root>/tmp/agents/<topic>.XXXXXX`` を作り、その絶対パスを返す。"""
    if TOPIC_PATTERN.fullmatch(topic) is None:
        raise AgentTmpError(f"invalid topic {topic!r}: use {TOPIC_PATTERN.pattern}")
    agents_dir = main_root / AGENTS_DIR
    resolved = agents_dir.resolve()
    main_resolved = main_root.resolve()
    if not resolved.is_relative_to(main_resolved):
        raise AgentTmpError(f"{AGENTS_DIR.as_posix()} resolves outside the main worktree: {resolved}")
    # symlink の先で判定する。`tmp/agents` の文字列だけでは、追跡対象のディレクトリを指す symlink を見逃す。
    target = resolved.relative_to(main_resolved).as_posix()
    ignored = _git(main_root, "check-ignore", "-q", target)
    if ignored.returncode != 0:
        raise AgentTmpError(f"{target} is not ignored by git in {main_root}")
    agents_dir.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{topic}.", dir=agents_dir)).resolve()


def _registered_repos(main_root: Path) -> list[Path]:
    """worktree 登録を調べるリポジトリ: ``main_root`` と、projects.toml の clone（``.git`` があるもの）。"""
    repos = [main_root]
    projects_file = main_root / "projects.toml"
    if not projects_file.exists():
        return repos
    try:
        data = tomllib.loads(projects_file.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise AgentTmpError(f"cannot read {projects_file} to check worktree registrations: {exc}") from exc
    try:
        for name, project in data.get("projects", {}).items():
            clone = Path(project.get("path") or f"projects/{name}")
            if not clone.is_absolute():
                clone = main_root / clone
            if (clone / ".git").exists():
                repos.append(clone)
    except (AttributeError, TypeError) as exc:
        raise AgentTmpError(f"unexpected projects table in {projects_file}: {exc}") from exc
    return repos


class _WorktreeGit(Protocol):
    def retry_git[R: subprocess.CompletedProcess[Any]](
        self,
        run: Callable[[float | None], R],
        may_retry: Callable[[R, float], bool],
        *,
        until: float | None = None,
    ) -> R: ...

    def retry_any(self, result: subprocess.CompletedProcess[Any], deadline: float) -> bool: ...


@functools.cache
def _worktree_git() -> _WorktreeGit:
    path = Path(__file__).resolve().parents[2] / "tools" / "agent_runner" / "worktree_git.py"
    spec = importlib.util.spec_from_file_location("worktree_git", path)
    if spec is None or spec.loader is None:
        raise AgentTmpError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast(_WorktreeGit, module)


def _worktree_list(repo: Path) -> bytes:
    worktree_git = _worktree_git()

    def run(timeout: float | None) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-C", str(repo), "worktree", "list", "--porcelain", "-z"],
            check=False,
            capture_output=True,
            timeout=timeout,
        )

    try:
        result = worktree_git.retry_git(run, worktree_git.retry_any)
    except OSError as exc:
        raise AgentTmpError(f"cannot run git worktree list in {repo}: {exc}") from exc
    if result.returncode != 0:
        raise AgentTmpError(f"git worktree list failed in {repo}: {os.fsdecode(result.stderr).strip()}")
    return result.stdout


def registered_worktrees_inside(main_root: Path, targets: Sequence[Path]) -> list[tuple[Path, Path, bool]]:
    """``targets`` の中（どの深さでも）にある git worktree 登録の (リポジトリ, 登録パス, prunable) を返す。

    ``main_root`` と clone のある登録プロジェクトの ``git worktree list`` を調べる。
    列挙や TOML の読み取りに失敗して確かめられないときは ``AgentTmpError`` を送出する。
    """
    resolved_targets = [target.resolve() for target in targets]
    found: list[tuple[Path, Path, bool]] = []
    for repo in _registered_repos(main_root):
        for record in _worktree_list(repo).split(b"\x00\x00"):
            fields = record.split(b"\x00")
            for field in fields:
                if field.startswith(b"worktree "):
                    path = Path(os.fsdecode(field[len(b"worktree ") :])).resolve()
                    if any(path.is_relative_to(target) for target in resolved_targets):
                        prunable = any(f == b"prunable" or f.startswith(b"prunable ") for f in fields)
                        found.append((repo, path, prunable))
                    break
    return found


def remove_session_dirs(main_root: Path, paths: Sequence[str]) -> list[Path]:
    """``tmp/agents/`` のセッションディレクトリだけを作成時の形と照合して削除する。

    削除の前にすべての引数を検証し、1 つでも拒否したら何も削除しない。
    ``/``・HOME 自身・HOME の祖先・作成時の形でないパス・symlink を拒否する（Issue #912）。
    対象の中に git worktree の登録があるときも拒否する（Issue #1078）。
    削除した物理パスを stdout に 1 行ずつ出力し、その list を返す。
    """
    agents_dir = (main_root / AGENTS_DIR).resolve()
    home_env = os.environ.get("HOME")
    home = Path(home_env).resolve() if home_env else None
    targets: list[Path] = []
    for raw in paths:
        if not raw.strip():
            raise AgentTmpError(f"empty removal target: {raw!r}")
        entry = Path(raw)
        if not entry.exists():
            raise AgentTmpError(f"removal target does not exist: {entry}")
        if entry.is_symlink():
            raise AgentTmpError(f"refusing symlink removal target: {entry}")
        resolved = entry.resolve()
        if resolved == Path("/"):
            raise AgentTmpError(f"refusing to remove /: {entry}")
        if home is not None and home.is_relative_to(resolved):
            relation = "HOME itself" if resolved == home else "an ancestor of HOME"
            raise AgentTmpError(f"refusing to remove {relation}: {entry} resolves to {resolved} (HOME={home})")
        if resolved.parent != agents_dir or SESSION_NAME_PATTERN.fullmatch(resolved.name) is None:
            raise AgentTmpError(
                f"not a session directory created by agent_tmp.py mkdir: {entry} resolves to {resolved}"
            )
        if not resolved.is_dir():
            raise AgentTmpError(f"removal target is not a directory: {entry} resolves to {resolved}")
        targets.append(resolved)
    found = registered_worktrees_inside(main_root, targets)
    if found:
        hints: list[str] = []
        for repo, path, prunable in found:
            if prunable:
                hints.append(
                    f"{path} (prunable: check whether the worktree moved; "
                    f"if moved run: git -C {repo} worktree repair <new-location>; "
                    f"if gone remove only this registration with: git -C {repo} worktree remove {path}; "
                    "do not run git worktree prune, which removes unrelated registrations)"
                )
            else:
                hints.append(f"{path} (remove with: git -C {repo} worktree remove {path})")
        raise AgentTmpError(f"registered git worktrees inside removal targets: {'; '.join(hints)}")
    for target in targets:
        shutil.rmtree(target)
        print(target)
    return targets


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agent_tmp.py",
        description=(
            "Resolve the parent main worktree; create and safely remove agent scratch directories under tmp/agents/."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("root", help="print the parent repository's main worktree")
    mkdir_parser = commands.add_parser("mkdir", help="create tmp/agents/<topic>.XXXXXX and print its path")
    mkdir_parser.add_argument("topic")
    rm_parser = commands.add_parser(
        "rm", help="remove tmp/agents session directories checked against the created shape"
    )
    rm_parser.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    try:
        root = resolve_main_root(Path(__file__).resolve().parent)
        if args.command == "rm":
            remove_session_dirs(root, args.paths)
            return 0
        path = root if args.command == "root" else make_session_dir(root, args.topic)
    except (AgentTmpError, OSError) as error:
        print(f"agent_tmp: {error}", file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def _ty_probe(x: int) -> int:
    return x


_ty_probe("a")
