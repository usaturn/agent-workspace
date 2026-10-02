"""PR 修正ループの厳格な共通型と、成果物間の意味検証。"""

import enum
import hashlib
import json
import re
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from tools.herdr_pr_review.models import (
    HerdrPrReviewError,
    LoopSettings,
    PullRequestTarget,
    Repository,
    StrictModel,
)

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_PATTERN = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
SCHEMA_VERSION = 1


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    if any(ord(char) < 32 or 127 <= ord(char) < 160 for char in value):
        raise ValueError("must not contain control characters")
    return value


def _free_text(value: str) -> str:
    """指摘本文や理由のような自由記述の欄。改行とタブは許し、それ以外の制御文字は拒否する。"""
    if not value.strip():
        raise ValueError("must not be blank")
    if any((ord(char) < 32 and char not in "\t\n\r") or 127 <= ord(char) < 160 for char in value):
        raise ValueError("must not contain control characters other than tabs and line breaks")
    return value


def one_line_detail(value: str) -> str:
    """Collapse control characters and whitespace so diagnostic text fits a single ledger field."""
    cleaned = "".join(" " if ord(char) < 32 or 127 <= ord(char) < 160 else char for char in value)
    return " ".join(cleaned.split())


def _check_sha256(value: str) -> str:
    if not _SHA256_PATTERN.fullmatch(value):
        raise ValueError("must be a lowercase SHA-256 digest")
    return value


def _check_git_sha(value: str) -> str:
    if not _GIT_SHA_PATTERN.fullmatch(value):
        raise ValueError("must be a full Git commit hash")
    return value


def _check_relative_path(value: Path) -> Path:
    if value.is_absolute() or not value.parts or any(part in {".", ".."} for part in value.parts):
        raise ValueError("must be a relative path without traversal")
    return value


def check_repository_path(value: str, *, allow_directory: bool = False) -> str:
    """owned worktree 内の repository 相対パスを検査する。変更パスの検査は、写しを作らずにこの関数を使う。

    次のどれかに当たる値を ValueError にする。
    - 空、空白だけ、制御文字を含む（_nonblank と同じ判定）
    - "/" か "-" で始まる、バックスラッシュを含む
    - "/" で分けた要素に、空の要素（"a//b"、末尾の "/"）、"."、".."、".git"（大文字小文字を区別しない）がある

    allow_directory=True のときだけ、ディレクトリ対象を表す末尾の "/" を 1 つ許す。
    PurePosixPath は "." の要素と連続する "/" を消すため、元の文字列を分割して調べる。
    """
    _nonblank(value)
    elements = (value.removesuffix("/") if allow_directory else value).split("/")
    if (
        value.startswith(("/", "-"))
        or "\\" in value
        or any(element in {"", ".", ".."} or element.lower() == ".git" for element in elements)
    ):
        raise ValueError("must be a repository-relative path inside the owned worktree")
    return value


class SettingProvenance(enum.StrEnum):
    RUNTIME = "runtime"
    CONFIG = "config"
    BUILTIN = "builtin"


class EffectiveLoopSettings(StrictModel):
    """CLI・設定・組み込み既定値を解決した値と、項目ごとの指定元。"""

    max_iterations: int = Field(ge=1, strict=True)
    hold_action: str
    max_iterations_provenance: SettingProvenance
    hold_action_provenance: SettingProvenance

    @field_validator("hold_action")
    @classmethod
    def _check_hold_action(cls, value: str) -> str:
        if value not in {"skip", "fix"}:
            raise ValueError("hold_action must be 'skip' or 'fix'")
        return value


class LoopPhase(enum.StrEnum):
    REVIEW = "review"
    PLAN = "plan"
    IMPLEMENT = "implement"
    VERIFY = "verify"
    CLEANUP = "cleanup"


class Disposition(enum.StrEnum):
    RESOLVED = "resolved"
    FIX = "fix"
    HOLD = "hold"
    SKIP = "skip"


