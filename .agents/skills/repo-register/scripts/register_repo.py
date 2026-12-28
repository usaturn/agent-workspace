"""repo-create の記録から、projects.toml に新規登録を追加する PR を作る。"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import (  # noqa: E402
    Entry,
    Registry,
    RequiredChecks,
    WorkspaceError,
    evaluate_required_checks,
    load_registry,
    local_verify_argv,
    which,
)
from tools.workspace.git import main_worktree, origin_url, repo_from_url, toplevel  # noqa: E402
from tools.workspace.prepare import inspect_checkout  # noqa: E402
from tools.workspace.registry import (  # noqa: E402
    NAME_PATTERN,
    ProjectSection,
    RegistryFile,
    WorkspaceSection,
    parse_registry,
    workspace_name,
)


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


create_repo = _load_module("create_repo", ROOT / ".agents/skills/repo-create/scripts/create_repo.py")
issue_format = _load_module("issue_format", ROOT / ".agents/scripts/issue_format.py")
PROFILES_ROOT: Path = create_repo.PROFILES_ROOT

if TYPE_CHECKING:
    # ハイフンを含むスキルのパスは静的 import ができない。
    class GhRunner(Protocol):
        def __call__(self, args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]: ...
else:
    GhRunner = create_repo.GhRunner


BRANCH_PREFIX = "feat/repo-register-"
REGISTRY_PATH = "projects.toml"
SHA = re.compile(r"[0-9a-f]{40}")
PLACEHOLDER = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
MAIN_REF = "refs/heads/main"
ORIGIN_MAIN = "refs/remotes/origin/main"
SYNC_LIMIT = 2
CHECK_TIMEOUT = 600
CHECK_INTERVAL = 15


class Inputs(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    repo: str
    kind: str
    visibility: Literal["public", "private"]
    verify: str
    release: bool


class VerifyRecord(BaseModel):
    head: str
    exit_code: int
    log: str
    finished_at: str
    argv: list[str] | None = None  # 旧形式のフル検証の記録には argv がない。


class CheckObservation(BaseModel):
    head: str
    observed_head: str | None
    result: RequiredChecks


class PrRecord(BaseModel):
    number: int
    url: str


class RegisterState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    inputs: Inputs
    source_state: str
    repo_id: int
    workspace_repo: str
    branch: str
    worktree: str
    base: str | None = None
    heads: list[str] = Field(default_factory=list[str])
    scanned: bool = False
    verify: VerifyRecord | None = None
    required_checks: CheckObservation | None = None
    pushed: str | None = None
    pr_body_sha256: str | None = None
    pr: PrRecord | None = None
    verify_comment: str | None = None
    merged: str | None = None
    main_head: str | None = None
    origin_main: str | None = None
    prepared: str | None = None
    checks: dict[str, object] | None = None
    warnings: list[str] = Field(default_factory=list[str])
    completed_at: str | None = None


class Rejected(Exception):
    """作業を始める前に入力を拒否した。"""


class StageFailed(Exception):
    def __init__(self, stage: str, reason: str, *, pr_url: str | None = None) -> None:
        super().__init__(reason)
        self.stage = stage
        self.reason = reason
        self.pr_url = pr_url


@contextmanager
def _stage(name: str, action: str = "ローカル処理") -> Generator[None]:
    try:
        yield
    # 例外本文や subprocess の出力には秘密検査前の内容や認証情報が含まれうる。
    except OSError as exc:
        detail = f"（errno {exc.errno}）" if exc.errno is not None else ""
        raise StageFailed(name, f"{action}中に OS エラーが発生しました{detail}") from exc
    except subprocess.TimeoutExpired as exc:
        raise StageFailed(name, f"{action}が制限時間を超えました") from exc
    except subprocess.SubprocessError as exc:
        raise StageFailed(name, f"{action}中に子プロセスの処理に失敗しました") from exc
    except WorkspaceError as exc:
        raise StageFailed(name, f"{action}中にワークスペースの一覧または作業場所を確認できませんでした") from exc
    except ValueError as exc:
        raise StageFailed(name, f"{action}中に値を読み取れないか形式が不正です") from exc


def registry_section(inputs: Inputs) -> str:
    return (
        f"\n[projects.{inputs.name}]\n"
        f"repo = {json.dumps(inputs.repo)}\n"
        f"verify = {json.dumps(inputs.verify, ensure_ascii=False)}\n"
        "ci_required = false\n"
        "auto_prepare = false\n" + ("release = true\n" if inputs.release else "")
    )


def expected_section(inputs: Inputs) -> ProjectSection:
    return ProjectSection(
        repo=inputs.repo, verify=inputs.verify, ci_required=False, auto_prepare=False, release=inputs.release
    )


def check_registry_change(base_text: str, head_text: str, inputs: Inputs) -> None:
    with _stage("commit", "projects.toml の登録内容の照合"):
        base = parse_registry(base_text)
        head = parse_registry(head_text)
        raw_expected = tomllib.loads(base_text)
        if inputs.name in base.projects:
            raise StageFailed("commit", "同名のプロジェクトが既に登録されています")
        raw_projects = cast("dict[str, object]", raw_expected.setdefault("projects", {}))
        raw_projects.update(tomllib.loads(registry_section(inputs))["projects"])
        if head.projects.get(inputs.name) != expected_section(inputs) or tomllib.loads(head_text) != raw_expected:
            raise StageFailed("commit", "一覧の差分が予定した登録の 1 節と一致しません")
        # TOML の値だけでなく、既存の行が削除・変更されていないことも確かめる。
        lines = iter(head_text.split("\n"))
        if any(not any(before == after for after in lines) for before in base_text.removesuffix("\n").split("\n")):
            raise StageFailed("commit", "一覧の既存の行が削除または変更されています")


def _rule_candidates(kind: str) -> Iterator[Path]:
    if not re.fullmatch(NAME_PATTERN, kind):
        raise StageFailed("commit", "profile 名が不正です")
    directory = PROFILES_ROOT / kind
    if directory.is_symlink():
        raise StageFailed("commit", "profile にシンボリックリンクは使えません")
    yield directory / "rules.md"
    manifest = directory / "profile.toml"
    if manifest.is_symlink() or not manifest.is_file():
        raise StageFailed("commit", "profile.toml が通常のファイルではありません")
    profile = create_repo.Profile.model_validate(tomllib.loads(manifest.read_text(encoding="utf-8")))
    base: str = profile.base
    if base:
        if not re.fullmatch(NAME_PATTERN, base):
            raise StageFailed("commit", "継承元の profile 名が不正です")
        base_dir = PROFILES_ROOT / base
        if not base_dir.is_symlink():
            yield base_dir / "rules.md"
    yield Path(__file__).resolve().parents[1] / "templates/rules.md"


def render_rules(inputs: Inputs, html_url: str) -> str:
    with _stage("commit", "規則の雛形の読み込み・展開"):
        values = {**inputs.model_dump(), "html_url": html_url, "release": str(inputs.release).lower()}

        def substitute(match: re.Match[str]) -> str:
            key = match[1]
            if key not in values:
                raise StageFailed("commit", "規則の雛形に未対応の差し込み項目があります")
            return str(values[key])

        for path in _rule_candidates(inputs.kind):
            if not path.is_symlink() and path.is_file():
                return PLACEHOLDER.sub(substitute, path.read_text(encoding="utf-8"))
        raise StageFailed("commit", "規則の雛形がありません")


def _run_gh(args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    if args[0] == "api":
        return create_repo._run_gh(args, input_text=input_text)
    return subprocess.run(
        ["gh", *args],
        input=input_text,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
        env=create_repo._gh_env(os.environ),
    )


def api(
    gh: GhRunner, stage: str, endpoint: str, *, method: str = "GET", body: dict[str, object] | None = None
) -> object:
    args = ["api", endpoint] if method == "GET" else ["api", "--method", method, endpoint, "--input", "-"]
    try:
        result = gh(args, input_text=None if body is None else json.dumps(body))
        if result.returncode == 0:
            return json.loads(result.stdout)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise StageFailed(stage, f"GitHub API の応答を取得できません: {method} {endpoint}") from exc
    raise StageFailed(stage, f"GitHub API が失敗しました: {method} {endpoint}")


def _object(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _objects(value: object, stage: str) -> list[dict[str, object]]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in cast("list[object]", value)):
        raise StageFailed(stage, "GitHub API の一覧の形式が不正です")
    return cast("list[dict[str, object]]", value)


def _pulls(gh: GhRunner, stage: str, endpoint: str) -> Iterator[dict[str, object]]:
    for page in range(1, 101):
        suffix = "" if page == 1 else f"&page={page}"
        pulls = _objects(api(gh, stage, endpoint + suffix), stage)
        yield from pulls
        if len(pulls) < 100:
            return
    raise StageFailed(stage, "GitHub API の PR 一覧を最後まで取得できません")


def _load_register(work_dir: Path) -> RegisterState | None:
    path = work_dir / "register.json"
    if not path.exists(follow_symlinks=False):
        return None
    try:
        if path.is_symlink() or not path.is_file():
            raise Rejected("登録の記録が通常のファイルではありません")
        return RegisterState.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise Rejected("登録の記録を読み込めません") from exc


def save_register(work_dir: Path, state: RegisterState) -> None:
    tmp = tempfile.NamedTemporaryFile(dir=work_dir, prefix=".register-", mode="w", encoding="utf-8", delete=False)
    path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(state.model_dump_json(indent=2) + "\n")
        path.replace(work_dir / "register.json")
    finally:
        path.unlink(missing_ok=True)


def credential_env(base: Mapping[str, str]) -> dict[str, str]:
    env = dict(base)
    env.pop("GH_HOST", None)
    env.update(GH_PROMPT_DISABLED="1", GIT_TERMINAL_PROMPT="0")
    count = int(env.get("GIT_CONFIG_COUNT", "0"))
    if count < 0:
        raise ValueError("GIT_CONFIG_COUNT must not be negative")
    settings = (
        ("credential.helper", ""),
        ("credential.https://github.com.helper", ""),
        ("credential.https://github.com.helper", "!gh auth git-credential"),
        ("credential.interactive", "false"),
    )
    for index, (key, value) in enumerate(settings, count):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    env["GIT_CONFIG_COUNT"] = str(count + len(settings))
    return env


def _git_result(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=300,
        env={**(os.environ if env is None else env), "GIT_TERMINAL_PROMPT": "0"},
    )


def git(cwd: Path, *args: str, stage: str, env: Mapping[str, str] | None = None) -> str:
    with _stage(stage, f"git {args[0]}"):
        result = _git_result(cwd, *args, env=env)
        if result.returncode:
            raise StageFailed(stage, f"git {args[0]} が失敗しました（終了コード {result.returncode}）")
        return result.stdout.decode("utf-8")


def _load_source(
    work_dir: Path, project_name: str | None, release: bool, gh: GhRunner | None
) -> tuple[Inputs, int, str, str]:
    try:
        source = create_repo.load_state(work_dir)
    except create_repo.Rejected as exc:
        raise Rejected("repo-create の記録を読み込めません") from exc
    if source is None or not (source.completed_at and source.pushed and source.actions_disabled and source.create):
        raise Rejected("repo-create が完了した作業領域を指定してください")
    repo_id: int | None = source.create.repo_id
    html_url: str | None = source.create.html_url
    if not repo_id or not html_url:
        raise Rejected("repo-create の記録にリポジトリの ID または URL がありません")
    name: str = source.inputs.name if project_name is None else project_name
    if not re.fullmatch(NAME_PATTERN, name):
        raise Rejected("登録名は [a-z0-9][a-z0-9-]* に合う名前を --project-name で指定してください")
    if not create_repo.REPO_NAME.fullmatch(source.inputs.name) or source.inputs.name.casefold().endswith(".git"):
        raise Rejected("repo-create の記録のリポジトリ名が不正です")
    repo = f"usaturn/{source.inputs.name}"
    if html_url.casefold() != f"https://github.com/{repo}".casefold():
        raise Rejected("repo-create の記録のリポジトリ名と URL が一致しません")
    if gh is not None:
        try:
            create_repo.confirm_target(source, gh, stage="check")
        except create_repo.StageFailed as exc:
            raise StageFailed("check", str(exc)) from exc
        permissions = _object(api(gh, "check", f"repos/{repo}/actions/permissions"))
        if permissions.get("enabled") is not False:
            raise StageFailed("check", "新しいリポジトリの Actions が無効ではありません")
    return (
        Inputs(
            name=name,
            repo=repo,
            kind=source.inputs.kind,
            visibility=source.inputs.visibility,
            verify=source.inputs.verify,
            release=release,
        ),
        repo_id,
        html_url,
        source.pushed,
    )


def _check_open_pulls(gh: GhRunner, workspace_repo: str, branch: str) -> None:
    endpoint = f"repos/{workspace_repo}/pulls?state=open&per_page=100"
    for pull in _pulls(gh, "check", endpoint):
        ref = _object(pull.get("head")).get("ref")
        if not isinstance(ref, str):
            raise StageFailed("check", "open の PR の head を確認できません")
        if ref.startswith(BRANCH_PREFIX) and ref != branch:
            raise StageFailed("check", f"先に別の登録の PR を終えてください: {pull.get('html_url')}")


def _rules_path(inputs: Inputs) -> str:
    return f".agents/projects/{inputs.name}.md"


def _working_root(root: Path, state: RegisterState, *, stage: str) -> None:
    path = Path(state.worktree)
    with _stage(stage, "登録用 worktree の作業場所の照合"):
        located = which(load_registry(root / REGISTRY_PATH), path)
    git_dir = git(path, "rev-parse", "--path-format=absolute", "--git-dir", stage=stage).strip()
    common = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir", stage=stage).strip()
    if (
        located.entry.kind != "workspace"
        or located.entry.repo != state.workspace_repo
        or located.checkout != path
        or git_dir == common
        or Path(common).resolve() != root / ".git"
    ):
        raise StageFailed(stage, "作業場所が予定したワークスペースの linked worktree ではありません")
    ref = git(path, "symbolic-ref", "HEAD", stage=stage).strip()
    if ref != f"refs/heads/{state.branch}":
        raise StageFailed(stage, "登録用の branch が checkout されていません")


def _clean(path: Path, stage: str) -> bool:
    return not git(path, "status", "--porcelain", "--untracked-files=all", stage=stage)


def _assert_diff(path: Path, base: str, head: str, inputs: Inputs, *, stage: str) -> None:
    changes = git(path, "diff", "--name-status", "--no-renames", base, head, "--", stage=stage).splitlines()
    if sorted(changes) != [f"A\t{_rules_path(inputs)}", f"M\t{REGISTRY_PATH}"]:
        raise StageFailed(stage, "差分が登録の一覧と規則ファイルの 2 パスだけではありません")


def _check_registration_target(root: Path, registry: RegistryFile, inputs: Inputs) -> None:
    """登録名を固定する前に、取り込み先の一覧と親 worktree の clone 先を照合する。"""
    if any(project.repo.casefold() == inputs.repo.casefold() for project in registry.projects.values()):
        raise Rejected(f"{inputs.repo} は既に登録されています")

    projects = root / "projects"
    with suppress(FileNotFoundError):
        if not stat.S_ISDIR(projects.lstat().st_mode):
            raise StageFailed("prepare-branch", f"clone 先の親が実ディレクトリではありません: {projects}")

    name = inputs.name
    if name in registry.projects or name == workspace_name(registry.workspace.repo):
        raise Rejected(f"登録名 {name} は使用済みです。未使用の別名を --project-name で指定してください")
    # 既定のパス同士は同名のときだけ重なる。別の名前でも明示した path が重なることがある。
    clone = projects / name
    if any(project.path == f"projects/{name}" for project in registry.projects.values()):
        raise Rejected(f"登録済みのパスです: {clone}。未使用の別名を --project-name で指定してください")

    inspected = inspect_checkout(name, clone, inputs.repo)
    if inspected is None:
        return
    if inspected.state == "skipped":
        raise Rejected(f"clone 先を使用できません: {clone}。未使用の別名を --project-name で指定してください")
    # 登録後の which はローカル設定から origin を一意に決められることも求める。
    if inspected.state != "present" or not _same_repo(repo_from_url(origin_url(clone)), inputs.repo):
        raise StageFailed("prepare-branch", f"clone 先の checkout を確認できません: {clone}")


def _prepare_branch(root: Path, work_dir: Path, state: RegisterState, *, new: bool) -> None:
    stage = "prepare-branch"
    path = Path(state.worktree)
    ref = f"refs/heads/{state.branch}"
    if path.resolve() != path or path.is_symlink():
        raise StageFailed(stage, "登録用の worktree の予定先にシンボリックリンクがあります")
    with _stage(stage, "登録用の branch の確認（git show-ref）"):
        existing = _git_result(root, "show-ref", "--exists", ref).returncode
    if existing not in (0, 2):
        raise StageFailed(stage, "登録用の branch の有無を確認できません")
    has_branch = existing == 0
    has_path = path.exists(follow_symlinks=False)
    if new:
        git(root, "fetch", "--no-tags", "origin", "main", stage=stage)
        state.base = git(root, "rev-parse", "--verify", ORIGIN_MAIN, stage=stage).strip()
        registry = parse_registry(git(root, "show", f"{state.base}:{REGISTRY_PATH}", stage=stage))
        _check_registration_target(root, registry, state.inputs)
        if has_branch or has_path:
            raise StageFailed(stage, "記録にない同名の branch または worktree が既にあります")
        with _stage(stage, "worktree 作成前の予定の記録"):
            save_register(work_dir, state)
    base = state.base
    if base is None or any(not SHA.fullmatch(sha) for sha in (base, *state.heads)):
        raise StageFailed(stage, "取り込み先または登録の commit の記録が不正です")
    known = {base, *state.heads}
    if has_branch:
        branch_head = git(root, "rev-parse", "--verify", ref, stage=stage).strip()
        if branch_head not in known:
            raise StageFailed(stage, "登録用の branch が記録にない commit を指しています")
    if not has_path:
        if has_branch:
            git(root, "worktree", "add", str(path), state.branch, stage=stage)
        elif not state.heads:
            git(root, "worktree", "add", "-b", state.branch, str(path), base, stage=stage)
        else:
            raise StageFailed(stage, "記録した登録用の branch がありません")
    _working_root(root, state, stage=stage)
    head = git(path, "rev-parse", "HEAD", stage=stage).strip()
    if head not in known or not _clean(path, stage):
        raise StageFailed(stage, "worktree に未記録の commit または未 commit の変更があります")
    if head != base:
        _assert_diff(path, base, head, state.inputs, stage=stage)


def _check_rules(repo: str, path: Path) -> None:
    try:
        issue_format.load_rules(repo, root=path)
    except issue_format.FormatError as exc:
        # FormatError は行やセルの内容を含む。既知の形式を判別して固定文言だけを返す。
        message = str(exc)
        if message.startswith("The definition row "):
            check = "表の区切り・列数"
        elif message.startswith(("The section row ", "The section cell ", "The section table ")):
            check = "Issue の節の定義"
        elif message.startswith("The label cell "):
            check = "ラベル名の形式"
        elif message.endswith("has no 6-digit hexadecimal color in its second column."):
            check = "ラベルの色の形式"
        elif message.startswith("The label ") and " needs a description of " in message:
            check = "ラベルの説明の長さ"
        elif message.startswith(("No ", "Exactly one triage: ", "A label is defined more than once ")):
            check = "ラベルの不足・重複"
        elif message.endswith("cannot be read."):
            check = "一覧・規則ファイルの読み込み"
        else:
            check = "Issue 規則の読み込み（load_rules）"
        raise StageFailed(
            "commit", f"{check}の検査に失敗しました。共通の Issue 規則と登録用の規則を確認してください"
        ) from exc


def _restore_commit_paths(root: Path, state: RegisterState, original_registry: bytes, *, rules_created: bool) -> None:
    stage = "commit"
    path = Path(state.worktree)
    base = state.base
    assert base is not None
    _working_root(root, state, stage=stage)
    if git(path, "rev-parse", "HEAD", stage=stage).strip() != base:
        raise StageFailed(stage, "HEAD が取り込み先から動いているため元に戻しません")
    registry = path / REGISTRY_PATH
    rules_path = _rules_path(state.inputs)
    rules = path / rules_path
    if registry.is_symlink() or (rules_created and rules.resolve() != rules):
        raise StageFailed(stage, "一覧または規則ファイルのパスが変わったため元に戻しません")
    paths = [REGISTRY_PATH, rules_path] if rules_created else [REGISTRY_PATH]
    # add が index.lock 等で失敗し、index に何も入っていなければ reset は不要。
    if git(path, "diff", "--cached", "--name-only", base, "--", *paths, stage=stage):
        git(path, "reset", "-q", base, "--", *paths, stage=stage)
    if not registry.exists() or registry.read_bytes() != original_registry:
        registry.write_bytes(original_registry)
    if rules_created:
        rules.unlink(missing_ok=True)
    if not _clean(path, stage):
        raise StageFailed(stage, "登録用の 2 パスを戻した後も作業ツリーに変更が残っています")


def _commit(root: Path, work_dir: Path, state: RegisterState, html_url: str) -> None:
    stage = "commit"
    path = Path(state.worktree)
    _working_root(root, state, stage=stage)
    if not _clean(path, stage) or git(path, "rev-parse", "HEAD", stage=stage).strip() != state.base:
        raise StageFailed(stage, "登録の commit を作る前に worktree が変わりました")
    registry = path / REGISTRY_PATH
    rules_path = _rules_path(state.inputs)
    rules = path / rules_path
    if registry.is_symlink() or rules.resolve() != rules or rules.exists(follow_symlinks=False):
        raise StageFailed(stage, "一覧または規則ファイルのパスを安全に編集できません")
    base_text = git(path, "show", f"{state.base}:{REGISTRY_PATH}", stage=stage)
    updated = (base_text if base_text.endswith("\n") else base_text + "\n") + registry_section(state.inputs)
    check_registry_change(base_text, updated, state.inputs)
    rendered = render_rules(state.inputs, html_url)
    with _stage(stage, "一覧の読み込み・規則ファイルの作成準備"):
        original_registry = registry.read_bytes()
        rules.parent.mkdir(parents=True, exist_ok=True)
    rules_created = False
    try:
        with _stage(stage, "一覧・規則ファイルの書き込み"):
            registry.write_text(updated, encoding="utf-8")
            with rules.open("x", encoding="utf-8") as file:
                rules_created = True
                file.write(rendered)
        _check_rules(state.inputs.repo, path)
        _working_root(root, state, stage=stage)
        git(path, "add", "--", REGISTRY_PATH, rules_path, stage=stage)
        if (
            git(path, "show", f":{REGISTRY_PATH}", stage=stage) != updated
            or git(path, "show", f":{rules_path}", stage=stage) != rendered
        ):
            raise StageFailed(stage, "stage した内容が作成した一覧または規則と一致しません")
        git(
            path,
            "commit",
            "-m",
            f"feat(projects): register {state.inputs.repo} (repo-register)",
            "--",
            REGISTRY_PATH,
            rules_path,
            stage=stage,
        )
    except (Exception, KeyboardInterrupt) as exc:
        try:
            with _stage(stage, "登録用の変更の復元"):
                _restore_commit_paths(root, state, original_registry, rules_created=rules_created)
        except StageFailed as rollback:
            reason = exc.reason if isinstance(exc, StageFailed) else "commit の処理を完了できませんでした"
            raise StageFailed(
                stage, f"{reason}。自動復元できませんでした: {rollback.reason}。worktree: {path}"
            ) from exc
        raise
    # commit が成功した後は、記録の保存に失敗しても履歴を巻き戻さない。
    with _stage(stage, "作成済みの commit の記録"):
        state.heads.append(git(path, "rev-parse", "HEAD", stage=stage).strip())
        save_register(work_dir, state)


def _validate_diff(state: RegisterState) -> None:
    stage = "commit"
    path = Path(state.worktree)
    base, head = state.base, state.heads[-1]
    assert base is not None
    _assert_diff(path, base, head, state.inputs, stage=stage)
    base_text = git(path, "show", f"{base}:{REGISTRY_PATH}", stage=stage)
    head_text = git(path, "show", f"{head}:{REGISTRY_PATH}", stage=stage)
    check_registry_change(base_text, head_text, state.inputs)
    original_head = state.heads[0]
    original_base = git(path, "rev-parse", f"{original_head}^", stage=stage).strip()
    if len(state.heads) == 1:
        expected = (base_text if base_text.endswith("\n") else base_text + "\n") + registry_section(state.inputs)
        if head_text != expected or original_base != base:
            raise StageFailed(stage, "登録の commit が記録した取り込み先への追記ではありません")
    else:
        _check_synced_content(path, state, original_base, original_head)


def _scan(work_dir: Path, state: RegisterState) -> None:
    if state.scanned:
        return
    path = Path(state.worktree)
    head = state.heads[-1]
    rules = git(path, "show", f"{head}:{_rules_path(state.inputs)}", stage="scan")
    with tempfile.TemporaryDirectory(prefix="repo-register-scan-") as directory:
        tmp = Path(directory)
        content = tmp / "content"
        content.mkdir()
        (content / "section.toml").write_text(registry_section(state.inputs), encoding="utf-8")
        (content / "rules.md").write_text(rules, encoding="utf-8")
        ignore = tmp / "ignore"
        ignore.touch()
        config = tmp / "config.toml"
        config.write_text("[extend]\nuseDefault = true\n", encoding="utf-8")
        env = {
            key: value for key, value in os.environ.items() if key not in {"GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML"}
        }
        result = subprocess.run(
            [
                "gitleaks",
                "dir",
                str(content),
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
            cwd=tmp,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
        )
        if result.returncode:
            names: set[str] = set()
            try:
                for finding in _objects(json.loads(result.stdout), "scan"):
                    file = finding.get("File")
                    if isinstance(file, str) and Path(file).name in {"section.toml", "rules.md"}:
                        names.add(Path(file).name)
            except ValueError, StageFailed:
                pass  # 検出の詳細や scanner の出力は報告しない。
            suffix = ": " + ", ".join(sorted(names)) if names else ""
            raise StageFailed("scan", "秘密検査が通りませんでした" + suffix)
    state.scanned = True
    save_register(work_dir, state)


def _base_workspace(path: Path, state: RegisterState, *, stage: str) -> WorkspaceSection:
    base = parse_registry(git(path, "show", f"{state.base}:{REGISTRY_PATH}", stage=stage))
    if base.workspace.repo != state.workspace_repo:
        raise StageFailed(stage, "取り込み先のワークスペースのリポジトリが記録と一致しません")
    return base.workspace


def _local_passed(record: VerifyRecord | None, head: str, argv: list[str]) -> bool:
    return record is not None and record.head == head and record.argv == argv and record.exit_code == 0


def verify(root: Path, work_dir: Path, state: RegisterState) -> VerifyRecord | None:
    stage = "verify"
    path = Path(state.worktree)
    head = state.heads[-1]
    _working_root(root, state, stage=stage)
    if git(path, "rev-parse", "HEAD", stage=stage).strip() != head or not _clean(path, stage):
        raise StageFailed(stage, "検証前の HEAD または作業ツリーが記録と一致しません")
    local_verify = _base_workspace(path, state, stage=stage).local_verify
    if local_verify is None:
        return None
    command = local_verify_argv(local_verify)
    if _local_passed(state.verify, head, command):
        return state.verify
    log = work_dir / f"register-local-verify-{head[:12]}.log"
    with log.open("wb") as output:
        try:
            with subprocess.Popen(
                command,
                cwd=path,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            ) as process:
                try:
                    exit_code = process.wait(timeout=3600)
                except subprocess.TimeoutExpired, KeyboardInterrupt:
                    # bash だけでなく、同じグループ内の検証プロセスも止める。
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    raise
        except subprocess.TimeoutExpired:
            output.write("\n検証が制限時間を超えました\n".encode())
            exit_code = 124
        except OSError, ValueError:
            output.write("\n検証コマンドを実行できませんでした\n".encode())
            exit_code = 1
        if not _clean(path, stage) or git(path, "rev-parse", "HEAD", stage=stage).strip() != head:
            output.write("\n検証後に作業ツリーまたは HEAD が変わりました\n".encode())
            exit_code = exit_code or 1
    record = VerifyRecord(
        head=head, argv=command, exit_code=exit_code, log=str(log), finished_at=datetime.now(UTC).isoformat()
    )
    state.verify = record
    save_register(work_dir, state)
    if exit_code != 0:
        raise StageFailed(stage, f"local_verify が失敗しました（終了コード {exit_code}）: {log}")
    return record


def _remote_ref(path: Path, remote: str, ref: str, *, stage: str, env: Mapping[str, str] | None = None) -> str | None:
    data = git(path, "ls-remote", "--", remote, ref, stage=stage, env=env).removesuffix("\n")
    if not data:
        return None
    sha, sep, name = data.partition("\t")
    if not sep or name != ref or not SHA.fullmatch(sha):
        raise StageFailed(stage, "リモートの branch の応答が不正です")
    return sha


def remote_branch(path: Path, ref: str, *, stage: str) -> str | None:
    return _remote_ref(path, "origin", ref, stage=stage)


def push(work_dir: Path, state: RegisterState) -> None:
    stage = "push"
    path = Path(state.worktree)
    head = state.heads[-1]
    if not state.scanned or git(path, "rev-parse", "HEAD", stage=stage).strip() != head or not _clean(path, stage):
        raise StageFailed(stage, "push する commit の秘密検査または作業ツリーを確認できません")
    local_verify = _base_workspace(path, state, stage=stage).local_verify
    if local_verify is not None and not _local_passed(state.verify, head, local_verify_argv(local_verify)):
        raise StageFailed(stage, "push する SHA で指定の local_verify が成功した記録がありません")
    fetch_url = git(path, "remote", "get-url", "--all", "origin", stage=stage)
    push_url = git(path, "remote", "get-url", "--push", "--all", "origin", stage=stage)
    if fetch_url != push_url or len(fetch_url.splitlines()) != 1:
        raise StageFailed(stage, "origin の fetch 先と push 先が同じリポジトリではありません")
    ref = f"refs/heads/{state.branch}"
    remote = remote_branch(path, ref, stage=stage)
    if remote != head:
        previous = state.heads[-2] if len(state.heads) > 1 else None
        # 未 push の取り込みが複数あっても、最後に push した head からは更新できる。
        if remote not in {None, previous} and not (remote == state.pushed and remote in state.heads):
            raise StageFailed(stage, "リモートの同名 branch が別の commit を指しています")
        git(path, "push", "--no-follow-tags", "origin", f"{head}:{ref}", stage=stage)
        if remote_branch(path, ref, stage=stage) != head:
            raise StageFailed(stage, "push 後のリモートの branch が記録した commit を指していません")
    state.pushed = head
    save_register(work_dir, state)


def _find_pr(gh: GhRunner, state: RegisterState) -> dict[str, object] | None:
    endpoint = f"repos/{state.workspace_repo}/pulls"
    owner = state.workspace_repo.split("/", 1)[0]
    matches: list[dict[str, object]] = []
    for pull in _pulls(gh, "pr", f"{endpoint}?head={owner}:{state.branch}&state=all&per_page=100"):
        head = _object(pull.get("head"))
        repo = _object(head.get("repo")).get("full_name")
        if (
            head.get("ref") == state.branch
            and isinstance(repo, str)
            and repo.casefold() == state.workspace_repo.casefold()
        ):
            matches.append(pull)
    if len(matches) > 1:
        raise StageFailed("pr", "同じ branch の PR が複数あります")
    if not matches:
        return None
    pull = matches[0]
    if pull.get("state") != "open" and pull.get("merged") is not True and not pull.get("merged_at"):
        _, url = _pr_identity(state, pull)
        raise StageFailed("pr", "同じ branch の PR が閉じられており、マージされていません", pr_url=url)
    return pull


def _pr_check(
    check_id: str,
    kind: str,
    target: str,
    head: str,
    *,
    status: Literal["passed", "not_run", "not_applicable"] = "passed",
    evidence: str | None = None,
    reason: str | None = None,
    next_step: str | None = None,
) -> dict[str, object]:
    return {
        "id": check_id,
        "kind": kind,
        "target": target,
        "issues": [],
        "status": status,
        "result": "合格" if status == "passed" else None,
        "evidence": evidence,
        "head": head,
        "head_unknown_reason": None,
        "reason": reason,
        "next_step": next_step,
    }


def _pr_format(*args: str) -> str:
    result = subprocess.run(
        [sys.executable, str(ROOT / ".agents/scripts/pr_format.py"), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode:
        raise StageFailed("pr", f"PR 本文の {args[0]} が失敗しました")
    return result.stdout


def _render_pr(state: RegisterState, title: str, record: VerifyRecord | None) -> str:
    # 本文は作業領域に残さない。残すと helper の外で同じ本文の PR を作れてしまい、再開時に区別できない。
    with tempfile.TemporaryDirectory(prefix="repo-register-pr-") as tmp:
        return _render_pr_in(Path(tmp), state, title, record)


def _render_pr_in(directory: Path, state: RegisterState, title: str, record: VerifyRecord | None) -> str:
    input_path, body_path = directory / "input.json", directory / "body.md"
    head = state.heads[-1]
    required = _base_workspace(Path(state.worktree), state, stage="pr").required_checks or []
    local = (
        _pr_check(
            "local-verify",
            "formal",
            "local_verify",
            head,
            status="not_applicable",
            reason="取り込み先に local_verify の指定がありません。",
        )
        if record is None
        else _pr_check(
            "local-verify",
            "formal",
            "local_verify",
            head,
            evidence=f"ログ: {record.log}（終了コード {record.exit_code}）",
        )
    )
    content: dict[str, object] = {
        "repository": state.workspace_repo,
        "title": title,
        "current_head": head,
        "summary": f"{state.inputs.repo} を作成時に準備しない登録として追加し、規則ファイルを作ります。",
        "issues": [],
        "checks": [
            _pr_check(
                "registry-diff",
                "acceptance",
                "登録内容と差分の確認",
                head,
                evidence="一覧の新規 1 節と規則ファイル 1 件を確認しました。",
            ),
            local,
            _pr_check(
                "required-checks",
                "formal",
                "本体の必須チェック",
                head,
                status="not_run",
                reason="公開前のため未確認です。",
                next_step=f"この PR の最新 HEAD で確認します（必須名: {', '.join(required) or '未設定'}）。",
            ),
            _pr_check(
                "gitleaks",
                "other",
                "登録内容の秘密検査",
                head,
                evidence="追加した節と規則ファイルを Gitleaks の既定の規則で検査しました。",
            ),
        ],
        "remaining": [],
        "details": (
            f"repo-create の記録: {state.source_state}\n種類: {state.inputs.kind}\n"
            f"公開範囲: {state.inputs.visibility}\nrelease: {str(state.inputs.release).lower()}"
        ),
    }
    input_path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _pr_format("render", "--input", str(input_path), "--output", str(body_path))
    _pr_format("check", "--body", str(body_path), "--head", head, "--title", title)
    return body_path.read_bytes().decode("utf-8")


def _body_sha256(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _check_recovered_body(state: RegisterState, pull: dict[str, object], title: str, *, pr_url: str) -> None:
    body = pull.get("body")
    # POST の前に記録した本文の SHA-256 とタイトルが一致する PR だけを、この helper の作成の試行に結び付ける。
    if (
        state.pr_body_sha256 is None
        or not isinstance(body, str)
        or pull.get("title") != title
        or _body_sha256(body) != state.pr_body_sha256
    ):
        raise StageFailed("pr", "同じ branch の PR がこの helper の作成した PR と一致しません", pr_url=pr_url)


def _pr_identity(state: RegisterState, pull: dict[str, object], *, stage: str = "pr") -> tuple[int, str]:
    number, url = pull.get("number"), pull.get("html_url")
    if (
        type(number) is not int
        or number < 1
        or not isinstance(url, str)
        or url.casefold() != f"https://github.com/{state.workspace_repo}/pull/{number}".casefold()
    ):
        raise StageFailed(stage, "作成した PR の番号または URL が不正です")
    return number, url


def _publish_pr(work_dir: Path, state: RegisterState, gh: GhRunner, record: VerifyRecord | None) -> PrRecord:
    title = f"projects.toml に {state.inputs.repo} を登録する"
    pull = _find_pr(gh, state)
    created = False
    if pull is None:
        if state.pr is not None:
            raise StageFailed("pr", "記録した PR が見つかりません")
        body = _render_pr(state, title, record)
        state.pr_body_sha256 = _body_sha256(body)
        save_register(work_dir, state)
        try:
            pull = _object(
                api(
                    gh,
                    "pr",
                    f"repos/{state.workspace_repo}/pulls",
                    method="POST",
                    body={
                        "title": title,
                        "head": state.branch,
                        "base": "main",
                        "draft": False,
                        "body": body,
                    },
                )
            )
            _pr_identity(state, pull)
        except StageFailed:
            pull = _find_pr(gh, state)
            if pull is None:
                raise
        else:
            created = True
    number, url = _pr_identity(state, pull)
    if state.pr is not None:
        if (state.pr.number, state.pr.url) != (number, url):
            raise StageFailed("pr", "記録した PR と一致しません")
        return state.pr
    if not created:
        _check_recovered_body(state, pull, title, pr_url=url)
    state.pr = PrRecord(number=number, url=url)
    save_register(work_dir, state)
    return state.pr


def _is_ancestor(path: Path, ancestor: str, head: str, *, stage: str) -> bool:
    with _stage(stage, "git merge-base"):
        result = _git_result(path, "merge-base", "--is-ancestor", ancestor, head)
    if result.returncode not in (0, 1):
        raise StageFailed(stage, "commit の祖先関係を確認できません")
    return result.returncode == 0


def _fetch_main(path: Path, *, stage: str, env: Mapping[str, str] | None = None) -> str:
    git(path, "fetch", "--no-tags", "origin", "main", stage=stage, env=env)
    main = git(path, "rev-parse", "--verify", ORIGIN_MAIN, stage=stage).strip()
    if not SHA.fullmatch(main):
        raise StageFailed(stage, "origin/main の SHA が不正です")
    return main


def _sync_base(root: Path, work_dir: Path, state: RegisterState, new_base: str) -> None:
    stage = "sync"
    path = Path(state.worktree)
    base, head = state.base, state.heads[-1]
    assert base is not None
    _working_root(root, state, stage=stage)
    if git(path, "rev-parse", "HEAD", stage=stage).strip() != head or not _clean(path, stage):
        raise StageFailed(stage, "取り込み前の HEAD または作業ツリーが記録と一致しません")
    if not _is_ancestor(path, base, new_base, stage=stage):
        raise StageFailed(stage, "origin/main が記録した取り込み先から fast-forward していません")
    if git(path, "rev-parse", "--verify", ORIGIN_MAIN, stage=stage).strip() != new_base:
        raise StageFailed(stage, "取り込み直前に origin/main が変わりました")
    try:
        git(path, "merge", "--no-ff", "--no-edit", ORIGIN_MAIN, stage=stage)
    except StageFailed:
        if _git_result(path, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").returncode == 0:
            git(path, "merge", "--abort", stage=stage)
        raise StageFailed(stage, "origin/main を取り込めませんでした。登録用 worktree を確認してください") from None
    new_head = git(path, "rev-parse", "HEAD", stage=stage).strip()
    parents = git(path, "rev-list", "--parents", "-n", "1", new_head, stage=stage).split()
    if parents != [new_head, head, new_base]:
        raise StageFailed(stage, "取り込み後の commit の親が記録した head と新しい取り込み先ではありません")
    state.heads.append(new_head)
    state.base = new_base
    save_register(work_dir, state)


def _read_pull(gh: GhRunner, state: RegisterState) -> dict[str, object]:
    pr = state.pr
    assert pr is not None
    pull = _object(api(gh, "merge", f"repos/{state.workspace_repo}/pulls/{pr.number}"))
    if _pr_identity(state, pull, stage="merge") != (pr.number, pr.url):
        raise StageFailed("merge", "記録した PR と一致しません")
    return pull


def _check_pr_target(state: RegisterState, pull: dict[str, object]) -> bool:
    merged = pull.get("merged")
    if merged is not True and (merged is not False or pull.get("state") != "open" or pull.get("draft") is not False):
        raise StageFailed("merge", "記録した PR は open の未マージかつ draft ではない PR ではありません")
    for side, ref in (("base", "main"), ("head", state.branch)):
        branch = _object(pull.get(side))
        repo = _object(branch.get("repo")).get("full_name")
        if branch.get("ref") != ref or not isinstance(repo, str) or repo.casefold() != state.workspace_repo.casefold():
            raise StageFailed("merge", f"PR の {side} の branch またはリポジトリが予定と一致しません")
    return merged is True


def _check_pr_head(state: RegisterState, pull: dict[str, object]) -> str:
    head = state.heads[-1] if state.heads else None
    if head is None or not SHA.fullmatch(head) or state.pushed != head or _object(pull.get("head")).get("sha") != head:
        raise StageFailed("merge", "登録の記録・push・PR の head が一致しません")
    return head


def _check_merge_diff(path: Path, state: RegisterState, gh: GhRunner, head: str) -> None:
    stage = "merge"
    pr, base = state.pr, state.base
    assert pr is not None
    # 既定ページには 2 件より多く入るため、件数がちょうど 2 件なら後続ページはない。
    files = _objects(api(gh, stage, f"repos/{state.workspace_repo}/pulls/{pr.number}/files"), stage)
    expected = ((REGISTRY_PATH, "modified"), (_rules_path(state.inputs), "added"))
    if len(files) != len(expected) or not all(
        any(file.get("filename") == name and file.get("status") == status for file in files)
        for name, status in expected
    ):
        raise StageFailed(stage, "PR のファイル一覧が登録の一覧と規則ファイルの 2 件と一致しません")
    if base is None or any(not SHA.fullmatch(sha) for sha in (base, *state.heads)):
        raise StageFailed(stage, "取り込み先または登録の commit の記録が不正です")
    if not _is_ancestor(path, base, head, stage=stage):
        raise StageFailed(stage, "取り込み先が head の祖先ではありません")
    actual = set(git(path, "rev-list", f"{base}..{head}", stage=stage).splitlines())
    recorded = {sha for sha in state.heads if not _is_ancestor(path, sha, base, stage=stage)}
    if not actual or actual != recorded:
        raise StageFailed(stage, "取り込み先より後の commit が登録の記録と一致しません")
    _assert_diff(path, base, head, state.inputs, stage=stage)
    numstat = git(path, "diff", "--numstat", base, head, "--", REGISTRY_PATH, stage=stage).split("\t")
    if len(numstat) != 3 or numstat[1] != "0":
        raise StageFailed(stage, "projects.toml に削除行があるか、削除行数を確認できません")
    before = git(path, "show", f"{base}:{REGISTRY_PATH}", stage=stage)
    after = git(path, "show", f"{head}:{REGISTRY_PATH}", stage=stage)
    try:
        check_registry_change(before, after, state.inputs)
    except StageFailed as exc:
        raise StageFailed(stage, exc.reason) from exc


def _wait_required_checks(
    work_dir: Path, state: RegisterState, gh: GhRunner, head: str, required: Sequence[str]
) -> None:
    pr = state.pr
    assert pr is not None
    if not required:
        raise StageFailed("verify", "取り込み先に必須チェック名が登録されていません")
    deadline = time.monotonic() + CHECK_TIMEOUT
    while True:
        with _stage("verify", "PR の必須チェックの照会"):
            response = gh(["pr", "view", pr.url, "--json", "headRefOid,statusCheckRollup"])
            if response.returncode:
                raise StageFailed("verify", "GitHub から登録 PR の必須チェックを取得できません")
            view = _object(json.loads(response.stdout))
            observed = view.get("headRefOid")
            result = evaluate_required_checks(
                view.get("statusCheckRollup"), required, head=head, observed_head=observed
            )
            state.required_checks = CheckObservation(
                head=head,
                observed_head=observed if isinstance(observed, str) else None,
                result=result,
            )
            save_register(work_dir, state)
        if result.state == "success":
            return
        remaining = deadline - time.monotonic()
        if result.state != "waiting" or remaining <= 0:
            detail = ", ".join(
                f"{check.name}={check.state} ({', '.join(str(value) for value in check.observed)})"
                for check in result.checks
                if check.state != "success"
            )
            detail = detail or "HEAD または応答形式を確認してください"
            raise StageFailed("verify", f"{head} の必須チェックを確認できません（{result.state}、{detail}）")
        time.sleep(min(CHECK_INTERVAL, remaining))


def _fast_forward(path: Path, state: RegisterState, gh: GhRunner, head: str) -> bool:
    endpoint = f"repos/{state.workspace_repo}/git/refs/heads/main"
    try:
        result = gh(
            ["api", "--method", "PATCH", endpoint, "--input", "-"],
            input_text=json.dumps({"sha": head, "force": False}),
        )
        if result.returncode == 0:
            if _object(_object(json.loads(result.stdout)).get("object")).get("sha") == head:
                return True
        elif re.search(r"\b422\b|fast[- ]forward", f"{result.stderr}\n{result.stdout}", flags=re.IGNORECASE):
            return False
    except ValueError, OSError, subprocess.TimeoutExpired:
        pass  # 更新した後に応答が失われた可能性がある。
    if remote_branch(path, MAIN_REF, stage="merge") != head:
        raise StageFailed("merge", "GitHub API の ref 更新の結果を main の先端から確認できません")
    return True


def _record_merge(path: Path, work_dir: Path, state: RegisterState, gh: GhRunner, pull: dict[str, object]) -> None:
    stage = "merge"
    head = _check_pr_head(state, pull)
    _check_merge_diff(path, state, gh, head)
    tip = remote_branch(path, MAIN_REF, stage=stage)
    if tip is None:
        raise StageFailed(stage, "マージ済み PR を確認しましたが、リモートの main がありません")
    _fetch_main(path, stage=stage)  # ls-remote の SHA を祖先関係の確認に使えるようにする。
    if not _is_ancestor(path, head, tip, stage=stage):
        raise StageFailed(stage, f"マージ済み PR の head {head} がリモートの main {tip} に含まれていません")
    required = _base_workspace(path, state, stage="verify").required_checks
    if required:
        _wait_required_checks(work_dir, state, gh, head, required)
    else:
        # 必須チェック導入前に取り込み済みの登録。ref を更新する経路ではこの証拠を使わない。
        old = state.verify
        if old is None or old.argv is not None or old.head != head or old.exit_code != 0:
            raise StageFailed("verify", "マージ済み PR と同じ SHA の旧検証の成功を確認できません")
    state.merged = head
    save_register(work_dir, state)


def _wait_for_merge(path: Path, work_dir: Path, state: RegisterState, gh: GhRunner) -> None:
    status = "不明"
    for attempt in range(5):
        if attempt:
            time.sleep(2)
        try:
            pull = _read_pull(gh, state)
        except StageFailed:
            status = "取得不可"
            continue
        if pull.get("merged") is True:
            _check_pr_target(state, pull)
            _record_merge(path, work_dir, state, gh, pull)
            return
        status = "open" if pull.get("state") == "open" else "closed または不明"
    try:
        tip = remote_branch(path, MAIN_REF, stage="merge") or "なし"
    except StageFailed:
        tip = "取得不可"
    raise StageFailed("merge", f"PR のマージ済み表示を確認できません（状態: {status}、main: {tip}）")


def _integrate(root: Path, work_dir: Path, state: RegisterState, gh: GhRunner, source_head: str) -> None:
    path = Path(state.worktree)
    remaining = SYNC_LIMIT

    def consume_sync_attempt() -> None:
        nonlocal remaining
        if remaining == 0:
            raise StageFailed("sync", "origin/main の取り込みと fast-forward の再試行の上限に達しました")
        remaining -= 1

    retrying = False
    while True:
        with _stage("merge"):
            pull = _read_pull(gh, state)
            if _check_pr_target(state, pull):
                _record_merge(root, work_dir, state, gh, pull)
                return
            head = state.heads[-1]
            if state.pushed is None or _object(pull.get("head")).get("sha") not in (state.pushed, head):
                raise StageFailed("merge", "PR の head が push または登録の記録と一致しません")
        with _stage("sync"):
            latest = _fetch_main(path, stage="sync")
            needs_sync = latest != state.base and not _is_ancestor(path, head, latest, stage="sync")
            if needs_sync:
                if not retrying:
                    consume_sync_attempt()
                _sync_base(root, work_dir, state, latest)
        if needs_sync:
            with _stage("commit"):
                _validate_diff(state)
        with _stage("verify"):
            verify(root, work_dir, state)
        with _stage("merge"):
            # 再検証の間に手でマージされた場合は feature branch を作り直さない。
            pull = _read_pull(gh, state)
            if _check_pr_target(state, pull):
                _record_merge(root, work_dir, state, gh, pull)
                return
        unpublished = state.pushed != state.heads[-1]
        with _stage("push"):
            push(work_dir, state)
        if unpublished:
            retrying = False
            continue
        with _stage("merge"):
            head = _check_pr_head(state, pull)
            if latest != state.base:
                # 更新の応答を失った、または前回は GitHub の表示が追いつかなかった。
                _wait_for_merge(path, work_dir, state, gh)
                return
            _check_merge_diff(path, state, gh, head)
            required = _base_workspace(path, state, stage="verify").required_checks or []
            _wait_required_checks(work_dir, state, gh, head, required)
            repo_url = f"https://github.com/{state.inputs.repo}.git"
            if _remote_ref(path, repo_url, MAIN_REF, stage="merge", env=credential_env(os.environ)) != source_head:
                raise StageFailed("merge", "新しいリポジトリの main が repo-create で push した SHA と一致しません")
            pull = _read_pull(gh, state)
            if _check_pr_target(state, pull):
                _record_merge(root, work_dir, state, gh, pull)
                return
            _check_pr_head(state, pull)
            if remote_branch(path, MAIN_REF, stage="merge") == latest and _fast_forward(path, state, gh, head):
                _wait_for_merge(path, work_dir, state, gh)
                return
        consume_sync_attempt()
        retrying = True


def _check_synced_content(path: Path, state: RegisterState, previous_base: str, previous_head: str) -> None:
    # D13 の検査をやり直さずに push できるのは、登録で追加した内容が同じ場合だけ。
    stage = "commit"

    def additions(base: str, head: str) -> Counter[str]:
        before = git(path, "show", f"{base}:{REGISTRY_PATH}", stage=stage).splitlines()
        after = git(path, "show", f"{head}:{REGISTRY_PATH}", stage=stage).splitlines()
        return Counter(after) - Counter(before)

    base, head = state.base, state.heads[-1]
    assert base is not None
    rules = _rules_path(state.inputs)
    if additions(base, head) != additions(previous_base, previous_head) or git(
        path, "ls-tree", previous_head, "--", rules, stage=stage
    ) != git(path, "ls-tree", head, "--", rules, stage=stage):
        raise StageFailed(stage, "取り込みで秘密検査済みの登録内容が変わりました")


def _warn(state: RegisterState, message: str) -> None:
    if message not in state.warnings:
        state.warnings.append(message)


def _update_main(root: Path, state: RegisterState) -> None:
    stage = "update-main"
    merged = state.merged
    if merged is None or not SHA.fullmatch(merged):
        raise StageFailed(stage, "マージ済み SHA の記録が不正です")
    repo = repo_from_url(origin_url(root))
    if main_worktree(root) != root or toplevel(root) != root or not _same_repo(repo, state.workspace_repo):
        raise StageFailed(stage, "更新先が記録したワークスペースの main worktree ではありません")

    head = git(root, "rev-parse", "HEAD", stage=stage).strip()
    origin_main = state.origin_main
    # 更新が済んでいれば checkout は繰り返さないが、再開時も実際の HEAD と対象ファイルを照合する。
    if head != state.main_head or origin_main != head:
        origin_main = _fetch_main(root, stage=stage)
        if not _is_ancestor(root, merged, origin_main, stage=stage):
            raise StageFailed(stage, f"origin/main {origin_main} にマージ済み SHA {merged} が含まれていません")
        if head != origin_main:
            if not _is_ancestor(root, head, origin_main, stage=stage):
                raise StageFailed(
                    stage, f"main worktree の HEAD {head} は origin/main {origin_main} の祖先ではありません"
                )
            before = git(root, "status", "--short", stage=stage)
            result = _git_result(root, "checkout", "--no-recurse-submodules", "--detach", origin_main)
            after_head = git(root, "rev-parse", "HEAD", stage=stage).strip()
            if result.returncode:
                after_status = git(root, "status", "--short", stage=stage)
                if after_head != head or after_status != before:
                    change = "HEAD または作業ツリーの状態が変わりました"
                else:
                    change = "HEAD と git status の結果は変わっていません"
                paths = [
                    line.strip()
                    for line in result.stderr.decode("utf-8", errors="replace").splitlines()
                    if line.startswith("\t")
                ]
                conflicts = "\n衝突パス:\n" + "\n".join(paths) if paths else ""
                raise StageFailed(
                    stage, f"checkout に失敗しました（終了コード {result.returncode}）。{change}{conflicts}"
                )
            head = after_head
        if head != origin_main:
            raise StageFailed(stage, "更新後の HEAD が fetch した origin/main と一致しません")
    if not _is_ancestor(root, merged, head, stage=stage):
        raise StageFailed(stage, f"更新後の HEAD {head} にマージ済み SHA {merged} が含まれていません")
    if git(root, "status", "--porcelain", "--", REGISTRY_PATH, _rules_path(state.inputs), stage=stage):
        raise StageFailed(stage, "main worktree の一覧または規則ファイルに未コミットの変更があります")
    if (root / REGISTRY_PATH).is_symlink():
        raise StageFailed(stage, "main worktree の一覧にシンボリックリンクは使えません")
    pending = git(root, "status", "--short", stage=stage).rstrip()
    if pending:
        _warn(state, f"main worktree に引き継いだ未コミットの変更があります:\n{pending}")
    state.main_head = head
    state.origin_main = origin_main


def _workspace_command(root: Path, stage: str, command: str, target: str) -> object:
    # cwd と一覧は main worktree、Python のコードは helper の checkout を使う。
    env = credential_env(os.environ)
    env.update(PYTHONPATH=str(ROOT), PYTHONSAFEPATH="1")
    result = subprocess.run(
        [sys.executable, "-m", "tools.workspace", "--registry", str(root / REGISTRY_PATH), command, target],
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=1800,
    )
    if result.returncode:
        raise StageFailed(stage, f"workspace {command} {target} が失敗しました（終了コード {result.returncode}）")
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise StageFailed(stage, f"workspace {command} の出力を JSON として読めません") from exc


def _prepare(root: Path, clone: Path, inputs: Inputs) -> None:
    stage = "prepare"
    # マージ後に main がさらに進んでいた場合も、別の clone や setup には進まない。
    entry = load_registry(root / REGISTRY_PATH).find_name(inputs.name)
    if (
        entry is None
        or entry.kind != "project"
        or entry.repo != inputs.repo
        or entry.path != clone
        or entry.setup
        or entry.upstream is not None
    ):
        raise StageFailed(stage, "準備する登録先・clone のパス・setup または upstream が予定と一致しません")
    payload = _workspace_command(root, stage, "prepare", inputs.name)
    items = cast("list[object]", payload) if isinstance(payload, list) else []
    outcome = _object(items[0]) if len(items) == 1 else {}
    if outcome.get("name") != inputs.name or outcome.get("path") != str(clone):
        raise StageFailed(stage, "prepare の結果が予定した登録先の 1 件と一致しません")
    if outcome.get("state") not in ("cloned", "present"):
        raise StageFailed(stage, "prepare の結果が cloned または present ではありません")


def _same_repo(value: object, expected: str) -> bool:
    return isinstance(value, str) and value.casefold() == expected.casefold()


def _connect(root: Path, clone: Path, state: RegisterState, checks: dict[str, object]) -> None:
    stage = "connect"
    inputs = state.inputs
    registry_path = root / REGISTRY_PATH

    def record(key: str, cwd: Path, **details: object) -> None:
        checks[key] = {"cwd": str(cwd), "registry": str(registry_path), **details}

    shown = _object(_workspace_command(root, stage, "show", inputs.name))
    rules = root / _rules_path(inputs)
    if (
        shown.get("kind") != "project"
        or shown.get("name") != inputs.name
        or shown.get("repo") != inputs.repo
        or shown.get("path") != str(clone)
        or shown.get("verify") != inputs.verify
        or shown.get("ci_required") is not False
        or shown.get("release") is not inputs.release
        or shown.get("auto_prepare") is not False
        or shown.get("cloned") is not True
        or shown.get("rules") != str(rules)
        or not rules.is_file()
    ):
        raise StageFailed(stage, "show の結果が予定した登録先と一致しないか、規則ファイルがありません")
    record("show", root, result=shown)

    def check_which(key: str, checkout: Path, *, verify: bool = False) -> None:
        located = _object(_workspace_command(root, stage, "which", str(checkout)))
        if (
            not _same_repo(located.get("repo"), inputs.repo)
            or located.get("checkout") != str(checkout)
            or (verify and located.get("verify") != inputs.verify)
        ):
            raise StageFailed(stage, f"which の結果が予定した登録先または作業場所と一致しません: {checkout}")
        record(key, root, result=located)

    if clone.resolve() != clone:
        raise StageFailed(stage, f"clone のパスにシンボリックリンクは使えません: {clone}")
    check_which("which_clone", clone)
    registry = load_registry(registry_path)
    resolver = _load_module("resolve_issue", ROOT / ".agents/skills/issue-to-pr/scripts/resolve_issue.py")
    resolve_target = cast("Callable[[str, Registry, Path], tuple[Entry, int]]", resolver.resolve_target)

    def check_issue(key: str, cwd: Path, argument: str) -> None:
        try:
            entry, number = resolve_target(argument, registry, cwd)
        except ValueError as exc:
            raise StageFailed(stage, f"Issue の参照を解決できません: {argument}（{cwd}）") from exc
        if not _same_repo(entry.repo, inputs.repo) or number != 1:
            raise StageFailed(stage, f"Issue の参照が予定した登録先または番号と一致しません: {argument}（{cwd}）")
        record(key, cwd, argument=argument, repo=entry.repo, number=number)

    check_issue("issue_name", root, f"{inputs.name}#1")
    check_issue("issue_repo", root, f"{inputs.repo}#1")
    check_issue("issue_url", root, f"https://github.com/{inputs.repo}/issues/1")
    check_issue("issue_clone", clone, "#1")

    _fetch_main(clone, stage=stage, env=credential_env(os.environ))
    parent = root / ".claude/worktrees"
    if parent.resolve() != parent:
        raise StageFailed(stage, "確認用 worktree の親パスにシンボリックリンクは使えません")
    parent.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=f"{inputs.name}-register-check-", dir=parent))
    added = False
    try:
        git(clone, "worktree", "add", "--detach", str(path), ORIGIN_MAIN, stage=stage)
        added = True
        check_which("which_worktree", path, verify=True)
        check_issue("issue_worktree", path, "#1")
        if inputs.verify.startswith("./"):
            executable = (path / shlex.split(inputs.verify)[0]).resolve()
            if not executable.is_relative_to(path) or not executable.is_file() or not os.access(executable, os.X_OK):
                raise StageFailed(stage, "verify の先頭のファイルが確認用 worktree 内にないか、実行できません")
        record("verify", path, command=inputs.verify, executed=False)
    finally:
        if added or path.exists():
            try:
                git(clone, "worktree", "remove", str(path), stage=stage)
            except StageFailed:
                _warn(state, f"確認用 worktree を外せませんでした: {path}")


def _complete_result(root: Path, work_dir: Path, state: RegisterState) -> tuple[int, dict[str, object]]:
    if None in (state.pr, state.merged, state.main_head, state.prepared, state.checks):
        raise StageFailed("complete", "登録の完了に必要な記録がありません")
    assert state.pr is not None
    return 0, {
        "status": "completed",
        "repo": state.inputs.repo,
        "name": state.inputs.name,
        "pr_url": state.pr.url,
        "main_head": state.main_head,
        "merged": state.merged,
        "clone": state.prepared,
        "checks": state.checks,
        "verify_command": state.inputs.verify,
        # 登録した clone の origin/main から後続作業で作る worktree のパスの形を示す。
        "verify_cwd": str(root / ".claude/worktrees" / f"{state.inputs.name}-<topic>"),
        "registration_worktree": state.worktree,
        "state": str(work_dir / "register.json"),
        "warnings": state.warnings,
    }


def _after_merge(root: Path, work_dir: Path, state: RegisterState) -> tuple[int, dict[str, object]]:
    with _stage("update-main"):
        _update_main(root, state)
        save_register(work_dir, state)
    clone = root / "projects" / state.inputs.name
    with _stage("prepare"):
        if state.prepared is None:
            if clone.resolve() != clone:
                raise StageFailed("prepare", f"clone のパスにシンボリックリンクは使えません: {clone}")
            _prepare(root, clone, state.inputs)
            state.prepared = str(clone)
            save_register(work_dir, state)
        elif state.prepared != str(clone):
            raise StageFailed("prepare", "clone のパスが準備の記録と一致しません")
    with _stage("connect"):
        checks: dict[str, object] = {}
        state.checks = checks
        try:
            _connect(root, clone, state, checks)
        finally:
            save_register(work_dir, state)
    with _stage("complete"):
        result = _complete_result(root, work_dir, state)
        state.completed_at = datetime.now(UTC).isoformat()
        save_register(work_dir, state)
        return result


def _merge_registration(
    root: Path, work_dir: Path, state: RegisterState, runner: GhRunner, html_url: str, source_head: str, *, new: bool
) -> None:
    if state.pr is not None:
        with _stage("merge"):
            pull = _read_pull(runner, state)
            if _check_pr_target(state, pull):
                _record_merge(root, work_dir, state, runner, pull)
                return
    with _stage("prepare-branch"):
        _prepare_branch(root, work_dir, state, new=new)
    with _stage("commit"):
        if not state.heads:
            _commit(root, work_dir, state, html_url)
        _validate_diff(state)
    with _stage("scan"):
        _scan(work_dir, state)
    if state.pr is None:
        with _stage("verify"):
            record = verify(root, work_dir, state)
        with _stage("push"):
            push(work_dir, state)
        with _stage("pr"):
            _publish_pr(work_dir, state, runner, record)
    _integrate(root, work_dir, state, runner, source_head)


class _Args(argparse.Namespace):
    work_dir: Path
    project_name: str | None
    release: bool


def execute(
    argv: Sequence[str], *, gh: GhRunner | None = None, workspace_root: Path | None = None
) -> tuple[int, dict[str, object]]:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--project-name")
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args(argv, namespace=_Args())
    work_dir = args.work_dir.absolute()
    if work_dir.is_symlink() or not work_dir.is_dir():
        return 2, {"status": "rejected", "reason": "repo-create の作業領域を実ディレクトリで指定してください"}
    work_dir = work_dir.resolve()
    retry = shlex.join(
        [
            "uv",
            "run",
            "--project",
            str(ROOT / "tools/devenv"),
            "--locked",
            "python",
            str(Path(__file__).resolve()),
            "--work-dir",
            str(work_dir),
            *([] if args.project_name is None else [f"--project-name={args.project_name}"]),
            *(["--release"] if args.release else []),
        ]
    )
    runner: GhRunner = _run_gh if gh is None else gh
    state: RegisterState | None = None
    try:
        with _stage("check"):
            state = _load_register(work_dir)
            new = state is None
            post_merge = state is not None and (state.merged is not None or state.completed_at is not None)
            inputs, repo_id, html_url, source_head = _load_source(
                work_dir, args.project_name, args.release, None if post_merge else runner
            )
            root = (main_worktree(ROOT) if workspace_root is None else workspace_root).resolve()
            branch = BRANCH_PREFIX + inputs.name
            path = root / ".claude/worktrees" / f"repo-register-{inputs.name}"
            source_state = str(work_dir / "state.json")
            if state is not None and (
                state.inputs != inputs
                or state.source_state != source_state
                or state.repo_id != repo_id
                or state.branch != branch
                or state.worktree != str(path)
            ):
                raise Rejected("今回の入力または作業場所が登録の記録と一致しません")
            if state is not None and state.completed_at is not None:
                return _complete_result(root, work_dir, state)
            if not post_merge:
                located = which(load_registry(root / REGISTRY_PATH), root)
                if located.entry.kind != "workspace" or located.checkout != root or main_worktree(root) != root:
                    raise StageFailed("check", "ワークスペースの main worktree を確認できません")
                if state is None:
                    state = RegisterState(
                        inputs=inputs,
                        source_state=source_state,
                        repo_id=repo_id,
                        workspace_repo=located.entry.repo,
                        branch=branch,
                        worktree=str(path),
                    )
                elif state.workspace_repo != located.entry.repo:
                    raise Rejected("今回のワークスペースが登録の記録と一致しません")
                if not state.heads:
                    _check_open_pulls(runner, state.workspace_repo, state.branch)
        assert state is not None
        if not post_merge:
            _merge_registration(root, work_dir, state, runner, html_url, source_head, new=new)
        return _after_merge(root, work_dir, state)
    except Rejected as exc:
        return 2, {"status": "rejected", "reason": str(exc)}
    except StageFailed as exc:
        result: dict[str, object] = {
            "status": "failed",
            "stage": exc.stage,
            "reason": exc.reason,
            "state": str(work_dir / "register.json"),
            "work_dir": str(work_dir),
            "next": retry,
        }
        pr_url = exc.pr_url or (state.pr.url if state is not None and state.pr is not None else None)
        if pr_url is not None:
            result["pr_url"] = pr_url
        if state is not None and state.warnings:
            result["warnings"] = state.warnings
        return 1, result


def main(argv: Sequence[str] | None = None) -> int:
    code, result = execute(sys.argv[1:] if argv is None else argv)
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
