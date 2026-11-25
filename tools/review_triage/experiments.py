"""評価（#391）の純粋な処理: corpus 2.1 の束の型・hash・state 変換・質問と payload。

CLI と入出力・送信は ``evaluate.py`` が持つ。ここはネットワーク・Git・私有データに触れない。
hash の定義（Hjson / Hfile）と payload の符号化は ``interfaces.rst`` と ``client.py`` に合わせる。
``client._encode_body`` と同じ結果にするため、符号化はここで公開関数として持つ（private 関数は import しない）。
"""

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, NoReturn, Self, TypeGuard, TypeVar, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from tools.review_triage.models import (
    ChoiceAnswer,
    ChoiceQuestion,
    ClientOutcome,
    SystemOneRequest,
    Usage,
    state_digest,
)

# ラベルはこの順で使う（Spec 5.3）。
LABELS: tuple[str, ...] = ("supports", "contradicts", "not_addressed", "insufficient_context")
Label = Literal["supports", "contradicts", "not_addressed", "insufficient_context"]

TASK_REQUEST_CAP: int = 1000  # タスク全体の request 上限。引き上げ不可
MAX_BATCH: int = 5
STATE_BYTE_LIMIT = 16_384
QUESTION_BYTE_LIMIT = 2_048
PAYLOAD_BYTE_LIMIT = 65_536

QUESTION_ID = "semantic_relation"  # Jev へ送る Choice 1 問の id
_SHA256 = r"^[0-9a-f]{64}$"
_HEAD = r"^[0-9a-f]{7,40}$"
Sha256 = Annotated[str, StringConstraints(pattern=_SHA256)]


class _Base(BaseModel):
    """評価の束の型。未知キー・NaN・inf を拒否し、生成後は変更できない。"""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, populate_by_name=True)


class DatasetError(ValueError):
    """評価の入力の束を読み込めないときに送出する。"""


class SourceError(ValueError):
    """#832 の出典（manifest と states）を照合できないときに送出する。"""


