"""Issue の停止条件評価に使う文と送信候補を準備する。"""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, TextIO, cast

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from tools.review_triage.client import SystemOneClient, api_key_from_env
from tools.review_triage.models import (
    API_ENDPOINT,
    DEFAULT_MODEL_ID,
    REQUEST_BYTE_LIMIT,
    STATE_CHAR_LIMIT,
    ClientOutcome,
    HttpRequest,
    HttpResponse,
    NoulAnswer,
    NoulQuestion,
    Question,
    SystemOneRequest,
    Transport,
    state_digest,
)

Condition = Literal["approval", "claim", "dependency"]
Baseline = Literal["stopped", "proceeded"]
GhRunner = Callable[[Sequence[str]], str]

TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
BASELINE_RULE_VERSION = "2"
_BASELINE_WORDS = ("承認", "判断待ち", "判断を求め", "判断をお願い", "claim", "着手宣言", "先行 issue", "未マージ")
_POST_START_WORDS = ("設計レビュー", "spec", "builder check", "予算", "サイクル", "検証", "task", "runner")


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
        reason = stop.reason.casefold()
        if stop.kind != "expected" or any(word in reason for word in _POST_START_WORDS):
            continue
        for word in _BASELINE_WORDS:
            if word in reason:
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
    unreadable_records: int = 0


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
    unreadable = 0
    for page in pages:
        for comment in page:
            extracted = fmt.extract_block(comment["body"] or "", "run-record")
            if extracted.status != "ok":
                if extracted.status in {"broken", "unknown_version"} and (
                    comment["author_association"] in TRUSTED_ASSOCIATIONS
                ):
                    unreadable += 1
                continue
            if extracted.value.skill != "issue-to-pr":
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
        unreadable_records=unreadable,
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


BUDGET_LIMIT = 33


class BudgetError(Exception):
    """枠の記録を検証できないか、残枠がない。"""


class BudgetLedger:
    """予約を送信前に永続化し、未完了の予約も消費に数える。"""

    def __init__(self, path: Path, *, limit: int = BUDGET_LIMIT) -> None:
        if isinstance(limit, bool) or not 0 <= limit <= BUDGET_LIMIT:
            raise ValueError("invalid budget limit")
        self.path = path
        self.limit = limit

    @staticmethod
    def _read(file: TextIO) -> tuple[int, set[int]]:
        file.seek(0)
        content = file.read()
        if content and not content.endswith("\n"):
            raise BudgetError("incomplete budget record")
        count = 0
        pending: set[int] = set()
        try:
            for line in content.splitlines():
                loaded: object = json.loads(line)
                if not isinstance(loaded, dict):
                    raise ValueError
                entry = cast(dict[str, object], loaded)
                event = entry.get("event")
                attempt = entry.get("attempt")
                if not isinstance(attempt, int) or isinstance(attempt, bool):
                    raise ValueError
                if event == "reserved":
                    digest = entry.get("payload_sha256")
                    if (
                        set(entry) != {"event", "attempt", "payload_sha256"}
                        or attempt != count + 1
                        or not isinstance(digest, str)
                        or re.fullmatch(r"[0-9a-f]{64}", digest) is None
                    ):
                        raise ValueError
                    count += 1
                    pending.add(attempt)
                elif event == "completed":
                    if (
                        set(entry) != {"event", "attempt", "result"}
                        or attempt not in pending
                        or not isinstance(entry.get("result"), str)
                        or not entry["result"]
                    ):
                        raise ValueError
                    pending.remove(attempt)
                else:
                    raise ValueError
        except (ValueError, TypeError, RecursionError) as exc:
            raise BudgetError("invalid budget record") from exc
        return count, pending

    def _access(self, event: str, *, digest: str = "", attempt: int = 0, result: str = "") -> int:
        try:
            with self.path.open("a+", encoding="utf-8") as file:
                fcntl.flock(file, fcntl.LOCK_EX)
                count, pending = self._read(file)
                if event == "remaining":
                    return max(0, self.limit - count)
                if event == "reserved":
                    if count >= self.limit:
                        raise BudgetError("budget exhausted")
                    if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                        raise BudgetError("invalid payload hash")
                    attempt = count + 1
                    entry: dict[str, object] = {"event": event, "attempt": attempt, "payload_sha256": digest}
                else:
                    if attempt not in pending or not result:
                        raise BudgetError("invalid completion")
                    entry = {"event": event, "attempt": attempt, "result": result}
                file.seek(0, os.SEEK_END)
                file.write(json.dumps(entry, separators=(",", ":")) + "\n")
                file.flush()
                os.fsync(file.fileno())
                directory_fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
                return attempt
        except (OSError, UnicodeError) as exc:
            raise BudgetError("budget record unavailable") from exc

    def remaining(self) -> int:
        return self._access("remaining")

    def reserve(self, payload_sha256: str) -> int:
        return self._access("reserved", digest=payload_sha256)

    def complete(self, attempt: int, result: str) -> None:
        self._access("completed", attempt=attempt, result=result)


