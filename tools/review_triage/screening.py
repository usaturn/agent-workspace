"""Jev のふるいの候補定義・適格性の判定・共通の記録形式（通信しない）。

公開名とシグネチャの説明は ``screening.rst`` にある。
"""

import enum
import hashlib
import json
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from tools.review_triage.models import NoulQuestion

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
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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
