#!/usr/bin/env python3
"""Survey, register, recheck, and finish follow-up state for Issues with merged PRs."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

ROOT = Path(__file__).resolve().parents[4]
AGENTS_SCRIPTS = ROOT / ".agents" / "scripts"
ISSUE_TO_PR_SCRIPTS = ROOT / ".agents" / "skills" / "issue-to-pr" / "scripts"
for _path in (ROOT, AGENTS_SCRIPTS, ISSUE_TO_PR_SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from tools.agent_runner.worktree_git import retry_any, retry_git  # noqa: E402
from tools.workspace import Entry, WorkspaceError, load_registry  # noqa: E402

_issue_format = importlib.import_module("issue_format")
_resolve_issue = importlib.import_module("resolve_issue")

BOARD_CHILD_MARKER_PREFIX = "<!-- planning-parallel-issues board:"

PR_LIST_LIMIT = 1000
ISSUE_URL_RE = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/issues/([1-9][0-9]*)/?")
PR_URL_RE = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/pull/([1-9][0-9]*)/?")
POSITIVE_INT_RE = re.compile(r"[1-9][0-9]*")
FULL_SHA_RE = re.compile(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?")

ISSUE_FIELDS = "number,title,body,state,stateReason,url,closedByPullRequestsReferences"
PR_LIST_FIELDS = "number,headRefName"
PR_FIELDS = "number,title,state,headRefName,headRefOid,baseRefName,isCrossRepository,mergeCommit,url,commits"
OPEN_PR_FIELDS = "number,title,body,headRefName,headRefOid,isCrossRepository,url,closingIssuesReferences"


class FollowupError(Exception):
    """Input, Git, GitHub API, or guard refusal error."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _GhModel(BaseModel):
    """External gh JSON response boundary model (ignores unrequested GraphQL/REST subfields)."""

    model_config = ConfigDict(strict=True, extra="ignore")


class _GhOwner(_GhModel):
    login: str | None = None


class _GhRepo(_GhModel):
    owner: _GhOwner | None = None
    name: str | None = None


class _GhRef(_GhModel):
    number: int = Field(gt=0)
    url: str | None = None
    repository: _GhRepo | None = None


class _GhOid(_GhModel):
    oid: str


class _GhIssueResponse(_GhModel):
    number: int = Field(gt=0)
    title: str
    body: str | None = None
    state: Literal["OPEN", "CLOSED", "MERGED"]
    state_reason: str | None = Field(default=None, alias="stateReason")
    url: str
    closed_by_refs: list[_GhRef] | None = Field(default=None, alias="closedByPullRequestsReferences")


class _GhPullRequestListItem(_GhModel):
    number: int = Field(gt=0)
    head_ref_name: str = Field(alias="headRefName")


class _GhPullRequestResponse(_GhModel):
    number: int = Field(gt=0)
    title: str
    state: Literal["OPEN", "CLOSED", "MERGED"]
    head_ref_name: str = Field(alias="headRefName")
    head_ref_oid: str = Field(alias="headRefOid")
    base_ref_name: str = Field(alias="baseRefName")
    is_cross_repository: bool = Field(alias="isCrossRepository")
    merge_commit: _GhOid | None = Field(default=None, alias="mergeCommit")
    url: str
    commits: list[_GhOid] = Field(default_factory=list[_GhOid])


class _GhOpenPullRequestResponse(_GhModel):
    number: int = Field(gt=0)
    title: str
    body: str | None = None
    head_ref_name: str = Field(alias="headRefName")
    head_ref_oid: str = Field(alias="headRefOid")
    is_cross_repository: bool = Field(alias="isCrossRepository")
    url: str
    closing_issues_references: list[_GhRef] | None = Field(default=None, alias="closingIssuesReferences")


class _GhTimelinePullRequest(_GhModel):
    html_url: str | None = None


class _GhTimelineRepo(_GhModel):
    full_name: str | None = None


class _GhTimelineIssue(_GhModel):
    number: int = Field(gt=0)
    pull_request: _GhTimelinePullRequest | None = None
    repository: _GhTimelineRepo | None = None


class _GhTimelineSource(_GhModel):
    issue: _GhTimelineIssue | None = None


class _GhTimelineEvent(_GhModel):
    event: str | None = None
    source: _GhTimelineSource | None = None


class _GhPullRequestStateResponse(_GhModel):
    state: Literal["OPEN", "CLOSED", "MERGED"]


class _GhComment(_GhModel):
    body: str | None = None
    html_url: str | None = None
    url: str | None = None


_PR_LIST_ADAPTER = TypeAdapter(list[_GhPullRequestListItem])
_OPEN_PR_LIST_ADAPTER = TypeAdapter(list[_GhOpenPullRequestResponse])
_COMMENT_LIST_ADAPTER = TypeAdapter(list[_GhComment])


class IssueFacts(_StrictModel):
    repo: str
    number: int = Field(gt=0)
    url: str
    state: Literal["OPEN", "CLOSED"]
    title: str
    is_board_child: bool = False


class PullRequest(_StrictModel):
    number: int = Field(gt=0)
    title: str = ""
    state: Literal["OPEN", "CLOSED", "MERGED"]
    head_ref_name: str
    head_ref_oid: str
    base_ref_name: str
    is_cross_repository: bool
    merge_commit: str | None
    url: str
    commits: list[str]
    sources: list[Literal["linked", "branch", "user"]]


# mention は旧 STATE の読み込み専用。新しい収集結果には書かない。
OpenPrReason = Literal["closing", "branch", "refs", "linked", "user", "mention"]


class OpenPullRequest(_StrictModel):
    number: int = Field(gt=0)
    title: str
    url: str
    head_ref_name: str
    head_ref_oid: str
    is_cross_repository: bool
    matched_by: list[OpenPrReason]


class Resource(_StrictModel):
    kind: Literal["worktree", "local_branch", "remote_branch"]
    name: str
    sha: str
    classification: Literal["merged", "open_pr", "dirty", "unknown", "own"]
    pr: int | None


class Own(_StrictModel):
    worktrees: list[str] = Field(default_factory=list)
    branches: list[str] = Field(default_factory=list)
    claim_sha: str | None = None


class _MutableFacts(_StrictModel):
    open_prs: list[OpenPullRequest]
    claim_sha: str | None
    resources: list[Resource]


class Collected(_MutableFacts):
    issue: IssueFacts
    related_prs: list[PullRequest]
    mentioned_prs: list[int]
    own: Own
    collected_at: str


