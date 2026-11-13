"""PR v1 の入力モデル。ローカル変換用であり、取得・投稿の権限は扱わない。"""

import re
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("空白だけの文字列は使えません")
    return value


def _repository(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*", value) is None:
        raise ValueError("repository は owner/repo 形式で指定してください")
    return value


Text = Annotated[str, AfterValidator(_not_blank)]
Repository = Annotated[str, AfterValidator(_repository)]
Head = Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{7,40}$", min_length=7, max_length=40)]
FullHead = Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{40}$", min_length=40, max_length=40)]
Number = Annotated[int, Field(ge=1)]
Freshness = Literal["current", "stale", "unknown"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class IssueRef(StrictModel):
    repository: Repository
    number: Number

    @property
    def key(self) -> tuple[str, int]:
        # GitHub の repository 名の大文字小文字で同一 Issue を二重に数えない。
        return self.repository.lower(), self.number


class Issue(IssueRef):
    relation: Literal["closes", "refs"]


class Check(StrictModel):
    id: Text
    kind: Literal["acceptance", "formal", "other"]
    issues: list[IssueRef]
    target: Text
    status: Literal["passed", "failed", "not_run", "not_applicable"]
    result: Text | None
    evidence: Text | None
    head: Head | None
    head_unknown_reason: Text | None
    reason: Text | None
    next_step: Text | None

    @model_validator(mode="after")
    def _requirements(self) -> Self:
        if self.status in ("passed", "failed"):
            if self.result is None or self.evidence is None:
                raise ValueError("passed/failed には result と evidence が必要です")
            if self.head is None and self.head_unknown_reason is None:
                raise ValueError("検証HEAD不明の理由が必要です")
        elif self.reason is None:
            raise ValueError("未実施・適用外の理由が必要です")
        if self.status == "not_run" and self.next_step is None:
            raise ValueError("not_run には確認方法と時期を next_step に指定してください")
        if len({issue.key for issue in self.issues}) != len(self.issues):
            raise ValueError("check の Issue 参照が重複しています")
        return self


class Remaining(StrictModel):
    description: Text
    reason: Text | None
    next_step: Text | None
    evidence: Text | None
    head: Head | None
    tracking: Text | None

    @model_validator(mode="after")
    def _requirements(self) -> Self:
        if self.reason is not None and self.next_step is None:
            raise ValueError("未確認理由には次の確認方法が必要です")
        return self


class PRInput(StrictModel):
    repository: Repository
    title: Text
    summary: Text
    issues: list[Issue]
    checks: Annotated[list[Check], Field(min_length=1)]
    remaining: list[Remaining]
    details: Text
    current_head: FullHead | None

    @model_validator(mode="after")
    def _references(self) -> Self:
        keys = {issue.key for issue in self.issues}
        if len(keys) != len(self.issues):
            raise ValueError("同じ Issue の重複・矛盾する関係は指定できません")
        if len({check.id for check in self.checks}) != len(self.checks):
            raise ValueError("check の id が重複しています")
        if any(issue.key not in keys for check in self.checks for issue in check.issues):
            raise ValueError("check の Issue 参照が issues に存在しません")
        return self


class Snapshot(StrictModel):
    repository: Repository
    number: Number
    body: str
    current_head: FullHead | None = None

    @property
    def key(self) -> tuple[str, int]:
        return self.repository.lower(), self.number


def freshness(measured: str | None, observed: str | None) -> Freshness:
    """完全SHA同士だけ比較する。短縮値から一致・不一致を推測しない。"""
    if measured is None or observed is None or len(measured) != 40 or len(observed) != 40:
        return "unknown"
    return "current" if measured.lower() == observed.lower() else "stale"