class ReviewStatus(enum.StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


class PlanStatus(enum.StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


class ExecutionStatus(enum.StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


class CleanupStatus(enum.StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NOT_REQUIRED = "not_required"


class LoopStatus(enum.StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"


class LoopEventKind(enum.StrEnum):
    RUN_STARTED = "run_started"
    REVIEW_COMPLETED = "review_completed"
    PLAN_COMPLETED = "plan_completed"
    WORKTREE_ALLOCATED = "worktree_allocated"
    IMPLEMENTATION_STARTED = "implementation_started"
    IMPLEMENTATION_COMPLETED = "implementation_completed"
    VERIFICATION_COMPLETED = "verification_completed"
    COMMIT_CREATED = "commit_created"
    PUSH_COMPLETED = "push_completed"
    PUSH_FAILED = "push_failed"
    HEAD_CONFIRMED = "head_confirmed"
    HEAD_CONFIRMATION_FAILED = "head_confirmation_failed"
    COMMENT_UPDATED = "comment_updated"
    COMMENT_FAILED = "comment_failed"
    VERIFICATION_FAILED = "verification_failed"
    WORKTREE_CLEANED = "worktree_cleaned"
    WORKTREE_CLEANUP_FAILED = "worktree_cleanup_failed"
    STOPPED = "stopped"
    FAILED = "failed"


class LoopContext(StrictModel):
    """ループ内の各結果を run・round・phase・対象 PR・完全な head SHA で識別する。"""

    schema_version: Literal[1] = SCHEMA_VERSION
    run_id: str = Field(min_length=1)
    round_number: int = Field(ge=0, strict=True)
    phase: LoopPhase
    repository: Repository
    pr_number: int = Field(ge=1, strict=True)
    head_sha: str

    @field_validator("run_id")
    @classmethod
    def _check_run_id(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("head_sha")
    @classmethod
    def _check_head_sha(cls, value: str) -> str:
        return _check_git_sha(value)

    @property
    def target(self) -> PullRequestTarget:
        """既存 PR target 型による対象表現。"""
        return PullRequestTarget(repository=self.repository, number=self.pr_number)

    def same_iteration(self, other: Self) -> bool:
        """phase を除く run/round/PR/head の識別情報が同じか。"""
        return (
            self.run_id == other.run_id
            and self.round_number == other.round_number
            and self.repository is other.repository
            and self.pr_number == other.pr_number
            and self.head_sha == other.head_sha
        )


class ReviewReceipt(StrictModel):
    """今回起動したレビュアーと、保存・後片付け済みのレビュー入力を識別する。"""

    review_id: str = Field(min_length=1)
    slot_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    status: ReviewStatus
    saved: StrictBool
    save_detail: str | None = None
    cleanup_status: CleanupStatus
    cleanup_detail: str | None = None
    context: LoopContext
    path: Path
    sha256: str

    @field_validator("review_id", "slot_id", "model_id")
    @classmethod
    def _check_identifiers(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("save_detail", "cleanup_detail")
    @classmethod
    def _check_optional_detail(cls, value: str | None) -> str | None:
        return None if value is None else _nonblank(value)

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: Path) -> Path:
        return _check_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _check_digest(cls, value: str) -> str:
        return _check_sha256(value)

    @model_validator(mode="after")
    def _check_review_evidence(self) -> Self:
        if self.context.phase is not LoopPhase.REVIEW:
            raise ValueError("review receipt context phase must be review")
        if self.status is ReviewStatus.COMPLETED:
            if not self.saved:
                raise ValueError("completed review receipt requires saved review evidence")
            if self.cleanup_status is not CleanupStatus.SUCCEEDED:
                raise ValueError("completed review receipt requires successful cleanup")
        return self


class ReviewFinding(StrictModel):
    """レビュー本文から抽出した未トリアージの助言。分類は計画フェーズで決める。"""

    id: str = Field(min_length=1)
    content: str = Field(min_length=1)
    source: str = Field(min_length=1)

    @field_validator("id", "source")
    @classmethod
    def _check_text(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("content")
    @classmethod
    def _check_content(cls, value: str) -> str:
        return _free_text(value)


class ReviewManifest(StrictModel):
    """検証済みの入力一覧と、元レビューから抽出した未トリアージの助言。"""

    schema_version: Literal[1] = SCHEMA_VERSION
    context: LoopContext
    status: ReviewStatus
    manifest_sha256: str
    reviews: tuple[ReviewReceipt, ...] = ()
    findings: tuple[ReviewFinding, ...] = ()
    failure_detail: str = ""

    @field_validator("manifest_sha256")
    @classmethod
    def _check_manifest_digest(cls, value: str) -> str:
        return _check_sha256(value)

    @field_validator("failure_detail")
    @classmethod
    def _check_failure_detail(cls, value: str) -> str:
        return "" if not value else _nonblank(value)

    @model_validator(mode="after")
    def _check_manifest(self) -> Self:
        if self.context.phase is not LoopPhase.REVIEW:
            raise ValueError("review manifest context phase must be review")
        review_ids = [review.review_id for review in self.reviews]
        finding_ids = [finding.id for finding in self.findings]
        if len(review_ids) != len(set(review_ids)):
            raise ValueError("duplicate review IDs in manifest")
        if len(finding_ids) != len(set(finding_ids)):
            raise ValueError("duplicate finding IDs in manifest")
        if any(not review.context.same_iteration(self.context) for review in self.reviews):
            raise ValueError("review receipt context does not match manifest")
        review_id_set = set(review_ids)
        if any(finding.source not in review_id_set for finding in self.findings):
            raise ValueError("finding source does not identify a current review receipt")
        if self.status is ReviewStatus.COMPLETED:
            if self.failure_detail:
                raise ValueError("completed review manifest cannot carry a failure detail")
            if not self.reviews:
                raise ValueError("completed review manifest has no inputs")
            if any(review.status is not ReviewStatus.COMPLETED for review in self.reviews):
                raise ValueError("completed review manifest contains an unsuccessful review")
        expected = compute_manifest_sha256(self.context, self.status, self.reviews, self.findings)
        if self.manifest_sha256 != expected:
            raise ValueError("manifest hash does not match manifest contents")
        return self


def _validate_verification_command(argv: tuple[str, ...]) -> None:
    """Allow only direct uv test/lint/type commands or the repository verification scripts.

    Supported forms are ``uv run [--project PATH] [--locked]
    {pytest,ruff,pyright} ...``, ``./scripts/ci/verify-devenv.sh``, and
    ``./scripts/ci/verify.sh {static,quick,full}``. Callers must execute each
    argv with ``shell=False``; arbitrary interpreters and command wrappers are rejected.
    ``--no-sync`` is rejected because the controller runs each argv from the root of a
    fresh owned worktree without a virtual environment, where uv would silently fall back
    to the controller's own tools on PATH instead of the PR's locked environment.
    This limits command forms, not code executed by repository tests or scripts.
    """
    if argv[0] == "./scripts/ci/verify-devenv.sh":
        if len(argv) != 1:
            raise ValueError("unsupported verification command arguments")
        return
    if argv[0] == "./scripts/ci/verify.sh":
        if len(argv) != 2 or argv[1] not in {"static", "quick", "full"}:
            raise ValueError("unsupported verification script profile")
        return
    if argv[0] != "uv" or len(argv) < 3 or argv[1] != "run":
        raise ValueError("unsupported verification command; use uv run pytest/ruff/pyright or a verify script")

    index = 2
    while index < len(argv):
        argument = argv[index]
        if argument == "--project":
            if index + 1 >= len(argv) or not argv[index + 1] or argv[index + 1].startswith("-"):
                raise ValueError("uv run --project requires a project path")
            index += 2
        elif argument == "--locked":
            index += 1
        else:
            break
    if index >= len(argv) or argv[index] not in {"pytest", "ruff", "pyright"}:
        raise ValueError("unsupported verification command; use uv run pytest/ruff/pyright or a verify script")


class PlanFinding(StrictModel):
    """計画上の指摘。元分類・理由を保ち、採否と Fix の実施内容を別に記録する。"""

    id: str = Field(min_length=1)
    content: str = Field(min_length=1)
    source: str = Field(min_length=1)
    original_disposition: Disposition
    reason: str = Field(min_length=1)
    final_disposition: Disposition
    decision_reason: str = Field(min_length=1)
    fix_approach: str | None = None
    change_targets: tuple[str, ...] = ()
    verification: str | None = None
    verification_argv: tuple[tuple[str, ...], ...] = ()

    @field_validator("id", "source")
    @classmethod
    def _check_text(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("content", "reason", "decision_reason")
    @classmethod
    def _check_free_text(cls, value: str) -> str:
        return _free_text(value)

    @field_validator("fix_approach", "verification")
    @classmethod
    def _check_optional_text(cls, value: str | None) -> str | None:
        return None if value is None else _free_text(value)

    @field_validator("change_targets")
    @classmethod
    def _check_targets(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        checked = tuple(check_repository_path(target, allow_directory=True) for target in value)
        if len(checked) != len(set(checked)):
            raise ValueError("duplicate change targets")
        return checked

    @field_validator("verification_argv")
    @classmethod
    def _check_verification_argv(cls, value: tuple[tuple[str, ...], ...]) -> tuple[tuple[str, ...], ...]:
        checked: list[tuple[str, ...]] = []
        for argv in value:
            if not argv:
                raise ValueError("verification argv must not be empty")
            command = tuple(_nonblank(argument) for argument in argv)
            _validate_verification_command(command)
            checked.append(command)
        return tuple(checked)

    @model_validator(mode="after")
    def _check_fix_details(self) -> Self:
        has_implementation_details = (
            self.fix_approach is not None
            or bool(self.change_targets)
            or self.verification is not None
            or bool(self.verification_argv)
        )
        if self.final_disposition is Disposition.FIX:
            if (
                self.fix_approach is None
                or not self.change_targets
                or self.verification is None
                or not self.verification_argv
            ):
                raise ValueError(
                    "a Fix finding requires fix approach, change targets, explanatory verification, "
                    "and verification argv"
                )
        elif has_implementation_details:
            raise ValueError("only a Fix finding may include implementation details")
        return self


class LoopPlan(StrictModel):
    """計画成果物。入力・Spec・対象 head へ結び付く全指摘と後片付け結果を持つ。"""

    schema_version: Literal[1] = SCHEMA_VERSION
    context: LoopContext
    status: PlanStatus
    manifest_sha256: str
    reviewed_review_ids: tuple[str, ...]
    fixed_policy: Literal["skip", "fix"]
    policy_source: SettingProvenance
    spec_path: Path
    spec_sha256: str
    findings: tuple[PlanFinding, ...]
    cleanup_status: CleanupStatus
    cleanup_detail: str | None = None

    @field_validator("manifest_sha256", "spec_sha256")
    @classmethod
    def _check_digest(cls, value: str) -> str:
        return _check_sha256(value)

    @field_validator("spec_path")
    @classmethod
    def _check_spec_path(cls, value: Path) -> Path:
        checked = _check_relative_path(value)
        if len(checked.parts) < 3 or checked.parts[:2] != ("docs_draft", "superpowers"):
            raise ValueError("Spec path must be under docs_draft/superpowers")
        return checked

    @field_validator("reviewed_review_ids")
    @classmethod
    def _check_review_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        checked = tuple(_nonblank(item) for item in value)
        if len(checked) != len(set(checked)):
            raise ValueError("duplicate reviewed review IDs")
        return checked

    @field_validator("cleanup_detail")
    @classmethod
    def _check_cleanup_detail(cls, value: str | None) -> str | None:
        return None if value is None else _nonblank(value)

    @model_validator(mode="after")
    def _check_finding_ids(self) -> Self:
        ids = [finding.id for finding in self.findings]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate plan finding IDs")
        return self


class ImplementationResult(StrictModel):
    """実装開始時の context、採用指摘、変更ファイルを持つ pre-commit の結果。"""

    schema_version: Literal[1] = SCHEMA_VERSION
    context: LoopContext
    start_context: LoopContext
    status: ExecutionStatus
    worktree: Path
    adopted_finding_ids: tuple[str, ...]
    commit_sha: str | None = None
    changed_files: tuple[str, ...] = ()
    detail: str = ""

    @field_validator("commit_sha")
    @classmethod
    def _check_commit_sha(cls, value: str | None) -> str | None:
        return None if value is None else _check_git_sha(value)

    @field_validator("changed_files")
    @classmethod
    def _check_changed_files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        checked = tuple(check_repository_path(path) for path in value)
        if len(checked) != len(set(checked)):
            raise ValueError("duplicate changed files")
        return checked

    @field_validator("adopted_finding_ids")
    @classmethod
    def _check_adopted_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        checked = tuple(_nonblank(finding_id) for finding_id in value)
        if len(checked) != len(set(checked)):
            raise ValueError("duplicate adopted finding IDs")
        return checked

    @model_validator(mode="after")
    def _check_start_context(self) -> Self:
        if self.context.phase is not LoopPhase.IMPLEMENT:
            raise ValueError("implementation result context phase must be implement")
        if self.start_context != self.context:
            raise ValueError("implementation start context must match result context")
        if self.status is ExecutionStatus.COMPLETED:
            if not self.adopted_finding_ids:
                raise ValueError("completed implementation requires adopted finding IDs")
            if not self.changed_files:
                raise ValueError("completed implementation requires changed files")
        return self


class VerificationCommandResult(StrictModel):
    """検証コマンド1件の終了状態、出力、永続ログの参照。"""

    argv: tuple[str, ...]
    returncode: int | None = Field(strict=True)
    stdout: str
    stderr: str
    stdout_log: Path | None = None
    stderr_log: Path | None = None

    @field_validator("argv")
    @classmethod
    def _check_argv(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not argument.strip() for argument in value):
            raise ValueError("verification command argv must be non-empty")
        return value


class VerificationResult(StrictModel):
    """検証フェーズの結果、完全な head SHA、ツリー識別子とコマンドログ。"""

    schema_version: Literal[1] = SCHEMA_VERSION
    context: LoopContext
    status: ExecutionStatus
    checked_head_sha: str
    commands: tuple[str, ...]
    detail: str
    command_results: tuple[VerificationCommandResult, ...] = ()
    tree_fingerprint: str | None = None

    @field_validator("checked_head_sha")
    @classmethod
    def _check_checked_head(cls, value: str) -> str:
        return _check_git_sha(value)

    @field_validator("commands")
    @classmethod
    def _check_commands(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(_nonblank(command) for command in value)

    @field_validator("detail")
    @classmethod
    def _check_detail(cls, value: str) -> str:
        return _nonblank(value)

    @model_validator(mode="after")
    def _check_context_head(self) -> Self:
        if self.checked_head_sha != self.context.head_sha:
            raise ValueError("verified head does not match result context")
        if self.tree_fingerprint is not None:
            _check_sha256(self.tree_fingerprint)
        return self


class LoopSummary(StrictModel):
    """1 run の最終状態、実装開始数、round 別の判断・反映履歴。"""

    schema_version: Literal[1] = SCHEMA_VERSION
    context: LoopContext
    status: LoopStatus
    rounds_completed: int = Field(ge=0, strict=True)
    final_head_sha: str | None
    last_reviewed_head_sha: str | None = None
    detail: str = ""
    settings: EffectiveLoopSettings | None = None
    spec_paths: tuple[Path, ...] = ()
    log_paths: tuple[Path, ...] = ()
    implementation_starts: int = Field(default=0, ge=0, strict=True)
    final_review_completed: bool = False
    stop_reason: str | None = None
    retained_worktrees: tuple[Path, ...] = ()
    rounds: tuple[LoopRoundSummary, ...] = ()
    disposition_counts: tuple[DispositionCount, ...] = ()

    @field_validator("final_head_sha", "last_reviewed_head_sha")
    @classmethod
    def _check_final_head(cls, value: str | None) -> str | None:
        return None if value is None else _check_git_sha(value)


class FindingClassification(StrictModel):
    """1 件のレビュー指摘について、元分類・理由と採否を記録する。"""

    finding_id: str = Field(min_length=1)
    original_disposition: Disposition
    original_reason: str = Field(min_length=1)
    final_disposition: Disposition
    decision_reason: str = Field(min_length=1)

    @field_validator("finding_id")
    @classmethod
    def _check_text(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("original_reason", "decision_reason")
    @classmethod
    def _check_reason(cls, value: str) -> str:
        return _free_text(value)


class LoopEvent(StrictModel):
    """Durable ledger に追記する1件の状態遷移と、その判断根拠。"""

    schema_version: Literal[1] = SCHEMA_VERSION
    sequence: int = Field(ge=1, strict=True)
    kind: LoopEventKind
    context: LoopContext
    detail: str = ""
    classifications: tuple[FindingClassification, ...] = ()
    hold_action: str | None = None
    policy_source: SettingProvenance | None = None
    verification_commands: tuple[tuple[str, ...], ...] = ()
    verification_results: tuple[VerificationCommandResult, ...] = ()
    verified_tree_fingerprint: str | None = None
    spec_path: Path | None = None
    commit_sha: str | None = None
    push_succeeded: bool | None = None

    @field_validator("detail")
    @classmethod
    def _check_detail(cls, value: str) -> str:
        return "" if not value else _nonblank(value)

    @field_validator("hold_action")
    @classmethod
    def _check_hold_action(cls, value: str | None) -> str | None:
        if value is not None and value not in {"skip", "fix"}:
            raise ValueError("hold_action must be 'skip' or 'fix'")
        return value

    @field_validator("commit_sha")
    @classmethod
    def _check_commit_sha(cls, value: str | None) -> str | None:
        return None if value is None else _check_git_sha(value)

    @field_validator("verified_tree_fingerprint")
    @classmethod
    def _check_verified_tree_fingerprint(cls, value: str | None) -> str | None:
        return None if value is None else _check_sha256(value)


class LoopRoundSummary(StrictModel):
    """各 round の分類・設定・検証・反映結果。"""

    round_number: int = Field(ge=0, strict=True)
    head_sha: str
    classifications: tuple[FindingClassification, ...] = ()
    hold_action: str
    policy_source: SettingProvenance
    max_iterations: int = Field(ge=1, strict=True)
    max_iterations_source: SettingProvenance
    native_fix_ids: tuple[str, ...] = ()
    hold_fix_ids: tuple[str, ...] = ()
    native_fix_result: Literal["not_run", "none", "applied", "failed"] = "not_run"
    hold_fix_result: Literal["not_run", "none", "applied", "failed"] = "not_run"
    implementation_started: bool = False
    verification_commands: tuple[tuple[str, ...], ...] = ()
    verification_results: tuple[VerificationCommandResult, ...] = ()
    verified_tree_fingerprint: str | None = None
    spec_path: Path | None = None
    commit_sha: str | None = None
    push_succeeded: bool = False
    head_sha_after: str | None = None
    stop_reason: str | None = None

    @field_validator("head_sha", "head_sha_after")
    @classmethod
    def _check_sha(cls, value: str | None) -> str | None:
        return None if value is None else _check_git_sha(value)

    @field_validator("hold_action")
    @classmethod
    def _check_action(cls, value: str) -> str:
        if value not in {"skip", "fix"}:
            raise ValueError("hold_action must be 'skip' or 'fix'")
        return value

    @field_validator("commit_sha")
    @classmethod
    def _check_optional_commit(cls, value: str | None) -> str | None:
        return None if value is None else _check_git_sha(value)

    @field_validator("verified_tree_fingerprint")
    @classmethod
    def _check_tree_fingerprint(cls, value: str | None) -> str | None:
        return None if value is None else _check_sha256(value)


class DispositionCount(StrictModel):
    """累積した最終分類ごとの指摘数。"""

    disposition: Disposition
    count: int = Field(ge=0, strict=True)


class LoopError(HerdrPrReviewError):
    """PR 修正ループの成果物または状態遷移が不正。"""


def _context_identity(context: LoopContext) -> dict[str, object]:
    return {
        "schema_version": context.schema_version,
        "run_id": context.run_id,
        "round_number": context.round_number,
        "repository": context.repository.value,
        "pr_number": context.pr_number,
        "head_sha": context.head_sha,
    }


def compute_manifest_sha256(
    context: LoopContext,
    status: ReviewStatus,
    reviews: tuple[ReviewReceipt, ...],
    findings: tuple[ReviewFinding, ...],
) -> str:
    """レビュー入力と指摘一覧を決定的な JSON 表現からハッシュ化する。"""
    payload = {
        "context": _context_identity(context),
        "status": status.value,
        "reviews": [review.model_dump(mode="json") for review in reviews],
        "findings": [finding.model_dump(mode="json") for finding in findings],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def resolve_loop_settings(
    config: LoopSettings,
    *,
    max_iterations: int | None = None,
    hold_action: str | None = None,
) -> EffectiveLoopSettings:
    """項目ごとに runtime > 明示設定 > 組み込み既定値の順で設定を解決する。"""
    iterations = config.max_iterations if max_iterations is None else max_iterations
    action = config.hold_action if hold_action is None else hold_action
    iteration_source = (
        SettingProvenance.RUNTIME
        if max_iterations is not None
        else SettingProvenance.CONFIG
        if "max_iterations" in config.model_fields_set
        else SettingProvenance.BUILTIN
    )
    action_source = (
        SettingProvenance.RUNTIME
        if hold_action is not None
        else SettingProvenance.CONFIG
        if "hold_action" in config.model_fields_set
        else SettingProvenance.BUILTIN
    )
    validated = LoopSettings.model_validate({"max_iterations": iterations, "hold_action": action})
    return EffectiveLoopSettings(
        max_iterations=validated.max_iterations,
        hold_action=validated.hold_action,
        max_iterations_provenance=iteration_source,
        hold_action_provenance=action_source,
    )


def apply_hold_action(original: str, hold_action: str) -> str:
    """Hold だけを指定された Fix/Skip へ変換し、ほかの元分類は維持する。"""
    try:
        disposition = Disposition(original)
    except ValueError as error:
        raise ValueError(f"unknown finding disposition: {original!r}") from error
    if hold_action not in {"fix", "skip"}:
        raise ValueError(f"unknown hold action: {hold_action!r}")
    if disposition is Disposition.HOLD:
        return hold_action
    return disposition.value


def validate_plan(
    plan: LoopPlan,
    *,
    context: LoopContext,
    settings: EffectiveLoopSettings,
    manifest: ReviewManifest,
) -> LoopPlan:
    """計画が今回の要求・入力一覧・有効方針・元レビューに完全一致することを検証する。"""
    if plan.status is not PlanStatus.COMPLETED:
        raise ValueError("failed plan cannot be used")
    if plan.cleanup_status is CleanupStatus.FAILED:
        raise ValueError("plan cleanup failed")
    if context.phase is not LoopPhase.PLAN or plan.context != context:
        raise ValueError("plan context does not match requested context")
    if manifest.status is not ReviewStatus.COMPLETED:
        raise ValueError("review manifest is not completed")
    if manifest.context.phase is not LoopPhase.REVIEW or not manifest.context.same_iteration(context):
        raise ValueError("review manifest context does not match requested context")
    if plan.manifest_sha256 != manifest.manifest_sha256:
        raise ValueError("plan manifest hash does not match review manifest")
    if plan.fixed_policy != settings.hold_action or plan.policy_source is not settings.hold_action_provenance:
        raise ValueError("plan policy or policy provenance does not match effective settings")
    expected_review_ids = tuple(review.review_id for review in manifest.reviews)
    if plan.reviewed_review_ids != expected_review_ids:
        raise ValueError("plan reviewed review IDs do not match manifest")
    if not expected_review_ids:
        raise ValueError("review manifest has no inputs")
    if len(plan.findings) != len(manifest.findings):
        raise ValueError("plan findings do not match manifest findings")
    receipt_ids = set(expected_review_ids)
    for planned, raw_finding in zip(plan.findings, manifest.findings, strict=True):
        if planned.id != raw_finding.id:
            raise ValueError("plan finding IDs do not match manifest")
        if planned.content != raw_finding.content or planned.source != raw_finding.source:
            raise ValueError(f"plan finding {raw_finding.id} rewrites review input content or source")
        if planned.source not in receipt_ids:
            raise ValueError(f"plan finding {planned.id} source does not identify a current review receipt")
        try:
            original_disposition = Disposition(planned.original_disposition)
        except (TypeError, ValueError) as error:
            raise ValueError(f"plan finding {planned.id} has an unknown original disposition") from error
        expected_disposition = apply_hold_action(original_disposition.value, settings.hold_action)
        try:
            final_disposition = Disposition(planned.final_disposition)
        except (TypeError, ValueError) as error:
            raise ValueError(f"plan finding {planned.id} has an unknown final disposition") from error
        if final_disposition.value != expected_disposition:
            raise ValueError(f"plan finding {planned.id} does not follow hold action and original disposition")
        if final_disposition is Disposition.FIX and (
            planned.fix_approach is None
            or not planned.change_targets
            or planned.verification is None
            or not planned.verification_argv
        ):
            raise ValueError(f"Fix finding {planned.id} has an incomplete implementation plan")
        if final_disposition is not Disposition.FIX and (
            planned.fix_approach is not None
            or planned.change_targets
            or planned.verification is not None
            or planned.verification_argv
        ):
            raise ValueError(f"non-Fix finding {planned.id} includes implementation details")
    return plan
