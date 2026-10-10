"""登録したプロジェクトの clone を用意し、clone の root で setup を実行する（python -m tools.workspace prepare）。

既にある checkout の中身は変えない（fetch・checkout・reset をしない）。origin の不一致・未コミットの変更・
clone ではない物は skipped、読み取りや操作の失敗は failed にする。1 件が failed でも残りのプロジェクトは続ける。
"""

import os
import shlex
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from tools.workspace.errors import WorkspaceError
from tools.workspace.git import redact_url, repo_from_url
from tools.workspace.registry import Entry, Registry

State = Literal["cloned", "present", "skipped", "failed"]
Log = Callable[[str], None]
# clone と setup の出力は標準エラーに流し、標準出力は CLI の要約だけにする
_STDERR = 2


@dataclass(frozen=True, slots=True)
class Outcome:
    name: str
    path: Path
    state: State
    detail: str

    def to_json(self) -> dict[str, str]:
        return {"name": self.name, "path": str(self.path), "state": self.state, "detail": self.detail}


def _stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, errors="replace")


def _inspect(entry: Entry) -> Outcome | None:
    """既にある path を調べる。clone が要る（無い・空のディレクトリ）なら None を返す。"""
    path = entry.path

    def outcome(state: State, detail: str) -> Outcome:
        return Outcome(entry.name, path, state, detail)

    if path.is_symlink():
        return outcome("skipped", "symlink なので触らない")
    if not path.exists():
        return None
    if not path.is_dir():
        return outcome("skipped", "ディレクトリではないので触らない")
    try:
        if not (path / ".git").exists():
            if next(path.iterdir(), None) is None:
                return None
            return outcome("skipped", "clone ではないファイルがあるので触らない")
    except OSError as exc:
        return outcome("failed", f"中身を読めない: {exc}")
    top = _git(path, "rev-parse", "--show-toplevel")
    if top.returncode or Path(top.stdout.strip()).resolve() != path.resolve():
        return outcome("failed", f"git の checkout として読めない: {top.stderr.strip()}")
    url = _git(path, "config", "--get", "remote.origin.url").stdout.strip()
    repo = repo_from_url(url) if url else None
    if repo is None or repo.casefold() != entry.repo.casefold():
        shown = redact_url(url) if url else "未設定"
        return outcome("skipped", f"origin が {shown} で、一覧の {entry.repo} と違うので触らない")
    status = _git(path, "status", "--porcelain", "--untracked-files=all")
    if status.returncode:
        return outcome("failed", f"git status に失敗した: {status.stderr.strip()}")
    if status.stdout.strip():
        return outcome("skipped", "未コミットの変更があるので触らない（setup も実行しない）")
    return outcome("present", "既にある clone を使う")


def _clone(entry: Entry, log: Log) -> str | None:
    """clone して origin/HEAD の detached HEAD にする。失敗なら理由を返す。"""
    url = f"https://github.com/{entry.repo}.git"
    log(f"workspace: prepare {entry.name}: {url} を {entry.path} に clone する")
    try:
        entry.path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return f"clone 先の親ディレクトリを作れない: {exc}"
    # 認証の入力を待って止まらないようにする（Dev Container の作成は非対話）
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    result = subprocess.run(
        ["git", "clone", "--quiet", url, str(entry.path)], stdin=subprocess.DEVNULL, stdout=_STDERR, env=env
    )
    if result.returncode:
        return f"git clone が終了コード {result.returncode} で失敗した"
    # AGENTS.md: local の main を作らず origin/main を正とする（ワークスペースの main worktree と同じ形）
    branch = _git(entry.path, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
    detached = _git(entry.path, "checkout", "--quiet", "--detach")
    if detached.returncode:
        return f"clone の後に detached HEAD にできない: {detached.stderr.strip()}"
    if branch:
        deleted = _git(entry.path, "branch", "--quiet", "-D", branch)
        if deleted.returncode:
            return f"clone が作った branch {branch} を消せない: {deleted.stderr.strip()}"
    return None


def _setup_env() -> dict[str, str]:
    """setup はワークスペースの venv の外として動かす（uv run --project tools/devenv から起動した場合）。"""
    env = dict(os.environ)
    venv = env.pop("VIRTUAL_ENV", None)
    if venv:
        venv_bin = os.path.normpath(os.path.join(venv, "bin"))
        parts = env.get("PATH", "").split(os.pathsep)
        env["PATH"] = os.pathsep.join(part for part in parts if os.path.normpath(part) != venv_bin)
    return env


def _run_setup(entry: Entry, log: Log) -> str | None:
    """setup を順に実行する。失敗なら理由を返し、そのプロジェクトの残りは実行しない。"""
    env = _setup_env()
    for index, argv in enumerate(entry.setup, start=1):
        log(f"workspace: prepare {entry.name}: setup {index}/{len(entry.setup)}: {shlex.join(argv)}")
        try:
            result = subprocess.run(list(argv), cwd=entry.path, env=env, stdin=subprocess.DEVNULL, stdout=_STDERR)
        except OSError as exc:
            return f"setup の {index} 番目（{argv[0]}）を起動できない: {exc}"
        if result.returncode:
            return f"setup の {index} 番目（{argv[0]}）が終了コード {result.returncode} で失敗した"
    return None


def _prepare_one(entry: Entry, log: Log) -> Outcome:
    inspected = _inspect(entry)
    if inspected is not None and inspected.state != "present":
        return inspected
    state: State = "present"
    if inspected is None:
        failure = _clone(entry, log)
        if failure is not None:
            return Outcome(entry.name, entry.path, "failed", failure)
        state = "cloned"
    failure = _run_setup(entry, log)
    if failure is not None:
        return Outcome(entry.name, entry.path, "failed", failure)
    done = "clone した" if state == "cloned" else "既にある clone を使った"
    return Outcome(entry.name, entry.path, state, f"{done}。setup {len(entry.setup)} 件が終わった")


def prepare_projects(registry: Registry, names: Sequence[str] | None = None, *, log: Log = _stderr) -> list[Outcome]:
    """一覧のプロジェクト（names を指定したらその順）の clone を用意し、setup を実行する。"""
    projects = [entry for entry in registry.entries if entry.kind == "project"]
    if names:
        by_name = {entry.name: entry for entry in projects}
        unknown = [name for name in names if name not in by_name]
        if unknown:
            raise WorkspaceError(f"projects.toml のプロジェクトに無い: {', '.join(unknown)}")
        projects = [by_name[name] for name in dict.fromkeys(names)]
    outcomes: list[Outcome] = []
    for entry in projects:
        outcome = _prepare_one(entry, log)
        log(f"workspace: prepare {entry.name}: {outcome.state}: {outcome.detail}")
        outcomes.append(outcome)
    return outcomes
