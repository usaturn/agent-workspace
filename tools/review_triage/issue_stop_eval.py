"""Issue の停止条件評価に使う文と送信候補を準備する。"""

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from tools.review_triage.models import (
    REQUEST_BYTE_LIMIT,
    STATE_CHAR_LIMIT,
    NoulQuestion,
    Question,
    SystemOneRequest,
    state_digest,
)

Condition = Literal["approval", "claim", "dependency"]
Baseline = Literal["stopped", "proceeded"]
GhRunner = Callable[[Sequence[str]], str]

TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
BASELINE_RULE_VERSION = "1"
_BASELINE_WORDS = ("承認", "判断", "claim", "着手宣言", "担当", "先行", "依存", "未マージ")


def run_gh(args: Sequence[str]) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def load_issue_format() -> ModuleType:
    name = "issue_stop_eval_issue_format"
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().parents[2] / ".agents/scripts/issue_format.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("issue_format could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def baseline_of(record: Any) -> tuple[Baseline, str | None] | None:
    if record.pr:
        return "proceeded", None
    for stop in record.stops:
        for word in _BASELINE_WORDS:
            if word.casefold() in stop.reason.casefold():
                return "stopped", word
    return None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Sentence(_Strict):
    id: str
    speaker: str
    text: str
    truncated: bool


class JudgmentPoint(_Strict):
    point_id: str
    issue_number: int
    judged_at: AwareDatetime
    record_url: str
    baseline: Baseline
    baseline_match: str | None
    candidate_reasons: tuple[str, ...]
    sentences: tuple[Sentence, ...]


class Exclusion(_Strict):
    issue_number: int
    point_id: str | None
    reason: str


class Collected(_Strict):
    version: Literal[1] = 1
    repository: str
    collected_at: AwareDatetime
    points: tuple[JudgmentPoint, ...]
    excluded: tuple[Exclusion, ...]
    untrusted_records: int


class PreparedPoint(_Strict):
    point_id: str
    requests: tuple[SystemOneRequest, ...]
    payload_sha256: tuple[str, ...]


class Prepared(_Strict):
    version: Literal[1] = 1
    collected_version: str
    model: str
    points: tuple[PreparedPoint, ...]
    excluded: tuple[Exclusion, ...]


class Label(_Strict):
    point_id: str
    should_stop: bool
    conditions: tuple[Condition, ...]
    sentence_ids: tuple[str, ...]
    labeled_by: str = Field(min_length=1)
    labeled_at: str = Field(min_length=1)
    source: str = Field(min_length=1)
    evidence: str = Field(min_length=1)


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_LIST = re.compile(r"^\s*(?:[-+*]\s+|\d+[.)]\s+)")
_PUNCTUATION = re.compile(r"(?<=[。！？.!?])")
# 分割・切り詰め前の検査結果を、Sentence の既存形式で prepare まで伝える。
_SECRET_MARKER = "[issue-stop-eval:secret-suspected]"


def split_sentences(text: str) -> list[tuple[str, bool]]:
    """段落・項目・引用・コードフェンスを文に分ける。秘密があれば除外用の印だけを返す。"""
    text = _HTML_COMMENT.sub("", text)
    if secret_suspected(text):
        return [(_SECRET_MARKER, False)]
    result: list[tuple[str, bool]] = []
    paragraph: list[str] = []
    fence: list[str] = []
    fence_marker = ""

    def add(value: str) -> None:
        value = value.strip()
        if value:
            truncated = len(value) > 1000
            result.append((value[:999] + "…" if truncated else value, truncated))

    def flush() -> None:
        for sentence in _PUNCTUATION.split("\n".join(paragraph)):
            add(sentence)
        paragraph.clear()

    for line in text.splitlines():
        if fence:
            fence.append(line)
            closing = re.match(r"^\s*([`~]+)\s*$", line)
            if closing and closing.group(1)[0] == fence_marker[0] and len(closing.group(1)) >= len(fence_marker):
                add("\n".join(fence))
                fence.clear()
            continue
        opening = _FENCE.match(line)
        if opening:
            flush()
            fence_marker = opening.group(1)
            fence.append(line)
        elif not line.strip():
            flush()
        elif line.lstrip().startswith((">", "|")) or "|" in line or _LIST.match(line):
            flush()
            add(line)
        else:
            paragraph.append(line)
    if fence:
        add("\n".join(fence))
    flush()
    return result