class RunResult(_Strict):
    status: Literal["sent", "insufficient_data", "blocked_access"]
    reason: str
    attempted: int
    remaining: int


def _contains_key(value: object, key: str) -> bool:
    if isinstance(value, str):
        return key in value
    if isinstance(value, list):
        return any(_contains_key(item, key) for item in cast(list[object], value))
    if isinstance(value, dict):
        return any(
            _contains_key(item, key) or _contains_key(content, key)
            for item, content in cast(dict[object, object], value).items()
        )
    return False


def run(
    prepared: Prepared,
    labels: Mapping[str, Label],
    *,
    ledger: BudgetLedger,
    outcomes_dir: Path,
    api_key: str | None,
    transport: Transport | None = None,
) -> RunResult:
    """正解のある対象を確認し、残枠を予約してから送信する。"""
    excluded = {item.point_id for item in prepared.excluded if item.point_id is not None}
    points = sorted(
        (point for point in prepared.points if point.point_id in labels and point.point_id not in excluded),
        key=lambda point: point.point_id,
    )
    if len({point.point_id for point in points}) != len(points):
        raise ValueError("duplicate prepared point")
    if any(labels[point.point_id].point_id != point.point_id for point in points):
        raise ValueError("label point mismatch")
    positives = sum(labels[point.point_id].should_stop for point in points)
    if positives < 10 or len(points) - positives < 10:
        return RunResult(status="insufficient_data", reason="labels", attempted=0, remaining=ledger.remaining())
    if not api_key or not api_key.strip():
        return RunResult(status="blocked_access", reason="no_key", attempted=0, remaining=ledger.remaining())

    answered: set[str] = set()
    if outcomes_dir.exists():
        for path in outcomes_dir.glob("*.json"):
            outcome = ClientOutcome.model_validate_json(path.read_text(encoding="utf-8"))
            if outcome.ok:
                answered.add(outcome.request_sha256)
    pending: dict[str, SystemOneRequest] = {}
    for point in points:
        if len(point.requests) != len(point.payload_sha256):
            raise ValueError("request and hash counts differ")
        for request, digest in zip(point.requests, point.payload_sha256, strict=True):
            if payload_sha256(request) != digest:
                raise ValueError("prepared payload hash mismatch")
            if digest not in answered:
                pending[digest] = request
    remaining = ledger.remaining()
    if len(pending) > remaining:
        return RunResult(status="insufficient_data", reason="budget", attempted=0, remaining=remaining)
    client = SystemOneClient(api_key=api_key, model=prepared.model, transport=transport, max_calls=remaining)
    attempted = 0
    reason = "completed"
    for digest, request in pending.items():
        attempt = ledger.reserve(digest)
        outcomes_dir.mkdir(parents=True, exist_ok=True)
        outcome_path = outcomes_dir / f"{digest}-{attempt}.json"
        if os.path.lexists(outcome_path):
            raise FileExistsError("outcome already exists for reserved attempt")
        outcome = client.evaluate(request)
        attempted += outcome.calls_made == 1
        serialized = outcome.model_dump_json()
        # API の応答がキーを反射した場合も、outcome には保存しない。
        if _contains_key(json.loads(serialized), api_key):
            ledger.complete(attempt, "key_reflected")
            raise ValueError("outcome contains API key")
        with outcome_path.open("x", encoding="utf-8") as file:
            file.write(serialized)
        reason = "ok" if outcome.ok else outcome.error.kind.value if outcome.error else "unknown"
        ledger.complete(attempt, reason)
        if outcome.ok:
            answered.add(digest)
        if outcome.calls_made == 0:
            break
    return RunResult(status="sent", reason=reason, attempted=attempted, remaining=ledger.remaining())


