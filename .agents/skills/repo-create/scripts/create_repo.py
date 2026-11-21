"""入力を確認し、雛形から新規リポジトリの初回 commit を作る。"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import WorkspaceError, load_registry  # noqa: E402
from tools.workspace.git import main_worktree  # noqa: E402

OWNER = "usaturn"
EXCLUDED_NAMES = frozenset({"create-reso-world", "resoloop"})
PROFILES_ROOT = Path(__file__).resolve().parents[1] / "profiles"
REPO_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
PROFILE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
PLACEHOLDER = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)


class GhRunner(Protocol):
    """`gh` の引数と、必要なら標準入力に渡す JSON を受け取る。"""

    def __call__(self, args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]: ...


class Inputs(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    owner: Literal["usaturn"]
    name: str
    visibility: Literal["public", "private"]
    kind: str
    verify: str


class CreateRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempted_at: str
    nonce: str
    repo_id: int | None = None
    html_url: str | None = None
    created_at: str | None = None


class State(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    inputs: Inputs
    commit: str | None = None
    scanned: str | None = None
    create: CreateRecord | None = None
    actions_disabled: bool = False
    pushed: str | None = None
    completed_at: str | None = None


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str
    verify: str
    base: str = "generic"
    post_generate: list[list[str]] = Field(default_factory=list[list[str]])


class Rejected(Exception):
    """作業を始める前に入力を拒否した。"""


class StageFailed(Exception):
    """指定した段階で作業を止めた。"""

    def __init__(self, stage: str, reason: str) -> None:
        super().__init__(reason)
        self.stage = stage
        self.reason = reason


def load_state(work_dir: Path) -> State | None:
    path = work_dir / "state.json"
    if not path.exists(follow_symlinks=False):
        return None
    if path.is_symlink() or not path.is_file():
        raise Rejected(f"進行の記録が通常のファイルではありません: {path}")
    try:
        return State.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise Rejected(f"進行の記録を読み込めません: {path}") from exc


def save_state(work_dir: Path, state: State) -> None:
    tmp = tempfile.NamedTemporaryFile(dir=work_dir, prefix=".state-", mode="w", encoding="utf-8", delete=False)
    path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(state.model_dump_json(indent=2) + "\n")
        path.replace(work_dir / "state.json")
    finally:
        path.unlink(missing_ok=True)


def _run_gh(args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("GH_HOST", None)
    env["GH_PROMPT_DISABLED"] = "1"
    return subprocess.run(
        ["gh", "api", "--hostname", "github.com", *args[1:]],
        input=input_text,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
        env=env,
    )


class _Args(argparse.Namespace):
    name: str
    visibility: Literal["public", "private"]
    work_dir: Path
    kind: str
    verify: str | None
    owner: str | None


def _parse_args(argv: Sequence[str]) -> _Args:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--name", required=True)
    parser.add_argument("--visibility", choices=("public", "private"), required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--kind", default="generic")
    parser.add_argument("--verify")
    parser.add_argument("--owner")
    return parser.parse_args(argv, namespace=_Args())


def _repo_name(args: _Args) -> str:
    owner, sep, name = args.name.rpartition("/")
    for value in (owner if sep else None, args.owner):
        if value is not None and value.casefold() != OWNER:
            raise Rejected(f"owner は {OWNER} のみ指定できます")
    if not REPO_NAME.fullmatch(name) or name.casefold().endswith(".git"):
        raise Rejected("リポジトリ名が不正です")
    return name


def _profile(root: Path, kind: str) -> tuple[Path, Profile]:
    if not PROFILE_NAME.fullmatch(kind):
        raise Rejected("profile 名が不正です")
    directory = root / kind
    if directory.is_symlink() or not directory.is_dir() or directory.resolve().parent != root:
        raise Rejected(f"profile の実ディレクトリがありません: {kind}")
    manifest = directory / "profile.toml"
    if manifest.is_symlink() or not manifest.is_file():
        raise Rejected(f"profile.toml が通常のファイルではありません: {manifest}")
    try:
        with manifest.open("rb") as source:
            return directory, Profile.model_validate(tomllib.load(source))
    except (OSError, ValueError) as exc:
        raise Rejected(f"profile.toml を読み込めません: {manifest}") from exc


def _check_name_collision(inputs: Inputs, workspace_root: Path | None) -> None:
    root = workspace_root if workspace_root is not None else main_worktree(ROOT)
    registry = load_registry(root / "projects.toml")
    names = {entry.repo.split("/", 1)[1].casefold() for entry in registry.entries}
    if inputs.name.casefold() in names | EXCLUDED_NAMES:
        raise Rejected("登録済み、または対象外のリポジトリ名です")
    clone = root / "projects" / inputs.name
    if clone.exists(follow_symlinks=False):
        raise Rejected(f"clone の予定先が既に存在します: {clone}")


def _check_remote(inputs: Inputs, gh: GhRunner) -> None:
    result = gh(["api", f"repos/{OWNER}/{inputs.name}"])
    if result.returncode == 0:
        raise Rejected("GitHub に同名のリポジトリが既にあります")
    if not re.search(r"\bHTTP 404\b", result.stderr):
        raise StageFailed("check", "GitHub に同名のリポジトリがないことを確認できません")


def _render(data: bytes, values: dict[str, str]) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data

    def replace(match: re.Match[str]) -> str:
        name = match[1]
        if name not in values:
            raise StageFailed("generate", f"雛形に未定義の変数があります: {name}")
        return values[name]

    return PLACEHOLDER.sub(replace, text).encode("utf-8")


def _overlay(source: Path, dest: Path, values: dict[str, str]) -> None:
    names: set[str] = set()
    for entry in source.iterdir():
        name = "." + entry.name[4:] if entry.name.startswith("dot-") else entry.name
        if name in {".", "..", ".git"} or name in names:
            raise StageFailed("generate", f"雛形に使えないパスです: {entry}")
        names.add(name)
        target = dest / name
        mode = entry.lstat().st_mode
        if stat.S_ISDIR(mode):
            if target.is_symlink() or (target.exists() and not target.is_dir()):
                raise StageFailed("generate", f"雛形の展開先がディレクトリではありません: {target}")
            target.mkdir(exist_ok=True)
            _overlay(entry, target, values)
        elif stat.S_ISLNK(mode) or stat.S_ISREG(mode):
            target.unlink(missing_ok=True)
            if stat.S_ISLNK(mode):
                target.symlink_to(entry.readlink())
            else:
                target.write_bytes(_render(entry.read_bytes(), values))
                target.chmod(mode & 0o777)
        else:
            raise StageFailed("generate", f"雛形に展開できない項目があります: {entry}")


def _raise_walk_error(exc: OSError) -> None:
    raise exc


def _check_generated(build: Path, verify: str) -> list[str]:
    if build.is_symlink() or not build.is_dir():
        raise StageFailed("generate", "生成先が実ディレクトリではありません")
    if (build / "docs/superpowers").exists(follow_symlinks=False):
        raise StageFailed("generate", "生成物に docs/superpowers を含められません")
    for parent, dirs, files in build.walk(on_error=_raise_walk_error):
        for name in dirs + files:
            path = parent / name
            if name in {".gitleaksignore", ".git"}:
                raise StageFailed("generate", f"生成物に {name} を含められません")
            if path.is_symlink() and (path.readlink().is_absolute() or not path.resolve().is_relative_to(build)):
                raise StageFailed("generate", f"生成先の外を指す symlink があります: {path}")
    required = ["README.md", "AGENTS.md", ".gitignore"]
    for name in required:
        if not (build / name).is_file():
            raise StageFailed("generate", f"生成物に必須ファイルがありません: {name}")
    if verify.startswith("./"):
        try:
            script = shlex.split(verify)[0]
        except ValueError as exc:
            raise StageFailed("generate", "検証入口を引数に分けられません") from exc
        path = build / script
        if not path.resolve().is_relative_to(build) or not path.is_file() or not os.access(path, os.X_OK):
            raise StageFailed("generate", f"生成物に実行可能な検証入口がありません: {script}")
        required.append(path.relative_to(build).as_posix())
    return required


def _run_local(argv: Sequence[str], cwd: Path, env: dict[str, str], stage: str) -> str:
    try:
        result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=120)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise StageFailed(stage, f"{argv[0]} を実行できませんでした: {cwd}") from exc
    if result.returncode:
        raise StageFailed(stage, f"{argv[0]} が失敗しました（終了コード {result.returncode}）: {cwd}")
    return result.stdout


def _local_env(work_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    # 呼び出し元の Git の index や作業ツリーを変更しない。作者の設定は引き継ぐ。
    for name in _run_local(["git", "rev-parse", "--local-env-vars"], work_dir, env, "commit").splitlines():
        env.pop(name, None)
    return env


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    return _run_local(["git", "--no-replace-objects", "-c", "core.hooksPath=/dev/null", *args], repo, env, "commit")


def _root_head(repo: Path, env: dict[str, str]) -> str:
    if repo.is_symlink() or not (repo / ".git").is_dir() or (repo / ".git").is_symlink():
        raise StageFailed("commit", f"生成した Git リポジトリがありません: {repo}")
    head = _git(repo, env, "rev-parse", "--verify", "HEAD^{commit}").strip()
    headers = _git(repo, env, "cat-file", "commit", head).partition("\n\n")[0]
    if any(line.startswith("parent ") for line in headers.splitlines()):
        raise StageFailed("commit", "HEAD が root commit ではありません")
    return head


def _generate(
    work_dir: Path, inputs: Inputs, layers: Sequence[tuple[Path, Profile]], env: dict[str, str]
) -> tuple[Path, list[str]]:
    try:
        build = Path(tempfile.mkdtemp(prefix="build-", dir=work_dir))
        values = {"name": inputs.name, "repo": f"{OWNER}/{inputs.name}", "kind": inputs.kind, "verify": inputs.verify}
        for directory, _ in layers:
            template = directory / "template"
            if template.is_symlink() or not template.is_dir():
                raise StageFailed("generate", f"template の実ディレクトリがありません: {template}")
            _overlay(template, build, values)
        for _, profile in layers:
            for argv in profile.post_generate:
                if not argv or not argv[0]:
                    raise StageFailed("generate", "post_generate のコマンドが空です")
                _run_local(argv, build, env, "generate")
        return build, _check_generated(build, inputs.verify)
    except (OSError, RuntimeError, ValueError) as exc:
        raise StageFailed("generate", f"雛形の生成または検査に失敗しました: {work_dir}") from exc


def _prepare_commit(work_dir: Path, state: State, layers: Sequence[tuple[Path, Profile]]) -> None:
    repo = work_dir / "repo"
    env = _local_env(work_dir)
    try:
        if state.commit is not None or repo.exists(follow_symlinks=False):
            head = _root_head(repo, env)
            if state.commit is not None:
                if state.commit != head:
                    raise StageFailed("commit", "HEAD が記録した初回 commit と一致しません")
                return
            if _git(repo, env, "status", "--porcelain", "--untracked-files=all"):
                raise StageFailed("commit", "記録前のリポジトリに commit されていない変更があります")
        else:
            build, required = _generate(work_dir, state.inputs, layers, env)
            _git(build, env, "init", "-b", "main", "--template=")
            _git(build, env, "add", "-A")
            _git(build, env, "--literal-pathspecs", "ls-files", "--error-unmatch", "--", *required)
            _git(build, env, "commit", "-m", "Initial commit")
            head = _root_head(build, env)
            if repo.exists(follow_symlinks=False):
                raise StageFailed("commit", f"確定先が既に存在します: {repo}")
            build.rename(repo)
        state.commit = head
        save_state(work_dir, state)
    except OSError as exc:
        raise StageFailed("commit", f"初回 commit を確定できません: {repo}") from exc


def _retry_command(inputs: Inputs, work_dir: Path) -> str:
    return shlex.join(
        [
            "uv",
            "run",
            "--project",
            str(ROOT / "tools/devenv"),
            "--locked",
            "python",
            str(Path(__file__).resolve()),
            "--name",
            inputs.name,
            "--visibility",
            inputs.visibility,
            "--work-dir",
            str(work_dir),
            "--kind",
            inputs.kind,
            f"--verify={inputs.verify}",
        ]
    )


def execute(
    argv: Sequence[str],
    *,
    gh: GhRunner | None = None,
    push_url: str | None = None,
    profiles_root: Path = PROFILES_ROOT,
    workspace_root: Path | None = None,
) -> tuple[int, dict[str, object]]:
    args = _parse_args(argv)
    work_dir = args.work_dir.absolute()
    state: State | None = None
    inputs: Inputs | None = None
    try:
        name = _repo_name(args)
        profiles_root = profiles_root.resolve()
        directory, profile = _profile(profiles_root, args.kind)
        layers: list[tuple[Path, Profile]] = []
        if profile.base:
            base_dir, base = _profile(profiles_root, profile.base)
            if base.base:
                raise Rejected("profile の継承は 1 段までです")
            layers.append((base_dir, base))
        layers.append((directory, profile))
        verify = profile.verify if args.verify is None else args.verify
        if not verify.strip() or any(char in verify for char in "\r\n\0"):
            raise Rejected("検証入口は空でない 1 行の文字列で指定してください")
        inputs = Inputs(owner=OWNER, name=name, visibility=args.visibility, kind=args.kind, verify=verify)
        if work_dir.is_symlink() or not work_dir.is_dir() or (work_dir / ".git").exists(follow_symlinks=False):
            raise Rejected("作業領域は .git を持たない実ディレクトリを指定してください")
        work_dir = work_dir.resolve()
        state = load_state(work_dir)
        if state is None and (work_dir / "repo").exists(follow_symlinks=False):
            raise Rejected("進行の記録がない作業領域に repo が既にあります")
        if state is not None and state.inputs != inputs:
            raise Rejected("入力が進行の記録と一致しません")
        try:
            _check_name_collision(inputs, workspace_root)
            if state is None or state.create is None:
                _check_remote(inputs, _run_gh if gh is None else gh)
            if state is None:
                state = State(inputs=inputs)
                save_state(work_dir, state)
        except (WorkspaceError, OSError, subprocess.TimeoutExpired) as exc:
            raise StageFailed("check", f"入力の確認または記録の準備に失敗しました: {exc}") from exc
        _prepare_commit(work_dir, state, layers)
        raise StageFailed("scan", "not implemented")
    except Rejected as exc:
        return 2, {"status": "rejected", "reason": str(exc)}
    except StageFailed as exc:
        assert inputs is not None
        result: dict[str, object] = {
            "status": "failed",
            "stage": exc.stage,
            "reason": exc.reason,
            "state": str(work_dir / "state.json"),
            "work_dir": str(work_dir),
            "next": _retry_command(inputs, work_dir),
        }
        if state is not None and state.create is not None and state.create.html_url is not None:
            result["html_url"] = state.create.html_url
        return 1, result


def main(argv: Sequence[str] | None = None) -> int:
    code, result = execute(sys.argv[1:] if argv is None else argv)
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
