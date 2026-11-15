"""Issue の起票時点の本文と実行記録から評価用データを収集する。"""

import hashlib
import importlib.util
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import AwareDatetime, BaseModel, TypeAdapter, ValidationError

from tools.review_triage.models import STATE_CHAR_LIMIT, state_digest
from tools.review_triage.state import _secret_reasons  # pyright: ignore[reportPrivateUsage]

_FORMAT_PATH = Path(__file__).resolve().parents[2] / ".agents/scripts/issue_format.py"
_spec = importlib.util.spec_from_file_location("issue_format", _FORMAT_PATH)
if _spec is None or _spec.loader is None:
    raise ImportError("issue_format could not be loaded")
_format = importlib.util.module_from_spec(_spec)
sys.modules["issue_format"] = _format
_spec.loader.exec_module(_format)

GhRunner = Callable[[Sequence[str]], str]
ExclusionReason = Literal[
    "origin_unavailable",
    "no_merged_record",
    "broken_record",
    "untrusted_record_only",
    "no_size_label_at_run",
    "secret_suspected",
    "state_too_large",
    "estimate_not_removed",
]


class CollectError(Exception):
    """収集を安全に続けられない。"""


class BuiltState(BaseModel):
    sections: dict[str, str]
    removed: tuple[Literal["metadata", "size_row", "next_action_row"], ...]


class Excluded(BaseModel):
    number: int
    reason: ExclusionReason


class Item(BaseModel):
    number: int
    issue_created_at: datetime
    record_comment_created_at: datetime
    record_started_at: datetime
    label_at_run: str
    label_now: str | None
    actual_size: str
    origin: Literal["unedited", "first_revision"]
    body_sha256: str
    state_sha256: str
    removed: tuple[str, ...]


class _Issue(BaseModel):
    number: int
    pull_request: Any = None


class _Comment(BaseModel):
    body: str
    created_at: AwareDatetime
    author_association: str


class _Revision(BaseModel):
    editedAt: AwareDatetime
    deletedAt: AwareDatetime | None
    diff: str | None


class _Label(BaseModel):
    name: str


class _Event(BaseModel):
    typename: str
    createdAt: AwareDatetime
    label: _Label | None


class _PageInfo(BaseModel):
    hasNextPage: bool
    endCursor: str | None


class _Connection(BaseModel):
    nodes: list[dict[str, Any]]
    pageInfo: _PageInfo


class _Detail(BaseModel):
    createdAt: AwareDatetime
    body: str
    lastEditedAt: AwareDatetime | None


def size_levels(repo: str) -> tuple[str, ...]:
    return tuple(label.value for label in _format.load_rules(repo).labels if label.family == "size")


def build_state(original_body: str) -> BuiltState | None:
    removed: list[Literal["metadata", "size_row", "next_action_row"]] = []
    metadata = re.compile(r"<!--\s*issue-format:metadata:v.*?-->", re.DOTALL)
    body, count = metadata.subn("", original_body)
    if count:
        removed.append("metadata")
    # An unclosed metadata comment must not pass through to a payload.
    if re.search(r"<!--\s*issue-format:(?:metadata:v|run-record)", body):
        return None
    rows: tuple[tuple[str, Literal["size_row", "next_action_row"]], ...] = (
        ("規模", "size_row"),
        ("次の操作", "next_action_row"),
    )
    for name, key in rows:
        body, count = re.subn(rf"(?m)^[ \t]*\|[ \t]*{name}[ \t]*\|[^\n]*(?:\n|$)", "", body)
        if count:
            removed.append(key)
    if "metadata" not in removed and "size_row" not in removed:
        return None
    return BuiltState(sections={"issue": body}, removed=tuple(removed))


def _json(gh: GhRunner, args: Sequence[str]) -> Any:
    try:
        result: Any = json.loads(gh(args))
        if isinstance(result, dict):
            result = cast("dict[str, Any]", result)
            if result.get("errors"):
                raise CollectError("GitHub GraphQL returned errors")
        return result
    except (ValueError, OSError) as exc:
        raise CollectError("GitHub response could not be read") from exc


