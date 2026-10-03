"""Typed, immutable evidence and step results for controller-owned finalization."""

from __future__ import annotations

import enum
import re
from typing import Literal, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.loop_models import FindingClassification
from tools.herdr_pr_review.models import PullRequestTarget, StrictModel

_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def _git_sha(value: str) -> str:
    if not _SHA.fullmatch(value):
        raise ValueError("must be a full lowercase Git hash")
    return value


class IssueReference(StrictModel):
    """An explicit Issue identity, including cross-repository links (never a PR)."""

    repository: str
    number: int = Field(ge=1, strict=True)
    url: str

    @field_validator("repository")
    @classmethod
    def _repository(cls, value: str) -> str:
        if not _REPOSITORY.fullmatch(value):
            raise ValueError("repository must be owner/repository")
        return value

    @model_validator(mode="after")
    def _identity(self) -> Self:
        if self.url != f"https://github.com/{self.repository}/issues/{self.number}":
            raise ValueError("Issue URL does not match repository/number")
        return self


class IssueSnapshot(StrictModel):
    reference: IssueReference
    state: Literal["OPEN", "CLOSED"]
    body: str
    open_child_count: int = Field(ge=0, strict=True)


class IssueCompletionAssessment(StrictModel):
    close_eligible: StrictBool
    reason: str = Field(min_length=1)


class CheckEvidence(StrictModel):
    """CI evidence attached to a specific commit, not just a PR's latest label."""

    name: str = Field(min_length=1)
    head_sha: str
    status: str = Field(min_length=1)
    conclusion: str | None

    @field_validator("head_sha")
    @classmethod
    def _head(cls, value: str) -> str:
        return _git_sha(value)


class MergeReadiness(StrictModel):
    snapshot: PullRequestSnapshot
    is_draft: StrictBool
    mergeable: Literal["MERGEABLE", "CONFLICTING", "UNKNOWN"]
    merge_state_status: str = Field(min_length=1)
    checks: tuple[CheckEvidence, ...]
    merge_commit_sha: str | None = None

    @field_validator("merge_commit_sha")
    @classmethod
    def _merge_sha(cls, value: str | None) -> str | None:
        return None if value is None else _git_sha(value)


class FinalizationStepStatus(enum.StrEnum):
    NOT_STARTED = "not_started"
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    DEFERRED = "deferred"
    FAILED = "failed"
    UNKNOWN = "unknown"


class FinalizationRequest(StrictModel):
    target: PullRequestTarget
    reviewed_snapshot: PullRequestSnapshot
    review_completed: StrictBool
    final_classifications: tuple[FindingClassification, ...]
    fixes_made: StrictBool

    @model_validator(mode="after")
    def _identity(self) -> Self:
        if self.target != self.reviewed_snapshot.target:
            raise ValueError("finalization target does not match reviewed snapshot")
        if self.reviewed_snapshot.state != "OPEN":
            raise ValueError("reviewed snapshot must have been open")
        ids = [finding.finding_id for finding in self.final_classifications]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate final classifications")
        return self


class IssueFinalizationResult(StrictModel):
    reference: IssueReference
    assessment: IssueCompletionAssessment | None = None
    comment_status: FinalizationStepStatus = FinalizationStepStatus.NOT_STARTED
    close_status: FinalizationStepStatus = FinalizationStepStatus.NOT_STARTED
    state: Literal["OPEN", "CLOSED"] | None = None
    detail: str = ""


class FinalizationResult(StrictModel):
    target: PullRequestTarget
    reviewed_head_sha: str
    comment_status: FinalizationStepStatus = FinalizationStepStatus.NOT_STARTED
    verification_status: FinalizationStepStatus = FinalizationStepStatus.NOT_STARTED
    merge_status: FinalizationStepStatus = FinalizationStepStatus.NOT_STARTED
    merge_sha: str | None = None
    issues: tuple[IssueFinalizationResult, ...] = ()
    detail: str = ""

    @field_validator("reviewed_head_sha", "merge_sha")
    @classmethod
    def _sha(cls, value: str | None) -> str | None:
        return None if value is None else _git_sha(value)

    @model_validator(mode="after")
    def _confirmed_merge(self) -> Self:
        if self.merge_status is FinalizationStepStatus.SUCCEEDED and self.merge_sha is None:
            raise ValueError("successful merge requires a confirmed merge SHA")
        if self.merge_sha is not None and self.merge_status is not FinalizationStepStatus.SUCCEEDED:
            raise ValueError("merge SHA requires successful remote confirmation")
        identities = [(issue.reference.repository, issue.reference.number) for issue in self.issues]
        if len(identities) != len(set(identities)):
            raise ValueError("duplicate Issue results")
        return self
