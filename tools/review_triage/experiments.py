"""評価（#391）の純粋な処理: corpus 2.1 の束の型・hash・state 変換・質問と payload。

CLI と入出力・送信は ``evaluate.py`` が持つ。ここはネットワーク・Git・私有データに触れない。
hash の定義（Hjson / Hfile）と payload の符号化は ``interfaces.rst`` と ``client.py`` に合わせる。
``client._encode_body`` と同じ結果にするため、符号化はここで公開関数として持つ（private 関数は import しない）。
"""

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, NoReturn, Self, TypeGuard, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from tools.review_triage.models import ChoiceQuestion, SystemOneRequest, state_digest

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


class EvidenceItem(_Base):
    """#832 の根拠の要素。第 2 段階は ``at``（対象 SHA）を持ち、pilot の要素は持たない。"""

    path: str = Field(min_length=1)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    text: str
    at: str | None = None


class CorpusState(_Base):
    claim: str
    diff: str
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


def hjson_sha256(value: object) -> str:
    """Hjson: compact・キー順・UTF-8 の JSON の SHA-256（末尾改行なし）。"""
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def hfile_sha256(path: Path) -> str:
    """Hfile: ファイルの bytes の SHA-256。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def to_jev_state(state: Mapping[str, object]) -> dict[str, str]:
    """Jev に渡す 3 節の state（Spec 5.3）。根拠は見出しと本文を連結し、``at`` は使わない。"""
    parsed = CorpusState.model_validate(dict(state), strict=True)
    blocks = [f"### {item.path}:{item.start_line}-{item.end_line}\n{item.text}" for item in parsed.evidence]
    return {"claim": parsed.claim, "diff": parsed.diff, "evidence": "\n\n".join(blocks)}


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


def check_payload(payload: bytes, row: StateRow, config: EvalConfig) -> list[str]:
    """送る前の payload の構造の照合（Spec 5.4）。問題を列挙し、空なら合格。

    ラベル名は質問の criteria に正当に含まれるので、部分文字列の検査の対象にしない。
    """
    try:
        body: object = json.loads(payload)
    except ValueError:
        return ["payload is not valid JSON"]
    if not _is_object(body):
        return ["payload is not a JSON object"]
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
    for name, value in (
        ("case_id", row.case_id),
        ("family_id", row.family_id),
        ("repository", row.repository),
        ("target_sha", row.target_sha),
    ):
        if value.encode("utf-8") in payload:
            problems.append(f"{name} appears in payload bytes")
    return problems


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