def _rest(gh: GhRunner, path: str) -> list[Any]:
    try:
        pages = TypeAdapter(list[list[Any]]).validate_python(_json(gh, ["api", "--paginate", "--slurp", path]))
    except ValidationError as exc:
        raise CollectError("invalid REST response") from exc
    return [entry for page in pages for entry in page]


_FIELDS = {
    "userContentEdits": "editedAt deletedAt diff",
    "labels": "name",
    "timelineItems": "__typename ... on LabeledEvent { createdAt label { name } } "
    "... on UnlabeledEvent { createdAt label { name } }",
}


def _graphql(gh: GhRunner, repo: str, number: int, selection: str, cursor: str | None = None) -> dict[str, Any]:
    owner, name = repo.split("/", 1)
    cursor_variable = ",$cursor:String" if "$cursor" in selection else ""
    query = (
        f"query($owner:String!,$name:String!,$number:Int!{cursor_variable})"
        "{repository(owner:$owner,name:$name){issue(number:$number){" + selection + "}}}"
    )
    args = [
        "api",
        "graphql",
        "-f",
        f"query={query}",
        "-f",
        f"owner={owner}",
        "-f",
        f"name={name}",
        "-F",
        f"number={number}",
    ]
    if cursor is not None:
        args += ["-f", f"cursor={cursor}"]
    result = _json(gh, args)
    try:
        issue: Any = result["data"]["repository"]["issue"]
        if not isinstance(issue, dict):
            raise TypeError
        return cast("dict[str, Any]", issue)
    except (TypeError, KeyError) as exc:
        raise CollectError("invalid GraphQL response") from exc


def _pages(gh: GhRunner, repo: str, number: int, field: str) -> list[dict[str, Any]]:
    extra = ",itemTypes:[LABELED_EVENT,UNLABELED_EVENT]" if field == "timelineItems" else ""
    selection = (
        f"{field}(first:100,after:$cursor{extra}){{nodes{{{_FIELDS[field]}}} pageInfo{{hasNextPage endCursor}}}}"
    )
    cursor: str | None = None
    seen: set[str] = set()
    nodes: list[dict[str, Any]] = []
    while True:
        connection = _Connection.model_validate(_graphql(gh, repo, number, selection, cursor)[field])
        nodes.extend(connection.nodes)
        if not connection.pageInfo.hasNextPage:
            return nodes
        cursor = connection.pageInfo.endCursor
        if cursor is None or cursor in seen:
            raise CollectError("invalid GraphQL pagination")
        seen.add(cursor)


def _choose_record(
    comments: list[_Comment], repo: str, number: int, since: datetime
) -> tuple[Any | None, _Comment | None, ExclusionReason]:
    valid: list[tuple[datetime, Any, _Comment]] = []
    broken = False
    trusted = False
    for comment in comments:
        extracted = _format.extract_block(comment.body, "run-record")
        if extracted.status == "missing":
            continue
        if comment.author_association not in {"OWNER", "MEMBER", "COLLABORATOR"}:
            continue
        trusted = True
        if extracted.status != "ok":
            broken = True
            continue
        record = extracted.value
        if record.issue.repository != repo or record.issue.number != number:
            broken = True
        elif record.skill == "issue-to-pr" and record.outcome == "merged" and comment.created_at >= since:
            valid.append((comment.created_at, record, comment))
    if valid:
        _, record, comment = max(valid, key=lambda value: value[0])
        return record, comment, "no_merged_record"
    return None, None, "broken_record" if broken else "no_merged_record" if trusted else "untrusted_record_only"


