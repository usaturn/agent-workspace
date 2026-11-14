#!/usr/bin/env python3
"""Survey, register, and recheck follow-up state for Issues with merged PRs."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[4]
ISSUE_TO_PR_SCRIPTS = ROOT / ".agents" / "skills" / "issue-to-pr" / "scripts"
for _path in (ROOT, ISSUE_TO_PR_SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from tools.workspace import Entry, Registry, WorkspaceError, load_registry  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable

    class ParsedInput(BaseModel):
        reference: str
        loop_args: list[str] | None
        implement: str | None
        spec_review: str | None
        design_review: str | None

    parse_input: Callable[[str, Path], ParsedInput]
    resolve_target: Callable[[str, Registry, Path], tuple[Entry, int]]
else:
    from resolve_issue import ParsedInput, parse_input, resolve_target  # noqa: E402

PR_LIST_LIMIT = 1000
ISSUE_URL_RE = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/issues/([1-9][0-9]*)/?")
PR_URL_RE = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/pull/([1-9][0-9]*)/?")
POSITIVE_INT_RE = re.compile(r"[1-9][0-9]*")

ISSUE_FIELDS = "number,title,body,state,stateReason,url,closedByPullRequestsReferences"
PR_FIELDS = "number,state,headRefName,headRefOid,baseRefName,isCrossRepository,mergeCommit,url,commits"
OPEN_PR_FIELDS = "number,title,body,headRefName,headRefOid,url,closingIssuesReferences"


class FollowupError(Exception):
    """Input, Git, GitHub API, or guard refusal error."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class IssueFacts(_StrictModel):
    repo: str
    number: int = Field(gt=0)
    url: str
    state: Literal["OPEN", "CLOSED"]
    title: str


class PullRequest(_StrictModel):
    number: int = Field(gt=0)
    state: Literal["OPEN", "CLOSED", "MERGED"]
    head_ref_name: str
    head_ref_oid: str
    base_ref_name: str
    is_cross_repository: bool
    merge_commit: str | None
    url: str
    commits: list[str]
    sources: list[Literal["linked", "branch", "user"]]


class OpenPullRequest(_StrictModel):
    number: int = Field(gt=0)
    title: str
    url: str
    head_ref_name: str
    head_ref_oid: str
    matched_by: list[Literal["closing", "branch", "mention"]]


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


class State(_StrictModel):
    issue: IssueFacts
    checkout: str
    related_prs: list[PullRequest]
    mentioned_prs: list[int]
    open_prs: list[OpenPullRequest]
    claim_sha: str | None
    resources: list[Resource]
    own: Own
    route: Literal["open_pr", "blocked", "followup", "initial"]
    reasons: list[str]
    collected_at: str


class Collected(_StrictModel):
    issue: IssueFacts
    related_prs: list[PullRequest]
    mentioned_prs: list[int]
    open_prs: list[OpenPullRequest]
    claim_sha: str | None
    resources: list[Resource]
    own: Own
    collected_at: str


class RecheckOutput(_StrictModel):
    verdict: Literal["ok", "open_pr", "blocked", "closed"]
    reasons: list[str]
    resources: list[Resource]
    open_prs: list[OpenPullRequest]
    claim_sha: str | None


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
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise FollowupError(f"git {' '.join(args)} に失敗: {detail}")
    return result.stdout.rstrip("\n")


