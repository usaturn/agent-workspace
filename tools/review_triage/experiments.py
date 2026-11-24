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
    """応答の照合の結果。``by_case`` はケースごとの最後の attempt、``unmatched`` は使えなかった記録の数。"""

    by_case: dict[str, ResponseRecord]
    unmatched: int


def match_responses(dataset: Dataset, records: Sequence[ResponseRecord]) -> MatchResult:
    """束から計算し直した期待値と応答を照合する（Spec 5.5）。

    ``run_id``・``case_id``・``payload_sha256``・``question_sha256``・``requested_model`` がすべて
    適格ケースの期待値と一致する記録だけを使う。一致しない記録（別の run・payload・model など）は
    ``unmatched`` に数え、ケースの結果に使わない。attempt が複数あれば最後の attempt を使う。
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
        if current is None or record.attempt > current.attempt:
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


def freeze_problems(freeze: FreezeRecord, dataset: Dataset, split: str) -> list[str]:
    """Spec 5.4 の 3 の項目の照合。問題を列挙し、空なら一致（不一致ならその split の送信を 1 件も始めない）。"""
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