def collect(repo: str, since: datetime, out_dir: Path, *, gh: GhRunner) -> tuple[list[Item], list[Excluded]]:
    if repo != "usaturn/agent-workspace" or since.tzinfo is None:
        raise CollectError("unsupported repository or naive since")
    if out_dir.exists():
        raise CollectError("output directory already exists")
    levels = size_levels(repo)
    items: list[Item] = []
    excluded: list[Excluded] = []
    bodies: dict[int, str] = {}
    try:
        for raw in _rest(gh, f"repos/{repo}/issues?state=all&per_page=100"):
            issue = _Issue.model_validate(raw)
            if issue.pull_request is not None:
                continue
            comments = [_Comment.model_validate(c) for c in _rest(gh, f"repos/{repo}/issues/{issue.number}/comments")]
            if not any(_format.extract_block(c.body, "run-record").status != "missing" for c in comments):
                continue
            record, comment, reason = _choose_record(comments, repo, issue.number, since)
            if record is None or comment is None:
                excluded.append(Excluded(number=issue.number, reason=reason))
                continue
            detail = _Detail.model_validate(_graphql(gh, repo, issue.number, "createdAt body lastEditedAt"))
            origin: Literal["unedited", "first_revision"] = "unedited"
            body: str | None = detail.body
            if detail.lastEditedAt is not None:
                origin = "first_revision"
                revisions = [_Revision.model_validate(r) for r in _pages(gh, repo, issue.number, "userContentEdits")]
                body = next(
                    (
                        r.diff
                        for r in revisions
                        if r.editedAt == detail.createdAt and r.deletedAt is None and r.diff is not None
                    ),
                    None,
                )
            if body is None:
                excluded.append(Excluded(number=issue.number, reason="origin_unavailable"))
                continue
            labels = [_Label.model_validate(label).name for label in _pages(gh, repo, issue.number, "labels")]
            events = [
                _Event.model_validate({**event, "typename": event["__typename"]})
                for event in _pages(gh, repo, issue.number, "timelineItems")
            ]
            at_run: set[str] = set()
            for event in sorted(events, key=lambda e: e.createdAt):
                if event.createdAt > record.started_at:
                    break
                if event.label is not None and event.label.name.startswith("size:"):
                    if event.typename == "LabeledEvent":
                        at_run.add(event.label.name)
                    elif event.typename == "UnlabeledEvent":
                        at_run.discard(event.label.name)
            if len(at_run) != 1 or next(iter(at_run)).removeprefix("size: ") not in levels:
                excluded.append(Excluded(number=issue.number, reason="no_size_label_at_run"))
                continue
            state = build_state(body)
            if state is None:
                reason = "estimate_not_removed"
            elif _secret_reasons(state.sections):
                reason = "secret_suspected"
            elif state_digest(state.sections)[1] > STATE_CHAR_LIMIT:
                reason = "state_too_large"
            else:
                current = [label for label in labels if label.startswith("size:")]
                items.append(
                    Item(
                        number=issue.number,
                        issue_created_at=detail.createdAt,
                        record_comment_created_at=comment.created_at,
                        record_started_at=record.started_at,
                        label_at_run=next(iter(at_run)),
                        label_now=current[0] if len(current) == 1 else None,
                        actual_size=record.actual_size,
                        origin=origin,
                        body_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
                        state_sha256=state_digest(state.sections)[0],
                        removed=state.removed,
                    )
                )
                bodies[issue.number] = body
                continue
            excluded.append(Excluded(number=issue.number, reason=reason))
        out_dir.mkdir(mode=0o700)
        (out_dir / "bodies").mkdir(mode=0o700)
        for number, body in bodies.items():
            _write(out_dir / "bodies" / f"{number}.md", body)
        _write(out_dir / "items.jsonl", "".join(item.model_dump_json() + "\n" for item in items))
        _write(out_dir / "excluded.jsonl", "".join(item.model_dump_json() + "\n" for item in excluded))
    except (OSError, ValueError, KeyError, TypeError, ValidationError) as exc:
        raise CollectError("could not collect evaluation data") from exc
    return items, excluded


def _write(path: Path, content: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(content)


def load_items(out_dir: Path) -> list[Item]:
    return [
        Item.model_validate_json(line) for line in (out_dir / "items.jsonl").read_text(encoding="utf-8").splitlines()
    ]


def load_excluded(out_dir: Path) -> list[Excluded]:
    return [
        Excluded.model_validate_json(line)
        for line in (out_dir / "excluded.jsonl").read_text(encoding="utf-8").splitlines()
    ]
