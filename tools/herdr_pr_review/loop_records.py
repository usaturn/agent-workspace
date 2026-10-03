"""Leaf records shared by Git, review and finalization (re-exported by existing APIs)."""

import enum
import re
from pathlib import Path

from pydantic import Field, field_validator

from tools.herdr_pr_review.models import PullRequestTarget, StrictModel

_SHA_PATTERN = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _nonblank(value: str) -> str:
    if not value.strip() or any(ord(char) < 32 or 127 <= ord(char) < 160 for char in value):
        raise ValueError("must be nonblank without control characters")
    return value


def _free_text(value: str) -> str:
    if not value.strip() or any((ord(char) < 32 and char not in "\t\n\r") or 127 <= ord(char) < 160 for char in value):
        raise ValueError("must be nonblank without unsupported control characters")
    return value


class PullRequestSnapshot(StrictModel):
    """明示した PR と、現在の head repository/ref/SHA/state と base branch。"""

    target: PullRequestTarget
    head_repository: str
    head_branch: str
    head_sha: str
    state: str
    # Old schema-v1 records remain readable, but None grants no merge/recovery authority.
    base_branch: str | None = None

    @field_validator("head_repository")
    @classmethod
    def _check_repository(cls, value: str) -> str:
        if not _REPOSITORY_PATTERN.fullmatch(value):
            raise ValueError("head repository must be owner/repository")
        return value

    @field_validator("head_branch")
    @classmethod
    def _check_branch(cls, value: str) -> str:
        if not value or value.startswith("-") or any(ord(char) < 32 for char in value):
            raise ValueError("head branch is invalid")
        return value

    @field_validator("base_branch")
    @classmethod
    def _check_base_branch(cls, value: str | None) -> str | None:
        return None if value is None else cls._check_branch(value)

    @field_validator("head_sha")
    @classmethod
    def _check_sha(cls, value: str) -> str:
        if not _SHA_PATTERN.fullmatch(value):
            raise ValueError("head SHA must be a full lowercase Git hash")
        return value

    @field_validator("state")
    @classmethod
    def _check_state(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"OPEN", "CLOSED", "MERGED"}:
            raise ValueError("unknown pull request state")
        return normalized


class Disposition(enum.StrEnum):
    RESOLVED = "resolved"
    FIX = "fix"
    HOLD = "hold"
    SKIP = "skip"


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
