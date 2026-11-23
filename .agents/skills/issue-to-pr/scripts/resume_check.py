"""Check whether a stopped ``issue-to-pr`` run may inherit its previous worktree and branches.

The helper only reads GitHub and Git. It never fetches, merges, creates a worktree, updates a ref, or writes a
file. ``check`` prints one JSON object and exits 0 when it can decide, or exits 2 with a reason on stderr when it
cannot decide (bad arguments, a closed Issue or Pull Request, a board child, or a Git/GitHub failure).
``--state-root`` の TASK_RECORD を読み（書かない）、accept の連鎖で確かめた commit のある worktree を候補にする。
branch に base を結び付けている場合は、記録した起点の SHA を使って祖先と連鎖を判定する。
結び付けの記録が不完全か、指定した base と一致しない worktree は ``base_mismatch`` として候補から外す。
外部の変更を残すために隔離した worktree（``agent-external:`` のロック）は資源・候補に数えず、reasons に隔離した
worktree として書く（Issue #1099 の Spec 5.4）。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[4]
RUN_RECORD = Path(__file__).resolve().parent / "run_record.py"
IMPLEMENT_TASK = Path(__file__).resolve().parent / "implement_task.py"
WORKTREE_ISOLATION = Path(__file__).resolve().parent / "worktree_isolation.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.workspace import Registry, WorkspaceError  # noqa: E402

REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
ISSUE_URL = re.compile(
    r"^https://github\.com/(?P<repository>[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*)"
    r"/issues/(?P<number>[1-9][0-9]*)$"
)
BOARD_CHILD_MARKER_PREFIX = "<!-- planning-parallel-issues board:"
LOCAL_BRANCH_PREFIX = "refs/heads/"
REMOTE_BRANCH_PREFIX = "refs/remotes/origin/"
CLAIM_PREFIX = "agent-claims/"


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic のモデルが自分のモジュールで型を解決できるように、実行の前に登録する
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


run_record: Any = _load_module("issue_to_pr_run_record_for_resume_check", RUN_RECORD)
implement_task: Any = _load_module("issue_to_pr_implement_task_for_resume_check", IMPLEMENT_TASK)
worktree_isolation: Any = _load_module("issue_to_pr_worktree_isolation_for_resume_check", WORKTREE_ISOLATION)
base_info: Any = _load_module("issue_to_pr_base_info_for_resume_check", Path(__file__).with_name("base_info.py"))
fmt: Any = run_record.fmt


class Failure(Exception):
    """The helper cannot decide. The message is written to stderr and the exit code is 2."""


Problem = Literal[
    "outside_root",
    "bad_name",
    "detached",
    "bad_branch",
    "dirty",
    "ahead",
    "base_mismatch",
    "remote_branch",
    "open_pr",
    "branch_only",
    "no_reflog",
]
Decision = Literal["inherit", "new", "stop", "not_resume"]
RecordState = Literal["none", "stopped", "other", "unreadable", "tie"]
ResourceKind = Literal["worktree", "local_branch", "remote_branch"]
Outcome = Literal["pr_created", "merged", "stopped"]
DropReason = Literal["committer_date", "reflog_updated", "mtime"]


@dataclass
class RecordEntries:
    entries: list[tuple[Any, str | None]]
    unreadable: bool


class RecordView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: RecordState
    url: str | None
    outcome: Outcome | None
    started_at: str | None
    ended_at: str | None
    resumes: int | None


class Resource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ResourceKind
    name: str
    branch: str | None
    head: str | None
    problems: list[Problem] = Field(default_factory=list[Problem])


class ChainLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_record: str
    task: str
    revision: str
    commit: str
    commits: list[str]


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worktree: str
    branch: str
    head: str
    committer_date: int
    reflog_updated: int | None
    mtime_ns: int
    chain: list[ChainLink]


class Selected(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worktree: str
    branch: str
    head: str
    chain: list[ChainLink]


class Dropped(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worktree: str
    branch: str
    reason: DropReason


class Checks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    remote_branches: list[str]
    open_prs: list[int]
    claim_sha: str | None


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Decision
    resume: bool
    reasons: list[str]
    base: str
    record: RecordView
    previous_target: str | None
    previous_ledgers: list[str]
    skipped_sessions: list[str]
    checks: Checks
    resources: list[Resource]
    candidates: list[Candidate]
    selected: Selected | None
    dropped: list[Dropped]


@dataclass
class AcceptedTask:
    path: Path
    task: str
    revision: str
    commit: str


@dataclass
class WorktreeEntry:
    path: Path
    head: str | None
    branch: str | None
    resource: Resource
    chain: list[ChainLink] = field(default_factory=list[ChainLink])
    chain_error: str | None = None


@dataclass
class Enumeration:
    resources: list[Resource] = field(default_factory=list[Resource])
    worktrees: list[WorktreeEntry] = field(default_factory=list[WorktreeEntry])
    local_resources: dict[str, Resource] = field(default_factory=dict[str, Resource])
    remote_branches: dict[str, str] = field(default_factory=dict[str, str])
    claim_sha: str | None = None
    # 外部の変更を残すために隔離した worktree（資源・候補に数えない）
    isolated: list[str] = field(default_factory=list[str])


def _failure_detail(result: subprocess.CompletedProcess[str]) -> str:
    lines = [line for line in result.stderr.strip().splitlines() if line]
    return lines[0] if lines else "詳細なし"


def _git(path: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            # status が索引を更新しないよう、読み取り専用のオプションのロックを使わない
            ["git", "--no-optional-locks", "-C", str(path), *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        raise Failure("git を起動できませんでした") from None
    if check and result.returncode != 0:
        raise Failure(f"git の呼び出しに失敗しました（終了コード {result.returncode}: {_failure_detail(result)}）")
    return result


def _gh(args: Sequence[str]) -> str:
    try:
        result = subprocess.run(
            ["gh", *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        raise Failure("gh を起動できませんでした") from None
    if result.returncode != 0:
        raise Failure(f"gh の呼び出しに失敗しました（終了コード {result.returncode}: {_failure_detail(result)}）")
    return result.stdout


def _json(raw: str, what: str) -> object:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise Failure(f"{what}を JSON として読めませんでした") from None


def _comment_pages(raw: str) -> list[list[object]]:
    value = _json(raw, "Issue のコメントの応答")
    if not isinstance(value, list):
        raise Failure("Issue のコメントの応答が配列ではありません")
    items = cast(list[object], value)
    if not items:
        return []
    if all(isinstance(item, list) for item in items):
        return [cast(list[object], item) for item in items]
    if all(isinstance(item, dict) for item in items):
        return [items]
    raise Failure("Issue のコメントの応答のページの形が不正です")


def _fetch_issue_body(repository: str, number: int) -> str:
    issue = _json(
        _gh(["api", "--hostname", "github.com", f"repos/{repository}/issues/{number}"]), "GitHub の Issue の応答"
    )
    if not isinstance(issue, dict):
        raise Failure("GitHub の Issue の応答がオブジェクトではありません")
    value = cast(dict[str, object], issue)
    if "pull_request" in value:
        raise Failure("指定した番号は Pull Request です")
    if value.get("state") != "open":
        raise Failure("指定した Issue は open ではありません")
    html_url = value.get("html_url")
    response_number = value.get("number")
    if not isinstance(html_url, str) or type(response_number) is not int:
        raise Failure("GitHub の Issue の応答に html_url か number がありません")
    match = ISSUE_URL.fullmatch(html_url)
    if (
        match is None
        or match["repository"].casefold() != repository.casefold()
        or int(match["number"]) != number
        or response_number != number
    ):
        raise Failure("GitHub の応答は指定した Issue ではありません")
    body = value.get("body")
    if body is None:
        return ""
    if not isinstance(body, str):
        raise Failure("GitHub の Issue の本文を文字列として読めませんでした")
    return body


def _has_board_child_marker(body: str) -> bool:
    return any(not line.in_fence and line.text.startswith(BOARD_CHILD_MARKER_PREFIX) for line in fmt.scan_lines(body))


def read_record_entries(repository: str, number: int) -> RecordEntries:
    """信頼できる作者の実行記録を全件読み、読めない記録があったかも返す。"""
    raw = _gh(
        ["api", "--hostname", "github.com", "--paginate", "--slurp", f"repos/{repository}/issues/{number}/comments"]
    )
    valid: list[tuple[Any, str | None]] = []
    unreadable = False
    for page in _comment_pages(raw):
        for item in page:
            if not isinstance(item, dict):
                raise Failure("Issue のコメントの応答にオブジェクトでない要素があります")
            comment = cast(dict[str, object], item)
            if comment.get("author_association") not in run_record.TRUSTED_ASSOCIATIONS:
                continue
            body = comment.get("body")
            if not isinstance(body, str):
                continue
            extracted = fmt.extract_block(body, "run-record")
            if extracted.status in ("broken", "unknown_version"):
                unreadable = True
                continue
            if extracted.status != "ok" or not isinstance(extracted.value, fmt.RunRecord):
                continue
            record = extracted.value
            if record.skill != "issue-to-pr":
                continue
            if record.issue.repository.casefold() != repository.casefold() or record.issue.number != number:
                continue
            url = comment.get("html_url")
            valid.append((record, url if isinstance(url, str) else None))
    return RecordEntries(entries=valid, unreadable=unreadable)


def _read_records(repository: str, number: int) -> RecordView:
    records = read_record_entries(repository, number)
    if records.unreadable:
        return RecordView(state="unreadable", url=None, outcome=None, started_at=None, ended_at=None, resumes=None)
    valid = records.entries
    if not valid:
        return RecordView(state="none", url=None, outcome=None, started_at=None, ended_at=None, resumes=None)

    latest_ended_at = max(record.ended_at for record, _ in valid)
    latest = [(record, url) for record, url in valid if record.ended_at == latest_ended_at]
    if len(latest) > 1:
        return RecordView(state="tie", url=None, outcome=None, started_at=None, ended_at=None, resumes=None)

    record, url = latest[0]
    state: RecordState = "stopped" if record.outcome == "stopped" else "other"
    resumes = record.resumes
    return RecordView(
        state=state,
        url=url,
        outcome=record.outcome,
        started_at=record.started_at.isoformat(),
        ended_at=record.ended_at.isoformat(),
        resumes=resumes,
    )


def _refs(checkout: Path, prefix: str) -> dict[str, str]:
    output = _git(checkout, "for-each-ref", "--format=%(refname)%09%(objectname)", prefix).stdout
    refs: dict[str, str] = {}
    for line in output.splitlines():
        ref, separator, sha = line.partition("\t")
        if separator:
            refs[ref] = sha
    return refs


def _enumerate(checkout: Path, number: int) -> Enumeration:
    pattern = re.compile(rf"(?<![0-9A-Za-z])issue-{number}(?![0-9])")
    target = checkout.resolve()
    enumeration = Enumeration()
    try:
        entries = worktree_isolation.list_worktrees(checkout)
    except OSError, subprocess.SubprocessError:
        raise Failure("worktree の一覧を読めませんでした") from None
    for entry in entries:
        physical = entry.path.resolve()
        if physical == target:
            continue
        branch = entry.branch.removeprefix(LOCAL_BRANCH_PREFIX) if entry.branch is not None else None
        if not (pattern.search(physical.name) or (branch is not None and pattern.search(branch))):
            continue
        # 隔離した worktree は detached・dirty でも stop の理由にしない（Spec 5.4）
        if entry.locked is not None and entry.locked.startswith(worktree_isolation.LOCK_PREFIX):
            enumeration.isolated.append(str(physical))
            continue
        resource = Resource(kind="worktree", name=str(physical), branch=branch, head=entry.head)
        enumeration.resources.append(resource)
        enumeration.worktrees.append(WorktreeEntry(path=physical, head=entry.head, branch=branch, resource=resource))

    for ref, sha in _refs(checkout, LOCAL_BRANCH_PREFIX).items():
        branch = ref.removeprefix(LOCAL_BRANCH_PREFIX)
        if branch.startswith(CLAIM_PREFIX) or pattern.search(branch) is None:
            continue
        resource = Resource(kind="local_branch", name=branch, branch=branch, head=sha)
        enumeration.resources.append(resource)
        enumeration.local_resources[branch] = resource

    for ref, sha in _refs(checkout, REMOTE_BRANCH_PREFIX).items():
        branch = ref.removeprefix(REMOTE_BRANCH_PREFIX)
        if branch == "HEAD" or branch.startswith(CLAIM_PREFIX) or pattern.search(branch) is None:
            continue
        resource = Resource(kind="remote_branch", name=branch, branch=branch, head=sha, problems=["remote_branch"])
        enumeration.resources.append(resource)
        enumeration.remote_branches[branch] = sha

    claim_ref = f"refs/heads/{CLAIM_PREFIX}issue-{number}"
    for line in _git(checkout, "ls-remote", "origin", claim_ref).stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == claim_ref:
            enumeration.claim_sha = parts[0]
            break
    return enumeration


def _is_ancestor(path: Path, ancestor: str, commit: str) -> bool:
    result = _git(path, "merge-base", "--is-ancestor", ancestor, commit, check=False)
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    raise Failure(f"git の merge-base に失敗しました（終了コード {result.returncode}: {_failure_detail(result)}）")


def _accepted_tasks(state_root: Path | None, number: int) -> dict[str, list[AcceptedTask]]:
    """session の直下にある accepted の TASK_RECORD を、accept の commit で引けるようにする。"""
    accepted: dict[str, list[AcceptedTask]] = {}
    if state_root is None:
        return accepted
    for session in sorted(state_root.glob(f"issue-{number}-implement.*")):
        if session.is_symlink() or not session.is_dir():
            continue
        physical = session.resolve()
        for path in sorted(session.glob("*.record.json")):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                record = implement_task.TaskRecord.model_validate_json(path.read_bytes())
            except OSError, ValidationError:
                continue
            run_dir = Path(record.run_dir)
            if run_dir.parent.resolve() != physical or run_dir.name + ".record.json" != path.name:
                continue
            accept = record.accept
            if not isinstance(accept, implement_task.AcceptedRecord):
                continue
            accepted.setdefault(accept.commit, []).append(
                AcceptedTask(path=path.resolve(), task=record.task, revision=record.revision, commit=accept.commit)
            )
    return accepted


def _verify_chain(
    path: Path,
    head: str,
    start_ref: str,
    accepted: Mapping[str, Sequence[AcceptedTask]],
) -> tuple[list[ChainLink], str | None]:
    """HEAD までの直線の commit を、accepted の TASK_RECORD の連鎖で確かめる。"""
    raw = _git(path, "rev-list", "--parents", f"{start_ref}..HEAD").stdout
    rows = [line.split() for line in raw.splitlines() if line]
    for row in rows:
        if len(row) != 2:
            return [], f"範囲 {start_ref}..{head} の commit {row[0]} に親が 1 つではありません"
    parent_of = {row[0]: row[1] for row in rows}
    linear: list[str] = []
    current = head
    while current in parent_of:
        linear.append(current)
        current = parent_of[current]
    boundary = current
    if len(linear) != len(parent_of):
        return [], f"HEAD {head} から親をたどる直線の列が範囲 {start_ref}..HEAD のすべての commit を覆っていません"
    position = {sha: index for index, sha in enumerate(linear)}
    i = 0
    links: list[ChainLink] = []
    while i < len(linear):
        commit = linear[i]
        found = accepted.get(commit, [])
        if not found:
            return [], f"commit {commit} を取り込んだ accepted の TASK_RECORD がありません"
        if len(found) > 1:
            return [], f"commit {commit} を取り込んだ accepted の TASK_RECORD が一意に決まりません"
        task = found[0]
        j = len(linear) if task.revision == boundary else position.get(task.revision)
        if j is None or j <= i:
            return [], (
                f"TASK_RECORD {task.path} の revision {task.revision} が commit {commit} より古い列の位置にも"
                f"境界 {boundary} にもありません"
            )
        links.append(
            ChainLink(
                task_record=str(task.path),
                task=task.task,
                revision=task.revision,
                commit=commit,
                commits=list(reversed(linear[i:j])),
            )
        )
        i = j
    return list(reversed(links)), None


def _open_prs(repository: str, branch: str, cache: dict[str, list[int]]) -> list[int]:
    if branch in cache:
        return cache[branch]
    raw = _gh(
        ["pr", "list", "--repo", f"github.com/{repository}", "--state", "open", "--head", branch, "--json", "number"]
    )
    value = _json(raw, "gh pr list の応答")
    if not isinstance(value, list):
        raise Failure("gh pr list の応答が配列ではありません")
    numbers: list[int] = []
    for item in cast(list[object], value):
        if not isinstance(item, dict):
            raise Failure("gh pr list の応答にオブジェクトでない要素があります")
        value = cast(dict[str, object], item)
        number = value.get("number")
        if type(number) is not int:
            raise Failure("gh pr list の応答に number がありません")
        numbers.append(number)
    cache[branch] = numbers
    return numbers


def _base_binding(path: Path, branch: str) -> tuple[str | None, str | None]:
    def get(key: str) -> str | None:
        result = _git(path, "config", "--get", f"branch.{branch}.{key}", check=False)
        if result.returncode == 1:
            return None
        if result.returncode != 0:
            raise Failure(f"git の config に失敗しました（終了コード {result.returncode}: {_failure_detail(result)}）")
        return result.stdout.removesuffix("\n")

    return get("issueToPrBaseRef"), get("issueToPrBaseStart")


def _check_worktree(
    entry: WorktreeEntry,
    *,
    worktrees_root: Path,
    number: int,
    base_start: str,
    expected_binding_ref: str | None,
    repository: str,
    remote_branches: Mapping[str, str],
    pr_cache: dict[str, list[int]],
    open_prs: set[int],
    accepted: Mapping[str, Sequence[AcceptedTask]],
) -> list[Problem]:
    problems: list[Problem] = []
    path = entry.path
    if path.parent != worktrees_root:
        problems.append("outside_root")
    if not path.name.startswith(f"issue-{number}-"):
        problems.append("bad_name")
    branch = entry.branch
    if branch is None:
        problems.append("detached")
    elif re.fullmatch(rf"(?:feat|fix)/issue-{number}-.+", branch) is None:
        problems.append("bad_branch")
    if _git(path, "status", "--porcelain").stdout:
        problems.append("dirty")
    start_ref: str | None = base_start
    if branch is not None:
        ref, start = _base_binding(path, branch)
        if ref is not None or start is not None:
            if (
                ref is not None
                and ref == expected_binding_ref
                and start is not None
                and re.fullmatch(r"[0-9a-f]{40}", start)
            ):
                start_ref = start
            else:
                problems.append("base_mismatch")
                start_ref = None
    if start_ref is not None and not _is_ancestor(path, "HEAD", start_ref):
        if entry.head is None:
            problems.append("ahead")
        else:
            chain, chain_error = _verify_chain(path, entry.head, start_ref, accepted)
            if chain_error is None:
                entry.chain = chain
            else:
                problems.append("ahead")
                entry.chain_error = chain_error
    if branch is not None and branch in remote_branches:
        problems.append("remote_branch")
    if branch is not None:
        numbers = _open_prs(repository, branch, pr_cache)
        if numbers:
            problems.append("open_pr")
            open_prs.update(numbers)
    return problems


def _reflog_updated(path: Path, branch: str) -> int | None:
    result = _git(path, "reflog", "show", "--date=unix", "-1", "--format=%gd", f"refs/heads/{branch}", check=False)
    if result.returncode != 0:
        return None
    match = re.search(r"@\{(\d+)\}\s*$", result.stdout.strip())
    return int(match[1]) if match is not None else None


def _candidate_view(entry: WorktreeEntry) -> Candidate:
    branch = entry.branch
    if branch is None or entry.head is None:
        raise Failure("候補の worktree に branch か HEAD がありません")
    raw = _git(entry.path, "log", "-1", "--format=%ct", "HEAD").stdout.strip()
    try:
        committer_date = int(raw)
    except ValueError:
        raise Failure("候補の committer date を読めませんでした") from None
    try:
        mtime_ns = entry.path.stat().st_mtime_ns
    except OSError:
        raise Failure("候補の worktree の mtime を読めませんでした") from None
    return Candidate(
        worktree=str(entry.path),
        branch=branch,
        head=entry.head,
        committer_date=committer_date,
        reflog_updated=_reflog_updated(entry.path, branch),
        mtime_ns=mtime_ns,
        chain=entry.chain,
    )


def _dropped(candidates: list[Candidate], keep: set[str], reason: DropReason) -> list[Dropped]:
    return [
        Dropped(worktree=candidate.worktree, branch=candidate.branch, reason=reason)
        for candidate in candidates
        if candidate.worktree not in keep
    ]


def _select(candidates: list[Candidate]) -> tuple[Candidate | None, list[Dropped], list[str]]:
    if not candidates:
        return None, [], []
    if len(candidates) == 1:
        return candidates[0], [], []

    reasons: list[str] = []
    dropped: list[Dropped] = []
    remaining = list(candidates)

    max_committer_date = max(candidate.committer_date for candidate in remaining)
    keep = {candidate.worktree for candidate in remaining if candidate.committer_date == max_committer_date}
    dropped.extend(_dropped(remaining, keep, "committer_date"))
    remaining = [candidate for candidate in remaining if candidate.worktree in keep]
    if len(remaining) == 1:
        return remaining[0], dropped, reasons

    reflog_values: list[int] = []
    for candidate in remaining:
        if candidate.reflog_updated is None:
            reasons.append("候補の reflog を読めないため最新を選べません（no_reflog）")
            return None, dropped, reasons
        reflog_values.append(candidate.reflog_updated)
    max_reflog = max(reflog_values)
    keep = {candidate.worktree for candidate in remaining if candidate.reflog_updated == max_reflog}
    dropped.extend(_dropped(remaining, keep, "reflog_updated"))
    remaining = [candidate for candidate in remaining if candidate.worktree in keep]
    if len(remaining) == 1:
        return remaining[0], dropped, reasons

    max_mtime = max(candidate.mtime_ns for candidate in remaining)
    keep = {candidate.worktree for candidate in remaining if candidate.mtime_ns == max_mtime}
    dropped.extend(_dropped(remaining, keep, "mtime"))
    remaining = [candidate for candidate in remaining if candidate.worktree in keep]
    if len(remaining) == 1:
        return remaining[0], dropped, reasons

    names = ", ".join(candidate.worktree for candidate in remaining)
    reasons.append(f"候補が同着です: {names}")
    return None, dropped, reasons


def _session_binding(path: Path) -> Any | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError, UnicodeError:
        return None
    try:
        return run_record.Binding.model_validate_json(text)
    except ValidationError:
        return None


def _previous_sessions(state_root: Path, repository: str, number: int) -> tuple[str | None, list[str], list[str]]:
    sessions = sorted(
        (path for path in state_root.glob(f"issue-{number}-run-record.*") if path.is_dir()),
        key=lambda path: path.name,
    )
    ledgers: list[str] = []
    skipped: list[str] = []
    previous: str | None = None
    newest: tuple[int, str] | None = None
    for session in sessions:
        target = session / "target.json"
        ledger = session / "budget.jsonl"
        target_binding = _session_binding(target)
        binding = target_binding if target_binding is not None else _session_binding(session / "request.json")
        if binding is None:
            # ledger の無い session は能動時間を落とさないので、報告する対象にしない
            if ledger.is_file():
                skipped.append(str(session.resolve()))
            continue
        if binding.repository.casefold() != repository.casefold() or binding.number != number:
            continue
        if ledger.is_file():
            ledgers.append(str(ledger.resolve()))
        if target_binding is None:
            continue
        try:
            key = (target.stat().st_mtime_ns, str(target))
        except OSError:
            continue
        if newest is None or key > newest:
            newest = key
            previous = str(target.resolve())
    return previous, ledgers, skipped


def _run_check(args: argparse.Namespace) -> Report:
    repository = cast(str, args.repo)
    number = cast(int, args.issue)
    checkout = Path(cast(Path, args.checkout)).resolve()
    worktrees_root = Path(cast(Path, args.worktrees_root)).resolve()
    base = cast(str, args.base)
    remote, base_branch = base_info.split_base(base)
    base_start = f"{remote}/{base_branch}"
    ref = f"refs/heads/{base_branch}"
    expected_binding_ref: str | None = ref
    if remote == "upstream":
        registry: Registry = base_info.load_publish_registry()
        entry = registry.find_repo(repository)
        declared = entry.upstream if entry is not None else None
        expected_binding_ref = base_info.base_binding_ref(ref, declared) if declared is not None else None
    state_root = Path(cast(Path, args.state_root)).resolve() if args.state_root is not None else None

    body = _fetch_issue_body(repository, number)
    if _has_board_child_marker(body):
        raise Failure("ボードの子 Issue のため再開を判定しません")
    record = _read_records(repository, number)
    enumeration = _enumerate(checkout, number)
    accepted = _accepted_tasks(state_root, number)
    pr_cache: dict[str, list[int]] = {}
    open_prs: set[int] = set()
    for entry in enumeration.worktrees:
        entry.resource.problems.extend(
            _check_worktree(
                entry,
                worktrees_root=worktrees_root,
                number=number,
                base_start=base_start,
                expected_binding_ref=expected_binding_ref,
                repository=repository,
                remote_branches=enumeration.remote_branches,
                pr_cache=pr_cache,
                open_prs=open_prs,
                accepted=accepted,
            )
        )
    checked_out = {entry.branch for entry in enumeration.worktrees if entry.branch is not None}
    for branch, resource in enumeration.local_resources.items():
        if branch not in checked_out:
            resource.problems.append("branch_only")

    candidate_entries = [entry for entry in enumeration.worktrees if not entry.resource.problems]
    candidates = [_candidate_view(entry) for entry in candidate_entries]
    previous_target, previous_ledgers, skipped_sessions = (
        _previous_sessions(state_root, repository, number) if state_root is not None else (None, [], [])
    )

    reasons: list[str] = []
    if record.state == "unreadable":
        reasons.append("信頼できる作者の実行記録を読めません")
    elif record.state == "tie":
        reasons.append("最新の実行記録の ended_at が同着です")
    elif record.state == "other":
        reasons.append(f"最新の実行記録の outcome は {record.outcome} です")
    elif record.state == "none":
        reasons.append("再開の実行記録がありません")
    else:
        reasons.append("最新の実行記録は stopped です")
    if enumeration.claim_sha is not None:
        reasons.append("claim が残っています")
    for resource in enumeration.resources:
        if resource.problems:
            reasons.append(f"資源 {resource.name} は条件 {', '.join(resource.problems)} を満たしません")
    for entry in enumeration.worktrees:
        if entry.chain_error is not None:
            reasons.append(
                f"資源 {entry.resource.name} の commit を TASK_RECORD の連鎖で確かめられません: {entry.chain_error}"
            )
    for path in enumeration.isolated:
        reasons.append(f"外部の変更を残すために隔離した worktree: {path}")

    selected: Selected | None = None
    dropped: list[Dropped] = []
    has_resources = bool(enumeration.resources) or enumeration.claim_sha is not None
    if record.state == "none":
        decision: Decision = "stop" if has_resources else "not_resume"
    elif record.state in ("unreadable", "tie", "other"):
        decision = "stop"
    elif enumeration.claim_sha is not None or any(resource.problems for resource in enumeration.resources):
        decision = "stop"
    elif not enumeration.resources:
        decision = "new"
    elif not candidates:
        decision = "stop"
        reasons.append("引き継げる候補がありません")
    else:
        chosen, dropped, selection_reasons = _select(candidates)
        reasons.extend(selection_reasons)
        if chosen is None:
            decision = "stop"
        else:
            decision = "inherit"
            selected = Selected(worktree=chosen.worktree, branch=chosen.branch, head=chosen.head, chain=chosen.chain)

    return Report(
        decision=decision,
        resume=record.state == "stopped",
        reasons=reasons,
        base=base,
        record=record,
        previous_target=previous_target,
        previous_ledgers=previous_ledgers,
        skipped_sessions=skipped_sessions,
        checks=Checks(
            remote_branches=sorted(enumeration.remote_branches),
            open_prs=sorted(open_prs),
            claim_sha=enumeration.claim_sha,
        ),
        resources=enumeration.resources,
        candidates=candidates,
        selected=selected,
        dropped=dropped,
    )


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _repository(value: str) -> str:
    if REPOSITORY.fullmatch(value) is None:
        raise argparse.ArgumentTypeError("must be written as owner/name")
    return value


def _nonblank(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be blank")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="resume_check.py", description="issue-to-pr の停止した run を引き継げるか読み取りだけで判定する。"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="実行記録と残っている資源から判定を返す")
    check.add_argument("--repo", required=True, type=_repository, metavar="OWNER/NAME")
    check.add_argument("--issue", required=True, type=_positive_int, metavar="N")
    check.add_argument("--checkout", required=True, type=Path, metavar="TARGET_ROOT")
    check.add_argument("--worktrees-root", required=True, type=Path, metavar="PARENT/.claude/worktrees")
    check.add_argument("--base", required=True, type=_nonblank, metavar="BASE")
    check.add_argument("--state-root", type=Path, metavar="PARENT/tmp/agents")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        report = _run_check(args)
    except (Failure, ValueError, WorkspaceError, base_info.ToolError) as error:
        sys.stderr.write(f"resume_check: {error}\n")
        return 2
    except OSError as error:
        detail = error.strerror if error.strerror else type(error).__name__
        sys.stderr.write(f"resume_check: ファイルを読めませんでした（{detail}）\n")
        return 2
    sys.stdout.write(report.model_dump_json(indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