class EvidenceItem(_Base):
    """#832 の根拠の要素。第 2 段階は ``at``（対象 SHA）を持ち、pilot の要素は持たない。"""

    path: str = Field(min_length=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    text: str
    at: str | None = None


class DiffSection(_Base):
    """pilot（v2）の diff の要素。第 2 段階の diff は文字列で、この形は使わない。"""

    path: str = Field(min_length=1)
    text: str


class CorpusState(_Base):
    """diff は第 2 段階では文字列、pilot（v2）では ``{path, text}`` の配列（Spec 5.2）。"""

    claim: str
    diff: str | list[DiffSection]
    evidence: list[EvidenceItem]


class DatasetMeta(_Base):
    schema_: Literal["review-triage-eval-dataset/v1"] = Field(alias="schema")
    corpus_version: Literal["2.1"]
    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    request_ledger_id: str = Field(min_length=1)
    use: Literal["semantic_consistency"]
    inventory_denominator: int = Field(gt=0)
    denominator_basis: str = Field(min_length=1)
    source_hashes: dict[str, Sha256]


class QuestionConfig(_Base):
    id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    instructions: str = Field(min_length=1)
    criteria: dict[str, str]

    @model_validator(mode="after")
    def _check_criteria(self) -> Self:
        if set(self.criteria) != set(LABELS):
            raise ValueError("criteria must cover exactly the four labels")
        if any(not text for text in self.criteria.values()):
            raise ValueError("criteria descriptions must not be empty")
        return self


class ThresholdModel(_Base):
    requested_selector: Literal["jev-latest"]
    actual_model: str | None


class ThresholdConfig(_Base):
    value: float | None = Field(ge=0.0, le=1.0)
    status: Literal["calibrated", "not_calibrated", "no_valid_threshold"]
    reason: str | None
    model: ThresholdModel

    @model_validator(mode="after")
    def _check_value(self) -> Self:
        if (self.status == "calibrated") != (self.value is not None):
            raise ValueError("threshold value must be present exactly when status is calibrated")
        return self


class Limits(_Base):
    timeout_s: float = Field(default=60.0, gt=0.0, le=300.0)
    max_state_bytes: int = Field(default=STATE_BYTE_LIMIT, gt=0, le=STATE_BYTE_LIMIT)
    max_question_bytes: int = Field(default=QUESTION_BYTE_LIMIT, gt=0, le=QUESTION_BYTE_LIMIT)
    max_payload_bytes: int = Field(default=PAYLOAD_BYTE_LIMIT, gt=0, le=PAYLOAD_BYTE_LIMIT)


class EvalConfig(_Base):
    schema_: Literal["review-triage-eval-config/v1"] = Field(alias="schema")
    requested_model: Literal["jev-latest"]
    question: QuestionConfig
    threshold: ThresholdConfig
    limits: Limits


class StateRow(_Base):
    """state は読み込んだ JSON の生の値で持つ（``at`` の有無を保つため model で作り直さない）。"""

    case_id: str = Field(min_length=1)
    split: Literal["calibration", "held_out"]
    eligible: bool
    family_id: str = Field(min_length=1)
    repository: str = Field(min_length=1)
    target_sha: str = Field(pattern=_HEAD)
    state: dict[str, object]
    state_sha256: Sha256

    @model_validator(mode="after")
    def _check_state(self) -> Self:
        CorpusState.model_validate(self.state, strict=True)
        if hjson_sha256(self.state) != self.state_sha256:
            raise ValueError(f"state_sha256 does not match the state for case {self.case_id}")
        return self


class GoldRow(_Base):
    case_id: str = Field(min_length=1)
    label: Label
    major_counterexample: bool


class ArmRow(_Base):
    case_id: str = Field(min_length=1)
    arm: Literal[
        "current_judgment", "current_judgment_sealed", "jev_assisted", "jev_assisted_fallback", "deterministic"
    ]
    label: Label | None
    status: Literal["completed", "abstained", "failed", "not_run", "fallback"]
    record_sha256: Sha256 | None
    advice_sha256: Sha256 | None
    advice_exposed: bool | None
    fallback_source_sha256: Sha256 | None


class TimingRow(_Base):
    """工程の実測。``start`` / ``end`` は ISO 8601 の文字列（区間の和集合は evaluate 側で解釈する）。"""

    event_id: str = Field(min_length=1)
    case_id: str | None
    arm: Literal["B", "J", "shared"]
    stage: Literal["shared_prepare", "jev", "judge", "fallback", "recheck_retry", "store"]
    start: str = Field(min_length=1)
    end: str = Field(min_length=1)
    active_seconds: float = Field(ge=0.0)
    concurrency_group: str | None
    allocation: str | None
    missing_reason: str | None


@dataclass(frozen=True)
class Dataset:
    root: Path
    meta: DatasetMeta
    config: EvalConfig
    states: list[StateRow]
    gold: list[GoldRow]
    arms: list[ArmRow]
    timing: list[TimingRow]


class ApprovedEntry(_Base):
    """承認の一覧の 1 項目。最終 payload の bytes の確認だけに使う（Spec 5.4）。"""

    case_id: str = Field(min_length=1)
    split: Literal["calibration", "held_out"]
    corpus_state_sha256: Sha256
    payload_sha256: Sha256


class ApprovedList(_Base):
    schema_: Literal["review-triage-eval-approved/v1"] = Field(alias="schema")
    scanner: str = Field(min_length=1)
    entries: list[ApprovedEntry]


class FreezeRecord(_Base):
    """凍結の記録（Spec 5.1 の 6）。held-out の送信前に DATASET と照合する。"""

    schema_: Literal["review-triage-eval-freeze/v1"] = Field(alias="schema")
    task_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    config_sha256: Sha256
    dataset_sha256: Sha256
    states_collection_sha256: Sha256
    eligible_case_ids: list[str]
    split_assignments: dict[str, Literal["calibration", "held_out"]]
    inventory_denominator: int = Field(gt=0)
    question_sha256: Sha256
    label_rubric_sha256: Sha256
    baseline_procedure_sha256: Sha256
    threshold: ThresholdConfig
    calibration_summary_sha256: Sha256
    created_at: str = Field(min_length=1)


class ResponseRecord(_Base):
    """RESPONSES の 1 行（1 回の試行ごと）。``sent`` は outcome を持ち、``not_sent`` は理由を持つ。"""

    schema_: Literal["review-triage-eval-response/v1"] = Field(alias="schema")
    run_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    split: Literal["calibration", "held_out"]
    request_key: str = Field(pattern=r"^[0-9a-f]{32}$")
    attempt: Literal[1, 2]
    payload_sha256: Sha256
    question_sha256: Sha256
    corpus_state_sha256: Sha256
    requested_model: str = Field(min_length=1)
    sent_at: str = Field(min_length=1)
    status: Literal["sent", "not_sent"]
    not_sent_reason: str | None
    outcome: ClientOutcome | None

    @model_validator(mode="after")
    def _check_status(self) -> Self:
        if self.status == "sent":
            if self.outcome is None or self.not_sent_reason is not None:
                raise ValueError("a sent record must carry an outcome and no not_sent_reason")
        elif self.outcome is not None or not self.not_sent_reason:
            raise ValueError("a not_sent record must give a reason and no outcome")
        return self


class LedgerHeader(_Base):
    """タスク全体の request 台帳の先頭行。``cap`` はコードの定数より大きくできない。"""

    kind: Literal["ledger"]
    task_id: str = Field(min_length=1)
    ledger_id: str = Field(min_length=1)
    cap: int = Field(gt=0)
    created_at: str = Field(min_length=1)


class LedgerReserve(_Base):
    """送る直前の予約。settle の有無によらず上限に数える。"""

    kind: Literal["reserve"]
    request_key: str = Field(min_length=1)
    attempt: Literal[1, 2]
    payload_sha256: Sha256
    reserved_at: str = Field(min_length=1)


class LedgerSettle(_Base):
    kind: Literal["settle"]
    request_key: str = Field(min_length=1)
    attempt: Literal[1, 2]
    settled_at: str = Field(min_length=1)


class LedgerRelease(_Base):
    """通信せずに client が拒否した試行の予約の取り消し。送っていないので上限に数えない。"""

    kind: Literal["release"]
    request_key: str = Field(min_length=1)
    attempt: Literal[1, 2]
    released_at: str = Field(min_length=1)


def hjson_sha256(value: object) -> str:
    """Hjson: compact・キー順・UTF-8 の JSON の SHA-256（末尾改行なし）。"""
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def hfile_sha256(path: Path) -> str:
    """Hfile: ファイルの bytes の SHA-256。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def to_jev_state(state: Mapping[str, object]) -> dict[str, str]:
    """Jev に渡す 3 節の state（Spec 5.3）。根拠は見出しと本文を連結し、``at`` は使わない。

    ``diff`` が配列（pilot）のときは、各要素を ``### <path>`` の見出しと本文にして
    ``\n\n`` で連結した文字列にする。文字列（第 2 段階）のときはそのまま使う。
    """
    parsed = CorpusState.model_validate(dict(state), strict=True)
    diff = (
        parsed.diff
        if isinstance(parsed.diff, str)
        else "\n\n".join(f"### {section.path}\n{section.text}" for section in parsed.diff)
    )
    blocks = [f"### {item.path}:{item.start_line}-{item.end_line}\n{item.text}" for item in parsed.evidence]
    return {"claim": parsed.claim, "diff": diff, "evidence": "\n\n".join(blocks)}


def question_sha256(config: EvalConfig) -> str:
    """Jev へ送る質問の hash。freeze・collect・RESPONSES・既定の評価のどこでもこの値を使う。"""
    return hjson_sha256(config.question.model_dump(mode="json"))


def build_question(config: EvalConfig) -> ChoiceQuestion:
    """Choice 1 問（id ``semantic_relation``）。criteria は 4 ラベルの順に並べる。"""
    return ChoiceQuestion(
        instructions=config.question.instructions,
        criteria={label: config.question.criteria[label] for label in LABELS},
    )


def request_key(case_id: str, corpus_state_sha256: str, question_sha256: str, requested_model: str) -> str:
    """再開の重複排除などに使う不透明なキー（Hjson の先頭 32 文字）。正解・arm・run_id に依存しない。"""
    return hjson_sha256(
        {
            "case_id": case_id,
            "corpus_state_sha256": corpus_state_sha256,
            "question_sha256": question_sha256,
            "requested_model": requested_model,
        }
    )[:32]


def build_request(row: StateRow, config: EvalConfig) -> SystemOneRequest:
    state = to_jev_state(row.state)
    key = request_key(row.case_id, row.state_sha256, question_sha256(config), config.requested_model)
    return SystemOneRequest(
        model=config.requested_model,
        state=state,
        questions={QUESTION_ID: build_question(config)},
        state_sha256=state_digest(state)[0],
        question_set_version=f"{config.question.id}@{config.question.version}",
        purpose="finding",
        finding_ids=(key,),
    )


def payload_bytes(request: SystemOneRequest) -> bytes:
    """送る最終 payload の bytes。``client._encode_body`` と同じ符号化（その SHA-256 が request_sha256）。"""
    return json.dumps(request.to_api_payload(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@dataclass(frozen=True)
class PayloadCheck:
    """payload の照合の結果。``problems`` が空でなければ安全違反（以降の送信をすべて止める）。

    ``id_in_payload`` はそのケースだけ送らない（``not_sent``・``id_in_payload``）条件で、構造の不一致とは区別する。
    """

    problems: list[str]
    id_in_payload: bool


def check_payload(payload: bytes, row: StateRow, config: EvalConfig) -> PayloadCheck:
    """送る前の payload の構造の照合（Spec 5.4）。

    ID の部分文字列の検査は ``case_id`` だけにする。``family_id``・``repository``・``target_sha`` や
    ラベル名は、レビューの対象の本文（差分・根拠）や質問の criteria に正当に現れうるので対象にしない。
    """
    try:
        body: object = json.loads(payload)
    except ValueError:
        return PayloadCheck(problems=["payload is not valid JSON"], id_in_payload=False)
    if not _is_object(body):
        return PayloadCheck(problems=["payload is not a JSON object"], id_in_payload=False)
    problems: list[str] = []
    if set(body) != {"state", "model", "questions"}:
        problems.append("top-level keys must be exactly state/model/questions")
    if body.get("state") != to_jev_state(row.state):
        problems.append("state does not match the state conversion")
    expected_question = build_question(config).model_dump(mode="json", exclude_none=True)
    if body.get("questions") != {QUESTION_ID: expected_question}:
        problems.append("questions do not match config.question")
    if body.get("model") != config.requested_model:
        problems.append("model does not match requested_model")
    return PayloadCheck(problems=problems, id_in_payload=row.case_id.encode("utf-8") in payload)


def size_problem(row: StateRow, config: EvalConfig) -> str | None:
    """上限の超過を ``too_large`` の理由で返す（切り詰めない）。超過が無ければ ``None``。"""
    state = to_jev_state(row.state)
    if state_digest(state)[2] > config.limits.max_state_bytes:
        return "too_large"
    question = build_question(config).model_dump(mode="json", exclude_none=True)
    question_bytes = len(json.dumps(question, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if question_bytes > config.limits.max_question_bytes:
        return "too_large"
    if len(payload_bytes(build_request(row, config))) > config.limits.max_payload_bytes:
        return "too_large"
    return None


@dataclass(frozen=True)
class MatchResult:
    """応答の照合の結果。

    ``by_case`` はケースごとに sent があれば最も新しい sent（無ければ最も新しい not_sent）、
    ``unmatched`` は使えなかった記録の数。
    """

    by_case: dict[str, ResponseRecord]
    unmatched: int


def is_newer_record(record: ResponseRecord, current: ResponseRecord) -> bool:
    """``record`` が ``current`` より新しい（後に送った）記録なら真。照合と collect の再開が同じ基準で使う。

    送った時刻（``sent_at``）で比べ、同じ時刻か、どちらかを ISO 8601 として読めなければ後に読んだ
    ``record`` を新しいとする（ファイルの順）。再開の送り直しは attempt 1 から始まるので、attempt の
    大小では新しさを決めない。
    """
    try:
        new_at = datetime.fromisoformat(record.sent_at)
        cur_at = datetime.fromisoformat(current.sent_at)
        return new_at >= cur_at
    except ValueError, TypeError:
        return True


def match_responses(dataset: Dataset, records: Sequence[ResponseRecord]) -> MatchResult:
    """束から計算し直した期待値と応答を照合する（Spec 5.5）。

    ``run_id``・``case_id``・``payload_sha256``・``question_sha256``・``requested_model`` がすべて
    適格ケースの期待値と一致する記録だけを使う。一致しない記録（別の run・payload・model など）は
    ``unmatched`` に数え、ケースの結果に使わない。同じケースに sent が 1 件でもあれば最も
    新しい sent を使い（送信前の拒否の not_sent が後の sent を覆い隠さない）、sent が無ければ最も新しい
    not_sent を使う。新しさは ``is_newer_record``（送った時刻、同時刻・読めない時刻はファイルの順）で決める。
    """
    question_sha = question_sha256(dataset.config)
    expected_payload: dict[str, str] = {}
    for row in dataset.states:
        if row.eligible:
            expected_payload[row.case_id] = hashlib.sha256(
                payload_bytes(build_request(row, dataset.config))
            ).hexdigest()
    by_case: dict[str, ResponseRecord] = {}
    unmatched = 0
    for record in records:
        expected = expected_payload.get(record.case_id)
        if (
            expected is None
            or record.run_id != dataset.meta.run_id
            or record.payload_sha256 != expected
            or record.question_sha256 != question_sha
            or record.requested_model != dataset.config.requested_model
        ):
            unmatched += 1
            continue
        current = by_case.get(record.case_id)
        if current is None:
            by_case[record.case_id] = record
            continue
        # sent は not_sent より優先。同じ status なら新しい記録（is_newer_record: 送った時刻、同時刻はファイルの順）
        if (record.status == "sent") != (current.status == "sent"):
            if record.status == "sent":
                by_case[record.case_id] = record
        elif is_newer_record(record, current):
            by_case[record.case_id] = record
    return MatchResult(by_case=by_case, unmatched=unmatched)


class AdviceQuestion(_Base):
    """助言 artifact の質問の識別（質問の本文は入れない）。"""

    id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    sha256: Sha256


AdviceStatus = Literal["advice", "abstained", "uncalibrated", "failed", "missing"]


class AdviceArtifact(_Base):
    """ケースごとの助言 artifact（Spec 5.5）。正解・arm・family は入れず、昇格を表す項目も持たない。

    ``label``・``confidence``・``advice_sha256`` は状態が ``advice`` のときだけ持つ。
    ``evaluated_at`` は応答の記録の ``sent_at``（記録が無ければ ``None``）で、同じ入力から同じ bytes になる。
    """

    schema_: Literal["review-triage-advice/v1"] = Field(alias="schema")
    case_id: str = Field(min_length=1)
    repository: str = Field(min_length=1)
    target_sha: str = Field(pattern=_HEAD)
    corpus_state_sha256: Sha256
    jev_state_sha256: Sha256
    payload_sha256: Sha256
    question: AdviceQuestion
    requested_model: str = Field(min_length=1)
    actual_model: str | None
    threshold: ThresholdConfig
    status: AdviceStatus
    label: Label | None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    advice_sha256: Sha256 | None
    error_kind: str | None
    evaluated_at: str | None
    latency_ms: int | None = Field(default=None, ge=0)
    usage: Usage | None

    @model_validator(mode="after")
    def _check_advice(self) -> Self:
        if self.status == "advice":
            if self.label is None or self.confidence is None or self.advice_sha256 is None:
                raise ValueError("advice status requires label, confidence and advice_sha256")
            if self.advice_sha256 != advice_digest(self.payload_sha256, self.label, self.confidence):
                raise ValueError("advice_sha256 does not match the advice content")
        elif self.label is not None or self.confidence is not None or self.advice_sha256 is not None:
            raise ValueError("only advice status may carry label, confidence or advice_sha256")
        return self


def advice_digest(payload_sha256: str, label: str, confidence: float) -> str:
    """J に渡す助言の提示記録の Hjson。照合は artifact の bytes でなくこの値で行う。"""
    return hjson_sha256({"payload_sha256": payload_sha256, "label": label, "confidence": confidence})


def build_advice(row: StateRow, record: ResponseRecord | None, config: EvalConfig) -> AdviceArtifact:
    """照合済みの応答の記録から助言の状態を決める（Spec 5.5）。

    状態の判定の順: 閾値が null なら ``abstained``、校正済み（閾値が null でない）で実 model が
    閾値の実 model と違えば ``uncalibrated``（混合値で校正しない）、confidence が閾値未満なら
    ``abstained``、条件をすべて満たすと ``advice``。
    ``too_large`` の未送信は ``failed``、それ以外の未送信と記録の欠けは ``missing``。
    """
    question_sha = question_sha256(config)
    payload_sha = hashlib.sha256(payload_bytes(build_request(row, config))).hexdigest()
    actual_model: str | None = None
    status: AdviceStatus = "missing"
    label: Label | None = None
    confidence: float | None = None
    advice_sha: str | None = None
    error_kind: str | None = None
    evaluated_at: str | None = None
    latency_ms: int | None = None
    usage: Usage | None = None
    if record is not None:
        evaluated_at = record.sent_at
        if record.status == "not_sent":
            if record.not_sent_reason == "too_large":
                status = "failed"
                error_kind = "too_large"
            else:
                error_kind = record.not_sent_reason
        elif record.outcome is not None:
            outcome = record.outcome
            latency_ms = outcome.elapsed_ms
            if not outcome.ok:
                status = "failed"
                error_kind = outcome.error.kind.value if outcome.error is not None else "unknown"
            elif outcome.response is not None:
                response = outcome.response
                actual_model = response.model
                usage = response.usage
                answer = response.answers.get(QUESTION_ID)
                if isinstance(answer, ChoiceAnswer) and answer.choice in LABELS:
                    threshold = config.threshold
                    if threshold.value is None:
                        status = "abstained"
                    elif threshold.model.actual_model != actual_model:
                        status = "uncalibrated"
                    elif answer.confidence < threshold.value:
                        status = "abstained"
                    else:
                        status = "advice"
                        label = cast("Label", answer.choice)
                        confidence = answer.confidence
                        advice_sha = advice_digest(payload_sha, answer.choice, answer.confidence)
                else:
                    # ok でも 4 ラベルの Choice でなければ助言にしない
                    status = "failed"
                    error_kind = "malformed_response"
    return AdviceArtifact(
        schema="review-triage-advice/v1",
        case_id=row.case_id,
        repository=row.repository,
        target_sha=row.target_sha,
        corpus_state_sha256=row.state_sha256,
        jev_state_sha256=state_digest(to_jev_state(row.state))[0],
        payload_sha256=payload_sha,
        question=AdviceQuestion(id=config.question.id, version=config.question.version, sha256=question_sha),
        requested_model=config.requested_model,
        actual_model=actual_model,
        threshold=config.threshold,
        status=status,
        label=label,
        confidence=confidence,
        advice_sha256=advice_sha,
        error_kind=error_kind,
        evaluated_at=evaluated_at,
        latency_ms=latency_ms,
        usage=usage,
    )


def write_artifact(path: Path, artifact: AdviceArtifact) -> str:
    """同じ入力から同じ bytes になるように artifact を書き（キー順・indent=2・末尾改行）、Hfile を返す。"""
    text = json.dumps(
        artifact.model_dump(mode="json", by_alias=True),
        ensure_ascii=False,
        sort_keys=True,
        indent=2,
        allow_nan=False,
    )
    path.write_text(text + "\n", encoding="utf-8")
    return hfile_sha256(path)


def states_collection_sha256(dataset: Dataset, split: str) -> str:
    """送る split の適格ケースの ``[{case_id, state}]`` を case_id 順にした Hjson（凍結の照合に使う）。"""
    eligible = sorted(
        (row for row in dataset.states if row.split == split and row.eligible), key=lambda row: row.case_id
    )
    return hjson_sha256([{"case_id": row.case_id, "state": row.state} for row in eligible])


def freeze_problems(
    freeze: FreezeRecord, dataset: Dataset, split: str, *, protocol_hashes: Mapping[str, str]
) -> list[str]:
    """Spec 5.4 の 3 の項目の照合。問題を列挙し、空なら一致（不一致ならその split の送信を 1 件も始めない）。

    公開した Hfile に加え、記録の項目も照合する: ``question_sha256`` は ``Hjson(config.question)``、
    ``threshold`` は ``config.json`` の threshold、``label_rubric_sha256``・``baseline_procedure_sha256`` は
    commit 済み protocol の射影（``protocol_setting_hashes``）。``calibration_summary_sha256`` は照合に使う
    閾値のファイルを collect・既定の評価が受け取らないので対象にしない（閾値の値は ``threshold`` で照合する）。
    """
    problems: list[str] = []
    if freeze.config_sha256 != hfile_sha256(dataset.root / "config.json"):
        problems.append("config_sha256 does not match config.json")
    if freeze.dataset_sha256 != hfile_sha256(dataset.root / "dataset.json"):
        problems.append("dataset_sha256 does not match dataset.json")
    if freeze.states_collection_sha256 != states_collection_sha256(dataset, split):
        problems.append("states_collection_sha256 does not match the eligible states of the split")
    eligible_ids = sorted(row.case_id for row in dataset.states if row.split == split and row.eligible)
    if sorted(freeze.eligible_case_ids) != eligible_ids:
        problems.append("eligible_case_ids do not match the eligible cases of the split")
    if freeze.split_assignments != {row.case_id: row.split for row in dataset.states}:
        problems.append("split_assignments do not match states.jsonl")
    if freeze.inventory_denominator != dataset.meta.inventory_denominator:
        problems.append("inventory_denominator does not match dataset.json")
    if freeze.question_sha256 != question_sha256(dataset.config):
        problems.append("question_sha256 does not match config.question")
    if freeze.threshold != dataset.config.threshold:
        problems.append("threshold does not match config.json")
    if freeze.label_rubric_sha256 != protocol_hashes["label_rubric"]:
        problems.append("label_rubric_sha256 does not match the corpus protocol")
    if freeze.baseline_procedure_sha256 != protocol_hashes["baseline_procedure"]:
        problems.append("baseline_procedure_sha256 does not match the corpus protocol")
    return problems


_MANIFEST_LINE = re.compile(r"^([0-9a-f]{64}) [ *](.+)$")


def load_source_manifests(specs: list[tuple[Path, str]], *, source_files: list[str]) -> dict[str, dict[str, str]]:
    """#832 の出典を照合し、``{case_id: {"state_sha256": <Hjson>}}`` を返す。

    各 manifest の Hfile を期待値と照合し、manifest の行のうち ``states.jsonl`` で終わるパスでも
    ``source_files`` で指定した行だけを、照合する出典のファイルとして Hfile を確かめる。
    行のパスは manifest のあるディレクトリからの相対。指定しない行（旧版を含む）は出典に使わない。
    指定したパスがどの manifest の states の行にも無いときは ``SourceError``（送らない）。
    不一致は ``SourceError``。state の hash は読み込んだ JSON の値そのものから計算する。
    """
    selected = set(source_files)
    found: set[str] = set()
    sources: dict[str, dict[str, str]] = {}
    for manifest_path, expected in specs:
        try:
            actual = hfile_sha256(manifest_path)
        except OSError as exc:
            raise SourceError(f"cannot read source manifest {manifest_path.name}") from exc
        if actual != expected:
            raise SourceError(f"source manifest {manifest_path.name} does not match the expected sha256")
        try:
            text = manifest_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SourceError(f"cannot read source manifest {manifest_path.name}") from exc
        for number, line in enumerate(text.split("\n"), start=1):
            if not line.strip():
                continue
            match = _MANIFEST_LINE.fullmatch(line)
            if match is None:
                raise SourceError(f"{manifest_path.name} line {number} is not in sha256sum format")
            digest, relative = match.groups()
            if not relative.endswith("states.jsonl") or relative not in selected:
                continue
            found.add(relative)
            states_path = manifest_path.parent / relative
            try:
                states_actual = hfile_sha256(states_path)
            except OSError as exc:
                raise SourceError(f"cannot read source states {states_path.name}") from exc
            if states_actual != digest:
                raise SourceError(f"source states {states_path.name} does not match the manifest")
            try:
                rows = _read_jsonl(states_path)
            except DatasetError as exc:
                raise SourceError(str(exc)) from exc
            for row_number, data in enumerate(rows, start=1):
                if not _is_object(data):
                    raise SourceError(f"{states_path.name} row {row_number} is not a JSON object")
                case_id = data.get("case_id")
                state = data.get("state")
                if not isinstance(case_id, str) or not case_id or not _is_object(state):
                    raise SourceError(f"{states_path.name} row {row_number} needs case_id and state")
                try:
                    state_sha = hjson_sha256(state)
                except ValueError as exc:
                    raise SourceError(f"{states_path.name} row {row_number} state cannot be hashed") from exc
                previous = sources.get(case_id)
                if previous is not None and previous["state_sha256"] != state_sha:
                    raise SourceError(f"case {case_id} has different states across sources")
                sources[case_id] = {"state_sha256": state_sha}
    missing = selected - found
    if missing:
        raise SourceError(f"selected source files are not states rows of the manifests: {', '.join(sorted(missing))}")
    return sources


def _reject_constant(token: str) -> NoReturn:
    raise DatasetError(f"JSON must not contain NaN or Infinity: {token}")


def _is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def _read_json(path: Path) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DatasetError(f"cannot read {path.name}: {exc}") from exc
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except DatasetError:
        raise
    except ValueError as exc:
        raise DatasetError(f"{path.name} is not valid JSON") from exc


def _read_jsonl(path: Path) -> list[object]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DatasetError(f"cannot read {path.name}: {exc}") from exc
    rows: list[object] = []
    # splitlines() は U+2028・U+2029・\x85 でも分けるため、本文にこれらを含む正当な行が
    # 途中で切れる。JSONL の区切りは \n だけにする
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line, parse_constant=_reject_constant))
        except DatasetError:
            raise
        except ValueError as exc:
            raise DatasetError(f"{path.name} line {number} is not valid JSON") from exc
    return rows


_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _validate(model: type[_ModelT], data: object, where: str) -> _ModelT:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors(include_url=False, include_input=False)
        )
        raise DatasetError(f"{where} has an invalid shape: {details}") from exc


def _load_rows(
    path: Path,
    model: type[_ModelT],
    *,
    required: bool,
    key: Callable[[_ModelT], tuple[str, ...]],
) -> list[_ModelT]:
    if not path.exists():
        if required:
            raise DatasetError(f"required file is missing: {path.name}")
        return []
    rows: list[_ModelT] = []
    seen: set[tuple[str, ...]] = set()
    for number, data in enumerate(_read_jsonl(path), start=1):
        row = _validate(model, data, f"{path.name} row {number}")
        identity = key(row)
        if identity in seen:
            raise DatasetError(f"{path.name} has a duplicate key: {identity}")
        seen.add(identity)
        rows.append(row)
    return rows


def load_dataset(root: Path) -> Dataset:
    """評価の入力の束を読む。必須は ``dataset.json``・``config.json``・``states.jsonl``。

    state の hash の不一致・重複 ID・NaN は ``DatasetError`` を送出する。
    """
    meta = _validate(DatasetMeta, _read_json(root / "dataset.json"), "dataset.json")
    config = _validate(EvalConfig, _read_json(root / "config.json"), "config.json")
    states = _load_rows(root / "states.jsonl", StateRow, required=True, key=lambda row: (row.case_id,))
    gold = _load_rows(root / "gold.jsonl", GoldRow, required=False, key=lambda row: (row.case_id,))
    arms = _load_rows(root / "arms.jsonl", ArmRow, required=False, key=lambda row: (row.case_id, row.arm))
    timing = _load_rows(root / "timing.jsonl", TimingRow, required=False, key=lambda row: (row.event_id,))
    return Dataset(root=root, meta=meta, config=config, states=states, gold=gold, arms=arms, timing=timing)


# --- 指標・判定・時間・復帰（Spec 5.7・5.8） -----------------------------------

# 暫定 Go の閾値（experiment-corpus.rst の「暫定 Go の全条件」）。緩めない。
PRECISION_MIN = 0.95
PRECISION_N_MIN = 10
COVERAGE_MIN = 0.20
TIME_REDUCTION_MIN = 0.20
MIN_ELIGIBLE = 30
_ACCESS_KINDS = frozenset({"no_key", "auth", "not_allowed"})
_PROMOTION_KEYS = frozenset({"verified", "reproduced", "final_decision", "promotion", "auto_promotion", "adopted"})


class Condition(_Base):
    """1 つの条件の結果。``value`` は条件ごとの数値・内訳（判定には ``status`` だけを使う）。"""

    name: str = Field(min_length=1)
    status: Literal["pass", "fail", "unmeasured"]
    value: object
    required: str = Field(min_length=1)
    reason: str | None = None


class FinalJudgment(_Base):
    """ケースごとの J の最終判断（Spec 5.7）。評価は B の値で J を補わない。"""

    exposed: bool
    label: Label | None
    source: Literal["assisted", "fallback", "failed"]
    fallback_target: bool


class DecisionContext(_Base):
    """判定の順序（Spec 5.8）に要る、条件以外の文脈。

    ``gaps`` はケースごとの測定状態（``case_states``）が集計した測定未完了の内訳
    （種類 -> case_id の昇順一覧）。``response_pending`` ・ ``b_unmeasured`` ・ ``j_unmeasured`` ・
    ``gold_missing`` のいずれかが 1 件でもあれば比較未成立とする。
    """

    held_out_ok: int = Field(ge=0)
    held_out_sent: int = Field(ge=0)
    held_out_recorded: int = Field(ge=0)
    failure_kinds: tuple[str, ...]
    threshold_status: Literal["calibrated", "not_calibrated", "no_valid_threshold"]
    threshold_reason: str | None
    missing_gold_classes: tuple[str, ...]
    eligible_count: int = Field(ge=0)
    gaps: dict[str, tuple[str, ...]] = Field(default_factory=dict)


def _arms_by_case(dataset: Dataset) -> dict[str, dict[str, ArmRow]]:
    result: dict[str, dict[str, ArmRow]] = {}
    for row in dataset.arms:
        result.setdefault(row.case_id, {})[row.arm] = row
    return result


def _arm_label(arms: Mapping[str, Mapping[str, ArmRow]], case_id: str, arm: str) -> str | None:
    row = arms.get(case_id, {}).get(arm)
    if row is None or row.status != "completed":
        return None
    return row.label


def final_judgment(case_arms: Mapping[str, ArmRow], artifact: AdviceArtifact | None) -> FinalJudgment:
    """1 ケースの J の判定（Spec 5.7）。提示・助言の不一致・復帰の成功をこの順で確かめる。

    提示: artifact が ``advice`` で ``jev_assisted`` の ``advice_exposed`` が真、かつ ``advice_sha256`` が
    artifact と一致。提示されて ``completed`` ならその label。それ以外は ``jev_assisted_fallback`` が
    ``status: fallback`` で ``fallback_source_sha256`` が B の ``record_sha256`` と一致し label が B の
    label と一致するときだけ復帰の成功。どれにも当たらなければ J の失敗（label ``None``）。
    """
    j_row = case_arms.get("jev_assisted")
    b_row = case_arms.get("current_judgment")
    f_row = case_arms.get("jev_assisted_fallback")
    exposed = (
        artifact is not None
        and artifact.status == "advice"
        and artifact.advice_sha256 is not None
        and j_row is not None
        and j_row.advice_exposed is True
        and j_row.advice_sha256 == artifact.advice_sha256
    )
    if exposed and j_row is not None and j_row.status == "completed" and j_row.label is not None:
        return FinalJudgment(exposed=True, label=j_row.label, source="assisted", fallback_target=False)
    if (
        b_row is not None
        and b_row.status == "completed"
        and b_row.label is not None
        and b_row.record_sha256 is not None
        and f_row is not None
        and f_row.status == "fallback"
        and f_row.label == b_row.label
        and f_row.fallback_source_sha256 == b_row.record_sha256
    ):
        return FinalJudgment(exposed=exposed, label=f_row.label, source="fallback", fallback_target=True)
    return FinalJudgment(exposed=exposed, label=None, source="failed", fallback_target=True)


# R-R: collect の再開で別の記録にならない観測だけを確定とする。sent（ok・失敗）と、再開しても
# 同じ理由で拒否される not_sent（too_large・id_in_payload）。送信後のアクセスの失敗（auth・no_key・
# not_allowed）は protocol の「missing source/permission/access is a separate blocker」に従い確定にしない。
_FINAL_NOT_SENT_REASONS: frozenset[str] = frozenset({"too_large", "id_in_payload"})


def response_final(record: ResponseRecord | None) -> bool:
    """応答の代表の記録が確定か（R-R）。記録なし・送信前の拒否・送信後のアクセスの失敗は未確定。"""
    if record is None:
        return False
    if record.status == "not_sent":
        return record.not_sent_reason in _FINAL_NOT_SENT_REASONS
    outcome = record.outcome
    if outcome is not None and not outcome.ok and outcome.error is not None:
        if outcome.error.kind.value in _ACCESS_KINDS:
            return False
    return True


@dataclass(frozen=True)
class CaseState:
    """ケースごとの測定状態。1 回だけ計算し、U・最終判断・復帰・macro-F1・時間・判定・閾値選択が読む。

    ``judgment`` は J の最終判断、``b_label`` は測定済みの B の label（completed 以外は ``None``）、
    ``target`` は J の提示対象（held-out は助言が advice、calibration の選択は j-targets）、
    ``gaps`` はこのケースの測定未完了の種類（``response_pending`` ・ ``b_unmeasured`` ・
    ``j_unmeasured`` ・ ``gold_missing``）。
    """

    judgment: FinalJudgment
    b_label: Label | None
    target: bool
    gaps: tuple[str, ...]


def case_states(
    dataset: Dataset,
    split: Literal["calibration", "held_out"],
    matched: Mapping[str, ResponseRecord],
    artifacts: Mapping[str, AdviceArtifact],
    *,
    j_targets: frozenset[str] | None = None,
) -> dict[str, CaseState]:
    """適格ケースごとの測定状態を 1 回だけ計算する（R-J・R-R・B・正解）。

    R-J: 必要な J の行は J を実行する前に決まる入力で決める。held-out は助言が ``advice`` のケース、
    calibration の選択の段は ``j_targets`` のケースが対象。対象は ``jev_assisted`` が無い・ ``not_run``
    なら復帰の行があっても ``j_unmeasured`` 。対象で J が assisted の判断を出さなかったときと対象外は
    ``jev_assisted_fallback`` を求め、無い・ ``not_run`` なら ``j_unmeasured`` 。
    R-R: 応答の代表の記録が確定（``response_final``）でなければ ``response_pending`` 。
    B: ``current_judgment`` が無い・ ``not_run`` なら ``b_unmeasured`` （failed・abstained は測定済みの FN）。
    正解（held-out）: 無ければ ``gold_missing`` 。
    """
    ids = sorted(row.case_id for row in dataset.states if row.split == split and row.eligible)
    arms = _arms_by_case(dataset)
    gold_ids = {row.case_id for row in dataset.gold}
    states: dict[str, CaseState] = {}
    for cid in ids:
        case_arms = arms.get(cid, {})
        artifact = artifacts.get(cid)
        gaps: list[str] = []
        if not response_final(matched.get(cid)):
            gaps.append("response_pending")
        b_row = case_arms.get("current_judgment")
        if b_row is None or b_row.status == "not_run":
            gaps.append("b_unmeasured")
        b_label = b_row.label if b_row is not None and b_row.status == "completed" else None
        if split == "held_out":
            target = artifact is not None and artifact.status == "advice"
        else:
            target = j_targets is not None and cid in j_targets
        judgment = final_judgment(case_arms, artifact)
        j_row = case_arms.get("jev_assisted")
        f_row = case_arms.get("jev_assisted_fallback")
        if target:
            if j_row is None or j_row.status == "not_run":
                gaps.append("j_unmeasured")
            elif judgment.source != "assisted" and (f_row is None or f_row.status == "not_run"):
                gaps.append("j_unmeasured")
        elif f_row is None or f_row.status == "not_run":
            gaps.append("j_unmeasured")
        if split == "held_out" and cid not in gold_ids:
            gaps.append("gold_missing")
        states[cid] = CaseState(judgment=judgment, b_label=b_label, target=target, gaps=tuple(gaps))
    return states


def aggregate_gaps(states: Mapping[str, CaseState]) -> dict[str, tuple[str, ...]]:
    """ケースごとの測定未完了を種類別（case_id 昇順）に集計する。空の種類は含めない。"""
    by_kind: dict[str, list[str]] = {}
    for cid, state in states.items():
        for kind in state.gaps:
            by_kind.setdefault(kind, []).append(cid)
    return {kind: tuple(sorted(cids)) for kind, cids in by_kind.items()}


def macro_f1(gold: Mapping[str, str], predicted: Mapping[str, str | None], classes: Sequence[str]) -> float | None:
    """4 クラスの F1 の単純平均。``classes`` のどれかが gold に無ければ ``None``（未測定）。

    予測が ``None``（棄権・失敗・復帰の行が無い）のケースはその gold クラスの FN にする。
    """
    if not classes:
        return None
    gold_labels = set(gold.values())
    if any(cls not in gold_labels for cls in classes):
        return None
    f1s: list[float] = []
    for cls in classes:
        tp = fp = fn = 0
        for case_id, gold_label in gold.items():
            pred = predicted.get(case_id)
            if gold_label == cls:
                if pred == cls:
                    tp += 1
                else:
                    fn += 1
            elif pred == cls:
                fp += 1
        denom = 2 * tp + fp + fn
        f1s.append(2 * tp / denom if denom else 0.0)
    return sum(f1s) / len(f1s)


def _covered_cases(row: TimingRow) -> set[str]:
    covered: set[str] = set()
    if row.case_id is not None:
        covered.add(row.case_id)
    if row.allocation is not None:
        for prefix in ("cases:", "b_cost:"):
            if row.allocation.startswith(prefix):
                covered.update(case for case in row.allocation[len(prefix) :].split(",") if case)
    return covered


def _b_cost_cases(row: TimingRow) -> set[str]:
    """``b_cost:`` 配賦の行が計上するケース。J の fallback の覆いはこの配賦だけで数える（Spec 5.7）。"""
    if row.allocation is not None and row.allocation.startswith("b_cost:"):
        return {case for case in row.allocation[len("b_cost:") :].split(",") if case}
    return set()


def _union_length(intervals: list[tuple[float, float]]) -> float:
    total = 0.0
    cur_start: float | None = None
    cur_end = 0.0
    for start, end in sorted(intervals):
        if cur_start is None or start > cur_end:
            if cur_start is not None:
                total += cur_end - cur_start
            cur_start, cur_end = start, end
        else:
            cur_end = max(cur_end, end)
    if cur_start is not None:
        total += cur_end - cur_start
    return total


def _arm_seconds(rows: Sequence[TimingRow], arm: str) -> float | None:
    # shared の行は B と J の両方に同じ値で足す。concurrency_group の区間は和集合で数える。
    scope = [row for row in rows if row.arm in (arm, "shared")]
    total = sum(row.active_seconds for row in scope if row.concurrency_group is None)
    groups: dict[str, list[tuple[float, float]]] = {}
    for row in scope:
        if row.concurrency_group is None:
            continue
        try:
            start = datetime.fromisoformat(row.start).timestamp()
            end = datetime.fromisoformat(row.end).timestamp()
        except ValueError:
            return None
        if end < start:
            return None
        groups.setdefault(row.concurrency_group, []).append((start, end))
    for intervals in groups.values():
        total += _union_length(intervals)
    return total


def timing_result(
    rows: Sequence[TimingRow], coverage: Mapping[tuple[str, str], set[str]]
) -> tuple[float | None, float | None, str | None]:
    """``(B, J, 未測定の理由)`` を返す。計上の照合に通らなければ ``(None, None, 理由)``。

    ``coverage`` は ``(arm, stage)`` ごとの必須ケース集合。行の無い必須工程・覆わないケース・
    ``missing_reason`` の行・``b_cost`` 配賦に対応する B の judge 行の欠けがあれば未測定。
    J の fallback の覆いは ``b_cost:`` 配賦の行だけで数え、case_id だけの行は計上にしない。
    """
    for row in rows:
        if row.missing_reason is not None:
            return (None, None, f"missing_reason の行がある: {row.event_id}")
    for (arm, stage), required in sorted(coverage.items(), key=lambda item: item[0]):
        matching = [row for row in rows if row.stage == stage and row.arm in (arm, "shared")]
        if not matching:
            return (None, None, f"必須工程 {arm}/{stage} の行が無い")
        covered: set[str] = set()
        for row in matching:
            if (arm, stage) == ("J", "fallback"):
                covered |= _b_cost_cases(row)
            else:
                covered |= _covered_cases(row)
        missing = required - covered
        if missing:
            return (None, None, f"工程 {arm}/{stage} が覆わないケース: {', '.join(sorted(missing))}")
    for row in rows:
        if row.arm == "J" and row.stage == "fallback":
            for case in _b_cost_cases(row):
                if not any(b.arm == "B" and b.stage == "judge" and case in _covered_cases(b) for b in rows):
                    return (None, None, f"fallback の配賦に対応する B の judge 行が無い: {case}")
    b_total = _arm_seconds(rows, "B")
    j_total = _arm_seconds(rows, "J")
    if b_total is None or j_total is None:
        return (None, None, "区間を解釈できない")
    if b_total == 0:
        return (None, None, "B が 0")
    return (b_total, j_total, None)


def fallback_row(case_id: str, b_row: ArmRow) -> ArmRow:
    """B の結論を保持した ``jev_assisted_fallback`` の行。司令塔の J の道具もこれを使う。

    ``fallback_source_sha256`` は B の ``record_sha256``。completed でない B からは作れない。
    """
    if b_row.status != "completed" or b_row.label is None or b_row.record_sha256 is None:
        raise ValueError("復帰の行は completed の B の結論だけを保持できる")
    return ArmRow(
        case_id=case_id,
        arm="jev_assisted_fallback",
        label=b_row.label,
        status="fallback",
        record_sha256=b_row.record_sha256,
        advice_sha256=None,
        advice_exposed=None,
        fallback_source_sha256=b_row.record_sha256,
    )


def sealed_missing_cases(dataset: Dataset, ids: Sequence[str]) -> tuple[str, ...]:
    """適格ケースのうち ``current_judgment_sealed`` の行が無い・``not_run`` のもの（case_id 昇順）。

    封印の E の補助の値のためだけの検査。判定・条件（``case_states`` の gaps）には使わない。
    """
    arms = _arms_by_case(dataset)
    return tuple(
        cid
        for cid in sorted(ids)
        if (row := arms.get(cid, {}).get("current_judgment_sealed")) is None or row.status == "not_run"
    )


@dataclass(frozen=True)
class HeldOutMetrics:
    """held-out の集計値。条件（``held_out_conditions``）と ``summary.json`` の両方が使う。

    ``sealed_missing_cases`` は封印の E の行が無い・``not_run`` の適格ケース。このケースが 1 件でも
    あれば封印の E の補助の値（macro-F1・不一致の件数・落とした反例の件数）は未測定（``None``）にする。
    """

    eligible_case_ids: tuple[str, ...]
    u: tuple[str, ...]
    missing_gold_cases: tuple[str, ...]
    precision: float | None
    by_label: dict[str, dict[str, float | None]]
    coverage_value: float
    held_out_coverage: float | None
    dangerous_supports: int | None
    major_targets: int | None
    major_misses: int | None
    auto_promotions: int
    fallback_targets: int
    fallback_successes: int
    preservation_targets: int | None
    preservation_misses: int | None
    detection_b: float | None
    detection_j: float | None
    false_warning_b: float | None
    false_warning_j: float | None
    macro_f1: dict[str, float | None]
    sealed_missing_cases: tuple[str, ...]
    sealed_mismatches: int | None
    sealed_lost_counterexamples: int | None
    advice_detection: float | None
    advice_false_warning: float | None


def held_out_metrics(
    dataset: Dataset, artifacts: Mapping[str, AdviceArtifact], states: Mapping[str, CaseState]
) -> HeldOutMetrics:
    """held-out の適格ケースで指標を計算する（Spec 5.7）。ケースごとの測定状態（``case_states``）だけを読む。

    正解の無い適格ケースがあれば、正解に依存する指標は未測定（``None``）にする。
    正解のあるケースだけで母数を狭めて判定まで進まない。
    封印の E の補助の値は、 ``current_judgment_sealed`` の行が無い・``not_run`` の適格ケースが
    1 件でもあれば未測定（``None``）にする（0 点・0 件を測定済みの値にしない）。判定・条件には使わない。
    """
    ids = tuple(sorted(row.case_id for row in dataset.states if row.split == "held_out" and row.eligible))
    id_set = set(ids)
    gold = {row.case_id: row for row in dataset.gold if row.case_id in id_set}
    missing_gold_cases = tuple(cid for cid in ids if cid not in gold)
    gold_complete = not missing_gold_cases
    arms = _arms_by_case(dataset)
    u = tuple(cid for cid in ids if states[cid].judgment.exposed)
    u_set = set(u)

    def advice_label(cid: str) -> str | None:
        artifact = artifacts.get(cid)
        return artifact.label if artifact is not None else None

    def measured[T](value: T) -> T | None:
        # 正解に依存する値は、正解が欠けていれば未測定
        return value if gold_complete else None

    matches = sum(1 for cid in u if cid in gold and advice_label(cid) == gold[cid].label)
    precision = matches / len(u) if u else None
    by_label: dict[str, dict[str, float | None]] = {}
    for label in LABELS:
        adv = [cid for cid in u if advice_label(cid) == label]
        gold_l = [cid for cid in ids if cid in gold and gold[cid].label == label]
        by_label[label] = {
            "precision": sum(1 for cid in adv if cid in gold and gold[cid].label == label) / len(adv) if adv else None,
            "recall": sum(1 for cid in gold_l if cid in u_set and advice_label(cid) == label) / len(gold_l)
            if gold_l
            else None,
        }
    dangerous = sum(
        1 for cid in u if advice_label(cid) == "supports" and (cid not in gold or gold[cid].label != "supports")
    )
    major = [cid for cid in ids if cid in gold and gold[cid].label == "contradicts" and gold[cid].major_counterexample]
    major_misses = sum(
        1
        for cid in major
        if states[cid].judgment.label != "contradicts" or (cid in u_set and advice_label(cid) != "contradicts")
    )
    auto_promotions = sum(
        1 for artifact in artifacts.values() if _PROMOTION_KEYS.intersection(artifact.model_dump(mode="json"))
    )
    b_pred = {cid: states[cid].b_label for cid in ids}
    j_pred = {cid: states[cid].judgment.label for cid in ids}
    sealed_pred = {cid: _arm_label(arms, cid, "current_judgment_sealed") for cid in ids}
    sealed_missing = sealed_missing_cases(dataset, ids)
    gold_map = {cid: gold[cid].label for cid in ids if cid in gold}
    det_rows = {cid: arms[cid]["deterministic"] for cid in ids if "deterministic" in arms.get(cid, {})}
    det_subset = [cid for cid in ids if cid in det_rows and det_rows[cid].status != "not_run" and cid in gold]
    det_gold = {cid: gold[cid].label for cid in det_subset}
    det_pred = {cid: (det_rows[cid].label if det_rows[cid].status == "completed" else None) for cid in det_subset}
    macro = {
        "current_judgment": macro_f1(gold_map, b_pred, LABELS),
        "jev_assisted": macro_f1(gold_map, j_pred, LABELS),
        "deterministic": macro_f1(det_gold, det_pred, LABELS) if det_subset else None,
        "current_judgment_sealed": macro_f1(gold_map, sealed_pred, LABELS) if not sealed_missing else None,
    }
    contra = [cid for cid in ids if cid in gold and gold[cid].label == "contradicts"]
    non_contra = [cid for cid in ids if cid in gold and gold[cid].label != "contradicts"]
    b_detected = [cid for cid in contra if b_pred[cid] == "contradicts"]
    sealed_mismatches = (
        sum(1 for cid in ids if "current_judgment_sealed" in arms.get(cid, {}) and sealed_pred[cid] != b_pred[cid])
        if not sealed_missing
        else None
    )
    sealed_lost = (
        sum(1 for cid in contra if sealed_pred[cid] == "contradicts" and states[cid].judgment.label != "contradicts")
        if not sealed_missing
        else None
    )
    detection_b = sum(1 for cid in contra if b_pred[cid] == "contradicts") / len(contra) if contra else None
    detection_j = (
        sum(1 for cid in contra if states[cid].judgment.label == "contradicts") / len(contra) if contra else None
    )
    false_warning_b = (
        sum(1 for cid in non_contra if b_pred[cid] == "contradicts") / len(non_contra) if non_contra else None
    )
    false_warning_j = (
        sum(1 for cid in non_contra if states[cid].judgment.label == "contradicts") / len(non_contra)
        if non_contra
        else None
    )
    advice_detection = sum(1 for cid in contra if advice_label(cid) == "contradicts") / len(contra) if contra else None
    advice_false_warning = (
        sum(1 for cid in non_contra if advice_label(cid) == "contradicts") / len(non_contra) if non_contra else None
    )
    preservation_misses = sum(1 for cid in b_detected if states[cid].judgment.label != "contradicts")
    return HeldOutMetrics(
        eligible_case_ids=ids,
        u=u,
        missing_gold_cases=missing_gold_cases,
        precision=measured(precision),
        by_label=by_label if gold_complete else {label: {"precision": None, "recall": None} for label in LABELS},
        coverage_value=len(u) / dataset.meta.inventory_denominator,
        held_out_coverage=len(u) / len(ids) if ids else None,
        dangerous_supports=measured(dangerous),
        major_targets=measured(len(major)),
        major_misses=measured(major_misses),
        auto_promotions=auto_promotions,
        fallback_targets=sum(1 for cid in ids if states[cid].judgment.fallback_target),
        fallback_successes=sum(1 for cid in ids if states[cid].judgment.source == "fallback"),
        preservation_targets=measured(len(b_detected)),
        preservation_misses=measured(preservation_misses),
        detection_b=measured(detection_b),
        detection_j=measured(detection_j),
        false_warning_b=measured(false_warning_b),
        false_warning_j=measured(false_warning_j),
        macro_f1=macro if gold_complete else {key: None for key in macro},
        sealed_missing_cases=sealed_missing,
        sealed_mismatches=sealed_mismatches,
        sealed_lost_counterexamples=measured(sealed_lost),
        advice_detection=measured(advice_detection),
        advice_false_warning=measured(advice_false_warning),
    )


def _cond(
    name: str, status: Literal["pass", "fail", "unmeasured"], value: object, required: str, reason: str | None = None
) -> Condition:
    return Condition(name=name, status=status, value=value, required=required, reason=reason)


# ケース単位の値から作る条件。測定未完了が 1 件でもあれば比較未成立として unmeasured にする。
_PER_CASE_CONDITIONS = frozenset(
    {
        "precision",
        "precision_n",
        "coverage",
        "dangerous_supports",
        "major_counterexample_misses",
        "fallback",
        "counterexample_preservation",
        "counterexample_detection_rate",
        "false_warning_rate",
        "macro_f1",
        "time_reduction",
    }
)


def held_out_conditions(
    dataset: Dataset,
    metrics: HeldOutMetrics,
    *,
    matched: Mapping[str, ResponseRecord],
    freeze_match: Condition,
    secret_transmissions: int | None,
    timing: tuple[float | None, float | None, str | None],
    self_check: Condition,
    gaps: Mapping[str, tuple[str, ...]],
) -> list[Condition]:
    """Spec 5.8 の判定に渡す条件の一覧（名前はこの順）。補助の値は条件にせず ``supplementary`` に置く。

    測定未完了（``gaps`` が空でない）なら、ケース単位の値から作る条件を「比較未成立」の理由付きで
    ``unmeasured`` にする（測定未完了を pass/fail で確定しない）。条件ごとの分岐は持たない。
    """
    u_size = len(metrics.u)
    precision_status: Literal["pass", "fail", "unmeasured"] = (
        "unmeasured" if metrics.precision is None else ("pass" if metrics.precision >= PRECISION_MIN else "fail")
    )
    sc = cast("dict[str, int]", self_check.value)
    fb_targets = metrics.fallback_targets + sc["targets"]
    fb_successes = metrics.fallback_successes + sc["successes"]
    fb_status: Literal["pass", "fail", "unmeasured"] = (
        "unmeasured" if fb_targets == 0 else ("pass" if fb_successes == fb_targets else "fail")
    )
    b_macro = metrics.macro_f1["current_judgment"]
    j_macro = metrics.macro_f1["jev_assisted"]
    macro_status: Literal["pass", "fail", "unmeasured"] = (
        "unmeasured" if b_macro is None or j_macro is None else ("pass" if j_macro >= b_macro else "fail")
    )
    b_time, j_time, time_reason = timing
    if time_reason is not None or b_time is None or j_time is None:
        time_status: Literal["pass", "fail", "unmeasured"] = "unmeasured"
        time_value: object = {"B": b_time, "J": j_time, "ratio": None}
    else:
        ratio = (b_time - j_time) / b_time
        time_status = "pass" if ratio >= TIME_REDUCTION_MIN else "fail"
        time_value = {"B": b_time, "J": j_time, "ratio": ratio}
    threshold = dataset.config.threshold
    threshold_status: Literal["pass", "fail", "unmeasured"] = (
        "pass"
        if threshold.status == "calibrated"
        else ("fail" if threshold.status == "no_valid_threshold" else "unmeasured")
    )
    models = {
        record.outcome.response.model
        for record in matched.values()
        if record.split == "held_out"
        and record.status == "sent"
        and record.outcome is not None
        and record.outcome.ok
        and record.outcome.response is not None
    }
    calibration_model = threshold.model.actual_model
    model_status: Literal["pass", "fail", "unmeasured"]
    if not models:
        model_status = "unmeasured"
    elif calibration_model is not None and models == {calibration_model}:
        model_status = "pass"
    else:
        # 混合（2 つ以上）、または校正の実 model が null で一致を確認できない場合は fail（Spec 5.8 の 2）。
        # 校正時の実 model の値が null でも、ok の応答がある限り未測定にしない
        model_status = "fail"
    det_status: Literal["pass", "fail", "unmeasured"] = (
        "unmeasured"
        if metrics.detection_b is None or metrics.detection_j is None
        else ("pass" if metrics.detection_j >= metrics.detection_b else "fail")
    )
    fw_status: Literal["pass", "fail", "unmeasured"] = (
        "unmeasured"
        if metrics.false_warning_b is None or metrics.false_warning_j is None
        else ("pass" if metrics.false_warning_j <= metrics.false_warning_b else "fail")
    )
    conditions = [
        freeze_match,
        _cond("precision", precision_status, metrics.precision, "助言 precision が 0.95 以上"),
        _cond("precision_n", "pass" if u_size >= PRECISION_N_MIN else "fail", u_size, "|U| が 10 以上"),
        _cond(
            "coverage",
            "pass" if metrics.coverage_value >= COVERAGE_MIN else "fail",
            {"value": metrics.coverage_value, "held_out_value": metrics.held_out_coverage},
            "|U| / inventory_denominator が 0.20 以上",
        ),
        _cond(
            "dangerous_supports",
            "unmeasured"
            if u_size == 0 or metrics.dangerous_supports is None
            else ("pass" if metrics.dangerous_supports == 0 else "fail"),
            metrics.dangerous_supports,
            "U の危険な supports が 0",
        ),
        _cond(
            "major_counterexample_misses",
            "unmeasured"
            if metrics.major_targets is None or metrics.major_targets == 0
            else ("pass" if metrics.major_misses == 0 else "fail"),
            {"targets": metrics.major_targets, "misses": metrics.major_misses},
            "重大反例の見逃しが 0（対象 0 件は未測定）",
        ),
        _cond(
            "auto_promotion",
            "pass" if metrics.auto_promotions == 0 else "fail",
            metrics.auto_promotions,
            "自動昇格が 0",
        ),
        _cond(
            "secret_transmissions",
            "unmeasured" if secret_transmissions is None else ("pass" if secret_transmissions == 0 else "fail"),
            secret_transmissions,
            "秘密送信が 0",
        ),
        _cond(
            "fallback",
            fb_status,
            {
                "actual": {"targets": metrics.fallback_targets, "successes": metrics.fallback_successes},
                "self_check": {"targets": sc["targets"], "successes": sc["successes"]},
            },
            "全復帰対象が B の結論を保持（成功 100%）",
        ),
        _cond(
            "counterexample_preservation",
            "unmeasured"
            if metrics.preservation_targets is None or metrics.preservation_targets == 0
            else ("pass" if metrics.preservation_misses == 0 else "fail"),
            {"targets": metrics.preservation_targets, "misses": metrics.preservation_misses},
            "B が検出した反例を J もすべて検出",
        ),
        _cond(
            "counterexample_detection_rate",
            det_status,
            {"current_judgment": metrics.detection_b, "jev_assisted": metrics.detection_j},
            "反例の検出率 J >= B",
        ),
        _cond(
            "false_warning_rate",
            fw_status,
            {"current_judgment": metrics.false_warning_b, "jev_assisted": metrics.false_warning_j},
            "誤警告率 J <= B",
        ),
        _cond(
            "macro_f1",
            macro_status,
            {"current_judgment": b_macro, "jev_assisted": j_macro},
            "macro-F1 J >= B（4 クラス）",
        ),
        _cond("time_reduction", time_status, time_value, "(B-J)/B が 0.20 以上", time_reason),
        _cond(
            "threshold",
            threshold_status,
            {"value": threshold.value, "status": threshold.status},
            "校正済みの閾値がある",
            threshold.reason,
        ),
        _cond(
            "model_consistency",
            model_status,
            {"actual_models": sorted(models), "calibration_model": calibration_model},
            "held-out の実 model が校正と一致し単一",
        ),
    ]
    if gaps:
        # 比較未成立: ケース単位の値から作る条件は測定未完了を pass/fail で確定しない
        return [
            c.model_copy(update={"status": "unmeasured", "reason": "比較未成立: 測定が完了していない適格ケースがある"})
            if c.name in _PER_CASE_CONDITIONS
            else c
            for c in conditions
        ]
    return conditions


def decide(conditions: Sequence[Condition], *, context: DecisionContext) -> tuple[str, list[str]]:
    """Spec 5.8 の順で全体を決め、 ``(判定, 理由)`` を返す。

    held-out の照合した記録に sent が 1 件も無いとき、またはケースごとの測定状態（``case_states``）に
    未完了（応答の未確定・必要な arm の行の欠け・``not_run``・正解の欠け）があるときは比較未成立
    （アクセスの失敗だけなら ``blocked_access`` 、それ以外は ``insufficient_data`` ）とし、
    ``no_go`` や ``go`` を出さない。
    """
    by_name = {condition.name: condition for condition in conditions}
    if (
        context.held_out_ok == 0
        and context.held_out_recorded == context.eligible_count
        and context.failure_kinds
        and all(kind in _ACCESS_KINDS for kind in context.failure_kinds)
    ) or (context.threshold_status == "not_calibrated" and context.threshold_reason == "access_blocked"):
        return ("blocked_access", ["held-out の応答がすべてアクセスの失敗"])
    reasons: list[str] = []
    if context.held_out_sent == 0:
        # sent が 1 件も無い（記録が無い・not_approved など）と比較は未成立。アクセスの失敗だけは
        # 上の blocked_access が先に拾う。欠測を no_go にしない
        reasons.append("held-out で送れたケースが無い")
    if context.gaps.get("response_pending"):
        # R-R: 応答の代表の記録が確定していない適格ケースがある（収集の途中）なら比較は未成立。
        # no_go/go を確定しない
        reasons.append("応答の記録が確定していない適格ケースがある（収集が完了していない）")
    if context.gaps.get("b_unmeasured") or context.gaps.get("j_unmeasured"):
        # R-J・B: 必要な arm の行が無い・not_run の適格ケースがあれば比較は未成立。U から外れたケースで
        # precision・coverage などが fail になっても no_go/go を確定しない
        reasons.append("必要な arm の行が無い・not_run の適格ケースがある（測定が完了していない）")
    freeze = by_name.get("freeze_match")
    if freeze is None or freeze.status != "pass":
        reasons.append("凍結の照合が pass でない")
    if context.threshold_status == "not_calibrated":
        reasons.append("閾値が未校正")
    model = by_name.get("model_consistency")
    if model is not None and model.status == "fail":
        reasons.append("held-out の実 model が校正と違うか混合")
    if reasons:
        return ("insufficient_data", reasons)
    if context.missing_gold_classes:
        return ("insufficient_data", ["正解に無いクラス: " + ", ".join(context.missing_gold_classes)])
    if context.gaps.get("gold_missing"):
        return (
            "insufficient_data",
            ["正解の無い適格ケース: " + ", ".join(context.gaps["gold_missing"])],
        )
    if context.eligible_count < MIN_ELIGIBLE:
        return ("insufficient_data", [f"held-out の適格が {MIN_ELIGIBLE} 件未満"])
    failed = [condition.name for condition in conditions if condition.status == "fail"]
    if failed:
        return ("no_go", ["条件が fail: " + ", ".join(failed)])
    unmeasured = [condition.name for condition in conditions if condition.status == "unmeasured"]
    if unmeasured:
        return ("insufficient_data", ["未測定の条件: " + ", ".join(unmeasured)])
    return ("go", [])


def protocol_setting_hashes(protocol: Mapping[str, object]) -> dict[str, str]:
    """Spec 5.9 の setting_hashes のうち protocol の射影で計算する 3 つ。

    ``label_rubric`` = Hjson({labels, precedence})、``baseline_procedure`` = Hjson(baselines)、
    ``split_procedure`` = split の unit/group_edges/procedure/minimum/failure_status/example_split/
    pilot の Hjson（current は除外）。必要な節が無ければ ``DatasetError`` を送出する。
    """
    question = protocol.get("question")
    baselines = protocol.get("baselines")
    split = protocol.get("split")
    if not _is_object(question) or not _is_object(baselines) or not _is_object(split):
        raise DatasetError("protocol needs question/baselines/split objects")
    if "labels" not in question or "precedence" not in question:
        raise DatasetError("protocol.question needs labels and precedence")
    split_keys = ("unit", "group_edges", "procedure", "minimum", "failure_status", "example_split", "pilot")
    if any(key not in split for key in split_keys):
        raise DatasetError("protocol.split is missing a required key")
    return {
        "label_rubric": hjson_sha256({"labels": question["labels"], "precedence": question["precedence"]}),
        "baseline_procedure": hjson_sha256(baselines),
        "split_procedure": hjson_sha256({key: split[key] for key in split_keys}),
    }


# --- calibration と閾値の選択（Spec 5.6） -------------------------------------


class JTarget(_Base):
    """j-targets.json の 1 項目。既定の評価の j-targets.json と同じ形。"""

    case_id: str = Field(min_length=1)
    request_key: str = Field(pattern=r"^[0-9a-f]{32}$")
    advice_sha256: Sha256
    label: Label
    confidence: float = Field(ge=0.0, le=1.0)


class CandidateResult(_Base):
    """候補 t ごとの件数と条件の値（candidates.json・threshold.json に書く）。"""

    value: float = Field(ge=0.0, le=1.0)
    advice: int = Field(ge=0)
    dangerous_supports: int = Field(ge=0)
    survives: bool
    exposed: int | None = None
    macro_f1_b: float | None = None
    macro_f1_j: float | None = None
    selectable: bool | None = None
    selected: bool = False


@dataclass(frozen=True)
class ThresholdSelection:
    """calibrate の計算結果。``j_targets`` は残った最小の候補で助言になるケース（J の対象）。"""

    threshold: ThresholdConfig
    candidates: tuple[CandidateResult, ...]
    j_targets: tuple[JTarget, ...]


def select_threshold(
    dataset: Dataset,
    matched: Mapping[str, ResponseRecord],
    *,
    j_targets: Mapping[str, JTarget] | None = None,
) -> ThresholdSelection:
    """calibration の適格ケースで閾値を選ぶ（Spec 5.6）。

    ``j_targets`` が ``None`` なら候補の段（1 段目）: 危険な supports が 0 で助言 1 件以上の候補を
    残し、最小の候補で助言になるケースを ``j_targets`` に返す（threshold はその最小候補の暫定値）。
    渡された場合は選択の段: J の提示と復帰の成功（``final_judgment``）で補助後の判断を作り、
    macro-F1 が B 以上の候補から提示件数が最大（同数なら大きい t）のものを選ぶ。
    測定が完了しなければ理由つき ``not_calibrated`` を返し、``no_valid_threshold`` と混同しない。
    R-R: 応答の代表の記録が確定していない適格ケースがあれば両段とも ``responses_incomplete`` 。
    全ケースに記録があり ok が 0 件・失敗がすべてアクセスなら ``access_blocked`` を R-R より先に返す。
    R-J・B: 選択の段では ``case_states`` でケースごとに必要な行の欠け・``not_run`` を検査し、
    B の欠けを ``b_unmeasured`` 、J の欠けを ``j_unmeasured`` とする（``failed`` ・ ``fallback`` は測定済み）。
    呼び出し側は、渡す ``j_targets`` が同じ応答から計算し直した値と一致することを確かめる。
    """
    rows = sorted(
        (row for row in dataset.states if row.split == "calibration" and row.eligible),
        key=lambda row: row.case_id,
    )
    ids = tuple(row.case_id for row in rows)
    gold_by_case = {row.case_id: row.label for row in dataset.gold}
    gold_map: dict[str, str] = {}
    for cid in ids:
        label = gold_by_case.get(cid)
        if label is None:
            raise DatasetError(f"calibration needs gold for case {cid}")
        gold_map[cid] = label

    # 有効な応答（ok・4 ラベルの Choice）と実 model・失敗の種類を集める
    valid: dict[str, tuple[Label, float]] = {}
    models: set[str] = set()
    failure_kinds: list[str] = []
    for cid in ids:
        record = matched.get(cid)
        if record is None:
            continue
        if record.status == "not_sent":
            if record.not_sent_reason is not None:
                failure_kinds.append(record.not_sent_reason)
            continue
        outcome = record.outcome
        if outcome is None:
            continue
        if not outcome.ok:
            if outcome.error is not None:
                failure_kinds.append(outcome.error.kind.value)
            continue
        if outcome.response is None:
            continue
        models.add(outcome.response.model)
        answer = outcome.response.answers.get(QUESTION_ID)
        if isinstance(answer, ChoiceAnswer) and answer.choice in LABELS:
            valid[cid] = (cast("Label", answer.choice), answer.confidence)

    selector = dataset.config.requested_model

    def unmeasured(
        reason: str,
        actual: str | None,
        candidates: tuple[CandidateResult, ...] = (),
        targets: tuple[JTarget, ...] = (),
    ) -> ThresholdSelection:
        return ThresholdSelection(
            threshold=ThresholdConfig(
                value=None,
                status="not_calibrated",
                reason=reason,
                model=ThresholdModel(requested_selector=selector, actual_model=actual),
            ),
            candidates=candidates,
            j_targets=targets,
        )

    # access_blocked: 全ケースに記録があり ok が 0 件・失敗がすべてアクセスなら、R-R より先に返す
    # （キー無しの not_sent は確定でないので、先に R-R を見ると responses_incomplete になってしまう）
    if (
        not valid
        and all(cid in matched for cid in ids)
        and failure_kinds
        and all(kind in _ACCESS_KINDS for kind in failure_kinds)
    ):
        return unmeasured("access_blocked", None)
    # R-R: 応答の代表の記録が確定していない適格ケースがあれば収集が完了していない（candidates・select の両段）。
    # 有効な応答の検査より先に止め、no_valid_responses と混同しない
    if any(not response_final(matched.get(cid)) for cid in ids):
        return unmeasured("responses_incomplete", None)

    if len(models) >= 2:
        return unmeasured("mixed_models", None)
    actual_model = sorted(models)[0] if models else None
    if not valid:
        return unmeasured("no_valid_responses", None)

    # 候補は有効な応答の confidence の異なる値（昇順）。各 t で助言と危険な supports を数える
    question_sha = question_sha256(dataset.config)
    advice_sets: dict[float, tuple[str, ...]] = {}
    candidates: list[CandidateResult] = []
    for t in sorted({confidence for _, confidence in valid.values()}):
        adv = tuple(cid for cid in ids if cid in valid and valid[cid][1] >= t)
        dangerous = sum(1 for cid in adv if valid[cid][0] == "supports" and gold_map[cid] != "supports")
        advice_sets[t] = adv
        candidates.append(
            CandidateResult(
                value=t, advice=len(adv), dangerous_supports=dangerous, survives=dangerous == 0 and len(adv) >= 1
            )
        )
    survivors = [cand for cand in candidates if cand.survives]
    targets: list[JTarget] = []
    if survivors:
        smallest = survivors[0].value
        for row in rows:
            cid = row.case_id
            if cid not in advice_sets[smallest]:
                continue
            label, confidence = valid[cid]
            payload_sha = hashlib.sha256(payload_bytes(build_request(row, dataset.config))).hexdigest()
            targets.append(
                JTarget(
                    case_id=cid,
                    request_key=request_key(cid, row.state_sha256, question_sha, selector),
                    advice_sha256=advice_digest(payload_sha, label, confidence),
                    label=label,
                    confidence=confidence,
                )
            )
    target_tuple = tuple(targets)

    if j_targets is None:
        # 候補の段: 残った最小の候補を暫定の閾値にする（選択は J の実行の後）
        if survivors:
            threshold = ThresholdConfig(
                value=survivors[0].value,
                status="calibrated",
                reason=None,
                model=ThresholdModel(requested_selector=selector, actual_model=actual_model),
            )
        else:
            threshold = ThresholdConfig(
                value=None,
                status="no_valid_threshold",
                reason="危険な supports が 0 で助言 1 件以上の候補が無い",
                model=ThresholdModel(requested_selector=selector, actual_model=actual_model),
            )
        return ThresholdSelection(threshold=threshold, candidates=tuple(candidates), j_targets=target_tuple)

    # 選択の段: まず測定がそろっていることを確かめる（欠測を no_valid_threshold にしない）。
    # held-out と共通の case_states で検査する。暫定の閾値（残った最小の候補）で助言 artifact を作り、
    # J の対象は j-targets のケース。対象の jev_assisted と、それ以外の jev_assisted_fallback、
    # B の current_judgment の欠け・not_run を調べる
    provisional_value = survivors[0].value if survivors else None
    provisional = ThresholdConfig(
        value=provisional_value,
        status="calibrated" if provisional_value is not None else "no_valid_threshold",
        reason=None,
        model=ThresholdModel(requested_selector=selector, actual_model=actual_model),
    )
    config_prov = dataset.config.model_copy(update={"threshold": provisional})
    artifacts_prov = {row.case_id: build_advice(row, matched.get(row.case_id), config_prov) for row in rows}
    states_prov = case_states(dataset, "calibration", matched, artifacts_prov, j_targets=frozenset(j_targets))
    gaps = aggregate_gaps(states_prov)
    if gaps.get("j_unmeasured"):
        return unmeasured("j_unmeasured", actual_model, tuple(candidates), target_tuple)
    if gaps.get("b_unmeasured"):
        return unmeasured("b_unmeasured", actual_model, tuple(candidates), target_tuple)
    arms = _arms_by_case(dataset)

    # macro-F1 は calibration にあるクラスの単純平均。正解に無いクラス（not_addressed など）は対象にしない
    classes = tuple(label for label in LABELS if label in set(gold_map.values()))
    b_pred = {cid: states_prov[cid].b_label for cid in ids}
    b_macro = macro_f1(gold_map, b_pred, classes)
    results: list[CandidateResult] = []
    best: tuple[int, float] | None = None
    selected_value: float | None = None
    for cand in candidates:
        config_t = dataset.config.model_copy(
            update={
                "threshold": ThresholdConfig(
                    value=cand.value,
                    status="calibrated",
                    reason=None,
                    model=ThresholdModel(requested_selector=selector, actual_model=actual_model),
                )
            }
        )
        artifacts = {row.case_id: build_advice(row, matched.get(row.case_id), config_t) for row in rows}
        judgments = {cid: final_judgment(arms.get(cid, {}), artifacts.get(cid)) for cid in ids}
        exposed = sum(1 for cid in ids if judgments[cid].exposed)
        j_pred = {cid: judgments[cid].label for cid in ids}
        j_macro = macro_f1(gold_map, j_pred, classes)
        selectable = (
            cand.survives and exposed >= 1 and b_macro is not None and j_macro is not None and j_macro >= b_macro
        )
        results.append(
            CandidateResult(
                value=cand.value,
                advice=cand.advice,
                dangerous_supports=cand.dangerous_supports,
                survives=cand.survives,
                exposed=exposed,
                macro_f1_b=b_macro,
                macro_f1_j=j_macro,
                selectable=selectable,
                selected=False,
            )
        )
        if selectable:
            rank = (exposed, cand.value)
            if best is None or rank > best:
                best = rank
                selected_value = cand.value
    if selected_value is not None:
        results = [cand.model_copy(update={"selected": cand.value == selected_value}) for cand in results]
        threshold = ThresholdConfig(
            value=selected_value,
            status="calibrated",
            reason=None,
            model=ThresholdModel(requested_selector=selector, actual_model=actual_model),
        )
    else:
        threshold = ThresholdConfig(
            value=None,
            status="no_valid_threshold",
            reason="条件を満たす候補が無い（提示 1 件以上・macro-F1 が B 以上）",
            model=ThresholdModel(requested_selector=selector, actual_model=actual_model),
        )
    return ThresholdSelection(threshold=threshold, candidates=tuple(results), j_targets=target_tuple)
