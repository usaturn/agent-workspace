"""issue-to-pr の Spec を、--spec-review で指定した担当にレビューさせる。

check・review は --spec-review で指定した担当だけを使い、設定だけでは担当を選ばない（設定の fallback は保つ）。
check は設定（雛形（`--template`））と指定の担当を検査し、worktree・runner・GitHub に触れない。
review は設計の再確認が残っていないことを確かめてから Spec の写しと依頼文を記録し、外部の担当なら runner で
依頼して結果を検証・記録する。再レビューは 1 回まで（stop で閉じたレビューは先に決め直す）。
rerequest は Spec の変更だけで失敗した依頼を、同じ依頼・担当・回で、連鎖内の未使用を確認して 1 回だけ出し直す。
通常の review で同じ失敗した依頼を出し直す場合は resubmit_of を記録し、同じ回・担当・依頼につき 2 回までとする。
self なら依頼文のパスを返し、submit がその結果を外部と同じ形・対応・版の検証を通して記録する。
decide は司令塔の採否を検証して記録し、次工程（plan・rereview・stop）を返す。next が stop のレビューは
同じディレクトリに対して 1 回だけ（needs_judgment 無しで）決め直し（redecision.json）を記録できる。
close は runner の停止を確かめて外部レビューの記録を閉じるか、読めない整形記録を退避する。
cleanup は記録を変えずに runner を片付ける。
記録は Spec の隣の <stem>.spec-review/review-<k>/ に置き、消さない。
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import errno
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable, Generator, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, cast, get_args, get_origin

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner import Config, ConfigError, RunnerError, liveness, load_config, run_workflow  # noqa: E402
from tools.agent_runner.adapters import Adapter, load_adapter  # noqa: E402
from tools.agent_runner.adapters.json_result import first_json_object, json_object  # noqa: E402
from tools.agent_runner.models import Assignment, Attempt, BatchResult, Request, Result  # noqa: E402
from tools.agent_runner.workspace import CheckoutAuditError, require_auditable_checkouts  # noqa: E402


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic のモデルが前方参照を自分のモジュールで解決できるように、実行の前に登録する
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# 設定の投影・git の読み取り・試行の worktree の後片付けは implement_task.py と同じ規則を使う
implement = _load_module("issue_review_spec_implement_task", Path(__file__).with_name("implement_task.py"))
diagnostics = _load_module(
    "issue_review_spec_diagnostics", ROOT / ".agents/skills/pr-review-fix-loop/scripts/diagnostics.py"
)

WORKFLOW = "issue"
ROLE = "spec-review"
DESIGN_REVIEW_ROLE: str = "design-review"
DESIGN_REVIEW_SUFFIX: str = ".design-review"
PLAN_REVIEW_ROLE: str = "plan-review"
PLAN_REVIEW_SUFFIX: str = ".plan-review"
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
REVIEW_DIR = re.compile(r"review-([1-9][0-9]*)")
SPEC_CHANGED: str = "the Spec changed during the review"
REQUEST_MISMATCH: str = "the result does not match the review request"
INCOMPLETE = "incomplete: the reviewer could not finish"
SPEC_UNREADABLE = "the Spec cannot be read after the review"
UNEXPECTED_RESULTS = "the runner returned an unexpected number of results"
CLOSE_RECORD = "close.json"
STOP_UNRESOLVED = "the stop of a previous review is not confirmed: run close"
RESUBMIT_LIMIT = 2
_AWAITING_STATES = ("awaiting_authentication", "awaiting_approval")
_STOP_SCAN_RETRIES = 5
_STOP_SCAN_RETRY_SECONDS = 0.2
CloseKind = Literal["no_result", "runner_did_not_return", "unconfirmed_stop", "broken_repair"]


class ReviewInputError(ValueError):
    """review_spec 自身の入力の誤り。文は値・パスを含まない固定の文で、そのまま出す。"""


class AdmissionRejected(ReviewInputError):
    """起動前に閉じた門と、その門で確認できた所見・操作。"""

    def __init__(
        self,
        reason: str,
        *,
        check: str,
        target_dir: Path | None = None,
        blocking_ledger: Path | None = None,
        findings: list[dict[str, object]] | None = None,
        operations: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(reason)
        self.check = check
        self.findings = findings if findings is not None else [_format_error(check, "(root)", reason)]
        self.target_dir = target_dir
        self.blocking_ledger = blocking_ledger
        self.operations = operations if operations is not None else []


class ReviewRejected(ReviewInputError):
    """復旧操作を拒否した理由と、記録から確認できた情報。"""

    def __init__(self, reason: str, rejection: dict[str, Any]) -> None:
        super().__init__(reason)
        self.rejection = rejection


# --- 依頼・結果・採否の形 -----------------------------------------------------------------------------------------


def _text(value: str) -> str:
    if not value.strip() or "\x00" in value:
        raise ValueError("must be nonblank text without NUL")
    return value


Text = Annotated[str, AfterValidator(_text)]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _CloseRecord(_Strict):
    by: Literal["close"]
    kind: CloseKind
    check: liveness.StopCheck | None
    kept: list[str]
    closed_at: Text


class IssueRef(_Strict):
    """resolve_issue.py の出力の該当項目。"""

    repo: Text
    number: int = Field(gt=0)
    url: Text
    title: Text
    body: str


class ReviewRequest(_Strict):
    """司令塔が作る依頼の JSON。context は Issue のコメントの要点・適用される規則など、レビューに要る文脈。"""

    spec_path: str
    repository: str
    revision: str
    issue: IssueRef
    context: Text
    paired_spec_path: str | None = None

    @field_validator("spec_path", "repository", "paired_spec_path")
    @classmethod
    def _absolute(cls, value: str | None) -> str | None:
        if value is not None and not Path(value).is_absolute():
            raise ValueError("must be an absolute path")
        return value

    @field_validator("revision")
    @classmethod
    def _revision(cls, value: str) -> str:
        if SHA.fullmatch(value) is None:
            raise ValueError("must be a full lowercase commit hash")
        return value


class Finding(_Strict):
    id: Identifier
    section: Text
    problem: Text
    evidence: Text
    impact: Text
    severity: Literal["important", "minor"]
    suggestion: Text


class ReviewResult(_Strict):
    """担当が返す JSON。completed で findings が空なら指摘 0 件、incomplete は未完了（レビュー失敗）。"""

    review_id: str
    spec_sha256: str
    status: Literal["completed", "incomplete"]
    findings: list[Finding]
    incomplete: list[Text]

    @model_validator(mode="after")
    def _consistent(self) -> ReviewResult:
        identifiers = [finding.id for finding in self.findings]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("finding ids must be unique")
        if (self.status == "completed") == bool(self.incomplete):
            raise ValueError("incomplete must be empty exactly when status is completed")
        return self


class Decision(_Strict):
    id: Identifier
    decision: Literal["adopt", "reject", "needs_judgment"]
    reason: Text
    reflected_in: Text | None

    @model_validator(mode="after")
    def _reflected(self) -> Decision:
        if self.decision == "adopt" and self.reflected_in is None:
            raise ValueError("an adopted finding needs reflected_in")
        return self


class Decisions(_Strict):
    decisions: list[Decision]


# --- レビューの種類・設定 -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _ReviewFamily:
    """記録の分類・開始条件の検査に必要な、応答モデルに依存しない情報。"""

    role: str
    suffix: str


@dataclass(frozen=True)
class Kind(_ReviewFamily):
    """役割に依らない部分を使い回すための、レビューの種類ごとの違い。

    result はモデルのクラスで、インスタンスが review_id・spec_sha256・status を持つ。
    counted は要約に件数を出す result の項目名、scalars は要約にそのまま写す result の項目名。
    """

    result: type[Any]
    counted: str
    scalars: tuple[str, ...] = ()
    text_response: bool = False
    paired: bool = False
    copy_name: str = "spec.md"


SPEC_REVIEW = Kind(role=ROLE, suffix=".spec-review", result=ReviewResult, counted="findings", text_response=True)
_DESIGN_FAMILY = _ReviewFamily(DESIGN_REVIEW_ROLE, DESIGN_REVIEW_SUFFIX)
_PLAN_FAMILY = _ReviewFamily(PLAN_REVIEW_ROLE, PLAN_REVIEW_SUFFIX)
RESPONSE_LIMIT = 1024 * 1024
RETRY_RESPONSE_LIMIT = 128 * 1024
RetryMode = Literal["reformat", "review"]
Composer = Callable[[str, int, str, str], str]


def load(template: Path, agent: str, kind: Kind = SPEC_REVIEW) -> Config:
    """雛形（`--template`）で読み込み、担当を agent に置き換えて kind.role（writes = false）だけに投影する。"""
    loaded = load_config(template, assignments={kind.role: [agent]}, workflow=WORKFLOW)
    projected: Config = implement.project(loaded, kind.role, writes=False)
    return projected


def assignment_of(config: Config, kind: Kind = SPEC_REVIEW) -> Assignment:
    return config.workflows[WORKFLOW].assignments[kind.role]


def check(template: Path, agent: str, kind: Kind = SPEC_REVIEW) -> dict[str, Any]:
    assignment = assignment_of(load(template, agent, kind), kind)
    return {
        "status": "ok",
        "assignment": assignment.model_dump(mode="json"),
        "self": assignment.agents == ["self"],
        "template": str(template),
    }


RESULT_SHAPE = json.dumps(
    {
        "review_id": "<the review_id below>",
        "spec_sha256": "<the spec_sha256 below>",
        "status": "completed | incomplete",
        "findings": [
            {
                "id": "S1",
                "section": "<Spec section>",
                "problem": "<problem>",
                "evidence": "<evidence: Issue text, repository file:line, or Spec text>",
                "impact": "<what goes wrong in the plan or the implementation>",
                "severity": "important | minor",
                "suggestion": "<concrete change to the Spec>",
            }
        ],
        "incomplete": ["<why you could not finish>"],
    },
    ensure_ascii=False,
)


def compose_prompt(
    request: ReviewRequest,
    *,
    review_id: str,
    round_: int,
    spec_text: str,
    spec_sha256: str,
    previous: dict[str, Any] | None,
) -> str:
    """担当への依頼文（self の司令塔も同じ文を読む）。runner はこの前に作業範囲の指示（writes=False）を付ける。"""
    begin, end = f"----- BEGIN SPEC {review_id} -----", f"----- END SPEC {review_id} -----"
    lines = [
        "You are reviewing a design Spec before an implementation plan is written from it. You will not be able to "
        "talk to the person who wrote it. Do not modify any file, do not start other agents or subagents, and do "
        "not write to GitHub.",
        "",
        implement.shell_command_rules("read_only"),
        "",
        "The Spec is NOT in this worktree: its full text is between the BEGIN/END lines below. Its path is only a "
        "record of where it is kept. The worktree is the target repository at the revision below; read it to check "
        "what the Spec says about the existing code and rules.",
        "",
        "Report only problems that matter for planning and building it:",
        "- requirements of the Issue that the Spec misses or changes",
        "- contradictions inside the Spec",
        "- acceptance criteria that are missing or cannot be checked",
        "- statements that disagree with the existing code or the repository rules",
        "- scope beyond the Issue",
        "- places where a talented builder would still have to guess before planning, and a wrong guess would "
        "matter; rank these by importance",
        "Skip wording preferences, details the Spec explicitly leaves to the builder, and anything a builder could "
        "reasonably decide alone.",
        "",
        "severity: important = the plan would be wrong, or the builder would have to guess in a way that matters; "
        "minor = worth fixing, but a sensible builder could settle it.",
        "",
        'If you could not finish (missing context, unreadable input), return "status": "incomplete" with the reasons '
        'in "incomplete"; never return an empty findings list for an unfinished review. If nothing that matters is '
        'left, return "status": "completed" with an empty findings list.',
        "",
        "Return exactly one JSON object with exactly these keys (write problem, evidence, impact and suggestion in "
        "Japanese):",
        RESULT_SHAPE,
        "",
        f"review_id: {review_id}",
        f"spec_sha256: {spec_sha256}",
        f"round: {round_}",
        f"repository: {request.issue.repo}",
        f"issue: #{request.issue.number} {request.issue.url}",
        f"issue title: {request.issue.title}",
        f"revision: {request.revision}",
        f"spec path (record only): {request.spec_path}",
        "",
        "Issue body:",
        request.issue.body,
        "",
        "Context from the caller:",
        request.context,
    ]
    if previous is not None:
        lines += [
            "",
            f"This is round {round_}: a re-review after the caller applied its decisions on the previous review. "
            "Report only problems that remain or that the changes introduced. Report a finding that was rejected "
            "with a reason again only when that reason is wrong.",
            "Previous findings and decisions:",
            json.dumps(previous["decisions"], ensure_ascii=False),
            "Changes from the previously reviewed version to this version (unified diff):",
            previous["diff"],
        ]
    lines += ["", begin, spec_text, end]
    return "\n".join(lines)


# --- 記録 ---------------------------------------------------------------------------------------------------------


def ledger_dir(spec_path: Path, kind: _ReviewFamily = SPEC_REVIEW) -> Path:
    return spec_path.parent / f"{spec_path.stem}{kind.suffix}"


def _indexed(ledger: Path) -> list[tuple[int, Path]]:
    """review-<k> を k の順に返す。"""
    if not ledger.is_dir():
        return []
    found: list[tuple[int, Path]] = []
    for path in ledger.iterdir():
        match = REVIEW_DIR.fullmatch(path.name)
        if match is not None and path.is_dir() and not path.is_symlink():
            found.append((int(match.group(1)), path))
    return sorted(found)


def _reviews(ledger: Path) -> list[Path]:
    return [path for _, path in _indexed(ledger)]


class _UnreadableJSON(ReviewInputError):
    """通常ファイルの読み取りエラーとは区別して、壊れた JSON だけを退避できるようにする。"""


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError, UnicodeDecodeError:
        raise _UnreadableJSON(f"{path.name} is not readable JSON") from None


def _write_new(path: Path, data: object) -> None:
    _write_new_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _write_new_bytes(path: Path, data: bytes) -> None:
    """書き終えた記録だけを公開する。既存の記録があれば FileExistsError。"""
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        # 一時ファイルの削除失敗で、公開済みの記録を失敗扱いにしたり、書き込み時の例外を隠したりしない。
        with suppress(OSError):
            temporary.unlink()


def _now() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat()


def _elapsed(since: str) -> float:
    return max(0.0, (datetime.datetime.now(datetime.UTC) - datetime.datetime.fromisoformat(since)).total_seconds())


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_spec(path: Path) -> bytes:
    """バイト列のまま読む（read_text は CRLF を LF に変える）。UTF-8 の空でない文書だけを受け付ける。"""
    if path.is_symlink() or not path.is_file():
        raise ReviewInputError("spec_path must be a regular file")
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ReviewInputError("the Spec is not UTF-8") from None
    if not text.strip():
        raise ReviewInputError("the Spec is empty")
    return data


def pair_document(plan_path: str, plan: bytes, spec_path: str, spec: bytes) -> bytes:
    """Plan と Spec のパス・本文を、組の版を照合するための一つの写しにまとめる。"""
    document = {
        "plan_path": plan_path,
        "plan": plan.decode("utf-8"),
        "spec_path": spec_path,
        "spec": spec.decode("utf-8"),
    }
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def read_document(request: ReviewRequest) -> bytes:
    document = _read_spec(Path(request.spec_path))
    if request.paired_spec_path is None:
        return document
    spec = _read_spec(Path(request.paired_spec_path))
    return pair_document(request.spec_path, document, request.paired_spec_path, spec)


def _read_close_record(review_dir: Path) -> _CloseRecord | None:
    path = review_dir / CLOSE_RECORD
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        raise ReviewInputError("close.json is not readable") from None
    if not stat.S_ISREG(info.st_mode):
        raise ReviewInputError("close.json must be a regular file")
    try:
        return _CloseRecord.model_validate_json(path.read_bytes())
    except OSError, ValidationError:
        raise ReviewInputError("close.json is not readable") from None


def close_record(review_dir: Path) -> dict[str, Any] | None:
    """閉じた記録を読む。無い場合と、読めない場合を区別する。"""
    record = _read_close_record(review_dir)
    return record.model_dump(mode="json") if record is not None else None


def _stopped_check(review_dir: Path) -> liveness.StopCheck | None:
    try:
        record = _read_close_record(review_dir)
    except ReviewInputError:
        return None
    if record is not None and record.kind != "broken_repair" and record.check is not None:
        if record.check.state == "stopped":
            return record.check
    return None


def stop_confirmed_later(review_dir: Path) -> bool:
    return _stopped_check(review_dir) is not None


def _runner_directory(request: dict[str, Any]) -> Path:
    runner = request.get("runner_dir")
    if not isinstance(runner, str) or "\x00" in runner or not Path(runner).is_absolute():
        raise ReviewInputError("the review has no valid runner directory")
    return Path(runner)


def _runner_may_have_attempts(runner_dir: Path) -> bool:
    """runner は子を起動する前に試行のディレクトリを作る。読めない出力先では試行なしと判断しない。"""
    try:
        root_mode = runner_dir.lstat().st_mode
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if not stat.S_ISDIR(root_mode):
        return True
    try:
        for request_dir in runner_dir.iterdir():
            mode = request_dir.lstat().st_mode
            if stat.S_ISLNK(mode):
                return True
            if not stat.S_ISDIR(mode):
                continue
            for attempt in request_dir.iterdir():
                if attempt.name.startswith("attempt-"):
                    mode = attempt.lstat().st_mode
                    if stat.S_ISDIR(mode) or stat.S_ISLNK(mode):
                        return True
    except OSError:
        return True
    return False


def _no_runner_attempts(stored: dict[str, Any]) -> bool:
    with suppress(ReviewInputError):
        return not _runner_may_have_attempts(_runner_directory(stored))
    return False


def _stop_unresolved(review_dir: Path, record: dict[str, Any]) -> bool:
    if record.get("stop_unconfirmed"):
        return not stop_confirmed_later(review_dir)
    if record.get("mode") == "external" and record.get("batch") is None and not stop_confirmed_later(review_dir):
        request = _request_of(review_dir)
        # owner の無い古い失敗記録は、試行が残っていても次のレビューを妨げない。
        if request.get("owner") is not None:
            return _runner_may_have_attempts(_runner_directory(request))
    return False


@dataclass(frozen=True)
class _PendingFailure:
    path: Path
    record: dict[str, Any]

    def matches(self, review_dir: Path) -> bool:
        return self.path == review_dir.resolve()


def _unresolved(reason: str, review_dir: Path, *, close_only: bool = False) -> AdmissionRejected:
    operations: list[_Operation] = []
    with suppress(*_ADMISSION_ERRORS):
        mode = _request_of(review_dir).get("mode")
        if mode == "external":
            operations.append(_operation("close", "停止の根拠を確認できる", "停止を確かめて記録を閉じる"))
        elif mode == "self" and not close_only:
            operations.append(_operation("submit", "self レビューの結果を用意できる", "結果を検証して記録する"))
    return AdmissionRejected(reason, check="unresolved", target_dir=review_dir, operations=operations)


def _admission_result(review_dir: Path, missing_reason: str, *, close_only: bool = False) -> dict[str, Any]:
    review_path = review_dir / "review.json"
    if review_path.is_symlink() or (review_path.exists() and not review_path.is_file()):
        raise AdmissionRejected(missing_reason, check="invalid_record", target_dir=review_dir)
    if not review_path.is_file():
        raise _unresolved(missing_reason, review_dir, close_only=close_only)
    try:
        return _read_object(review_path)
    except (ReviewInputError, OSError) as error:
        raise AdmissionRejected(failure_reason(error), check="invalid_record", target_dir=review_dir) from None


def _admission_request(review_dir: Path) -> dict[str, Any]:
    try:
        stored = _request_of(review_dir)
        _stored_request(stored)
    except (ReviewInputError, OSError) as error:
        raise AdmissionRejected(failure_reason(error), check="invalid_record", target_dir=review_dir) from None
    return stored


def _undecided(review_dir: Path) -> AdmissionRejected:
    return AdmissionRejected(
        "record the decisions on the completed review first",
        check="undecided",
        target_dir=review_dir,
        operations=[_operation("decide", "完了したレビューの採否を判断できる", "採否を記録する")],
    )


def _redecide(reason: str, review_dir: Path) -> AdmissionRejected:
    operations: list[_Operation] = []
    with suppress(*_ADMISSION_ERRORS):
        if decision_target(review_dir).name == "redecision.json":
            operations = redecision_guidance("stop")["next_operations"]
    return AdmissionRejected(reason, check="redecide", target_dir=review_dir, operations=operations)


def _gate_closed(reason: str, review_dir: Path, *, design: bool = False, plan: bool = False) -> AdmissionRejected:
    if plan:
        operation, effect = "implement", "実装の作業領域を作って実装へ進む"
    elif design:
        operation, effect = "spec_or_builder_review", "4 章の 4 の Spec レビューか builder check に進む"
    else:
        operation, effect = "writing-plans", "実装計画を作る"
    return AdmissionRejected(
        reason,
        check="gate_closed",
        target_dir=review_dir,
        operations=[_operation(operation, "採否の記録に従って次工程へ進める", effect)],
    )


def _admission_records(ledger: Path, pending: _PendingFailure | None) -> Iterator[tuple[Path, dict[str, Any]]]:
    for review_dir in _reviews(ledger):
        if pending is not None and pending.matches(review_dir):
            record = pending.record
        else:
            record = _admission_result(
                review_dir,
                "a review without a result exists: submit the self review, or run close after its runner stopped",
            )
        try:
            unresolved = _stop_unresolved(review_dir, record)
        except (ReviewInputError, OSError) as error:
            raise AdmissionRejected(failure_reason(error), check="invalid_record", target_dir=review_dir) from None
        if unresolved:
            raise _unresolved(STOP_UNRESOLVED, review_dir, close_only=True)
        yield review_dir, record


def _admission_decisions(review_dir: Path, *, blocking_ledger: Path | None = None) -> dict[str, Any] | None:
    try:
        return effective_decisions(review_dir)
    except (ReviewInputError, OSError) as error:
        raise AdmissionRejected(
            failure_reason(error), check="invalid_record", target_dir=review_dir, blocking_ledger=blocking_ledger
        ) from None


def plan_record_changed(record: dict[str, Any], plan_path: Path, spec_path: Path, *, prefix: str) -> bool:
    """記録した版と今の版を比べる。本文を読めない場合も記録は今の組を覆わない。"""
    try:
        return any(
            record.get(f"{prefix}{doc}_sha256") != _sha256(_read_spec(path))
            for doc, path in (("plan", plan_path), ("spec", spec_path))
        )
    except ReviewInputError, OSError:
        return True


def plan_decision_superseded(
    reviews: Sequence[Path], review_dir: Path, decisions: dict[str, Any], plan_path: Path, spec_path: Path
) -> bool:
    return (
        review_dir != reviews[-1]
        or decisions.get("unexplained_changes") is not None
        or plan_record_changed(decisions, plan_path, spec_path, prefix="reflected_")
    )


def _admission_effective(
    review_dir: Path, stored: dict[str, Any], record: dict[str, Any]
) -> tuple[str, ReviewResult | None]:
    try:
        return _effective(review_dir, stored, record)
    except (ReviewInputError, OSError) as error:
        operations: list[_Operation] = []
        if record.get("state") == "failed" and (review_dir / "repair.json").exists():
            with suppress(ReviewInputError, OSError):
                if (
                    _read_close_record(review_dir) is None
                    and _close_target(review_dir / "review.json")[0] == "broken_repair"
                ):
                    operations.append(
                        _operation(
                            "close", "壊れた repair.json を退避できる", "元の応答と結果を残して整形記録を退避する"
                        )
                    )
        raise AdmissionRejected(
            failure_reason(error), check="invalid_record", target_dir=review_dir, operations=operations
        ) from None


def next_round(
    ledger: Path, *, pending: _PendingFailure | None = None, plan: bool = False, current: ReviewRequest | None = None
) -> int:
    """何回目のレビューかを決める。stop 後の決め直しを含む実効の採否を見て、始められなければ ReviewInputError。

    失敗したレビューは数えない。
    """
    round_ = 1
    last_decided: Path | None = None
    for review_dir, record in _admission_records(ledger, pending):
        stored = _admission_request(review_dir)
        state, _result = _admission_effective(review_dir, stored, record)
        if state != "completed":
            continue
        decisions = _admission_decisions(review_dir)
        if decisions is None:
            raise _undecided(review_dir)
        next_step = decisions.get("next")
        if next_step == "stop":
            raise _redecide("the stopped review must be redecided before starting another review", review_dir)
        if next_step != "rereview":
            if (
                next_step == "implement"
                and plan
                and current is not None
                and current.paired_spec_path is not None
                and plan_decision_superseded(
                    _reviews(ledger), review_dir, decisions, Path(current.spec_path), Path(current.paired_spec_path)
                )
            ):
                round_ = 1
                last_decided = None
                continue
            raise _gate_closed("the review gate is already closed (plan)", review_dir, plan=plan)
        last_decided = review_dir
        round_ = stored["round"] + 1
    if round_ > 2:
        assert last_decided is not None
        raise _gate_closed("only one re-review is allowed", last_decided, plan=plan)
    return round_


def _new_review_dir(ledger: Path) -> Path:
    if ledger.is_symlink():
        raise ReviewInputError("the review directory must not be a symbolic link")
    ledger.mkdir(parents=True, exist_ok=True)
    last = max((index for index, _ in _indexed(ledger)), default=0)
    review_dir = ledger / f"review-{last + 1}"
    review_dir.mkdir()
    return review_dir


def _object_end(text: str, start: int) -> int:
    """開始位置の `{` に対応する `}` の次を返す。対応が取れなければ本文の終わりを返す。"""
    depth = 0
    in_string = False
    escaped = False
    index = start
    while index < len(text):
        character = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "{[":
            depth += 1
        elif character in "}]":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return len(text)


class _DuplicateKey(ValueError):
    """同じ JSON object に同じキーが複数ある。"""


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise _DuplicateKey
    return dict(pairs)


def _has_duplicate_keys(text: str) -> bool:
    """フェンス・末尾カンマを整えても残る重複キーがあるか。"""
    body, _ = _outer_fence(text)
    normalized, _ = _drop_trailing_commas(body)
    try:
        json.loads(normalized, object_pairs_hook=_unique_pairs)
    except _DuplicateKey:
        return True
    except json.JSONDecodeError:
        return False
    return False


def count_candidates(text: str) -> tuple[Literal["one", "unreadable", "ambiguous"], dict[str, object] | None]:
    """回答の object 候補を数える。読めた候補がちょうど 1 つのときだけ、その object を返す。"""
    try:
        whole: object = json.loads(text, object_pairs_hook=_unique_pairs)
    except _DuplicateKey:
        return "ambiguous", None
    except json.JSONDecodeError:
        pass
    else:
        if isinstance(whole, dict) and whole:
            return "one", cast(dict[str, object], whole)
        return "ambiguous", None
    decoder = json.JSONDecoder(object_pairs_hook=_unique_pairs)
    found: list[dict[str, object]] = []
    broken = 0
    index = 0
    while index < len(text):
        if text[index] != "{":
            index += 1
            continue
        after = index + 1
        while after < len(text) and text[after].isspace():
            after += 1
        if after >= len(text):
            # 本文の終わりで切れた候補。共有抽出と同じく、回答として採用しない
            broken += 1
            index += 1
            continue
        if text[after] not in '"}':
            index += 1
            continue
        try:
            value, end = decoder.raw_decode(text, index)
        except _DuplicateKey:
            return "ambiguous", None
        except json.JSONDecodeError:
            # 壊れた候補の内側を別の候補として数えない（末尾カンマの 1 つの回答を候補の混在にしない）
            broken += 1
            end = _object_end(text, index)
            if _has_duplicate_keys(text[index:end]):
                return "ambiguous", None
            index = max(index + 1, end)
            continue
        if isinstance(value, dict):
            found.append(cast(dict[str, object], value))
        index = end
    if not found:
        return "unreadable", None
    if len(found) > 1 or broken or not found[0]:
        return "ambiguous", None
    candidate = found[0]
    # 配列・壊れた container・途中で切れた候補を、adapter の共有抽出と同じ基準で拒否する
    try:
        shared = json_object(text)
        first = first_json_object(text)
    except Exception:
        return "ambiguous", None
    if shared != candidate or first != candidate:
        return "ambiguous", None
    return "one", candidate


def _outer_fence(text: str) -> tuple[str, bool]:
    """本文全体が 1 つのフェンスなら中身を返す。開始と終了の両方が揃っているときだけ外す。"""
    stripped = text.strip()
    for opening in ("```json", "```"):
        if not stripped.startswith(opening):
            continue
        rest = stripped[len(opening) :]
        if rest and not rest[0].isspace():
            continue
        if "\n" not in rest:
            continue
        body = rest.split("\n", 1)[1]
        without_trailing = body.rstrip()
        if not without_trailing.endswith("```"):
            continue
        if len(without_trailing) > 3 and without_trailing[-4] not in "\r\n":
            continue
        return without_trailing[:-3].rstrip("\r\n"), True
    return stripped, False


def _drop_trailing_commas(text: str) -> tuple[str, bool]:
    """文字列リテラルの外にある、直後が } か ] のカンマを除く。"""
    output: list[str] = []
    removed = False
    in_string = False
    escaped = False
    previous = ""
    for index, character in enumerate(text):
        if in_string:
            output.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character == "," and previous and previous not in "[{,:":
            after = index + 1
            while after < len(text) and text[after].isspace():
                after += 1
            if after < len(text) and text[after] in "}]":
                removed = True
                continue
        if not character.isspace():
            previous = character
        output.append(character)
    return "".join(output), removed


@dataclass(frozen=True)
class Correction:
    result: Any | None
    candidate: dict[str, object] | None
    source: dict[str, object] | None
    corrections: list[dict[str, object]]
    errors: list[dict[str, object]]
    classification: Literal["one", "unreadable", "ambiguous"]
    content_complete: bool
    bound: bool


def _correction_item(field: str, kind: str, original: object, corrected: object, ground: str) -> dict[str, object]:
    return {"field": field, "kind": kind, "original": original, "corrected": corrected, "ground": ground}


def _format_error(check: str, location: str, message: str, **values: object) -> dict[str, object]:
    return {"check": check, "location": location, "message": message, **values}


def _identical_candidates(text: str) -> dict[str, object] | None:
    """本文が同じ値の object と空白だけで構成されている場合に限る。"""
    decoder = json.JSONDecoder(object_pairs_hook=_unique_pairs)
    first: dict[str, object] | None = None
    fingerprint = ""
    count = 0
    index = 0
    while index < len(text):
        if text[index].isspace():
            index += 1
            continue
        if text[index] != "{":
            return None
        try:
            value, index = decoder.raw_decode(text, index)
        except json.JSONDecodeError, _DuplicateKey:
            return None
        candidate = cast(dict[str, object], value)
        # JSON の型も比較する（Python の比較では true と 1 が同じになる）。
        encoded = json.dumps(candidate, sort_keys=True)
        if first is None:
            first, fingerprint = candidate, encoded
        elif encoded != fingerprint:
            return None
        count += 1
    return first if count > 1 else None


def _read_correction_source(
    text: str, items: list[dict[str, object]]
) -> tuple[Literal["one", "unreadable", "ambiguous"], dict[str, object] | None]:
    try:
        value: object = json.loads(text, object_pairs_hook=_unique_pairs)
    except json.JSONDecodeError:
        body, fenced = _outer_fence(text)
        normalized, commas = _drop_trailing_commas(body)
        controls = False
        try:
            value = json.loads(normalized, object_pairs_hook=_unique_pairs)
        except json.JSONDecodeError:
            try:
                value = json.loads(normalized, strict=False, object_pairs_hook=_unique_pairs)
            except json.JSONDecodeError:
                classification, candidate = count_candidates(text)
                if classification == "ambiguous" and (identical := _identical_candidates(text)) is not None:
                    items.append(_correction_item("(root)", "duplicate_candidates", text, identical, "response"))
                    return "one", identical
                return classification, candidate
            controls = True
        if isinstance(value, dict):
            parsed = cast(dict[str, object], value)
            if fenced:
                items.append(_correction_item("(root)", "outer_fence", text, body, "response"))
            if commas:
                items.append(_correction_item("(root)", "trailing_commas", body, normalized, "response"))
            if controls:
                items.append(_correction_item("(root)", "control_characters", normalized, parsed, "response"))
    if not isinstance(value, dict):
        return "ambiguous", None
    return "one", cast(dict[str, object], value)


def _key_form(name: str) -> str:
    return re.sub(r"[^0-9a-z]", "", name.casefold())


def _enum_form(value: str) -> str:
    return re.sub(r"[\s-]+", "_", value.strip().casefold())


def _enum_value(value: object, annotation: object) -> object:
    if isinstance(value, str) and get_origin(annotation) is Literal:
        matches = [
            item for item in get_args(annotation) if isinstance(item, str) and _enum_form(item) == _enum_form(value)
        ]
        if len(matches) == 1:
            return matches[0]
    return value


def _correct_fields(
    source: dict[str, object],
    model: type[BaseModel],
    prefix: str,
    corrections: list[dict[str, object]],
    errors: list[dict[str, object]],
) -> dict[str, object]:
    candidate = source.copy()
    fields = model.model_fields
    forms = {name: _key_form(name) for name in fields}
    unknown = {key: _key_form(key) for key in source if key not in fields}
    missing = {
        name: {key for key, form in unknown.items() if form in {base, base + "s", base.removesuffix("s")}}
        for name, base in forms.items()
        if name not in source
    }
    for key, form in unknown.items():
        location = prefix + key
        value = source[key]
        present = [name for name, base in forms.items() if name in source and form == base]
        if present:
            if len(present) == 1:
                name = present[0]
                annotation = fields[name].annotation
                left = _enum_value(value, annotation)
                right = _enum_value(source[name], annotation)
                if json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True):
                    del candidate[key]
                    corrections.append(_correction_item(location, "duplicate_key", value, None, prefix + name))
                    continue
            errors.extend(
                _format_error("conflicting_key", prefix + name, f"conflicting value for key {key!r}")
                for name in present
            )
            continue
        targets = [name for name, keys in missing.items() if key in keys]
        if len(targets) == 1 and len(missing[targets[0]]) == 1:
            name = targets[0]
            candidate[name] = candidate.pop(key)
            corrections.append(_correction_item(location, "key_name", key, name, model.__name__))
        elif value is None or value in ("", [], {}):
            del candidate[key]
            corrections.append(_correction_item(location, "extra_key", value, None, f"{model.__name__}: empty value"))
    for name, field in fields.items():
        if name in candidate:
            value = candidate[name]
            normalized = _enum_value(value, field.annotation)
            if normalized != value:
                candidate[name] = normalized
                corrections.append(_correction_item(prefix + name, "enum_form", value, normalized, model.__name__))
    return candidate


def correct(text: str, kind: Kind, expected: tuple[str, str]) -> Correction:
    """原文と依頼から一意に決まる表記だけを直し、結果モデルと帰属を検査する。"""
    corrections: list[dict[str, object]] = []
    duplicate_keys = False
    try:
        classification, source = _read_correction_source(text, corrections)
        if source is not None:
            # パースできても、非有限の数や対にならないサロゲートは JSON の記録に保存できない。
            json.dumps(source, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except _DuplicateKey:
        duplicate_keys = True
        classification, source = "ambiguous", None
    except ValueError, RecursionError:
        classification, source = "unreadable", None
    if source is None:
        check = f"{classification}_response"
        if duplicate_keys:
            message = "the response contains duplicate JSON keys"
        elif classification == "ambiguous":
            message = "the response does not identify a single unambiguous JSON object"
        else:
            message = "the response does not contain a readable JSON object"
        return Correction(
            None, None, None, [], [_format_error(check, "response", message)], classification, False, False
        )

    errors: list[dict[str, object]] = []
    model: type[BaseModel] = kind.result
    candidate = _correct_fields(source, model, "", corrections, errors)
    entries = candidate.get(kind.counted)
    if isinstance(entries, list):
        item_model: type[BaseModel] = get_args(model.model_fields[kind.counted].annotation)[0]
        candidate[kind.counted] = [
            _correct_fields(
                cast(dict[str, object], entry), item_model, f"{kind.counted}.{index}.", corrections, errors
            )
            if isinstance(entry, dict)
            else entry
            for index, entry in enumerate(cast(list[object], entries))
        ]
    if "incomplete" not in candidate and candidate.get("status") == "completed":
        candidate["incomplete"] = []
        corrections.append(_correction_item("incomplete", "missing_incomplete", None, [], "completed status"))

    id_fields = ("review_id", "spec_sha256")
    bound = not any(error["location"] in id_fields for error in errors)
    content_complete = not errors
    for name, wanted in zip(id_fields, expected, strict=True):
        value = candidate.get(name)
        if isinstance(value, str) and value.strip().strip("\"'`").casefold() == wanted.casefold():
            if value != wanted:
                candidate[name] = wanted
                corrections.append(_correction_item(name, "id_form", value, wanted, "request.json"))
        else:
            bound = False
            errors.append(
                _format_error("request_match", name, REQUEST_MISMATCH, expected=wanted, actual=value)
                if isinstance(value, str)
                else _format_error("request_match", name, REQUEST_MISMATCH, expected=wanted)
            )

    result: Any = None
    try:
        result = model.model_validate(candidate)
    except ValidationError as error:
        for detail in error.errors(include_url=False, include_input=False):
            loc = detail["loc"]
            location = ".".join(str(part) for part in loc) or "(root)"
            errors.append(_format_error(detail["type"], location, detail["msg"]))
            # 帰属は別に照合する。表記を補正しても許容外の enum は、担当が判断し直す必要がある。
            if loc not in {("review_id",), ("spec_sha256",)}:
                content_complete = False
    return Correction(
        result if not errors else None, candidate, source, corrections, errors, "one", content_complete, bound
    )


def _read_regular(path: Path, limit: int) -> bytes | None:
    """symlink でない通常ファイルを上限付きで読む。読めなければ None。"""
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return None
        return path.read_bytes()
    except OSError:
        return None


def _real_directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def save_response(review_dir: Path, text: str) -> tuple[dict[str, object] | None, str | None, list[str]]:
    """回答の本文を response.txt に新規作成で保存する。既存のファイルは上書きしない。"""
    data = text.encode("utf-8")
    if len(data) > RESPONSE_LIMIT:
        return {"path": None, "sha256": _sha256(data), "bytes": len(data)}, "response_too_large", []
    if not _real_directory(review_dir.parent) or not _real_directory(review_dir):
        return None, "response_unsaved", []
    target = review_dir / "response.txt"
    temporary = review_dir / f".response-{uuid.uuid4().hex}.tmp"
    descriptor = -1
    linked = False
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = -1
        os.link(temporary, target)
        linked = True
        os.unlink(temporary)
    except OSError:
        if descriptor >= 0:
            os.close(descriptor)
        leftover = [str(temporary)] if temporary.exists() or temporary.is_symlink() else []
        if linked:
            # 公開後の後片付けだけが失敗した。保存自体は成功している
            return {"path": str(target), "sha256": _sha256(data), "bytes": len(data)}, None, leftover
        return None, "response_unsaved", leftover
    return {"path": str(target), "sha256": _sha256(data), "bytes": len(data)}, None, []


def _summary(
    review_dir: Path,
    record: dict[str, Any],
    kind: Kind = SPEC_REVIEW,
    *,
    state: str | None = None,
    result: Any | None = None,
    reasons: list[str] | None = None,
    repaired: bool = False,
    result_path: Path | None = None,
) -> dict[str, Any]:
    effective_result = record["result"] if result is None else result
    request: dict[str, Any] = _read(review_dir / "request.json")
    scalars = {name: effective_result[name] if effective_result is not None else None for name in kind.scalars}
    response = cast(dict[str, Any] | None, record.get("response"))
    return {
        "state": record["state"] if state is None else state,
        "reasons": record["reasons"] if reasons is None else reasons,
        "review_dir": str(review_dir),
        "review_id": request["review_id"],
        "spec_sha256": request["spec_sha256"],
        "round": request["round"],
        **scalars,
        kind.counted: len(effective_result[kind.counted]) if effective_result is not None else None,
        "mode": record["mode"],
        "requested_agent": record["requested_agent"],
        "actual_agent": record["actual_agent"],
        "identity": record["identity"],
        "elapsed_seconds": record["elapsed_seconds"],
        "outside_changes": record["outside_changes"],
        "unprotected_changes": record["unprotected_changes"],
        "recovery": record.get("recovery"),
        "failure": record.get("failure"),
        "correction": record.get("correction"),
        "rejection": record.get("rejection"),
        "diagnostics": record.get("diagnostics"),
        "diagnostic_error": record.get("diagnostic_error"),
        "response_path": response.get("path") if response is not None else None,
        "retry_of": request.get("retry_of"),
        "rerequest_of": request.get("rerequest_of"),
        "assignment_change": request.get("assignment_change"),
        "repaired": repaired or bool(record.get("repaired", False)),
        "result_path": str(result_path if result_path is not None else review_dir / "review.json"),
    }


# --- review・submit -----------------------------------------------------------------------------------------------


def _check_repository(repository: Path, revision: str) -> None:
    try:
        current: str = implement.head(repository)
    except subprocess.SubprocessError, OSError:
        raise ReviewInputError("repository is not a readable git checkout") from None
    if current != revision:
        raise AdmissionRejected(
            "revision must be the current HEAD of repository",
            check="request",
            operations=[
                _operation("isolate", "採用した SHA が分かっている", "checkout の HEAD と依頼の revision を照合する")
            ],
        )


def _request_chain(review_dir: Path) -> Iterator[dict[str, Any]]:
    """復旧元を同じ ledger 内でたどる。読めない記録を飛ばして再依頼を許可しない。"""
    ledger = review_dir.parent.resolve()
    seen: set[str] = set()
    pending = [review_dir]
    while pending:
        current = pending.pop()
        if current.name in seen:
            continue
        if REVIEW_DIR.fullmatch(current.name) is None or current.parent.resolve() != ledger:
            raise ReviewInputError("the review recovery chain must stay within its ledger")
        stored = _request_of(current)
        seen.add(current.name)
        yield stored
        for key in ("retry_of", "rerequest_of", "resubmit_of", "continue_from"):
            link = stored.get(key)
            if link is None:
                continue
            if not isinstance(link, str) or "\x00" in link:
                raise ReviewInputError("the review recovery chain is not readable")
            parent = Path(link)
            if key != "continue_from" or not parent.is_absolute():
                if REVIEW_DIR.fullmatch(link) is None:
                    raise ReviewInputError("the review recovery chain must stay within its ledger")
                parent = ledger / parent
            index = REVIEW_DIR.fullmatch(parent.name)
            if index is None or parent.parent.resolve() != ledger:
                raise ReviewInputError("the review recovery chain must stay within its ledger")
            if int(index[1]) >= int(current.name.removeprefix("review-")):
                raise ReviewInputError("the review recovery chain must point to earlier reviews")
            pending.append(parent)


def _rerequest_history(review_dir: Path) -> Literal["unused", "used", "unknown"]:
    """使用済みの記録があっても、連鎖の末尾まで読めなければ照合できない。"""
    try:
        used = False
        for stored in _request_chain(review_dir):
            _stored_request(stored)
            used |= stored.get("rerequest_of") is not None
    except ReviewInputError, OSError:
        return "unknown"
    return "used" if used else "unused"


def _format_retry_available(review_dir: Path, stored: dict[str, Any]) -> bool:
    """同じ依頼・版の依頼し直しでは、消費済みの形式の再試行枠を復活させない。"""
    try:
        request = _stored_request(stored)
        while stored.get("retry_of") is None:
            link = stored.get("resubmit_of")
            if link is None:
                return True
            if not isinstance(link, str) or REVIEW_DIR.fullmatch(link) is None:
                return False
            parent = review_dir.with_name(link)
            if int(link.removeprefix("review-")) >= int(review_dir.name.removeprefix("review-")):
                return False
            previous = _request_of(parent)
            if (
                previous.get("spec_sha256") != stored.get("spec_sha256")
                or previous.get("round") != stored.get("round")
                or previous.get("assignment") != stored.get("assignment")
                or not _same_request_values(_stored_request(previous), request)
                or _read_close_record(parent) is not None
            ):
                # 閉じた後の依頼は従来どおり別扱い。依頼し直しの件数には数える。
                return True
            review_dir, stored = parent, previous
    except ReviewInputError, OSError, ValueError:
        pass
    return False


def _format_reasons(intake: Correction) -> list[str]:
    if intake.classification != "one":
        return [f"{intake.classification}_response"]
    locations = {str(error["location"]) for error in intake.errors if error["check"] != "request_match"}
    reasons = [f"invalid_result: {', '.join(sorted(locations))}"] if locations else []
    if any(error["check"] == "request_match" for error in intake.errors):
        reasons.append(REQUEST_MISMATCH)
    return reasons


def _rerequest_option() -> dict[str, str]:
    return {
        "operation": "rerequest",
        "when": "同じ依頼・担当で、rerequest を使っていない",
        "effect": "現在の Spec で依頼し直す",
    }


def _retry_option() -> dict[str, str]:
    return {
        "operation": "retry",
        "when": "Spec と HEAD が依頼のままで、retry を使っていない",
        "effect": "同じ担当に再依頼する",
    }


def _format_rejection(
    kind: _ReviewFamily,
    review_dir: Path,
    stored: dict[str, Any],
    record: dict[str, Any],
    errors: list[dict[str, object]],
) -> dict[str, object]:
    operations: list[_Operation] = []
    if record.get("recovery") == "retryable":
        if _format_retry_available(review_dir, stored):
            operations.append(_retry_option())
        else:
            operations.extend(
                _format_exhausted_options(
                    kind, review_dir, stored, record, pending=_PendingFailure(review_dir.resolve(), record)
                )
            )
    elif record.get("recovery") == "rerequestable":
        operations.append(_rerequest_option())
    response = _object_or_empty(record.get("response"))
    preserved: list[dict[str, object]] = []
    if response.get("path") is not None:
        preserved.append({"kind": "response", "path": response["path"], "sha256": response["sha256"]})
    return {
        "scope": "recovery_required",
        "target": {
            "review_dir": str(review_dir),
            **{key: stored[key] for key in ("review_id", "spec_sha256", "round")},
        },
        "errors": errors,
        "preserved": preserved,
        "next_operations": operations,
    }


def _accepted_correction(response: dict[str, object], items: list[dict[str, object]]) -> dict[str, object]:
    return {
        "response": {"path": response["path"], "sha256": response["sha256"]},
        "items": items,
        "checks": [
            {"check": "result_model", "passed": True},
            {"check": "request_match", "passed": True},
        ],
    }


def start(
    kind: Kind,
    config: Config,
    request: ReviewRequest,
    runner_dir: Path | None,
    *,
    admit: Callable[[Path, Assignment], tuple[int, dict[str, Any] | None]],
    compose: Callable[[str, int, str, str], str],
    plan_review_dir: Path | None = None,
    retry_of: str | None = None,
    retry_mode: RetryMode | None = None,
    rerequest_of: str | None = None,
    resubmit_of: Callable[[Assignment, int], Path | None] | None = None,
    continue_from: Path | None = None,
    assignment_change: dict[str, Any] | None = None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    """記録を作る前の検査をすべて済ませてから、写しと依頼文を記録する。self なら依頼文のパスを返す。

    admit は始められるかを決め（拒否は ReviewInputError）、回数と担当の変更を返す。
    retry・rerequest の場合は引数の assignment_change で元の記録を引き継ぐ。
    resubmit_of は通常の review を受け付けた後、選んだ担当と回で依頼し直しの元を求める。
    compose は (review_id, 回数, 対象文書の写し, 写しの SHA-256) から依頼文を作る。
    """
    if (request.paired_spec_path is not None) != kind.paired:
        raise ReviewInputError("the request does not match the review kind")
    selected: Config = implement.project(config, kind.role, writes=False)
    if kind.text_response:
        selected = selected.model_copy(deep=True)
        selected.roles[kind.role] = selected.roles[kind.role].model_copy(update={"result_shape": "text"})
    assignment = assignment_of(selected, kind)
    is_self = assignment.agents == ["self"]
    if continue_from is not None:
        continue_from = _check_continue_from(kind, continue_from, request, assignment)
    spec_path = Path(request.spec_path)
    try:
        spec_bytes = read_document(request)
    except OSError as error:
        raise ReviewInputError(type(error).__name__) from None
    spec_sha256 = _sha256(spec_bytes)
    repository = Path(request.repository)
    _check_repository(repository, request.revision)
    ledger = plan_review_dir / f"reconfirm-{_stage_name(kind)}" if plan_review_dir else ledger_dir(spec_path, kind)
    round_, admitted_change = admit(spec_path, assignment)
    change = assignment_change if assignment_change is not None else admitted_change
    source = resubmit_of(assignment, round_) if resubmit_of is not None and continue_from is None else None
    if not is_self:
        if runner_dir is None:
            raise ReviewInputError("an external review needs --runner-dir")
        runner_dir = runner_dir.absolute()
        if runner_dir.exists() or runner_dir.is_symlink():
            raise ReviewInputError("runner directory must be new")
        require_auditable_checkouts(repository)
    review_id = uuid.uuid4().hex
    prompt = compose(review_id, round_, spec_bytes.decode("utf-8"), spec_sha256)
    owner = None if is_self else liveness.current_stamp().model_dump(mode="json")
    review_dir = _new_review_dir(ledger)
    created_at = _now()
    stored = {
        "request": request.model_dump(mode="json", exclude_none=True),
        **({"plan_review_dir": str(plan_review_dir)} if plan_review_dir is not None else {}),
        "review_id": review_id,
        "round": round_,
        "retry_of": retry_of,
        "retry_mode": retry_mode,
        "rerequest_of": rerequest_of,
        "resubmit_of": source.name if source is not None else None,
        "continue_from": str(continue_from) if continue_from is not None else None,
        "spec_sha256": spec_sha256,
        "created_at": created_at,
        "assignment": assignment.model_dump(mode="json"),
        "assignment_change": change,
        "mode": "self" if is_self else "external",
        "owner": owner,
        "runner_dir": str(runner_dir) if runner_dir is not None and not is_self else None,
    }
    _write_new(review_dir / "request.json", stored)
    (review_dir / kind.copy_name).write_bytes(spec_bytes)
    (review_dir / "prompt.txt").write_bytes(prompt.encode("utf-8"))
    if is_self:
        return {
            "state": "self",
            "review_dir": str(review_dir),
            "prompt_path": str(review_dir / "prompt.txt"),
            "review_id": review_id,
            "spec_sha256": spec_sha256,
            "round": round_,
            "assignment_change": change,
        }
    assert runner_dir is not None
    expected = (review_id, spec_sha256)

    def matches(payload: object) -> bool:
        try:
            result = kind.result.model_validate(payload)
        except ValidationError:
            return False
        return (result.review_id, result.spec_sha256) == expected

    # ここからは記録がある。どの失敗も review.json に残し、結果の無い記録を残さない
    try:
        batch = run_workflow(
            selected,
            WORKFLOW,
            prompt,
            repository,
            revision=request.revision,
            concurrency=1,
            output_dir=runner_dir,
            adapter_loader=adapter_loader,
            payload_check=None if kind.text_response else matches,
        )
    except Exception as error:
        record = _record(
            "external",
            reasons=[f"the runner did not finish: {failure_reason(error)}"],
            elapsed_seconds=_elapsed(created_at),
        )
        return _write_result(review_dir, stored, record, kind) or _summary(review_dir, record, kind)
    outcome = batch.results[0] if len(batch.results) == 1 else None
    response: dict[str, object] | None = None
    intake: Correction | None = None
    items: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []
    format_reasons: list[str] = []
    response_reason: str | None = None
    if kind.text_response and outcome is not None and outcome.state == "success" and outcome.attempts:
        attempt = outcome.attempts[-1]
        payload: object = attempt.payload
        if isinstance(payload, dict):
            text = json.dumps(payload, ensure_ascii=False)
            items.append(_correction_item("(root)", "structured_payload", payload, text, "runner payload"))
        else:
            text = payload if isinstance(payload, str) else None
        if text is None:
            message = "the text response is missing"
            format_reasons = [f"invalid_result: {message}"]
            errors = [_format_error("invalid_result", "response", message)]
        else:
            response, response_reason, _leftover = save_response(review_dir, text)
            if response_reason == "response_too_large":
                assert response is not None
                format_reasons = [response_reason]
                errors = [
                    _format_error(
                        response_reason,
                        "response",
                        "the response exceeds the byte limit",
                        expected=RESPONSE_LIMIT,
                        actual=response["bytes"],
                    )
                ]
                response_reason = None
            elif response is not None:
                response["agent_id"] = attempt.agent_id
                intake = correct(text, kind, expected)
                items.extend(intake.corrections)
                format_reasons = _format_reasons(intake)
                errors = intake.errors
    other_reasons, result, observed_sha256 = assess(batch, request, expected, kind, intake=intake)
    if plan_review_dir is not None:
        try:
            check_reconfirm_plan_version(reconfirm_plan(plan_review_dir))
        except OSError, ValueError, KeyError, TypeError:
            other_reasons.append("the prepared Plan version could not be confirmed")
    if response_reason is not None:
        other_reasons.insert(0, response_reason)
    attempts = [attempt for item in batch.results for attempt in item.attempts]
    # 採用できる結果には影響させず、復旧に回す前に fallback の前の試行も確かめる。
    if format_reasons or other_reasons == [SPEC_CHANGED]:
        if any(attempt.sensitive_paths for attempt in attempts):
            other_reasons.append("sensitive_paths: attempts have outputs that may contain sensitive data")
        denied = sorted({name for attempt in attempts for name in attempt.denied_tools})
        if denied:
            other_reasons.append(f"denied_tools: {', '.join(denied)}")
        other_reasons.extend(
            f"awaiting: {attempt.agent_id}: {attempt.state}"
            for attempt in attempts
            if attempt.state in _AWAITING_STATES
        )
    recovery: str | None = None
    if format_reasons and not other_reasons:
        recovery = "retryable"
    elif other_reasons == [SPEC_CHANGED] and _rerequest_history(review_dir) == "unused":
        recovery = "rerequestable"
    reasons = format_reasons + other_reasons
    state = "failed" if reasons else "completed"
    correction = None
    if not reasons and response is not None and items:
        correction = _accepted_correction(response, items)
    diagnostic_items, diagnostic_error = (
        _diagnose(selected, batch, runner_dir) if _needs_diagnostics(state, batch) else ([], None)
    )
    batch_data = batch.model_dump(mode="json")
    if kind.text_response:
        for item in batch_data["results"]:
            for attempt in item["attempts"]:
                attempt["payload"] = None
    candidate = intake.candidate if intake is not None else result.model_dump() if result is not None else None
    reported, truncated = _reported_incomplete(candidate, expected) if INCOMPLETE in reasons else (None, 0)
    record = _record(
        "external",
        reasons=reasons,
        elapsed_seconds=batch.elapsed_seconds,
        reported_incomplete=reported,
        reported_incomplete_truncated=truncated,
        requested_agent=outcome.requested_agent if outcome is not None else None,
        actual_agent=outcome.actual_agent if outcome is not None else None,
        identity=attempts[-1].identity.model_dump(mode="json") if attempts else None,
        attempts=[
            {
                "agent_id": attempt.agent_id,
                "state": attempt.state,
                "elapsed_seconds": attempt.elapsed_seconds,
                "stop_confirmed": attempt.stop_confirmed,
                "exit_code": attempt.exit_code,
                "work_dir": str(attempt.work_dir) if attempt.work_dir is not None else None,
            }
            for attempt in attempts
        ],
        stop_unconfirmed=[attempt.agent_id for attempt in attempts if not attempt.stop_confirmed],
        outside_changes=batch.outside_changes,
        unprotected_changes=batch.unprotected_changes,
        result=result.model_dump(mode="json") if result is not None and not reasons else None,
        batch=batch_data,
        response=response,
        recovery=recovery,
        correction=correction,
        diagnostics=diagnostic_items,
        diagnostic_error=diagnostic_error,
    )
    if plan_review_dir is not None and recovery == "rerequestable":
        record["observed_spec_sha256"] = observed_sha256
    if format_reasons:
        record["format"] = {
            "content_complete": intake is not None and intake.content_complete,
            "bound": intake is not None and intake.bound,
        }
        rejection = _format_rejection(
            kind,
            review_dir,
            stored,
            record,
            errors + [_format_error("review", "(root)", reason) for reason in other_reasons],
        )
        if recovery == "retryable" and retry_of is not None:
            rejection["history"] = _retry_history(review_dir, retry_of, record)
        record["rejection"] = rejection
    return _write_result(review_dir, stored, record, kind) or _summary(review_dir, record, kind)


def _same_round_format_failure(
    ledger: Path,
    round_: int,
    assignment: Assignment,
    spec_sha256: str,
    request: ReviewRequest,
    *,
    pending: _PendingFailure | None = None,
) -> tuple[Path, dict[str, Any]] | None:
    """同じ回・担当・版・依頼が続く間に、通常の review を妨げる形式の失敗を探す。

    最後が形式の失敗か、まだ retry していない形式の失敗が残れば拒否する。
    すべて retry 済みでも、最後の失敗が形式の門の例外の安全条件を満たさなければ拒否する。
    """
    retry_sources: set[str] = set()
    latest: tuple[Path, dict[str, Any], dict[str, Any]] | None = None
    spent_retry = False
    wanted = assignment.model_dump(mode="json")
    for review_dir in reversed(_reviews(ledger)):
        stored = _admission_request(review_dir)
        if (
            stored.get("spec_sha256") != spec_sha256
            or not _matches_request(stored, request, wanted, round_)
            or _stored_request(stored).repository != request.repository
        ):
            break
        record = pending.record if pending is not None and pending.matches(review_dir) else _result_record(review_dir)
        if record.get("state") == "failed" and record.get("recovery") in {"repairable", "retryable"}:
            if review_dir.name not in retry_sources:
                return review_dir, stored
            spent_retry = True
        if latest is None:
            latest = review_dir, stored, record
        retry_of = stored.get("retry_of")
        if isinstance(retry_of, str):
            retry_sources.add(retry_of)
    if spent_retry:
        assert latest is not None
        review_dir, stored, record = latest
        if record.get("state") != "failed" or not _resubmit_safe(stored, record, review_dir=review_dir):
            raise _resubmit_unsafe(review_dir)
    return None


def _same_request_values(left: ReviewRequest, right: ReviewRequest) -> bool:
    """2 つの依頼の値が同じか。repository は isolate で差し替わるので比べない。"""
    return (
        left.spec_path == right.spec_path
        and left.paired_spec_path == right.paired_spec_path
        and left.revision == right.revision
        and left.issue == right.issue
        and left.context == right.context
    )


def _matches_request(stored: dict[str, Any], request: ReviewRequest, assignment: dict[str, Any], round_: int) -> bool:
    return (
        stored.get("round") == round_
        and stored.get("assignment") == assignment
        and _same_request_values(_stored_request(stored), request)
    )


def _resubmit_source(
    kind: _ReviewFamily,
    request: ReviewRequest,
    assignment: Assignment,
    *,
    round_: int,
    pending: _PendingFailure | None = None,
    ledger: Path | None = None,
) -> Path | None:
    if ledger is None:
        ledger = ledger_dir(Path(request.spec_path), kind)
    wanted = assignment.model_dump(mode="json")
    for review_dir in reversed(_reviews(ledger)):
        stored = _admission_request(review_dir)
        if _matches_request(stored, request, wanted, round_):
            record = (
                pending.record if pending is not None and pending.matches(review_dir) else _result_record(review_dir)
            )
            return review_dir if record.get("state") == "failed" else None
    return None


def _resubmit_count(ledger: Path, round_: int, assignment: Assignment, request: ReviewRequest) -> int:
    wanted = assignment.model_dump(mode="json")
    requests = (_admission_request(path) for path in _reviews(ledger))
    return sum(
        stored.get("resubmit_of") is not None and _matches_request(stored, request, wanted, round_)
        for stored in requests
    )


def _resubmit_unsafe(
    review_dir: Path, reason: str = "the previous attempts do not qualify for review recovery"
) -> AdmissionRejected:
    return AdmissionRejected(reason, check="resubmit_unsafe", target_dir=review_dir)


def _reject_rerequest_history(review_dir: Path) -> AdmissionRejected:
    return AdmissionRejected(
        "the review recovery chain is not readable",
        check="rerequest_history",
        target_dir=review_dir,
        operations=[
            _operation(
                "inspect_history",
                "同じ ledger の request.json を読み直せる",
                "retry_of・rerequest_of・resubmit_of・continue_from をたどって依頼の履歴を照合する",
            )
        ],
    )


def _rerequest_pending(source: Path, record: dict[str, Any]) -> bool:
    """履歴を照合できたときだけ、未使用の rerequest を残す。"""
    rerequestable = record.get("recovery") == "rerequestable"
    if not rerequestable and SPEC_CHANGED not in record.get("reasons", []):
        return False
    history = _rerequest_history(source)
    if history == "unknown":
        raise _reject_rerequest_history(source)
    return rerequestable and history == "unused"


def _spec_composer(request: ReviewRequest) -> Composer:
    def compose(review_id: str, round_: int, spec_text: str, spec_sha256: str) -> str:
        ledger = ledger_dir(Path(request.spec_path))
        return compose_prompt(
            request,
            review_id=review_id,
            round_=round_,
            spec_text=spec_text,
            spec_sha256=spec_sha256,
            previous=_previous(ledger, spec_text.encode("utf-8")) if round_ > 1 else None,
        )

    return compose


def _assignment_rejected(
    reason: str, review_dir: Path | None = None, *, allow_reason: bool = False
) -> AdmissionRejected:
    operations = [_operation("fix_input", "司令塔の指定の写し違いを確認した", "元の担当の指定に合わせて依頼を直す")]
    if allow_reason:
        operations.append(
            _operation(
                "review",
                "利用者がこの run の 2 回目に別の担当を指定した",
                "--assignment-change-reason を付けて依頼する",
            )
        )
    return AdmissionRejected(reason, check="assignment_change", target_dir=review_dir, operations=operations)


def assignment_change(
    previous: dict[str, Any], current: Assignment, reason: str | None, *, review_dir: Path
) -> dict[str, Any] | None:
    """2 回目の担当が変わる場合は、利用者の指定による変更とその理由を記録する。"""
    if previous == current.model_dump(mode="json"):
        if reason is not None:
            raise _assignment_rejected("the assignment did not change", review_dir)
        return None
    if reason is None:
        raise _assignment_rejected(
            "a re-review must use the same assignment as the first review; "
            "pass --assignment-change-reason when the user named another agent",
            review_dir,
            allow_reason=previous.get("agents") != current.agents,
        )
    if previous.get("agents") == current.agents:
        raise _assignment_rejected("only the agent the user named may change", review_dir)
    if not reason.strip() or "\x00" in reason:
        raise _assignment_rejected(
            "the assignment change reason must be nonblank text without NUL", review_dir, allow_reason=True
        )
    return {"from": previous, "reason": reason}


def _require_before_spec_review(spec_path: Path) -> None:
    ledger = ledger_dir(spec_path)
    if ledger.exists():
        reviews: list[Path] = []
        if not ledger.is_symlink():
            with suppress(OSError):
                reviews = _reviews(ledger)
        raise AdmissionRejected(
            "the Spec review has already started: the design review comes before it",
            check="design_after_spec",
            target_dir=reviews[-1] if reviews else None,
            blocking_ledger=ledger,
            operations=[
                _operation(
                    "spec_review",
                    "Spec レビューが既に始まっている",
                    "設計レビューを行わないことを決定記録に書き、Spec レビューの手順へ進む",
                )
            ],
        )


def _admit_design(
    spec_path: Path, assignment: Assignment, change_reason: str | None, *, pending: _PendingFailure | None = None
) -> tuple[int, dict[str, Any] | None]:
    _require_before_spec_review(spec_path)
    ledger = spec_path.parent / f"{spec_path.stem}{DESIGN_REVIEW_SUFFIX}"
    last_decided: tuple[Path, dict[str, Any], dict[str, Any]] | None = None
    for review_dir, record in _admission_records(ledger, pending):
        stored = _admission_request(review_dir)
        if record["state"] != "completed":
            continue
        decisions = _admission_decisions(review_dir)
        if decisions is None:
            raise _undecided(review_dir)
        last_decided = review_dir, decisions, stored
    if last_decided is None:
        if change_reason is not None:
            raise _assignment_rejected("--assignment-change-reason is only for a re-review")
        return 1, None
    review_dir, decisions, stored_request = last_decided
    if decisions.get("next") == "stop":
        raise _redecide("the stopped review must be redecided before starting a recheck", review_dir)
    if int(stored_request["round"]) >= 2:
        raise _gate_closed("the design review is already done: only one recheck is allowed", review_dir, design=True)
    if not decisions.get("recheck", False):
        raise _gate_closed("the design review is already done: no recheck is needed", review_dir, design=True)
    return 2, assignment_change(stored_request["assignment"], assignment, change_reason, review_dir=review_dir)


def _review_admission(
    kind: _ReviewFamily,
    request: ReviewRequest,
    assignment: Assignment,
    change_reason: str | None,
    *,
    pending: _PendingFailure | None = None,
    new_context: bool = False,
    reconfirm_ledger: Path | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """起動と案内で同じ門を検査する。案内では書き込み前の失敗を ledger に重ねて読む。"""
    spec_path = Path(request.spec_path)
    ledger = ledger_dir(spec_path, kind)
    current_sha256 = _sha256(read_document(request))
    if reconfirm_ledger is not None:
        ledger = reconfirm_ledger
        round_, change = 1, None
    elif kind.suffix == DESIGN_REVIEW_SUFFIX:
        round_, change = _admit_design(spec_path, assignment, change_reason, pending=pending)
    else:
        if (
            kind.suffix == SPEC_REVIEW.suffix
            and not _reviews(ledger)
            and (blocking_design_review := _blocking_design_review(spec_path)) is not None
        ):
            raise AdmissionRejected(
                "the design review gate is not resolved: the last design review has no decisions, "
                "a recheck is pending, or the stopped review is not redecided",
                check="design_gate",
                target_dir=blocking_design_review,
                blocking_ledger=ledger_dir(spec_path, _DESIGN_FAMILY),
                operations=[
                    _operation(
                        "design_review",
                        "設計レビューの記録から未解決の状態を確認した",
                        "設計レビューの手順に戻り close・submit・decide・決め直し・再確認の該当操作を行う",
                    )
                ],
            )
        if kind.suffix == PLAN_REVIEW_SUFFIX:
            round_ = next_round(ledger, pending=pending, plan=True, current=request)
        else:
            round_ = next_round(ledger, pending=pending)
        change = None
        if round_ > 1:
            previous = _last_decided(ledger)
            change = assignment_change(
                _request_of(previous)["assignment"], assignment, change_reason, review_dir=previous
            )
        elif change_reason is not None:
            raise _assignment_rejected("--assignment-change-reason is only for a re-review")
    # 案内では、まだ具体的な値がない新しい context を仮定する。実行時は実際の値で照合する。
    reviews = _reviews(ledger) if new_context else []
    if new_context and pending is not None and reviews and pending.matches(reviews[-1]):
        return round_, change
    source = _resubmit_source(kind, request, assignment, pending=pending, round_=round_, ledger=ledger)
    if source is not None:
        stored = _admission_request(source)
        record = pending.record if pending is not None and pending.matches(source) else _result_record(source)
        if not _resubmit_safe(stored, record, review_dir=source, check_all_blockers=False):
            raise _resubmit_unsafe(source)
        if _rerequest_pending(source, record):
            # pending を使う案内側では同じ門を検査するだけ。ここから再び案内を求めない。
            operations: list[_Operation] = []
            if pending is None and not _later_reviews(ledger, source):
                with suppress(*_ADMISSION_ERRORS):
                    _require_format_recovery_safe(source, record)
                    if stored.get("mode") == "external":
                        operations = [_rerequest_option()]
            raise AdmissionRejected(
                "the last review failed only because the Spec changed during it; use rerequest",
                check="use_rerequest",
                target_dir=source,
                operations=operations,
            )
    format_failure = _same_round_format_failure(ledger, round_, assignment, current_sha256, request, pending=pending)
    if format_failure is not None:
        target, stored = format_failure
        operations = []
        if pending is None:
            with suppress(*_ADMISSION_ERRORS):
                operations = _operation_options(kind, target, stored, _result_record(target))
        if not _format_retry_available(target, stored):
            raise AdmissionRejected(
                "this round still has a format-only failure and retry has already been used",
                check="format_exhausted",
                target_dir=target,
                operations=[op for op in operations if op["operation"] in {"repair", "review_continue"}],
            )
        raise AdmissionRejected(
            "this round already has a format-only failure of the same assignment; use retry",
            check="use_retry",
            target_dir=target,
            operations=operations,
        )
    if source is not None and _resubmit_count(ledger, round_, assignment, request) >= RESUBMIT_LIMIT:
        operations = []
        if pending is None:
            with suppress(*_ADMISSION_ERRORS):
                guidance = failure_guidance(source, _result_record(source), kind)
                if guidance is not None:
                    operations = [op for op in guidance["next_operations"] if op["operation"] == "review_continue"]
        raise AdmissionRejected(
            "the same request was already resubmitted twice after failures; "
            "change the request (for example review --continue-from) instead",
            check="resubmit_limit",
            target_dir=source,
            operations=operations,
        )
    return round_, change


def _runner_removed(stored: dict[str, Any]) -> bool:
    try:
        _runner_directory(stored).lstat()
    except FileNotFoundError:
        return True
    except ReviewInputError, OSError:
        pass
    return False


def _check_continue_from(kind: Kind, source: Path, request: ReviewRequest, assignment: Assignment) -> Path:
    source = source.absolute()
    stored: dict[str, Any] = {}
    record: dict[str, Any] = {}
    with suppress(ReviewInputError, OSError):
        stored = _request_of(source)
    with suppress(ReviewInputError, OSError):
        record = _result_record(source)

    latest: Path | None = None
    operations: list[_Operation] = []
    with suppress(*_ADMISSION_ERRORS):
        previous_spec = Path(_stored_request(stored).spec_path)
        if REVIEW_DIR.fullmatch(source.name):
            source_ledger = source.parent.resolve()
            for family in (SPEC_REVIEW, _DESIGN_FAMILY, _PLAN_FAMILY):
                ledger = ledger_dir(previous_spec, family)
                if ledger.is_symlink() or source_ledger != ledger.resolve():
                    continue
                if family.suffix == kind.suffix and previous_spec.resolve() == Path(request.spec_path).resolve():
                    reviews = _reviews(ledger)
                    if reviews and (resolved := reviews[-1].resolve()) == source.resolve():
                        latest = resolved
                guidance = failure_guidance(source, record, family)
                if guidance is not None:
                    operations = guidance["next_operations"]
                elif record.get("recovery") in {"repairable", "retryable"}:
                    operations = _format_continue_options(kind, source, stored)
                break

    mode = stored.get("mode")
    changed_context = False
    with suppress(ReviewInputError, OSError):
        changed_context = all(_stored_request(item).context != request.context for item in _request_chain(source))
    conditions = [
        (latest is not None, "continue_from", "the source must be the latest review of the same kind and Spec"),
        (
            record.get("state") == "failed" and any(option["operation"] == "review_continue" for option in operations),
            "review.json",
            "the current failure must allow review_continue and have no available format recovery",
        ),
        (
            mode == "self"
            or (record.get("batch") is not None and not record.get("stop_unconfirmed"))
            or stop_confirmed_later(source),
            "stop_confirmed",
            "the source must be a self review or have a confirmed stop",
        ),
        (
            stored.get("assignment") == assignment.model_dump(mode="json"),
            "assignment",
            "the assignment must match the source review",
        ),
        (
            mode == "self" or (mode == "external" and _runner_removed(stored)),
            "runner_dir",
            "the runner directory must no longer exist after cleanup",
        ),
        (
            changed_context,
            "request.context",
            "context must differ from every request in the readable recovery chain",
        ),
    ]
    errors = [
        _format_error("continue_from", location, message) for passed, location, message in conditions if not passed
    ]
    if errors:
        error = _CandidateError("cannot continue from this review", errors)
        rejected = _operation_rejection(
            kind, latest, "review_continue", error, current_operations=operations if latest is not None else []
        )
        rejected.rejection["target"].update(_admission_target(kind, "review", request, source_dir=source))
        raise rejected
    assert latest is not None
    return latest


def review(
    config: Config,
    request: ReviewRequest,
    runner_dir: Path | None,
    *,
    assignment_change_reason: str | None = None,
    continue_from: Path | None = None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    """Spec レビューを始める。最初のレビューは設計の門が閉じていない間は始めない。

    再レビューは 1 回まで。利用者が別の担当を指定した場合だけ、その理由を付けて担当を変えられる。
    """

    def admit(_spec_path: Path, assignment: Assignment) -> tuple[int, dict[str, Any] | None]:
        return _review_admission(SPEC_REVIEW, request, assignment, assignment_change_reason)

    return start(
        SPEC_REVIEW,
        config,
        request,
        runner_dir,
        admit=admit,
        compose=_spec_composer(request),
        resubmit_of=lambda assignment, round_: _resubmit_source(SPEC_REVIEW, request, assignment, round_=round_),
        continue_from=continue_from,
        adapter_loader=adapter_loader,
    )


def _object_or_empty(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def retry_mode(record: dict[str, Any], request: dict[str, Any], assignment: dict[str, Any]) -> RetryMode:
    """同じ依頼・割り当てでの retry が前提。再レビューせずに出し直せるかを決める。"""
    format_ = _object_or_empty(record.get("format"))
    response = _object_or_empty(record.get("response"))
    size = response.get("bytes")
    agents = assignment.get("agents")
    if (
        format_.get("content_complete") is True
        and format_.get("bound") is True
        and type(size) is int
        and 0 <= size <= RETRY_RESPONSE_LIMIT
        and agents
        and record.get("actual_agent") == agents[0]
        and assignment.get("fallback") == []
    ):
        return "reformat"
    return "review"


def _recorded_format_errors(record: dict[str, Any]) -> list[dict[str, Any]]:
    rejection = _object_or_empty(record.get("rejection"))
    return rejection.get("errors") or [
        _format_error("review", "response", reason) for reason in record.get("reasons", [])
    ]


def retry_section(
    mode: RetryMode,
    record: dict[str, Any],
    response_text: str | None,
    spec_sha256: str,
    *,
    intake: Correction | None = None,
    counted: str = "findings",
) -> str:
    errors = _recorded_format_errors(record)
    lines = [
        "The previous response to this review could not be accepted.",
        *(f"- {error['location']}: {error['message']}" for error in errors),
        f"Use the new review_id above and the same spec_sha256 ({spec_sha256}).",
    ]
    if mode == "reformat":
        lines.append(
            "Do not redo the review. Return exactly one JSON object with the shape above, "
            "keeping the same findings, wording, status and severity as in your previous response."
        )
        if counted == "concerns":
            lines.append("Keep the same verdict, assessment, concerns, recommendations and questions_for_user.")
    else:
        lines.append(
            "Review the Spec again and return one JSON object. Settle the missing or conflicting values yourself."
        )
    bound = _object_or_empty(record.get("format")).get("bound") is True
    if intake is not None:
        bound = intake.bound and (bound or record.get("format") is None)
    if response_text is None:
        lines.append("The previous response was not included because it was not saved or could not be verified.")
    elif not bound:
        lines.append("The previous response was not included because it could not be bound to the previous request.")
    else:
        if mode == "review" and intake is not None:
            items = (intake.candidate or {}).get(counted)
            conflicts = {error["location"] for error in intake.errors if error["check"] == "conflicting_key"}
            ids: Counter[str] = Counter()
            if isinstance(items, list):
                for index, item in enumerate(cast(list[object], items)):
                    if f"{counted}.{index}.id" in conflicts:
                        continue
                    id_ = _object_or_empty(item).get("id")
                    if isinstance(id_, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", id_):
                        ids[id_] += 1
            unique_ids = [id_ for id_, count in ids.items() if count == 1]
            if unique_ids:
                lines.append(f"Readable {counted} IDs: {', '.join(unique_ids)}.")
            missing = [str(error["location"]) for error in intake.errors if error["check"] == "missing"]
            if missing:
                lines.append(f"Missing fields: {', '.join(missing)}.")
        data = response_text.encode("utf-8")
        excerpt = data[:RETRY_RESPONSE_LIMIT].decode("utf-8", errors="ignore")
        lines.extend(("--- BEGIN PREVIOUS RESPONSE ---", excerpt, "--- END PREVIOUS RESPONSE ---"))
        omitted = len(data) - len(excerpt.encode("utf-8"))
        if omitted:
            lines.append(f"The previous response was truncated; {omitted} bytes were omitted.")
    return "\n".join(lines)


def _later_reviews(ledger: Path, review_dir: Path) -> list[Path]:
    reviews = _reviews(ledger)
    try:
        original = [path.resolve() for path in reviews].index(review_dir.resolve())
    except ValueError:
        raise ReviewInputError("the review does not belong to this Spec ledger") from None
    return reviews[original + 1 :]


def _retry_blocked_by_later(
    later_reviews: list[Path], review_dir: Path, *, pending: _PendingFailure | None = None
) -> bool:
    for later in later_reviews:
        result = later / "review.json"
        overlay = pending is not None and pending.matches(later)
        if result.is_symlink() or (not overlay and not result.is_file()) or not stop_confirmed_later(later):
            return True
        if _request_of(later).get("retry_of") != review_dir.name:
            return True
    return False


def _require_format_recovery_safe(review_dir: Path, record: dict[str, Any]) -> None:
    if _stop_unresolved(review_dir, record):
        raise ReviewInputError(STOP_UNRESOLVED)
    # 古い記録では、機微な出力・ツールの拒否・認証や承認の待ちがあっても復旧できると記録される場合がある。
    batch = _object_or_empty(record.get("batch"))
    if record.get("stop_unconfirmed") or record.get("outside_changes") or batch.get("outside_changes"):
        raise ReviewInputError("the previous attempts do not qualify for review recovery")
    for result in batch.get("results", []):
        for attempt in _object_or_empty(result).get("attempts", []):
            saved = _object_or_empty(attempt)
            if (
                saved.get("stop_confirmed") is not True
                or saved.get("sensitive_paths")
                or saved.get("denied_tools")
                or saved.get("state") in _AWAITING_STATES
            ):
                raise ReviewInputError("the previous attempts do not qualify for review recovery")


def _retry_response(review_dir: Path, record: dict[str, Any]) -> str | None:
    response = _object_or_empty(record.get("response"))
    if not response.get("path") or not _real_directory(review_dir.parent):
        return None
    data = _read_regular(review_dir / "response.txt", RESPONSE_LIMIT)
    if data is not None and len(data) == response.get("bytes") and _sha256(data) == response.get("sha256"):
        with suppress(UnicodeDecodeError):
            return data.decode("utf-8")
    return None


# Plan の採用に伴う再確認は、その回だけの履歴に保存する。
STAGES = ("design", "spec")


@contextmanager
def reconfirm_lock(plan_dir: Path) -> Generator[None]:
    descriptor = os.open(plan_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ReviewInputError("another operation on this Plan review is running") from None
        yield
    finally:
        os.close(descriptor)


def _stage_records(ledger: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    if ledger.is_symlink() or (ledger.exists() and not ledger.is_dir()):
        raise ReviewInputError("the stage ledger must be a real directory")
    if ledger.is_dir() and any(
        REVIEW_DIR.fullmatch(path.name) and (path.is_symlink() or not path.is_dir()) for path in ledger.iterdir()
    ):
        raise ReviewInputError("the stage ledger contains an unreadable review")
    yield from _admission_records(ledger, None)


def _stage_decisions(path: Path, stored: dict[str, Any], record: dict[str, Any], stage: str) -> dict[str, Any] | None:
    """失敗は数えず、実効の結果と採否がそろった版だけを後段へ渡す。"""
    decisions = effective_decisions(path)
    if decisions is not None and decisions.get("next") == "stop":
        raise _redecide("resolve the stopped review before reconfirming", path)
    if stage == "spec":
        _, accepted = _admission_effective(path, stored, record)
        if accepted is None:
            return None
        result = accepted.model_dump(mode="json")
    else:
        if record.get("state") == "failed":
            return None
        result = _object_or_empty(record.get("result"))
        if record.get("state") != "completed" or result.get("verdict") not in ("sound", "concerns", "wrong_approach"):
            raise ReviewInputError("the design review has no valid result")
    if decisions is None:
        raise _undecided(path)
    review_id, digest = _expected(stored)
    if (
        result.get("review_id") != review_id
        or result.get("spec_sha256") != digest
        or result.get("status") != "completed"
        or decisions.get("reviewed_spec_sha256") != digest
    ):
        raise ReviewInputError("the stage result and decision must match the request")
    return decisions


def original_stage(plan: ReviewRequest, stage: str, created_at: str) -> dict[str, Any]:
    """通常の履歴だけを調べ、同じ Issue・Spec の先行工程と最後の実効採否を特定する。"""
    assert plan.paired_spec_path is not None
    family = _DESIGN_FAMILY if stage == "design" else SPEC_REVIEW
    ledger = ledger_dir(Path(plan.paired_spec_path), family)
    source: dict[str, Any] = {"kind": "disabled" if stage == "design" else "builder"}
    for path, record in _stage_records(ledger):
        stored = _admission_request(path)
        request = _stored_request(stored)
        if (
            request.spec_path != plan.paired_spec_path
            or request.paired_spec_path is not None
            or request.issue.repo != plan.issue.repo
            or request.issue.number != plan.issue.number
            or stored["created_at"] > created_at
        ):
            raise ReviewInputError("the original review does not belong to this Plan and Spec")
        decisions = _stage_decisions(path, stored, record, stage)
        if decisions is None:
            if "review_dir" not in source:
                source = {"kind": "unavailable", "last_attempt": str(path)}
            continue
        source = {
            "kind": "review",
            "review_dir": str(path),
            "review_id": stored["review_id"],
            "assignment": stored["assignment"],
            "actual_agent": record.get("actual_agent"),
            "decision_sha256": _sha256(json.dumps(decisions, sort_keys=True).encode()),
            "pending": decisions.get("next") != ("continue" if stage == "design" else "plan")
            or bool(decisions.get("recheck")),
        }
    if source.pop("pending", False):
        raise ReviewInputError("the original review still requires a re-review")
    return source


def reconfirm_plan(plan_dir: Path) -> dict[str, Any]:
    stored = _admission_request(plan_dir)
    plan = _stored_request(stored)
    manifest_path = plan_dir / "reconfirm.json"
    if manifest_path.is_symlink():
        raise ReviewInputError("the reconfirmation record must be a regular file")
    manifest = _read_object(manifest_path)
    if (
        plan.paired_spec_path is None
        or plan_dir.parent != ledger_dir(Path(plan.spec_path), _PLAN_FAMILY)
        or _reviews(plan_dir.parent)[-1:] != [plan_dir]
        or manifest.get("review_id") != stored["review_id"]
        or manifest.get("reviewed_sha256") != stored["spec_sha256"]
        or manifest.get("plan_path") != plan.spec_path
        or manifest.get("spec_path") != plan.paired_spec_path
    ):
        raise ReviewInputError("the reconfirmation does not belong to the current Plan review")
    accepted, result = effective(plan_dir)
    if accepted != "completed" or result is None or (result.review_id, result.spec_sha256) != _expected(stored):
        raise ReviewInputError("the Plan review has no matching accepted result")
    for stage in STAGES:
        if manifest["stages"][stage]["source"] != original_stage(plan, stage, stored["created_at"]):
            raise ReviewInputError("the original stage has changed")
    return manifest


def check_reconfirm_plan_version(manifest: dict[str, Any]) -> None:
    if _sha256(_read_spec(Path(manifest["plan_path"]))) != manifest["plan_sha256"]:
        raise ReviewInputError("the Plan changed during reconfirmation")


def stage_reusable(info: dict[str, Any]) -> bool:
    return not info["affected"] and info["source"]["kind"] in ("review", "builder")


def stage_progress(plan_dir: Path, manifest: dict[str, Any], stage: str, digest: str) -> dict[str, Any]:
    info = manifest["stages"][stage]
    ledger = plan_dir / f"reconfirm-{stage}"
    reviewed = None
    attempts: list[str] = []
    rerequest_version: tuple[str, str] | None = None
    version_changes: list[dict[str, str]] = []
    for path, record in _stage_records(ledger):
        stored = _admission_request(path)
        # 版が変わってよいのは、変更を観測した直前の失敗から正式に依頼し直したときだけ。
        if (
            rerequest_version is not None
            and (stored.get("rerequest_of"), stored.get("spec_sha256")) == rerequest_version
        ):
            version_changes.append(
                {"review_dir": str(path), "from_spec_sha256": digest, "to_spec_sha256": rerequest_version[1]}
            )
            digest = rerequest_version[1]
        observed = record.get("observed_spec_sha256")
        rerequest_version = (
            (path.name, observed) if record.get("recovery") == "rerequestable" and isinstance(observed, str) else None
        )
        if (
            stored.get("plan_review_dir") != str(plan_dir)
            or stored.get("spec_sha256") != digest
            or stored["request"]["spec_path"] != manifest["spec_path"]
            or stored.get("assignment") != info["source"].get("assignment")
        ):
            raise ReviewInputError("the reconfirmation request does not match the stage input")
        attempts.append(str(path))
        decisions = _stage_decisions(path, stored, record, stage)
        if decisions is None:
            continue
        if reviewed is not None or decisions.get("next") != ("continue" if stage == "design" else "plan"):
            raise ReviewInputError("the reconfirmation has no single final decision")
        reviewed = {
            "outcome": "reviewed",
            "review_dir": str(path),
            "input_spec_sha256": digest,
            "output_spec_sha256": decisions["reflected_spec_sha256"],
            **({"rerequest_changes": version_changes} if version_changes else {}),
        }
    recorded_path = plan_dir / f"reconfirm-{stage}.json"
    if recorded_path.exists() or recorded_path.is_symlink():
        if recorded_path.is_symlink():
            raise ReviewInputError("the stage record must be a regular file")
        saved = _read_object(recorded_path)
        if (
            reviewed is not None
            or saved.get("review_id") != manifest["review_id"]
            or saved.get("stage") != stage
            or saved.get("input_spec_sha256") != digest
            or saved.get("attempts") != attempts
            or saved.get("outcome") not in ("builder", "reused", "unavailable", "budget")
            or (saved["outcome"] == "builder" and info["source"]["kind"] != "builder")
            or (saved["outcome"] == "reused" and not stage_reusable(info))
            or (saved["outcome"] != "builder" and saved.get("output_spec_sha256") != digest)
        ):
            raise ReviewInputError("the recorded stage does not match its input")
        return {**saved, **({"rerequest_changes": version_changes} if version_changes else {})}
    if reviewed is not None:
        return reviewed
    if info["source"]["kind"] == "disabled":
        outcome = "disabled"
    elif stage_reusable(info) and digest == manifest["spec_sha256"]:
        outcome = "reused"
    else:
        outcome = "pending"
    return {"outcome": outcome, "input_spec_sha256": digest, "output_spec_sha256": digest, "attempts": attempts}


def reconfirm_input(plan_dir: Path, manifest: dict[str, Any], stage: str) -> tuple[str, dict[str, Any]]:
    if stage not in STAGES:
        raise ReviewInputError("unknown reconfirmation stage")
    digest = manifest["spec_sha256"]
    for name in STAGES:
        progress = stage_progress(plan_dir, manifest, name, digest)
        if name == stage:
            return progress["input_spec_sha256"], progress
        if progress["outcome"] == "pending":
            raise ReviewInputError(f"the {name} reconfirmation is pending")
        digest = progress["output_spec_sha256"]
    raise AssertionError(stage)


def _stage_name(kind: _ReviewFamily) -> str:
    if kind.role == ROLE:
        return "spec"
    if kind.role == DESIGN_REVIEW_ROLE:
        return "design"
    raise ReviewInputError("only original Spec and design reviews can be reconfirmed")


def _reconfirm_context(
    plan_dir: Path, kind: Kind, config: Config, *, recovery: Path | None = None
) -> tuple[ReviewRequest, str, dict[str, Any]]:
    stage = _stage_name(kind)
    if (decisions := effective_decisions(plan_dir)) is not None and decisions.get("next") != "stop":
        raise ReviewInputError("this Plan round already has a final decision")
    manifest = reconfirm_plan(plan_dir)
    plan = _stored_request(_request_of(plan_dir))
    digest, progress = reconfirm_input(plan_dir, manifest, stage)
    source = manifest["stages"][stage]["source"]
    if progress["outcome"] != "pending" or source["kind"] != "review":
        raise ReviewInputError("this stage does not need an original reviewer")
    # 後続の試行を許す条件は retry と rerequest で異なるため、各操作が照合する。
    if recovery is not None and str(recovery) not in progress["attempts"]:
        raise ReviewInputError("the recovery attempt does not belong to this stage")
    if source["assignment"] != assignment_of(config, kind).model_dump(mode="json"):
        raise ReviewInputError("use the original assignment and its fallback")
    check_reconfirm_plan_version(manifest)
    request = _stored_request(_request_of(Path(source["review_dir"]))).model_copy(
        update={"repository": plan.repository, "revision": plan.revision}
    )
    return request, digest, manifest


def _reconfirm_composer(
    kind: Kind,
    request: ReviewRequest,
    manifest: dict[str, Any],
    expected: str,
    shape: str,
    *,
    observed: str | None = None,
) -> Composer:
    stage = _stage_name(kind)
    original = Path(manifest["stages"][stage]["source"]["review_dir"])
    if stage == "spec":
        _, accepted = effective(original)
        assert accepted is not None
        original_result = accepted.model_dump(mode="json")
    else:
        original_result = _result_record(original)["result"]
    previous = _read_spec(original / "spec.md")
    if _sha256(previous) != original_result["spec_sha256"]:
        raise ReviewInputError("the original Spec snapshot does not match the result")
    reviewed = previous.decode()

    def compose(review_id: str, _round: int, spec_text: str, digest: str) -> str:
        if digest not in (expected, observed):
            raise ReviewInputError("the Spec does not match the input to this reconfirmation")
        diff = "".join(
            difflib.unified_diff(
                reviewed.splitlines(True),
                spec_text.splitlines(True),
                fromfile="original review",
                tofile="reflected Spec",
            )
        )
        return "\n".join(
            (
                "Reconfirm only previous findings that remain and problems introduced by the changes. "
                "Do not modify files, start agents or post to GitHub.",
                implement.shell_command_rules("read_only"),
                f"review_id: {review_id}",
                f"spec_sha256: {digest}",
                "Return exactly one JSON object:",
                shape,
                f"Issue #{request.issue.number}: {request.issue.title} ({request.issue.url})",
                request.issue.body,
                "Context from the caller:",
                request.context,
                f"Current Spec ({request.spec_path}):",
                f"----- BEGIN SPEC {review_id} -----",
                spec_text,
                f"----- END SPEC {review_id} -----",
                "Original result and effective decisions:",
                json.dumps([original_result, effective_decisions(original)], ensure_ascii=False),
                "Adopted Plan findings:",
                json.dumps(manifest["adopted"], ensure_ascii=False),
                "Reason for reconfirmation:",
                manifest["stages"][stage]["reason"],
                "Spec changes:",
                diff,
            )
        )

    return compose


def reconfirm(
    config: Config,
    plan_dir: Path,
    runner_dir: Path | None,
    *,
    kind: Kind = SPEC_REVIEW,
    shape: str = RESULT_SHAPE,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    with reconfirm_lock(plan_dir):
        request, digest, manifest = _reconfirm_context(plan_dir, kind, config)
        ledger = plan_dir / f"reconfirm-{_stage_name(kind)}"
        return start(
            kind,
            config,
            request,
            runner_dir,
            admit=lambda _path, assignment: _review_admission(
                kind, request, assignment, None, reconfirm_ledger=ledger
            ),
            resubmit_of=lambda assignment, round_: _resubmit_source(
                kind, request, assignment, round_=round_, ledger=ledger
            ),
            compose=_reconfirm_composer(kind, request, manifest, digest, shape),
            plan_review_dir=plan_dir,
            adapter_loader=adapter_loader,
        )


def _attempt_ledger(kind: _ReviewFamily, review_dir: Path, stored: dict[str, Any], spec_path: Path) -> Path:
    if "plan_review_dir" not in stored:
        return ledger_dir(spec_path, kind)
    plan_dir = Path(stored["plan_review_dir"])
    ledger = plan_dir / f"reconfirm-{_stage_name(kind)}"
    if review_dir.parent != ledger or ledger.is_symlink():
        raise ReviewInputError("the reconfirmation does not belong to this Plan round and role")
    return ledger


@contextmanager
def reconfirm_attempt(kind: Kind, review_dir: Path) -> Generator[None]:
    """通常の復旧・採否も同じ回の未完了の工程だけを更新する。"""
    stored = _request_of(review_dir)
    if "plan_review_dir" not in stored:
        yield
        return
    ledger = _attempt_ledger(kind, review_dir, stored, Path(stored["request"]["spec_path"]))
    plan_dir = ledger.parent
    with reconfirm_lock(plan_dir):
        manifest = reconfirm_plan(plan_dir)
        check_reconfirm_plan_version(manifest)
        decisions = effective_decisions(plan_dir)
        if (
            (decisions is not None and decisions.get("next") != "stop")
            or _reviews(ledger)[-1:] != [review_dir]
            or (plan_dir / f"reconfirm-{_stage_name(kind)}.json").exists()
            or stored["request"]["spec_path"] != manifest["spec_path"]
        ):
            raise ReviewInputError("the reconfirmation attempt is no longer open")
        yield


def recover_reconfirm(
    kind: Kind,
    shape: str,
    config: Config,
    review_dir: Path,
    runner_dir: Path,
    adapter_loader: Callable[[str], Adapter],
    *,
    rerequest: ReviewRequest | None = None,
) -> dict[str, Any] | None:
    stored = _request_of(review_dir)
    if "plan_review_dir" not in stored:
        return None
    plan_dir = Path(stored["plan_review_dir"])
    with reconfirm_lock(plan_dir):
        request, digest, manifest = _reconfirm_context(plan_dir, kind, config, recovery=review_dir)
        observed = _result_record(review_dir).get("observed_spec_sha256") if rerequest is not None else None
        base = _reconfirm_composer(kind, request, manifest, digest, shape, observed=observed)
        if rerequest is None:
            return retry_review(
                kind,
                config,
                review_dir,
                runner_dir,
                compose=lambda _request: base,
                plan_dir=plan_dir,
                adapter_loader=adapter_loader,
            )
        if rerequest.repository != request.repository:
            raise ReviewInputError("use the Plan review checkout for reconfirmation")
        return rerequest_review(
            kind,
            config,
            review_dir,
            rerequest,
            runner_dir,
            admit=lambda _path, _assignment, _reason: 1,
            compose=base,
            plan_dir=plan_dir,
            adapter_loader=adapter_loader,
        )


def retry_review(
    kind: Kind,
    config: Config,
    review_dir: Path,
    runner_dir: Path,
    *,
    compose: Callable[[ReviewRequest], Composer],
    plan_dir: Path | None = None,
    admit_extra: Callable[[Path], None] | None = None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    """形式だけの失敗を、同じ依頼・同じ担当で 1 回だけ再試行する。"""
    try:
        stored = _request_of(review_dir)
        if stored.get("mode") != "external":
            raise ReviewInputError("retry is only for external reviews")
        request = _stored_request(stored)
        ledger = _attempt_ledger(kind, review_dir, stored, Path(request.spec_path))
        if _retry_blocked_by_later(_later_reviews(ledger, review_dir), review_dir):
            raise ReviewInputError("a later review of this Spec exists")
        if not _format_retry_available(review_dir, stored):
            raise ReviewInputError("a retry cannot be retried")
        record = _result_record(review_dir)
        if record.get("state") != "failed" or record.get("recovery") not in {"repairable", "retryable"}:
            raise ReviewInputError("this review cannot be retried")
        _require_format_recovery_safe(review_dir, record)
        repair_path = review_dir / "repair.json"
        if repair_path.exists() or repair_path.is_symlink():
            raise ReviewInputError("this review already has a repaired candidate")

        expected = _expected(stored)
        selected = assignment_of(config, kind).model_dump(mode="json")
        mode = retry_mode(record, stored, selected)
        response_text = _retry_response(review_dir, record)
        intake = correct(response_text, kind, expected) if response_text is not None else None
        if intake is None or not intake.bound or not intake.content_complete:
            mode = "review"
        round_ = stored.get("round")
        if type(round_) is not int or round_ < 1:
            raise ReviewInputError("the review has no valid round")
        base = compose(request)

        def admit(spec_path: Path, assignment: Assignment) -> tuple[int, dict[str, Any] | None]:
            if _sha256(read_document(request)) != expected[1]:
                raise ReviewInputError("the Spec changed after the review")
            _check_repository(Path(request.repository), request.revision)
            if stored.get("assignment") != assignment.model_dump(mode="json"):
                raise ReviewInputError("a retry must use the same assignment as the failed review")
            if admit_extra is not None:
                admit_extra(spec_path)
            return round_, None

        def retry_compose(review_id: str, round_: int, spec_text: str, spec_sha256: str) -> str:
            # start が先に読んだ写しも照合する。admit との間で別の版を読んでいたら起動しない。
            if spec_sha256 != expected[1]:
                raise ReviewInputError("the Spec changed after the review")
            section = retry_section(mode, record, response_text, spec_sha256, intake=intake, counted=kind.counted)
            return base(review_id, round_, spec_text, spec_sha256) + "\n\n" + section + "\n"

        return start(
            kind,
            config,
            request,
            runner_dir,
            admit=admit,
            compose=retry_compose,
            plan_review_dir=plan_dir,
            retry_of=review_dir.name,
            retry_mode=mode,
            assignment_change=stored.get("assignment_change"),
            adapter_loader=adapter_loader,
        )
    except ReviewInputError as error:
        raise _operation_rejection(kind, review_dir, "retry", error) from None


def retry(
    config: Config,
    review_dir: Path,
    runner_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    if (
        recovered := recover_reconfirm(SPEC_REVIEW, RESULT_SHAPE, config, review_dir, runner_dir, adapter_loader)
    ) is not None:
        return recovered
    return retry_review(
        SPEC_REVIEW, config, review_dir, runner_dir, compose=_spec_composer, adapter_loader=adapter_loader
    )


def _not_rerequestable(review_dir: Path, reason: str = "this review cannot be rerequested") -> AdmissionRejected:
    return AdmissionRejected(
        reason,
        check="not_rerequestable",
        target_dir=review_dir,
        operations=[_operation("explain", "結果の記録を読める", "その記録の state・recovery・failure を読む")],
    )


def rerequest_review(
    kind: Kind,
    config: Config,
    review_dir: Path,
    request: ReviewRequest,
    runner_dir: Path,
    *,
    plan_dir: Path | None = None,
    admit: Callable[[Path, Assignment, str | None], int],
    compose: Callable[[str, int, str, str], str],
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    """レビュー中の Spec 変更だけで失敗した外部レビューを、同じ依頼・担当・回かつ未使用を確かめて依頼し直す。"""
    stored = _admission_request(review_dir)
    ledger = _attempt_ledger(kind, review_dir, stored, Path(request.spec_path))
    if stored.get("mode") != "external":
        if review_dir.parent != ledger:
            raise AdmissionRejected("rerequest is only for external reviews", check="not_rerequestable")
        raise _not_rerequestable(review_dir, "rerequest is only for external reviews")
    reviews = _reviews(ledger)
    if not reviews or review_dir.resolve() != reviews[-1].resolve():
        raise AdmissionRejected(
            "a later review of this Spec exists",
            check="not_latest",
            target_dir=reviews[-1] if reviews else None,
            operations=[
                _operation(
                    "inspect_latest", "依頼の ledger の最後の記録を確認できる", "最後の記録の状態に合う手順に従う"
                )
            ]
            if reviews
            else [],
        )
    record = _admission_result(review_dir, "the review has no result", close_only=True)
    rerequestable = record.get("recovery") == "rerequestable"
    if record.get("state") != "failed" or (not rerequestable and SPEC_CHANGED not in record.get("reasons", [])):
        raise _not_rerequestable(review_dir)
    try:
        _require_format_recovery_safe(review_dir, record)
    except ReviewInputError as error:
        if str(error) == STOP_UNRESOLVED:
            raise _unresolved(str(error), review_dir, close_only=True) from None
        raise _resubmit_unsafe(review_dir, str(error)) from None
    history = _rerequest_history(review_dir)
    if history == "used":
        operations: list[_Operation] = []
        with suppress(*_ADMISSION_ERRORS):
            if rerequestable:
                entries = _failure_entries(kind, review_dir, stored, record, closed=stop_confirmed_later(review_dir))
                operations, _ = _failure_plan(_FailureCause("spec_changed"), entries)
            elif (guidance := failure_guidance(review_dir, record, kind)) is not None:
                operations = guidance["next_operations"]
        raise AdmissionRejected(
            "rerequest has already been used", check="rerequest_used", target_dir=review_dir, operations=operations
        )
    if history == "unknown":
        raise _reject_rerequest_history(review_dir)
    if not rerequestable:
        raise _not_rerequestable(review_dir)
    if not _same_request_values(request, _stored_request(stored)):
        raise AdmissionRejected(
            "rerequest must use the same request as the failed review",
            check="request_values",
            target_dir=review_dir,
            operations=[
                _operation(
                    "review",
                    "今回の依頼の値が意図どおりで、通常の review の開始条件を満たす",
                    "今回の REQUEST_JSON で依頼する",
                )
            ],
        )

    change: dict[str, Any] | None = stored.get("assignment_change")
    reason: str | None = change["reason"] if change is not None else None

    def rerequest_admit(spec_path: Path, assignment: Assignment) -> tuple[int, dict[str, Any] | None]:
        round_ = admit(spec_path, assignment, reason)
        if round_ != stored.get("round"):
            raise AdmissionRejected(
                "rerequest must stay in the same round as the failed review",
                check="round_changed",
                target_dir=review_dir,
                operations=[_operation("inspect_round", "採否の記録を読める", "元の依頼の回と、今必要な回を照合する")],
            )
        if stored.get("assignment") != assignment.model_dump(mode="json"):
            raise AdmissionRejected(
                "rerequest must use the same assignment as the failed review",
                check="assignment",
                target_dir=review_dir,
                operations=[
                    _operation("fix_input", "担当の指定の写し違いを確認した", "元の指定に合わせて依頼を直す"),
                    _operation(
                        "review",
                        "利用者が 2 回目に別の担当を指定し、通常の review の開始条件を満たす",
                        "2 回目の担当の規則に従って依頼する",
                    ),
                ],
            )
        return round_, None

    return start(
        kind,
        config,
        request,
        runner_dir,
        admit=rerequest_admit,
        compose=compose,
        plan_review_dir=plan_dir,
        rerequest_of=review_dir.name,
        assignment_change=change,
        adapter_loader=adapter_loader,
    )


def rerequest(
    config: Config,
    review_dir: Path,
    request: ReviewRequest,
    runner_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    """レビュー中の Spec 変更だけで失敗した外部 Spec レビューを、同じ依頼・担当で 1 回だけ依頼し直す。"""

    def admit(spec_path: Path, _assignment: Assignment, _reason: str | None) -> int:
        return next_round(ledger_dir(spec_path))

    if (
        recovered := recover_reconfirm(
            SPEC_REVIEW, RESULT_SHAPE, config, review_dir, runner_dir, adapter_loader, rerequest=request
        )
    ) is not None:
        return recovered
    return rerequest_review(
        SPEC_REVIEW,
        config,
        review_dir,
        request,
        runner_dir,
        admit=admit,
        compose=_spec_composer(request),
        adapter_loader=adapter_loader,
    )


def _record(
    mode: Literal["self", "external"], *, reasons: list[str], elapsed_seconds: float, **fields: Any
) -> dict[str, Any]:
    """review.json の形。外部実行で runner が戻らなかったときは batch・attempts を空のまま書く。"""
    record: dict[str, Any] = {
        "state": "failed" if reasons else "completed",
        "reasons": reasons,
        "mode": mode,
        "requested_agent": None,
        "actual_agent": None,
        "identity": None,
        "attempts": [],
        "stop_unconfirmed": [],
        "outside_changes": [],
        "unprotected_changes": [],
        "elapsed_seconds": elapsed_seconds,
        "finished_at": _now(),
        "result": None,
        "batch": None,
        "response": None,
        "recovery": None,
        "correction": None,
        "diagnostics": [],
        "diagnostic_error": None,
        "reported_incomplete": None,
        "reported_incomplete_truncated": 0,
    }
    record.update(fields)
    return record


def _needs_diagnostics(state: str, batch: BatchResult) -> bool:
    """失敗したレビュー、または success 以外の試行があるレビューなら真。"""
    return state == "failed" or any(
        attempt.state != "success" for result in batch.results for attempt in result.attempts
    )


def _error_name(error: BaseException) -> str:
    """errno の名前か例外の型の名前。パスや例外の文を記録に入れない。"""
    number = getattr(error, "errno", None)
    return errno.errorcode.get(number, type(error).__name__) if isinstance(number, int) else type(error).__name__


def _diagnose(config: Config, batch: BatchResult, runner_dir: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    """全試行の失敗診断を作る。1 つでも失敗したら診断は残さず、エラー名だけを返す。"""
    items: list[dict[str, Any]] = []
    try:
        for result in batch.results:
            for attempt in result.attempts:
                agent = config.agents.get(attempt.agent_id)
                if agent is not None:
                    runtime: str | None = agent.runtime
                    launcher: str | None = Path(agent.command[0]).name
                    agent_env: Sequence[str] = agent.env
                else:
                    runtime = None
                    launcher = None
                    agent_env = ()
                diagnostic = diagnostics.diagnose_attempt(
                    attempt,
                    runner_dir,
                    runtime=runtime,
                    launcher=launcher,
                    tool_root=ROOT,
                    agent_env=agent_env,
                )
                preflight = diagnostic.launcher_preflight
                if (
                    preflight is not None
                    and preflight.missing_env is not None
                    and preflight.missing_env not in set(agent_env)
                ):
                    diagnostic = diagnostic.model_copy(
                        update={"launcher_preflight": preflight.model_copy(update={"missing_env": None})}
                    )
                items.append(diagnostic.model_dump(mode="json", by_alias=True))
    except Exception as error:
        return None, _error_name(error)
    return items, None


def assess(
    batch: BatchResult,
    request: ReviewRequest,
    expected: tuple[str, str],
    kind: Kind = SPEC_REVIEW,
    *,
    intake: Correction | None = None,
) -> tuple[list[str], Any | None, str | None]:
    """外部実行の結果を採用できるかを確かめる。理由が 1 つでもあれば採用しない。

    intake は text 経路の形式検査の結果。形式を検査できなかった場合にも、runner と worktree は検査する。
    候補に未完了の報告があれば、形式の不備があっても形式だけの失敗として扱わない。
    runner の checkout 監査は実行中に作られた試行の worktree を見ないので、停止を確認したすべての試行
    （fallback の前に失敗した一次担当を含む）の worktree を git で読み、writes = false の違反を探す。
    worktree が無い試行は、準備に失敗して作られなかった（試行の領域があり request.json が無い）ときだけ
    対象外にし、それ以外（消えた・動いた・登録ごと外された・試行の領域ごと消えた）は監査できないので採用しない。
    """
    reasons: list[str] = []
    attempts = [attempt for outcome in batch.results for attempt in outcome.attempts]
    unstopped = [attempt.agent_id for attempt in attempts if not attempt.stop_confirmed]
    if unstopped:
        reasons.append(f"stop_unconfirmed: attempts of {', '.join(unstopped)}; their areas are retained")
    result: Any = None
    if len(batch.results) != 1:
        reasons.append(UNEXPECTED_RESULTS)
    elif batch.results[0].state != "success" or not batch.results[0].attempts:
        outcome = batch.results[0]
        reasons.append(f"runner: {outcome.state}{'; fallback exhausted' if outcome.fallback_exhausted else ''}")
    elif kind.text_response:
        if intake is not None:
            result = intake.result
            if intake.candidate is not None:
                reasons.extend(_reported_failures(intake.candidate))
    else:
        # runner の payload_check で検査済み。記録の取り違えへの防御として、戻った後にもう一度確かめる
        try:
            result = kind.result.model_validate(batch.results[0].attempts[-1].payload)
        except ValidationError as error:
            reasons.append(f"invalid_result: {_fields(error)}")
        else:
            if (result.review_id, result.spec_sha256) != expected:
                reasons.append(REQUEST_MISMATCH)
            if result.status != "completed":
                reasons.append(INCOMPLETE)
    observed_sha256 = None
    try:
        observed_sha256 = _sha256(read_document(request))
        if observed_sha256 != expected[1]:
            reasons.append(SPEC_CHANGED)
    except ReviewInputError, OSError:
        reasons.append(SPEC_UNREADABLE)
    if batch.outside_changes:
        reasons.append(f"outside_changes: {', '.join(batch.outside_changes)}")
    for attempt in attempts:
        if not attempt.stop_confirmed or attempt.work_dir is None:
            continue
        if not attempt.work_dir.exists():
            # runner は worktree の準備の後に試行の領域へ request.json を書く。無ければ worktree は作られていない
            request_path = attempt.request_path
            if attempt.work_dir.parent.is_dir() and request_path is not None and not request_path.exists():
                continue
            reasons.append(f"the worktree of {attempt.agent_id} is missing, so its changes cannot be audited")
            continue
        try:
            moved = implement.head(attempt.work_dir) != request.revision
            changed = implement.status_paths(attempt.work_dir)
        except subprocess.SubprocessError, OSError:
            reasons.append(f"the worktree of {attempt.agent_id} cannot be read with git")
            continue
        if moved or changed:
            reasons.append(f"{attempt.agent_id} changed its worktree although the role does not write")
    return reasons, result, observed_sha256


def _fields(error: ValidationError) -> str:
    """検査に失敗した項目の位置だけ（値は出さない）。"""
    locations = {
        ".".join(str(part) for part in detail["loc"]) or "(root)"
        for detail in error.errors(include_url=False, include_input=False)
    }
    return ", ".join(sorted(locations))


def _reported_failures(candidate: dict[str, object]) -> list[str]:
    """形式の不備と併存していても、明示された未完了は担当の失敗として扱う。"""
    return [INCOMPLETE] if candidate.get("status") == "incomplete" else []


def _reported_incomplete(
    candidate: dict[str, object] | None, expected: tuple[str, str]
) -> tuple[list[str] | None, int]:
    if candidate is None or (candidate.get("review_id"), candidate.get("spec_sha256")) != expected:
        return None, 0
    value = candidate.get("incomplete")
    if not isinstance(value, list):
        return None, 0
    entries = [entry for entry in cast(list[object], value) if isinstance(entry, str)]
    kept = entries[:20]
    truncated = len(entries) - len(kept) + sum(len(entry) > 2000 for entry in kept)
    return [entry[:2000] for entry in kept], truncated


def _request_of(review_dir: Path) -> dict[str, Any]:
    path = review_dir / "request.json"
    if review_dir.is_symlink() or path.is_symlink() or not path.is_file():
        raise ReviewInputError("review directory must be a real directory with request.json written by review")
    return _read_object(path)


def _read_object(path: Path) -> dict[str, Any]:
    record: object = _read(path)
    if not isinstance(record, dict):
        raise ReviewInputError(f"{path.name} must be a JSON object")
    return cast(dict[str, Any], record)


def _stored_request(stored: dict[str, Any]) -> ReviewRequest:
    try:
        return ReviewRequest.model_validate(stored.get("request"))
    except ValidationError:
        raise ReviewInputError("the review request is not readable") from None


def _expected(stored: dict[str, Any]) -> tuple[str, str]:
    review_id, spec_sha256 = stored.get("review_id"), stored.get("spec_sha256")
    if not isinstance(review_id, str) or not isinstance(spec_sha256, str):
        raise ReviewInputError("the review request has no identity")
    return review_id, spec_sha256


def _result_record(review_dir: Path) -> dict[str, Any]:
    path = review_dir / "review.json"
    if review_dir.is_symlink() or path.is_symlink() or not path.is_file():
        raise ReviewInputError("the review has no result")
    return _read_object(path)


class _CandidateError(ReviewInputError):
    def __init__(self, reason: str, errors: list[dict[str, object]]) -> None:
        super().__init__(reason)
        self.errors = errors


def _verified_candidate(
    candidate_bytes: bytes, request: dict[str, Any], response_text: str
) -> tuple[ReviewResult, Correction]:
    """候補が依頼に合う完成した結果で、原文の補正結果と値が一致することを確かめる。"""
    try:
        candidate_value = json.loads(candidate_bytes, object_pairs_hook=_unique_pairs)
    except _DuplicateKey:
        reason = "the candidate has duplicate keys"
        raise _CandidateError(reason, [_format_error("duplicate_key", "candidate", reason)]) from None
    except ValueError, RecursionError:
        reason = "invalid candidate"
        raise _CandidateError(reason, [_format_error("invalid_json", "candidate", reason)]) from None
    expected = _expected(request)
    errors: list[dict[str, object]] = []
    reason = "invalid candidate"
    try:
        result = ReviewResult.model_validate(candidate_value)
    except ValidationError as error:
        result = None
        reason = f"invalid candidate: {_fields(error)}"
        for detail in error.errors(include_url=False, include_input=False):
            location = ".".join(str(part) for part in detail["loc"]) or "(root)"
            errors.append(_format_error(detail["type"], location, detail["msg"]))
    if isinstance(candidate_value, dict):
        candidate = cast(dict[str, object], candidate_value)
        for field, value in zip(("review_id", "spec_sha256"), expected, strict=True):
            if candidate.get(field) != value:
                errors.append(_format_error("request_match", f"candidate.{field}", REQUEST_MISMATCH))
        if candidate.get("status") == "incomplete":
            errors.append(_format_error("completed", "candidate.status", "the candidate is not a completed review"))
    intake = correct(response_text, SPEC_REVIEW, expected)
    if intake.result is None:
        errors.extend(intake.errors)
    elif intake.result.status != "completed":
        errors.append(_format_error("completed", "response.status", "the saved response is not a completed review"))
    elif not intake.corrections:
        errors.append(_format_error("correction", "response", "the candidate does not change the format"))
    elif result is not None and candidate_value != intake.candidate:
        errors.append(_format_error("correction_match", "candidate", "the candidate changes the review"))
    if errors:
        raise _CandidateError(reason if result is None else str(errors[0]["message"]), errors)
    assert result is not None and result.status == "completed"
    return result, intake


def _normalization(intake: Correction) -> list[object]:
    return [item["kind"] for item in intake.corrections]


def _read_repair(path: Path) -> Any:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ReviewInputError("repair.json must be a regular file")
    return _read(path)


def _keep_record(path: Path, tag: str) -> str:
    """使わなくなった記録を、上書きせず別の名前で残す。"""
    kept = path.with_name(f"{path.stem}.{tag}-{uuid.uuid4().hex}{path.suffix}")
    os.link(path, kept, follow_symlinks=False)
    os.unlink(path)
    return kept.name


def effective(review_dir: Path) -> tuple[str, ReviewResult | None]:
    """review.json と、あれば repair.json の差し替えを照合した実効の状態と結果。崩れていれば ReviewInputError。"""
    return _effective(review_dir, _request_of(review_dir), _result_record(review_dir))


def _effective(review_dir: Path, request: dict[str, Any], record: dict[str, Any]) -> tuple[str, ReviewResult | None]:
    if record.get("state") == "completed":
        try:
            result = ReviewResult.model_validate(record["result"])
        except ValidationError as error:
            raise ReviewInputError(f"invalid result: {_fields(error)}") from None
        return "completed", result
    if record.get("state") != "failed":
        raise ReviewInputError("the review has an unknown state")
    try:
        raw_repair: Any = _read_repair(review_dir / "repair.json")
    except FileNotFoundError:
        return "failed", None
    except _UnreadableJSON:
        raise ReviewInputError("repair.json is not readable: run repair again") from None
    if not isinstance(raw_repair, dict):
        raise ReviewInputError("repair.json must be a JSON object")
    repair_record = cast(dict[str, Any], raw_repair)
    if repair_record.get("by") != "controller":
        raise ReviewInputError("repair.json was not written by the controller")
    response_record = record.get("response")
    if not isinstance(response_record, dict):
        raise ReviewInputError("the saved response is missing")
    response_record = cast(dict[str, Any], response_record)
    response_bytes = _read_regular(review_dir / "response.txt", RESPONSE_LIMIT)
    if response_bytes is None or _sha256(response_bytes) != response_record.get("sha256"):
        raise ReviewInputError("response.txt does not match the recorded response")
    if _sha256(response_bytes) != repair_record.get("response_sha256"):
        raise ReviewInputError("response.txt does not match the repair record")
    candidate_bytes = _read_regular(review_dir / "candidate.json", RESPONSE_LIMIT)
    if candidate_bytes is None or _sha256(candidate_bytes) != repair_record.get("candidate_sha256"):
        raise ReviewInputError("candidate.json does not match the repair record")
    try:
        response_text = response_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise ReviewInputError("the saved response is not UTF-8") from None
    result, intake = _verified_candidate(candidate_bytes, request, response_text)
    if _normalization(intake) != repair_record.get("normalization"):
        raise ReviewInputError("the repair record does not match the saved response")
    # Spec の版と HEAD は repair の時点でだけ照合する。decide は採用分を Spec に反映した後に呼ばれ、
    # 再レビューの next_round・_previous は反映後の Spec を読むので、ここで照合すると repair 済みの結果を使えない。
    return "completed", result


def submit(review_dir: Path, result_path: Path, kind: Kind = SPEC_REVIEW) -> dict[str, Any]:
    """self のレビューの結果を検証して記録する。形・対応の誤りは記録せずに拒否する（直して出し直せる）。"""
    with reconfirm_attempt(kind, review_dir):
        return _submit(review_dir, result_path, kind)


def _submit(review_dir: Path, result_path: Path, kind: Kind) -> dict[str, Any]:
    request = _request_of(review_dir)
    if request["mode"] != "self":
        raise ReviewInputError("submit is only for self reviews")
    if (review_dir / "review.json").exists():
        raise ReviewInputError("this review already has a result")
    try:
        result = kind.result.model_validate_json(result_path.read_bytes())
    except ValidationError as error:
        raise ReviewInputError(f"invalid result: {_fields(error)}") from None
    if result.review_id != request["review_id"] or result.spec_sha256 != request["spec_sha256"]:
        raise ReviewInputError("the result does not match the review request")
    reasons: list[str] = []
    if result.status != "completed":
        reasons.append(INCOMPLETE)
    reported, truncated = (
        _reported_incomplete(result.model_dump(), _expected(request)) if INCOMPLETE in reasons else (None, 0)
    )
    if _sha256(read_document(_stored_request(request))) != request["spec_sha256"]:
        reasons.append(SPEC_CHANGED)
    # このセッション自身のレビュー。外部 agent の起動や runner によるモデルの観測は無い（identity は null）
    record = _record(
        "self",
        reasons=reasons,
        elapsed_seconds=_elapsed(request["created_at"]),
        requested_agent="self",
        actual_agent="self",
        result=result.model_dump(mode="json") if not reasons else None,
        reported_incomplete=reported,
        reported_incomplete_truncated=truncated,
    )
    return _write_result(review_dir, request, record, kind) or _summary(review_dir, record, kind)


# --- repair・decide・cleanup ---------------------------------------------------------------------------------------


def repair(review_dir: Path, candidate_path: Path, reason: str) -> dict[str, Any]:
    """形式だけを整えた候補を検証して記録する。review.json は書き換えない。"""
    try:
        with reconfirm_attempt(SPEC_REVIEW, review_dir):
            return _repair(review_dir, candidate_path, reason)
    except ReviewInputError as error:
        raise _operation_rejection(SPEC_REVIEW, review_dir, "repair", error, candidate_path=candidate_path) from None


def _repair(review_dir: Path, candidate_path: Path, reason: str) -> dict[str, Any]:
    request = _request_of(review_dir)
    if request.get("mode") != "external":
        raise ReviewInputError("repair is only for external reviews")
    if not reason.strip() or any(character in reason for character in "\r\n\x00"):
        raise ReviewInputError("reason must be one nonblank line")
    record = _result_record(review_dir)
    if record.get("state") != "failed" or record.get("recovery") != "repairable":
        raise ReviewInputError("this review cannot be repaired")
    _require_format_recovery_safe(review_dir, record)
    repair_path = review_dir / "repair.json"
    candidate_target = review_dir / "candidate.json"
    broken_repair = False
    try:
        _read_repair(repair_path)
    except FileNotFoundError:
        pass
    except _UnreadableJSON:
        broken_repair = True
    else:
        raise ReviewInputError("this review already has a repaired candidate")
    saved_request = _stored_request(request)
    spec_path = Path(saved_request.spec_path)
    if _later_reviews(_attempt_ledger(SPEC_REVIEW, review_dir, request, spec_path), review_dir):
        raise ReviewInputError("a later review of this Spec exists")
    response_record = record.get("response")
    if not isinstance(response_record, dict):
        raise ReviewInputError("the response of this review was not saved")
    response_record = cast(dict[str, Any], response_record)
    response_bytes = _read_regular(review_dir / "response.txt", RESPONSE_LIMIT)
    if response_bytes is None or _sha256(response_bytes) != response_record.get("sha256"):
        raise ReviewInputError("response.txt does not match the recorded response")
    candidate_bytes = _read_regular(candidate_path, RESPONSE_LIMIT)
    if candidate_bytes is None:
        raise ReviewInputError("candidate must be a regular file of at most 1 MiB")
    try:
        response_text = response_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise ReviewInputError("the saved response is not UTF-8") from None
    result, intake = _verified_candidate(candidate_bytes, request, response_text)
    if _sha256(_read_spec(spec_path)) != _expected(request)[1]:
        raise ReviewInputError("the Spec changed after the review")
    _check_repository(Path(saved_request.repository), saved_request.revision)
    reused_candidate = replace_candidate = False
    try:
        candidate_mode = candidate_target.lstat().st_mode
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(candidate_mode):
            raise ReviewInputError("candidate.json must be a regular file")
        with candidate_target.open("rb") as stream:
            reused_candidate = stream.read(len(candidate_bytes) + 1) == candidate_bytes
        replace_candidate = not reused_candidate

    replaced: list[str] = []
    if broken_repair:
        replaced.append(_keep_record(repair_path, "broken"))
    if replace_candidate:
        replaced.append(_keep_record(candidate_target, "orphan"))
    if not reused_candidate:
        _write_new_bytes(candidate_target, candidate_bytes)
    _write_new(
        repair_path,
        {
            "reason": reason,
            "by": "controller",
            "normalization": _normalization(intake),
            "correction": _accepted_correction(
                {"path": str(review_dir / "response.txt"), "sha256": _sha256(response_bytes)}, intake.corrections
            ),
            "response_sha256": _sha256(response_bytes),
            "candidate_sha256": _sha256(candidate_bytes),
            "replaced": replaced,
            "created_at": _now(),
        },
    )
    return _summary(
        review_dir,
        record,
        state="completed",
        result=result.model_dump(mode="json"),
        reasons=[],
        repaired=True,
        result_path=candidate_target,
    )


def _retry_history(review_dir: Path, retry_of: str, record: dict[str, Any]) -> list[dict[str, object]]:
    history: list[dict[str, object]] = []
    if REVIEW_DIR.fullmatch(retry_of) is not None:
        parent = review_dir.parent / retry_of
        with suppress(ReviewInputError, OSError):
            stored = _request_of(parent)
            before = _result_record(parent)
            history.append(_history_item(before, "rerequest" if stored.get("rerequest_of") else "review"))
    history.append(_history_item(record, "retry"))
    return history


def _history_item(record: dict[str, Any], means: str) -> dict[str, object]:
    return {
        "signature": "; ".join(record.get("reasons", [])),
        "means": means,
        "result": record.get("state"),
        "at": record.get("finished_at"),
    }


def _format_continue_options(
    kind: _ReviewFamily,
    review_dir: Path,
    stored: dict[str, Any],
    *,
    pending: _PendingFailure | None = None,
) -> list[dict[str, str]]:
    if _format_retry_available(review_dir, stored):
        return []
    if "plan_review_dir" in stored:
        return []
    try:
        record = pending.record if pending is not None and pending.matches(review_dir) else _result_record(review_dir)
        if record.get("recovery") not in {"repairable", "retryable"} or not _resubmit_safe(
            stored, record, review_dir=review_dir
        ):
            return []
        # 補正して採否を残せる場合は、形式の復旧を優先する。
        if kind.suffix == SPEC_REVIEW.suffix and record.get("recovery") == "repairable":
            return []
        request = _stored_request(stored)
        ledger = ledger_dir(Path(request.spec_path), kind)
        if _later_reviews(ledger, review_dir):
            return []
        assignment = Assignment.model_validate(stored.get("assignment"))
        reason = _object_or_empty(stored.get("assignment_change")).get("reason")
        _review_admission(
            kind, request, assignment, reason, pending=_PendingFailure(review_dir.resolve(), record), new_context=True
        )
        _check_repository(Path(request.repository), request.revision)
        # context の新しさは起動時に照合する。読めない連鎖には補足を案内しない。
        for item in _request_chain(review_dir):
            _stored_request(item)
    except (*_ADMISSION_ERRORS, ValidationError):
        return []
    return [
        _operation(
            "review_continue",
            "連鎖内で未使用の根拠のある補足を context に足し、cleanup 後に runner の領域が残っていない",
            "同じ担当に補足付きで依頼する",
        )
    ]


def _operation_options(
    kind: _ReviewFamily,
    review_dir: Path,
    stored: dict[str, Any],
    record: dict[str, Any],
    *,
    pending: _PendingFailure | None = None,
) -> list[dict[str, str]]:
    request = _stored_request(stored)
    spec_path = Path(request.spec_path)
    spec_sha256 = _expected(stored)[1]
    ledger = _attempt_ledger(kind, review_dir, stored, spec_path)
    later = _later_reviews(ledger, review_dir)
    if stored.get("mode") != "external" or record.get("state") != "failed":
        return []
    _require_format_recovery_safe(review_dir, record)
    repair_path = review_dir / "repair.json"
    broken_repair = False
    if repair_path.exists() or repair_path.is_symlink():
        if kind.suffix != SPEC_REVIEW.suffix or later:
            return []
        try:
            _read_repair(repair_path)
        except _UnreadableJSON:
            broken_repair = True
        else:
            if effective(review_dir)[0] == "completed":
                decision_target(review_dir)
                return [{"operation": "decide", "when": "補正済みの結果が有効", "effect": "採否を記録する"}]
            return []
    if kind.suffix == DESIGN_REVIEW_SUFFIX and "plan_review_dir" not in stored and ledger_dir(spec_path).exists():
        return []
    recovery = record.get("recovery")
    current_sha256 = _sha256(read_document(request))
    current_head: str = implement.head(Path(request.repository))
    if recovery == "rerequestable":
        history = _rerequest_history(review_dir)
        if later or history == "unknown":
            return []
        if current_head == request.revision:
            if history == "unused":
                return [_rerequest_option()]
            entries = _failure_entries(kind, review_dir, stored, record, closed=stop_confirmed_later(review_dir))
            operations, _ = _failure_plan(_FailureCause("spec_changed"), entries)
            return operations
    if recovery not in {"repairable", "retryable"} and not (
        recovery == "rerequestable" and record.get("rejection") is not None
    ):
        return []
    if current_sha256 != spec_sha256 or current_head != request.revision:
        if later or broken_repair:
            return []
        return [{"operation": "review", "when": "変更後の Spec と HEAD で依頼を作る", "effect": "新しくレビューする"}]
    options: list[dict[str, str]] = []
    if kind.suffix == SPEC_REVIEW.suffix and recovery == "repairable" and not later:
        options.append(
            {"operation": "repair", "when": "候補が原文の補正結果と一致する", "effect": "補正済みの候補を記録する"}
        )
    if (
        not broken_repair
        and _format_retry_available(review_dir, stored)
        and not _retry_blocked_by_later(later, review_dir, pending=pending)
    ):
        options.append(
            {
                "operation": "retry",
                "when": "元の割り当てと新しい runner 出力先を使う",
                "effect": "同じ担当に再依頼する",
            }
        )
    if not options and not broken_repair:
        options.extend(_format_continue_options(kind, review_dir, stored, pending=pending))
    return options


def _format_exhausted_options(
    kind: _ReviewFamily,
    review_dir: Path,
    stored: dict[str, Any],
    record: dict[str, Any],
    *,
    pending: _PendingFailure | None = None,
) -> list[_Operation]:
    with suppress(*_ADMISSION_ERRORS):
        return [
            option
            for option in _operation_options(kind, review_dir, stored, record, pending=pending)
            if option["operation"] == "review_continue"
        ]
    return []


# --- 形式の復旧に回さない失敗の案内 --------------------------------------------------------------------------------


_CAUSE_ORDER = (
    "stop_unconfirmed",
    "sensitive",
    "awaiting_human",
    "unsupported",
    "interrupted",
    "preparation",
    "setup",
    "rate_limit",
    "reviewer_wrote",
    "unauditable",
    "outside_changes",
    "response_unsaved",
    "spec_unreadable",
    "spec_changed",
    "request_mismatch",
    "incomplete",
    "transient",
    "unclassified",
)
_TRANSIENT_STATES = {"timed_out", "response_failed", "launch_failed", "missing_result", "invalid_result"}


@dataclass(frozen=True)
class _FailureAttempt:
    number: int
    saved: dict[str, Any]
    diagnostic: dict[str, Any]

    @property
    def agent(self) -> str | None:
        return self.saved.get("agent_id")

    @property
    def state(self) -> str:
        return self.saved["state"]


@dataclass(frozen=True)
class _FailureCause:
    kind: str
    reason: str | None = None
    attempt: _FailureAttempt | None = None
    informational: bool = False

    def as_dict(self, role: str, last_state: str | None) -> dict[str, Any]:
        attempt = self.attempt
        state = last_state if attempt is not None else None
        return {
            "kind": self.kind,
            "agent_id": attempt.agent if attempt is not None else None,
            "attempt": attempt.number if attempt is not None else None,
            "reason": self.reason,
            "signature": f"d:{role}:{self.kind}" + (f".{state}" if state is not None else ""),
        }


def _failure_attempts(record: dict[str, Any]) -> list[_FailureAttempt]:
    batch = _object_or_empty(record.get("batch"))
    items: list[object] = record.get("diagnostics") or []
    attempts: list[_FailureAttempt] = []
    for outcome in batch.get("results", []):
        for raw in _object_or_empty(outcome).get("attempts", []):
            index = len(attempts)
            saved = _object_or_empty(raw)
            diagnostic = _object_or_empty(items[index]) if index < len(items) else {}
            if diagnostic.get("agent_id") != saved.get("agent_id") or diagnostic.get("state") != saved.get("state"):
                diagnostic = {}
            attempts.append(_FailureAttempt(index + 1, saved, diagnostic))
    return attempts


def _attempt_recovery_block(attempt: _FailureAttempt, *, unresolved: bool, check_diagnostic: bool) -> str | None:
    saved = attempt.saved
    cause = attempt.diagnostic.get("cause")
    if unresolved and saved.get("stop_confirmed") is False:
        return "stop_unconfirmed"
    if saved.get("sensitive_paths"):
        return "sensitive"
    if (
        attempt.state in _AWAITING_STATES
        or saved.get("denied_tools")
        or (check_diagnostic and cause in ("authentication", "approval"))
    ):
        return "awaiting_human"
    if cause == "reviewer_wrote":
        return "reviewer_wrote"
    return None


def _attempt_failure(
    attempt: _FailureAttempt, *, last: bool, unresolved: bool, diagnostic_missing: bool
) -> tuple[str | None, bool]:
    block = _attempt_recovery_block(attempt, unresolved=unresolved, check_diagnostic=last)
    if block is not None:
        return block, block == "awaiting_human" and not last
    state = attempt.state
    diagnostic = attempt.diagnostic
    cause = diagnostic.get("cause")
    if state in {"unsupported", "interrupted"}:
        return state, False
    if diagnostic.get("preparation_diagnostic") is not None:
        return "preparation", False
    if last and (
        cause in {"launcher_setup", "sandbox"}
        or _object_or_empty(diagnostic.get("launcher_preflight")).get("kind") == "setup"
    ):
        return "setup", False
    if last and cause == "rate_limit":
        return "rate_limit", False
    if state in _TRANSIENT_STATES:
        return ("unclassified" if diagnostic_missing else "transient"), False
    return None, False


def _reason_failure(reason: str, attempts: list[_FailureAttempt], *, has_format_errors: bool) -> _FailureCause | None:
    if reason == UNEXPECTED_RESULTS:
        return _FailureCause("unauditable", reason)
    for attempt in reversed(attempts):
        if reason == f"{attempt.agent} changed its worktree although the role does not write":
            return _FailureCause("reviewer_wrote", reason, attempt)
        if reason in {
            f"the worktree of {attempt.agent} is missing, so its changes cannot be audited",
            f"the worktree of {attempt.agent} cannot be read with git",
        }:
            return _FailureCause("unauditable", reason, attempt)
    if reason.endswith(" changed its worktree although the role does not write"):
        return _FailureCause("reviewer_wrote", reason)
    if reason.startswith("the worktree of ") and reason.endswith(
        (" is missing, so its changes cannot be audited", " cannot be read with git")
    ):
        return _FailureCause("unauditable", reason)
    if reason.startswith("outside_changes:"):
        return _FailureCause("outside_changes", reason)
    cause = {
        "response_unsaved": "response_unsaved",
        SPEC_UNREADABLE: "spec_unreadable",
        SPEC_CHANGED: "spec_changed",
        REQUEST_MISMATCH: "request_mismatch",
        INCOMPLETE: "incomplete",
    }.get(reason)
    if cause is not None:
        return _FailureCause(cause, reason)
    if reason.startswith(("denied_tools:", "awaiting:", "sensitive_paths:")):
        # 該当する試行に帰属させるため、理由の行だけから別の原因は作らない。
        return None
    if reason.startswith("invalid_result:"):
        return None if has_format_errors else _FailureCause("transient", reason)
    if reason in {"response_too_large", "unreadable_response", "ambiguous_response"}:
        return None  # 併記された形式の不備は review-format の対象
    return _FailureCause("unclassified", reason)


def _outside_changes(record: dict[str, Any]) -> bool:
    return bool(record.get("outside_changes") or _object_or_empty(record.get("batch")).get("outside_changes"))


def _resubmit_safe(
    stored: dict[str, Any],
    record: dict[str, Any],
    *,
    review_dir: Path | None = None,
    check_all_blockers: bool = True,
) -> bool:
    """通常の再依頼では停止と書き込み違反を確認し、形式の門の例外などでは全項目を確認する。"""
    mode = stored.get("mode")
    reasons = record.get("reasons")
    if mode not in ("self", "external") or record.get("mode") != mode or not isinstance(reasons, list):
        return False
    if check_all_blockers and (not isinstance(record.get("outside_changes"), list) or _outside_changes(record)):
        return False
    blocked_reasons = (
        {"reviewer_wrote", "unauditable", "outside_changes"} if check_all_blockers else {"reviewer_wrote"}
    )
    for reason in cast(list[object], reasons):
        if not isinstance(reason, str):
            return False
        cause = _reason_failure(reason, [], has_format_errors=record.get("format") is not None)
        if cause is not None and cause.kind in blocked_reasons:
            return False
    if mode == "self":
        return True

    closed = review_dir is not None and stop_confirmed_later(review_dir)
    unstopped = record.get("stop_unconfirmed")
    summaries = record.get("attempts")
    diagnostics = record.get("diagnostics")
    if not isinstance(unstopped, list) or not isinstance(summaries, list) or not isinstance(diagnostics, list):
        return False
    if not closed and (
        unstopped
        or any(_object_or_empty(item).get("stop_confirmed") is not True for item in cast(list[object], summaries))
    ):
        return False
    if record.get("batch") is None:
        return not summaries and not diagnostics and (closed or _no_runner_attempts(stored))
    batch = _object_or_empty(record.get("batch"))
    results = batch.get("results")
    if not isinstance(results, list) or not results:
        return False
    if check_all_blockers and not isinstance(batch.get("outside_changes"), list):
        return False
    for result in cast(list[object], results):
        items = _object_or_empty(result).get("attempts")
        if not isinstance(items, list):
            return False
        for raw in cast(list[object], items):
            saved = _object_or_empty(raw)
            if (
                not isinstance(saved.get("agent_id"), str)
                or not isinstance(saved.get("state"), str)
                or type(saved.get("stop_confirmed")) is not bool
            ):
                return False
            if check_all_blockers and (
                not isinstance(saved.get("sensitive_paths"), list) or not isinstance(saved.get("denied_tools"), list)
            ):
                return False
    attempts = _failure_attempts(record)
    if len(attempts) != len(cast(list[object], summaries)) or len(attempts) != len(cast(list[object], diagnostics)):
        return False
    if not check_all_blockers:
        return all(
            (closed or attempt.saved.get("stop_confirmed") is True)
            and isinstance(cause := attempt.diagnostic.get("cause"), str)
            and cause != "reviewer_wrote"
            for attempt in attempts
        )
    return all(
        isinstance(attempt.diagnostic.get("cause"), str)
        and _attempt_recovery_block(attempt, unresolved=not closed, check_diagnostic=True) is None
        for attempt in attempts
    )


def _failure_causes(
    record: dict[str, Any], attempts: list[_FailureAttempt], *, unresolved: bool, stopped_or_not_started: bool
) -> list[_FailureCause]:
    reasons: list[str] = record.get("reasons", [])
    stop_reasons = [
        reason for reason in reasons if reason.startswith(("stop_unconfirmed:", "the runner did not finish"))
    ]
    runner_reason = next((reason for reason in reasons if reason.startswith("runner: ")), None)
    diagnostic_missing = record.get("diagnostics", []) is None
    causes: list[_FailureCause] = []
    last_classified = False
    for attempt in attempts:
        last = attempt.number == len(attempts)
        kind, informational = _attempt_failure(
            attempt, last=last, unresolved=unresolved, diagnostic_missing=diagnostic_missing
        )
        if kind is None:
            continue
        last_classified = last
        reason = runner_reason if last else None
        if kind == "stop_unconfirmed" and stop_reasons:
            reason = stop_reasons[0]
        elif kind == "awaiting_human":
            reason = next(
                (
                    line
                    for line in reasons
                    if line == f"awaiting: {attempt.agent}: {attempt.state}"
                    or (line.startswith("denied_tools:") and attempt.saved.get("denied_tools"))
                ),
                reason,
            )
        elif kind == "sensitive":
            reason = next((line for line in reasons if line.startswith("sensitive_paths:")), reason)
        causes.append(_FailureCause(kind, reason, attempt, informational))
    if unresolved and not any(cause.kind == "stop_unconfirmed" for cause in causes):
        causes.append(_FailureCause("stop_unconfirmed", stop_reasons[0] if stop_reasons else None))
    for reason in reasons:
        if reason == runner_reason or reason in stop_reasons:
            continue
        cause = _reason_failure(reason, attempts, has_format_errors=record.get("format") is not None)
        if cause is not None:
            if diagnostic_missing and cause.kind == "transient":
                cause = _FailureCause("unclassified", reason)
            causes.append(cause)
    if runner_reason is not None and not last_classified:
        state = runner_reason.removeprefix("runner: ").split(";", 1)[0]
        if state in _TRANSIENT_STATES and not diagnostic_missing:
            causes.append(_FailureCause("transient", runner_reason))
        elif state in {"unsupported", "interrupted"} or state in _AWAITING_STATES:
            causes.append(_FailureCause("awaiting_human" if state in _AWAITING_STATES else state, runner_reason))
        else:
            causes.append(_FailureCause("unclassified", runner_reason))
    if _outside_changes(record) and not any(cause.kind == "outside_changes" for cause in causes):
        causes.append(_FailureCause("outside_changes"))
    if not causes or all(cause.informational for cause in causes):
        # runner が戻らなかった記録は、停止済み、または試行が無いと確かめた場合に限り再依頼できる。
        if stopped_or_not_started and not any(reason not in stop_reasons for reason in reasons):
            causes.append(_FailureCause("transient"))
        else:
            causes.append(_FailureCause("unclassified"))
    return sorted(causes, key=lambda cause: _CAUSE_ORDER.index(cause.kind))


_Operation = dict[str, str]
# 操作を保留する理由があっても、最終停止の根拠が未確定なことがある。
_Stop = tuple[int | None, str]
_ADMISSION_ERRORS = (ReviewInputError, OSError, subprocess.SubprocessError)


def _operation(name: str, when: str, effect: str) -> _Operation:
    return {"operation": name, "when": when, "effect": effect}


@dataclass(frozen=True)
class _FailureEntries:
    external: bool
    review: bool
    review_continue: bool
    retry: _Operation | None
    closed: bool
    review_unsafe: bool = False
    resubmits_remaining: int = RESUBMIT_LIMIT
    resubmit_limit_reached: bool = False
    rerequest_history: Literal["unused", "used", "unknown"] | None = None
    spec_changed_safe: bool = False
    rejection: AdmissionRejected | None = None


def _failure_entries(
    kind: _ReviewFamily, review_dir: Path, stored: dict[str, Any], record: dict[str, Any], *, closed: bool
) -> _FailureEntries:
    external = stored.get("mode") == "external"
    can_review = can_continue = False
    retry = None
    try:
        request = _stored_request(stored)
        ledger = _attempt_ledger(kind, review_dir, stored, Path(request.spec_path))
        later = _later_reviews(ledger, review_dir)
        assignment = Assignment.model_validate(stored.get("assignment"))
        reason: str | None = _object_or_empty(stored.get("assignment_change")).get("reason")
    except ReviewInputError, OSError, ValidationError:
        return _FailureEntries(external, False, False, None, closed)
    reconfirm_ledger = ledger if "plan_review_dir" in stored else None
    pending = _PendingFailure(review_dir.resolve(), record)
    rejection = None
    limit_reached = review_unsafe = False
    remaining = RESUBMIT_LIMIT
    try:
        round_, _ = _review_admission(
            kind, request, assignment, reason, pending=pending, reconfirm_ledger=reconfirm_ledger
        )
        remaining = max(0, RESUBMIT_LIMIT - _resubmit_count(ledger, round_, assignment, request))
    except AdmissionRejected as error:
        rejection = error
        limit_reached = error.check == "resubmit_limit"
        review_unsafe = (
            error.check == "resubmit_unsafe" and error.target_dir is not None and pending.matches(error.target_dir)
        )
    except _ADMISSION_ERRORS:
        pass
    else:
        can_review = True
    if reconfirm_ledger is None and not later and (not external or record.get("batch") is not None or closed):
        try:
            _review_admission(kind, request, assignment, reason, pending=pending, new_context=True)
        except _ADMISSION_ERRORS:
            pass
        else:
            can_continue = True
    retry_of = stored.get("retry_of")
    if closed and isinstance(retry_of, str) and REVIEW_DIR.fullmatch(retry_of):
        original = ledger / retry_of
        with suppress(*_ADMISSION_ERRORS):
            retry = next(
                (
                    option
                    for option in _operation_options(
                        kind, original, _request_of(original), _result_record(original), pending=pending
                    )
                    if option["operation"] == "retry"
                ),
                None,
            )
            if retry is not None:
                retry = {
                    **retry,
                    "when": f"{original} の記録で、停止を確認済み、Spec と HEAD が依頼のまま。"
                    f"監査可能な checkout を使う。{retry['when']}（閉じた後の依頼として数える）",
                }
    history = (
        _rerequest_history(review_dir)
        if record.get("recovery") == "rerequestable" or SPEC_CHANGED in record.get("reasons", [])
        else None
    )
    return _FailureEntries(
        external,
        can_review,
        can_continue,
        retry,
        closed,
        rejection=rejection,
        review_unsafe=review_unsafe,
        resubmits_remaining=remaining,
        resubmit_limit_reached=limit_reached,
        rerequest_history=history,
        spec_changed_safe=history is not None and _resubmit_safe(stored, record, review_dir=review_dir),
    )


def _failure_plan(
    cause: _FailureCause, entries: _FailureEntries, *, continue_after_write: bool = False
) -> tuple[list[_Operation], _Stop | None]:
    """各原因の操作と、その原因で操作が残らない場合の停止条件を返す。"""
    ops: list[_Operation] = []
    cleanup = False
    retry = None
    review_when = ""
    continue_when = ""
    stop: _Stop = (None, "レビューを開始できない原因と、委任内で解消する方法を調べる")
    attempt = cause.attempt
    diagnostic = attempt.diagnostic if attempt is not None else {}
    match cause.kind:
        case "sensitive":
            review_when = "機微な出力を使わず、必要なら依頼の入力から秘密を除いた"
            stop = (3, "機微な出力を隔離したまま、出力を再利用せずに再依頼できない")
            if entries.review:
                ops.append(
                    _operation(
                        "isolate_sensitive",
                        "機微な領域を消さず保持でき、複製・公開しない",
                        "cleanup の retained に領域を残し、最終報告にパスを記す",
                    )
                )
        case "awaiting_human":
            stop = (2, "認証・承認の状態を確かめる正規の経路は無い。呼び出しの誤りでなければ人の対応が必要")
            if entries.review:
                ops.append(
                    _operation(
                        "reobserve",
                        "値を表示せず、with_keys.py の経由、env の変数名、前回と同じ設定・ランチャー、"
                        "denied_tools が依頼・設定で許可すべきでない操作かを照合する",
                        "司令塔の誤りだけを直す。env の修正は誤りと確かめた場合に限り "
                        "SESSION 内の写しを --template に渡す",
                    )
                )
                cleanup, review_when = True, "司令塔の呼び出し・依頼の誤りを確認して直した"
        case "unsupported":
            review_when = (
                "runtime・command と adapter の対応、割り当て済み fallback、最後の state・cause を調べ、"
                "司令塔の --template の誤りなら SESSION 内の写しで直した（担当・既定設定は変えない）"
            )
            stop = (4, "固定した担当で対応済みの経路が無い")
        case "interrupted":
            stop = (4, "利用者が中断したか、司令塔・ホストによる中断と確かめられない")
            if continue_after_write:
                return [
                    _operation(
                        "interrupted_owner",
                        "司令塔・ホストによる中断だと確かめた",
                        "利用者による中断なら補足付きの再依頼も行わない",
                    )
                ], None
            if entries.review:
                ops.append(
                    _operation("interrupted_owner", "利用者の中断でないことを照合する", "中断した主体を確かめる")
                )
                cleanup, review_when = True, "司令塔・ホストによる中断だと確かめた"
        case "preparation":
            reason = _object_or_empty(diagnostic.get("preparation_diagnostic")).get("reason")
            stop = (3, "この run の領域・資源だけを修正して再依頼できない（review が開始条件を満たさない）")
            if reason in {"destination_exists", "destination_invalid"}:
                ops.append(
                    _operation(
                        "fix_runner_dir",
                        "この run の新しい出力先を確保できる",
                        "存在しないパスを runner の出力先にする",
                    )
                )
                review_when = "新しい出力先を用意した"
            elif reason == "permission_denied":
                ops.append(
                    _operation("fix_runner_dir", "出力先がこの run の SESSION の下にある", "自分の出力先の権限を直す")
                )
                review_when = "この run の出力先の権限を直した"
            elif reason == "revision_invalid":
                ops.append(
                    _operation("fix_input", "最初に採用した SHA を照合できる", "依頼の revision を確認して直す")
                )
                review_when = "依頼の revision を最初に採用した SHA と照合した"
            elif reason in {"already_registered", "lock_held", "registration_unreadable"}:
                ops.append(
                    _operation(
                        "fix_runner_dir",
                        "登録・ロックがこの run の資源だと監査で確かめた",
                        "確認済みの登録・ロックだけを外す",
                    )
                )
                review_when = "この run が所有する登録・ロックを外した"
            else:
                return _failure_plan(_FailureCause("transient"), entries)
        case "setup":
            preflight = _object_or_empty(diagnostic.get("launcher_preflight"))
            action = preflight.get("next_action")
            detail = f"（診断の next_action: {action}）" if isinstance(action, str) else ""
            stop = (None, f"起動設定と委任の範囲を確認し、修復方法を検討する{detail}")
            script = preflight.get("setup_script")
            launcher = preflight.get("launcher")
            if (
                entries.review
                and preflight.get("repair") == "setup_provider"
                and isinstance(script, str)
                and isinstance(launcher, str)
                and diagnostics.is_provider_setup_script(script, launcher=launcher)
            ):
                ops.append(
                    _operation(
                        "repair_setup",
                        "利用者がこの run で固定した担当への再依頼を明示し、"
                        "PI_CODING_AGENT_DIR は未設定か既定の $HOME/.pi/agent を指す",
                        f"親の main worktree で zsh scripts/{script} を 1 回実行し、"
                        "with_keys.py 経由の key を値を表示せず照合する",
                    )
                )
                cleanup, review_when = True, "許可された provider の設定を修復し、key の受け渡しを確認した"
        case "rate_limit":
            stop = (
                2,
                "停止済みの試行で予算と期限内のリセット時刻を確かめられないか、人が上限・残高を解消する必要がある",
            )
            if entries.review:
                ops.append(
                    _operation(
                        "wait",
                        "停止済みの試行のログにリセット時刻があり、役割の期限と Issue の予算内",
                        "リセット時刻を過ぎるまで待つ（予算を超える場合は条件 1 で止める）",
                    )
                )
                cleanup, review_when = True, "リセット時刻を過ぎた"
        case "reviewer_wrote":
            stop = (3, "試行の変更を保全し、読み取り専用の条件を補足して再依頼できない")
            cleanup = True
            continue_when = "試行の commit を ref に保全し、読み取り専用の役割であることを context に足す"
        case "unauditable":
            cleanup, review_when = True, "停止と作業領域の帰属を確かめ、作業領域を作り直せる"
            stop = (3, "停止・作業領域の帰属を確かめられない")
        case "outside_changes":
            cleanup, review_when = True, "一覧の登録と変更元を照合し、この run が所有する登録だけを保全して外した"
            stop = (3, "他者の登録か、登録・変更元の所有を確かめられない")
        case "response_unsaved":
            ops.append(
                _operation("fix_storage", "review_dir の容量・権限をこの run で直せる", "結果を保存できる領域に戻す")
            )
            cleanup, review_when = True, "保存先を直して元の所見を確認した"
            stop = (3, "保存先を直した後の review が開始条件を満たさない")
        case "spec_unreadable":
            ops.append(_operation("fix_input", "依頼の Spec のパスと所有を確認できる", "Spec を読み直せるようにする"))
            review_when = "依頼の Spec を読み直せる"
            stop = (3, "依頼の Spec を読み直せないか、読み直せても review が開始条件を満たさない")
        case "spec_changed":
            if entries.rerequest_history == "unknown":
                return [], (3, "依頼の履歴を確かめられない。連鎖の記録を読み直して照合する")
            # rerequest が必要な場合は共通の開始判定が通常の review を案内させない。
            if entries.spec_changed_safe:
                review_when = "司令塔がこの run のレビュー中に行った編集と照合した。現在の Spec を使う"
            stop = (3, "Spec の変化を司令塔自身の編集と確認できない")
        case "incomplete":
            incomplete = "reported_incomplete と依頼を照合し、実際に不足した点を確かめた"
            cleanup = True
            continue_when = f"{incomplete}上で、根拠のある補足を context に足す"
            if not entries.external:
                review_when = f"{incomplete}上で、同じ self の作業を続ける"
            stop = (1, "未完了を解消するための新しい補足を組み立てられないか、その再依頼を出せない")
        case "transient" | "request_mismatch":
            cleanup = True
            retry = entries.retry
            if retry is None and (
                entries.resubmit_limit_reached or (cause.kind == "transient" and continue_after_write)
            ):
                # 他の原因で review_continue が残るかを、すべての原因を確認してから判定する。
                return [], None
            if retry is None:
                review_when = (
                    f"同じ依頼の依頼し直しは {RESUBMIT_LIMIT} 回まで"
                    f"（残り {entries.resubmits_remaining} 回）。予算内である"
                )
                if entries.closed:
                    review_when += "（閉じた後の依頼として数える）"
                if cause.kind == "request_mismatch":
                    review_when += "。前の結果は採用しない"
            stop = (None, "review と retry の開始条件を確かめ、不備を解消する")
        case _:
            stop = (None, "原因を分類できない。diagnostic_error と試行の停止結果を確認する")

    launch: list[_Operation] = []
    if retry is not None:
        launch.append(retry)
    if review_when and entries.review:
        when = f"{review_when}。"
        if entries.external:
            when += "監査可能な checkout と新しい --runner-dir を使い、revision が HEAD と一致する"
        else:
            when += "revision が HEAD と一致する"
        launch.append(_operation("review", when, "担当を変えずに新しく依頼する"))
    if continue_when and entries.review_continue:
        when = f"{continue_when}。連鎖内で未使用の context で、revision が HEAD と一致する"
        if entries.external:
            when += "。cleanup 後に runner の領域が残っていない。監査可能な checkout と新しい --runner-dir を使う"
        launch.append(_operation("review_continue", when, "同じ担当に補足付きで依頼する"))
    # 再依頼への前準備だけを案内して、停止条件を隠さない。Spec を読み直せない場合も開始の検査で止まる。
    if not launch:
        return [], stop
    if cleanup and entries.external:
        ops.append(
            _operation("cleanup", "停止と領域の帰属を確かめた", "試行の commit・応答を保全し、所有する領域を片付ける")
        )
    return ops + launch, None


def failure_guidance(
    review_dir: Path, record: dict[str, Any], kind: _ReviewFamily = SPEC_REVIEW
) -> dict[str, Any] | None:
    """記録を変更せず、この失敗の原因と今の開始条件に合う操作を求める。"""
    if record.get("state") != "failed" or record.get("recovery") is not None:
        return None
    stored = _request_of(review_dir)
    repair = review_dir / "repair.json"
    if kind.suffix == SPEC_REVIEW.suffix and (repair.exists() or repair.is_symlink()):
        if _effective(review_dir, stored, record)[0] == "completed":
            return None
    attempts = _failure_attempts(record)
    closed = stop_confirmed_later(review_dir)
    unresolved = _stop_unresolved(review_dir, record)
    external = stored.get("mode") == "external"
    no_batch = external and record.get("batch") is None
    no_attempts = no_batch and not closed and not unresolved and _no_runner_attempts(stored)
    causes = _failure_causes(record, attempts, unresolved=unresolved, stopped_or_not_started=closed or no_attempts)
    operations: list[_Operation] = []
    stop: _Stop | None = None
    admission: dict[str, Any] = {}
    if unresolved:
        operations.append(
            _operation(
                "close",
                "停止の根拠を確認できる。確認できなければ条件 3 で止める",
                "停止を確かめて記録を閉じ、explain で残りの原因を読む",
            )
        )
    elif no_batch and not (closed or no_attempts):
        # owner の無い古い記録では既存の起動ガードは止めないが、停止や試行なしを推測して再依頼を案内しない。
        stop = (3, "試行の停止、または試行が無いことを確かめられない")
    else:
        entries = _failure_entries(kind, review_dir, stored, record, closed=closed)
        continue_after_write = (
            entries.review_unsafe
            and entries.review_continue
            and any(cause.kind == "reviewer_wrote" and not cause.informational for cause in causes)
        )
        stops: list[_Stop] = []
        for cause in causes:
            if cause.informational:
                continue
            options, blocked = _failure_plan(cause, entries, continue_after_write=continue_after_write)
            if blocked is not None:
                stops.append(blocked)
            operations.extend(option for option in options if option not in operations)
        if (
            entries.resubmit_limit_reached
            and any(cause.kind in {"transient", "request_mismatch"} for cause in causes)
            and not any(option["operation"] in {"review_continue", "retry"} for option in operations)
        ):
            stops.append((1, f"同じ依頼の依頼し直しが上限の {RESUBMIT_LIMIT} 回に達した。原因を変える方法が残らない"))
        # 通常の依頼の拒否は診断として残す。ほかの原因で禁止された操作をここで再び許可しない。
        if rejected := entries.rejection:
            check = rejected.check
            admission = {"check": check, "reason": str(rejected), "operations": rejected.operations}
            if not operations or stops:
                if check in {"invalid_record", "rerequest_history", "unresolved", "checkout_audit", "resubmit_unsafe"}:
                    stops.append((3, f"{check}: 記録・停止・所有を確認し、安全に再依頼できるかを確かめる"))
                elif check == "assignment_change":
                    stops.append((4, "担当の指定と依頼の組み立てを照合し、指定どおり依頼できるかを確かめる"))
                elif check == "format_exhausted" and not rejected.operations:
                    stops.append((1, "形式の再試行が上限に達した。別の是正が可能かを確認する"))
        if stops:
            priority = (3, 2, 4, 1, None)
            stop = min(stops, key=lambda entry: priority.index(entry[0]))
            operations = []
    last_state = attempts[-1].state if attempts else None
    return {
        "causes": [cause.as_dict(kind.role, last_state) for cause in causes],
        **({"admission": admission} if admission else {}),
        "next_operations": operations,
        "stop": {"condition": stop[0], "because": stop[1]}
        if stop is not None
        else {"condition": None, "because": None},
        "takeover": _takeover(external),
        "preserved": _preserved(stored, record, attempts),
    }


def _takeover(external: bool) -> dict[str, Any]:
    return {
        "allowed": False,
        "because": (
            "利用者が指定した担当で独立したレビューを行うため、司令塔や他の担当に置き換えない"
            if external
            else "同じ self が続けるので、別の担当による引き取りではない"
        ),
    }


def _preserved(stored: dict[str, Any], record: dict[str, Any], attempts: list[_FailureAttempt]) -> dict[str, Any]:
    return {
        "runner_dir": stored.get("runner_dir"),
        "response": _object_or_empty(record.get("response")).get("path"),
        "work_dirs": [attempt.saved["work_dir"] for attempt in attempts if attempt.saved.get("work_dir") is not None],
    }


def _unrecorded_summary(
    review_dir: Path, stored: dict[str, Any], record: dict[str, Any], kind: Kind
) -> dict[str, Any]:
    attempts = _failure_attempts(record)
    preserved = _preserved(stored, record, attempts)
    external = stored.get("mode") == "external"
    reasons: list[str] = record["reasons"]
    if "response_unsaved" not in reasons:
        reasons = [*reasons, "response_unsaved"]
    failure: dict[str, Any] | None = None
    # 保存できなかったことも含めて分類する。依頼の記録も読めなくなった場合は手元の所見を返す。
    with suppress(Exception):
        failure = failure_guidance(
            review_dir, {**record, "state": "failed", "recovery": None, "reasons": reasons}, kind
        )
    if failure is None:
        storage = _FailureCause("response_unsaved", "response_unsaved")
        failure = {
            "causes": [storage.as_dict(kind.role, None)],
            "stop": {"condition": 3, "because": "依頼の記録を読めず、停止・所有・監査の根拠を確かめられない"},
            "takeover": _takeover(external),
            "preserved": preserved,
        }

    # review.json が無いまま cleanup や再起動には進めない。
    operations: list[_Operation] = []
    if not any(cause["kind"] == "stop_unconfirmed" for cause in failure["causes"]):
        operations.append(
            _operation(
                "fix_storage",
                "review_dir の容量・権限をこの run で直せる",
                "保存先を直して要約を照合する" if external else "保存先を直して同じ self の結果を submit し直す",
            )
        )
    if external:
        operations.append(
            _operation(
                "close",
                "保存先を直して停止の根拠を確認でき、review.json が無い",
                "停止を確かめて記録を補い、元の要約と照合する",
            )
        )
    failure["next_operations"] = operations
    return {
        "state": "failed",
        "recorded": False,
        "review_dir": str(review_dir),
        "reasons": reasons,
        "outside_changes": record["outside_changes"],
        "attempts": [
            {
                "agent_id": attempt.agent,
                "state": attempt.state,
                "stop_confirmed": attempt.saved.get("stop_confirmed"),
                "sensitive": bool(attempt.saved.get("sensitive_paths")),
                "denied_tools": attempt.saved.get("denied_tools", []),
            }
            for attempt in attempts
        ],
        "causes": [attempt.diagnostic["cause"] for attempt in attempts if attempt.diagnostic.get("cause") is not None],
        "preserved": preserved,
        "failure": failure,
    }


def _write_result(
    review_dir: Path, stored: dict[str, Any], record: dict[str, Any], kind: Kind
) -> dict[str, Any] | None:
    try:
        record["failure"] = failure_guidance(review_dir, record, kind)
    except Exception:
        # 後続の操作を案内できなくても、試行の結果と失敗の根拠は残す。
        record["failure"] = None
    try:
        _write_new(review_dir / "review.json", record)
    except OSError:
        return _unrecorded_summary(review_dir, stored, record, kind)
    return None


def explain(review_dir: Path, kind: Kind = SPEC_REVIEW) -> dict[str, Any]:
    stored = _request_of(review_dir)
    record = _result_record(review_dir)
    state = record.get("state")
    if state not in ("failed", "completed"):
        raise ReviewInputError("the review has an unknown state")
    recovery = record.get("recovery")
    repair = review_dir / "repair.json"
    if state == "failed" and kind == SPEC_REVIEW and (repair.exists() or repair.is_symlink()):
        state, _ = _effective(review_dir, stored, record)
    summary = {
        "review_dir": str(review_dir),
        "state": state,
        "recovery": recovery,
        "failure": failure_guidance(review_dir, record, kind) if state == "failed" else None,
    }
    if (
        state == "failed"
        and recovery in {"repairable", "retryable"}
        and not _format_retry_available(review_dir, stored)
    ):
        summary["rejection"] = {
            **_object_or_empty(record.get("rejection")),
            "next_operations": _format_exhausted_options(kind, review_dir, stored, record),
        }
    return summary


def _operation_rejection(
    kind: Kind,
    review_dir: Path | None,
    operation: str,
    error: Exception,
    *,
    candidate_path: Path | None = None,
    current_operations: list[_Operation] | None = None,
) -> ReviewRejected:
    reason = failure_reason(error)
    target: dict[str, object] = {}
    if review_dir is not None:
        target.update(review_dir=str(review_dir), review_id=None, round=None)
    errors = error.errors if isinstance(error, _CandidateError) else [_format_error(operation, "(root)", reason)]
    preserved: list[dict[str, object]] = []
    next_operations: list[dict[str, str]] = []
    rejection: dict[str, Any] = {
        "scope": "operation",
        "target": target,
        "errors": errors,
        "preserved": preserved,
        "next_operations": next_operations if current_operations is None else current_operations,
    }
    if candidate_path is not None and (data := _read_regular(candidate_path, RESPONSE_LIMIT)) is not None:
        preserved.append({"kind": "candidate", "path": str(candidate_path), "sha256": _sha256(data)})
    if review_dir is None:
        return ReviewRejected(reason, rejection)
    # 記録の読み取りに失敗しても、元の拒否の理由は隠さない。
    with suppress(ReviewInputError, OSError, subprocess.SubprocessError):
        stored = _request_of(review_dir)
        target.update(review_id=stored.get("review_id"), round=stored.get("round"))
        record = _result_record(review_dir)
        response = _object_or_empty(record.get("response"))
        if response.get("path") is not None:
            preserved.append({"kind": "response", "path": response["path"], "sha256": response.get("sha256")})
        retry_of = stored.get("retry_of")
        if isinstance(retry_of, str):
            with suppress(TypeError):
                rejection["history"] = _retry_history(review_dir, retry_of, record)
        if current_operations is None:
            next_operations.extend(_operation_options(kind, review_dir, stored, record))
    return ReviewRejected(reason, rejection)


def decision_target(review_dir: Path) -> Path:
    """採否を書く先（decisions.json、または next が stop 後の決め直しなら redecision.json）を返す。"""
    decisions_path = review_dir / "decisions.json"
    redecision_path = review_dir / "redecision.json"
    if decisions_path.is_symlink() or redecision_path.is_symlink():
        raise ReviewInputError("decision records must not be symbolic links")
    if not decisions_path.exists():
        return decisions_path
    if not decisions_path.is_file():
        raise ReviewInputError("decisions.json must be a regular file")
    record: Any = _read(decisions_path)
    if (
        isinstance(record, dict)
        and cast(dict[str, Any], record).get("next") == "stop"
        and not redecision_path.exists()
    ):
        return redecision_path
    raise ReviewInputError("this review already has decisions")


def effective_decisions(review_dir: Path) -> dict[str, Any] | None:
    """実効の採否（redecision.json があればそれ、無ければ decisions.json、どちらも無ければ None）を返す。"""
    decisions_path = review_dir / "decisions.json"
    redecision_path = review_dir / "redecision.json"
    if decisions_path.is_symlink() or redecision_path.is_symlink():
        raise ReviewInputError("decision records must not be symbolic links")
    for path in (redecision_path, decisions_path):
        if path.exists():
            if not path.is_file():
                raise ReviewInputError(f"{path.name} must be a regular file")
            data: Any = _read(path)
            if not isinstance(data, dict):
                raise ReviewInputError(f"{path.name} must be a JSON object")
            return cast(dict[str, Any], data)
    return None


def _blocking_design_review(spec_path: Path) -> Path | None:
    """最初の Spec レビューを止める、未解決の設計レビューの記録を返す。

    新しい順に見て、最初に採否のあるレビューが continue で recheck が偽なら採否の門は閉じている。
    結果が無いか停止を確かめていないレビューは、採否の門が閉じていても拒否する。
    """
    design_ledger = ledger_dir(spec_path, _DESIGN_FAMILY)
    if design_ledger.is_symlink():
        raise AdmissionRejected(
            "the design review directory must not be a symbolic link",
            check="invalid_record",
            blocking_ledger=design_ledger,
        )
    gate_closed = False
    for review_dir in reversed(_reviews(design_ledger)):
        review_path = review_dir / "review.json"
        if review_path.is_symlink() or (review_path.exists() and not review_path.is_file()):
            raise AdmissionRejected(
                "the design review gate is not resolved: the last design review has no decisions, "
                "a recheck is pending, or the stopped review is not redecided",
                check="invalid_record",
                target_dir=review_dir,
                blocking_ledger=design_ledger,
            )
        if not review_path.is_file():
            return review_dir
        try:
            record = _read_object(review_path)
            if _stop_unresolved(review_dir, record):
                return review_dir
        except (ReviewInputError, OSError) as error:
            raise AdmissionRejected(
                failure_reason(error), check="invalid_record", target_dir=review_dir, blocking_ledger=design_ledger
            ) from None
        if gate_closed or record.get("state") != "completed":
            continue
        decisions = _admission_decisions(review_dir, blocking_ledger=design_ledger)
        if decisions is None or decisions.get("next") != "continue" or decisions.get("recheck", False):
            return review_dir
        gate_closed = True
    return None


def stopped_decisions(review_dir: Path) -> dict[str, Any]:
    """決め直しの基準にする、停止の時点の採否（decisions.json）を返す。"""
    record: Any = _read(review_dir / "decisions.json")
    if not isinstance(record, dict):
        raise ReviewInputError("decisions.json must be a JSON object")
    return cast(dict[str, Any], record)


def reflected_items(record: dict[str, Any] | None) -> set[tuple[str, ...]]:
    """採否の記録で Spec に反映した内容の集合を返す。

    指摘は `("finding", 識別子)`、問いは `("question", 番号, 答えの文, 反映先)`。反映先の無い答えと
    理由だけの追記は含めない。
    """
    if record is None:
        return set()
    items: set[tuple[str, ...]] = set()
    entries = record.get("decisions")
    if isinstance(entries, list):
        for entry in cast(list[Any], entries):
            if not isinstance(entry, dict):
                continue
            item = cast(dict[str, Any], entry)
            if item.get("decision") == "adopt":
                items.add(("finding", str(item["id"])))
    answers = record.get("answers")
    if isinstance(answers, list):
        for entry in cast(list[Any], answers):
            if not isinstance(entry, dict):
                continue
            item = cast(dict[str, Any], entry)
            if item.get("decision") == "answered" and item.get("reflected_in") is not None:
                items.add(
                    (
                        "question",
                        str(item["question"]),
                        str(item["answer"]),
                        str(item["reflected_in"]),
                    )
                )
    return items


def check_redecision_reflection(
    current: dict[str, Any] | None,
    stopped: dict[str, Any] | None,
    reflected_sha256: str,
    *,
    baseline_key: str = "reflected_spec_sha256",
) -> None:
    """決め直しで反映した内容が変わったのに、対象文書が停止の時点の版のままなら拒否する。

    反映した内容は、採用した指摘と反映先付きで答えた問いの集合。集合を足した・外した・変えたのどれでも、
    停止の時点の版（decisions.json の baseline_key が指す項目）から変わっていなければ拒否する。
    """
    if stopped is None or reflected_items(current) == reflected_items(stopped):
        return
    baseline = stopped.get(baseline_key)
    if baseline is not None and baseline != reflected_sha256:
        return
    raise ReviewInputError("the reflected items changed in a redecision but the Spec is the stopped version")


def redecision_guidance(next_step: str) -> dict[str, list[_Operation]]:
    if next_step != "stop":
        return {}
    return {
        "next_operations": [
            _operation(
                "decide",
                "利用者に留保された判断かを確認し、needs_judgment を残さず決められる",
                "同じレビューのディレクトリで 1 回だけ決め直す",
            )
        ]
    }


def decide(review_dir: Path, decisions_path: Path) -> dict[str, Any]:
    """司令塔の採否を検証して記録し、次工程を返す。拒否のときは何も記録しない。

    採用した指摘を Spec に反映した後（Spec に採否の節を書くならそれも済ませた後）に呼ぶ。
    この時点の Spec を反映後の版として記録する。next が stop のレビューは、同じディレクトリに
    1 回だけ決め直し（redecision.json、needs_judgment 不可、reflected.md は書かない）を記録できる。
    """
    with reconfirm_attempt(SPEC_REVIEW, review_dir):
        return _decide(review_dir, decisions_path)


def _decide(review_dir: Path, decisions_path: Path) -> dict[str, Any]:
    request = _request_of(review_dir)
    state, result = effective(review_dir)
    if state != "completed" or result is None:
        raise ReviewInputError("decisions need a completed review")
    target = decision_target(review_dir)
    is_redecision = target.name == "redecision.json"
    try:
        decisions = Decisions.model_validate_json(decisions_path.read_bytes()).decisions
    except ValidationError as error:
        raise ReviewInputError(f"invalid decisions: {_fields(error)}") from None
    findings = {finding.id: finding for finding in result.findings}
    identifiers = [decision.id for decision in decisions]
    if len(identifiers) != len(set(identifiers)) or set(identifiers) != set(findings):
        raise ReviewInputError("decisions must cover every finding exactly once")
    current = _read_spec(Path(request["request"]["spec_path"]))
    reflected_sha256 = _sha256(current)
    adopted = [decision.id for decision in decisions if decision.decision == "adopt"]
    if adopted and reflected_sha256 == request["spec_sha256"]:
        raise ReviewInputError("adopted findings are not reflected in the Spec")
    stopped = stopped_decisions(review_dir) if is_redecision else None
    check_redecision_reflection(
        {"decisions": [decision.model_dump(mode="json") for decision in decisions]},
        stopped,
        reflected_sha256,
    )
    judgment = [decision.id for decision in decisions if decision.decision == "needs_judgment"]
    if is_redecision and judgment:
        raise ReviewInputError("redecision cannot leave any finding as needs_judgment")
    important = [identifier for identifier in adopted if findings[identifier].severity == "important"]
    if judgment:
        next_step, reasons = "stop", [f"needs_judgment: {', '.join(judgment)}"]
    elif request["round"] == 1 and important and "plan_review_dir" not in request:
        next_step, reasons = "rereview", [f"important findings adopted: {', '.join(important)}"]
    else:
        next_step, reasons = "plan", []
    if not is_redecision:
        (review_dir / "reflected.md").write_bytes(current)
    _write_new(
        target,
        {
            "decisions": [decision.model_dump(mode="json") for decision in decisions],
            "reviewed_spec_sha256": request["spec_sha256"],
            "reflected_spec_sha256": reflected_sha256,
            "decided_at": _now(),
            "next": next_step,
            "reasons": reasons,
        },
    )
    return {
        "next": next_step,
        "reasons": reasons,
        "review_dir": str(review_dir),
        "reviewed_spec_sha256": request["spec_sha256"],
        "reflected_spec_sha256": reflected_sha256,
        "redecision": is_redecision,
        **redecision_guidance(next_step),
    }


def _last_decided(ledger: Path) -> Path:
    """採否を記録した最後のレビューの記録。無ければ ReviewInputError。"""
    for review_dir in reversed(_reviews(ledger)):
        if (review_dir / "decisions.json").is_file():
            return review_dir
    raise ReviewInputError("a re-review needs a decided previous review")


def _previous(ledger: Path, spec_bytes: bytes) -> dict[str, Any]:
    """再レビューに渡す、直前の採否のあるレビューの指摘・実効の採否と、その版から今の版への差分。"""
    review_dir = _last_decided(ledger)
    state, result = effective(review_dir)
    if state != "completed" or result is None:
        raise ReviewInputError("the previous review has no effective result")
    decisions_record = effective_decisions(review_dir)
    if decisions_record is None:
        raise ReviewInputError("the previous review has no effective decisions")
    decided = {item["id"]: item for item in decisions_record["decisions"]}
    findings = [finding.model_dump(mode="json") for finding in result.findings]
    reviewed = (review_dir / "spec.md").read_bytes().decode("utf-8")
    diff = difflib.unified_diff(
        reviewed.splitlines(keepends=True),
        spec_bytes.decode("utf-8").splitlines(keepends=True),
        fromfile="previously reviewed",
        tofile="current",
    )
    return {
        "decisions": [{"finding": finding, "decision": decided[finding["id"]]} for finding in findings],
        "diff": "".join(diff),
    }


def _close_target(review_path: Path) -> tuple[CloseKind, str | None]:
    if review_path.is_symlink() or (review_path.exists() and not review_path.is_file()):
        raise ReviewInputError("review.json must be a regular file")
    try:
        raw: Any = _read(review_path)
    except FileNotFoundError:
        return "no_result", None
    if not isinstance(raw, dict) or "batch" not in raw:
        raise ReviewInputError("review.json has no batch field")
    record = cast(dict[str, Any], raw)
    if record["batch"] is None:
        return "runner_did_not_return", None
    if record.get("stop_unconfirmed"):
        try:
            return "unconfirmed_stop", BatchResult.model_validate_json(json.dumps(record["batch"])).run_id
        except ValidationError:
            raise ReviewInputError("the review batch is not readable") from None
    if record.get("state") == "failed" and record.get("recovery") == "repairable":
        review_dir = review_path.parent.resolve()
        if not review_dir.parent.name.endswith(SPEC_REVIEW.suffix):
            stored = _request_of(review_dir)
            if "plan_review_dir" not in stored:
                raise ReviewInputError("only a Spec review can close a broken repair")
            _attempt_ledger(SPEC_REVIEW, review_dir, stored, Path(_stored_request(stored).spec_path))
        try:
            _read_repair(review_path.with_name("repair.json"))
        except FileNotFoundError:
            pass
        except _UnreadableJSON:
            return "broken_repair", None
    raise ReviewInputError("this review cannot be closed")


def _check_close_stop(runner_dir: Path, owner: liveness.ProcessStamp | None, kind: CloseKind) -> liveness.StopCheck:
    if kind == "runner_did_not_return" and not _runner_may_have_attempts(runner_dir):
        try:
            stamp = liveness.read_run_stamp(runner_dir)
        except ValueError:
            # 読めない刻印は「刻印なし」とみなさず、下の停止確認に渡す。
            pass
        else:
            if stamp is None:
                # runner は例外で戻っており、刻印も試行も無いので起動していない。
                return liveness.StopCheck(
                    state="stopped",
                    evidence="not_launched",
                    reason=None,
                    run_id=None,
                    boot_id=liveness.current_stamp().boot_id,
                )
            if owner is None:
                return liveness.StopCheck(
                    state="unknown",
                    evidence=None,
                    reason="no process identity was recorded for this review",
                    run_id=stamp.run_id,
                    boot_id=liveness.current_stamp().boot_id,
                )
    launched = kind == "unconfirmed_stop"
    check = liveness.check_stopped(runner_dir, owner, launched=launched)
    for _ in range(_STOP_SCAN_RETRIES):
        if check.state != "unknown" or check.reason != liveness.PROCESS_SCAN_UNSTABLE:
            break
        time.sleep(_STOP_SCAN_RETRY_SECONDS)
        check = liveness.check_stopped(runner_dir, owner, launched=launched)
    if kind == "runner_did_not_return" and check.evidence == "not_launched":
        # 試行がある可能性や、刻印が消えた可能性があるため、停止の根拠にはできない。
        return liveness.StopCheck(
            state="unknown",
            evidence=None,
            reason="the run stamp is missing and the runner may have started an attempt",
            run_id=check.run_id,
            boot_id=check.boot_id,
        )
    return check


def close(review_dir: Path, review_kind: Kind = SPEC_REVIEW) -> dict[str, Any]:
    """異常終了した外部レビューを閉じるか、読めない整形記録を退避する。runner の出力先は片付けない。"""
    request: Any = _request_of(review_dir)
    if not isinstance(request, dict):
        raise ReviewInputError("request.json must be a JSON object")
    stored = cast(dict[str, Any], request)
    if stored.get("mode") != "external":
        raise ReviewInputError("close is only for external reviews")

    review_path = review_dir / "review.json"
    existing = _read_close_record(review_dir)
    kind, expected_run = _close_target(review_path)
    no_result = kind == "no_result"
    if existing is not None and (
        not no_result or existing.kind != "no_result" or existing.check is None or existing.check.state != "stopped"
    ):
        raise ReviewInputError("this review already has a close record")

    def outcome(
        state: str, check: liveness.StopCheck | None, reason: str | None, *, kept: Sequence[str] = ()
    ) -> dict[str, Any]:
        return {
            "state": state,
            "kind": kind,
            "review_dir": str(review_dir),
            "check": check.model_dump(mode="json") if check is not None else None,
            "kept": list(kept),
            "wrote_result": state == "closed" and no_result,
            "reason": reason,
        }

    if kind == "broken_repair":
        kept = [_keep_record(review_dir / "repair.json", "broken")]
        closed = _CloseRecord(by="close", kind=kind, check=None, kept=kept, closed_at=_now())
        _write_new(review_dir / CLOSE_RECORD, closed.model_dump(mode="json"))
        return outcome("closed", None, None, kept=kept)

    runner_dir = _runner_directory(stored)
    if existing is not None:
        check = existing.check
    else:
        try:
            raw_owner = stored.get("owner")
            owner = liveness.ProcessStamp.model_validate(raw_owner) if raw_owner is not None else None
        except ValidationError:
            raise ReviewInputError("the recorded owner is not readable") from None
        try:
            check = _check_close_stop(runner_dir, owner, kind)
        except OSError:
            return outcome("unknown", None, "the stop cannot be checked")
        # run_id は check_stopped が実際に検査した runner.json の値。
        # 起動済みの記録では、再起動で stopped でも刻印を照合できなければ閉じない。
        if (
            expected_run is not None
            and check.run_id != expected_run
            and (check.run_id is not None or check.state == "stopped")
        ):
            check = liveness.StopCheck(
                state="unknown",
                evidence=None,
                reason="the run stamp does not match the review result",
                run_id=check.run_id,
                boot_id=check.boot_id,
            )
        if check.state != "stopped":
            return outcome(check.state, check, check.reason)

    assert check is not None and check.evidence is not None
    missing_result: dict[str, Any] | None = None
    if no_result:
        try:
            elapsed = _elapsed(stored["created_at"])
        except KeyError, TypeError, ValueError:
            raise ReviewInputError("the recorded creation time is not readable") from None
        missing_result = _record(
            "external",
            reasons=[f"the runner did not finish: closed after its stop was confirmed ({check.evidence})"],
            elapsed_seconds=elapsed,
        )
    if existing is None:
        _write_new(
            review_dir / CLOSE_RECORD,
            _CloseRecord(by="close", kind=kind, check=check, kept=[], closed_at=_now()).model_dump(mode="json"),
        )
    summary = outcome("closed", check, None)
    if missing_result is not None:
        unrecorded = _write_result(review_dir, stored, missing_result, review_kind)
        if unrecorded is not None:
            return unrecorded
        summary["failure"] = missing_result["failure"]
    return summary


def _runner_retention_reason(record: dict[str, Any], batch: BatchResult) -> str | None:
    reasons = cast(list[Any], record.get("reasons") or [])
    if reasons and str(reasons[0]).split(":", 1)[0] in {"response_too_large", "response_unsaved"}:
        return str(reasons[0])
    if not _needs_diagnostics(record["state"], batch):
        return None

    attempt_count = sum(len(result.attempts) for result in batch.results)
    saved_diagnostics = record.get("diagnostics")
    items = cast(list[object], saved_diagnostics) if isinstance(saved_diagnostics, list) else None
    if items is None or len(items) != attempt_count:
        return "the diagnostic was not saved; check the logs by hand"
    for item in items:
        if not isinstance(item, dict):
            continue
        fields = cast(dict[str, object], item)
        state = fields.get("state")
        if isinstance(state, str) and state != "success" and fields.get("cause") == "unknown":
            return "the failure cause was not classified; check the logs by hand"
    return None


def _attempt_agent(request_path: Path) -> str:
    try:
        if not request_path.is_symlink() and request_path.is_file():
            return Request.model_validate_json(request_path.read_bytes()).agent_id
    except OSError, ValidationError:
        pass
    return "unknown"


def _interrupted_batch(
    runner_dir: Path, check: liveness.StopCheck, raw_owner: object
) -> tuple[BatchResult | None, str | None]:
    try:
        stamp = liveness.read_run_stamp(runner_dir)
    except ValueError:
        return None, "the run stamp is not readable; check the runner directory by hand"
    if stamp is not None:
        try:
            owner = liveness.ProcessStamp.model_validate(raw_owner)
        except ValidationError:
            owner = None
        if stamp.owner != owner or stamp.run_id != check.run_id:
            return None, "the run stamp belongs to another run; check the runner directory by hand"
    if not _real_directory(runner_dir):
        return None, None
    results: list[Result] = []
    for request_dir in sorted(runner_dir.iterdir()):
        if not re.fullmatch(r"[0-9a-f]{32}", request_dir.name) or not _real_directory(request_dir):
            continue
        attempts: list[Attempt] = []
        for directory in sorted(request_dir.iterdir()):
            if not re.fullmatch(r"attempt-[1-9][0-9]*", directory.name) or not _real_directory(directory):
                continue
            if stamp is None:
                return None, "the run stamp is missing; check the runner directory by hand"
            work_dir = directory / "worktree"
            if work_dir.is_symlink() or (work_dir.exists() and not _real_directory(work_dir)):
                return None, "the attempt worktree is not a directory; check the runner directory by hand"
            attempts.append(
                Attempt(
                    agent_id=_attempt_agent(directory / "request.json"),
                    state="interrupted",
                    elapsed_seconds=0.0,
                    stop_confirmed=True,
                    work_dir=work_dir,
                    sensitive_paths=[
                        path
                        for name in ("receipt.json", "export.json")
                        if (path := directory / name).is_symlink() or path.exists()
                    ],
                )
            )
        if attempts:
            results.append(
                Result(
                    request_id=request_dir.name,
                    role="review",
                    requested_agent=attempts[0].agent_id,
                    actual_agent=attempts[-1].agent_id,
                    state="interrupted",
                    attempts=attempts,
                )
            )
    if stamp is None:
        return None, None
    return BatchResult(
        run_id=stamp.run_id,
        state="failed",
        assignments={},
        results=results,
        outside_changes=[],
        elapsed_seconds=0.0,
        artifact_dir=runner_dir,
    ), None


def cleanup(review_dir: Path) -> dict[str, Any]:
    """外部実行の runner の worktree の登録を外し、保持する理由がなければ runner の出力先を消す。

    秘密情報を含みうる出力がある、必要な診断がそろっていない、原因を分類できない場合は出力先を残す。
    レビューの記録は消さない。
    """
    request = _request_of(review_dir)
    if request["mode"] == "self":
        return {
            "removed_worktrees": [],
            "retained": [],
            "preserved_commits": [],
            "removed_runner_dir": False,
        }
    review_path = review_dir / "review.json"
    if review_path.is_symlink() or not review_path.is_file():
        raise ReviewInputError("the review has no result: run close before cleaning up")
    record = _read(review_path)
    runner_dir = _runner_directory(request)
    batch: BatchResult | None
    if record["batch"] is None:
        check = _stopped_check(review_dir)
        if check is None:
            batch, runner_reason = None, "the runner did not finish; run close to confirm its stop"
        else:
            batch, runner_reason = _interrupted_batch(runner_dir, check, request.get("owner"))
    else:
        batch = BatchResult.model_validate_json(json.dumps(record["batch"]))
        if record["stop_unconfirmed"] and stop_confirmed_later(review_dir):
            # 検証して読み込んだ写しだけを変える。秘密情報を含みうる領域の扱いは変えない。
            for result in batch.results:
                for attempt in result.attempts:
                    attempt.stop_confirmed = True
        runner_reason = _runner_retention_reason(record, batch)
    cleaned = (
        implement.remove_attempts(Path(request["request"]["repository"]), batch, request["request"]["revision"])
        if batch is not None
        else implement.CleanupRecord(removed_worktrees=[], retained=[], preserved_commits=[])
    )
    removed = cleaned.removed_worktrees
    retained = list(cleaned.retained)
    sensitive = batch is not None and any(
        attempt.sensitive_paths for result in batch.results for attempt in result.attempts
    )
    if runner_dir.exists() or runner_dir.is_symlink():
        if runner_reason is not None:
            retained.append({"path": str(runner_dir), "reason": runner_reason})
        if sensitive:
            retained.append(
                {"path": str(runner_dir), "reason": "attempts have outputs that may contain sensitive data"}
            )
    for temporary in sorted(review_dir.glob(".response-*.tmp")):
        retained.append({"path": str(temporary), "reason": "the response was not saved; check it by hand"})
    removed_runner_dir = not retained and runner_reason is None and not sensitive and _real_directory(runner_dir)
    if removed_runner_dir:
        shutil.rmtree(runner_dir)
    return {
        "removed_worktrees": removed,
        "retained": retained,
        "preserved_commits": [item.model_dump(mode="json") for item in cleaned.preserved_commits],
        "removed_runner_dir": removed_runner_dir,
    }


# --- CLI ----------------------------------------------------------------------------------------------------------


def failure_reason(error: Exception) -> str:
    if isinstance(error, ReviewInputError):
        return str(error)
    if isinstance(error, ConfigError):
        return f"config: {error.category}"
    if isinstance(error, RunnerError):
        return f"runner: {error.category}"
    return type(error).__name__


def _add_config_arguments(parser: argparse.ArgumentParser) -> None:
    """check と review が同じ定義で受け付ける設定の引数。"""
    parser.add_argument(
        "--spec-review",
        metavar="AGENT",
        required=True,
        help="その run の Spec レビューの担当（agent-runner の agent 名か self）。設定だけでは担当を選ばない",
    )
    parser.add_argument("--template", type=Path, default=implement.DEFAULT_TEMPLATE)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="review_spec.py", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    _add_config_arguments(commands.add_parser("check", help="設定だけを検査する（worktree・runner に触れない）"))
    launch = commands.add_parser("review", help="Spec のレビューを記録し、外部の担当なら runner で依頼する")
    launch.add_argument("--request", type=Path, required=True, help="ReviewRequest の JSON")
    launch.add_argument("--runner-dir", type=Path, help="runner の出力先（外部の担当のとき。存在しないパス）")
    launch.add_argument("--assignment-change-reason", help="再レビューで利用者が別の担当を指定した理由")
    launch.add_argument("--continue-from", type=Path, help="context に補足を足して再依頼する元のレビュー記録")
    _add_config_arguments(launch)
    reconfirmed = commands.add_parser("reconfirm", help="Plan の指摘を反映した Spec を同じ担当に再確認する")
    reconfirmed.add_argument("--plan-review-dir", type=Path, required=True)
    reconfirmed.add_argument("--runner-dir", type=Path)
    _add_config_arguments(reconfirmed)
    submitted = commands.add_parser("submit", help="self のレビューの結果を検証して記録する")
    submitted.add_argument("--review-dir", type=Path, required=True)
    submitted.add_argument("--result", type=Path, required=True, help="ReviewResult の JSON")
    decided = commands.add_parser("decide", help="採否を検証して記録し、次工程を返す")
    decided.add_argument("--review-dir", type=Path, required=True)
    decided.add_argument("--decisions", type=Path, required=True, help="Decisions の JSON")
    repaired = commands.add_parser("repair", help="形式だけを整えた候補を検証して記録する")
    repaired.add_argument("--review-dir", type=Path, required=True)
    repaired.add_argument("--candidate", type=Path, required=True, help="ReviewResult の JSON")
    repaired.add_argument("--reason", required=True, help="整形の理由（1 行）")
    retried = commands.add_parser("retry", help="形式だけの失敗を同じ担当に 1 回だけ再試行する")
    retried.add_argument("--review-dir", type=Path, required=True)
    retried.add_argument("--runner-dir", type=Path, required=True, help="runner の出力先（存在しないパス）")
    _add_config_arguments(retried)
    rerequested = commands.add_parser(
        "rerequest", help="レビュー中の Spec 変更だけで失敗した外部レビューを同じ担当に 1 回だけ依頼し直す"
    )
    rerequested.add_argument("--review-dir", type=Path, required=True)
    rerequested.add_argument("--request", type=Path, required=True, help="ReviewRequest の JSON")
    rerequested.add_argument("--runner-dir", type=Path, required=True, help="runner の出力先（存在しないパス）")
    _add_config_arguments(rerequested)
    commands.add_parser("close", help="runner の停止を確かめ、外部レビューの記録を閉じる").add_argument(
        "--review-dir", type=Path, required=True
    )
    commands.add_parser("explain", help="レビューの記録を変更せず、今の失敗の分類と次の操作を返す").add_argument(
        "--review-dir", type=Path, required=True
    )
    commands.add_parser("cleanup", help="runner の worktree の登録を外し、出力先を片付ける").add_argument(
        "--review-dir", type=Path, required=True
    )
    return root


def _error(reason: str, **extra: object) -> int:
    print(json.dumps({"status": "error", "reason": reason, **extra}, ensure_ascii=False))
    return 2


def read_request(path: Path) -> ReviewRequest:
    try:
        return ReviewRequest.model_validate_json(path.read_bytes())
    except ValidationError as error:
        raise ReviewInputError(f"invalid request: {_fields(error)}") from None
    except OSError as error:
        raise ReviewInputError(type(error).__name__) from None


def _admission_target(
    kind: Kind, operation: str, request: ReviewRequest | None, *, source_dir: Path | None
) -> dict[str, str]:
    target = {"kind": kind.role.replace("-", "_"), "operation": operation}
    if request is not None:
        target.update(spec_path=request.spec_path, ledger=str(ledger_dir(Path(request.spec_path), kind)))
    if source_dir is not None:
        target["source_review_dir"] = str(source_dir)
    return target


def admission_error_payload(
    kind: Kind,
    operation: str,
    error: ReviewInputError | ConfigError | CheckoutAuditError,
    request: ReviewRequest | None,
    source_dir: Path | None = None,
) -> dict[str, Any]:
    reason = failure_reason(error)
    target_dir: Path | None = None
    blocking_ledger: Path | None = None
    extra: dict[str, object] = {}
    if isinstance(error, AdmissionRejected):
        target_dir, blocking_ledger = error.target_dir, error.blocking_ledger
        errors, operations = error.findings, error.operations
    elif isinstance(error, CheckoutAuditError):
        reason = "checkout_audit: registered checkouts cannot be audited before launch"
        extra["checkout_audit"] = [finding.model_dump(mode="json") for finding in error.findings]
        errors = [_format_error("checkout_audit", finding.path, finding.reason) for finding in error.findings]
        operations = [
            _operation(
                operation,
                "各パスの所有を確認し、この run の停止済みの資源だけを保全して片付けた",
                "監査できる状態に戻して同じ操作を 1 回だけ実行する",
            )
        ]
    elif isinstance(error, ConfigError):
        errors = [_format_error("config", "(root)", reason)]
        operations = [
            _operation(
                "check", "担当や設定の写し違いを照合できる", "利用者の指定は変えず、写し違いを直して設定を再検査する"
            )
        ]
    else:
        errors = [_format_error("request", "(root)", reason)]
        operations = [
            _operation("fix_input", "司令塔による依頼の組み立ての誤りを確認した", "組み立てを直して同じ操作を実行する")
        ]
    rejected = _operation_rejection(
        kind, target_dir, operation, _CandidateError(reason, errors), current_operations=operations
    )
    target: dict[str, object] = {**_admission_target(kind, operation, request, source_dir=source_dir)}
    if blocking_ledger is not None:
        target["blocking_ledger"] = str(blocking_ledger)
        if target_dir is not None:
            target["blocking_review"] = rejected.rejection["target"]
    else:
        target.update(rejected.rejection["target"])
    rejected.rejection["target"] = target
    return {"status": "error", "reason": reason, "rejection": rejected.rejection, **extra}


def _admission_error(
    kind: Kind,
    operation: str,
    error: ReviewInputError | ConfigError | CheckoutAuditError,
    request: ReviewRequest | None,
    source_dir: Path | None = None,
) -> int:
    print(json.dumps(admission_error_payload(kind, operation, error, request, source_dir), ensure_ascii=False))
    return 2


def _cli_source_dir(args: argparse.Namespace) -> Path | None:
    path: Path | None = args.review_dir if args.command == "rerequest" else args.continue_from
    return path.absolute() if path is not None else None


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    request: ReviewRequest | None = None
    try:
        if args.command == "check":
            payload = check(args.template.resolve(), args.spec_review)
            code = 0
        elif args.command == "reconfirm":
            config = load(args.template.resolve(), args.spec_review)
            payload = reconfirm(
                config, args.plan_review_dir.absolute(), args.runner_dir.absolute() if args.runner_dir else None
            )
            code = 0 if payload["state"] in {"self", "completed"} else 1
        elif args.command == "review":
            runner_dir = args.runner_dir.absolute() if args.runner_dir else None
            config = load(args.template.resolve(), args.spec_review)
            request = read_request(args.request)
            payload = review(
                config,
                request,
                runner_dir,
                assignment_change_reason=args.assignment_change_reason,
                continue_from=args.continue_from,
            )
            code = 0 if payload["state"] in {"self", "completed"} else 1
        elif args.command == "submit":
            payload = submit(args.review_dir.absolute(), args.result)
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "decide":
            payload = decide(args.review_dir.absolute(), args.decisions)
            code = 1 if payload["next"] == "stop" else 0
        elif args.command == "repair":
            payload = repair(args.review_dir.absolute(), args.candidate.absolute(), args.reason)
            code = 0
        elif args.command == "retry":
            payload = retry(
                load(args.template.resolve(), args.spec_review),
                args.review_dir.absolute(),
                args.runner_dir.absolute(),
            )
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "rerequest":
            config = load(args.template.resolve(), args.spec_review)
            request = read_request(args.request)
            payload = rerequest(config, args.review_dir.absolute(), request, args.runner_dir.absolute())
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "close":
            payload = close(args.review_dir.absolute())
            code = 0 if payload["state"] == "closed" else 1
        elif args.command == "explain":
            payload = explain(args.review_dir.absolute())
            code = 0
        elif args.command == "cleanup":
            payload = cleanup(args.review_dir.absolute())
            code = 1 if payload["retained"] else 0
        else:
            raise AssertionError(args.command)
    except ReviewRejected as error:
        return _error(str(error), rejection=error.rejection)
    except CheckoutAuditError as error:
        if args.command in {"review", "rerequest"}:
            return _admission_error(SPEC_REVIEW, args.command, error, request, _cli_source_dir(args))
        reason = "checkout_audit: registered checkouts cannot be audited before launch"
        extra: dict[str, object] = {"checkout_audit": [finding.model_dump(mode="json") for finding in error.findings]}
        if args.command == "retry":
            extra["rejection"] = _operation_rejection(
                SPEC_REVIEW, args.review_dir.absolute(), "retry", ReviewInputError(reason)
            ).rejection
        return _error(reason, **extra)
    except (ConfigError, ReviewInputError, RunnerError, OSError, subprocess.SubprocessError) as error:
        if args.command in {"review", "rerequest"} and isinstance(error, (ReviewInputError, ConfigError)):
            return _admission_error(SPEC_REVIEW, args.command, error, request, _cli_source_dir(args))
        if args.command in {"repair", "retry"}:
            candidate = args.candidate.absolute() if args.command == "repair" else None
            rejected = _operation_rejection(
                SPEC_REVIEW, args.review_dir.absolute(), args.command, error, candidate_path=candidate
            )
            return _error(str(rejected), rejection=rejected.rejection)
        return _error(failure_reason(error))
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