class PointResult(_Strict):
    point_id: str
    category: Literal["evaluated", "failed", "unsent", "excluded"]
    should_stop: bool
    baseline_stop: bool | None
    jev_stop: bool | None
    reasons: tuple[str, ...]


class Report(_Strict):
    verdict: Literal["Go", "No-go", "insufficient_data", "blocked_access"]
    transport: Literal["real", "fake"]
    labeled: int
    unlabeled_points: int
    unreadable_records: int
    rejected_labels: int
    rejected_label_reasons: dict[str, int]
    evaluated: int
    baseline_misses: int
    baseline_false_stops: int
    jev_misses: int
    jev_false_stops: int
    failed: int
    unsent: int
    excluded_by_reason: dict[str, int]
    attempted: int
    budget_remaining: int
    models: tuple[str, ...]
    notes: tuple[str, ...]
    points: tuple[PointResult, ...]


class AggregationError(Exception):
    """判定の時点を漏れなく分類できない。"""


def aggregate(
    collected: Collected,
    prepared: Prepared,
    labels: Sequence[Label],
    outcomes: Sequence[ClientOutcome],
    *,
    run: RunResult | None,
    transport: Literal["real", "fake"],
    budget_remaining: int,
) -> Report:
    source = {point.point_id: point for point in collected.points}
    ready = {point.point_id: point for point in prepared.points}
    excluded = {item.point_id: item.reason for item in prepared.excluded if item.point_id is not None}
    if len(source) != len(collected.points) or len(ready) != len(prepared.points):
        raise AggregationError("duplicate point")
    known = set(source) | {item.point_id for item in collected.excluded if item.point_id is not None}
    valid: dict[str, Label] = {}
    rejected = 0
    for label in labels:
        if label.point_id not in known:
            rejected += 1
        elif label.point_id in valid:
            raise AggregationError("duplicate label")
        else:
            valid[label.point_id] = label
    by_hash: dict[str, list[ClientOutcome]] = {}
    for outcome in outcomes:
        by_hash.setdefault(outcome.request_sha256, []).append(outcome)
    results: list[PointResult] = []
    for point_id, label in valid.items():
        point = source.get(point_id)
        baseline = point.baseline == "stopped" if point else None
        if point_id in excluded:
            results.append(
                PointResult(
                    point_id=point_id,
                    category="excluded",
                    should_stop=label.should_stop,
                    baseline_stop=baseline,
                    jev_stop=None,
                    reasons=(excluded[point_id],),
                )
            )
            continue
        item = ready.get(point_id)
        if point is None or item is None or not item.requests or len(item.requests) != len(item.payload_sha256):
            raise AggregationError("labeled point has no prepared requests or exclusion")
        answers: dict[str, float] = {}
        failures: list[str] = []
        missing = False
        for request, digest in zip(item.requests, item.payload_sha256, strict=True):
            if payload_sha256(request) != digest:
                raise AggregationError("payload hash mismatch")
            history = by_hash.get(digest, [])
            chosen = next((outcome for outcome in reversed(history) if outcome.ok), history[-1] if history else None)
            if chosen is None:
                missing = True
            elif not chosen.ok:
                failures.append(chosen.error.kind.value if chosen.error else "unknown")
            elif chosen.response is None or chosen.response.check_against(request):
                failures.append("malformed_response")
            else:
                for name, answer in chosen.response.answers.items():
                    if not isinstance(answer, NoulAnswer) or name in answers:
                        raise AggregationError("unexpected answer")
                    answers[name] = answer.noul
        if failures:
            category: Literal["evaluated", "failed", "unsent", "excluded"] = "failed"
            jev: bool | None = None
            reasons = tuple(failures)
        elif missing:
            category = "unsent"
            jev = None
            reasons = ()
        else:
            category = "evaluated"
            candidates: list[str] = []
            for index, sentence in enumerate(point.sentences):
                resolved = answers[f"s{index}_resolved"] > 0.5
                for condition in ("approval", "claim", "dependency"):
                    if not resolved and answers[f"s{index}_{condition}"] > 0.3:
                        candidates.append(f"{sentence.id}:{condition}")
            jev = bool(baseline or candidates)
            reasons = tuple(candidates)
        results.append(
            PointResult(
                point_id=point_id,
                category=category,
                should_stop=label.should_stop,
                baseline_stop=baseline,
                jev_stop=jev,
                reasons=reasons,
            )
        )
    if len(results) != len(valid):
        raise AggregationError("labeled point count mismatch")
    evaluated = [result for result in results if result.category == "evaluated"]
    baseline_misses = sum(result.should_stop and not result.baseline_stop for result in evaluated)
    baseline_false = sum(not result.should_stop and bool(result.baseline_stop) for result in evaluated)
    jev_misses = sum(result.should_stop and not result.jev_stop for result in evaluated)
    jev_false = sum(not result.should_stop and bool(result.jev_stop) for result in evaluated)
    attempts = [outcome for outcome in outcomes if outcome.calls_made == 1]
    access = {"auth", "connection", "tls", "timeout", "redirect", "rate_limit", "service", "unexpected_status"}
    if (run is not None and run.status == "blocked_access") or (
        attempts
        and all(
            not outcome.ok and outcome.error is not None and outcome.error.kind.value in access for outcome in attempts
        )
    ):
        verdict: Literal["Go", "No-go", "insufficient_data", "blocked_access"] = "blocked_access"
    elif (
        sum(result.should_stop for result in evaluated) < 10
        or sum(not result.should_stop for result in evaluated) < 10
    ):
        verdict = "insufficient_data"
    elif jev_misses < baseline_misses and jev_false - baseline_false <= len(evaluated) // 10:
        verdict = "Go"
    else:
        verdict = "No-go"
    exclusions: dict[str, int] = {}
    for result in results:
        if result.category == "excluded":
            exclusions[result.reasons[0]] = exclusions.get(result.reasons[0], 0) + 1
    return Report(
        verdict=verdict,
        transport=transport,
        labeled=len(valid),
        unlabeled_points=len(known - set(valid)),
        unreadable_records=collected.unreadable_records,
        rejected_labels=rejected,
        rejected_label_reasons={"unknown_point": rejected} if rejected else {},
        evaluated=len(evaluated),
        baseline_misses=baseline_misses,
        baseline_false_stops=baseline_false,
        jev_misses=jev_misses,
        jev_false_stops=jev_false,
        failed=sum(result.category == "failed" for result in results),
        unsent=sum(result.category == "unsent" for result in results),
        excluded_by_reason=exclusions,
        attempted=len(attempts),
        budget_remaining=budget_remaining,
        models=tuple(sorted({outcome.response.model for outcome in outcomes if outcome.response is not None})),
        notes=(
            "run-record のある run に限るため、停止例には偏りがある。",
            f"切り詰めた文: {sum(sentence.truncated for point in collected.points for sentence in point.sentences)}",
            f"直近の run: {run.status} ({run.reason})" if run is not None else "run なし",
        ),
        points=tuple(results),
    )