def _as_dict(value: object, context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FollowupError(f"{context} がオブジェクトではありません")
    return cast(dict[str, Any], value)


def _as_list(value: object, context: str) -> list[Any]:
    if not isinstance(value, list):
        raise FollowupError(f"{context} が配列ではありません")
    return cast(list[Any], value)


def _opt_dict(value: object) -> dict[str, Any] | None:
    return cast(dict[str, Any], value) if isinstance(value, dict) else None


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
        items.extend(_as_list(chunk, f"gh {' '.join(args)} のページ出力"))
        idx = end
    return items


def gh_json(*args: str) -> Any:
    """Run gh and parse its JSON output, raising FollowupError on failure."""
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
    text = result.stdout.strip()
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
    except OSError as exc:
        raise FollowupError(f"state ファイルを読めません: {path} ({exc})") from exc
    try:
        return State.model_validate_json(text)
    except ValidationError as exc:
        raise FollowupError(f"state ファイルの形式が不正です: {path} ({exc})") from exc


def save_state(path: Path, state: State, *, exclusive: bool) -> None:
    """Atomically write State JSON via a unique temporary file."""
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


def _ref_matches_repo(ref: dict[str, Any], repo: str) -> bool:
    repository = _opt_dict(ref.get("repository"))
    if repository is not None:
        owner = _opt_dict(repository.get("owner"))
        name = repository.get("name")
        if owner is not None and isinstance(owner.get("login"), str) and isinstance(name, str):
            return f"{owner['login']}/{name}".casefold() == repo.casefold()
    url = ref.get("url")
    if isinstance(url, str):
        if m := PR_URL_RE.fullmatch(url):
            return m[1].casefold() == repo.casefold()
        if m := ISSUE_URL_RE.fullmatch(url):
            return m[1].casefold() == repo.casefold()
    return True


def _fetch_issue(repo: str, number: int) -> tuple[IssueFacts, list[int]]:
    raw = _as_dict(
        gh_json("issue", "view", str(number), "--repo", repo, "--json", ISSUE_FIELDS),
        "gh issue view の応答",
    )
    raw_number = raw.get("number")
    url = raw.get("url")
    state = raw.get("state")
    title = raw.get("title")
    if not isinstance(raw_number, int) or not isinstance(url, str) or not isinstance(title, str):
        raise FollowupError("gh issue view の応答フィールドが不正です")
    url_match = ISSUE_URL_RE.fullmatch(url)
    if (
        raw_number != number
        or url_match is None
        or url_match[1].casefold() != repo.casefold()
        or url != f"https://github.com/{url_match[1]}/issues/{number}"
    ):
        raise FollowupError("応答は指定した Issue ではありません（PR または URL/番号の不一致）")
    if state not in ("OPEN", "CLOSED"):
        raise FollowupError(f"Issue の state が不正です: {state}")

    linked_prs: list[int] = []
    refs_raw = raw.get("closedByPullRequestsReferences")
    if refs_raw is not None:
        for raw_item in _as_list(refs_raw, "closedByPullRequestsReferences"):
            item = _as_dict(raw_item, "closedByPullRequestsReferences の要素")
            pr_num = item.get("number")
            if not isinstance(pr_num, int) or pr_num <= 0:
                raise FollowupError("closedByPullRequestsReferences の要素が不正です")
            if _ref_matches_repo(item, repo) and pr_num not in linked_prs:
                linked_prs.append(pr_num)

    return IssueFacts(repo=repo, number=number, url=url, state=state, title=title), linked_prs


def _parse_worktrees(checkout: Path, issue_re: re.Pattern[str]) -> list[tuple[Path, str, str | None]]:
    checkout_resolved = checkout.resolve()
    raw = git(checkout, "worktree", "list", "--porcelain")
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
        if issue_re.search(wt_path.name):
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


def _parse_pr_record(
    raw: dict[str, Any],
    repo: str,
    sources: set[Literal["linked", "branch", "user"]],
) -> PullRequest:
    number = raw.get("number")
    state = raw.get("state")
    head_ref_name = raw.get("headRefName")
    head_ref_oid = raw.get("headRefOid")
    base_ref_name = raw.get("baseRefName")
    is_cross_repo = raw.get("isCrossRepository")
    url = raw.get("url")
    if (
        not isinstance(number, int)
        or number <= 0
        or state not in ("OPEN", "CLOSED", "MERGED")
        or not isinstance(head_ref_name, str)
        or not isinstance(head_ref_oid, str)
        or not isinstance(base_ref_name, str)
        or not isinstance(is_cross_repo, bool)
        or not isinstance(url, str)
    ):
        raise FollowupError("PR 応答のフィールドが不正です")
    url_match = PR_URL_RE.fullmatch(url)
    if url_match is None or url_match[1].casefold() != repo.casefold() or int(url_match[2]) != number:
        raise FollowupError(f"PR URL が対象リポジトリと一致しません: {url}")

    merge_commit_raw = raw.get("mergeCommit")
    merge_commit: str | None = None
    if merge_commit_raw is not None:
        merge_dict = _as_dict(merge_commit_raw, "PR の mergeCommit")
        oid = merge_dict.get("oid")
        if not isinstance(oid, str):
            raise FollowupError("PR の mergeCommit が不正です")
        merge_commit = oid

    commits_raw = _as_list(raw.get("commits"), "PR の commits")
    commits: list[str] = []
    for raw_item in commits_raw:
        item = _as_dict(raw_item, "PR の commit 要素")
        oid = item.get("oid")
        if not isinstance(oid, str):
            raise FollowupError("PR の commit 要素が不正です")
        commits.append(oid)

    ordered_sources: list[Literal["linked", "branch", "user"]] = [
        s for s in ("linked", "branch", "user") if s in sources
    ]
    return PullRequest(
        number=number,
        state=state,
        head_ref_name=head_ref_name,
        head_ref_oid=head_ref_oid,
        base_ref_name=base_ref_name,
        is_cross_repository=is_cross_repo,
        merge_commit=merge_commit,
        url=url,
        commits=commits,
        sources=ordered_sources,
    )


def _fetch_related_prs(
    repo: str,
    branch_names: Sequence[str],
    linked_prs: Sequence[int],
    extra_prs: Sequence[int],
) -> list[PullRequest]:
    pr_raw: dict[int, dict[str, Any]] = {}
    pr_sources: dict[int, set[Literal["linked", "branch", "user"]]] = {}

    for branch in branch_names:
        items = _as_list(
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
                PR_FIELDS,
            ),
            "gh pr list の応答",
        )
        if len(items) >= PR_LIST_LIMIT:
            raise FollowupError(f"gh pr list --head {branch} が上限 ({PR_LIST_LIMIT}) に達しました")
        for raw_item in items:
            item = _as_dict(raw_item, "gh pr list の要素")
            if item.get("headRefName") != branch:
                continue
            num = item.get("number")
            if not isinstance(num, int) or num <= 0:
                raise FollowupError("PR の number が不正です")
            pr_raw[num] = item
            pr_sources.setdefault(num, set()).add("branch")

    source_pairs: tuple[tuple[Literal["linked", "user"], Sequence[int]], ...] = (
        ("linked", linked_prs),
        ("user", extra_prs),
    )
    for source_name, numbers in source_pairs:
        for num in numbers:
            pr_sources.setdefault(num, set()).add(source_name)
            if num not in pr_raw:
                item = _as_dict(
                    gh_json("pr", "view", str(num), "--repo", repo, "--json", PR_FIELDS),
                    "gh pr view の応答",
                )
                pr_raw[num] = item

    return [_parse_pr_record(pr_raw[num], repo, pr_sources[num]) for num in sorted(pr_raw)]


