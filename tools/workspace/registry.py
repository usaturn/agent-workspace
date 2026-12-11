"""projects.toml（ワークスペースが扱うリポジトリの一覧）のモデルと読み込み。"""

import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator

from tools.workspace.errors import WorkspaceError
from tools.workspace.git import main_worktree

DEFAULT_REGISTRY = Path(__file__).resolve().parents[2] / "projects.toml"
REPO_PATTERN = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?/[A-Za-z0-9._-]+"
NAME_PATTERN = r"[a-z0-9][a-z0-9-]*"

RepoSlug = Annotated[str, StringConstraints(pattern=rf"^{REPO_PATTERN}$")]
ProjectName = Annotated[str, StringConstraints(pattern=rf"^{NAME_PATTERN}$")]
SetupArgv = Annotated[list[Annotated[str, StringConstraints(min_length=1)]], Field(min_length=1)]
# PR のチェック一覧に出る名前（check run の name、commit status の context）。前後の空白・空白だけを拒否する
CheckName = Annotated[str, StringConstraints(pattern=r"^\S(?:.*\S)?$")]
RequiredChecks = Annotated[list[CheckName], Field(min_length=1)]
LocalVerify = Annotated[str, StringConstraints(min_length=1)]


def _check_required(required: list[str] | None, local_verify: str | None, ci_required: bool) -> None:
    """required_checks と local_verify の組み合わせを検査する。"""
    if required is None:
        if local_verify is not None:
            raise ValueError("local_verify は required_checks があるときだけ書ける")
        return
    # 照合は完全一致だが、登録時は大文字と小文字だけ違う名前も重複とみなす
    folded = [name.casefold() for name in required]
    if len(set(folded)) != len(folded):
        raise ValueError("required_checks の名前が重複している（大文字と小文字は区別しない）")
    if not ci_required:
        raise ValueError("required_checks を書いた登録は ci_required = true にする")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class WorkspaceSection(_Strict):
    repo: RepoSlug
    verify: str = Field(min_length=1)
    ci_required: bool = True
    # マージ前に成功を求めるチェックの名前。書いた登録は、ローカルの全件検証の成功記録の代わりにこれを求める
    required_checks: RequiredChecks | None = None
    # CI に移していない工程だけを実行するコマンド。required_checks があるときだけ書ける
    local_verify: LocalVerify | None = None

    @model_validator(mode="after")
    def _required_checks(self) -> Self:
        _check_required(self.required_checks, self.local_verify, self.ci_required)
        return self