class State(Collected):
    checkout: str
    user_prs: list[int] = Field(default_factory=list[int])
    route: Literal["open_pr", "blocked", "followup", "initial"]
    reasons: list[str]


class RecheckOutput(_MutableFacts):
    verdict: Literal["ok", "open_pr", "blocked", "closed"]
    reasons: list[str]


class FinishItem(_StrictModel):
    title: str
    kind: Literal["change", "verify", "record"]
    status: Literal["done", "not_done"]
    evidence: str


class FinishAcceptance(_StrictModel):
    criterion: str
    status: Literal["verified", "unverified"]
    evidence: str


class FinishOption(_StrictModel):
    name: str
    value: str | bool | int | float | None
    applied: bool
    reason: str


class FinishRequest(_StrictModel):
    state: str
    items: list[FinishItem]
    acceptance: list[FinishAcceptance] = Field(min_length=1)
    options: list[FinishOption]
    prs: list[str]
    next: str | None
    close: bool


class FinishOutput(_StrictModel):
    status: Literal["posted", "already_posted", "refused"]
    comment_url: str | None
    closed: bool
    reason: str | None


def _git_output_or_raise(args: tuple[str, ...], result: subprocess.CompletedProcess[str]) -> str:
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise FollowupError(f"git {' '.join(args)} に失敗: {detail}")
    return result.stdout.rstrip("\n")