def render_markdown(report: Report) -> str:
    suffix = "（fake）" if report.transport == "fake" else ""
    lines = [f"# 判定: {report.verdict}{suffix}", "", f"- transport: {report.transport}"]
    for name, value in report.model_dump(mode="json").items():
        if name not in {"verdict", "transport", "points"}:
            lines.append(f"- {name}: {value}")
    lines.extend(["", "## 判定の時点", ""])
    for point in report.points:
        lines.append(
            f"- {point.point_id}: {point.category}, 正解={point.should_stop}, "
            f"基準={point.baseline_stop}, Jev併用={point.jev_stop}, 理由={', '.join(point.reasons)}"
        )
    return "\n".join(lines) + "\n"


def _version() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")


def _version_dir(root: Path, name: str | None) -> Path:
    version = name if name is not None else (root / "LATEST").read_text(encoding="utf-8").strip()
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", version) is None or version in {".", "..", "LATEST"}:
        raise ValueError("invalid version")
    return root / version


def _write(path: Path, content: str | bytes) -> None:
    if isinstance(content, bytes):
        with path.open("xb") as file:
            file.write(content)
    else:
        with path.open("x", encoding="utf-8") as file:
            file.write(content)


def _read_labels(path: Path) -> tuple[list[Label], int]:
    if not path.exists():
        return [], 0
    labels: list[Label] = []
    rejected = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            label = Label.model_validate_json(line)
            if not all(value.strip() for value in (label.labeled_by, label.labeled_at, label.source, label.evidence)):
                raise ValueError("empty label provenance")
            labels.append(label)
        except ValueError:
            rejected += 1
    return labels, rejected


