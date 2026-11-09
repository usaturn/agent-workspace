"""Issue の共有の書式（``.agents/issue-format.md``）のモデルと、機械可読ブロックの読み書き（Issue #870）。

このモジュールは pydantic と標準ライブラリだけを使う。``tools.*`` を import しないので、スキルの helper が
``importlib.util.spec_from_file_location`` で読み込める（読み込む側は ``sys.modules`` に登録してから実行する）。

- モデル: ``IssueMetadata``（本文）・``RunRecord``（実行記録コメント）・``Evaluation``（評価コメント）
- ブロック: HTML コメントに入れた JSON。JSON の中の ``<`` と ``>`` を ``\\u003c``・``\\u003e`` の 6 文字に
  置き換えて書き、値に ``-->`` があってもコメントが途中で閉じないようにする
- 書き込み（``write_metadata``・``compose_comment``）は、組み立てた本文を読み戻して同じ値にならなければ
  ``FormatError`` で止める。投稿は取り消せないので、投稿の前のガードとして働く
- 整形前の本文の保存（``wrap_original``・``unwrap_original``）

行の走査（``scan_lines``）は、コードブロックの囲みの中の行をブロックの候補にも見出しにもしない。
CRLF の本文は、各行の末尾の CR を外して判定する（``unwrap_original`` だけは CR を落とさずに返す）。
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

ROOT = Path(__file__).resolve().parents[2]
BODY_LIMIT = 65536
REQUIRED_FAMILIES = ("type", "area", "priority", "size", "source")
ORIGINAL_INFO = "issue-format-original"

# JSON の文字列の中の < と > を置き換える 6 文字（バックスラッシュ・u・4 桁の 16 進）
_LT_ESCAPE = "\\u003c"
_GT_ESCAPE = "\\u003e"


class FormatError(ValueError):
    """書き込み・入力の拒否。``problems`` に理由をすべて持つ。"""

    def __init__(self, problems: str | Iterable[str]) -> None:
        self.problems: tuple[str, ...] = (problems,) if isinstance(problems, str) else tuple(problems)
        super().__init__("; ".join(self.problems))


# ---------------------------------------------------------------------------
# モデル（Spec 3.5〜3.7 節）
# ---------------------------------------------------------------------------


def _reject_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


# 空にできない文字列。改行・非 ASCII は許し、空白だけは拒否する
Text = Annotated[str, StringConstraints(min_length=1), AfterValidator(_reject_blank)]
Repository = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")]
Sha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Url = Annotated[str, StringConstraints(pattern=r"^https?://\S+$")]
Hours = Annotated[float, Field(ge=0, allow_inf_nan=False)]
PositiveHours = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Minutes = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class BaseRef(_Strict):
    """起票時の base（リポジトリ・branch・commit）。"""

    repository: Repository
    branch: Text
    sha: Sha


class Estimate(_Strict):
    """能動時間の見積もり。"""

    hours_low: Hours
    hours_high: PositiveHours
    confidence: Literal["high", "medium", "low"]
    uncertainties: tuple[Text, ...]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.hours_low > self.hours_high:
            raise ValueError("hours_low must not exceed hours_high")
        if self.confidence != "high" and not self.uncertainties:
            raise ValueError("uncertainties are required unless confidence is high")
        return self


class Baseline(_Strict):
    """改善前の状態（基準値）の 1 指標。"""

    metric: Text
    value: Text
    source: Text
    measured_on: date | None


class Target(_Strict):
    """目標値と評価方法の 1 指標。"""

    metric: Text
    target: Text
    method: Text
    timing: Text
    due: date | None


class Discovery(_Strict):
    """起票の契機（発見経路のリンクとメモ）。"""

    links: tuple[Url, ...]
    note: Text | None


class Undetermined(_Strict):
    """起票の時点で決められない項目。"""

    item: Literal["type", "area", "priority", "size", "source", "estimate"]
    reason: Text
    how_to_decide: Text


class IssueRef(_Strict):
    """記録の対象の Issue。"""

    repository: Repository
    number: Annotated[int, Field(ge=1)]


class TaskTime(_Strict):
    """主要 Task 別の所要時間（分）。"""

    name: Text
    minutes: Minutes


class Stop(_Strict):
    """run の停止。``expected`` は想定された停止、``unexpected`` は予期しない障害。"""

    reason: Text
    kind: Literal["expected", "unexpected"]


class EvaluationResult(_Strict):
    """評価の 1 指標。``achieved`` は判定できないとき ``None``。"""

    metric: Text
    target: Text
    actual: Text
    achieved: bool | None
    gap: Text


class IssueMetadata(_Strict):
    """Issue の本文に置く機械可読ブロック（``issue-format:metadata:v1``）。"""

    filed_on: date
    bases: Annotated[tuple[BaseRef, ...], Field(min_length=1)]
    estimate: Estimate | None
    baselines: tuple[Baseline, ...]
    targets: tuple[Target, ...]
    discovery: Discovery
    title_language: Literal["ja", "en"] = "ja"
    undetermined: tuple[Undetermined, ...] = ()

    @model_validator(mode="after")
    def _check(self) -> Self:
        items = [entry.item for entry in self.undetermined]
        if len(set(items)) != len(items):
            raise ValueError("undetermined items must be unique")
        if (self.estimate is None) != ("estimate" in items):
            raise ValueError("estimate must be null exactly when it is listed in undetermined")
        return self


class RunRecord(_Strict):
    """実行記録コメントのブロック（``issue-format:run-record:v1``）。"""

    issue: IssueRef
    skill: Text
    session: Text | None
    runtime: Text
    model: Text
    started_at: AwareDatetime
    ended_at: AwareDatetime
    outcome: Literal["pr_created", "merged", "stopped"]
    active_minutes: Minutes
    user_wait_minutes: Minutes
    tasks: tuple[TaskTime, ...]
    actual_size: Literal["XS", "S", "M", "L", "XL"]
    stops: tuple[Stop, ...]
    resumes: Annotated[int, Field(ge=0)]
    review_cycles: Annotated[int, Field(ge=0)] | None
    pr: Url | None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.ended_at < self.started_at:
            raise ValueError("ended_at must not be earlier than started_at")
        if self.outcome == "stopped" and not self.stops:
            raise ValueError("stops are required when outcome is stopped")
        if self.outcome in ("pr_created", "merged") and self.pr is None:
            raise ValueError("pr is required when outcome is pr_created or merged")
        return self


class Evaluation(_Strict):
    """評価コメントのブロック（``issue-format:evaluation:v1``）。"""

    issue: IssueRef
    evaluated_at: AwareDatetime
    runtime: Text
    model: Text
    scope: Text
    results: Annotated[tuple[EvaluationResult, ...], Field(min_length=1)]
    notes: Text | None


BlockValue = IssueMetadata | RunRecord | Evaluation

# 種類と版に対応するモデル。古い版のモデルは残し、古い版のブロックも読めるようにする
KINDS: dict[str, dict[int, type[BaseModel]]] = {
    "metadata": {1: IssueMetadata},
    "run-record": {1: RunRecord},
    "evaluation": {1: Evaluation},
}

# モデルから、書き込む種類と版を引く
_KEY_OF: dict[type[BaseModel], tuple[str, int]] = {
    model: (kind, version) for kind, versions in KINDS.items() for version, model in versions.items()
}


# ---------------------------------------------------------------------------
# 行の走査（Spec 4.2 節）
# ---------------------------------------------------------------------------

_FENCE_OPEN = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})(?P<rest>.*)$")
_FENCE_CLOSE = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})[ \t]*$")
_CANDIDATE = re.compile(r"^ {0,3}<!-- issue-format:")
_HEADER = re.compile(r"<!-- issue-format:(?P<kind>[a-z][a-z-]*):v(?P<version>[1-9][0-9]*)")
# HTML がコメントの終わりと扱う並び
_COMMENT_END = re.compile(r"-->|--!>")


@dataclass(frozen=True)
class ScannedLine:
    """本文の 1 行。``text`` は末尾の CR を外したもの、``raw`` は元の行、``number`` は 1 から数える。"""

    text: str
    raw: str
    number: int
    start: int  # 本文の中の開始位置
    in_fence: bool  # コードブロックの囲みの行と、その中の行


@dataclass(frozen=True)
class _Fence:
    """コードブロック 1 つ。添字は ``scan_lines`` の返した一覧の位置（0 から数える）。"""

    open_index: int
    close_index: int | None  # 閉じが無い囲みは本文の終わりまで
    info: str


def _scan(text: str) -> tuple[list[ScannedLine], list[_Fence]]:
    lines: list[ScannedLine] = []
    fences: list[_Fence] = []
    marker: str | None = None  # 開いている囲みの文字列
    open_index = 0
    info = ""
    start = 0
    for index, raw in enumerate(text.split("\n")):
        line_text = raw.removesuffix("\r")
        in_fence = marker is not None
        if marker is None:
            opened = _FENCE_OPEN.match(line_text)
            # backtick の囲みの開始の行は、残りに backtick を含まない
            if opened is not None and not (opened["fence"][0] == "`" and "`" in opened["rest"]):
                marker, open_index, info = opened["fence"], index, opened["rest"].strip()
                in_fence = True
        else:
            closed = _FENCE_CLOSE.match(line_text)
            if closed is not None and closed["fence"][0] == marker[0] and len(closed["fence"]) >= len(marker):
                fences.append(_Fence(open_index, index, info))
                marker = None
        lines.append(ScannedLine(line_text, raw, index + 1, start, in_fence))
        start += len(raw) + 1
    if marker is not None:
        fences.append(_Fence(open_index, None, info))
    return lines, fences


def scan_lines(text: str) -> list[ScannedLine]:
    """本文を LF で分け、各行にコードブロックの内外と位置を付けて返す。"""
    return _scan(text)[0]


def _candidates(lines: list[ScannedLine]) -> list[ScannedLine]:
    return [line for line in lines if not line.in_fence and _CANDIDATE.match(line.text)]


def block_candidates(text: str) -> list[ScannedLine]:
    """コードブロックの外で、行頭の空白 0〜3 個の後に ``<!-- issue-format:`` が来る行。"""
    return _candidates(scan_lines(text))


# ---------------------------------------------------------------------------
# 描画・取り出し（Spec 4.2 節）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Extracted:
    """``extract_block`` の結果。``line`` はブロックの 1 行目、``end_line`` は ``-->`` の行（1 から数える）。"""

    status: Literal["ok", "missing", "broken", "unknown_version"]
    kind: str
    version: int | None
    value: BaseModel | None  # status が ok のときだけ
    reason: str | None  # status が broken・unknown_version のとき
    line: int | None
    end_line: int | None


def _failed(
    status: Literal["broken", "unknown_version"],
    kind: str,
    reason: str,
    *,
    version: int | None = None,
    line: int | None = None,
    end_line: int | None = None,
) -> Extracted:
    return Extracted(status, kind, version, None, reason, line, end_line)


def _describe(error: ValidationError) -> str:
    """pydantic の誤りの場所（loc）と要旨を ``; `` でつなぐ。"""
    parts: list[str] = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False):
        place = ".".join(str(item) for item in detail["loc"])
        parts.append(f"{place}: {detail['msg']}" if place else detail["msg"])
    return "; ".join(parts)


def extract_block(text: str, kind: str) -> Extracted:
    """本文かコメントから、指定した種類のブロックを取り出す。"""
    if kind not in KINDS:
        raise FormatError("The block kind is not defined.")
    lines = scan_lines(text)

    headers: list[tuple[ScannedLine, str, int]] = []
    for candidate in _candidates(lines):
        header = _HEADER.fullmatch(candidate.text)
        if header is None:
            # 種類が分からないので、指定した種類を問わず壊れたものとして返す
            return _failed(
                "broken", kind, "The first line of a block does not match the expected form.", line=candidate.number
            )
        headers.append((candidate, header["kind"], int(header["version"])))
    matching = [entry for entry in headers if entry[1] == kind]
    if not matching:
        return Extracted("missing", kind, None, None, None, None, None)
    if len(matching) > 1:
        return _failed(
            "broken", kind, "The text contains more than one block of the same kind.", line=matching[1][0].number
        )
    first, _, version = matching[0]

    # 1 行目の次の文字から、最初に出る --> か --!> を探す。それがブロックの最後の行（--> だけの行）でなければ、
    # HTML のコメントが途中で閉じる
    closing = _COMMENT_END.search(text, first.start + len(first.raw) + 1)
    if closing is None:
        return _failed("broken", kind, "The block is not closed by a --> line.", version=version, line=first.number)
    last = next((line for line in lines if line.start == closing.start()), None)
    if last is None or last.text != "-->":
        return _failed(
            "broken", kind, "The comment would close before the final --> line.", version=version, line=first.number
        )

    model = KINDS[kind].get(version)
    if model is None:
        return _failed(
            "unknown_version",
            kind,
            f"Version {version} is not supported.",
            version=version,
            line=first.number,
            end_line=last.number,
        )
    content = "\n".join(line.text for line in lines[first.number : last.number - 1])
    try:
        value = model.model_validate_json(content)
    except ValidationError as error:
        return _failed("broken", kind, _describe(error), version=version, line=first.number, end_line=last.number)
    except UnicodeError:
        return _failed(
            "broken",
            kind,
            "The block contains text that cannot be encoded as UTF-8.",
            version=version,
            line=first.number,
            end_line=last.number,
        )
    return Extracted("ok", kind, version, value, None, first.number, last.number)


def render_block(value: BlockValue) -> str:
    """ブロックを描画する。描画した文字列を読み戻し、同じ値にならなければ ``FormatError``。"""
    kind, version = _KEY_OF[type(value)]
    payload = json.dumps(value.model_dump(mode="json"), ensure_ascii=False, indent=2)
    # JSON の構文の文字に < と > は無いので、置き換えるのは文字列の中だけ。読み戻すと元の文字に戻る
    payload = payload.replace("<", _LT_ESCAPE).replace(">", _GT_ESCAPE)
    block = "\n".join([f"<!-- issue-format:{kind}:v{version}", payload, "-->"])
    try:
        block.encode("utf-8")
    except UnicodeEncodeError:
        raise FormatError("The block contains text that cannot be encoded as UTF-8.") from None
    extracted = extract_block(block, kind)
    if extracted.status != "ok" or extracted.value != value:
        detail = extracted.reason or "the value changed"
        raise FormatError(f"The rendered {kind} block does not read back as the same value: {detail}.")
    return block


# ---------------------------------------------------------------------------
# 書き込み（Spec 4.2 節。取り消せない投稿の前のガード）
# ---------------------------------------------------------------------------


def _check_posted(text: str, kind: str, value: BlockValue) -> None:
    """投稿する文字列が、UTF-8 にでき、上限に収まり、読み戻して同じ値になることを確かめる。"""
    problems: list[str] = []
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        problems.append("The text contains characters that cannot be encoded as UTF-8.")
    if len(text) > BODY_LIMIT:
        problems.append(f"The text exceeds the {BODY_LIMIT} character limit.")
    extracted = extract_block(text, kind)
    if extracted.status != "ok" or extracted.value != value:
        detail = extracted.reason or "the value changed or the block is not visible"
        problems.append(f"The {kind} block does not read back as the same value: {detail}.")
    if problems:
        raise FormatError(problems)


def write_metadata(body: str, metadata: IssueMetadata) -> str:
    """本文の ``metadata`` ブロックを書き込む。既存のブロックはその位置で置き換え、無ければ末尾に足す。"""
    existing = extract_block(body, "metadata")
    if existing.status in ("broken", "unknown_version"):
        raise FormatError(f"Refusing to overwrite an unreadable metadata block: {existing.reason}")
    for candidate in block_candidates(body):
        header = _HEADER.fullmatch(candidate.text)
        if header is not None and header["kind"] in ("run-record", "evaluation"):
            raise FormatError("The issue body must not contain a run-record or evaluation block.")

    block = render_block(metadata)
    if existing.status == "ok":
        if existing.line is None or existing.end_line is None:
            raise FormatError("The existing metadata block has no position.")
        lines = scan_lines(body)
        first = lines[existing.line - 1]
        last = lines[existing.end_line - 1]
        # 最後の行の CR は残す（本文の改行の形を変えない）
        written = body[: first.start] + block + body[last.start + len(last.text) :]
    else:
        stripped = body.rstrip()
        written = f"{stripped}\n\n{block}" if stripped else block
    _check_posted(written, "metadata", metadata)
    return written


def compose_comment(text: str, record: RunRecord | Evaluation) -> str:
    """コメントの本文（人が読む文）の後に、空行を挟んで ``run-record``・``evaluation`` のブロックを足す。"""
    if block_candidates(text):
        raise FormatError("The comment text must not contain a line that starts an issue-format block.")
    kind, _ = _KEY_OF[type(record)]
    block = render_block(record)
    stripped = text.rstrip()
    composed = f"{stripped}\n\n{block}" if stripped else block
    _check_posted(composed, kind, record)
    return composed


# ---------------------------------------------------------------------------
# 整形前の本文の保存（Spec 3.3 節・4.2 節）
# ---------------------------------------------------------------------------


def wrap_original(original: str, *, summary: str) -> str:
    """元の本文を、info string が ``issue-format-original`` の backtick の囲みに入れ、``<details>`` に置く。"""
    if any(char in summary for char in "\n\r<>"):
        raise FormatError("The summary must not contain line breaks, '<' or '>'.")
    # 元の本文の中の囲みで閉じないように、元の本文の最長の backtick の並びより長くする
    longest = max((len(run.group()) for run in re.finditer(r"`+", original)), default=0)
    fence = "`" * max(3, longest + 1)
    wrapped = "\n".join(
        [f"<details><summary>{summary}</summary>", "", f"{fence}{ORIGINAL_INFO}", original, fence, "", "</details>"]
    )
    if unwrap_original(wrapped) != original:
        raise FormatError("The wrapped original body does not read back unchanged.")
    return wrapped


def unwrap_original(body: str) -> str | None:
    """``wrap_original`` の囲みから元の本文を返す（CR を落とさない）。囲みが無ければ ``None``。"""
    lines, fences = _scan(body)
    found = [fence for fence in fences if fence.info == ORIGINAL_INFO]
    if not found:
        return None
    if len(found) > 1:
        raise FormatError("The body contains more than one original-body fence.")
    fence = found[0]
    if fence.close_index is None:
        raise FormatError("The original-body fence is not closed.")
    # 開きの行の次の行の先頭から、閉じの行の直前の LF の手前まで。内容の無い囲みは空文字になる
    start = lines[fence.open_index + 1].start
    end = lines[fence.close_index].start - 1
    return body[start:end]
