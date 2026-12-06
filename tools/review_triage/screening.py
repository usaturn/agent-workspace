"""Jev のふるいの候補定義・適格性の判定・共通の記録形式（通信しない）。

公開名とシグネチャの説明は ``screening.rst`` にある。
"""

import enum
import hashlib
import json
import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from tools.review_triage.models import SECTION_KEY_PATTERN, NoulQuestion, Repository

DEFINITION_FORMAT_VERSION = 1
RECORD_VERSION = 1

_ID = r"^[a-z][a-z0-9_]{0,63}$"
_SHA256 = r"^[0-9a-f]{64}$"
_GIT_SHA = r"^[0-9a-f]{7,64}$"


class _Model(BaseModel):
    """未知フィールド・NaN・inf を拒否し、生成後は変更できない（``models._Strict`` と同じ設定）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class TruthSource(enum.StrEnum):
    EXISTING_RECORDS = "existing_records"
    MANUAL = "manual"
    UNDECIDED = "undecided"


class Split(enum.StrEnum):
    CALIBRATION = "calibration"
    HELD_OUT = "held_out"


class Polarity(enum.StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"


class Verdict(enum.StrEnum):
    SENDABLE = "sendable"
    AWAITING_DATA = "awaiting_data"
    NOT_SENDABLE = "not_sendable"


class NotSendableReason(enum.StrEnum):
    TRUTH_NOT_MECHANICAL = "truth_not_mechanical"


class Truth(enum.StrEnum):
    NEEDED = "needed"
    NOT_NEEDED = "not_needed"
    UNKNOWN = "unknown"


class Prediction(enum.StrEnum):
    SKIP = "skip"
    READ = "read"


class ProcessState(enum.StrEnum):
    SENT = "sent"
    NOT_SENT = "not_sent"
    FAILED = "failed"
    RESPONSE_UNKNOWN = "response_unknown"


def _canonical_sha256(data: object) -> str:
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


# ---- 候補定義 ----


class CaseCounts(_Model):
    positive: StrictInt = Field(ge=0)
    negative: StrictInt = Field(ge=0)


class CandidateDefinition(_Model):
    format_version: StrictInt = Field(ge=DEFINITION_FORMAT_VERSION, le=DEFINITION_FORMAT_VERSION)
    candidate_id: str = Field(pattern=_ID)
    candidate_version: StrictInt = Field(ge=1)
    question: NoulQuestion
    skipped_work: str = Field(min_length=1)
    truth_source: TruthSource
    required: dict[Split, CaseCounts]
    threshold: float = Field(strict=True, ge=0.0, le=1.0)
    evaluation: str = Field(min_length=1)
    acceptance: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check_splits(self) -> Self:
        if set(self.required) != set(Split):
            raise ValueError("required must have both calibration and held_out")
        return self


def load_definition(path: Path) -> CandidateDefinition:
    """TOML の候補定義を読む。形の誤りは ``ValidationError``、構文の誤りは ``tomllib.TOMLDecodeError``。"""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return CandidateDefinition.model_validate(data)


def definition_sha256(definition: CandidateDefinition) -> str:
    """検証を通った定義の全項目から SHA-256 を返す。キーの順序・コメント・空白には依存しない。"""
    return _canonical_sha256(definition.model_dump(mode="json"))


class DefinitionRef(_Model):
    candidate_id: str = Field(pattern=_ID)
    candidate_version: StrictInt = Field(ge=1)
    definition_sha256: str = Field(pattern=_SHA256)


def definition_ref(definition: CandidateDefinition) -> DefinitionRef:
    return DefinitionRef(
        candidate_id=definition.candidate_id,
        candidate_version=definition.candidate_version,
        definition_sha256=definition_sha256(definition),
    )


# ---- 適格性の判定 ----


class Shortfall(_Model):
    split: Split
    polarity: Polarity
    required: StrictInt = Field(ge=0)
    given: StrictInt = Field(ge=0)


class Eligibility(_Model):
    version: StrictInt = Field(default=1, ge=1, le=1)
    definition: DefinitionRef
    verdict: Verdict
    counts_checked: bool
    shortfalls: tuple[Shortfall, ...] = ()
    reasons: tuple[NotSendableReason, ...] = ()

    @model_validator(mode="after")
    def _check_combination(self) -> Self:
        if self.verdict is Verdict.SENDABLE:
            ok = not self.shortfalls and not self.reasons
        elif self.verdict is Verdict.AWAITING_DATA:
            ok = bool(self.shortfalls) and not self.reasons and self.counts_checked
        else:
            ok = bool(self.reasons) and not self.shortfalls and not self.counts_checked
        if not ok:
            raise ValueError(f"inconsistent eligibility for verdict {self.verdict}")
        return self


def judge_eligibility(definition: CandidateDefinition, counts: Mapping[Split, CaseCounts] | None) -> Eligibility:
    """候補全体に 1 つの判定を返す。``counts=None`` は件数の条件だけを除く（件数を確かめない）。"""
    ref = definition_ref(definition)
    if definition.truth_source is not TruthSource.EXISTING_RECORDS:
        return Eligibility(
            definition=ref,
            verdict=Verdict.NOT_SENDABLE,
            counts_checked=False,
            reasons=(NotSendableReason.TRUTH_NOT_MECHANICAL,),
        )
    if counts is None:
        return Eligibility(definition=ref, verdict=Verdict.SENDABLE, counts_checked=False)
    shortfalls: list[Shortfall] = []
    for split in Split:
        need = definition.required[split]
        have = counts.get(split, CaseCounts(positive=0, negative=0))
        for polarity, required, given in (
            (Polarity.POSITIVE, need.positive, have.positive),
            (Polarity.NEGATIVE, need.negative, have.negative),
        ):
            if given < required:
                shortfalls.append(Shortfall(split=split, polarity=polarity, required=required, given=given))
    verdict = Verdict.AWAITING_DATA if shortfalls else Verdict.SENDABLE
    return Eligibility(definition=ref, verdict=verdict, counts_checked=True, shortfalls=tuple(shortfalls))


# ---- 省略の予測 ----


def predict_skip(threshold: float, noul: float | None) -> Prediction | None:
    """noul の値が閾値より小さければ「省く」、それ以外は「読む」。答えが無ければ ``None``。"""
    if noul is None:
        return None
    return Prediction.SKIP if noul < threshold else Prediction.READ


# ---- ケースと正解 ----


class CaseSource(_Model):
    repository: Repository
    pr: StrictInt = Field(ge=1)
    sha: str = Field(pattern=_GIT_SHA)
    source_candidate_id: str = Field(min_length=1)


class Case(_Model):
    """送信用の入力。正解を持たない。state と question は ``SystemOneRequest`` にそのまま渡せる。"""

    case_id: str = Field(min_length=1)
    definition: DefinitionRef
    source: CaseSource
    source_group: str = Field(min_length=1)
    state: dict[str, str]
    question: NoulQuestion

    @model_validator(mode="after")
    def _check_state(self) -> Self:
        if not self.state:
            raise ValueError("state must not be empty")
        for key in self.state:
            if not SECTION_KEY_PATTERN.fullmatch(key):
                raise ValueError(f"invalid state section key: {key!r}")
        return self


class CaseTruth(_Model):
    """評価用の正解。送信内容に混ざらないよう ``Case`` と分ける。"""

    case_id: str = Field(min_length=1)
    truth: Truth
    reason: str = Field(min_length=1)


def case_sha256(case: Case) -> str:
    """ケースの state と質問から決まる SHA-256。送る前・送れなかったケースでも計算できる。

    state の節の順と質問の criteria の順も値に含める（送信本文と同じく並べ替えない）。
    孤立サロゲートを含む値も、送信側（client の request_sha256）と同じ surrogatepass でバイト列にする。
    """
    data = {"state": case.state, "question": case.question.model_dump(mode="json")}
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


# ---- 結果レコード ----


class Reason(_Model):
    code: str = Field(pattern=_ID)
    detail: str = Field(min_length=1)


class TokenUsage(_Model):
    input_tokens: StrictInt = Field(ge=0)
    output_tokens: StrictInt = Field(ge=0)


class JevAnswer(_Model):
    noul: float = Field(strict=True, ge=0.0, le=1.0)
    model: str | None = None
    usage: TokenUsage | None = None


class PhaseTime(_Model):
    ms: StrictInt | None = Field(default=None, ge=0)
    missing_reason: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _check_one(self) -> Self:
        if (self.ms is None) == (self.missing_reason is None):
            raise ValueError("exactly one of ms and missing_reason is required")
        return self


class Timings(_Model):
    prepare: PhaseTime
    check: PhaseTime
    transport: PhaseTime


class ResultRecord(_Model):
    record_version: StrictInt = Field(default=RECORD_VERSION, ge=RECORD_VERSION, le=RECORD_VERSION)
    definition: DefinitionRef
    run_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    source: CaseSource
    source_group: str = Field(min_length=1)
    case_sha256: str = Field(pattern=_SHA256)
    request_sha256: str | None = Field(pattern=_SHA256)
    state: ProcessState
    reason: Reason | None = None
    answer: JevAnswer | None = None
    timings: Timings

    @model_validator(mode="after")
    def _check_state(self) -> Self:
        if self.state is ProcessState.SENT:
            if self.answer is None:
                raise ValueError("a sent record needs an answer")
        elif self.answer is not None or self.reason is None:
            raise ValueError(f"a {self.state} record needs a reason and no answer")
        return self


def append_record(path: Path, record: ResultRecord) -> None:
    """レコードを JSON Lines（UTF-8、1 行 1 レコード）として追記する。ファイルが無ければ作る。

    既存ファイルの最後に改行が無ければ、先に改行を補ってから追記する（既存の行と連結しない）。
    """
    line = record.model_dump_json() + "\n"
    if path.exists() and path.stat().st_size > 0:
        with path.open("rb") as handle:
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                line = "\n" + line
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)


def read_records(path: Path) -> list[ResultRecord]:
    """JSON Lines のレコードを読む。区切りは ``\\n`` だけにする（``splitlines`` は U+2028 などでも分ける）。"""
    text = path.read_text(encoding="utf-8")
    records: list[ResultRecord] = []
    for line in text.split("\n"):
        line = line.removesuffix("\r")
        if not line.strip():
            continue
        records.append(ResultRecord.model_validate_json(line))
    return records
