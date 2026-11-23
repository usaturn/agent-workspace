"""issue-to-pr の base を解決し、前回の run と照合・再確認して作業 branch に結び付ける。

終了コード: 0 = 成功、1 = 想定された停止、2 = 入力の誤り、3 = ツールの失敗。
成功・停止・拒否の結果は stdout に 1 つの JSON で、理由は stderr に出す。
引数の usage エラーは stderr のみ。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import suppress
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TypedDict, Unpack, cast, get_args
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import Registry, WorkspaceError, load_registry  # noqa: E402
from tools.workspace.git import main_worktree, origin_url, repo_from_url  # noqa: E402
from tools.workspace.registry import REPO_PATTERN  # noqa: E402

UPSTREAM_PREFIX = "upstream:"
SHA_PATTERN = r"^[0-9a-f]{40}$"
FULL_SHA_PATTERN = r"^[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?$"
HEAD_PREFIX = "refs/heads/"
CLAIM_PREFIX = "agent-claims/"
OPEN_PR_LIMIT = 1000
FullSha = Annotated[str, Field(pattern=FULL_SHA_PATTERN)]
ATTEMPT_FILE = "issue-to-pr-attempt.json"
ATTEMPT_LOCK_PREFIX = "issue-to-pr-attempt: "
BINDING_REF = "issueToPrBaseRef"
BINDING_START = "issueToPrBaseStart"
Source = Literal["default", "option", "board"]


class _VersionedRecord(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    schema_version: Literal[1]

    @field_validator("schema_version", mode="before")
    @classmethod
    def schema_version_is_integer(cls, value: object) -> int:
        # Literal[1] は strict でも true と 1.0 を受け付ける。
        if type(value) is not int:
            raise ValueError("schema_version は整数でなければなりません")
        return value


def base_binding_ref(ref: str, repository: str | None) -> str:
    return ref if repository is None else f"{UPSTREAM_PREFIX}{repository}:{ref}"


class BaseInfo(_VersionedRecord):
    remote: Literal["origin", "upstream"]
    branch: str
    ref: str
    sha: str = Field(pattern=SHA_PATTERN)
    source: Source
    resolved_at: int
    repository: str | None = Field(default=None, pattern=rf"^{REPO_PATTERN}$")

    @model_validator(mode="after")
    def validate_base(self) -> Self:
        if self.ref != f"refs/heads/{self.branch}":
            raise ValueError("ref と branch が一致しません")
        if self.remote == "upstream" and self.repository is None:
            raise ValueError("upstream の base には repository が必要です")
        if self.remote == "origin" and self.repository is not None:
            raise ValueError("origin の base には repository を指定できません")
        return self

    @property
    def binding_ref(self) -> str:
        return base_binding_ref(self.ref, self.repository)


class AttemptMarker(_VersionedRecord):
    attempt_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class AttemptRecord(AttemptMarker):
    path: str
    branch: str
    ref: str
    sha: str = Field(pattern=SHA_PATTERN)


class _AdoptFacts(BaseModel):
    model_config = ConfigDict(strict=True)


class _FollowupIssue(_AdoptFacts):
    repo: str
    number: int
    is_board_child: bool


class _FollowupOwn(_AdoptFacts):
    claim_sha: FullSha | None


class _FollowupState(_AdoptFacts):
    issue: _FollowupIssue
    claim_sha: FullSha | None
    own: _FollowupOwn


class _ClosingIssueOwner(_AdoptFacts):
    login: str


class _ClosingIssueRepo(_AdoptFacts):
    owner: _ClosingIssueOwner
    name: str


class _ClosingIssue(_AdoptFacts):
    number: int = Field(gt=0)
    repository: _ClosingIssueRepo | None = None
    url: str | None = None

    @field_validator("url")
    @classmethod
    def url_has_repo(cls, url: str | None) -> str | None:
        if url is not None:
            parsed = urlsplit(url)
            if not (
                parsed.scheme in ("http", "https")
                and parsed.netloc
                and re.fullmatch(r"/[^/]+/[^/]+/issues/[1-9][0-9]*", parsed.path)
            ):
                raise ValueError("関連 Issue の URL からリポジトリを特定できません")
        return url

    def matches_repo(self, repository: str) -> bool:
        names: list[str] = []
        if self.repository is not None:
            names.append(f"{self.repository.owner.login}/{self.repository.name}")
        if self.url is not None:
            names.append("/".join(urlsplit(self.url).path.split("/")[1:3]))
        return not names or any(name.casefold() == repository.casefold() for name in names)


class _OpenPr(_AdoptFacts):
    number: int = Field(gt=0)
    head_ref_name: str = Field(alias="headRefName")
    base_ref_name: str = Field(alias="baseRefName")
    is_cross_repository: bool = Field(alias="isCrossRepository")
    url: str
    body: str | None
    closing_issues: list[_ClosingIssue] | None = Field(alias="closingIssuesReferences")


_OPEN_PRS = TypeAdapter(list[_OpenPr])


class _CheckedResources(TypedDict):
    worktrees: list[str]
    local_branches: list[str]
    remote_branches: list[str]
    open_prs: list[int]
    claim_sha: str | None
    excluded_own_claim_sha: str | None
    isolated_worktrees: list[str]


class RejectionDetails(TypedDict, total=False):
    scope: Literal["operation", "recovery_required"]
    check: str
    location: str
    errors: list[dict[str, str]]
    target: dict[str, str]
    preserved: list[dict[str, str]]
    next_operations: list[dict[str, str]]


class Rejected(Exception):
    def __init__(self, reason: str, **rejection: Unpack[RejectionDetails]) -> None:
        super().__init__(reason)
        self.rejection = rejection


class InputError(Rejected):
    """入力の誤り（exit 2）。"""


class ToolError(Rejected):
    """ツールの失敗（exit 3）。"""


class Stop(Rejected):
    """処理を続けられないことが確認できた場合の停止（exit 1）。"""

    def __init__(
        self, state: str, reason: str, details: dict[str, object], **rejection: Unpack[RejectionDetails]
    ) -> None:
        super().__init__(reason, **rejection)
        self.state = state
        self.payload: dict[str, object] = {"state": state, **details, "reasons": [reason]}
        self.rejection.setdefault("check", state)


def _error(check: str, location: str | Path, message: str, **values: str) -> dict[str, str]:
    return {"check": check, "location": str(location), "message": message, **values}


def _git(checkout: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise ToolError(
            f"git {args[0]} の実行に失敗しました: {exc}", check=f"git {args[0]}", location=str(checkout)
        ) from exc
    if check and result.returncode:
        raise _git_failure(checkout, args[0], result)
    return result


def _git_failure(checkout: Path, command: str, result: subprocess.CompletedProcess[str]) -> ToolError:
    detail = result.stderr.strip() or f"終了コード {result.returncode}"
    return ToolError(f"git {command} に失敗しました: {detail}", check=f"git {command}", location=str(checkout))


def validate_branch(name: str) -> None:
    if not name or "\x00" in name or name.startswith(("refs/", "-")) or name == "HEAD":
        raise ValueError(f"branch 名として指定できません: {name!r}")
    result = _git(ROOT, "check-ref-format", f"refs/heads/{name}", check=False)
    if result.returncode == 1:
        raise ValueError(f"不正な branch 名です: {name!r}")
    if result.returncode:
        raise _git_failure(ROOT, "check-ref-format", result)


def split_base(value: str) -> tuple[Literal["origin", "upstream"], str]:
    remote: Literal["origin", "upstream"] = "upstream" if value.startswith(UPSTREAM_PREFIX) else "origin"
    branch = value.removeprefix(UPSTREAM_PREFIX)
    validate_branch(branch)
    return remote, branch


def load_publish_registry() -> Registry:
    """作業 worktree の変更で PR の宛先が変わらないよう、main worktree の一覧を読む。"""
    return load_registry(main_worktree(ROOT) / "projects.toml")


def validate_branch_for_issue(name: str, number: int) -> None:
    validate_branch(name)
    if re.search(rf"(?<![0-9A-Za-z])issue-{number}(?![0-9])", name):
        raise ValueError(f"branch 名に対象 Issue の issue-{number} を含めることはできません: {name!r}")


def _require_branch(name: str) -> None:
    try:
        validate_branch(name)
    except ValueError as exc:
        raise InputError(str(exc), check="branch", location="branch") from exc


def load_base_info(path: Path) -> BaseInfo:
    try:
        info = BaseInfo.model_validate_json(path.read_bytes())
    except OSError as exc:
        raise InputError(f"base の情報を読み込めません: {exc}", check="base_info", location=str(path)) from exc
    _require_branch(info.branch)
    return info


def _resolve_upstream_repository(checkout: Path) -> str:
    location = str(checkout)
    try:
        registry = load_publish_registry()
        origin_repo = repo_from_url(origin_url(checkout))
    except WorkspaceError as exc:
        raise InputError(str(exc), check="upstream_remote", location=location) from exc
    entry = registry.find_repo(origin_repo) if origin_repo is not None else None
    if entry is None or entry.upstream is None:
        raise InputError("origin の登録先に upstream の宣言がありません", check="upstream_remote", location=location)
    declared = entry.upstream
    result = _git(checkout, "config", "--null", "--get-all", "remote.upstream.url", check=False)
    if result.returncode not in (0, 1):
        raise _git_failure(checkout, "config", result)
    # NUL で区切り、改行を含む一つの URL を複数の値と取り違えない。
    repositories = [repo_from_url(url) for url in result.stdout.removesuffix("\0").split("\0")]
    if result.returncode == 1 or any(repo is None or repo.casefold() != declared.casefold() for repo in repositories):
        raise InputError(
            f"remote.upstream.url のすべての値が宣言された上流 {declared} を指す必要があります",
            check="upstream_remote",
            location=location,
        )
    return declared


def _remote_tip(checkout: Path, remote: Literal["origin", "upstream"], ref: str) -> str | None:
    result = _git(checkout, "ls-remote", "--exit-code", remote, ref, check=False)
    if result.returncode == 2:
        return None
    if result.returncode:
        raise _git_failure(checkout, "ls-remote", result)
    sha, sep, reported_ref = result.stdout.removesuffix("\n").partition("\t")
    if not sep or reported_ref != ref or re.fullmatch(SHA_PATTERN, sha) is None:
        raise ToolError(
            f"git ls-remote が {ref} の SHA を返しませんでした", check="remote_tip", location=f"{remote}/{ref}"
        )
    return sha


def _output_exists(
    path: Path, *, target: dict[str, str] | None = None, preserved: list[dict[str, str]] | None = None
) -> InputError:
    return InputError(
        f"出力先は既にあります: {path}",
        check="output_exists",
        location=str(path),
        target={**(target or {}), "path": str(path)},
        preserved=[{"kind": "base_info", "path": str(path)}, *(preserved or [])],
        next_operations=[
            {
                "operation": f"cat -- {shlex.quote(str(path))}",
                "when": "この run の先行の出力で、remote・repository・branch・source・ref・sha を"
                "今回の指定と照合できるとき",
                "effect": "すべて一致すれば、上書きせず次の工程へ進む",
            }
        ],
    )


def _publish_base_info(path: Path, info: BaseInfo) -> None:
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(info.model_dump_json() + "\n")
        try:
            os.link(temporary_path, path)
        except FileExistsError:
            raise _output_exists(path, target={"revision": info.sha}) from None
    finally:
        if temporary_path is not None:
            temporary_path.unlink()


def resolve(checkout: Path, branch: str, source: Source, issue: int, output: Path) -> dict[str, object]:
    if issue < 1:
        raise InputError("Issue 番号には正の整数を指定してください", check="issue", location="--issue")
    try:
        remote, branch = split_base(branch)
        validate_branch_for_issue(branch, issue)
    except ValueError as exc:
        raise InputError(str(exc), check="branch", location="--branch") from exc
    if remote == "upstream" and source == "board":
        raise InputError("ボードの指定では upstream:<branch> は使えません", check="branch", location="--branch")
    repository = _resolve_upstream_repository(checkout) if remote == "upstream" else None
    ref = f"refs/heads/{branch}"
    tip = _remote_tip(checkout, remote, ref)
    if tip is None:
        raise InputError(
            f"{remote} に branch {branch} がありません", check="remote_branch", location=f"{remote}/{ref}"
        )
    tracking_ref = f"refs/remotes/{remote}/{branch}"
    local = _git(checkout, "rev-parse", "--verify", f"{tracking_ref}^{{commit}}", check=False)
    if local.returncode or local.stdout.strip() != tip:
        message = "fetch してからやり直してください"
        raise ToolError(
            message,
            target={"revision": tip},
            errors=[
                _error("remote_tip", tracking_ref, message, expected=tip, actual=local.stdout.strip() or "取得不可")
            ],
        )
    if output.exists(follow_symlinks=False):
        raise _output_exists(output, target={"revision": tip})
    info = BaseInfo(
        schema_version=1,
        remote=remote,
        branch=branch,
        ref=ref,
        sha=tip,
        source=source,
        resolved_at=int(time.time()),
        repository=repository,
    )
    _publish_base_info(output, info)
    return info.model_dump()


def _load_followup_state(path: Path, repository: str, issue: int) -> _FollowupState:
    if not path.is_file():
        raise InputError("followup の状態を読めません", check="followup_state", location=str(path))
    try:
        state = _FollowupState.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise InputError(
            f"followup の状態を読めないか、形式が不正です: {path}", check="followup_state", location=str(path)
        ) from exc
    if state.issue.repo.casefold() != repository.casefold() or state.issue.number != issue:
        raise InputError(
            f"followup の状態が指定した Issue と一致しません: {path}", check="followup_state", location=str(path)
        )
    if state.claim_sha is not None:
        state.claim_sha = state.claim_sha.lower()
    if state.own.claim_sha is not None:
        state.own.claim_sha = state.own.claim_sha.lower()
    return state


@cache
def _load_resume_check() -> Any:
    # resolve_issue.py が base の入力検査に使うときは、再開検査の依存を読み込まない。
    spec = importlib.util.spec_from_file_location(
        "issue_to_pr_resume_check_for_base_info", Path(__file__).resolve().with_name("resume_check.py")
    )
    assert spec is not None and spec.loader is not None
    resume_check: Any = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = resume_check
    spec.loader.exec_module(resume_check)
    return resume_check


def _read_json_object(path: Path) -> dict[str, object]:
    value: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("JSON オブジェクトではありません")
    return cast(dict[str, object], value)


def _belongs_to_other_issue(candidate: Path, repository: str, issue: int) -> bool:
    for name in ("target.json", "request.json"):
        path = candidate / name
        if not path.is_file():
            continue
        try:
            fields = _read_json_object(path)
        except OSError, ValueError:
            continue
        repo, number = fields.get("repository"), fields.get("number")
        if (
            isinstance(repo, str)
            and type(number) is int
            and (repo.casefold() != repository.casefold() or number != issue)
        ):
            return True
    return False


def _path_mode(path: Path) -> int:
    # exists() は欠落と権限エラーを区別しない。リンクもたどらずに型を確かめる。
    try:
        return path.lstat().st_mode
    except FileNotFoundError:
        return 0


def _match_posting_attempt(attempt: Path, record: Any, url: str, unreadable: list[str]) -> bool:
    path = attempt
    try:
        if not stat.S_ISDIR(path.lstat().st_mode):
            raise ValueError("試行のディレクトリではありません")
        path = attempt / "result.json"
        if mode := _path_mode(path):
            if not stat.S_ISREG(mode):
                raise ValueError("結果のファイルではありません")
            result = _read_json_object(path)
            status = result.get("status")
            if not isinstance(status, str):
                raise ValueError("試行の状態が不明です")
            if status in ("posted", "already_posted"):
                posted_url = result.get("url")
                if not isinstance(posted_url, str) or not posted_url:
                    raise ValueError("投稿した実行記録の URL が不明です")
                return posted_url == url
            if status != "failed":
                return False

        # 投稿後に result.json を保存できなかった試行も、run の識別情報で照合する。
        path = attempt / "record.json"
        if not (mode := _path_mode(path)):
            return False
        if not stat.S_ISREG(mode):
            raise ValueError("実行記録のファイルではありません")
        resume_check = _load_resume_check()
        saved_record = resume_check.fmt.RunRecord.model_validate_json(path.read_bytes())
        return bool(resume_check.run_record._same_run(saved_record, record))
    except OSError, ValueError:  # UnicodeError と ValidationError も ValueError
        unreadable.append(str(path))
        return False


def _match_sessions_for_entry(
    state_root: Path, repository: str, issue: int, current_session: Path, record: Any, url: str
) -> tuple[list[Path], list[str]]:
    candidates: list[Path] = []
    unreadable: list[str] = []
    try:
        # issue-N-run-record.* の候補を得る。glob が無視する一覧取得エラーは停止理由にする。
        sessions = sorted(state_root.iterdir())
    except FileNotFoundError:
        return [], []
    except OSError:
        return [], [str(state_root)]
    prefix = f"issue-{issue}-run-record."
    for candidate in sessions:
        if not candidate.name.startswith(prefix):
            continue
        path = candidate
        try:
            if not stat.S_ISDIR(candidate.lstat().st_mode) or candidate.resolve() == current_session:
                continue
            if _belongs_to_other_issue(candidate, repository, issue):
                continue
            path = candidate / "record"
            if not (mode := _path_mode(path)):
                continue
            if not stat.S_ISDIR(mode):
                unreadable.append(str(path))
                continue
            matched = False
            for attempt in sorted(path.iterdir()):
                # 一致後も残りの試行を調べ、照合不能な試行がないことを確認する。
                if _match_posting_attempt(attempt, record, url, unreadable):
                    matched = True
            if matched:
                candidates.append(candidate)
        except OSError:
            unreadable.append(str(path))
    return candidates, unreadable


def _worktrees_for_issue(checkout: Path, pattern: re.Pattern[str]) -> tuple[list[str], list[str]]:
    isolation = _load_resume_check().worktree_isolation
    worktrees: list[str] = []
    isolated: list[str] = []
    try:
        target = checkout.resolve()
        for entry in isolation.list_worktrees(checkout):
            physical: Path = entry.path.resolve()
            if physical == target:
                continue
            branch: str = (entry.branch or "").removeprefix(HEAD_PREFIX)
            if pattern.search(physical.name) or pattern.search(branch):
                locked: str = entry.locked or ""
                matches = isolated if locked.startswith(isolation.LOCK_PREFIX) else worktrees
                matches.append(str(physical))
    except (OSError, subprocess.SubprocessError) as exc:
        raise ToolError(f"worktree の一覧を読めません: {exc}", check="worktrees", location=str(checkout)) from exc
    return worktrees, isolated


def _branch_matches(name: str, pattern: re.Pattern[str]) -> bool:
    return not name.startswith(CLAIM_PREFIX) and pattern.search(name) is not None


def _local_branches_for_issue(checkout: Path, pattern: re.Pattern[str]) -> list[str]:
    listing = _git(checkout, "for-each-ref", "--format=%(refname)%09%(objectname)", HEAD_PREFIX).stdout
    branches: list[str] = []
    for line in listing.split("\n"):
        if not line:
            continue
        ref, separator, _ = line.partition("\t")
        if not separator or not ref.startswith(HEAD_PREFIX) or ref == HEAD_PREFIX:
            raise ToolError(
                "ローカル branch 一覧の応答の形式が不正です", check="local_branches", location=str(checkout)
            )
        name = ref.removeprefix(HEAD_PREFIX)
        if _branch_matches(name, pattern):
            branches.append(name)
    return branches


def _origin_resources(checkout: Path, issue: int, pattern: re.Pattern[str]) -> tuple[list[str], str | None]:
    branches: list[str] = []
    observed_claim_sha: str | None = None
    claim_branch = f"{CLAIM_PREFIX}issue-{issue}"
    listing = _git(checkout, "ls-remote", "--heads", "origin").stdout
    for line in listing.split("\n"):
        if not line:
            continue
        sha, separator, ref = line.partition("\t")
        name = ref.removeprefix(HEAD_PREFIX)
        if (
            not separator
            or not ref.startswith(HEAD_PREFIX)
            or not name
            or any(ord(ch) <= 32 or ord(ch) == 127 for ch in name)
            or re.fullmatch(FULL_SHA_PATTERN, sha) is None
        ):
            raise ToolError("origin の branch 一覧の応答の形式が不正です", check="git ls-remote", location="origin")
        if name == claim_branch:
            observed_claim_sha = sha.lower()
        elif _branch_matches(name, pattern):
            branches.append(name)
    return branches, observed_claim_sha


def _open_prs_for_issue(repository: str, issue: int, pattern: re.Pattern[str]) -> list[int]:
    fields = "number,headRefName,baseRefName,isCrossRepository,url,body,closingIssuesReferences"
    args = [
        "gh",
        "pr",
        "list",
        "--repo",
        repository,
        "--state",
        "open",
        "--limit",
        str(OPEN_PR_LIMIT),
        "--json",
        fields,
    ]
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=120, check=True)
        items = _OPEN_PRS.validate_json(result.stdout)
    except (OSError, subprocess.SubprocessError, UnicodeError, ValidationError) as exc:
        raise ToolError(f"open PR の一覧を取得できません: {exc}", check="open_prs", location=repository) from exc
    if len(items) >= OPEN_PR_LIMIT:
        raise ToolError(
            f"open PR の件数が上限 ({OPEN_PR_LIMIT}) に達したため全件取得できません",
            check="open_prs",
            location=repository,
        )
    declares_issue_ref = _load_resume_check().fmt.declares_issue_ref
    return sorted(
        {
            item.number
            for item in items
            if any(ref.number == issue and ref.matches_repo(repository) for ref in (item.closing_issues or []))
            or pattern.search(item.head_ref_name)
            or declares_issue_ref(item.body, repository, issue)
        }
    )


def _collect_adoption_resources(
    checkout: Path, repository: str, issue: int, followup_info: _FollowupState | None
) -> tuple[_CheckedResources, str | None]:
    pattern = re.compile(rf"(?<![0-9A-Za-z])issue-{issue}(?![0-9])")
    worktrees, isolated_worktrees = _worktrees_for_issue(checkout, pattern)
    local_branches = _local_branches_for_issue(checkout, pattern)
    remote_branches, observed_claim_sha = _origin_resources(checkout, issue, pattern)
    claim_sha = observed_claim_sha
    excluded_own_claim_sha: str | None = None
    claim_mismatch_reason: str | None = None
    if followup_info is not None and (own := followup_info.own.claim_sha) is not None:
        if observed_claim_sha != own:
            claim_mismatch_reason = (
                f"今回の claim ({own}) と origin の claim ({observed_claim_sha or 'なし'}) が一致しません"
            )
        elif followup_info.issue.is_board_child and followup_info.claim_sha is None:
            claim_sha = None
            excluded_own_claim_sha = own
    return {
        "worktrees": sorted(worktrees),
        "local_branches": sorted(local_branches),
        "remote_branches": sorted(remote_branches),
        "open_prs": _open_prs_for_issue(repository, issue, pattern),
        "claim_sha": claim_sha,
        "excluded_own_claim_sha": excluded_own_claim_sha,
        "isolated_worktrees": sorted(isolated_worktrees),
    }, claim_mismatch_reason


def adopt(
    session: Path, repository: str, issue: int, checkout: Path, state_root: Path, followup_state: Path | None = None
) -> dict[str, object]:
    resume_check = _load_resume_check()
    if issue < 1:
        raise InputError("Issue 番号には正の整数を指定してください", check="issue", location="--issue")
    if resume_check.REPOSITORY.fullmatch(repository) is None:
        raise InputError("--repo は OWNER/NAME の形で指定してください", check="repository", location="--repo")
    if not checkout.is_dir():
        raise InputError(
            "--checkout は実在するディレクトリを指定してください", check="checkout", location="--checkout"
        )
    followup_info = _load_followup_state(followup_state, repository, issue) if followup_state is not None else None
    pending = session / "base.pending.json"
    adopted = session / "base.json"
    if adopted.exists(follow_symlinks=False):
        raise _output_exists(adopted)
    info = load_base_info(pending)
    current = info.model_dump()
    target = {"path": str(pending), "branch": info.branch, "ref": info.ref, "revision": info.sha}
    preserved = [{"kind": "base_info", "path": str(pending), "commit": info.sha}]

    base_recovery = (
        "再開するには、実行記録の URL とローカルの投稿試行を照合して session を特定し、"
        "人が確かめた base をその session の base.json に保存してから adopt をやり直してください。"
    )

    def unknown(reason: str, *, recovery: str = base_recovery, evidence: dict[str, object] | None = None) -> Stop:
        details: dict[str, object] = {"current": current, "previous": None}
        if evidence is not None:
            details["evidence"] = evidence
        return Stop(
            "unknown",
            f"{reason}。{recovery}",
            details,
            check="previous_base",
            location=str(state_root),
            target=target,
            preserved=preserved,
        )

    try:
        records = resume_check.read_record_entries(repository, issue)
    except resume_check.Failure as exc:
        raise ToolError(
            str(exc), check="read_record_entries", location=f"{repository}#{issue}", target=target, preserved=preserved
        ) from exc
    if records.unreadable:
        raise unknown("信頼できる作者の実行記録を読めません")

    entries: list[tuple[Any, str | None]] = records.entries
    entries.sort(key=lambda entry: entry[0].ended_at, reverse=True)
    current_session = session.resolve()
    previous: dict[str, str] | None = None
    recorded_source: dict[str, str] | None = None
    missing_sessions: list[str] = []
    unrecorded_sessions: list[str] = []
    for index, (record, url) in enumerate(entries):
        if index + 1 < len(entries) and record.ended_at == entries[index + 1][0].ended_at:
            raise unknown("照合対象の実行記録の ended_at が同着です")
        if record.outcome != "stopped":
            break
        if not url:
            raise unknown("実行記録 (URL 不明) に対応する session を 1 つに特定できません")
        candidates, unreadable = _match_sessions_for_entry(state_root, repository, issue, current_session, record, url)
        if unreadable:
            raise unknown(f"実行記録 ({url}) と照合できない投稿試行があります: {', '.join(unreadable)}")
        if len(candidates) > 1:
            raise unknown(f"実行記録 ({url}) に対応する session を 1 つに特定できません")
        if not candidates:
            missing_sessions.append(url)
            continue
        saved_path = candidates[0] / "base.json"
        try:
            saved_path.lstat()
            if not saved_path.is_file():
                raise InputError("base の記録が通常のファイルではありません")
            saved = load_base_info(saved_path)
        except FileNotFoundError:
            unrecorded_sessions.append(url)
            continue
        except OSError, InputError, ValidationError:
            raise unknown(f"前回の base の情報を読めません: {saved_path}") from None
        previous = {"remote": saved.remote, "branch": saved.branch, "source": "recorded"}
        if saved.repository is not None:
            previous["repository"] = saved.repository
        recorded_source = {"url": url, "base_info": str(saved_path)}
        break

    details: dict[str, object] = {"current": current, "previous": previous}
    reasons: list[str] = []
    state = "first" if previous is None else "match"
    if missing_sessions or (unrecorded_sessions and recorded_source is None):
        resources, claim_mismatch_reason = _collect_adoption_resources(checkout, repository, issue, followup_info)
        evidence: dict[str, object] = {
            "missing_sessions": missing_sessions,
            "unrecorded_sessions": unrecorded_sessions,
            "checked_resources": resources,
            "recorded_source": recorded_source,
        }
        found = [
            f"{kind}: {', '.join(map(str, names))}"
            for kind, names in (
                ("worktree", resources["worktrees"]),
                ("ローカル branch", resources["local_branches"]),
                ("origin の branch", resources["remote_branches"]),
                ("open PR", resources["open_prs"]),
            )
            if names
        ]
        if resources["claim_sha"] is not None:
            found.append(f"claim: {resources['claim_sha']}")
        if claim_mismatch_reason is not None:
            found.append(claim_mismatch_reason)
        if found:
            gaps: list[str] = []
            recovery: list[str] = []
            if missing_sessions:
                gaps.append(f"session の欠落: {', '.join(missing_sessions)}")
                recovery.append(
                    "session が残っていない場合は、残存資源と claim の状態を確認・整理してから"
                    " adopt をやり直してください。"
                )
            if unrecorded_sessions:
                gaps.append(f"base.json の未記録: {', '.join(unrecorded_sessions)}")
                recovery.append(base_recovery)
            raise unknown(
                f"stopped 実行記録に {' / '.join(gaps)} があり、issue-{issue} の資源に問題があります"
                f" ({'; '.join(found)})",
                recovery="".join(recovery),
                evidence=evidence,
            )
        details["evidence"] = evidence
        if recorded_source is not None:
            reasons.append(
                "より新しい stopped 実行記録の session が欠落または base.json 未記録であり、"
                f"issue-{issue} の資源が無いことを確認したうえで、"
                f"過去の実行記録 ({recorded_source['url']}) に対応する {recorded_source['base_info']} と照合しました"
            )
        elif missing_sessions:
            state = "skipped_no_resources"
            reasons.append(
                f"前回の stopped 実行記録に対応する session が残っておらず、issue-{issue} の資源も無いため、"
                "前回の base との照合を省いて今回の base を採用しました"
            )
    elif unrecorded_sessions and recorded_source is not None:
        details["evidence"] = {
            "missing_sessions": [],
            "unrecorded_sessions": unrecorded_sessions,
            "checked_resources": None,
            "recorded_source": recorded_source,
        }
        reasons.append(
            "より新しい stopped 実行記録に対応する session には base.json が無く（base 採用前の停止）、"
            f"過去の実行記録 ({recorded_source['url']}) に対応する {recorded_source['base_info']} と照合しました"
        )

    if previous is not None and (previous["remote"], previous["branch"], previous.get("repository")) != (
        info.remote,
        info.branch,
        info.repository,
    ):
        expected = f"{previous['remote']}/{previous['branch']}"
        if "repository" in previous:
            expected += f" ({previous['repository']})"
        actual = f"{info.remote}/{info.branch}"
        if info.repository is not None:
            actual += f" ({info.repository})"
        message = f"前回の base ({expected}) は指定された base ({actual}) と異なります"
        if (missing_sessions or unrecorded_sessions) and recorded_source is not None:
            message = (
                f"過去の実行記録 ({recorded_source['url']}) に対応する {recorded_source['base_info']} の"
                f" base ({expected}) は指定された base ({actual}) と異なります"
            )
        raise Stop(
            "mismatch",
            message,
            details,
            errors=[_error("previous_base", pending, message, expected=expected, actual=actual)],
            target=target,
            preserved=preserved,
        )

    if adopted.exists(follow_symlinks=False):
        raise _output_exists(adopted, target=target, preserved=preserved)
    os.rename(pending, adopted)
    return {"state": state, **details, "reasons": reasons}


def check(checkout: Path, info: BaseInfo) -> dict[str, object]:
    tip = _remote_tip(checkout, info.remote, info.ref)
    if tip is None:
        raise Stop(
            "missing",
            f"{info.remote} に branch {info.branch} がありません",
            {"recorded": info.sha, "tip": None},
            check="remote_branch",
            location=f"{info.remote}/{info.ref}",
        )
    if tip == info.sha:
        return {"state": "same", "recorded": info.sha, "tip": tip, "reasons": []}
    present = _git(checkout, "cat-file", "-e", f"{tip}^{{commit}}", check=False)
    if present.returncode:
        raise ToolError(
            "現在の base の commit を手元で確認できません。fetch してからやり直してください",
            check="local_commit",
            location=tip,
        )
    ancestor = _git(checkout, "merge-base", "--is-ancestor", info.sha, tip, check=False)
    if ancestor.returncode == 1:
        message = "記録した SHA は現在の base の祖先ではありません"
        raise Stop(
            "diverged",
            message,
            {"recorded": info.sha, "tip": tip},
            errors=[_error("ancestry", f"{info.remote}/{info.ref}", message, expected=info.sha, actual=tip)],
        )
    if ancestor.returncode:
        raise _git_failure(checkout, "merge-base", ancestor)
    return {"state": "advanced", "recorded": info.sha, "tip": tip, "reasons": ["base が記録時点から前進しました"]}


def _read_binding_value(checkout: Path, feature: str, key: str) -> str | None:
    result = _git(checkout, "config", "--get", f"branch.{feature}.{key}", check=False)
    if result.returncode == 1:
        return None
    if result.returncode:
        raise _git_failure(checkout, "config", result)
    return result.stdout.removesuffix("\n")


def _write_binding(checkout: Path, feature: str, ref: str, start: str) -> None:
    _git(checkout, "config", f"branch.{feature}.{BINDING_REF}", ref)
    _git(checkout, "config", f"branch.{feature}.{BINDING_START}", start)


def bind(checkout: Path, info: BaseInfo, feature: str, start: str | None, *, verify_only: bool) -> dict[str, object]:
    _require_branch(feature)
    if start is not None and re.fullmatch(SHA_PATTERN, start) is None:
        raise InputError(
            "--start には 40 桁の小文字 16 進の SHA を指定してください", check="start", location="--start"
        )
    ref = _read_binding_value(checkout, feature, BINDING_REF)
    saved_start = _read_binding_value(checkout, feature, BINDING_START)
    saved: dict[str, object] = {"branch": feature, "ref": ref, "start": saved_start}
    if (ref is None) != (saved_start is None):
        missing_key = BINDING_REF if ref is None else BINDING_START
        raise Stop(
            "unknown",
            "base の結び付けの記録が片方しかありません",
            saved,
            check="binding",
            location=f"branch.{feature}.{missing_key}",
        )
    if ref is not None and saved_start is not None:
        if ref != info.binding_ref:
            message = f"branch の base ({ref}) は指定された base ({info.binding_ref}) と異なります"
            raise Stop(
                "mismatch",
                message,
                saved,
                errors=[
                    _error(
                        "binding", f"branch.{feature}.{BINDING_REF}", message, expected=info.binding_ref, actual=ref
                    )
                ],
            )
        if re.fullmatch(SHA_PATTERN, saved_start) is None:
            raise Stop(
                "unknown",
                "記録した作業の起点が不正です",
                saved,
                check="binding",
                location=f"branch.{feature}.{BINDING_START}",
            )
        if verify_only:
            return {"state": "verified", **saved, "reasons": []}
        if start is None:
            raise InputError("作業の起点を更新するには --start を指定してください", check="start", location="--start")
        _git(checkout, "config", f"branch.{feature}.{BINDING_START}", start)
        return {"state": "updated", **saved, "start": start, "reasons": []}

    if info.remote != "origin" or info.branch != "main":
        raise Stop(
            "unknown",
            "origin/main 以外の base との結び付けを確認できません",
            saved,
            check="binding",
            location=f"branch.{feature}",
        )
    if start is None:
        common = _git(checkout, "merge-base", f"refs/heads/{feature}", "refs/remotes/origin/main", check=False)
        if common.returncode:
            raise Stop(
                "unknown",
                "origin/main から分かれた点を確認できません",
                saved,
                check="merge_base",
                location=f"refs/heads/{feature}",
            )
        start = common.stdout.strip()
        if re.fullmatch(SHA_PATTERN, start) is None:
            raise ToolError(
                "git merge-base が作業の起点の SHA を返しませんでした",
                check="merge_base",
                location=f"refs/heads/{feature}",
            )
    _write_binding(checkout, feature, info.binding_ref, start)
    return {"state": "bound", "branch": feature, "ref": info.binding_ref, "start": start, "reasons": []}


def _existing_errors(checkout: Path, path: Path, feature: str) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    ref = f"refs/heads/{feature}"
    exists = _git(checkout, "show-ref", "--exists", ref, check=False)
    if exists.returncode == 0:
        errors.append(_error("branch_exists", ref, f"作業 branch は既にあります: {feature}"))
    elif exists.returncode != 2:
        raise _git_failure(checkout, "show-ref", exists)
    if path.exists(follow_symlinks=False):
        errors.append(_error("path_exists", path, f"worktree の作成先は既にあります: {path}"))
    return errors


def _read_attempt(path: Path, preserved: list[dict[str, str]]) -> AttemptRecord | None:
    try:
        return AttemptRecord.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValidationError) as exc:
        raise InputError(
            f"worktree の作成の記録を読めません: {path}",
            check="attempt_record",
            location=str(path),
            preserved=[*preserved, {"kind": "attempt_record", "path": str(path)}],
        ) from exc


def _write_exclusive(path: Path, contents: str) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise InputError(
            f"作成の記録の出力先は既にあります: {path}",
            check="attempt_record_exists",
            location=str(path),
            preserved=[{"kind": "attempt_record", "path": str(path)}],
        ) from None
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(contents)


def _record_mismatches(
    path: Path, record: AttemptRecord, info: BaseInfo, worktree_path: Path, feature: str
) -> list[dict[str, str]]:
    return [
        _error(
            "attempt_record",
            f"{path}:{key}",
            f"作成の記録の {key} が今回の指定と一致しません",
            expected=expected,
            actual=actual,
        )
        for key, expected, actual in (
            ("path", str(worktree_path), record.path),
            ("branch", feature, record.branch),
            ("ref", info.ref, record.ref),
            ("sha", info.sha, record.sha),
        )
        if actual != expected
    ]


def _marker_path(path: Path) -> Path:
    git_dir = _git(path, "rev-parse", "--absolute-git-dir").stdout.removesuffix("\n")
    return Path(git_dir) / ATTEMPT_FILE


def _worktree_registration(checkout: Path, path: Path) -> dict[str, str] | None:
    # -z は改行を含むパスやロックの理由も区別できる。
    listing = _git(checkout, "worktree", "list", "--porcelain", "-z").stdout
    for block in listing.split("\0\0"):
        fields = {key: value for key, _, value in (line.partition(" ") for line in block.split("\0"))}
        if fields.get("worktree") == str(path):
            return fields
    return None


def _mark_worktree_recovery(exc: ToolError, path: Path, feature: str, attempt_record: Path | None) -> None:
    preserved = [
        {"kind": "worktree", "path": str(path)},
        {"kind": "branch", "ref": f"refs/heads/{feature}"},
    ]
    if attempt_record is not None:
        preserved.append({"kind": "attempt_record", "path": str(attempt_record)})
    exc.rejection.update(
        scope="recovery_required",
        target={"path": str(path)},
        preserved=preserved,
        next_operations=[
            {
                "operation": "同じ引数で worktree を 1 回やり直す",
                "when": "一時的な失敗の原因を解消し、--attempt-record の作成の記録が残っているとき",
                "effect": "再利用の条件を照合し、すべて満たせば作成済みの worktree を再利用する",
            }
        ],
    )


def _create(
    checkout: Path,
    info: BaseInfo,
    path: Path,
    feature: str,
    attempt: AttemptRecord | None,
    attempt_record: Path | None,
) -> dict[str, object]:
    lock_reason = None if attempt is None else ATTEMPT_LOCK_PREFIX + attempt.attempt_id
    lock = () if lock_reason is None else ("--lock", "--reason", lock_reason)
    try:
        _git(checkout, "worktree", "add", "--no-track", *lock, "-b", feature, str(path), info.sha)
    except ToolError as exc:
        if attempt_record is not None:
            exc.rejection["preserved"] = [{"kind": "attempt_record", "path": str(attempt_record)}]
        # post-checkout が失敗するなど、add がエラーでも登録が残ることがある。
        with suppress(ToolError, OSError, RuntimeError):
            entry = _worktree_registration(checkout, path.resolve())
            if (
                entry is not None
                and entry.get("branch") == f"refs/heads/{feature}"
                and (lock_reason is None or entry.get("locked") == lock_reason)
            ):
                _mark_worktree_recovery(exc, path, feature, attempt_record)
        raise
    try:
        if attempt is not None:
            marker = AttemptMarker(schema_version=1, attempt_id=attempt.attempt_id)
            marker_path = _marker_path(path)
            try:
                _write_exclusive(marker_path, marker.model_dump_json() + "\n")
            except (InputError, OSError) as exc:
                raise ToolError(str(exc), check="attempt_marker", location=str(marker_path)) from exc
        head = _git(path, "rev-parse", "--verify", "HEAD").stdout.strip()
        if head != info.sha:
            message = "作成した worktree の HEAD が記録した base の SHA と一致しません"
            raise ToolError(message, errors=[_error("head", path, message, expected=info.sha, actual=head)])
        _write_binding(checkout, feature, info.binding_ref, info.sha)
        if attempt is not None:
            _git(checkout, "worktree", "unlock", str(path))
    except ToolError as exc:
        _mark_worktree_recovery(exc, path, feature, attempt_record)
        raise
    return {"state": "created", "worktree": str(path), "branch": feature, "head": head}


def _inspect_worktree(
    path: Path, info: BaseInfo, record: AttemptRecord, entry: dict[str, str]
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    lock_reason = entry.get("locked")
    marker_path: Path | None = None
    try:
        marker_path = _marker_path(path)
        marker = AttemptMarker.model_validate_json(marker_path.read_bytes())
    except OSError, ToolError, ValidationError:
        message = f"worktree の管理領域の試行の識別子を読めません: {path}"
        if lock_reason is not None:
            message += f" (ロックの理由: {lock_reason or 'なし'})"
        errors.append(_error("attempt_marker", marker_path or path, message, expected=record.attempt_id))
    else:
        if marker.attempt_id != record.attempt_id:
            errors.append(
                _error(
                    "attempt_marker",
                    marker_path,
                    "worktree の管理領域の試行の識別子が記録と一致しません",
                    expected=record.attempt_id,
                    actual=marker.attempt_id,
                )
            )
    try:
        head = _git(path, "rev-parse", "--verify", "HEAD").stdout.strip()
    except ToolError as exc:
        errors.append(_error("head", path, str(exc), expected=info.sha))
    else:
        if head != info.sha:
            errors.append(
                _error(
                    "head",
                    path,
                    "worktree の HEAD が記録した base の SHA と一致しません",
                    expected=info.sha,
                    actual=head,
                )
            )
    try:
        status = _git(path, "status", "--porcelain", "--untracked-files=all").stdout
    except ToolError as exc:
        errors.append(_error("status", path, str(exc)))
    else:
        if status:
            errors.append(_error("status", path, "worktree に変更があります"))
    return errors


def _check_binding_for_reuse(
    checkout: Path, info: BaseInfo, feature: str
) -> tuple[dict[str, str], list[dict[str, str]]]:
    missing: dict[str, str] = {}
    errors: list[dict[str, str]] = []
    for key, expected in ((BINDING_REF, info.binding_ref), (BINDING_START, info.sha)):
        location = f"branch.{feature}.{key}"
        result = _git(checkout, "config", "--null", "--get-all", location, check=False)
        if result.returncode == 1:
            missing[location] = expected
        elif result.returncode:
            raise _git_failure(checkout, "config", result)
        else:
            for value in result.stdout.removesuffix("\0").split("\0"):
                if value != expected:
                    errors.append(
                        _error(
                            "binding",
                            location,
                            "branch の base の結び付けが記録と一致しません",
                            expected=expected,
                            actual=value,
                        )
                    )
    return missing, errors


def _reuse(
    checkout: Path,
    info: BaseInfo,
    path: Path,
    feature: str,
    record: AttemptRecord,
    attempt_record: Path,
    preserved: list[dict[str, str]],
) -> dict[str, object]:
    errors: list[dict[str, str]] = []
    entry = _worktree_registration(checkout, path)
    expected_branch = f"refs/heads/{feature}"
    expected_lock = ATTEMPT_LOCK_PREFIX + record.attempt_id
    locked = False
    if entry is None:
        errors.append(_error("worktree_registration", path, "worktree の作成先が登録されていません"))
    else:
        branch = entry.get("branch", "")
        if branch != expected_branch:
            errors.append(
                _error(
                    "worktree_branch",
                    path,
                    "登録された worktree の branch が一致しません",
                    expected=expected_branch,
                    actual=branch,
                )
            )
        locked = "locked" in entry
        if locked and entry["locked"] != expected_lock:
            errors.append(
                _error(
                    "worktree_lock",
                    path,
                    "別の理由で worktree がロックされています",
                    expected=expected_lock,
                    actual=entry["locked"],
                )
            )
        if "prunable" in entry:
            errors.append(
                _error("worktree_prunable", path, "登録された worktree は prunable です", actual=entry["prunable"])
            )
        elif not path.is_dir() or path.is_symlink():
            errors.append(_error("worktree_path", path, "登録された worktree のディレクトリを確認できません"))
        else:
            errors.extend(_inspect_worktree(path, info, record, entry))
    missing, binding_errors = _check_binding_for_reuse(checkout, info, feature)
    errors.extend(binding_errors)
    if errors:
        raise InputError(errors[0]["message"], errors=errors, preserved=preserved)

    try:
        for location, expected in missing.items():
            _git(checkout, "config", location, expected)
        remaining, errors = _check_binding_for_reuse(checkout, info, feature)
        errors.extend(
            _error("binding", key, "branch の base の結び付けを読めません", expected=value)
            for key, value in remaining.items()
        )
        if errors:
            raise ToolError(errors[0]["message"], errors=errors)
        if locked:
            _git(checkout, "worktree", "unlock", str(path))
    except ToolError as exc:
        _mark_worktree_recovery(exc, path, feature, attempt_record)
        raise
    return {"state": "reused", "worktree": str(path), "branch": feature, "head": info.sha}


def worktree(
    checkout: Path, info: BaseInfo, path: Path, feature: str, attempt_record: Path | None = None
) -> dict[str, object]:
    _require_branch(feature)
    if feature in {"main", info.branch}:
        raise InputError(
            f"作業 branch に base または main は使えません: {feature}", check="feature_branch", location="--branch"
        )
    path = path.absolute()
    if attempt_record is not None:
        # Git の登録と同じ物理パスを使う。ただし既存の作成先が symlink ならたどらない。
        path = path.parent.resolve() / path.name if path.is_symlink() else path.resolve()
    existing = _existing_errors(checkout, path, feature)
    preserved = [
        {"kind": "branch", "ref": error["location"]}
        if error["check"] == "branch_exists"
        else {"kind": "worktree_path", "path": error["location"]}
        for error in existing
    ]
    if attempt_record is None:
        if existing:
            raise InputError(existing[0]["message"], errors=existing, preserved=preserved, target={"path": str(path)})
        return _create(checkout, info, path, feature, None, None)
    attempt_record = attempt_record.absolute()
    record = _read_attempt(attempt_record, preserved)
    if record is None:
        if existing:
            error = _error("attempt_record", attempt_record, "作成の記録が無く、既存の資源の帰属を確認できません")
            raise InputError(
                existing[0]["message"], errors=[*existing, error], preserved=preserved, target={"path": str(path)}
            )
        record = AttemptRecord(
            schema_version=1,
            attempt_id=uuid.uuid4().hex,
            path=str(path),
            branch=feature,
            ref=info.ref,
            sha=info.sha,
        )
        _write_exclusive(attempt_record, record.model_dump_json() + "\n")
        return _create(checkout, info, path, feature, record, attempt_record)
    preserved.append({"kind": "attempt_record", "path": str(attempt_record)})
    mismatch = _record_mismatches(attempt_record, record, info, path, feature)
    if mismatch:
        raise InputError(mismatch[0]["message"], errors=mismatch, preserved=preserved, target={"path": str(path)})
    if not existing:
        return _create(checkout, info, path, feature, record, attempt_record)
    try:
        return _reuse(checkout, info, path, feature, record, attempt_record, preserved)
    except Rejected as exc:
        exc.rejection.setdefault("target", {})["path"] = str(path)
        raise


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="base_info", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    resolve_parser = commands.add_parser("resolve", help="base を解決して記録する")
    resolve_parser.add_argument("--checkout", type=Path, required=True)
    resolve_parser.add_argument("--branch", required=True, help="branch 名か upstream:<branch>")
    resolve_parser.add_argument("--source", choices=get_args(Source), required=True)
    resolve_parser.add_argument("--issue", type=int, required=True)
    resolve_parser.add_argument("--output", type=Path, required=True)

    adopt_parser = commands.add_parser("adopt", help="前回の run の base と照合して採用する")
    adopt_parser.add_argument("--session", type=Path, required=True)
    adopt_parser.add_argument("--repo", required=True, metavar="OWNER/NAME")
    adopt_parser.add_argument("--issue", type=int, required=True)
    adopt_parser.add_argument("--checkout", type=Path, required=True)
    adopt_parser.add_argument("--state-root", type=Path, required=True)
    adopt_parser.add_argument("--followup-state", type=Path, default=None)

    check_parser = commands.add_parser("check", help="記録した base と remote の現在の tip を比べる")
    worktree_parser = commands.add_parser("worktree", help="記録した SHA から作業 worktree を作る")
    bind_parser = commands.add_parser("bind", help="作業 branch と base の結び付けを作成・照合・更新する")
    for command in (check_parser, worktree_parser, bind_parser):
        command.add_argument("--base-info", type=Path, required=True)
        command.add_argument("--checkout", type=Path, required=True)
    worktree_parser.add_argument("--path", type=Path, required=True)
    worktree_parser.add_argument("--branch", required=True)
    worktree_parser.add_argument("--attempt-record", type=Path)
    bind_parser.add_argument("--branch", required=True)
    bind_parser.add_argument("--start")
    bind_parser.add_argument("--verify-only", action="store_true")
    return parser.parse_args()


def _target(args: argparse.Namespace) -> dict[str, str]:
    command: str = args.command
    target = {"kind": command}
    if command == "resolve":
        branch: str = args.branch
        target.update(path=str(args.output), branch=branch, ref=f"refs/heads/{branch.removeprefix(UPSTREAM_PREFIX)}")
    elif command == "adopt":
        target["path"] = str(args.session / "base.pending.json")
    elif command == "worktree":
        target.update(path=str(args.path), branch=args.branch)
    else:
        target["path"] = str(args.base_info)
        if command == "bind":
            target["branch"] = args.branch
    return target


def _run(args: argparse.Namespace, target: dict[str, str]) -> dict[str, object]:
    if args.command == "resolve":
        return resolve(args.checkout, args.branch, args.source, args.issue, args.output)
    if args.command == "adopt":
        return adopt(args.session, args.repo, args.issue, args.checkout, args.state_root, args.followup_state)
    info = load_base_info(args.base_info)
    target.update(ref=info.ref, revision=info.sha)
    target.setdefault("branch", info.branch)
    if args.command == "check":
        return check(args.checkout, info)
    if args.command == "worktree":
        return worktree(args.checkout, info, args.path, args.branch, args.attempt_record)
    return bind(args.checkout, info, args.branch, args.start, verify_only=args.verify_only)


def _retry_once(command: str) -> list[dict[str, str]]:
    operation = f"同じ引数で {command} を 1 回やり直す"
    if command in {"resolve", "check"}:
        operation = f"git fetch origin --prune（上流の base では upstream も）の後に {operation}"
    return [
        {"operation": operation, "when": "一時的な失敗の原因を解消できたとき", "effect": "同じ指定で検査をやり直す"}
    ]


def _rejection(target: dict[str, str], reason: str, details: RejectionDetails) -> dict[str, object]:
    target = {**target, **details.get("target", {})}
    return {
        "scope": details.get("scope", "operation"),
        "target": target,
        "errors": details.get("errors")
        or [
            _error(
                details.get("check", target["kind"]),
                details.get("location", target.get("path", target["kind"])),
                reason,
            )
        ],
        "preserved": details.get("preserved", []),
        "next_operations": details.get("next_operations", []),
    }


def _error_payload(target: dict[str, str], reason: str, details: RejectionDetails) -> dict[str, object]:
    return {"state": "error", "reasons": [reason], "rejection": _rejection(target, reason, details)}


def main() -> int:
    args = _parse_args()
    target = _target(args)
    exit_code = 0
    stderr_reason: str | None = None
    try:
        payload = _run(args, target)
    except Stop as exc:
        payload = exc.payload
        payload["rejection"] = _rejection(target, str(exc), exc.rejection)
        exit_code = 1
    except ValidationError as exc:
        path = str(getattr(args, "base_info", target["path"]))
        errors = [
            _error("base_info", ":".join((path, *(str(part) for part in item["loc"]))), item["msg"])
            for item in exc.errors(include_input=False)
        ]
        # 従来の stderr は変えず、新しい JSON には不正な入力値そのものを載せない。
        reason = "base の情報の形式が不正です"
        stderr_reason = f"{reason}: {exc}"
        payload = _error_payload(target, reason, {"errors": errors})
        exit_code = 2
    except InputError as exc:
        payload = _error_payload(target, str(exc), exc.rejection)
        exit_code = 2
    except ToolError as exc:
        exc.rejection.setdefault("next_operations", _retry_once(target["kind"]))
        payload = _error_payload(target, str(exc), exc.rejection)
        exit_code = 3
    except OSError as exc:
        payload = _error_payload(
            target, str(exc), {"check": "filesystem", "location": str(exc.filename or target["path"])}
        )
        exit_code = 3
    reasons = [stderr_reason] if stderr_reason is not None else cast(list[str], payload.get("reasons", []))
    for reason in reasons:
        print(f"base_info: {reason}", file=sys.stderr)
    print(json.dumps(payload, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