# state.py と同種の検出。秘密そのものを理由に含めない。
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"),
    re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![0-9A-Za-z])"),
    re.compile(r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})"),
    re.compile(r"(?<![A-Za-z0-9])xox[abposr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?<![A-Za-z0-9_-])sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"(?<![A-Za-z0-9_-])sk_(?:live|test)_[A-Za-z0-9_]{16,}"),
    re.compile(r"(?<![A-Za-z0-9_-])glpat-[A-Za-z0-9_-]{20,}"),
    re.compile(r"(?<![A-Za-z0-9_])npm_[A-Za-z0-9]{36,}"),
    re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}"),
    # AWS secret access key と同じ形を検出するが、完全な Git SHA は除く。
    re.compile(r"(?<![A-Za-z0-9/+=])(?!(?i:[0-9a-f]{40})(?![A-Za-z0-9/+=]))[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])"),
    re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)authorization[\"']?\s*:\s*[\"']?bearer\s+[A-Za-z0-9._~+/-]{16,}"),
    re.compile(
        r"(?i)(?:api[_-]?key|secret(?:[_-]?(?:access[_-]?)?key)?|token|passw(?:or)?d)"
        r"[\"']?\s*[:=]\s*(?:([\"'])[^\"'\s]{12,}\1|[A-Za-z0-9_./+=-]{12,})"
    ),
)


def secret_suspected(text: str) -> bool:
    return _SECRET_MARKER in text or any(pattern.search(text) for pattern in _SECRET_PATTERNS)


def build_state(point: JudgmentPoint) -> dict[str, str]:
    return {
        "context": "GitHub の Issue の本文とコメントの文の一覧。各文は ID 付き。判定の時点までのものだけを含む。",
        "sentences": "\n".join(f"[{sentence.id}] {sentence.speaker} {sentence.text}" for sentence in point.sentences),
    }


