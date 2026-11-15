"""Issue の起票時点の本文と実行記録から評価用データを収集する。"""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from tools.review_triage.client import SystemOneClient, api_key_from_env
from tools.review_triage.models import (
    API_ENDPOINT,
    DEFAULT_MODEL_ID,
    STATE_CHAR_LIMIT,
    ClientOutcome,
    ErrorKind,
    HttpRequest,
    HttpResponse,
    ScoreAnswer,
    ScoreQuestion,
    SystemOneRequest,
    state_digest,
)
from tools.review_triage.state import _secret_reasons  # pyright: ignore[reportPrivateUsage]

_FORMAT_PATH = Path(__file__).resolve().parents[2] / ".agents/scripts/issue_format.py"
_spec = importlib.util.spec_from_file_location("issue_format", _FORMAT_PATH)
if _spec is None or _spec.loader is None:
    raise ImportError("issue_format could not be loaded")
_format = importlib.util.module_from_spec(_spec)
sys.modules["issue_format"] = _format
_spec.loader.exec_module(_format)

GhRunner = Callable[[Sequence[str]], str]
CALL_LIMIT = 34
CALIBRATION_SIZE = 10
SELECT_LIMIT = 32
MAX_ATTEMPTS_PER_ITEM = 2
QUESTION_SET_VERSION = "size-1"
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
    size_row = r"(?m)^[ \t]*[|｜][^|｜\n]*規模[^|｜\n]*[|｜][^\n]*(?:\n|$)"
    body, count = re.subn(size_row, "", body)
    if count:
        removed.append("size_row")
    body, count = re.subn(r"(?m)^[ \t]*\|[ \t]*次の操作[ \t]*\|[^\n]*(?:\n|$)", "", body)
    if count:
        removed.append("next_action_row")
    if re.search(size_row, body) or re.search(r"能動時間\s*\d", body):
        return None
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
    comments: list[_Comment], repo: str, number: int, since: datetime, *, by_start: bool = False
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
        elif (
            record.skill == "issue-to-pr"
            and record.outcome == "merged"
            and (record.started_at if by_start else comment.created_at) >= since
        ):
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
    comment_records = start_records = 0
    try:
        for raw in _rest(gh, f"repos/{repo}/issues?state=all&per_page=100"):
            issue = _Issue.model_validate(raw)
            if issue.pull_request is not None:
                continue
            comments = [_Comment.model_validate(c) for c in _rest(gh, f"repos/{repo}/issues/{issue.number}/comments")]
            if not any(_format.extract_block(c.body, "run-record").status != "missing" for c in comments):
                continue
            record, comment, reason = _choose_record(comments, repo, issue.number, since)
            start_record, _, _ = _choose_record(comments, repo, issue.number, since, by_start=True)
            comment_records += record is not None
            start_records += start_record is not None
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
        _write(
            out_dir / "collect.json",
            json.dumps(
                {"since": since.isoformat(), "comment_records": comment_records, "start_records": start_records}
            )
            + "\n",
        )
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


class Assignment(BaseModel):
    calibration: tuple[int, ...]
    heldout: tuple[int, ...]
    unselected: tuple[int, ...]


def split(items: Sequence[Item]) -> Assignment:
    numbers = sorted(item.number for item in items)
    if len(numbers) != len(set(numbers)):
        raise ValueError("duplicate issue number")
    unselected = numbers[:-SELECT_LIMIT]
    selected = numbers[-SELECT_LIMIT:]
    return Assignment(
        calibration=tuple(selected[:CALIBRATION_SIZE]),
        heldout=tuple(selected[CALIBRATION_SIZE:]),
        unselected=tuple(unselected),
    )


def size_question(levels: Sequence[str]) -> ScoreQuestion:
    descriptions = (
        "at most 30 minutes",
        "over 30 minutes and at most 2 hours",
        "over 2 hours and at most 6 hours",
        "over 6 hours and at most 16 hours; splitting is recommended",
        "over 16 hours; splitting is required",
    )
    if len(levels) != len(descriptions):
        raise ValueError("expected five size levels")
    return ScoreQuestion(
        instructions="Estimate the upper bound of active work time for the issue in the `issue` section.",
        criteria=tuple(f"{level}: {description}" for level, description in zip(levels, descriptions, strict=True)),
    )