def _fetch_mentioned_prs(repo: str, number: int, related_numbers: set[int]) -> list[int]:
    events = _as_list(
        gh_json("api", f"repos/{repo}/issues/{number}/timeline", "--paginate"),
        "timeline の応答",
    )
    mentioned: list[int] = []
    seen: set[int] = set()
    for raw_event in events:
        event = _opt_dict(raw_event)
        if event is None or event.get("event") != "cross-referenced":
            continue
        source = _opt_dict(event.get("source"))
        if source is None:
            continue
        issue_obj = _opt_dict(source.get("issue"))
        if issue_obj is None:
            continue
        pr_info = issue_obj.get("pull_request")
        if pr_info is None:
            continue
        repo_info = _opt_dict(issue_obj.get("repository"))
        if repo_info is not None:
            full_name = repo_info.get("full_name")
            if isinstance(full_name, str) and full_name.casefold() != repo.casefold():
                continue
        pr_info_dict = _opt_dict(pr_info)
        if pr_info_dict is not None:
            html_url = pr_info_dict.get("html_url")
            if isinstance(html_url, str) and (url_match := PR_URL_RE.fullmatch(html_url)):
                if url_match[1].casefold() != repo.casefold():
                    continue
        pr_num = issue_obj.get("number")
        if not isinstance(pr_num, int) or pr_num <= 0:
            continue
        if pr_num in related_numbers or pr_num in seen:
            continue
        seen.add(pr_num)
        mentioned.append(pr_num)
    return mentioned