def git(checkout: Path, *args: str) -> str:
    """Run git against a checkout directory, raising FollowupError on failure."""
    try:
        result = subprocess.run(
            ["git", "-C", str(checkout), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FollowupError(f"git {' '.join(args)} の実行に失敗: {exc}") from exc
    return _git_output_or_raise(args, result)


def _validate_gh_model[M: BaseModel](model: type[M], data: object, context: str) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise FollowupError(f"{context}の形式が不正です: {exc}") from exc


def _validate_gh_list[M: BaseModel](adapter: TypeAdapter[list[M]], data: object, context: str) -> list[M]:
    try:
        return adapter.validate_python(data)
    except ValidationError as exc:
        raise FollowupError(f"{context}の形式が不正です: {exc}") from exc


def _parse_paginated_json(text: str, args: tuple[str, ...]) -> list[Any]:
    decoder = json.JSONDecoder()
    items: list[Any] = []
    idx = 0
    length = len(text)
    while idx < length:
        while idx < length and text[idx].isspace():
            idx += 1
        if idx >= length:
            break
        try:
            chunk, end = decoder.raw_decode(text, idx)
        except json.JSONDecodeError as exc:
            raise FollowupError(f"gh {' '.join(args)} の JSON 解析に失敗: {exc}") from exc
        if not isinstance(chunk, list):
            raise FollowupError(f"gh {' '.join(args)} のページ出力が配列ではありません")
        items.extend(cast("list[Any]", chunk))
        idx = end
    return items


def _run_gh(*args: str) -> str:
    """Run gh and return stdout, raising FollowupError on failure."""
    try:
        result = subprocess.run(
            ["gh", *args],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FollowupError(f"gh {' '.join(args)} の実行に失敗: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise FollowupError(f"gh {' '.join(args)} に失敗: {detail}")
    return result.stdout


def gh_json(*args: str) -> Any:
    """Run gh and parse its JSON output, raising FollowupError on failure."""
    text = _run_gh(*args).strip()
    if not text:
        raise FollowupError(f"gh {' '.join(args)} の出力が空です")
    if "--paginate" in args:
        return _parse_paginated_json(text, args)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise FollowupError(f"gh {' '.join(args)} の JSON 解析に失敗: {exc}") from exc


def load_state(path: Path) -> State:
    """Load and validate State from a JSON file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise FollowupError(f"state ファイルを読めません: {path} ({exc})") from exc
    try:
        return State.model_validate_json(text)
    except ValidationError as exc:
        raise FollowupError(f"state ファイルの形式が不正です: {path} ({exc})") from exc


def load_finish_request(path: Path) -> FinishRequest:
    """Load and validate FinishRequest from a JSON file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise FollowupError(f"request ファイルを読めません: {path} ({exc})") from exc
    try:
        return FinishRequest.model_validate_json(text)
    except ValidationError as exc:
        raise FollowupError(f"request ファイルの形式が不正です: {path} ({exc})") from exc


def save_state(path: Path, state: State, *, exclusive: bool) -> None:
    """Atomically write State JSON via a unique temporary file."""
    tmp_path: Path | None = None
    try:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = state.model_dump_json() + "\n"
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(payload)
                tmp.flush()
        except OSError as exc:
            raise FollowupError(f"state ファイルを書き込めません: {path} ({exc})") from exc
        try:
            if exclusive:
                os.link(tmp_path, path)
            else:
                os.replace(tmp_path, path)
        except FileExistsError as exc:
            raise FollowupError(f"state ファイルが既に存在します: {path}") from exc
        except OSError as exc:
            raise FollowupError(f"state ファイルを配置できません: {path} ({exc})") from exc
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def _extract_pr_args(text: str) -> tuple[str, list[str]]:
    try:
        words = shlex.split(text)
    except ValueError as exc:
        raise FollowupError(f"引数を語に分けられません（{exc}）") from exc
    remaining: list[str] = []
    raw_prs: list[str] = []
    index = 0
    while index < len(words):
        word = words[index]
        index += 1
        if word == "--pr":
            if index == len(words) or words[index].startswith("--"):
                raise FollowupError("--pr の値がありません")
            raw_prs.append(words[index])
            index += 1
            continue
        if word.startswith("--pr="):
            value = word.partition("=")[2]
            if not value:
                raise FollowupError("--pr の値が空です")
            raw_prs.append(value)
            continue
        remaining.append(word)
    return shlex.join(remaining), raw_prs


def _parse_pr_values(raw_prs: Sequence[str], repo: str) -> list[int]:
    numbers: list[int] = []
    seen: set[int] = set()
    for raw in raw_prs:
        if POSITIVE_INT_RE.fullmatch(raw):
            num = int(raw)
        elif match := PR_URL_RE.fullmatch(raw):
            if match[1].casefold() != repo.casefold():
                raise FollowupError(f"--pr は別リポジトリの PR です: {raw}")
            num = int(match[2])
        else:
            raise FollowupError(f"--pr の値が不正です: {raw}")
        if num not in seen:
            seen.add(num)
            numbers.append(num)
    return numbers


def _ref_matches_repo(ref: _GhRef, repo: str) -> bool:
    if (
        ref.repository is not None
        and ref.repository.owner is not None
        and ref.repository.owner.login is not None
        and ref.repository.name is not None
    ):
        return f"{ref.repository.owner.login}/{ref.repository.name}".casefold() == repo.casefold()
    if ref.url is not None:
        if m := PR_URL_RE.fullmatch(ref.url):
            return m[1].casefold() == repo.casefold()
        if m := ISSUE_URL_RE.fullmatch(ref.url):
            return m[1].casefold() == repo.casefold()
    return True


def _fetch_issue_response(repo: str, number: int) -> _GhIssueResponse:
    return _validate_gh_model(
        _GhIssueResponse,
        gh_json("issue", "view", str(number), "--repo", repo, "--json", ISSUE_FIELDS),
        "gh issue view の応答",
    )


def _has_board_child_marker(body: str | None) -> bool:
    if not body:
        return False
    return any(
        not line.in_fence and line.text.startswith(BOARD_CHILD_MARKER_PREFIX)
        for line in _issue_format.scan_lines(body)
    )


def _parse_issue_facts(repo: str, number: int, parsed: _GhIssueResponse) -> tuple[IssueFacts, list[int]]:
    url_match = ISSUE_URL_RE.fullmatch(parsed.url)
    if (
        parsed.number != number
        or url_match is None
        or url_match[1].casefold() != repo.casefold()
        or parsed.url != f"https://github.com/{url_match[1]}/issues/{number}"
    ):
        raise FollowupError("応答は指定した Issue ではありません（PR または URL/番号の不一致）")
    if parsed.state == "MERGED":
        raise FollowupError(f"Issue の state が不正です: {parsed.state}")

    linked_prs: list[int] = []
    for ref in parsed.closed_by_refs or ():
        if _ref_matches_repo(ref, repo) and ref.number not in linked_prs:
            linked_prs.append(ref.number)

    return (
        IssueFacts(
            repo=repo,
            number=number,
            url=parsed.url,
            state=parsed.state,
            title=parsed.title,
            is_board_child=_has_board_child_marker(parsed.body),
        ),
        linked_prs,
    )


def _fetch_issue(repo: str, number: int) -> tuple[IssueFacts, list[int]]:
    return _parse_issue_facts(repo, number, _fetch_issue_response(repo, number))


def _parse_worktrees(checkout: Path, issue_re: re.Pattern[str]) -> list[tuple[Path, str, str | None]]:
    checkout_resolved = checkout.resolve()
    args = ("worktree", "list", "--porcelain")

    def _run(remaining: float | None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(checkout), *args],
            capture_output=True,
            text=True,
            timeout=60 if remaining is None else min(60.0, remaining),
        )

    try:
        result = retry_git(_run, retry_any)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FollowupError(f"git {' '.join(args)} の実行に失敗: {exc}") from exc
    raw = _git_output_or_raise(args, result)
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in raw.splitlines():
        if line == "":
            if current:
                blocks.append(current)
                current = []
        else:
            current.append(line)
    if current:
        blocks.append(current)

    found: list[tuple[Path, str, str | None]] = []
    for block in blocks:
        wt_path_str: str | None = None
        head_sha = ""
        branch_name: str | None = None
        for entry in block:
            if entry.startswith("worktree "):
                wt_path_str = entry.removeprefix("worktree ")
            elif entry.startswith("HEAD "):
                head_sha = entry.removeprefix("HEAD ")
            elif entry.startswith("branch "):
                ref = entry.removeprefix("branch ")
                if ref.startswith("refs/heads/"):
                    branch_name = ref.removeprefix("refs/heads/")
        if wt_path_str is None:
            continue
        wt_path = Path(wt_path_str).resolve()
        if wt_path == checkout_resolved:
            continue
        if issue_re.search(wt_path.name) or (branch_name is not None and issue_re.search(branch_name)):
            found.append((wt_path, head_sha, branch_name))
    return found


def _parse_branches(
    checkout: Path, issue_re: re.Pattern[str]
) -> list[tuple[Literal["local_branch", "remote_branch"], str, str, str]]:
    raw = git(checkout, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes/origin")
    found: list[tuple[Literal["local_branch", "remote_branch"], str, str, str]] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = line.split(" ", 1)
        if len(parts) != 2:
            continue
        refname, sha = parts
        if "agent-claims/" in refname or refname == "refs/remotes/origin/HEAD":
            continue
        if refname.startswith("refs/heads/"):
            short = refname.removeprefix("refs/heads/")
            if issue_re.search(short):
                found.append(("local_branch", short, short, sha))
        elif refname.startswith("refs/remotes/origin/"):
            short = refname.removeprefix("refs/remotes/origin/")
            if issue_re.search(short):
                found.append(("remote_branch", f"origin/{short}", short, sha))
    return found


def _fetch_claim_sha(checkout: Path, number: int) -> str | None:
    target_ref = f"refs/heads/agent-claims/issue-{number}"
    raw = git(checkout, "ls-remote", "origin", target_ref)
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == target_ref:
            return parts[0]
    return None


def _to_pull_request(
    pr: _GhPullRequestResponse,
    repo: str,
    sources: set[Literal["linked", "branch", "user"]],
) -> PullRequest:
    url_match = PR_URL_RE.fullmatch(pr.url)
    if url_match is None or url_match[1].casefold() != repo.casefold() or int(url_match[2]) != pr.number:
        raise FollowupError(f"PR URL が対象リポジトリと一致しません: {pr.url}")

    ordered_sources: list[Literal["linked", "branch", "user"]] = [
        s for s in ("linked", "branch", "user") if s in sources
    ]
    return PullRequest(
        number=pr.number,
        title=pr.title,
        state=pr.state,
        head_ref_name=pr.head_ref_name,
        head_ref_oid=pr.head_ref_oid,
        base_ref_name=pr.base_ref_name,
        is_cross_repository=pr.is_cross_repository,
        merge_commit=pr.merge_commit.oid if pr.merge_commit is not None else None,
        url=pr.url,
        commits=[commit.oid for commit in pr.commits],
        sources=ordered_sources,
    )


def _fetch_related_prs(
    repo: str,
    branch_names: Sequence[str],
    linked_prs: Sequence[int],
    extra_prs: Sequence[int],
) -> list[PullRequest]:
    pr_sources: dict[int, set[Literal["linked", "branch", "user"]]] = {}

    for branch in branch_names:
        items = _validate_gh_list(
            _PR_LIST_ADAPTER,
            gh_json(
                "pr",
                "list",
                "--repo",
                repo,
                "--state",
                "all",
                "--head",
                branch,
                "--limit",
                str(PR_LIST_LIMIT),
                "--json",
                PR_LIST_FIELDS,
            ),
            "gh pr list の応答",
        )
        if len(items) >= PR_LIST_LIMIT:
            raise FollowupError(f"gh pr list --head {branch} が上限 ({PR_LIST_LIMIT}) に達しました")
        for item in items:
            if item.head_ref_name != branch:
                continue
            pr_sources.setdefault(item.number, set()).add("branch")

    source_pairs: tuple[tuple[Literal["linked", "user"], Sequence[int]], ...] = (
        ("linked", linked_prs),
        ("user", extra_prs),
    )
    for source_name, numbers in source_pairs:
        for num in numbers:
            pr_sources.setdefault(num, set()).add(source_name)

    related: list[PullRequest] = []
    for num in sorted(pr_sources):
        pr_model = _validate_gh_model(
            _GhPullRequestResponse,
            gh_json("pr", "view", str(num), "--repo", repo, "--json", PR_FIELDS),
            "gh pr view の応答",
        )
        related.append(_to_pull_request(pr_model, repo, pr_sources[num]))
    return related


def _fetch_mentioned_prs(repo: str, number: int, related_numbers: set[int]) -> list[int]:
    events = gh_json("api", f"repos/{repo}/issues/{number}/timeline", "--paginate")
    if not isinstance(events, list):
        raise FollowupError("timeline の応答が配列ではありません")
    mentioned: list[int] = []
    seen: set[int] = set()
    for raw_event in cast("list[Any]", events):
        if not isinstance(raw_event, dict) or cast("dict[str, Any]", raw_event).get("event") != "cross-referenced":
            continue
        try:
            event = _GhTimelineEvent.model_validate(raw_event)
        except ValidationError:
            continue
        if event.source is None or event.source.issue is None:
            continue
        issue_obj = event.source.issue
        pr_info = issue_obj.pull_request
        if pr_info is None:
            continue
        if (
            issue_obj.repository is not None
            and issue_obj.repository.full_name is not None
            and issue_obj.repository.full_name.casefold() != repo.casefold()
        ):
            continue
        html_url = pr_info.html_url
        if html_url is not None and (url_match := PR_URL_RE.fullmatch(html_url)):
            if url_match[1].casefold() != repo.casefold():
                continue
        pr_num = issue_obj.number
        if pr_num in related_numbers or pr_num in seen:
            continue
        seen.add(pr_num)
        mentioned.append(pr_num)
    return mentioned


_QUOTE_PREFIX = re.compile(r"^ {0,3}> ?")
_LIST_PREFIX = re.compile(r"^ {0,3}(?:[-*+]|[0-9]{1,9}[.)])(?P<padding> {1,4}(?=[^ ])| |$)")
_FENCE_OPEN = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,})(?P<info>.*)$")
_FENCE_CLOSE = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,}) *$")
_COMMENT_OPEN = re.compile(r"^ {0,3}<!--")
_COMMENT_MARKER = re.compile(r"<!--|-->")
_PARAGRAPH_BREAK = re.compile(r"^ {0,3}(?:#{1,6}(?: |$)|(?:=+|-+) *$)")
_THEMATIC_BREAK = re.compile(r"^ {0,3}(?P<marker>[-*_])(?: *(?P=marker)){2,} *$")
_RELATION_LINE = re.compile(
    r"^ {0,3}(?:refs|clos(?:e|es|ed)|fix(?:es|ed)?|resolv(?:e|es|ed)):?[ \t]+(?P<refs>.+)$",
    re.ASCII | re.IGNORECASE,
)
_REF_SEP = re.compile(r"[ \t]*,[ \t]*|[ \t]+")
_REF_REPO = r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+"
_ISSUE_REF = re.compile(
    rf"(?:https://github\.com/(?P<url_repo>{_REF_REPO})/issues/|(?P<short_repo>{_REF_REPO})?#)"
    r"(?P<number>[1-9][0-9]*)(?![0-9])(?(url_repo)/?)"
)


