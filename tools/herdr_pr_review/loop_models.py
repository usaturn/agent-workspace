"""PR 修正ループの厳格な共通型と、成果物間の意味検証。"""

import enum
import hashlib
import json
import re
from pathlib import Path
from typing import Self

from pydantic import Field, field_validator, model_validator

from tools.herdr_pr_review.models import (
    HerdrPrReviewError,
    LoopSettings,
    PullRequestTarget,
    Repository,
    StrictModel,
)

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_PATTERN = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    if any(ord(char) < 32 or 127 <= ord(char) < 160 for char in value):
        raise ValueError("must not contain control characters")
    return value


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


class LoopContext(StrictModel):
    """ループ内の各結果を run・round・phase・対象 PR・完全な head SHA で識別する。"""

    run_id: str = Field(min_length=1)
    round_number: int = Field(ge=1, strict=True)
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
    """読み込んだレビュー入力と、その内容を識別する SHA-256。"""

    review_id: str = Field(min_length=1)
    context: LoopContext
    path: Path
    sha256: str

    @field_validator("review_id")
    @classmethod
    def _check_review_id(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: Path) -> Path:
        return _check_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _check_digest(cls, value: str) -> str:
        return _check_sha256(value)


class ReviewFinding(StrictModel):
    """元レビューの指摘。入力時の分類と理由を計画で変更しない。"""

    id: str = Field(min_length=1)
    content: str = Field(min_length=1)
    source: str = Field(min_length=1)
    original_disposition: Disposition
    reason: str = Field(min_length=1)

    @field_validator("id", "content", "source", "reason")
    @classmethod
    def _check_text(cls, value: str) -> str:
        return _nonblank(value)


class ReviewManifest(StrictModel):
    """検証済みの入力一覧と、元レビューから抽出したすべての指摘。"""

    context: LoopContext
    status: ReviewStatus
    manifest_sha256: str
    reviews: tuple[ReviewReceipt, ...] = ()
    findings: tuple[ReviewFinding, ...] = ()

    @field_validator("manifest_sha256")
    @classmethod
    def _check_manifest_digest(cls, value: str) -> str:
        return _check_sha256(value)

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
        expected = compute_manifest_sha256(self.context, self.status, self.reviews, self.findings)
        if self.manifest_sha256 != expected:
            raise ValueError("manifest hash does not match manifest contents")
        return self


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

    @field_validator("id", "content", "source", "reason", "decision_reason")
    @classmethod
    def _check_text(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("fix_approach", "verification")
    @classmethod
    def _check_optional_text(cls, value: str | None) -> str | None:
        return None if value is None else _nonblank(value)

    @field_validator("change_targets")
    @classmethod
    def _check_targets(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        checked = tuple(_nonblank(target) for target in value)
        if len(checked) != len(set(checked)):
            raise ValueError("duplicate change targets")
        return checked

    @model_validator(mode="after")
    def _check_fix_details(self) -> Self:
        if self.final_disposition is Disposition.FIX:
            if self.fix_approach is None or not self.change_targets or self.verification is None:
                raise ValueError("a Fix finding requires fix approach, change targets, and verification")
        elif self.fix_approach is not None or self.change_targets or self.verification is not None:
            raise ValueError("only a Fix finding may include implementation details")
        return self


class LoopPlan(StrictModel):
    """計画成果物。入力・Spec・対象 head へ結び付く全指摘と後片付け結果を持つ。"""

    context: LoopContext
    status: PlanStatus
    manifest_sha256: str
    reviewed_review_ids: tuple[str, ...]
    fixed_policy: str = Field(min_length=1)
    policy_source: str = Field(min_length=1)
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
        return _check_relative_path(value)

    @field_validator("reviewed_review_ids")
    @classmethod
    def _check_review_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        checked = tuple(_nonblank(item) for item in value)
        if len(checked) != len(set(checked)):
            raise ValueError("duplicate reviewed review IDs")
        return checked

    @field_validator("fixed_policy", "policy_source")
    @classmethod
    def _check_policy(cls, value: str) -> str:
        return _nonblank(value)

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
    """実装フェーズの完了または失敗。"""

    context: LoopContext
    status: ExecutionStatus
    worktree: Path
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
        return tuple(_nonblank(path) for path in value)

    @model_validator(mode="after")
    def _check_success(self) -> Self:
        if self.status is ExecutionStatus.COMPLETED and self.commit_sha is None:
            raise ValueError("completed implementation requires a commit SHA")
        return self


class VerificationResult(StrictModel):
    """検証フェーズの結果と、検証した完全な head SHA。"""

    context: LoopContext
    status: ExecutionStatus
    checked_head_sha: str
    commands: tuple[str, ...]
    detail: str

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
        return self


class LoopSummary(StrictModel):
    """1 run の最終状態と完了した round 数。"""

    context: LoopContext
    status: LoopStatus
    rounds_completed: int = Field(ge=0, strict=True)
    final_head_sha: str
    detail: str = ""

    @field_validator("final_head_sha")
    @classmethod
    def _check_final_head(cls, value: str) -> str:
        return _check_git_sha(value)


class LoopError(HerdrPrReviewError):
    """PR 修正ループの成果物または状態遷移が不正。"""


def _context_identity(context: LoopContext) -> dict[str, object]:
    return {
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
    """計画が今回の要求・入力一覧・元レビューに完全一致することを検証する。"""
    if plan.status is not PlanStatus.COMPLETED:
        raise ValueError("failed plan cannot be used")
    if context.phase is not LoopPhase.PLAN or plan.context != context:
        raise ValueError("plan context does not match requested context")
    if manifest.status is not ReviewStatus.COMPLETED:
        raise ValueError("review manifest is not completed")
    if manifest.context.phase is not LoopPhase.REVIEW or not manifest.context.same_iteration(context):
        raise ValueError("review manifest context does not match requested context")
    if plan.manifest_sha256 != manifest.manifest_sha256:
        raise ValueError("plan manifest hash does not match review manifest")
    expected_review_ids = tuple(review.review_id for review in manifest.reviews)
    if plan.reviewed_review_ids != expected_review_ids:
        raise ValueError("plan reviewed review IDs do not match manifest")
    if not expected_review_ids:
        raise ValueError("review manifest has no inputs")
    if len(plan.findings) != len(manifest.findings):
        raise ValueError("plan findings do not match manifest findings")
    for planned, original in zip(plan.findings, manifest.findings, strict=True):
        if planned.id != original.id:
            raise ValueError("plan finding IDs do not match manifest")
        if (
            planned.content != original.content
            or planned.source != original.source
            or planned.original_disposition is not original.original_disposition
            or planned.reason != original.reason
        ):
            raise ValueError(f"plan finding {original.id} rewrites original content or rationale")
        expected_disposition = apply_hold_action(original.original_disposition.value, settings.hold_action)
        try:
            final_disposition = Disposition(planned.final_disposition)
        except (TypeError, ValueError) as error:
            raise ValueError(f"plan finding {original.id} has an unknown final disposition") from error
        if final_disposition.value != expected_disposition:
            raise ValueError(f"plan finding {original.id} does not follow hold action and original disposition")
        if final_disposition is Disposition.FIX and (
            planned.fix_approach is None or not planned.change_targets or planned.verification is None
        ):
            raise ValueError(f"Fix finding {original.id} has an incomplete implementation plan")
    return plan