class ProjectSection(_Strict):
    repo: RepoSlug
    # 上流（fork 元）のリポジトリ。1 件だけ。prepare が clone に upstream という remote を用意して fetch する
    upstream: RepoSlug | None = None
    path: str | None = None
    verify: str = Field(min_length=1)
    ci_required: bool = True
    release: bool = False
    # false なら、引数なしの prepare（Dev Container の作成時）はこの登録を準備しない。prepare <name> では準備する
    auto_prepare: bool = True
    # Dev Container の作成時（python -m tools.workspace prepare）に、clone の root で順に実行する argv
    setup: list[SetupArgv] = Field(default_factory=list[list[str]])
    # マージ前に成功を求めるチェックの名前。書いた登録は、ローカルの全件検証の成功記録の代わりにこれを求める
    required_checks: RequiredChecks | None = None
    # CI に移していない工程だけを実行するコマンド。required_checks があるときだけ書ける
    local_verify: LocalVerify | None = None

    @field_validator("path")
    @classmethod
    def _normalized_relative(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if PurePosixPath(value).is_absolute() or any(part in {"", ".", ".."} for part in value.split("/")):
            raise ValueError("path はワークスペースの root からの、正規化した相対パスにする")
        return value

    @model_validator(mode="after")
    def _upstream_is_another_repo(self) -> Self:
        if self.upstream is not None and self.upstream.casefold() == self.repo.casefold():
            raise ValueError("upstream が repo と同じ（大文字と小文字は区別しない）")
        return self

    @model_validator(mode="after")
    def _required_checks(self) -> Self:
        _check_required(self.required_checks, self.local_verify, self.ci_required)
        return self


def workspace_name(repo: str) -> str:
    return repo.split("/", 1)[1]


class RegistryFile(_Strict):
    schema_version: Literal[1]
    workspace: WorkspaceSection
    projects: dict[ProjectName, ProjectSection] = Field(default_factory=dict[str, ProjectSection])

    @model_validator(mode="after")
    def _unique(self) -> Self:
        repos = [self.workspace.repo.casefold(), *(p.repo.casefold() for p in self.projects.values())]
        if len(set(repos)) != len(repos):
            raise ValueError("repo が重複している（大文字と小文字は区別しない）")
        paths = [p.path or f"projects/{name}" for name, p in self.projects.items()]
        if len(set(paths)) != len(paths):
            raise ValueError("path が重複している")
        if workspace_name(self.workspace.repo) in self.projects:
            raise ValueError("プロジェクトの名前が、ワークスペースの名前と重複している")
        return self


@dataclass(frozen=True, slots=True)
class Entry:
    kind: Literal["workspace", "project"]
    name: str
    repo: str
    path: Path
    verify: str
    ci_required: bool
    release: bool
    rules: Path | None
    # prepare だけが使う。to_json（list・which・show の出力）には出さない
    setup: tuple[tuple[str, ...], ...] = ()
    upstream: str | None = None
    auto_prepare: bool = True
    required_checks: tuple[str, ...] = ()
    local_verify: str | None = None

    def to_json(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "name": self.name,
            "repo": self.repo,
            "path": str(self.path),
            "verify": self.verify,
            "ci_required": self.ci_required,
            "release": self.release,
            "rules": None if self.rules is None else str(self.rules),
            "upstream": self.upstream,
            "auto_prepare": self.auto_prepare,
            "required_checks": list(self.required_checks),
            "local_verify": self.local_verify,
            # path に Git の checkout があるか。origin の一致と setup の完了は確かめない
            "cloned": (self.path / ".git").exists(),
        }


@dataclass(frozen=True, slots=True)
class Registry:
    source: Path
    entries: tuple[Entry, ...]

    def find_repo(self, repo: str) -> Entry | None:
        key = repo.casefold()
        return next((entry for entry in self.entries if entry.repo.casefold() == key), None)

    def find_name(self, name: str) -> Entry | None:
        return next((entry for entry in self.entries if entry.name == name), None)

    def ci_required(self, repo: str) -> bool:
        """一覧に無いリポジトリは CI を必須として扱う。"""
        entry = self.find_repo(repo)
        return True if entry is None else entry.ci_required

    def required_checks(self, repo: str) -> tuple[str, ...]:
        """一覧に無いリポジトリ・書いていない登録は空。"""
        entry = self.find_repo(repo)
        return () if entry is None else entry.required_checks

    def local_verify(self, repo: str) -> str | None:
        entry = self.find_repo(repo)
        return None if entry is None else entry.local_verify


def parse_registry(text: str) -> RegistryFile:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise WorkspaceError(f"projects.toml を TOML として読めない: {exc}") from exc
    try:
        return RegistryFile.model_validate(data)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
        )
        raise WorkspaceError(f"projects.toml の内容が不正: {details}") from exc


def load_registry(path: Path | None = None) -> Registry:
    """一覧を読み、clone の場所は一覧を含むリポジトリの main worktree、規則ファイルは一覧の隣を基準に決める。"""
    source = (DEFAULT_REGISTRY if path is None else path).resolve()
    try:
        text = source.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise WorkspaceError(f"projects.toml を UTF-8 として読めない: {source}") from exc
    except OSError as exc:
        raise WorkspaceError(f"projects.toml を読めない: {source}") from exc
    parsed = parse_registry(text)
    main_root = main_worktree(source.parent)
    rules_dir = source.parent / ".agents" / "projects"
    workspace = parsed.workspace
    entries = [
        Entry(
            "workspace",
            workspace_name(workspace.repo),
            workspace.repo,
            main_root,
            workspace.verify,
            workspace.ci_required,
            False,
            None,
            required_checks=tuple(workspace.required_checks or ()),
            local_verify=workspace.local_verify,
        )
    ]
    for name, project in parsed.projects.items():
        entries.append(
            Entry(
                "project",
                name,
                project.repo,
                main_root / (project.path or f"projects/{name}"),
                project.verify,
                project.ci_required,
                project.release,
                rules_dir / f"{name}.md",
                tuple(tuple(argv) for argv in project.setup),
                upstream=project.upstream,
                auto_prepare=project.auto_prepare,
                required_checks=tuple(project.required_checks or ()),
                local_verify=project.local_verify,
            )
        )
    return Registry(source, tuple(entries))