def _continue_ref_containers(line: str, containers: Sequence[int | None]) -> tuple[str, int]:
    """既存の引用・リストのうち、この行でも明示的に続いている深さを返す。"""
    for depth, indent in enumerate(containers):
        if indent is None and (quote := _QUOTE_PREFIX.match(line)):
            line = line[quote.end() :]
        elif indent is not None and (not line.strip(" ") or line.startswith(" " * indent)):
            line = line[indent:]
        else:
            return line, depth
    return line, len(containers)


def _top_level_ref_lines(body: str) -> Iterator[str | None]:
    """最上位の段落の行を元のテキストで返す。段落の区切りは None。"""
    # None は引用、整数は親コンテナからリスト内容までの字下げ幅。
    containers: list[int | None] = []
    # 直前の行がコンテナ内の段落の一部なら、接頭辞のない行も遅延継続できる。
    can_continue_lazily = False
    fence: str | None = None
    in_comment = False
    for raw in body.split("\n"):
        line = raw.removesuffix("\r")
        rest, depth = _continue_ref_containers(line.expandtabs(4), containers)
        if depth < len(containers):
            # コンテナを抜けると、その中のフェンスとコメントブロックも終わる。
            fence = None
            in_comment = False
        if fence is not None:
            if (close := _FENCE_CLOSE.match(rest)) and close["marker"].startswith(fence):
                fence = None
            yield None
            continue
        if in_comment:
            in_comment = "-->" not in rest
            yield None
            continue

        # この行の接頭辞から始まる新しいコンテナ。水平線はリスト項目より優先する。
        opened: list[int | None] = []
        while (thematic_break := _THEMATIC_BREAK.match(rest)) is None:
            if quote := _QUOTE_PREFIX.match(rest):
                opened.append(None)
                rest = rest[quote.end() :]
            elif item := _LIST_PREFIX.match(rest):
                content = rest[item.end() :]
                opened.append(item.end() if content.strip(" ") else item.start("padding") + 1)
                rest = content
            else:
                break
        # issue_format.scan_lines と同じ記号・長さ・字下げの条件。backtick の info に backtick は不可。
        if (start := _FENCE_OPEN.match(rest)) and not (start["marker"][0] == "`" and "`" in start["info"]):
            fence = start["marker"]

        # 行頭の HTML コメントブロックだけが後続行を隠す。行中の記号はその行だけを除く。
        comment_start = _COMMENT_OPEN.match(rest)
        if comment_start is not None:
            in_comment = "-->" not in rest[comment_start.end() :]
        block_break = (
            fence is not None
            or comment_start is not None
            or not rest.strip(" ")
            or _PARAGRAPH_BREAK.match(rest) is not None
            or thematic_break is not None
        )
        if depth < len(containers) and can_continue_lazily and not opened and not block_break:
            # 接頭辞がなくても、空行や新しいブロックのない段落は同じコンテナ内。
            yield None
            continue
        containers[depth:] = opened
        can_continue_lazily = bool(containers) and not block_break
        yield None if containers or block_break or _COMMENT_MARKER.search(rest) else line


