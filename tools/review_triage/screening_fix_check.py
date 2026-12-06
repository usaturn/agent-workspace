"""fix_check の文書の候補と判定を、Jev のふるいのケースと正解に変換する（通信しない）。

公開名とシグネチャの説明は ``screening-fix-check.rst`` にある。
"""

import enum
import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from tools.review_triage.models import Repository
from tools.review_triage.screening import CandidateDefinition, Case, CaseSource, CaseTruth, Truth, definition_ref

DIFF_CHAR_LIMIT = 8000
TRUNCATED_MARK = "\n…（以下省略）"
NO_HUNK_TEXT = "（該当する差分なし）"
FIX_CHECK_SCHEMAS = frozenset({"review-findings/v1", "review-findings/v2"})
CANDIDATES_SCHEMAS = frozenset({"review-findings/v1"})

_CANDIDATES_NAME = re.compile(r"^([0-9a-f]{12})\.statement-candidates\.json$")
_FIX_CHECK_NAME = re.compile(r"^([0-9a-f]{12})\.fix-check\.json$")
_FULL_SHA = r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$"
_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_TRUTHS = {
    "consistent": Truth.NEEDED,
    "inconsistent": Truth.NEEDED,
    "unrelated": Truth.NOT_NEEDED,
    "unchecked": Truth.UNKNOWN,
}


