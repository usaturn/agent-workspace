"""Collect issue bodies and label history as they were at filing time."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field

from tools.review_triage.client import SystemOneClient, api_key_from_env
from tools.review_triage.models import (
    DEFAULT_MODEL_ID,
    STATE_CHAR_LIMIT,
    ChoiceAnswer,
    ChoiceQuestion,
    ClientOutcome,
    ErrorKind,
    NoulAnswer,
    NoulQuestion,
    Question,
    ScoreAnswer,
    ScoreQuestion,
    SystemOneRequest,
    state_digest,
)

Family = Literal["type", "priority", "source"]
FAMILIES: tuple[Family, ...] = ("type", "priority", "source")
FILING_WINDOW_SECONDS = 600
QUESTION_SET_VERSION = "issue-label-v1"
ISSUE_CAP = 33
_PRE_SEND_ERRORS = frozenset(
    kind.value
    for kind in (
        ErrorKind.NO_KEY,
        ErrorKind.TOO_LARGE,
        ErrorKind.INVALID_REQUEST,
        ErrorKind.NOT_ALLOWED,
        ErrorKind.CALL_BUDGET,
    )
)


class IssueRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    number: int
    created_at: str
    original_body: str | None
    exclusion: str | None
    filing_labels: dict[Family, str | None]
    final_labels: dict[Family, str | None]
    corrected: dict[Family, bool]
    added_later: dict[Family, bool]
    triage_needed: bool = False


class ScanUnavailable(Exception):
    """秘密情報の検査を実行できなかった。"""


SecretScanner = Callable[[str], bool]


def gitleaks_scan(text: str) -> bool:
    """設定ファイルの影響を排除して検査し、検出以外の失敗は送出する。"""
    env = os.environ.copy()
    env.pop("GITLEAKS_CONFIG", None)
    env.pop("GITLEAKS_CONFIG_TOML", None)
    try:
        with tempfile.TemporaryDirectory() as directory:
            ignore = Path(directory) / "ignore"
            ignore.touch(mode=0o600)
            result = subprocess.run(
                [
                    "gitleaks",
                    "stdin",
                    "--no-banner",
                    "--redact",
                    "--exit-code",
                    "7",
                    "--gitleaks-ignore-path",
                    str(ignore),
                ],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=directory,
                env=env,
                check=False,
            )
    except OSError as exc:
        raise ScanUnavailable("gitleaks could not be run") from exc
    if result.returncode == 0:
        return False
    if result.returncode == 7:
        return True
    raise ScanUnavailable(f"gitleaks failed with exit code {result.returncode}")


_COMMENT = re.compile(r"<!--[\s\S]*?(?:-->|\Z)")
_LABEL = re.compile(
    r"(?<![A-Za-z0-9_])[`*_'\"]*(?:type|priority|source|size|area|triage)[`*_'\"]*"
    r"[ \t\u3000]*[:：][ \t\u3000]*[`*_'\"]*[a-z0-9_][a-z0-9_.-]*[`*_'\"]*",
    re.IGNORECASE,
)
_LEAK_FAMILY = re.compile(
    r"(?<![A-Za-z0-9_])(?:type|priority|source|size|area|triage)(?![A-Za-z0-9_])"
    r"|種別|優先度|起票の契機|規模|対象領域",
    re.IGNORECASE,
)
_HEADING = re.compile(r"^ {0,3}(#{1,2})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def sanitize_body(body: str) -> str:
    """コメントと概要の表を除き、装飾された英語のラベル表記を伏せる。"""
    lines = _COMMENT.sub("", body).splitlines(keepends=True)
    kept: list[str] = []
    summary = False
    fence: str | None = None
    for line in lines:
        match = _FENCE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not line[match.end() :].strip():
                fence = None
            kept.append(line)
            continue
        if fence is None:
            heading = _HEADING.match(line.rstrip("\r\n"))
            if heading and heading.group(1) == "##":
                summary = heading.group(2).strip() == "概要"
            if summary and "|" in line:
                continue
        kept.append(line)
    return _LABEL.sub("[label]", "".join(kept))


def load_label_definitions(repo_root: Path) -> dict[Family, dict[str, str]]:
    """Issue 書式の helper を読み込み、その定義を使う。"""
    path = repo_root / ".agents" / "scripts" / "issue_format.py"
    name = "_issue_label_eval_format_" + hashlib.sha256(str(path.resolve()).encode()).hexdigest()
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
        rules = module.load_rules("usaturn/agent-workspace", root=repo_root)
    finally:
        sys.modules.pop(name, None)
    result: dict[Family, dict[str, str]] = {family: {} for family in FAMILIES}
    for family in FAMILIES:
        result[family] = {label.value: label.description for label in rules.labels if label.family == family}
    return result


def build_questions(definitions: Mapping[Family, Mapping[str, str]]) -> dict[str, Question]:
    return {
        "type": ChoiceQuestion(
            instructions="本文に最も当てはまる種別を選んでください。", criteria=dict(definitions["type"])
        ),
        "source": ChoiceQuestion(
            instructions="本文から起票の契機を選んでください。", criteria=dict(definitions["source"])
        ),
        "priority": ScoreQuestion(
            instructions="本文から優先度を影響の小さい順に評価してください。",
            criteria=tuple(definitions["priority"][f"P{level}"] for level in (3, 2, 1, 0)),
        ),
        "none_fit": NoulQuestion(instructions="本文から type・source・priority の3系統のどれも決められませんか。"),
    }


class Prepared(BaseModel):
    number: int
    request: SystemOneRequest | None
    exclusion: str | None


def prepare(
    record: IssueRecord,
    questions: Mapping[str, Question],
    *,
    scan: SecretScanner,
    model: str = DEFAULT_MODEL_ID,
) -> Prepared:
    if record.exclusion is not None or record.original_body is None:
        return Prepared(number=record.number, request=None, exclusion=record.exclusion or "original_body_unavailable")
    body = sanitize_body(record.original_body)
    if scan(body):
        return Prepared(number=record.number, request=None, exclusion="secret_suspected")
    values = {value for labels in (record.filing_labels, record.final_labels) for value in labels.values() if value}
    value_patterns = [re.compile(rf"(?<!\w){re.escape(value)}(?!\w)", re.IGNORECASE) for value in values]
    for line in body.splitlines():
        if _LEAK_FAMILY.search(line) and any(pattern.search(line) for pattern in value_patterns):
            return Prepared(number=record.number, request=None, exclusion="leak_detected")
    if "issue-format:metadata" in body.casefold():
        return Prepared(number=record.number, request=None, exclusion="leak_detected")
    if len(body) > STATE_CHAR_LIMIT:
        return Prepared(number=record.number, request=None, exclusion="too_large")
    state = {"body": body}
    request = SystemOneRequest(
        model=model,
        state=state,
        questions=dict(questions),
        state_sha256=state_digest(state)[0],
        question_set_version=QUESTION_SET_VERSION,
        purpose="finding",
        finding_ids=(f"issue-{record.number}",),
    )
    return Prepared(number=record.number, request=request, exclusion=None)


class Evaluator(Protocol):
    def evaluate(self, request: SystemOneRequest) -> ClientOutcome: ...


class _Reserved(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event: Literal["reserved"]
    number: int = Field(ge=1)
    attempt: int = Field(ge=1)
    payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    state_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    timestamp: str


class _Result(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event: Literal["result"]
    number: int = Field(ge=1)
    attempt: int = Field(ge=1)
    ok: bool
    error_kind: str | None
    request_id: str | None
    model: str
    request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    calls_made: int = Field(default=1, ge=0)


def _read_budget(stream: IO[str]) -> list[_Reserved | _Result]:
    stream.seek(0)
    text = stream.read()
    if text and not text.endswith("\n"):
        raise ValueError("incomplete budget record")
    rows: list[_Reserved | _Result] = []
    reservations: dict[tuple[int, int], _Reserved] = {}
    results: set[tuple[int, int]] = set()
    for line in text.split("\n")[:-1]:
        data: object = json.loads(line)
        if not isinstance(data, dict):
            raise ValueError("invalid budget record")
        data = cast(dict[str, object], data)
        if data.get("event") == "reserved":
            reservation = _Reserved.model_validate(data)
            key = (reservation.number, reservation.attempt)
            if key in reservations or (
                reservation.attempt > 1 and (reservation.number, reservation.attempt - 1) not in results
            ):
                raise ValueError("duplicate or out-of-order reservation")
            reservations[key] = reservation
            rows.append(reservation)
        elif data.get("event") == "result":
            result = _Result.model_validate(data)
            key = (result.number, result.attempt)
            if (
                key not in reservations
                or key in results
                or reservations[key].payload_sha256 != result.request_sha256
                or result.ok != (result.error_kind is None)
                or (
                    result.calls_made == 0
                    and (result.ok or result.request_id is not None or result.error_kind not in _PRE_SEND_ERRORS)
                )
            ):
                raise ValueError("invalid result for reservation")
            results.add(key)
            rows.append(result)
        else:
            raise ValueError("unknown budget record")
    return rows


def _consumed_reservations(rows: Sequence[_Reserved | _Result]) -> list[_Reserved]:
    not_sent = {(row.number, row.attempt) for row in rows if isinstance(row, _Result) and row.calls_made == 0}
    return [row for row in rows if isinstance(row, _Reserved) and (row.number, row.attempt) not in not_sent]


class LedgerUnavailable(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def _append_json(stream: IO[str], data: Mapping[str, object]) -> None:
    stream.seek(0, os.SEEK_END)
    stream.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


def _private_directory(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)


def _write_new_json(path: Path, data: object) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, separators=(",", ":"))
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


class SendLedger:
    def __init__(self, private_dir: Path, *, cap: int = ISSUE_CAP) -> None:
        if type(cap) is not int or not 1 <= cap <= ISSUE_CAP:
            raise ValueError("invalid send cap")
        self.private_dir = private_dir
        self.cap = cap
        self._retryable: set[int] = set()
        _private_directory(private_dir)

    def _open(self) -> IO[str]:
        fd = os.open(self.private_dir / "budget.jsonl", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return os.fdopen(fd, "r+", encoding="utf-8")
        except BaseException:
            os.close(fd)
            raise

    def _open_checked(self) -> IO[str]:
        try:
            return self._open()
        except BlockingIOError as exc:
            raise LedgerUnavailable("ledger_locked") from exc
        except OSError as exc:
            raise LedgerUnavailable("ledger_unreadable") from exc

    @staticmethod
    def _read_checked(stream: IO[str]) -> list[_Reserved | _Result]:
        try:
            return _read_budget(stream)
        except (OSError, ValueError) as exc:
            raise LedgerUnavailable("ledger_unreadable") from exc

    def read_rows(self) -> list[_Reserved | _Result]:
        with self._open_checked() as stream:
            return self._read_checked(stream)

    def attempted_issues(self) -> set[int]:
        return {row.number for row in _consumed_reservations(self.read_rows())}

    def send(self, number: int, attempt: int, request: SystemOneRequest, client: Evaluator) -> ClientOutcome | None:
        if number < 1 or attempt not in (1, 2) or request.finding_ids != (f"issue-{number}",):
            raise ValueError("invalid issue or attempt")
        with self._open_checked() as stream:
            rows = self._read_checked(stream)
            reservations = [row for row in rows if isinstance(row, _Reserved)]
            consumed = _consumed_reservations(rows)
            if len(consumed) >= self.cap:
                return None
            previous = [row for row in reservations if row.number == number]
            if (attempt == 1 and any(row.number == number for row in consumed)) or (
                attempt == 2 and (number not in self._retryable or not previous)
            ):
                return None
            # ファイルと result 行を対応させ、未送信の試行も上書きせず残す。
            ledger_attempt = previous[-1].attempt + 1 if previous else 1
            payload = request.to_api_payload()
            encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            payload_hash = hashlib.sha256(encoded).hexdigest()
            state_hash = state_digest(request.state)[0]
            if attempt == 2 and previous[-1].payload_sha256 != payload_hash:
                raise ValueError("retry payload mismatch")
            if state_hash != request.state_sha256:
                raise ValueError("state hash mismatch")
            payload_dir = self.private_dir / "payloads"
            outcome_dir = self.private_dir / "outcomes"
            _private_directory(payload_dir)
            _private_directory(outcome_dir)
            scope = {
                "number": number,
                "attempt": ledger_attempt,
                "payload_sha256": payload_hash,
                "state_sha256": state_hash,
                "question_set_version": request.question_set_version,
                "sections": {
                    name: hashlib.sha256(value.encode("utf-8")).hexdigest() for name, value in request.state.items()
                },
            }
            _write_new_json(payload_dir / f"issue-{number}-{ledger_attempt}.json", {"payload": payload, **scope})
            fd = os.open(self.private_dir / "hashes.txt", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as hashes:
                _append_json(hashes, scope)
            reservation = _Reserved(
                event="reserved",
                number=number,
                attempt=ledger_attempt,
                payload_sha256=payload_hash,
                state_sha256=state_hash,
                timestamp=datetime.now(UTC).isoformat(),
            )
            _append_json(stream, reservation.model_dump(mode="json"))
            self._retryable.discard(number)
            outcome = client.evaluate(request)
            if outcome.request_sha256 != payload_hash:
                raise RuntimeError("client request hash mismatch")
            if outcome.calls_made == 0 and (
                outcome.ok
                or outcome.response is not None
                or outcome.error is None
                or outcome.error.kind.value not in _PRE_SEND_ERRORS
            ):
                raise RuntimeError("contradictory zero-call outcome")
            result = _Result(
                event="result",
                number=number,
                attempt=ledger_attempt,
                ok=outcome.ok,
                error_kind=outcome.error.kind.value if outcome.error else None,
                request_id=outcome.response.request_id if outcome.response else None,
                model=outcome.response.model if outcome.response else outcome.model_requested,
                request_sha256=outcome.request_sha256,
                calls_made=outcome.calls_made,
            )
            _append_json(stream, result.model_dump(mode="json"))
            _write_new_json(outcome_dir / f"issue-{number}-{ledger_attempt}.json", outcome.model_dump(mode="json"))
            if (
                outcome.error
                and outcome.error.retryable
                and outcome.error.kind
                in {
                    ErrorKind.TIMEOUT,
                    ErrorKind.CONNECTION,
                    ErrorKind.RATE_LIMIT,
                    ErrorKind.SERVICE,
                }
            ):
                self._retryable.add(number)
            return outcome


class RunSummary(BaseModel):
    selected: list[int]
    evaluated: list[int]
    failed: dict[int, str]
    not_sent: dict[int, str]
    excluded: dict[int, str]


def select_targets(records: Sequence[IssueRecord], limit: int) -> list[int]:
    if limit < 0:
        raise ValueError("negative selection limit")
    eligible = (record for record in records if record.exclusion is None and record.original_body is not None)
    return [
        record.number for record in sorted(eligible, key=lambda r: (not any(r.corrected.values()), -r.number))[:limit]
    ]


def run(
    records: Sequence[IssueRecord],
    ledger: SendLedger,
    client: Evaluator,
    questions: Mapping[str, Question],
    *,
    scan: SecretScanner,
) -> RunSummary:
    by_number = {record.number: record for record in records}
    if len(by_number) != len(records):
        raise ValueError("duplicate issue number")
    prepared = {record.number: prepare(record, questions, scan=scan) for record in records}
    excluded = {
        number: item.exclusion or "original_body_unavailable"
        for number, item in prepared.items()
        if item.request is None
    }
    selected = select_targets([record for record in records if record.number not in excluded], ISSUE_CAP)
    selection_path = ledger.private_dir / "selection.json"
    if selection_path.exists():
        if json.loads(selection_path.read_text(encoding="utf-8")) != selected:
            raise ValueError("selection differs from previous run")
    else:
        _write_new_json(selection_path, selected)
    summary = RunSummary(selected=selected, evaluated=[], failed={}, not_sent={}, excluded=excluded)
    _save_summary(ledger.private_dir, summary)
    try:
        attempted = ledger.attempted_issues()
    except LedgerUnavailable as exc:
        summary.not_sent.update(dict.fromkeys(selected, exc.reason))
        _save_summary(ledger.private_dir, summary)
        return summary
    stopped = False
    for index, number in enumerate(selected):
        if number in attempted:
            summary.not_sent[number] = "already_attempted"
            continue
        if stopped:
            summary.not_sent[number] = "stopped_access"
            continue
        request = prepared[number].request
        assert request is not None
        try:
            outcome = ledger.send(number, 1, request, client)
            if outcome is None:
                already_attempted = number in ledger.attempted_issues()
                summary.not_sent[number] = "already_attempted" if already_attempted else "cap_reached"
                continue
        except LedgerUnavailable as exc:
            summary.not_sent.update(
                {
                    remaining: "already_attempted" if remaining in attempted else exc.reason
                    for remaining in selected[index:]
                }
            )
            break
        if (
            outcome.error
            and outcome.error.retryable
            and outcome.error.kind
            in {
                ErrorKind.TIMEOUT,
                ErrorKind.CONNECTION,
                ErrorKind.RATE_LIMIT,
                ErrorKind.SERVICE,
            }
        ):
            try:
                retry = ledger.send(number, 2, request, client)
            except LedgerUnavailable as exc:
                assert outcome.error is not None
                summary.failed[number] = outcome.error.kind.value
                summary.not_sent.update(
                    {
                        remaining: "already_attempted" if remaining in attempted else exc.reason
                        for remaining in selected[index + 1 :]
                    }
                )
                break
            if retry is not None:
                outcome = retry
        if outcome.ok:
            summary.evaluated.append(number)
        else:
            assert outcome.error is not None
            if outcome.calls_made == 0:
                summary.not_sent[number] = outcome.error.kind.value
            else:
                summary.failed[number] = outcome.error.kind.value
            if outcome.error.kind in (ErrorKind.AUTH, ErrorKind.NO_KEY):
                stopped = True
    _save_summary(ledger.private_dir, summary)
    return summary


def _save_summary(private_dir: Path, summary: RunSummary) -> None:
    _write_new_json(private_dir / f"run-{datetime.now(UTC):%Y%m%dT%H%M%S.%fZ}.json", summary.model_dump(mode="json"))


class _PageInfo(BaseModel):
    hasNextPage: bool


class _Label(BaseModel):
    name: str


class _Labels(BaseModel):
    nodes: list[_Label]
    pageInfo: _PageInfo | None = None


class _Edit(BaseModel):
    editedAt: str
    deletedAt: str | None
    diff: str | None


class _Edits(BaseModel):
    totalCount: int
    nodes: list[_Edit]


class _Event(BaseModel):
    typename: str = Field(alias="__typename")
    createdAt: str
    label: _Label | None


class _Timeline(BaseModel):
    nodes: list[_Event]
    pageInfo: _PageInfo | None = None


class _Node(BaseModel):
    number: int
    createdAt: str
    lastEditedAt: str | None
    body: str
    labels: _Labels
    userContentEdits: _Edits
    timelineItems: _Timeline


def _timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return result


def _single_labels(names: set[str]) -> dict[Family, str | None]:
    result: dict[Family, str | None] = {}
    for family in FAMILIES:
        values = {name.removeprefix(f"{family}: ").strip() for name in names if name.startswith(f"{family}: ")}
        result[family] = next(iter(values)) if len(values) == 1 else None
    return result


def build_record(node: Mapping[str, object]) -> IssueRecord:
    issue = _Node.model_validate(node)
    for page in (issue.labels.pageInfo, issue.timelineItems.pageInfo):
        if page is not None and page.hasNextPage:
            raise ValueError("incomplete label or timeline history")

    original: str | None = None
    if issue.lastEditedAt is None:
        original = issue.body
    else:
        edits = issue.userContentEdits
        if edits.totalCount == len(edits.nodes) and edits.nodes and all(edit.diff for edit in edits.nodes):
            latest_time = max(_timestamp(edit.editedAt) for edit in edits.nodes)
            latest = [edit for edit in edits.nodes if _timestamp(edit.editedAt) == latest_time]
            initial = [
                edit.diff
                for edit in edits.nodes
                if edit.deletedAt is None and _timestamp(edit.editedAt) == _timestamp(issue.createdAt)
            ]
            if len(initial) == 1 and all(edit.diff == issue.body for edit in latest):
                original = initial[0]

    created = _timestamp(issue.createdAt)
    names: set[str] = set()
    for event in sorted(issue.timelineItems.nodes, key=lambda event: _timestamp(event.createdAt)):
        seconds = (_timestamp(event.createdAt) - created).total_seconds()
        if not 0 <= seconds <= FILING_WINDOW_SECONDS:
            continue
        if event.label is None:
            raise ValueError("label history contains a deleted label")
        if event.typename == "LabeledEvent":
            names.add(event.label.name)
        elif event.typename == "UnlabeledEvent":
            names.discard(event.label.name)
        else:
            raise ValueError("unexpected timeline event")
    filing = _single_labels(names)
    final = _single_labels({label.name for label in issue.labels.nodes})
    return IssueRecord(
        number=issue.number,
        created_at=issue.createdAt,
        original_body=original,
        exclusion="original_body_unavailable" if original is None else None,
        filing_labels=filing,
        final_labels=final,
        corrected={f: filing[f] is not None and final[f] is not None and filing[f] != final[f] for f in FAMILIES},
        added_later={f: filing[f] is None and final[f] is not None for f in FAMILIES},
        triage_needed=any(label.name == "triage: needed" for label in issue.labels.nodes),
    )


_QUERY = """
query($search: String!, $endCursor: String) {
  search(query: $search, type: ISSUE, first: 100, after: $endCursor) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on Issue {
        number title createdAt lastEditedAt body
        labels(first: 100) { nodes { name } pageInfo { hasNextPage } }
        userContentEdits(first: 100) { totalCount nodes { editedAt deletedAt diff } }
        timelineItems(first: 100, itemTypes: [LABELED_EVENT, UNLABELED_EVENT]) {
          pageInfo { hasNextPage }
          nodes {
            __typename
            ... on LabeledEvent { createdAt label { name } }
            ... on UnlabeledEvent { createdAt label { name } }
          }
        }
      }
    }
  }
}
"""


def _run(argv: Sequence[str]) -> str:
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout


def fetch_nodes(repository: str, *, run: Callable[[Sequence[str]], str] = _run) -> list[dict[str, object]]:
    found: dict[int, dict[str, object]] = {}
    decoder = json.JSONDecoder()
    for priority in ("P0", "P1", "P2", "P3"):
        search = f'repo:{repository} is:issue label:"priority: {priority}"'
        output = run(["gh", "api", "graphql", "--paginate", "-f", f"query={_QUERY}", "-f", f"search={search}"])
        remaining = output.strip()
        pages = 0
        expected_more = True
        while remaining:
            data, end = decoder.raw_decode(remaining)
            remaining = remaining[end:].lstrip()
            result = data["data"]["search"]
            if result["issueCount"] > 1000:
                raise ValueError("GitHub search exceeds the 1000-result limit")
            for node in result["nodes"]:
                issue = _Node.model_validate(node)
                if issue.labels.pageInfo is None or issue.timelineItems.pageInfo is None:
                    raise ValueError("missing pagination information")
                if issue.labels.pageInfo.hasNextPage or issue.timelineItems.pageInfo.hasNextPage:
                    raise ValueError("incomplete label or timeline history")
                found[issue.number] = node
            pages += 1
            expected_more = result["pageInfo"]["hasNextPage"]
        if not pages or expected_more:
            raise ValueError("incomplete search results")
    return list(found.values())


def collect(
    private_dir: Path,
    *,
    repository: str = "usaturn/agent-workspace",
    fetch: Callable[[str], list[dict[str, object]]] = fetch_nodes,
) -> Path:
    records = [build_record(node).model_dump(mode="json") for node in fetch(repository)]
    private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(private_dir, 0o700)
    path = private_dir / f"dataset-{datetime.now(UTC):%Y%m%dT%H%M%S.%fZ}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(records, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return path


Band = Literal["high", "mid", "low"]
BANDS: tuple[Band, ...] = ("high", "mid", "low")
Verdict = Literal["Go", "No-go", "insufficient_data", "blocked_access"]


def band_of(confidence: float) -> Band:
    return "high" if confidence >= 0.9 else "mid" if confidence >= 0.6 else "low"


def predicted_priority(answer: ScoreAnswer) -> str:
    if answer.probabilities:
        levels = {int(key): value for key, value in answer.probabilities.items()}
        if not levels or any(level not in range(4) for level in levels):
            raise ValueError("invalid priority probability levels")
        level = min(levels, key=lambda item: (-levels[item], abs(item - answer.score), item))
    else:
        if not 0 <= answer.score <= 3:
            raise ValueError("invalid priority score")
        level = int(answer.score + 0.5)
    if level not in range(4):
        raise ValueError("invalid priority score")
    return f"P{3 - level}"


class BandStat(BaseModel):
    count: int = 0
    matched: int = 0
    rate: float | None = None


class FamilyReport(BaseModel):
    bands: dict[Band, BandStat]
    excluded: dict[str, int] = Field(default_factory=dict)
    abstained: int = 0
    abstained_matched: int = 0
    corrected_bands: dict[Band, int]
    corrected_not_evaluated: int = 0
    verdict: Verdict = "insufficient_data"
    reasons: list[str] = Field(default_factory=list)


class Report(BaseModel):
    families: dict[Family, FamilyReport]
    verdict: Verdict
    counts: dict[str, int]
    models: list[str]
    question_set_version: str
    input_gaps: list[str]


def aggregate(records: Sequence[IssueRecord], private_dir: Path) -> Report:
    by_number = {record.number: record for record in records}
    if len(by_number) != len(records):
        raise ValueError("duplicate issue number")
    selection_path = private_dir / "selection.json"
    summaries = [
        RunSummary.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(private_dir.glob("run-*.json"))
    ]
    exclusions = {
        record.number: record.exclusion or "original_body_unavailable"
        for record in records
        if record.exclusion is not None or record.original_body is None
    }
    for summary in summaries:
        exclusions.update(summary.excluded)
    selected = select_targets([record for record in records if record.number not in exclusions], ISSUE_CAP)
    if selection_path.exists() and json.loads(selection_path.read_text(encoding="utf-8")) != selected:
        raise ValueError("selection differs from dataset")
    if any(summary.selected != selected for summary in summaries):
        raise ValueError("run selection differs from dataset")
    reasons: dict[int, str] = {}
    for summary in summaries:
        reasons.update(summary.not_sent)
        reasons.update(summary.failed)
    ledger = SendLedger(private_dir)
    rows = ledger.read_rows()
    consumed = _consumed_reservations(rows)
    if any(row.number not in selected for row in rows):
        raise ValueError("ledger contains an unselected issue")
    results = {(row.number, row.attempt): row for row in rows if isinstance(row, _Result)}
    attempts: dict[int, list[_Reserved]] = {}
    for row in consumed:
        attempts.setdefault(row.number, []).append(row)
    successes: dict[int, ClientOutcome] = {}
    models: set[str] = set()
    failed: dict[int, str] = {}
    for number, reservations in attempts.items():
        latest = reservations[-1]
        result = results.get((number, latest.attempt))
        if result is None:
            failed[number] = "unknown_result"
        elif not result.ok:
            failed[number] = result.error_kind or "unknown_result"
        else:
            path = private_dir / "outcomes" / f"issue-{number}-{latest.attempt}.json"
            outcome = ClientOutcome.model_validate_json(path.read_text(encoding="utf-8"))
            if (
                not outcome.ok
                or outcome.response is None
                or outcome.request_sha256 != result.request_sha256
                or outcome.finding_ids != (f"issue-{number}",)
                or outcome.response.model != result.model
            ):
                raise ValueError("outcome does not match ledger")
            payload_path = private_dir / "payloads" / f"issue-{number}-{latest.attempt}.json"
            payload_info = json.loads(payload_path.read_text(encoding="utf-8"))
            if payload_info.get("question_set_version") != QUESTION_SET_VERSION:
                raise ValueError("question set version mismatch")
            successes[number] = outcome
            models.add(outcome.response.model)
    not_sent = {number: reasons.get(number, "not_sent") for number in selected if number not in attempts}
    for row in rows:
        if isinstance(row, _Result) and row.calls_made == 0 and row.number in not_sent and row.number not in reasons:
            not_sent[row.number] = row.error_kind or "not_sent"
    counts = {
        "collected": len(records),
        "excluded": len(exclusions),
        "selected": len(selected),
        "evaluated": len(successes),
        "failed": len(failed),
        "not_sent": len(not_sent),
        "sends": len(consumed),
    }
    for reason in set(not_sent.values()):
        counts[f"not_sent:{reason}"] = sum(value == reason for value in not_sent.values())
    for reason in set(failed.values()):
        counts[f"failed:{reason}"] = sum(value == reason for value in failed.values())
    for reason in set(exclusions.values()):
        counts[f"excluded:{reason}"] = sum(value == reason for value in exclusions.values())
    for family in FAMILIES:
        counts[f"added_later:{family}"] = sum(record.added_later[family] for record in records)
    if counts["selected"] != counts["evaluated"] + counts["failed"] + counts["not_sent"]:
        raise ValueError("selected issue counts do not add up")
    families: dict[Family, FamilyReport] = {}
    access_errors = {"auth", "no_key", "connection", "timeout", "tls"}
    blocked = not successes and bool(access_errors & (set(failed.values()) | set(not_sent.values())))
    for family in FAMILIES:
        fam = FamilyReport(bands={b: BandStat() for b in BANDS}, corrected_bands=dict.fromkeys(BANDS, 0))
        for record in records:
            outcome = successes.get(record.number)
            if outcome is None or record.final_labels[family] is None:
                if record.corrected[family]:
                    fam.corrected_not_evaluated += 1
                if outcome is not None:
                    fam.excluded["no_single_final_label"] = fam.excluded.get("no_single_final_label", 0) + 1
                continue
            assert outcome.response is not None
            answers = outcome.response.answers
            answer = answers.get(family)
            abstention = answers.get("none_fit")
            if (
                not isinstance(abstention, NoulAnswer)
                or (family == "priority" and not isinstance(answer, ScoreAnswer))
                or (family != "priority" and not isinstance(answer, ChoiceAnswer))
            ):
                raise ValueError("missing or invalid answer")
            assert isinstance(answer, (ScoreAnswer, ChoiceAnswer))
            prediction = predicted_priority(answer) if isinstance(answer, ScoreAnswer) else answer.choice
            band = band_of(answer.confidence)
            stat = fam.bands[band]
            stat.count += 1
            matched = prediction == record.final_labels[family]
            stat.matched += int(matched)
            if abstention.noul >= 0.5:
                fam.abstained += 1
                fam.abstained_matched += int(matched)
            if record.corrected[family]:
                fam.corrected_bands[band] += 1
        if sum(stat.count for stat in fam.bands.values()) + sum(fam.excluded.values()) != len(successes):
            raise ValueError("family counts do not add up")
        for stat in fam.bands.values():
            stat.rate = stat.matched / stat.count if stat.count else None
        corrected = sum(fam.corrected_bands.values())
        high = fam.bands["high"]
        low_corrected = fam.corrected_bands["low"]
        if blocked:
            fam.verdict = "blocked_access"
            fam.reasons.append("評価できた件が 0 件で、認証または接続に失敗")
        elif high.count < 10 or corrected < 3:
            fam.verdict = "insufficient_data"
        elif cast(float, high.rate) < 0.9 or low_corrected * 2 <= corrected:
            fam.verdict = "No-go"
        else:
            fam.verdict = "Go"
        rate = f"{high.rate:.1%}" if high.rate is not None else "算出不可"
        fam.reasons.extend(
            [
                f"高い帯: {high.count} 件（必要 10 件以上）、一致率 {rate}（必要 90% 以上）",
                f"評価できた直した件: {corrected} 件（必要 3 件以上）、低い帯 {low_corrected} 件（必要 過半数）",
            ]
        )
        families[family] = fam
    rank: dict[Verdict, int] = {"Go": 0, "No-go": 1, "insufficient_data": 2, "blocked_access": 3}
    triage_count = sum(record.triage_needed for record in records)
    gaps = (
        ["収集された priority ラベル付き Issue に triage: needed が 0 件のため評価対象に含められない"]
        if not triage_count
        else []
    )
    return Report(
        families=families,
        verdict=max((f.verdict for f in families.values()), key=rank.__getitem__),
        counts=counts,
        models=sorted(models),
        question_set_version=QUESTION_SET_VERSION,
        input_gaps=gaps,
    )


def render_markdown(report: Report) -> str:
    lines = [f"## Issue ラベル評価: {report.verdict}", "", "### 件数"]
    lines.extend(f"- {key}: {value}" for key, value in sorted(report.counts.items()))
    for family, fam in report.families.items():
        lines.extend(["", f"### {family}: {fam.verdict}", *[f"- 根拠: {reason}" for reason in fam.reasons]])
        for band, stat in fam.bands.items():
            rate = f"{stat.rate:.1%}" if stat.rate is not None else "—"
            lines.append(f"- {band}: {stat.count} 件、一致 {stat.matched} 件、{rate}")
        excluded = "、".join(f"{reason}: {count} 件" for reason, count in sorted(fam.excluded.items())) or "なし"
        corrected = "、".join(f"{band}: {count} 件" for band, count in fam.corrected_bands.items())
        lines.append(f"- 系統の除外: {excluded}")
        lines.append(f"- 直した件: {corrected}、評価できなかった件: {fam.corrected_not_evaluated} 件")
        lines.append(f"- 棄権: {fam.abstained} 件（一致 {fam.abstained_matched} 件）")
    lines.extend(["", f"モデル: {', '.join(report.models) or 'なし'}", f"質問の版: {report.question_set_version}"])
    lines.extend(f"入力の不足: {gap}" for gap in report.input_gaps)
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Issue ラベルの評価")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("collect", "run", "report"):
        command = sub.add_parser(name)
        command.add_argument("--private-dir", type=Path, required=True)
        if name != "collect":
            command.add_argument("--dataset", type=Path, required=True)
        if name == "run":
            command.add_argument("--cap", type=int, default=ISSUE_CAP)
    args = parser.parse_args(argv)
    if args.command == "collect":
        print(collect(args.private_dir))
        return 0
    records = [IssueRecord.model_validate(item) for item in json.loads(args.dataset.read_text(encoding="utf-8"))]
    if args.command == "run":
        ledger = SendLedger(args.private_dir, cap=args.cap)
        root = Path(__file__).resolve().parents[2]
        questions = build_questions(load_label_definitions(root))
        client = SystemOneClient(api_key=api_key_from_env(), model=DEFAULT_MODEL_ID)
        summary = run(records, ledger, client, questions, scan=gitleaks_scan)
        print(
            f"選択: {len(summary.selected)} 件、評価: {len(summary.evaluated)} 件、"
            f"失敗: {len(summary.failed)} 件、未送信: {len(summary.not_sent)} 件"
        )
        for label, entries in (("失敗", summary.failed), ("未送信", summary.not_sent)):
            for reason in sorted(set(entries.values())):
                print(f"  {label} {reason}: {sum(value == reason for value in entries.values())} 件")
        if summary.failed or {"stopped_access", "auth", "no_key"} & set(summary.not_sent.values()):
            return 1
    else:
        report = aggregate(records, args.private_dir)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
        for name, content in (
            ("report.json", report.model_dump_json(indent=2) + "\n"),
            ("report.md", render_markdown(report)),
        ):
            path = args.private_dir / name
            if path.exists():
                path = args.private_dir / f"{path.stem}-{stamp}{path.suffix}"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(content)
            print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