def _declares_issue_ref(body: str | None, repo: str, number: int) -> bool:
    """関係の宣言（Refs または closing キーワード）だけの段落で対象 Issue を探す。"""
    target_repo, target_number = repo.casefold(), str(number)
    only_relations = True
    found = False
    for line in _top_level_ref_lines(body or ""):
        if line is None:
            if only_relations and found:
                return True
            only_relations, found = True, False
        elif only_relations:
            relation = _RELATION_LINE.fullmatch(line.rstrip(" \t"))
            if relation is None:
                only_relations = False
                continue
            for token in _REF_SEP.split(relation["refs"]):
                ref = _ISSUE_REF.fullmatch(token)
                if ref is None:
                    only_relations = False
                    break
                ref_repo = ref["url_repo"] or ref["short_repo"] or repo
                if ref_repo.casefold() == target_repo and ref["number"] == target_number:
                    found = True
    return only_relations and found


def _fetch_open_prs(repo: str, number: int, issue_re: re.Pattern[str]) -> list[OpenPullRequest]:
    items = _validate_gh_list(
        _OPEN_PR_LIST_ADAPTER,
        gh_json(
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--limit",
            str(PR_LIST_LIMIT),
            "--json",
            OPEN_PR_FIELDS,
        ),
        "open PR 一覧の応答",
    )
    if len(items) >= PR_LIST_LIMIT:
        raise FollowupError(f"open PR の件数が上限 ({PR_LIST_LIMIT}) に達したため全件取得できません")

    matched: list[OpenPullRequest] = []
    for item in items:
        reasons: list[OpenPrReason] = []
        if any(
            ref.number == number and _ref_matches_repo(ref, repo) for ref in (item.closing_issues_references or ())
        ):
            reasons.append("closing")
        if issue_re.search(item.head_ref_name):
            reasons.append("branch")
        if _declares_issue_ref(item.body, repo, number):
            reasons.append("refs")

        if reasons:
            matched.append(
                OpenPullRequest(
                    number=item.number,
                    title=item.title,
                    url=item.url,
                    head_ref_name=item.head_ref_name,
                    head_ref_oid=item.head_ref_oid,
                    is_cross_repository=item.is_cross_repository,
                    matched_by=reasons,
                )
            )
    return matched


def _classify_resources(
    worktrees: Sequence[tuple[Path, str, str | None]],
    branches: Sequence[tuple[Literal["local_branch", "remote_branch"], str, str, str]],
    related_prs: Sequence[PullRequest],
    own: Own,
) -> list[Resource]:
    own_worktrees = {str(Path(p).resolve()) for p in own.worktrees}
    own_branches = set(own.branches)

    non_cross_prs = [pr for pr in related_prs if not pr.is_cross_repository]
    open_prs = [pr for pr in non_cross_prs if pr.state == "OPEN"]
    merged_prs = [(pr, set(pr.commits) | {pr.head_ref_oid}) for pr in non_cross_prs if pr.state == "MERGED"]

    resources: list[Resource] = []

    for wt_path, head_sha, wt_branch in worktrees:
        wt_str = str(wt_path)
        if wt_str in own_worktrees:
            resources.append(Resource(kind="worktree", name=wt_str, sha=head_sha, classification="own", pr=None))
            continue
        try:
            status = git(wt_path, "status", "--porcelain")
        except FollowupError:
            resources.append(Resource(kind="worktree", name=wt_str, sha=head_sha, classification="dirty", pr=None))
            continue
        if status.strip("\r\n") != "":
            resources.append(Resource(kind="worktree", name=wt_str, sha=head_sha, classification="dirty", pr=None))
            continue
        open_match = next(
            (
                pr
                for pr in open_prs
                if pr.head_ref_oid == head_sha and (wt_branch is None or wt_branch == pr.head_ref_name)
            ),
            None,
        )
        if open_match is not None:
            resources.append(
                Resource(kind="worktree", name=wt_str, sha=head_sha, classification="open_pr", pr=open_match.number)
            )
            continue
        merged_match = next(
            (
                pr
                for pr, shas in merged_prs
                if head_sha in shas and (wt_branch is None or wt_branch == pr.head_ref_name)
            ),
            None,
        )
        if merged_match is not None:
            resources.append(
                Resource(kind="worktree", name=wt_str, sha=head_sha, classification="merged", pr=merged_match.number)
            )
            continue
        resources.append(Resource(kind="worktree", name=wt_str, sha=head_sha, classification="unknown", pr=None))

    for kind, display_name, short_name, sha in branches:
        if short_name in own_branches:
            resources.append(Resource(kind=kind, name=display_name, sha=sha, classification="own", pr=None))
            continue
        open_match = next(
            (pr for pr in open_prs if pr.head_ref_name == short_name and pr.head_ref_oid == sha),
            None,
        )
        if open_match is not None:
            resources.append(
                Resource(kind=kind, name=display_name, sha=sha, classification="open_pr", pr=open_match.number)
            )
            continue
        merged_match = next(
            (pr for pr, shas in merged_prs if pr.head_ref_name == short_name and sha in shas),
            None,
        )
        if merged_match is not None:
            resources.append(
                Resource(kind=kind, name=display_name, sha=sha, classification="merged", pr=merged_match.number)
            )
            continue
        resources.append(Resource(kind=kind, name=display_name, sha=sha, classification="unknown", pr=None))

    return resources


