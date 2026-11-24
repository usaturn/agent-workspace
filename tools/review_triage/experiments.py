"""評価（#391）の純粋な処理: corpus 2.1 の束の型・hash・state 変換・質問と payload。

CLI と入出力・送信は ``evaluate.py`` が持つ。ここはネットワーク・Git・私有データに触れない。
hash の定義（Hjson / Hfile）と payload の符号化は ``interfaces.rst`` と ``client.py`` に合わせる。
``client._encode_body`` と同じ結果にするため、符号化はここで公開関数として持つ（private 関数は import しない）。
"""

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, NoReturn, Self, TypeGuard, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from tools.review_triage.models import ChoiceQuestion, ClientOutcome, SystemOneRequest, state_digest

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


def load_source_manifests(specs: list[tuple[Path, str]]) -> dict[str, dict[str, str]]:
    """#832 の出典を照合し、``{case_id: {"state_sha256": <Hjson>}}`` を返す。

    各 manifest の Hfile を期待値と照合し、manifest の行のうち ``states.jsonl`` で終わるパスの
    ファイルの Hfile を確かめる。行のパスは manifest のあるディレクトリからの相対。
    不一致は ``SourceError``。state の hash は読み込んだ JSON の値そのものから計算する。
    """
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
            if not relative.endswith("states.jsonl"):
                continue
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