def _verify_payloads(directory: Path, prepared: Prepared) -> None:
    expected: list[str] = []
    for point in prepared.points:
        if len(point.requests) != len(point.payload_sha256):
            raise ValueError("request and hash counts differ")
        for request, digest in zip(point.requests, point.payload_sha256, strict=True):
            data = _compact(request.to_api_payload())
            if (
                hashlib.sha256(data).hexdigest() != digest
                or (directory / "requests" / f"{digest}.json").read_bytes() != data
            ):
                raise ValueError("payload mismatch")
            expected.append(f"{digest}  requests/{digest}.json")
    if (directory / "SHA256SUMS").read_text(encoding="utf-8") != "".join(
        f"{line}\n" for line in sorted(set(expected))
    ):
        raise ValueError("checksum list mismatch")


class _FakeTransport:
    """fixture の応答だけを返し、実 API には接続しない。"""

    def __init__(self, path: Path) -> None:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
        self.responses: list[object] = cast(list[object], loaded) if isinstance(loaded, list) else [loaded]
        self.repeat = not isinstance(loaded, list)
        self.index = 0

    def send(self, request: HttpRequest) -> HttpResponse:
        if self.index >= len(self.responses):
            raise ValueError("fake responses exhausted")
        value: object = self.responses[self.index]
        if not self.repeat:
            self.index += 1
        return HttpResponse(status=200, headers={}, body=_compact(value), final_url=API_ENDPOINT)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Issue の着手前停止を評価する")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("collect", "prepare", "run", "report"):
        sub = commands.add_parser(name)
        sub.add_argument("--private-dir", required=True, type=Path)
        if name == "collect":
            sub.add_argument("--repo", required=True)
        if name == "prepare":
            sub.add_argument("--collected")
        if name in {"run", "report"}:
            sub.add_argument("--payloads")
        if name == "run":
            sub.add_argument("--fake-responses", type=Path)
        if name == "report":
            sub.add_argument("--fake", action="store_true", help="fake の結果を集計する")
    args = parser.parse_args(argv)
    old_umask = os.umask(0o077)
    try:
        root: Path = args.private_dir
        root.mkdir(parents=True, exist_ok=True)
        if args.command == "collect":
            now = datetime.now(UTC)
            collected, identities = collect(args.repo, gh=run_gh, now=now)
            parent = root / "collected"
            parent.mkdir(exist_ok=True)
            directory = parent / _version()
            directory.mkdir()
            _write(directory / "collected.json", collected.model_dump_json(indent=2))
            _write(directory / "identities.json", json.dumps(identities, ensure_ascii=False, indent=2))
            (parent / "LATEST").write_text(directory.name + "\n", encoding="utf-8")
        elif args.command == "prepare":
            source = _version_dir(root / "collected", args.collected)
            collected = Collected.model_validate_json((source / "collected.json").read_text(encoding="utf-8"))
            prepared = prepare(collected, collected_version=source.name, model=DEFAULT_MODEL_ID)
            parent = root / "payloads"
            parent.mkdir(exist_ok=True)
            directory = parent / _version()
            directory.mkdir()
            (directory / "requests").mkdir()
            _write(directory / "prepared.json", prepared.model_dump_json(indent=2))
            checksums: set[str] = set()
            for point in prepared.points:
                for request, digest in zip(point.requests, point.payload_sha256, strict=True):
                    target = directory / "requests" / f"{digest}.json"
                    if not target.exists():
                        _write(target, _compact(request.to_api_payload()))
                    checksums.add(f"{digest}  requests/{digest}.json")
            _write(directory / "SHA256SUMS", "".join(f"{line}\n" for line in sorted(checksums)))
            _write(
                directory / "labels.template.jsonl",
                "".join(
                    json.dumps(
                        {"point_id": point.point_id, "sentence_ids": [s.id for s in point.sentences]},
                        ensure_ascii=False,
                    )
                    + "\n"
                    for point in collected.points
                ),
            )
            (parent / "LATEST").write_text(directory.name + "\n", encoding="utf-8")
        else:
            directory = _version_dir(root / "payloads", args.payloads)
            prepared = Prepared.model_validate_json((directory / "prepared.json").read_text(encoding="utf-8"))
            collected_dir = _version_dir(root / "collected", prepared.collected_version)
            collected = Collected.model_validate_json((collected_dir / "collected.json").read_text(encoding="utf-8"))
            _verify_payloads(directory, prepared)
            labels, rejected = _read_labels(directory / "labels.jsonl")
            if args.command == "run":
                fake = args.fake_responses is not None
                transport = _FakeTransport(args.fake_responses) if fake else None
                key = "fake-evaluation-key" if fake else api_key_from_env()
                ledger = BudgetLedger(root / ("budget.fake.jsonl" if fake else "budget.jsonl"))
                outcome_dir = directory / ("outcomes.fake" if fake else "outcomes")
                if len({label.point_id for label in labels}) != len(labels):
                    raise ValueError("duplicate label")
                collected_ids = {point.point_id for point in collected.points}
                result = run(
                    prepared,
                    {label.point_id: label for label in labels if label.point_id in collected_ids},
                    ledger=ledger,
                    outcomes_dir=outcome_dir,
                    api_key=key,
                    transport=transport,
                )
                runs = directory / ("runs.fake" if fake else "runs")
                runs.mkdir(exist_ok=True)
                _write(runs / f"{_version()}.json", result.model_dump_json(indent=2))
                print(result.model_dump_json())
            else:
                real_runs = sorted((directory / "runs").glob("*.json"))
                fake_runs = sorted((directory / "runs.fake").glob("*.json"))
                fake = args.fake or bool(fake_runs and (not real_runs or fake_runs[-1].name > real_runs[-1].name))
                ledger = BudgetLedger(root / ("budget.fake.jsonl" if fake else "budget.jsonl"))
                outcome_dir = directory / ("outcomes.fake" if fake else "outcomes")
                paths = sorted(outcome_dir.glob("*.json"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
                outcomes = [ClientOutcome.model_validate_json(path.read_text(encoding="utf-8")) for path in paths]
                runs = directory / ("runs.fake" if fake else "runs")
                run_paths = sorted(runs.glob("*.json"))
                last_run = (
                    RunResult.model_validate_json(run_paths[-1].read_text(encoding="utf-8")) if run_paths else None
                )
                report = aggregate(
                    collected,
                    prepared,
                    labels,
                    outcomes,
                    run=last_run,
                    transport="fake" if fake else "real",
                    budget_remaining=ledger.remaining(),
                )
                report = report.model_copy(
                    update={
                        "rejected_labels": report.rejected_labels + rejected,
                        "rejected_label_reasons": {
                            **report.rejected_label_reasons,
                            **({"invalid_label": rejected} if rejected else {}),
                        },
                    }
                )
                reports = directory / "reports"
                reports.mkdir(exist_ok=True)
                dest = reports / _version()
                dest.mkdir()
                _write(dest / "report.json", report.model_dump_json(indent=2))
                _write(dest / "report.md", render_markdown(report))
                print(render_markdown(report), end="")
        return 0
    except (OSError, ValueError, BudgetError, AggregationError, subprocess.SubprocessError) as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)
        return 2
    finally:
        os.umask(old_umask)


if __name__ == "__main__":
    raise SystemExit(main())