def _merge_open_prs(
    searched_open_prs: Sequence[OpenPullRequest],
    related_prs: Sequence[PullRequest],
) -> list[OpenPullRequest]:
    by_number: dict[int, OpenPullRequest] = {pr.number: pr for pr in searched_open_prs}
    for pr in related_prs:
        if pr.state != "OPEN":
            continue
        existing = by_number.get(pr.number)
        if existing is None:
            matched_by: list[OpenPrReason] = [*pr.sources]
            by_number[pr.number] = OpenPullRequest(
                number=pr.number,
                title=pr.title,
                url=pr.url,
                head_ref_name=pr.head_ref_name,
                head_ref_oid=pr.head_ref_oid,
                is_cross_repository=pr.is_cross_repository,
                matched_by=matched_by,
            )
        else:
            merged_reasons = list(existing.matched_by)
            for source in pr.sources:
                if source not in merged_reasons:
                    merged_reasons.append(source)
            if len(merged_reasons) != len(existing.matched_by):
                by_number[pr.number] = existing.model_copy(update={"matched_by": merged_reasons})
    return list(by_number.values())


def collect(
    issue: IssueFacts,
    checkout: Path,
    own: Own,
    extra_prs: list[int],
    *,
    prefetched_issue: tuple[IssueFacts, list[int]] | None = None,
) -> Collected:
    """Collect current Issue, related PRs, open PRs, claim, and local/remote Git resources."""
    if prefetched_issue is None:
        updated_issue, linked_prs = _fetch_issue(issue.repo, issue.number)
    else:
        updated_issue, linked_prs = prefetched_issue
    issue_re = re.compile(rf"(?<![0-9A-Za-z])issue-{updated_issue.number}(?![0-9])")

    worktrees = _parse_worktrees(checkout, issue_re)
    branches = _parse_branches(checkout, issue_re)
    branch_names = list(dict.fromkeys([*(short for _, _, short, _ in branches), *own.branches]))

    claim_sha = _fetch_claim_sha(checkout, updated_issue.number)
    related_prs = _fetch_related_prs(updated_issue.repo, branch_names, linked_prs, extra_prs)
    mentioned_prs = _fetch_mentioned_prs(updated_issue.repo, updated_issue.number, {pr.number for pr in related_prs})
    searched_open_prs = _fetch_open_prs(updated_issue.repo, updated_issue.number, issue_re)
    open_prs = _merge_open_prs(searched_open_prs, related_prs)
    resources = _classify_resources(worktrees, branches, related_prs, own)

    return Collected(
        issue=updated_issue,
        related_prs=related_prs,
        mentioned_prs=mentioned_prs,
        open_prs=open_prs,
        claim_sha=claim_sha,
        resources=resources,
        own=own,
        collected_at=datetime.now(UTC).isoformat(),
    )


def verdict_of(
    collected: Collected,
    *,
    count_own_prs: bool,
    require_board_child_claim: bool = False,
) -> tuple[Literal["ok", "open_pr", "blocked", "closed"], list[str]]:
    """Evaluate open PRs, claims, dirty/unknown resources, and Issue state."""
    if count_own_prs:
        relevant_open_prs = collected.open_prs
    else:
        own_branches = set(collected.own.branches)
        relevant_open_prs = [
            pr for pr in collected.open_prs if pr.is_cross_repository or pr.head_ref_name not in own_branches
        ]

    if relevant_open_prs:
        reasons = [f"open_pr #{pr.number} ({pr.head_ref_name}): {pr.url}" for pr in relevant_open_prs]
        return "open_pr", reasons

    block_reasons: list[str] = []
    if collected.claim_sha is not None and collected.claim_sha != collected.own.claim_sha:
        block_reasons.append(f"claim: {collected.claim_sha}")
    elif require_board_child_claim and collected.issue.is_board_child:
        if collected.own.claim_sha is None:
            block_reasons.append("claim: ボードの子には自分の claim の登録が必要です")
        elif collected.claim_sha is None:
            block_reasons.append(f"claim: remote に自分の claim ({collected.own.claim_sha}) がありません")
    for resource in collected.resources:
        if resource.classification in ("dirty", "unknown"):
            block_reasons.append(f"{resource.kind} {resource.name} ({resource.sha}) [{resource.classification}]")
    if block_reasons:
        return "blocked", block_reasons

    if collected.issue.state == "CLOSED":
        return "closed", [f"issue {collected.issue.url} is CLOSED"]

    return "ok", []


def _route_from_collected(
    collected: Collected,
) -> tuple[Literal["open_pr", "blocked", "followup", "initial"], list[str]]:
    verdict, reasons = verdict_of(collected, count_own_prs=True, require_board_child_claim=False)
    if verdict == "open_pr":
        return "open_pr", reasons
    if verdict == "blocked":
        return "blocked", reasons
    if any(pr.state == "MERGED" for pr in collected.related_prs):
        return "followup", []
    return "initial", []


def _cmd_survey(args: argparse.Namespace) -> int:
    state_path: Path = args.state
    if state_path.exists():
        raise FollowupError(f"state ファイルが既に存在します: {state_path}")

    remaining_input, raw_prs = _extract_pr_args(args.input)
    cwd = Path.cwd()
    try:
        parsed = _resolve_issue.parse_input(remaining_input, cwd)
        registry = load_registry(args.registry)
        entry, number = cast("tuple[Entry, int]", _resolve_issue.resolve_target(parsed.reference, registry, cwd))
    except (ValueError, WorkspaceError) as exc:
        raise FollowupError(str(exc)) from exc

    extra_prs = _parse_pr_values(raw_prs, entry.repo)
    checkout = entry.path.resolve()
    if not checkout.is_dir():
        raise FollowupError(f"対象の checkout がありません: {checkout}")

    own = Own()
    prior_claim_sha: str | None = None
    if args.resume_state is not None:
        prior = load_state(args.resume_state)
        if prior.issue.repo.casefold() != entry.repo.casefold() or prior.issue.number != number:
            raise FollowupError(
                f"resume-state の対象 ({prior.issue.repo}#{prior.issue.number}) が "
                f"指定された対象 ({entry.repo}#{number}) と一致しません"
            )
        own = Own(worktrees=list(prior.own.worktrees), branches=list(prior.own.branches), claim_sha=None)
        prior_claim_sha = prior.own.claim_sha
        extra_prs = list(dict.fromkeys([*prior.user_prs, *extra_prs]))

    seed_issue = IssueFacts(
        repo=entry.repo,
        number=number,
        url=f"https://github.com/{entry.repo}/issues/{number}",
        state="OPEN",
        title="",
    )
    collected = collect(seed_issue, checkout, own, extra_prs)
    if prior_claim_sha is not None and collected.claim_sha == prior_claim_sha:
        own = own.model_copy(update={"claim_sha": prior_claim_sha})
        collected = collected.model_copy(update={"own": own})
    route, reasons = _route_from_collected(collected)

    state = State(
        issue=collected.issue,
        checkout=str(checkout),
        user_prs=extra_prs,
        related_prs=collected.related_prs,
        mentioned_prs=collected.mentioned_prs,
        open_prs=collected.open_prs,
        claim_sha=collected.claim_sha,
        resources=collected.resources,
        own=collected.own,
        route=route,
        reasons=reasons,
        collected_at=collected.collected_at,
    )
    save_state(state_path, state, exclusive=True)
    print(state.model_dump_json())
    return 0


