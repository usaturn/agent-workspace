"""Collect issue bodies and label history as they were at filing time."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Family = Literal["type", "priority", "source"]
FAMILIES: tuple[Family, ...] = ("type", "priority", "source")
FILING_WINDOW_SECONDS = 600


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