class _Model(BaseModel):
    """未知フィールド・NaN・inf を拒否し、生成後は変更できない（``screening`` の型と同じ設定）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class _Input(BaseModel):
    """保存済みファイルの読むキーだけを検査する。ほかのキーは無視する。"""

    model_config = ConfigDict(extra="ignore", frozen=True)


class UnconvertedKind(enum.StrEnum):
    UNUSABLE = "unusable"
    INSUFFICIENT_INPUT = "insufficient_input"


class Unconverted(_Model):
    kind: UnconvertedKind
    reason: str = Field(min_length=1)
    review_dir: str = Field(min_length=1)
    head12: str = Field(pattern=r"^[0-9a-f]{12}$")
    candidate_count: StrictInt | None = Field(default=None, ge=0)


class Conversion(_Model):
    cases: tuple[Case, ...] = ()
    truths: tuple[CaseTruth, ...] = ()
    unconverted: tuple[Unconverted, ...] = ()


class _Pr(_Input):
    repository: Repository
    number: StrictInt = Field(ge=1)


class _Range(_Input):
    from_: str = Field(alias="from", pattern=_FULL_SHA)
    to: str = Field(pattern=_FULL_SHA)


class _Judgment(_Input):
    ids: tuple[str, ...] = Field(min_length=1)
    result: Literal["consistent", "inconsistent", "unrelated", "unchecked"]


class _Judgments(_Input):
    judgments: tuple[_Judgment, ...]


class _FixCheck(_Input):
    pr: _Pr
    fix_check: _Range
    statement_candidates: _Judgments


class _Term(_Input):
    term: str
    origins: tuple[str, ...]


class _Candidate(_Input):
    id: str = Field(pattern=r"^S-[1-9][0-9]*$")
    path: str
    terms: tuple[str, ...]
    text: str


class _Candidates(_Input):
    from_: str = Field(alias="from", pattern=_FULL_SHA)
    to: str = Field(pattern=_FULL_SHA)
    terms: tuple[_Term, ...]
    candidates: tuple[_Candidate, ...]


@dataclass(frozen=True)
class _Hunk:
    header: str  # diff --git の行から最初の @@ の前まで
    body: str  # @@ の行から次の hunk の前まで
    old_path: str | None
    new_path: str | None
    old_range: range
    new_range: range


class _Unusable(Exception):
    def __init__(self, kind: UnconvertedKind, reason: str) -> None:
        super().__init__(reason)
        self.kind = kind
        self.reason = reason


def _git_env(environ: Mapping[str, str]) -> dict[str, str]:
    """``GIT_`` で始まる変数を除き、通信しない読み取りの設定を足す（``cli._git_env`` と同じ設定）。"""
    env = {name: value for name, value in environ.items() if not name.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    return env


def _git(checkout: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.quotePath=false", "-C", str(checkout), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_git_env(os.environ),
        check=False,
    )


def _load(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_json(path: Path) -> dict[str, object]:
    try:
        data = _load(path)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise _Unusable(UnconvertedKind.UNUSABLE, f"cannot read {path.name}: {type(error).__name__}") from error
    if not isinstance(data, dict):
        raise _Unusable(UnconvertedKind.UNUSABLE, f"{path.name} is not a JSON object")
    return cast(dict[str, object], data)


def _candidate_count(path: Path) -> int | None:
    """候補ファイルの ``candidates`` が配列として読めればその件数。理由によらず数え、読めなければ ``None``。"""
    try:
        data = _load(path)
    except OSError, UnicodeDecodeError, ValueError:
        return None
    if not isinstance(data, dict):
        return None
    candidates = cast(dict[str, object], data).get("candidates")
    return len(cast(list[object], candidates)) if isinstance(candidates, list) else None


def _parse_hunks(diff_text: str) -> list[_Hunk]:
    """``git diff`` の出力を hunk に分ける。パスは見出し、範囲は ``@@`` の行から取る。"""
    hunks: list[_Hunk] = []
    header_lines: list[str] = []
    body_lines: list[str] = []
    in_header = False
    old_path: str | None = None
    new_path: str | None = None
    ranges: tuple[range, range] | None = None

    def flush() -> None:
        if ranges is not None and body_lines:
            hunks.append(_Hunk("".join(header_lines), "".join(body_lines), old_path, new_path, ranges[0], ranges[1]))

    for raw in diff_text.splitlines(keepends=True):
        line = raw.rstrip("\n")
        if line.startswith("diff --git "):
            flush()
            header_lines, body_lines, ranges = [raw], [], None
            in_header, old_path, new_path = True, None, None
            continue
        match = _HUNK_HEADER.match(line)
        if match is not None:
            flush()
            in_header = False
            old_start, old_len, new_start, new_len = match.groups()
            old_count = 1 if old_len is None else int(old_len)
            new_count = 1 if new_len is None else int(new_len)
            ranges = (
                range(int(old_start), int(old_start) + old_count),
                range(int(new_start), int(new_start) + new_count),
            )
            body_lines = [raw]
            continue
        if in_header:
            header_lines.append(raw)
            if line.startswith("--- a/"):
                old_path = line[6:]
            elif line.startswith("+++ b/"):
                new_path = line[6:]
            continue
        if ranges is not None:
            body_lines.append(raw)
    flush()
    return hunks


def _hunks_for(origin: str, hunks: list[_Hunk]) -> list[int]:
    path, _, number = origin.rpartition(":")
    if not path or not number.isdigit():
        return []
    line = int(number)
    return [
        index
        for index, hunk in enumerate(hunks)
        if (hunk.new_path == path and line in hunk.new_range) or (hunk.old_path == path and line in hunk.old_range)
    ]


def _diff_excerpt(candidate: _Candidate, origins: Mapping[str, tuple[str, ...]], hunks: list[_Hunk]) -> str:
    """語の出どころに当たる hunk を、語ごとの最初の hunk を先にして上限まで連結する。"""
    per_term = [
        sorted({index for origin in origins.get(term, ()) for index in _hunks_for(origin, hunks)})
        for term in candidate.terms
    ]
    order: list[int] = []
    for indexes in per_term:
        if indexes and indexes[0] not in order:
            order.append(indexes[0])
    for index in sorted({index for indexes in per_term for index in indexes}):
        if index not in order:
            order.append(index)
    if not order:
        return NO_HUNK_TEXT
    text = ""
    for index in order:
        piece = hunks[index].header + hunks[index].body
        if len(text) + len(piece) > DIFF_CHAR_LIMIT:
            if not text:
                text = piece[:DIFF_CHAR_LIMIT]
            return text + TRUNCATED_MARK
        text += piece
    return text


def _convert(
    definition: CandidateDefinition, candidates_path: Path, fix_check_path: Path, checkout: Path
) -> Conversion:
    cand_name = _CANDIDATES_NAME.match(candidates_path.name)
    fix_name = _FIX_CHECK_NAME.match(fix_check_path.name)
    if (
        cand_name is None
        or fix_name is None
        or cand_name.group(1) != fix_name.group(1)
        or candidates_path.resolve().parent != fix_check_path.resolve().parent
    ):
        raise _Unusable(UnconvertedKind.UNUSABLE, "not a pair in the same verified directory")
    head12 = cand_name.group(1)
    fix_data = _read_json(fix_check_path)
    cand_data = _read_json(candidates_path)
    fix_schema = fix_data.get("schema")
    cand_schema = cand_data.get("schema")
    if (
        not isinstance(fix_schema, str)
        or fix_schema not in FIX_CHECK_SCHEMAS
        or not isinstance(cand_schema, str)
        or cand_schema not in CANDIDATES_SCHEMAS
    ):
        raise _Unusable(
            UnconvertedKind.UNUSABLE,
            f"unsupported schema: fix-check {fix_schema!r}, candidates {cand_schema!r}",
        )
    try:
        fix = _FixCheck.model_validate(fix_data)
        cand = _Candidates.model_validate(cand_data)
    except ValidationError as error:
        raise _Unusable(UnconvertedKind.UNUSABLE, f"invalid shape: {error.error_count()} errors") from error
    if cand.from_ != fix.fix_check.from_ or cand.to != fix.fix_check.to or cand.to[:12] != head12:
        raise _Unusable(UnconvertedKind.UNUSABLE, "sha mismatch")
    candidate_ids = [item.id for item in cand.candidates]
    judged: dict[str, str] = {}
    duplicated = False
    for judgment in fix.statement_candidates.judgments:
        for candidate_id in judgment.ids:
            if candidate_id in judged:
                duplicated = True
            judged[candidate_id] = judgment.result
    if duplicated or len(set(candidate_ids)) != len(candidate_ids) or set(candidate_ids) != set(judged):
        raise _Unusable(UnconvertedKind.UNUSABLE, "id mismatch")
    if not cand.candidates:
        return Conversion()
    for sha in (cand.from_, cand.to):
        if _git(checkout, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            raise _Unusable(UnconvertedKind.INSUFFICIENT_INPUT, f"missing commit: {sha}")
    diff = _git(
        checkout,
        "diff",
        "-U3",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        f"{cand.from_}..{cand.to}",
    )
    if diff.returncode != 0:
        raise _Unusable(UnconvertedKind.INSUFFICIENT_INPUT, "git diff failed")
    hunks = _parse_hunks(diff.stdout)
    origins = {term.term: term.origins for term in cand.terms}
    repository, number = fix.pr.repository, fix.pr.number
    ref = definition_ref(definition)
    cases: list[Case] = []
    truths: list[CaseTruth] = []
    try:
        for item in cand.candidates:
            case_id = f"{repository}#{number}@{cand.to}:{item.id}"
            cases.append(
                Case(
                    case_id=case_id,
                    definition=ref,
                    source=CaseSource(repository=repository, pr=number, sha=cand.to, source_candidate_id=item.id),
                    source_group=f"{repository}#{number}",
                    state={
                        "candidate_path": item.path,
                        "candidate_text": item.text,
                        "terms": "\n".join(item.terms),
                        "diff": _diff_excerpt(item, origins, hunks),
                    },
                    question=definition.question,
                )
            )
            result = judged[item.id]
            truths.append(CaseTruth(case_id=case_id, truth=_TRUTHS[result], reason=f"fix_check judgment: {result}"))
    except ValidationError as error:
        raise _Unusable(UnconvertedKind.UNUSABLE, f"invalid shape: {error.error_count()} errors") from error
    return Conversion(cases=tuple(cases), truths=tuple(truths))


def convert_record(
    definition: CandidateDefinition, candidates_path: Path, fix_check_path: Path, checkout: Path
) -> Conversion:
    """候補ファイルと判定ファイルの組 1 つを変換する。変換できない記録は ``unconverted`` に 1 件入る。"""
    try:
        return _convert(definition, candidates_path, fix_check_path, checkout)
    except _Unusable as error:
        match = re.match(r"^([0-9a-f]{12})\.", candidates_path.name) or re.match(
            r"^([0-9a-f]{12})\.", fix_check_path.name
        )
        return Conversion(
            unconverted=(
                Unconverted(
                    kind=error.kind,
                    reason=error.reason,
                    review_dir=str(candidates_path.resolve().parent.parent),
                    head12=match.group(1) if match else "0" * 12,
                    candidate_count=_candidate_count(candidates_path),
                ),
            )
        )


def convert_review_dir(definition: CandidateDefinition, review_dir: Path, checkout: Path) -> Conversion:
    """``<review_dir>/verified/`` の記録をすべて変換する。``verified/`` が無ければ ``FileNotFoundError``。"""
    verified = review_dir / "verified"
    if not verified.is_dir():
        raise FileNotFoundError(f"verified directory not found: {verified}")
    candidates: dict[str, Path] = {}
    fix_checks: dict[str, Path] = {}
    for path in verified.iterdir():
        if match := _CANDIDATES_NAME.match(path.name):
            candidates[match.group(1)] = path
        elif match := _FIX_CHECK_NAME.match(path.name):
            fix_checks[match.group(1)] = path
    cases: list[Case] = []
    truths: list[CaseTruth] = []
    unconverted: list[Unconverted] = []
    for head12 in sorted(set(candidates) | set(fix_checks)):
        if head12 not in candidates or head12 not in fix_checks:
            missing = "statement-candidates" if head12 not in candidates else "fix-check"
            count = _candidate_count(candidates[head12]) if head12 in candidates else None
            unconverted.append(
                Unconverted(
                    kind=UnconvertedKind.UNUSABLE,
                    reason=f"missing {missing} file",
                    review_dir=str(review_dir.resolve()),
                    head12=head12,
                    candidate_count=count,
                )
            )
            continue
        result = convert_record(definition, candidates[head12], fix_checks[head12], checkout)
        cases.extend(result.cases)
        truths.extend(result.truths)
        unconverted.extend(result.unconverted)
    return Conversion(cases=tuple(cases), truths=tuple(truths), unconverted=tuple(unconverted))