def _cmd_register(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.worktree is None and args.claim_sha is None:
        parser.error("--worktree と --claim-sha の少なくとも一方を指定してください")

    state = load_state(args.state)
    new_worktrees = list(state.own.worktrees)
    new_branches = list(state.own.branches)
    new_claim_sha = state.own.claim_sha

    if args.worktree is not None:
        wt_arg: Path = args.worktree
        if not wt_arg.is_absolute():
            raise FollowupError(f"--worktree は絶対パスで指定してください: {wt_arg}")
        wt_resolved = str(wt_arg.resolve())
        if not Path(wt_resolved).is_dir():
            raise FollowupError(f"worktree が存在しません: {wt_resolved}")
        branch_name = git(Path(wt_resolved), "rev-parse", "--abbrev-ref", "HEAD")

        existing_names = {r.name for r in state.resources}
        existing_worktrees = {str(Path(r.name).resolve()) for r in state.resources if r.kind == "worktree"}
        existing_branches = {
            r.name.removeprefix("origin/") if r.kind == "remote_branch" else r.name
            for r in state.resources
            if r.kind in ("local_branch", "remote_branch")
        }
        if str(wt_arg) in existing_names or wt_resolved in existing_worktrees:
            raise FollowupError(f"survey 時点に既に存在していた worktree は登録できません: {wt_resolved}")
        if branch_name != "HEAD" and branch_name in existing_branches:
            raise FollowupError(f"survey 時点に既に存在していた branch は登録できません: {branch_name}")

        if wt_resolved not in new_worktrees:
            new_worktrees.append(wt_resolved)
        if branch_name != "HEAD" and branch_name not in new_branches:
            new_branches.append(branch_name)

    if args.claim_sha is not None:
        claim_sha = args.claim_sha.strip()
        if not claim_sha:
            raise FollowupError("--claim-sha が空です")
        if not FULL_SHA_RE.fullmatch(claim_sha):
            raise FollowupError(f"--claim-sha の形式が不正です（完全な 16 進数 SHA を指定してください）: {claim_sha}")
        if state.claim_sha is not None:
            raise FollowupError(f"survey 時点に既に claim が存在します: {state.claim_sha}")
        if state.own.claim_sha is not None:
            raise FollowupError(f"own.claim_sha は既に登録されています: {state.own.claim_sha}")
        new_claim_sha = claim_sha.lower()

    updated = state.model_copy(
        update={
            "own": Own(worktrees=new_worktrees, branches=new_branches, claim_sha=new_claim_sha),
        }
    )
    save_state(args.state, updated, exclusive=False)
    print(updated.model_dump_json())
    return 0


def _cmd_recheck(args: argparse.Namespace) -> int:
    state = load_state(args.state)
    collected = collect(state.issue, Path(state.checkout), state.own, state.user_prs)
    verdict, reasons = verdict_of(collected, count_own_prs=False, require_board_child_claim=True)
    output = RecheckOutput(
        verdict=verdict,
        reasons=reasons,
        resources=collected.resources,
        open_prs=collected.open_prs,
        claim_sha=collected.claim_sha,
    )
    print(output.model_dump_json())
    return 0


def _refuse_finish(reason: str) -> int:
    output = FinishOutput(status="refused", comment_url=None, closed=False, reason=reason)
    print(output.model_dump_json())
    print(f"followup: {reason}", file=sys.stderr)
    return 2


def _request_digest(request: FinishRequest) -> str:
    canonical = json.dumps(request.model_dump(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _escape_table_cell(value: str) -> str:
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.replace("|", "\\|").replace("\n", "<br>")


def _format_option_value(value: str | bool | int | float | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _render_finish_comment(request: FinishRequest, marker: str) -> str:
    lines: list[str] = ["## マージ後の残作業の記録", "", "### 残作業", ""]
    if request.items:
        lines.extend(["| 項目 | 種別 | 状態 | 根拠 |", "| --- | --- | --- | --- |"])
        for item in request.items:
            lines.append(
                f"| {_escape_table_cell(item.title)} | {item.kind} | {item.status} "
                f"| {_escape_table_cell(item.evidence)} |"
            )
    else:
        lines.append("なし")

    lines.extend(["", "### 受け入れ条件", "", "| 条件 | 状態 | 根拠 |", "| --- | --- | --- |"])
    for acc in request.acceptance:
        lines.append(f"| {_escape_table_cell(acc.criterion)} | {acc.status} | {_escape_table_cell(acc.evidence)} |")

    lines.extend(["", "### オプション", ""])
    if request.options:
        lines.extend(["| オプション | 値 | 適用 | 理由 |", "| --- | --- | --- | --- |"])
        for opt in request.options:
            applied = "true" if opt.applied else "false"
            val = _format_option_value(opt.value)
            lines.append(
                f"| {_escape_table_cell(opt.name)} | {_escape_table_cell(val)} "
                f"| {applied} | {_escape_table_cell(opt.reason)} |"
            )
    else:
        lines.append("なし")

    lines.extend(["", "### 作成した PR", ""])
    if request.prs:
        lines.extend(f"- {pr_url}" for pr_url in request.prs)
    else:
        lines.append("なし")

    lines.extend(["", "### 次の操作", "", request.next if request.next is not None else "なし", "", marker])
    return "\n".join(lines) + "\n"


def _find_existing_record_comment(repo: str, number: int, marker: str) -> str | None:
    comments = _validate_gh_list(
        _COMMENT_LIST_ADAPTER,
        gh_json("api", f"repos/{repo}/issues/{number}/comments", "--paginate"),
        "Issue コメント一覧の応答",
    )
    for comment in comments:
        if comment.body is None:
            continue
        if any(line.rstrip("\r") == marker for line in comment.body.splitlines()):
            url = comment.html_url or comment.url
            if not url:
                raise FollowupError("既存の記録コメントに URL がありません")
            return url
    return None


def _post_finish_comment(repo: str, number: int, body: str) -> str:
    tmp_path: Path | None = None
    try:
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".md", delete=False) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(body)
                tmp.flush()
        except OSError as exc:
            raise FollowupError(f"コメント用一時ファイルを作成できません: {exc}") from exc
        stdout = _run_gh("issue", "comment", str(number), "--repo", repo, "--body-file", str(tmp_path))
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if not lines:
        raise FollowupError("gh issue comment の出力に URL がありません")
    return lines[-1]


def _check_close_preconditions(request: FinishRequest, collected: Collected) -> str | None:
    reasons: list[str] = []
    for acc in request.acceptance:
        if acc.status == "unverified":
            reasons.append(f"受け入れ条件が unverified です: {acc.criterion}")
        elif not acc.evidence.strip():
            reasons.append(f"受け入れ条件の evidence が空です: {acc.criterion}")
    for item in request.items:
        if item.status == "not_done":
            reasons.append(f"残作業が not_done です: {item.title}")
    if request.next is not None:
        reasons.append(f"次の操作が残っています: {request.next}")
    if collected.issue.state != "OPEN":
        reasons.append(f"Issue が OPEN ではありません: {collected.issue.state}")
    for open_pr in collected.open_prs:
        reasons.append(f"OPEN の PR が残っています (#{open_pr.number}): {open_pr.url}")
    if reasons:
        return "; ".join(reasons)

    for pr_url in request.prs:
        pr_state = _validate_gh_model(
            _GhPullRequestStateResponse,
            gh_json("pr", "view", pr_url, "--repo", collected.issue.repo, "--json", "state"),
            "gh pr view の応答",
        )
        if pr_state.state != "MERGED":
            reasons.append(f"PR が MERGED ではありません ({pr_state.state}): {pr_url}")
    return "; ".join(reasons) if reasons else None


def _cmd_finish(args: argparse.Namespace) -> int:
    request = load_finish_request(args.request)
    state_path = Path(request.state)
    if not state_path.is_absolute():
        raise FollowupError(f"state は絶対パスで指定してください: {request.state}")
    state = load_state(state_path)

    for pr_url in request.prs:
        url_match = PR_URL_RE.fullmatch(pr_url)
        if url_match is None or url_match[1].casefold() != state.issue.repo.casefold():
            raise FollowupError(f"prs の URL が不正または対象リポジトリと一致しません: {pr_url}")

    issue_resp = _fetch_issue_response(state.issue.repo, state.issue.number)
    if issue_resp.number != state.issue.number or issue_resp.url != state.issue.url:
        return _refuse_finish(
            f"Issue の URL または番号が state と一致しません: expected {state.issue.url}, got {issue_resp.url}"
        )
    prefetched_issue = _parse_issue_facts(state.issue.repo, state.issue.number, issue_resp)

    collected = collect(
        state.issue,
        Path(state.checkout),
        state.own,
        state.user_prs,
        prefetched_issue=prefetched_issue,
    )
    verdict, reasons = verdict_of(collected, count_own_prs=False, require_board_child_claim=True)
    if verdict in ("blocked", "open_pr"):
        return _refuse_finish("; ".join(reasons))

    if request.close:
        close_reason = _check_close_preconditions(request, collected)
        if close_reason is not None:
            return _refuse_finish(close_reason)

    marker = f"<!-- issue-followup-after-merge:record {_request_digest(request)} -->"
    existing_url = _find_existing_record_comment(state.issue.repo, state.issue.number, marker)
    if existing_url is not None:
        status: Literal["posted", "already_posted"] = "already_posted"
        comment_url = existing_url
    else:
        body = _render_finish_comment(request, marker)
        comment_url = _post_finish_comment(state.issue.repo, state.issue.number, body)
        status = "posted"

    closed = False
    if request.close:
        _run_gh("issue", "close", str(state.issue.number), "--repo", state.issue.repo, "--reason", "completed")
        closed_issue, _ = _fetch_issue(state.issue.repo, state.issue.number)
        if closed_issue.state != "CLOSED":
            raise FollowupError(f"gh issue close 後も Issue が CLOSED ではありません: {closed_issue.state}")
        closed = True

    output = FinishOutput(status=status, comment_url=comment_url, closed=closed, reason=None)
    print(output.model_dump_json())
    return 0


def _build_parser() -> tuple[argparse.ArgumentParser, argparse.ArgumentParser]:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    survey_parser = subparsers.add_parser("survey", help="Collect Issue, PR, claim, and resource facts.")
    survey_parser.add_argument("--state", type=Path, required=True, help="Output state JSON path.")
    survey_parser.add_argument("--resume-state", type=Path, default=None, help="Prior run state JSON path.")
    survey_parser.add_argument("--registry", type=Path, default=None, help="projects.toml path.")
    survey_parser.add_argument("input", help="Issue reference and options string.")

    register_parser = subparsers.add_parser("register", help="Record own worktree/branch/claim in state.")
    register_parser.add_argument("--state", type=Path, required=True, help="State JSON path.")
    register_parser.add_argument("--worktree", type=Path, default=None, help="Absolute path of own worktree.")
    register_parser.add_argument("--claim-sha", type=str, default=None, help="SHA of own claim commit.")

    recheck_parser = subparsers.add_parser("recheck", help="Re-collect facts and check for conflicts.")
    recheck_parser.add_argument("--state", type=Path, required=True, help="State JSON path.")

    finish_parser = subparsers.add_parser("finish", help="Post follow-up record comment and optionally close Issue.")
    finish_parser.add_argument("--request", type=Path, required=True, help="Finish request JSON path.")

    return parser, register_parser


def main() -> int:
    parser, register_parser = _build_parser()
    args = parser.parse_args()
    try:
        if args.command == "survey":
            return _cmd_survey(args)
        if args.command == "register":
            return _cmd_register(args, register_parser)
        if args.command == "recheck":
            return _cmd_recheck(args)
        if args.command == "finish":
            return _cmd_finish(args)
        raise FollowupError(f"未知のコマンドです: {args.command}")
    except (FollowupError, ValidationError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        print(f"followup: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