def _fetch_open_prs(repo: str, number: int, issue_re: re.Pattern[str]) -> list[OpenPullRequest]:
    items = _as_list(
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

    issue_url_re = re.compile(rf"https://github\.com/{re.escape(repo)}/issues/{number}(?![0-9])", re.IGNORECASE)
    same_repo_ref_re = re.compile(rf"(?<![A-Za-z0-9._/-]){re.escape(repo)}#{number}(?![0-9])", re.IGNORECASE)
    bare_ref_re = re.compile(rf"(?<![A-Za-z0-9._/-])#{number}(?![0-9])")

    matched: list[OpenPullRequest] = []
    for raw_item in items:
        item = _as_dict(raw_item, "open PR 要素")
        pr_num = item.get("number")
        title = item.get("title")
        body = item.get("body") if item.get("body") is not None else ""
        head_ref_name = item.get("headRefName")
        head_ref_oid = item.get("headRefOid")
        url = item.get("url")
        closing_refs = item.get("closingIssuesReferences")
        if (
            not isinstance(pr_num, int)
            or pr_num <= 0
            or not isinstance(title, str)
            or not isinstance(body, str)
            or not isinstance(head_ref_name, str)
            or not isinstance(head_ref_oid, str)
            or not isinstance(url, str)
        ):
            raise FollowupError("open PR 応答のフィールドが不正です")

        reasons: list[Literal["closing", "branch", "mention"]] = []
        if isinstance(closing_refs, list):
            for raw_ref in cast(list[Any], closing_refs):
                ref = _opt_dict(raw_ref)
                if ref is not None and ref.get("number") == number and _ref_matches_repo(ref, repo):
                    reasons.append("closing")
                    break
        if issue_re.search(head_ref_name):
            reasons.append("branch")
        text = f"{title}\n{body}"
        if issue_url_re.search(text) or same_repo_ref_re.search(text) or bare_ref_re.search(text):
            reasons.append("mention")

        if reasons:
            matched.append(
                OpenPullRequest(
                    number=pr_num,
                    title=title,
                    url=url,
                    head_ref_name=head_ref_name,
                    head_ref_oid=head_ref_oid,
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


def collect(issue: IssueFacts, checkout: Path, own: Own, extra_prs: list[int]) -> Collected:
    """Collect current Issue, related PRs, open PRs, claim, and local/remote Git resources."""
    updated_issue, linked_prs = _fetch_issue(issue.repo, issue.number)
    issue_re = re.compile(rf"(?<![0-9A-Za-z])issue-{updated_issue.number}(?![0-9])")

    worktrees = _parse_worktrees(checkout, issue_re)
    branches = _parse_branches(checkout, issue_re)
    branch_names = list(dict.fromkeys(short for _, _, short, _ in branches))

    claim_sha = _fetch_claim_sha(checkout, updated_issue.number)
    related_prs = _fetch_related_prs(updated_issue.repo, branch_names, linked_prs, extra_prs)
    mentioned_prs = _fetch_mentioned_prs(updated_issue.repo, updated_issue.number, {pr.number for pr in related_prs})
    open_prs = _fetch_open_prs(updated_issue.repo, updated_issue.number, issue_re)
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
    collected: Collected, *, count_own_prs: bool
) -> tuple[Literal["ok", "open_pr", "blocked", "closed"], list[str]]:
    """Evaluate open PRs, claims, dirty/unknown resources, and Issue state."""
    if count_own_prs:
        relevant_open_prs = collected.open_prs
    else:
        own_branches = set(collected.own.branches)
        relevant_open_prs = [pr for pr in collected.open_prs if pr.head_ref_name not in own_branches]

    if relevant_open_prs:
        reasons = [f"open_pr #{pr.number} ({pr.head_ref_name}): {pr.url}" for pr in relevant_open_prs]
        return "open_pr", reasons

    block_reasons: list[str] = []
    if collected.claim_sha is not None and collected.claim_sha != collected.own.claim_sha:
        block_reasons.append(f"claim: {collected.claim_sha}")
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
    verdict, reasons = verdict_of(collected, count_own_prs=True)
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
        parsed: ParsedInput = parse_input(remaining_input, cwd)
        registry = load_registry(args.registry)
        entry, number = resolve_target(parsed.reference, registry, cwd)
    except (ValueError, WorkspaceError) as exc:
        raise FollowupError(str(exc)) from exc

    extra_prs = _parse_pr_values(raw_prs, entry.repo)
    checkout = entry.path.resolve()
    if not checkout.is_dir():
        raise FollowupError(f"対象の checkout がありません: {checkout}")

    own = Own()
    if args.resume_state is not None:
        prior = load_state(args.resume_state)
        if prior.issue.repo.casefold() != entry.repo.casefold() or prior.issue.number != number:
            raise FollowupError(
                f"resume-state の対象 ({prior.issue.repo}#{prior.issue.number}) が "
                f"指定された対象 ({entry.repo}#{number}) と一致しません"
            )
        own = prior.own

    seed_issue = IssueFacts(
        repo=entry.repo,
        number=number,
        url=f"https://github.com/{entry.repo}/issues/{number}",
        state="OPEN",
        title="",
    )
    collected = collect(seed_issue, checkout, own, extra_prs)
    route, reasons = _route_from_collected(collected)

    state = State(
        issue=collected.issue,
        checkout=str(checkout),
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
        if state.claim_sha is not None:
            raise FollowupError(f"survey 時点に既に claim が存在します: {state.claim_sha}")
        new_claim_sha = claim_sha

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
    collected = collect(state.issue, Path(state.checkout), state.own, [])
    verdict, reasons = verdict_of(collected, count_own_prs=False)
    output = RecheckOutput(
        verdict=verdict,
        reasons=reasons,
        resources=collected.resources,
        open_prs=collected.open_prs,
        claim_sha=collected.claim_sha,
    )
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
        raise FollowupError(f"未知のコマンドです: {args.command}")
    except FollowupError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        print(f"followup: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