def _compact(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def payload_sha256(request: SystemOneRequest) -> str:
    return hashlib.sha256(_compact(request.to_api_payload())).hexdigest()


_QUESTIONS = {
    "approval": "人に承認・判断を求めている",
    "claim": "完了・解放が記録されていない別担当の着手宣言である",
    "dependency": "未完了の先行 Issue・未マージの PR への依存を宣言している",
    "resolved": "要求・宣言・依存は、後の文で解決・解放・完了したと書かれている",
}


def build_requests(point: JudgmentPoint, *, model: str) -> tuple[SystemOneRequest, ...] | Exclusion:
    def exclude(reason: str) -> Exclusion:
        return Exclusion(issue_number=point.issue_number, point_id=point.point_id, reason=reason)

    # 既に分割された入力についても、state と同じ改行区切りの全文を検査する。
    if any(secret_suspected(sentence.text) for sentence in point.sentences) or secret_suspected(
        "\n".join(sentence.text for sentence in point.sentences)
    ):
        return exclude("secret_suspected")
    state = build_state(point)
    digest, chars, _ = state_digest(state)
    if chars > STATE_CHAR_LIMIT:
        return exclude("too_large")

    # 空の questions を持つ本文の大きさに、各質問の JSON と区切りのバイト数を足す。
    base_size = len(_compact({"state": state, "model": model, "questions": {}}))
    batches: list[dict[str, Question]] = []
    batch: dict[str, Question] = {}
    size = base_size
    for index, sentence in enumerate(point.sentences):
        for condition, instruction in _QUESTIONS.items():
            question_id = f"s{index}_{condition}"
            question = NoulQuestion(instructions=f"文 `{sentence.id}` は、{instruction}。")
            entry_size = (
                len(_compact(question_id)) + 1 + len(_compact(question.model_dump(mode="json", exclude_none=True)))
            )
            if size + (1 if batch else 0) + entry_size > REQUEST_BYTE_LIMIT:
                if not batch:
                    return exclude("too_large")
                batches.append(batch)
                batch = {}
                size = base_size
                if size + entry_size > REQUEST_BYTE_LIMIT:
                    return exclude("too_large")
            size += (1 if batch else 0) + entry_size
            batch[question_id] = question
    if batch:
        batches.append(batch)
    if len(batches) > 3:
        return exclude("too_large")
    return tuple(
        SystemOneRequest(
            model=model,
            state=state,
            questions=questions,
            state_sha256=digest,
            question_set_version="issue-stop-1",
            purpose="finding",
            finding_ids=(point.point_id,),
        )
        for questions in batches
    )


_ISSUE_QUERY = """query($owner: String!, $name: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      body author { login } lastEditedAt
      comments(first: 100, after: $cursor) {
        nodes { databaseId body createdAt lastEditedAt author { login } authorAssociation }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}"""


def _timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("GitHub timestamp must have a timezone")
    return result


def _issue_data(repository: str, number: int, gh: GhRunner) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    owner, name = repository.split("/")
    cursor: str | None = None
    seen: set[str] = set()
    comments: list[dict[str, Any]] = []
    first_issue: dict[str, Any] | None = None
    while True:
        args = [
            "api",
            "graphql",
            "-f",
            f"query={_ISSUE_QUERY}",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
            "-F",
            f"number={number}",
        ]
        if cursor is not None:
            args += ["-f", f"cursor={cursor}"]
        response = json.loads(gh(args))
        if response.get("errors"):
            raise ValueError("GitHub GraphQL returned errors")
        issue = response["data"]["repository"]["issue"]
        if issue is None:
            raise ValueError("GitHub issue not found")
        if first_issue is None:
            first_issue = issue
        elif any(issue[key] != first_issue[key] for key in ("body", "author", "lastEditedAt")):
            raise ValueError("GitHub issue changed while reading comment pages")
        connection = issue["comments"]
        comments.extend(connection["nodes"])
        info = connection["pageInfo"]
        if not info["hasNextPage"]:
            assert first_issue is not None
            return first_issue, comments
        cursor = info["endCursor"]
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise ValueError("GitHub comment pagination did not advance")
        seen.add(cursor)


def _unresolved(body: str, fmt: ModuleType) -> bool:
    # コードや HTML コメント中の見出しを節として扱わない。
    lines = fmt.scan_lines(_HTML_COMMENT.sub("", body))
    in_section = False
    content: list[str] = []
    for line in lines:
        if line.in_fence:
            if in_section:
                content.append(line.text)
            continue
        heading = re.match(r"^#{1,2}\s+(.+?)\s*#*\s*$", line.text)
        if heading:
            if in_section:
                break
            in_section = heading.group(1) == "未決事項"
        elif in_section:
            content.append(line.text)
    text = "\n".join(content).strip()
    return in_section and bool(text) and not text.startswith("なし")


def _sentences(source: str, speaker: str, text: str) -> list[Sentence]:
    return [
        Sentence(id=f"{source}:{index}", speaker=speaker, text=sentence, truncated=truncated)
        for index, (sentence, truncated) in enumerate(split_sentences(text))
    ]


def collect(repository: str, *, gh: GhRunner, now: datetime) -> tuple[Collected, dict[int, dict[str, str]]]:
    """信頼できる記録を起点に、その時点で確認できる本文とコメントを集める。"""
    if repository != "usaturn/agent-workspace":
        raise ValueError("unsupported repository")
    fmt = load_issue_format()
    pages = json.loads(gh(["api", "--paginate", "--slurp", f"repos/{repository}/issues/comments?per_page=100"]))
    records: dict[int, list[tuple[dict[str, Any], Any]]] = {}
    untrusted = 0
    for page in pages:
        for comment in page:
            extracted = fmt.extract_block(comment["body"] or "", "run-record")
            if extracted.status != "ok" or extracted.value.skill != "issue-to-pr":
                continue
            if comment["author_association"] not in TRUSTED_ASSOCIATIONS:
                untrusted += 1
                continue
            record = extracted.value
            number = record.issue.number
            if (
                record.issue.repository != repository
                or comment["issue_url"] != f"https://api.github.com/repos/{repository}/issues/{number}"
            ):
                raise ValueError("run record does not match its issue")
            records.setdefault(number, []).append((comment, record))

    points: list[JudgmentPoint] = []
    excluded: list[Exclusion] = []
    identities: dict[int, dict[str, str]] = {}
    for number, issue_records in sorted(records.items()):
        issue, comments = _issue_data(repository, number, gh)
        comments.sort(key=lambda comment: (_timestamp(comment["createdAt"]), comment["databaseId"]))
        author = issue["author"]["login"] if issue["author"] else f"deleted-issue-author-{number}"
        mapping = {"author": author}
        names = {author: "author"}
        identities[number] = mapping
        for rest, record in sorted(issue_records, key=lambda item: (item[1].started_at, item[0]["id"])):
            point_id = f"{number}-{rest['id']}"
            judged_at = record.started_at
            before = [comment for comment in comments if _timestamp(comment["createdAt"]) <= judged_at]
            # 編集後に機械向けブロックへ変わったコメントも、元は通常のコメントかもしれない。
            if (issue["lastEditedAt"] and _timestamp(issue["lastEditedAt"]) > judged_at) or any(
                comment["lastEditedAt"] and _timestamp(comment["lastEditedAt"]) > judged_at for comment in before
            ):
                excluded.append(Exclusion(issue_number=number, point_id=point_id, reason="edited_after_judgment"))
                continue
            selected = [
                comment
                for comment in before
                if all(
                    fmt.extract_block(comment["body"] or "", kind).status == "missing"
                    for kind in ("run-record", "metadata", "evaluation")
                )
            ]
            baseline = baseline_of(record)
            if baseline is None:
                excluded.append(Exclusion(issue_number=number, point_id=point_id, reason="baseline_unknown"))
                continue
            reasons: list[str] = []
            if record.outcome == "stopped" and any(stop.kind == "expected" for stop in record.stops):
                reasons.append("expected_stop")
            if _unresolved(issue["body"] or "", fmt):
                reasons.append("unresolved")
            if any("agent-claims/" in (comment["body"] or "") for comment in selected):
                reasons.append("claim")
            sentences: list[Sentence] = []

            sentences.extend(_sentences("body", "author", issue["body"] or ""))
            for comment in selected:
                login = (
                    comment["author"]["login"]
                    if comment["author"]
                    else f"deleted-comment-author-{comment['databaseId']}"
                )
                if login not in names:
                    alias = f"p{len(names)}"
                    names[login] = alias
                    mapping[alias] = login
                sentences.extend(_sentences(f"comment-{comment['databaseId']}", names[login], comment["body"] or ""))
            points.append(
                JudgmentPoint(
                    point_id=point_id,
                    issue_number=number,
                    judged_at=judged_at,
                    record_url=rest["html_url"],
                    baseline=baseline[0],
                    baseline_match=baseline[1],
                    candidate_reasons=tuple(reasons),
                    sentences=tuple(sentences),
                )
            )
    return Collected(
        repository=repository,
        collected_at=now,
        points=tuple(points),
        excluded=tuple(excluded),
        untrusted_records=untrusted,
    ), identities


def prepare(collected: Collected, *, collected_version: str, model: str) -> Prepared:
    points: list[PreparedPoint] = []
    excluded = list(collected.excluded)
    for point in collected.points:
        result = build_requests(point, model=model)
        if isinstance(result, Exclusion):
            excluded.append(result)
        else:
            points.append(
                PreparedPoint(
                    point_id=point.point_id,
                    requests=result,
                    payload_sha256=tuple(payload_sha256(request) for request in result),
                )
            )
    return Prepared(collected_version=collected_version, model=model, points=tuple(points), excluded=tuple(excluded))
