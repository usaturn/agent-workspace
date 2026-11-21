"""初回 commit を検査し、Actions を無効にした新規リポジトリに push する。"""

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
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, cast
from uuid import uuid4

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


class ScanRejected(StageFailed):
    """初回 commit の内容が秘密検査に適合しなかった。"""

    def __init__(self, reason: str) -> None:
        super().__init__("scan", reason)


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


def _gh_env(base: Mapping[str, str]) -> dict[str, str]:
    env = dict(base)
    env.pop("GH_HOST", None)
    env["GH_PROMPT_DISABLED"] = "1"
    return env


def _run_gh(args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["gh", "api", "--hostname", "github.com", *args[1:]],
        input=input_text,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
        env=_gh_env(os.environ),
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


def _github(
    gh: GhRunner,
    stage: str,
    endpoint: str,
    *,
    method: str = "GET",
    body: dict[str, object] | None = None,
    allow_not_found: bool = False,
) -> subprocess.CompletedProcess[str] | None:
    args = ["api", endpoint] if method == "GET" else ["api", "--method", method, endpoint, "--input", "-"]
    try:
        result = gh(args, input_text=None if body is None else json.dumps(body))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StageFailed(stage, f"GitHub API を実行できませんでした: {method} {endpoint}") from exc
    if result.returncode == 0:
        return result
    if allow_not_found and re.search(r"^gh: (?:HTTP 404\s*$|.*\(HTTP 404\)\s*$)", result.stderr, re.MULTILINE):
        return None
    raise StageFailed(stage, f"GitHub API が失敗しました: {method} {endpoint}")


def _json_object(value: object) -> dict[str, object] | None:
    # JSON オブジェクトのキーは文字列に限られる。
    return cast("dict[str, object]", value) if isinstance(value, dict) else None


def _response_object(result: subprocess.CompletedProcess[str] | None, stage: str) -> dict[str, object]:
    try:
        payload = None if result is None else _json_object(json.loads(result.stdout))
    except ValueError as exc:
        raise StageFailed(stage, "GitHub API の応答を読み取れません") from exc
    if payload is None:
        raise StageFailed(stage, "GitHub API の応答が JSON オブジェクトではありません")
    return payload


def _check_remote(inputs: Inputs, gh: GhRunner) -> None:
    if _github(gh, "check", f"repos/{OWNER}/{inputs.name}", allow_not_found=True) is not None:
        raise Rejected("GitHub に同名のリポジトリが既にあります")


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


def _run_local_result(
    argv: Sequence[str], cwd: Path, env: dict[str, str], stage: str, *, timeout: int = 120
) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=timeout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise StageFailed(stage, f"{argv[0]} を実行できませんでした: {cwd}") from exc


def _checked_stdout(result: subprocess.CompletedProcess[bytes], cwd: Path, stage: str) -> bytes:
    if result.returncode:
        raise StageFailed(stage, f"{result.args[0]} が失敗しました（終了コード {result.returncode}）: {cwd}")
    return result.stdout


def _run_local(argv: Sequence[str], cwd: Path, env: dict[str, str], stage: str) -> str:
    return _checked_stdout(_run_local_result(argv, cwd, env, stage), cwd, stage).decode("utf-8", errors="replace")


def _local_env(work_dir: Path, stage: str = "commit") -> dict[str, str]:
    env = os.environ.copy()
    # 呼び出し元の Git の index や作業ツリーを変更しない。作者の設定は引き継ぐ。
    for name in _run_local(["git", "rev-parse", "--local-env-vars"], work_dir, env, stage).splitlines():
        env.pop(name, None)
    return env


def _git_result(repo: Path, env: dict[str, str], *args: str, stage: str) -> subprocess.CompletedProcess[bytes]:
    return _run_local_result(
        ["git", "--no-replace-objects", "-c", "core.hooksPath=/dev/null", *args], repo, env, stage
    )


def _git_bytes(repo: Path, env: dict[str, str], *args: str, stage: str) -> bytes:
    return _checked_stdout(_git_result(repo, env, *args, stage=stage), repo, stage)


def _git(repo: Path, env: dict[str, str], *args: str, stage: str = "commit") -> str:
    return _git_bytes(repo, env, *args, stage=stage).decode("utf-8", errors="replace")


def _root_head(repo: Path, env: dict[str, str], *, stage: str = "commit") -> str:
    if repo.is_symlink() or not (repo / ".git").is_dir() or (repo / ".git").is_symlink():
        raise StageFailed(stage, f"生成した Git リポジトリがありません: {repo}")
    head = _git(repo, env, "rev-parse", "--verify", "HEAD^{commit}", stage=stage).strip()
    headers = _git(repo, env, "cat-file", "commit", head, stage=stage).partition("\n\n")[0]
    if any(line.startswith("parent ") for line in headers.splitlines()):
        raise StageFailed(stage, "HEAD が root commit ではありません")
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


def _finding_paths(stdout: bytes, paths: dict[str, str]) -> list[str]:
    try:
        findings: object = json.loads(stdout)
    except ValueError:
        return []
    if not isinstance(findings, list):
        return []
    originals: set[str] = set()
    for finding in cast("list[object]", findings):
        fields = _json_object(finding)
        file = fields.get("File") if fields is not None else None
        if isinstance(file, str) and (original := paths.get(Path(file).name)) is not None:
            originals.add(original)
    return sorted(originals)


def _export_blobs(repo: Path, commit: str, env: dict[str, str], dest: Path) -> dict[str, str]:
    *entries, end = _git_bytes(repo, env, "ls-tree", "-r", "-z", commit, stage="scan").split(b"\0")
    if end:
        raise StageFailed("scan", "初回 commit の tree を読み取れません")
    paths: dict[str, str] = {}
    for index, entry in enumerate(entries, 1):
        meta, sep, path = entry.partition(b"\t")
        original = path.decode("utf-8", errors="backslashreplace")
        mode, kind, sha = meta.split(b" ", 2)
        if not sep or mode not in {b"100644", b"100755", b"120000"} or kind != b"blob":
            raise ScanRejected(f"検査できない tree の項目があります: {original}")
        if b".gitleaksignore" in path.split(b"/"):
            raise ScanRejected(f"初回 commit に .gitleaksignore を含められません: {original}")
        data = _git_bytes(repo, env, "cat-file", "blob", sha.decode("ascii"), stage="scan")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ScanRejected(f"UTF-8 として読めないファイルがあります: {original}") from exc
        if b"\0" in data:
            raise ScanRejected(f"NUL を含むファイルがあります: {original}")
        filename = f"blob-{index:06d}"
        (dest / filename).write_bytes(data)
        paths[filename] = original
    if sum(1 for _ in dest.iterdir()) != len(entries):
        raise StageFailed("scan", "tree と検査対象のファイル数が一致しません")
    return paths


def scan_commit(repo: Path, commit: str) -> None:
    env = _local_env(repo, "scan")
    env.pop("GITLEAKS_CONFIG", None)
    env.pop("GITLEAKS_CONFIG_TOML", None)
    try:
        with tempfile.TemporaryDirectory(prefix="repo-create-scan-") as tmp:
            root = Path(tmp)
            blobs = root / "blobs"
            blobs.mkdir()
            paths = _export_blobs(repo, commit, env, blobs)
            config = root / "config.toml"
            config.write_text("[extend]\nuseDefault = true\n", encoding="utf-8")
            ignore = root / ".gitleaksignore"
            ignore.touch()
            result = _run_local_result(
                [
                    "gitleaks",
                    "dir",
                    blobs.name,
                    "--redact",
                    "--no-banner",
                    "--ignore-gitleaks-allow",
                    "--gitleaks-ignore-path",
                    str(ignore),
                    "--config",
                    str(config),
                    "--report-format",
                    "json",
                    "--report-path",
                    "-",
                ],
                root,
                env,
                "scan",
                timeout=300,
            )
            if result.returncode:
                # 検出レポートから元のパスだけを取り出し、検出内容やログは返さない。
                detections = _finding_paths(result.stdout, paths)
                if detections:
                    raise ScanRejected(f"秘密情報を検出しました: {', '.join(detections)}")
                raise StageFailed("scan", f"Gitleaks の検査が成功しませんでした（終了コード {result.returncode}）")
    except (OSError, ValueError) as exc:
        raise StageFailed("scan", "初回 commit の検査用ファイルを処理できませんでした") from exc


def _save_stage(work_dir: Path, state: State, stage: str) -> None:
    try:
        save_state(work_dir, state)
    except OSError as exc:
        raise StageFailed(stage, f"進行の記録を保存できませんでした: {work_dir / 'state.json'}") from exc


def _archive_rejected_commit(work_dir: Path, state: State, repo: Path) -> None:
    try:
        rejected = Path(tempfile.mkdtemp(prefix="rejected-", dir=work_dir))
        repo.rename(rejected)
    except OSError as exc:
        raise StageFailed("scan", f"拒否された初回 commit を退避できません: {repo}") from exc
    state.commit = state.scanned = None
    try:
        _save_stage(work_dir, state, "scan")
    except StageFailed:
        # 記録を保存できなければ、元のパスに戻して記録済みの commit を再検査できるようにする。
        try:
            rejected.rename(repo)
        except OSError as exc:
            raise StageFailed("scan", f"記録を保存できず、退避したリポジトリを戻せません: {rejected}") from exc
        raise


def _same_name(value: object, name: str) -> bool:
    return isinstance(value, str) and value.casefold() == name.casefold()


def _description(record: CreateRecord) -> str:
    return f"repo-create:{record.nonce}"


def _create_repository(work_dir: Path, state: State, gh: GhRunner, endpoint: str) -> CreateRecord:
    record = state.create
    response = None
    stage = "create"
    if record is not None:
        if record.repo_id is not None:
            if record.html_url is None:
                raise StageFailed(stage, "作成済みのリポジトリの URL が記録されていません")
            return record
        response = _github(gh, stage, endpoint, allow_not_found=True)

    private = state.inputs.visibility == "private"
    creating = response is None
    if creating:
        account = _response_object(_github(gh, stage, "user"), stage)
        if not _same_name(account.get("login"), OWNER):
            raise StageFailed(stage, f"gh の認証ユーザーが {OWNER} ではありません")
        if record is None:
            record = CreateRecord(attempted_at=datetime.now(UTC).isoformat(), nonce=str(uuid4()))
            state.create = record
            _save_stage(work_dir, state, stage)
        print(
            f"owner: {OWNER} / 名前: {state.inputs.name} / 公開範囲: {state.inputs.visibility} / Actions: 無効にする",
            file=sys.stderr,
        )
        response = _github(
            gh,
            stage,
            "user/repos",
            method="POST",
            body={
                "name": state.inputs.name,
                "private": private,
                "auto_init": False,
                "description": _description(record),
            },
        )

    assert record is not None
    target = _response_object(response, stage)
    owner = _json_object(target.get("owner"))
    if (
        owner is None
        or not _same_name(owner.get("login"), OWNER)
        or (creating and target.get("name") != state.inputs.name)
        or target.get("private") is not private
        or target.get("description") != _description(record)
    ):
        raise StageFailed(stage, "GitHub のリポジトリが今回の作成内容と一致しません")
    repo_id, html_url, created_at = (target.get(key) for key in ("id", "html_url", "created_at"))
    if type(repo_id) is not int or not isinstance(html_url, str) or not isinstance(created_at, str):
        raise StageFailed(stage, "GitHub の応答にリポジトリの ID、URL、作成時刻がそろっていません")
    record.repo_id = repo_id
    record.html_url = html_url
    record.created_at = created_at
    _save_stage(work_dir, state, stage)
    return record


def confirm_target(state: State, gh: GhRunner, *, stage: str) -> dict[str, object]:
    slug = f"{OWNER}/{state.inputs.name}"
    payload = _response_object(_github(gh, stage, f"repos/{slug}"), stage)
    repo_id = payload.get("id")
    if (
        state.create is None
        or type(repo_id) is not int
        or repo_id != state.create.repo_id
        or not _same_name(payload.get("full_name"), slug)
    ):
        raise StageFailed(stage, "GitHub の操作先が記録したリポジトリと一致しません")
    return payload


def _disable_actions(work_dir: Path, state: State, gh: GhRunner, endpoint: str) -> None:
    stage = "actions"
    permissions = f"{endpoint}/actions/permissions"
    confirm_target(state, gh, stage=stage)
    _github(gh, stage, permissions, method="PUT", body={"enabled": False})
    payload = _response_object(_github(gh, stage, permissions), stage)
    if payload.get("enabled") is not False:
        raise StageFailed(stage, "Actions が無効になったことを確認できません")
    state.actions_disabled = True
    _save_stage(work_dir, state, stage)


def _check_push_url(repo: Path, env: dict[str, str], url: str) -> None:
    config = _git_result(
        repo, env, "config", "--null", "--get-regexp", r"^url\..*\.(insteadof|pushinsteadof)$", stage="push"
    )
    if config.returncode == 1 and not config.stdout:
        entries: list[bytes] = []
    else:
        entries = _checked_stdout(config, repo, "push").split(b"\0")[:-1]
    for entry in entries:
        _, sep, value = entry.partition(b"\n")
        if not sep or url.startswith(os.fsdecode(value)):
            raise StageFailed("push", "Git の URL 書き換えが push 先に適用されます")
    if url in _git(repo, env, "remote", stage="push").splitlines():
        raise StageFailed("push", "push 先 URL が設定済みの Git remote 名と競合しています")


def _git_transport(repo: Path, env: dict[str, str], url: str, *args: str) -> str:
    config = ["-c", "http.followRedirects=false"]
    if url.startswith(("https://", "http://")):
        # URL 別の設定は共通設定より優先されるため、接続先についても明示する。
        config.extend(("-c", f"http.{url}.followRedirects=false"))
    if url.startswith("https://"):
        env = _gh_env(env)
        # 先に読み込まれた helper を取り消し、github.com には gh の認証だけを使う。
        config.extend(
            (
                "-c",
                "credential.helper=",
                "-c",
                "credential.https://github.com.helper=",
                "-c",
                "credential.https://github.com.helper=!gh auth git-credential",
                "-c",
                "credential.interactive=false",
            )
        )
    return _git(repo, env, *config, *args, stage="push")


def _remote_main(repo: Path, env: dict[str, str], url: str) -> str | None:
    result = _git_transport(repo, env, url, "ls-remote", "--", url, "refs/heads/main")
    if not result:
        return None
    sha, sep, ref = result.rstrip("\n").partition("\t")
    if not sep or ref != "refs/heads/main" or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", sha):
        raise StageFailed("push", "Git の応答からリモートの main を確認できません")
    return sha


def _push_initial_commit(work_dir: Path, state: State, gh: GhRunner, url: str, commit: str) -> None:
    stage = "push"
    repo = work_dir / "repo"
    env = _local_env(repo, stage)
    if _root_head(repo, env, stage=stage) != commit or state.scanned != commit:
        raise StageFailed(stage, "HEAD が検査済みの初回 commit と一致しません")
    _check_push_url(repo, env, url)
    remote = _remote_main(repo, env, url)
    if remote is not None and remote != commit:
        raise StageFailed(stage, "リモートの main に別の commit があります")
    confirm_target(state, gh, stage=stage)
    if remote is None:
        _git_transport(repo, env, url, "push", "--no-follow-tags", "--", url, f"{commit}:refs/heads/main")
        if _remote_main(repo, env, url) != commit:
            raise StageFailed(stage, "リモートの main が検査済みの初回 commit と一致しません")
    state.pushed = commit
    _save_stage(work_dir, state, stage)


def _run_stages(work_dir: Path, state: State, gh: GhRunner, push_url: str | None) -> dict[str, object]:
    commit = state.commit
    assert commit is not None
    repo = work_dir / "repo"
    if state.scanned != commit:
        try:
            scan_commit(repo, commit)
        except ScanRejected:
            if state.create is None:
                _archive_rejected_commit(work_dir, state, repo)
            raise
        state.scanned = commit
        _save_stage(work_dir, state, "scan")
    slug = f"{OWNER}/{state.inputs.name}"
    endpoint = f"repos/{slug}"
    record = _create_repository(work_dir, state, gh, endpoint)
    if not state.actions_disabled:
        _disable_actions(work_dir, state, gh, endpoint)
    if state.pushed is None:
        _push_initial_commit(
            work_dir, state, gh, f"https://github.com/{slug}.git" if push_url is None else push_url, commit
        )

    warnings: list[str] = []
    if state.completed_at is None:
        target = confirm_target(state, gh, stage="complete")
        if target.get("description") == _description(record):
            try:
                _github(gh, "complete", endpoint, method="PATCH", body={"description": ""})
            except StageFailed:
                warnings.append("作成時の照合値を GitHub の description から消去できませんでした")
        state.completed_at = datetime.now(UTC).isoformat()
        _save_stage(work_dir, state, "complete")
    return {
        "status": "completed",
        "repo": slug,
        "html_url": record.html_url,
        "visibility": state.inputs.visibility,
        "actions_enabled": False,
        "commit": commit,
        "kind": state.inputs.kind,
        "verify": state.inputs.verify,
        "state": str(work_dir / "state.json"),
        "work_dir": str(work_dir),
        "work_repo": str(repo),
        "warnings": warnings,
    }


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
        runner = _run_gh if gh is None else gh
        try:
            _check_name_collision(inputs, workspace_root)
            if state is None or state.create is None:
                _check_remote(inputs, runner)
            if state is None:
                state = State(inputs=inputs)
                save_state(work_dir, state)
        except (WorkspaceError, OSError) as exc:
            raise StageFailed("check", f"入力の確認または記録の準備に失敗しました: {exc}") from exc
        _prepare_commit(work_dir, state, layers)
        return 0, _run_stages(work_dir, state, runner, push_url)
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