def build_request(item: Item, body: str, levels: Sequence[str]) -> SystemOneRequest:
    state = build_state(body)
    if state is None or state_digest(state.sections)[0] != item.state_sha256:
        raise ValueError("issue state does not match collected state")
    return SystemOneRequest(
        model=DEFAULT_MODEL_ID,
        state=state.sections,
        questions={"size": size_question(levels)},
        state_sha256=item.state_sha256,
        question_set_version=QUESTION_SET_VERSION,
        purpose="finding",
        finding_ids=(f"issue-{item.number}",),
    )


class LedgerError(Exception):
    """送信枠の記録を安全に読み書きできない。"""


class _LedgerLine(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Reservation(_LedgerLine):
    type: Literal["reserved"]
    attempt_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    number: int = Field(ge=1)
    payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    state_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    timestamp: AwareDatetime


class _Result(_LedgerLine):
    type: Literal["result"]
    attempt_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    ok: bool
    error_kind: ErrorKind | None
    calls_made: int = Field(ge=0, le=1)
    response_model: str | None


_LEDGER_ADAPTER: TypeAdapter[_Reservation | _Result] = TypeAdapter(_Reservation | _Result)
_RETRYABLE = {ErrorKind.TIMEOUT, ErrorKind.CONNECTION, ErrorKind.RATE_LIMIT, ErrorKind.SERVICE}
_ACCESS = {ErrorKind.NO_KEY, ErrorKind.AUTH, ErrorKind.TLS, ErrorKind.REDIRECT}


def _ledger_rows(stream: Any) -> list[_Reservation | _Result]:
    stream.seek(0)
    content: str = stream.read()
    if content and not content.endswith("\n"):
        raise LedgerError("incomplete ledger")
    rows: list[_Reservation | _Result] = []
    reservations: dict[str, _Reservation] = {}
    results: set[str] = set()
    try:
        for line in content.splitlines():
            row = _LEDGER_ADAPTER.validate_json(line)
            if isinstance(row, _Reservation):
                if row.attempt_id in reservations:
                    raise LedgerError("duplicate reservation")
                reservations[row.attempt_id] = row
            else:
                if row.attempt_id not in reservations or row.attempt_id in results:
                    raise LedgerError("orphan or duplicate result")
                if row.ok != (row.error_kind is None) or row.ok != (row.response_model is not None):
                    raise LedgerError("inconsistent result")
                results.add(row.attempt_id)
            rows.append(row)
    except (ValidationError, ValueError) as exc:
        raise LedgerError("invalid ledger") from exc
    return rows


def _append_line(path: Path, content: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.write(content + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _attempts(rows: Sequence[_Reservation | _Result], number: int) -> list[dict[str, object]]:
    attempts: list[dict[str, object]] = []
    by_id: dict[str, dict[str, object]] = {}
    for row in rows:
        if isinstance(row, _Reservation) and row.number == number:
            entry: dict[str, object] = row.model_dump(mode="json")
            entry["result"] = None
            attempts.append(entry)
            by_id[row.attempt_id] = entry
        elif isinstance(row, _Result) and row.attempt_id in by_id:
            by_id[row.attempt_id]["result"] = row.model_dump(mode="json")
    return attempts


def _eligible(attempts: list[dict[str, object]]) -> bool:
    if not attempts:
        return True
    if len(attempts) >= MAX_ATTEMPTS_PER_ITEM:
        return False
    result = attempts[-1]["result"]
    if result is None:
        return True
    assert isinstance(result, dict)
    return not result["ok"] and result["error_kind"] in _RETRYABLE


class CallLedger:
    def __init__(self, path: Path, limit: int = CALL_LIMIT) -> None:
        if not 0 <= limit <= CALL_LIMIT:
            raise ValueError("invalid call limit")
        self.path = path
        self.limit = limit
        self._fresh = False

    def _open(self, *, create: bool = False) -> Any:
        flags = os.O_RDWR | os.O_APPEND
        if create:
            flags |= os.O_CREAT | os.O_EXCL
        fd = os.open(self.path, flags, 0o600)
        stream = os.fdopen(fd, "r+", encoding="utf-8")
        fcntl.flock(stream, fcntl.LOCK_EX)
        return stream

    def _read_rows(self) -> list[_Reservation | _Result]:
        try:
            with self._open() as stream:
                return _ledger_rows(stream)
        except FileNotFoundError as exc:
            if self._fresh:
                return []
            raise LedgerError("cannot read ledger") from exc
        except (OSError, UnicodeError) as exc:
            raise LedgerError("cannot read ledger") from exc

    def used(self) -> int:
        return sum(isinstance(row, _Reservation) for row in self._read_rows())

    def attempts(self, number: int) -> list[dict[str, object]]:
        return _attempts(self._read_rows(), number)

    def access_stopped(self) -> bool:
        return any(isinstance(row, _Result) and row.error_kind in _ACCESS for row in self._read_rows())

    def reserve(self, number: int, payload_sha256: str, state_sha256: str) -> str | None:
        try:
            with self._open(create=self._fresh) as stream:
                self._fresh = False
                rows = _ledger_rows(stream)
                if sum(isinstance(row, _Reservation) for row in rows) >= self.limit:
                    return None
                if not _eligible(_attempts(rows, number)):
                    return None
                if any(isinstance(row, _Result) and row.error_kind in _ACCESS for row in rows):
                    return None
                attempt_id = uuid.uuid4().hex
                row = _Reservation(
                    type="reserved",
                    attempt_id=attempt_id,
                    number=number,
                    payload_sha256=payload_sha256,
                    state_sha256=state_sha256,
                    timestamp=datetime.now(timezone.utc),
                )
                stream.write(row.model_dump_json() + "\n")
                stream.flush()
                os.fsync(stream.fileno())
                return attempt_id
        except (OSError, UnicodeError, ValidationError) as exc:
            raise LedgerError("cannot reserve call") from exc

    def record_result(self, attempt_id: str, outcome: ClientOutcome) -> None:
        try:
            with self._open() as stream:
                rows = _ledger_rows(stream)
                reservation = next(
                    (row for row in rows if isinstance(row, _Reservation) and row.attempt_id == attempt_id), None
                )
                if reservation is None or any(
                    isinstance(row, _Result) and row.attempt_id == attempt_id for row in rows
                ):
                    raise LedgerError("invalid result attempt")
                if outcome.request_sha256 != reservation.payload_sha256 or outcome.finding_ids != (
                    f"issue-{reservation.number}",
                ):
                    raise LedgerError("result does not match reservation")
                row = _Result(
                    type="result",
                    attempt_id=attempt_id,
                    ok=outcome.ok,
                    error_kind=outcome.error.kind if outcome.error else None,
                    calls_made=outcome.calls_made,
                    response_model=outcome.response.model if outcome.response else None,
                )
                stream.write(row.model_dump_json() + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except (OSError, UnicodeError, ValidationError) as exc:
            raise LedgerError("cannot record result") from exc


class FakeTransport:
    def __init__(self, responses: Sequence[HttpResponse | Exception]) -> None:
        self._responses = iter(responses)
        self.calls = 0

    def send(self, request: HttpRequest) -> HttpResponse:
        self.calls += 1
        response = next(self._responses)
        if isinstance(response, Exception):
            raise response
        return response


def load_fake_responses(path: Path) -> list[HttpResponse | Exception]:
    raw: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("fake responses must be an array")
    responses: list[HttpResponse | Exception] = []
    for entry in cast("list[object]", raw):
        if not isinstance(entry, dict):
            raise ValueError("invalid fake response")
        value = cast("dict[str, Any]", entry)
        if set(value) == {"raise"} and value["raise"] in ("timeout", "connection"):
            responses.append(TimeoutError() if value["raise"] == "timeout" else ConnectionError())
        elif set(value) == {"status", "body"}:
            responses.append(
                HttpResponse(
                    status=value["status"], headers={}, body=json.dumps(value["body"]).encode(), final_url=API_ENDPOINT
                )
            )
        else:
            raise ValueError("invalid fake response")
    return responses


class SendSummary(BaseModel):
    sent: int
    skipped_existing: int
    unsent: dict[int, Literal["stopped_by_access", "budget_exhausted"]]


def _read_send_mode(out_dir: Path) -> Literal["live", "fake"] | None:
    try:
        value: object = json.loads((out_dir / "send-mode.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if value == {"mode": "live"}:
        return "live"
    if value == {"mode": "fake"}:
        return "fake"
    raise ValueError("invalid send mode")


def _record_send_mode(out_dir: Path, ledger: CallLedger, mode: Literal["live", "fake"]) -> None:
    path = out_dir / "send-mode.json"
    if not path.exists():
        # 以前の記録の送信元は判別できないため、後から live と決めない。
        for existing in (out_dir / "outcomes.jsonl", out_dir / "hashes.txt", ledger.path):
            if existing.exists() and existing.stat().st_size:
                raise LedgerError("send mode missing from existing records")
        try:
            _write(path, json.dumps({"mode": mode}) + "\n")
        except FileExistsError:
            pass  # 同時起動した送信処理が先に作成した。
    if _read_send_mode(out_dir) != mode:
        raise LedgerError("send mode differs from existing records")


def _check_send_records(out_dir: Path, ledger: CallLedger) -> None:
    mode = out_dir / "send-mode.json"
    outcomes = out_dir / "outcomes.jsonl"
    hashes = out_dir / "hashes.txt"
    traces = any(path.exists() for path in (mode, outcomes, hashes))
    if not ledger.path.exists():
        if traces:
            raise LedgerError("ledger missing from existing records")
        ledger._fresh = True  # 初回の予約だけが ledger を作成する。  # pyright: ignore[reportPrivateUsage]
        return
    used = ledger.used()
    if traces and not used:
        raise LedgerError("empty ledger with existing records")
    try:
        counts = [
            len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0 for path in (outcomes, hashes)
        ]
    except (OSError, UnicodeError) as exc:
        raise LedgerError("cannot read send records") from exc
    if any(count > used for count in counts):
        raise LedgerError("ledger has fewer reservations than send records")


def send(out_dir: Path, *, client: SystemOneClient, ledger: CallLedger, levels: Sequence[str]) -> SendSummary:
    _check_send_records(out_dir, ledger)
    # 明示的な transport はテスト用や差し替えの可能性があるため fake とする。
    mode: Literal["live", "fake"] = "live" if client._transport is None else "fake"  # pyright: ignore[reportPrivateUsage]
    _record_send_mode(out_dir, ledger, mode)
    items = load_items(out_dir)
    assignment = split(items)
    by_number = {item.number: item for item in items}
    numbers = assignment.calibration + assignment.heldout
    sent = 0
    skipped = 0
    unsent: dict[int, Literal["stopped_by_access", "budget_exhausted"]] = {}
    ledger.used()  # 壊れた記録では送信前に停止する。
    for number in numbers:
        attempts = ledger.attempts(number)
        if not _eligible(attempts):
            skipped += 1
            continue
        if ledger.access_stopped():
            if not attempts:
                unsent[number] = "stopped_by_access"
            continue
        if ledger.used() >= ledger.limit:
            if not attempts:
                unsent[number] = "budget_exhausted"
            continue
        item = by_number[number]
        body = (out_dir / "bodies" / f"{number}.md").read_text(encoding="utf-8")
        request = build_request(item, body, levels)
        payload = json.dumps(request.to_api_payload(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        payload_hash = hashlib.sha256(payload).hexdigest()
        while _eligible(attempts):
            attempt_id = ledger.reserve(number, payload_hash, item.state_sha256)
            if attempt_id is None:
                attempts = ledger.attempts(number)
                if not attempts:
                    unsent[number] = "stopped_by_access" if ledger.access_stopped() else "budget_exhausted"
                break
            # 予約後、送信前に記録する。保存に失敗しても予約は消費済みとする。
            _append_line(out_dir / "hashes.txt", f"{number} {payload_hash}")
            outcome = client.evaluate(request)
            sent += 1
            _append_line(out_dir / "outcomes.jsonl", outcome.model_dump_json())
            ledger.record_result(attempt_id, outcome)
            attempts = ledger.attempts(number)
    return SendSummary(sent=sent, skipped_existing=skipped, unsent=unsent)


Verdict = Literal["Go", "No-go", "insufficient_data", "blocked_access"]


class ItemResult(BaseModel):
    number: int
    split: Literal["calibration", "heldout"]
    status: Literal["success", "failure", "abstained", "unsent"]
    unsent_reason: str | None = None
    jev_level: str | None = None
    confidence: float | None = None
    label: str
    actual: str


class Metrics(BaseModel):
    total: int
    agree: int
    under: int
    over: int


class Report(BaseModel):
    mode: Literal["live", "fake"]
    verdict: Verdict
    reasons: list[str]
    threshold: float | None
    counts: dict[str, int]
    heldout_label: Metrics
    heldout_combined: Metrics
    heldout_success_only_label: Metrics
    heldout_success_only_combined: Metrics
    heldout_jev_only: Metrics
    models: list[str]
    items: list[ItemResult]
    notes: list[str]
    issue_proposal: str | None


def _prediction(result: ItemResult, threshold: float | None) -> str:
    if threshold is not None and result.jev_level is not None and result.confidence is not None:
        if result.confidence >= threshold:
            return result.jev_level
    return result.label


def _metrics(
    results: Sequence[ItemResult], levels: Sequence[str], threshold: float | None, *, jev: bool = False
) -> Metrics:
    agree = under = over = 0
    for result in results:
        prediction = result.jev_level if jev else _prediction(result, threshold)
        if prediction is None:
            raise ValueError("missing Jev prediction")
        difference = levels.index(result.actual) - levels.index(prediction)
        agree += difference == 0
        under += difference > 0
        over += difference < 0
    return Metrics(total=len(results), agree=agree, under=under, over=over)


def _answer(outcome: ClientOutcome, levels: Sequence[str]) -> tuple[str, float] | None:
    if outcome.response is None:
        return None
    answer = outcome.response.answers.get("size")
    if not isinstance(answer, ScoreAnswer) or not answer.probabilities:
        return None
    probabilities = answer.probabilities
    if any(
        key not in {str(i) for i in range(len(levels))} or not math.isfinite(value) or not 0 <= value <= 1
        for key, value in probabilities.items()
    ):
        return None
    index = min((int(key) for key in probabilities), key=lambda i: (-probabilities[str(i)], i))
    return levels[index], answer.confidence


def evaluate(out_dir: Path, *, levels: Sequence[str]) -> Report:
    recorded_mode = _read_send_mode(out_dir)
    if not levels or len(set(levels)) != len(levels):
        raise ValueError("invalid levels")
    items = load_items(out_dir)
    excluded = load_excluded(out_dir)
    assignment = split(items)
    numbers = [item.number for item in items] + [item.number for item in excluded]
    if len(numbers) != len(set(numbers)):
        raise ValueError("duplicate candidate")
    path = out_dir / "outcomes.jsonl"
    outcomes = (
        [ClientOutcome.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines()]
        if path.exists()
        else []
    )
    selected = set(assignment.calibration + assignment.heldout)
    latest: dict[int, ClientOutcome] = {}
    for outcome in outcomes:
        match = re.fullmatch(r"issue-([1-9][0-9]*)", outcome.finding_ids[0]) if outcome.purpose == "finding" else None
        if match is None or int(match.group(1)) not in selected:
            raise ValueError("outcome does not match assignment")
        latest[int(match.group(1))] = outcome
    access_stopped = any(outcome.error is not None and outcome.error.kind in _ACCESS for outcome in outcomes)
    unsent_reason = (
        "stopped_by_access" if access_stopped else "budget_exhausted" if len(outcomes) >= CALL_LIMIT else "not_run"
    )
    results: list[ItemResult] = []
    for item in items:
        if item.number not in selected:
            continue
        label = item.label_at_run.removeprefix("size: ")
        if not item.label_at_run.startswith("size: ") or label not in levels or item.actual_size not in levels:
            raise ValueError("invalid item size")
        outcome = latest.get(item.number)
        answer = _answer(outcome, levels) if outcome is not None and outcome.ok else None
        status: Literal["success", "failure", "abstained", "unsent"] = (
            "unsent" if outcome is None else "failure" if not outcome.ok else "success" if answer else "abstained"
        )
        results.append(
            ItemResult(
                number=item.number,
                split="calibration" if item.number in assignment.calibration else "heldout",
                status=status,
                unsent_reason=unsent_reason if outcome is None else None,
                jev_level=answer[0] if answer else None,
                confidence=answer[1] if answer else None,
                label=label,
                actual=item.actual_size,
            )
        )
    calibration = [r for r in results if r.split == "calibration"]
    heldout = [r for r in results if r.split == "heldout"]
    base = _metrics(calibration, levels, None)
    threshold: float | None = None
    best = base.agree
    for candidate in (0.9, 0.8, 0.7, 0.6, 0.5, 0.0):
        metric = _metrics(calibration, levels, candidate)
        if metric.under <= base.under and metric.agree > best:
            best, threshold = metric.agree, candidate
    label_metric = _metrics(heldout, levels, None)
    combined = _metrics(heldout, levels, threshold)
    successful = [r for r in heldout if r.status == "success"]
    attempted = [latest[r.number] for r in results if r.number in latest]
    access_kinds = _ACCESS | _RETRYABLE
    blocked = (
        bool(attempted)
        and all(o.error is not None and o.error.kind in access_kinds for o in attempted)
        and all(r.unsent_reason in {"stopped_by_access", "budget_exhausted"} for r in results if r.status == "unsent")
    )
    reasons: list[str] = []
    if blocked:
        verdict: Verdict = "blocked_access"
        client_count = sum(
            o.error is not None
            and o.error.kind in {ErrorKind.NO_KEY, ErrorKind.AUTH, ErrorKind.TLS, ErrorKind.REDIRECT}
            for o in attempted
        )
        reasons.append(
            f"アクセス失敗: クライアント側 {client_count} 件、接続・サーバ側 {len(attempted) - client_count} 件"
        )
    elif sum(r.status == "success" for r in calibration) < 8 or len(successful) < 15:
        verdict = "insufficient_data"
        reasons.append("成功件数が較正 8 件または held-out 15 件に満たない")
    elif (
        combined.agree * 100 >= 57 * combined.total
        and (combined.agree - label_metric.agree) * 100 >= 15 * combined.total
        and combined.under <= label_metric.under
        and combined.under * 50 <= 7 * combined.total
    ):
        verdict = "Go"
        reasons.append("一致率と過小の条件をすべて満たした")
    else:
        verdict = "No-go"
        reasons.append("一致率または過小の条件を満たさない")
    counts = {
        "candidates": len(numbers),
        "excluded": len(excluded),
        "unselected": len(assignment.unselected),
        "calibration": len(assignment.calibration),
        "heldout": len(assignment.heldout),
    }
    for status_name in ("success", "failure", "abstained", "unsent"):
        counts[status_name] = sum(r.status == status_name for r in results)
    for entry in excluded:
        counts[entry.reason] = counts.get(entry.reason, 0) + 1
    if counts["candidates"] != counts["excluded"] + counts["unselected"] + counts["calibration"] + counts[
        "heldout"
    ] or counts["calibration"] + counts["heldout"] != sum(
        counts[s] for s in ("success", "failure", "abstained", "unsent")
    ):
        raise ValueError("candidate counts do not balance")
    metadata_path = out_dir / "collect.json"
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        since = datetime.fromisoformat(metadata["since"])
        if since.tzinfo is None:
            raise ValueError("naive collection date")
        comment_count = metadata["comment_records"]
        start_count = metadata["start_records"]
        if not isinstance(comment_count, int) or not isinstance(start_count, int):
            raise ValueError("invalid collection counts")
        notes = [
            f"対象記録のある候補: コメント投稿日時 {comment_count} 件、実行開始日時 {start_count} 件"
            f"（差 {comment_count - start_count:+d} 件）。"
        ]
    else:
        notes = ["collect の since が記録されていないため、開始日時との差は集計できない。"]
    if recorded_mode is None:
        notes.append("send が未実行のため、実 API の精度として扱わない。")
    return Report(
        mode=recorded_mode or "fake",
        verdict=verdict,
        reasons=reasons,
        threshold=threshold,
        counts=counts,
        heldout_label=label_metric,
        heldout_combined=combined,
        heldout_success_only_label=_metrics(successful, levels, None),
        heldout_success_only_combined=_metrics(successful, levels, threshold),
        heldout_jev_only=_metrics(successful, levels, 0.0, jev=True),
        models=sorted({o.response.model for o in outcomes if o.response is not None}),
        items=results,
        notes=notes,
        issue_proposal=(
            "目的: 規模見積もりの補助。作るもの: issue-authoring の既定 OFF の助言。"
            "対象外: 自動ラベル変更。受け入れ条件: 明示時のみ助言し、既存の起票を妨げない。"
            if verdict == "Go"
            else None
        ),
    )


def render_markdown(report: Report) -> str:
    lines = [
        f"## Jev 規模見積もり評価: {report.verdict}",
        "",
        *report.reasons,
        f"mode: {report.mode}",
        f"閾値: {report.threshold if report.threshold is not None else '常にラベル'}",
        "",
        "### 件数",
    ]
    lines.extend(f"- {key}: {value}" for key, value in report.counts.items())
    lines += ["", "### held-out 指標", "| 指標 | 一致 | 過小 | 過大 | 件数 |", "| --- | --- | --- | --- | --- |"]
    for name, metric in (
        ("ラベル", report.heldout_label),
        ("併用", report.heldout_combined),
        ("成功のみ ラベル", report.heldout_success_only_label),
        ("成功のみ 併用", report.heldout_success_only_combined),
        ("Jev 単独", report.heldout_jev_only),
    ):
        rate = f"{metric.agree / metric.total:.1%}" if metric.total else "—"
        lines.append(f"| {name} | {metric.agree} ({rate}) | {metric.under} | {metric.over} | {metric.total} |")
    lines += ["", "基準: 一致 21/50 (42%)、過小 7/50 (14%)。", f"モデル: {', '.join(report.models) or 'なし'}"]
    for result in report.items:
        if result.status != "success":
            lines.append(
                f"- issue-{result.number}: {result.status}"
                + (f" ({result.unsent_reason})" if result.unsent_reason else "")
            )
    lines.extend(report.notes)
    if report.mode == "fake":
        lines.append("fake の応答は精度として扱わない。")
    if report.issue_proposal:
        lines += ["", "### 別 Issue 案", report.issue_proposal]
    return "\n".join(lines) + "\n"


def _gh(args: Sequence[str]) -> str:
    result = subprocess.run(["gh", *args], check=True, capture_output=True, text=True)
    return result.stdout


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Issue 規模見積もりの評価")
    commands = parser.add_subparsers(dest="command", required=True)
    collect_parser = commands.add_parser("collect")
    collect_parser.add_argument("--repo", required=True)
    collect_parser.add_argument("--since", required=True)
    collect_parser.add_argument("--out-dir", required=True, type=Path)
    send_parser = commands.add_parser("send")
    send_parser.add_argument("--out-dir", required=True, type=Path)
    send_parser.add_argument("--ledger", required=True, type=Path)
    transport = send_parser.add_mutually_exclusive_group(required=True)
    transport.add_argument("--live", action="store_true")
    transport.add_argument("--fake-responses", type=Path)
    eval_parser = commands.add_parser("evaluate")
    eval_parser.add_argument("--out-dir", required=True, type=Path)
    eval_parser.add_argument("--report-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        levels = size_levels("usaturn/agent-workspace")
        if args.command == "collect":
            since = datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            collect(args.repo, since, args.out_dir, gh=_gh)
        elif args.command == "send":
            fake = args.fake_responses is not None
            client = SystemOneClient(
                api_key="fake-key" if fake else api_key_from_env(),
                model=DEFAULT_MODEL_ID,
                transport=FakeTransport(load_fake_responses(args.fake_responses)) if fake else None,
                max_calls=CALL_LIMIT,
            )
            send(args.out_dir, client=client, ledger=CallLedger(args.ledger), levels=levels)
        else:
            report = evaluate(args.out_dir, levels=levels)
            args.report_dir.mkdir(mode=0o700)
            _write(args.report_dir / "report.json", report.model_dump_json(indent=2) + "\n")
            _write(args.report_dir / "report.md", render_markdown(report))
        return 0
    except (
        CollectError,
        LedgerError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
        StopIteration,
    ) as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
