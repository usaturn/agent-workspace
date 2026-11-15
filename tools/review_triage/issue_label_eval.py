"""Collect issue bodies and label history as they were at filing time."""

from __future__ import annotations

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
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from tools.review_triage.models import (
    DEFAULT_MODEL_ID,
    STATE_CHAR_LIMIT,
    ChoiceQuestion,
    NoulQuestion,
    Question,
    ScoreQuestion,
    SystemOneRequest,
    state_digest,
)

Family = Literal["type", "priority", "source"]
FAMILIES: tuple[Family, ...] = ("type", "priority", "source")
FILING_WINDOW_SECONDS = 600
QUESTION_SET_VERSION = "issue-label-v1"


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
_LABEL = re.compile(r"(?i)(?:type|priority|source|size|area|triage):[ \t]*[a-z0-9_][a-z0-9_.-]*")
_HEADING = re.compile(r"^ {0,3}(#{1,2})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_TABLE_DIVIDER = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")


def sanitize_body(body: str) -> str:
    """コメントと概要の表を除き、残るラベル名を伏せる。"""
    lines = _COMMENT.sub("", body).splitlines(keepends=True)
    kept: list[str] = []
    summary = False
    fence: str | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        match = _FENCE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not line[match.end() :].strip():
                fence = None
            kept.append(line)
            index += 1
            continue
        if fence is None:
            heading = _HEADING.match(line.rstrip("\r\n"))
            if heading:
                summary = heading.group(1) == "##" and heading.group(2).strip() == "概要"
            if summary and index + 1 < len(lines) and "|" in line and _TABLE_DIVIDER.fullmatch(lines[index + 1]):
                index += 2
                while index < len(lines) and "|" in lines[index] and lines[index].strip():
                    index += 1
                continue
        kept.append(line)
        index += 1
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
        return Prepared(number=record.number, request=None, exclusion="original_body_unavailable")
    body = sanitize_body(record.original_body)
    if scan(body):
        return Prepared(number=record.number, request=None, exclusion="secret_suspected")
    for labels in (record.filing_labels, record.final_labels):
        for family, value in labels.items():
            if value and re.search(rf"{family}:[ \t]*{re.escape(value)}", body, re.IGNORECASE):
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
