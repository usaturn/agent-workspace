"""repo-create の記録から、projects.toml に新規登録を追加する PR を作る。"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Generator, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import WorkspaceError, load_registry, which  # noqa: E402
from tools.workspace.git import main_worktree  # noqa: E402
from tools.workspace.registry import NAME_PATTERN, ProjectSection, parse_registry  # noqa: E402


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
FORMAL_CHECK = "verify-devenv.sh"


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


class PrRecord(BaseModel):
    number: int
    url: str
    body_verify_passed: bool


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
    pushed: str | None = None
    pr: PrRecord | None = None
    verify_comment: str | None = None
    merged: str | None = None
    main_head: str | None = None
    prepared: str | None = None
    checks: dict[str, object] | None = None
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


def _git_result(cwd: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=300,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def git(cwd: Path, *args: str, stage: str) -> str:
    with _stage(stage, f"git {args[0]}"):
        result = _git_result(cwd, *args)
        if result.returncode:
            raise StageFailed(stage, f"git {args[0]} が失敗しました（終了コード {result.returncode}）")
        return result.stdout.decode("utf-8")


def _load_source(work_dir: Path, project_name: str | None, release: bool, gh: GhRunner) -> tuple[Inputs, int, str]:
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
        if has_branch or has_path:
            raise StageFailed(stage, "記録にない同名の branch または worktree が既にあります")
        git(root, "fetch", "--no-tags", "origin", "main", stage=stage)
        state.base = git(root, "rev-parse", "--verify", "refs/remotes/origin/main", stage=stage).strip()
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
    if len(state.heads) == 1:
        expected = (base_text if base_text.endswith("\n") else base_text + "\n") + registry_section(state.inputs)
        if head_text != expected or git(path, "rev-parse", f"{head}^", stage=stage).strip() != base:
            raise StageFailed(stage, "登録の commit が記録した取り込み先への追記ではありません")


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


def verify(root: Path, work_dir: Path, state: RegisterState) -> VerifyRecord:
    stage = "verify"
    path = Path(state.worktree)
    head = state.heads[-1]
    _working_root(root, state, stage=stage)
    if git(path, "rev-parse", "HEAD", stage=stage).strip() != head or not _clean(path, stage):
        raise StageFailed(stage, "検証前の HEAD または作業ツリーが記録と一致しません")
    if state.verify is not None and state.verify.head == head and state.verify.exit_code == 0:
        return state.verify
    log = work_dir / f"register-verify-{head[:12]}.log"
    base = parse_registry(git(path, "show", f"{state.base}:{REGISTRY_PATH}", stage=stage))
    if base.workspace.repo != state.workspace_repo:
        raise StageFailed(stage, "取り込み先のワークスペースのリポジトリが記録と一致しません")
    with log.open("wb") as output:
        try:
            command = shlex.split(base.workspace.verify)
            if not command:
                raise ValueError("empty argv")
            exit_code = subprocess.run(
                command,
                cwd=path,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=3600,
            ).returncode
        except subprocess.TimeoutExpired:
            output.write("\n検証が制限時間を超えました\n".encode())
            exit_code = 124
        except OSError, ValueError:
            output.write("\n検証コマンドを実行できませんでした\n".encode())
            exit_code = 1
        if not _clean(path, stage) or git(path, "rev-parse", "HEAD", stage=stage).strip() != head:
            output.write("\n検証後に作業ツリーまたは HEAD が変わりました\n".encode())
            exit_code = exit_code or 1
    record = VerifyRecord(head=head, exit_code=exit_code, log=str(log), finished_at=datetime.now(UTC).isoformat())
    state.verify = record
    save_register(work_dir, state)
    return record


def remote_branch(path: Path, ref: str, *, stage: str) -> str | None:
    data = git(path, "ls-remote", "origin", ref, stage=stage).strip()
    if not data:
        return None
    sha, sep, name = data.partition("\t")
    if not sep or name != ref or not SHA.fullmatch(sha):
        raise StageFailed(stage, "リモートの branch の応答が不正です")
    return sha


def push(work_dir: Path, state: RegisterState) -> None:
    stage = "push"
    path = Path(state.worktree)
    head = state.heads[-1]
    if not state.scanned or state.verify is None or state.verify.head != head:
        raise StageFailed(stage, "push する commit の秘密検査または検証の記録がありません")
    fetch_url = git(path, "remote", "get-url", "--all", "origin", stage=stage)
    push_url = git(path, "remote", "get-url", "--push", "--all", "origin", stage=stage)
    if fetch_url != push_url or len(fetch_url.splitlines()) != 1:
        raise StageFailed(stage, "origin の fetch 先と push 先が同じリポジトリではありません")
    ref = f"refs/heads/{state.branch}"
    remote = remote_branch(path, ref, stage=stage)
    if remote != head:
        previous = state.heads[-2] if len(state.heads) > 1 else None
        if remote not in {None, previous}:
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


def _pr_check(check_id: str, kind: str, target: str, head: str, *, passed: bool, evidence: str) -> dict[str, object]:
    return {
        "id": check_id,
        "kind": kind,
        "target": target,
        "issues": [],
        "status": "passed" if passed else "failed",
        "result": "合格" if passed else "不合格",
        "evidence": evidence,
        "head": head,
        "head_unknown_reason": None,
        "reason": None,
        "next_step": None,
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


def _render_pr(work_dir: Path, state: RegisterState, title: str, record: VerifyRecord) -> str:
    directory = work_dir / "register-pr"
    directory.mkdir(exist_ok=True)
    input_path, body_path = directory / "input.json", directory / "body.md"
    head = record.head
    passed = record.exit_code == 0
    evidence = f"ログ: {record.log}（終了コード {record.exit_code}）"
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
                passed=True,
                evidence="一覧の新規 1 節と規則ファイル 1 件を確認しました。",
            ),
            _pr_check(FORMAL_CHECK, "formal", "verify-devenv.sh", head, passed=passed, evidence=evidence),
            _pr_check(
                "gitleaks",
                "other",
                "登録内容の秘密検査",
                head,
                passed=True,
                evidence="追加した節と規則ファイルを Gitleaks の既定の規則で検査しました。",
            ),
        ],
        "remaining": []
        if passed
        else [
            {
                "description": "ワークスペースの検証を通す",
                "reason": "検証が失敗しました。",
                "next_step": "ログを確認し、同じ入力で再実行してください。",
                "evidence": evidence,
                "head": head,
                "tracking": None,
            }
        ],
        "details": (
            f"repo-create の記録: {state.source_state}\n種類: {state.inputs.kind}\n"
            f"公開範囲: {state.inputs.visibility}\nrelease: {str(state.inputs.release).lower()}"
        ),
    }
    input_path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _pr_format("render", "--input", str(input_path), "--output", str(body_path))
    _pr_format("check", "--body", str(body_path), "--head", head, "--title", title)
    return body_path.read_text(encoding="utf-8")


def _recovered_body_passed(work_dir: Path, pull: dict[str, object], title: str, record: VerifyRecord) -> bool:
    # 応答を失ったときも、再実行時の検証結果を既存の本文に書いたことにはしない。
    path = work_dir / "register-pr/body.md"
    try:
        if pull.get("body") != path.read_text(encoding="utf-8"):
            return False
        result = _pr_format("check", "--body", str(path), "--head", record.head, "--title", title)
        checks = _objects(_object(json.loads(result)).get("checks"), "pr")
        return any(
            item.get("id") == FORMAL_CHECK and item.get("status") == "passed" and item.get("freshness") == "current"
            for item in checks
        )
    except OSError, ValueError, StageFailed:
        return False


def _pr_identity(state: RegisterState, pull: dict[str, object]) -> tuple[int, str]:
    number, url = pull.get("number"), pull.get("html_url")
    if (
        type(number) is not int
        or number < 1
        or not isinstance(url, str)
        or url.casefold() != f"https://github.com/{state.workspace_repo}/pull/{number}".casefold()
    ):
        raise StageFailed("pr", "作成した PR の番号または URL が不正です")
    return number, url


def _publish_pr(work_dir: Path, state: RegisterState, gh: GhRunner, record: VerifyRecord) -> PrRecord:
    title = f"projects.toml に {state.inputs.repo} を登録する"
    pull = _find_pr(gh, state)
    if pull is None:
        if state.pr is not None:
            raise StageFailed("pr", "記録した PR が見つかりません")
        body = _render_pr(work_dir, state, title, record)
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
            body_passed = record.exit_code == 0
        except StageFailed:
            pull = _find_pr(gh, state)
            if pull is None:
                raise
            body_passed = _recovered_body_passed(work_dir, pull, title, record)
    else:
        body_passed = _recovered_body_passed(work_dir, pull, title, record)
    number, url = _pr_identity(state, pull)
    if state.pr is not None:
        if (state.pr.number, state.pr.url) != (number, url):
            raise StageFailed("pr", "記録した PR と一致しません")
        return state.pr
    state.pr = PrRecord(number=number, url=url, body_verify_passed=body_passed)
    save_register(work_dir, state)
    return state.pr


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
    runner: GhRunner = create_repo._run_gh if gh is None else gh
    state: RegisterState | None = None
    try:
        with _stage("check"):
            inputs, repo_id, html_url = _load_source(work_dir, args.project_name, args.release, runner)
            root = (main_worktree(ROOT) if workspace_root is None else workspace_root).resolve()
            located = which(load_registry(root / REGISTRY_PATH), root)
            if located.entry.kind != "workspace" or located.checkout != root or main_worktree(root) != root:
                raise StageFailed("check", "ワークスペースの main worktree を確認できません")
            branch = BRANCH_PREFIX + inputs.name
            path = root / ".claude/worktrees" / f"repo-register-{inputs.name}"
            planned = RegisterState(
                inputs=inputs,
                source_state=str(work_dir / "state.json"),
                repo_id=repo_id,
                workspace_repo=located.entry.repo,
                branch=branch,
                worktree=str(path),
            )
            state = _load_register(work_dir)
            new = state is None
            if state is None:
                state = planned
            elif any(
                getattr(state, key) != getattr(planned, key)
                for key in (
                    "inputs",
                    "source_state",
                    "repo_id",
                    "workspace_repo",
                    "branch",
                    "worktree",
                )
            ):
                raise Rejected("今回の入力または作業場所が登録の記録と一致しません")
            if not state.heads:
                _check_open_pulls(runner, state.workspace_repo, state.branch)
        with _stage("prepare-branch"):
            _prepare_branch(root, work_dir, state, new=new)
        with _stage("commit"):
            if not state.heads:
                _commit(root, work_dir, state, html_url)
            _validate_diff(state)
        with _stage("scan"):
            _scan(work_dir, state)
        with _stage("verify"):
            record = verify(root, work_dir, state)
        with _stage("push"):
            push(work_dir, state)
        with _stage("pr"):
            pr = _publish_pr(work_dir, state, runner, record)
        if record.exit_code != 0:
            raise StageFailed(
                "verify", f"検証が失敗しました（終了コード {record.exit_code}）: {record.log}", pr_url=pr.url
            )
        raise StageFailed("pr", "マージの段階はまだありません", pr_url=pr.url)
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
        return 1, result


def main(argv: Sequence[str] | None = None) -> int:
    code, result = execute(sys.argv[1:] if argv is None else argv)
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
