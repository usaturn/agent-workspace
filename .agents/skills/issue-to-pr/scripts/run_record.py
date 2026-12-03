"""Build, check, and post one ``issue-to-pr`` run record on its Issue (Issue #873).

The controller calls ``inspect`` once at the start of a run. It writes the binding (repository and Issue
number) to a new state file and returns the metadata estimate and the ``size:`` label separately. A broken
metadata block, an old Issue without one, or an unknown size label is reported without making the run fail.

The controller calls ``post`` at one of the run's ends. The measurements and the size classification are not
accepted from the request: the active and waiting minutes come from ``issue_budget.py show``, and the
``actual_size`` comes from the ``size:`` label descriptions in the shared issue-format rules. Before the one
POST, the helper checks the binding, the target Issue, existing trusted run-record comments on every page, and
the rendered comment with Gitleaks. It never retries or edits a comment. A failure is saved in
``result.json`` and returned as a non-zero exit code; the run's own outcome is left unchanged.
During composition, ``post`` rejects stops without a stage before reading or writing on GitHub.

``loop-chain`` records terminal review-loop runs against the same Issue budget; ``loop-chain-status``
reads the accumulated cycle count and budget without updating either file.
``pr-create`` checks GitHub before creating a PR and reconciles the result without retrying the write.
"""

from __future__ import annotations

import argparse
import fcntl
import html
import importlib.util
import json
import math
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal, Never, Self, cast
from urllib.parse import quote

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    TypeAdapter,
    ValidationError,
    field_serializer,
    field_validator,
    model_validator,
)

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = ROOT / ".agents" / "scripts"
ISSUE_FORMAT = SCRIPTS / "issue_format.py"
ISSUE_BUDGET = SCRIPTS / "issue_budget.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.workspace import Registry, WorkspaceError, load_registry  # noqa: E402
from tools.workspace.git import repo_from_url  # noqa: E402
from tools.workspace.registry import REPO_PATTERN  # noqa: E402

TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
ISSUE_URL = re.compile(
    r"^https://github\.com/(?P<repository>[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*)"
    r"/issues/(?P<number>[1-9][0-9]*)$"
)
PULL_URL = re.compile(rf"^https://github\.com/(?P<repository>{REPO_PATTERN})/pull/(?P<number>[1-9][0-9]*)$")
GITHUB_SHA_PATTERN = r"^[A-Fa-f0-9]{40}$"
UP_TO = re.compile(r"^能動時間\s*(?P<number>[0-9]+(?:\.[0-9]+)?)\s*(?P<unit>分|時間)以内")
OVER = re.compile(r"^能動時間\s*(?P<number>[0-9]+(?:\.[0-9]+)?)\s*(?P<unit>分|時間)を超える")
REMOVED_ENV = ("GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML")


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic のモデルが自分のモジュールで型を解決できるように、実行の前に登録する
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fmt = _load_module("issue_format", ISSUE_FORMAT)
if TYPE_CHECKING:
    from ....scripts.issue_format import TokenCounts
else:
    TokenCounts = fmt.TokenCounts

issue_budget = _load_module("issue_budget", ISSUE_BUDGET)
base_info_module = _load_module("issue_to_pr_base_info_for_run_record", Path(__file__).with_name("base_info.py"))


def _publish_registry() -> Registry:
    return base_info_module.load_publish_registry()


class Failure(Exception):
    """A failed check or command. The message never contains response bodies."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _absolute(value: str) -> str:
    if not Path(value).is_absolute():
        raise ValueError("must be an absolute path")
    return value


class PostRequest(_Strict):
    """The controller's request. Measurements and the size classification are not fields here."""

    target: str
    repository: str
    number: int = Field(ge=1)
    ledger: str
    runtime: str
    model: str
    session: str | None
    outcome: Literal["pr_created", "merged", "stopped"]
    tasks: tuple[dict[str, object], ...]
    stops: tuple[dict[str, object], ...]
    resumes: int = Field(ge=0)
    review_cycles: int | None = Field(ge=0)
    pr: str | None

    @field_validator("target", "ledger")
    @classmethod
    def _absolute_path(cls, value: str) -> str:
        return _absolute(value)

    @field_validator("repository")
    @classmethod
    def _repository(cls, value: str) -> str:
        if REPOSITORY.fullmatch(value) is None:
            raise ValueError("must be written as owner/name")
        return value


class Binding(BaseModel):
    """The inspect state. It is written once and only binds the target at the start of the run."""

    model_config = ConfigDict(extra="ignore", strict=True)

    repository: str
    number: int = Field(ge=1)


class BudgetSummary(BaseModel):
    """The part of ``issue_budget.py show`` that the record uses. The ledger is only read."""

    model_config = ConfigDict(extra="ignore", strict=True)

    state: Literal["active", "waiting_user", "ended"]
    started_at: AwareDatetime
    wall_seconds: float = Field(ge=0, allow_inf_nan=False)
    active_seconds: float = Field(ge=0, allow_inf_nan=False)
    user_wait_seconds: float = Field(ge=0, allow_inf_nan=False)


class _LoopInput(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)


class _LoopResult(_LoopInput):
    outcome: Literal["stopped", "no_fix_needed", "fixes_pushed"]
    ended_by: Literal["abort", "outcome", "cycle_limit"]
    stop_reason: str | None = None
    merged: bool
    cycles: int = Field(ge=0)


class _LoopPr(_LoopInput):
    url: str


class _LoopInvestigationResultInput(_LoopInput):
    recommendation: str | None = None


class _LoopInvestigationVerdictInput(_LoopInput):
    decision: str | None = None


class _LoopInvestigationInput(_LoopInput):
    kind: str
    n: int
    role: str
    state: str
    head: str
    result: _LoopInvestigationResultInput | None = None
    verdict: _LoopInvestigationVerdictInput | None = None


class _LoopLaunch(_LoopInput):
    id: str
    previous_run_id: str | None = None
    valid_reviews: int = 0
    required_streak: int = 0
    cycles_carried: int = 0
    cycles_consumed: int | None = None
    investigations: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    structural_pushes: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])


class _LoopStatus(_LoopInput):
    status: Literal["ok"] = "ok"
    run_id: str = Field(min_length=1)
    state: str
    owns_lock: bool
    lock_owner: str | None
    result: _LoopResult | None
    original_result: _LoopResult | None = None
    pr: _LoopPr | None = None
    launch: _LoopLaunch | None = None


class _LoopOptions(_LoopInput):
    max_cycles: int = Field(gt=0)


class _BaseMerge(_LoopInput):
    commit: str = Field(min_length=1)
    parents: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)


class _LoopCycleLimit(_Strict):
    # loop.py の CycleLimit の全項目を持つ。loop.py に項目を足してここに足し忘れると、読み取りがエラーで止まる
    source: str
    requested: int = Field(gt=0)
    effective: int = Field(gt=0)
    extension: dict[str, object] | None = None
    declined: dict[str, object] | None = None
    last_decision: dict[str, object] | None = None


class _LoopRun(_LoopInput):
    run_id: str = Field(min_length=1)
    state: str
    options: _LoopOptions
    base_merge: _BaseMerge | None = None
    launch: _LoopLaunch | None = None
    cycle_limit: _LoopCycleLimit | None = None
    pending_cycle_end: dict[str, object] | None = None


class _LoopReviewer(_LoopInput):
    verdict: Literal["accepted", "rejected"]


class _LoopReview(_LoopInput):
    reviewers: list[_LoopReviewer]


class _LoopCycle(_LoopInput):
    run_id: str | None = None
    state: str
    review: _LoopReview | None = None
    planning: dict[str, object] | None = None


class _RecoverOutput(_LoopInput):
    status: Literal["ok"]
    run_id: str
    state: Literal["ended", "abandoned"]
    result: _LoopResult | None
    lock_released: bool
    retained: list[str]

    @model_validator(mode="after")
    def _check_terminal_state(self) -> Self:
        if not self.lock_released or (self.state == "ended") != (self.result is not None):
            raise ValueError("recover must report a consistent terminal result and a released lock")
        return self


class _LoopBudget(_LoopInput):
    active_seconds: float = Field(ge=0, allow_inf_nan=False)
    budget_seconds: float = Field(gt=0, allow_inf_nan=False)
    remaining_seconds: float = Field(allow_inf_nan=False)
    retry_limit: int = Field(ge=0)

    def minutes(self) -> dict[str, float]:
        return {
            "active_minutes": self.active_seconds / 60,
            "budget_minutes": self.budget_seconds / 60,
            "remaining_minutes": self.remaining_seconds / 60,
        }


class _LoopChainInvestigation(_Strict):
    name: str
    role: str
    state: str
    head: str
    recommendation: str | None = None
    verdict: str | None = None


class _LoopChainLaunch(_Strict):
    id: str
    previous_run_id: str | None = None
    valid_reviews: int = 0
    required_streak: int = 0
    cycles_consumed: int | None = None
    investigations: list[_LoopChainInvestigation] = Field(default_factory=list[_LoopChainInvestigation])
    structural_pushes: list[str] = Field(default_factory=list[str])


class _LoopChainEntry(_Strict):
    run_id: str = Field(min_length=1)
    run_dir: str
    state: Literal["ended", "abandoned"]
    result: _LoopResult | None
    cycles: int = Field(ge=0)
    max_cycles: int = Field(gt=0)
    base_merge: _BaseMerge | None
    base_merge_reviewed: bool | None
    signature: str | None
    applied_means: str | None
    planned_next_means: str | None
    counted_failure: bool
    at: AwareDatetime
    recover_output: _RecoverOutput | None = Field(default=None, exclude_if=lambda value: value is None)
    launch: _LoopChainLaunch | None = Field(default=None, exclude_if=lambda value: value is None)
    cycle_limit: _LoopCycleLimit | None = Field(default=None, exclude_if=lambda value: value is None)


@dataclass(frozen=True)
class SizeTier:
    """One ``size:`` label. A closed tier has an upper bound; the final tier has a lower bound."""

    value: str
    upper: float | None
    lower: float | None


def _print_json(value: object) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def _write_new(path: Path, text: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
    except OSError, UnicodeError:
        # Only a file that this call created is removed. A pre-existing state is never touched.
        path.unlink(missing_ok=True)
        raise


def _create_binding(path: Path, binding: Binding) -> None:
    text = json.dumps({"repository": binding.repository, "number": binding.number}, ensure_ascii=False, indent=2)
    _write_new(path, text + "\n")


def _read_binding(path: Path) -> Binding:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError, UnicodeError:
        raise Failure("inspect の state を読みませんでした") from None
    try:
        return Binding.model_validate_json(text)
    except ValidationError:
        raise Failure("inspect の state の形式が正しくありません") from None


def _validation_message(error: ValidationError) -> str:
    parts: list[str] = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False):
        place = ".".join(str(item) for item in detail["loc"])
        parts.append(f"{place}: {detail['msg']}" if place else str(detail["msg"]))
    return "; ".join(parts)


def _run_gh(args: Sequence[str], *, input_text: str | None = None) -> str:
    try:
        result = subprocess.run(
            ["gh", *args],
            input=input_text,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        raise Failure("gh を起動できませんでした") from None
    if result.returncode:
        raise Failure(f"gh の呼び出しに失敗しました（終了コード {result.returncode}）")
    return result.stdout


def _fetch_issue(repository: str, number: int) -> dict[str, object]:
    raw = _run_gh(["api", "--hostname", "github.com", f"repos/{repository}/issues/{number}"])
    try:
        value: object = json.loads(raw)
    except json.JSONDecodeError:
        raise Failure("GitHub の Issue の応答を JSON として読めませんでした") from None
    if not isinstance(value, dict):
        raise Failure("GitHub の Issue の応答がオブジェクトではありません")
    issue = cast(dict[str, object], value)
    html_url = issue.get("html_url")
    response_number = issue.get("number")
    if not isinstance(html_url, str) or type(response_number) is not int:
        raise Failure("GitHub の Issue の応答に html_url か number がありません")
    if issue.get("pull_request") is not None:
        raise Failure("指定した番号は Pull Request です")
    match = ISSUE_URL.fullmatch(html_url)
    if (
        match is None
        or match["repository"].casefold() != repository.casefold()
        or int(match["number"]) != number
        or response_number != number
    ):
        raise Failure("GitHub の応答は指定した Issue ではありません")
    return issue


def _metadata_view(issue: dict[str, object]) -> dict[str, object]:
    body = issue.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        return {
            "status": "broken",
            "version": None,
            "reason": "body is not a string",
            "line": None,
            "estimate": None,
        }
    extracted = fmt.extract_block(body, "metadata")
    estimate: object = None
    if extracted.status == "ok" and extracted.value is not None and extracted.value.estimate is not None:
        estimate = extracted.value.estimate.model_dump(mode="json")
    return {
        "status": extracted.status,
        "version": extracted.version,
        "reason": extracted.reason,
        "line": extracted.line,
        "estimate": estimate,
    }


def _size_labels(repository: str) -> tuple[Any, ...]:
    """Read the ``size:`` labels from the shared issue-format rules, not a copy in this helper."""
    try:
        rules = fmt.load_rules(repository)
    except (ValueError, OSError, UnicodeError) as error:
        raise Failure(f"issue-format の規則を読めませんでした（{type(error).__name__}）") from None
    labels = tuple(label for label in rules.labels if label.family == "size")
    if not labels:
        raise Failure("size ラベルが定義されていません")
    return labels


def _size_view(issue: dict[str, object], repository: str) -> dict[str, object]:
    labels = issue.get("labels")
    if not isinstance(labels, list):
        return {"status": "broken", "label": None, "name": None, "reason": "labels is not an array"}
    names: list[str] = []
    for item in cast(list[object], labels):
        name = cast(dict[str, object], item).get("name") if isinstance(item, dict) else None
        if not isinstance(name, str):
            return {"status": "broken", "label": None, "name": None, "reason": "a label has no string name"}
        names.append(name)
    try:
        definitions = {label.name.casefold(): label for label in _size_labels(repository)}
    except Failure as error:
        return {"status": "broken", "label": None, "name": None, "reason": str(error)}
    candidates = {
        name.casefold(): name for name in names if ":" in name and name.split(":", 1)[0].strip().casefold() == "size"
    }
    if not candidates:
        return {"status": "missing", "label": None, "name": None, "reason": None}
    if len(candidates) > 1:
        return {
            "status": "ambiguous",
            "label": None,
            "name": None,
            "reason": "more than one size label is attached",
        }
    name = next(iter(candidates.values()))
    definition = definitions.get(name.casefold())
    if definition is None:
        return {
            "status": "unknown",
            "label": name.split(":", 1)[1].strip(),
            "name": name,
            "reason": "the size label is not defined in the issue-format rules",
        }
    return {"status": "ok", "label": definition.value, "name": name, "reason": None}


def _show_budget(ledger: Path) -> BudgetSummary:
    try:
        result = subprocess.run(
            [sys.executable, str(ISSUE_BUDGET), "show", "--ledger", str(ledger)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        raise Failure("issue_budget.py show を起動できませんでした") from None
    if result.returncode:
        raise Failure(f"issue_budget.py show に失敗しました（終了コード {result.returncode}）")
    try:
        summary = BudgetSummary.model_validate_json(result.stdout)
    except ValidationError:
        raise Failure("issue_budget.py show の出力を読めませんでした") from None
    if summary.state != "ended":
        raise Failure("ledger が end で閉じていません")
    if summary.active_seconds > summary.wall_seconds:
        raise Failure("ledger の能動時間が壁時計を超えています")
    return summary


def _boundary(match: re.Match[str]) -> float:
    value = float(match["number"])
    return value * 60.0 if match["unit"] == "時間" else value


def _size_tiers(repository: str) -> tuple[SizeTier, ...]:
    tiers: list[SizeTier] = []
    for label in _size_labels(repository):
        description = label.description.strip()
        up_to = UP_TO.match(description)
        over = OVER.match(description)
        if up_to is not None:
            tiers.append(SizeTier(label.value, _boundary(up_to), None))
        elif over is not None:
            tiers.append(SizeTier(label.value, None, _boundary(over)))
        else:
            raise Failure(f"size ラベル {label.name} の説明を能動時間の区分として解釈できません")
    if len({tier.value for tier in tiers}) != len(tiers):
        raise Failure("同じ size の区分が複数定義されています")
    if tiers[-1].upper is not None or tiers[-1].lower is None:
        raise Failure("size の最後の区分が「を超える」になっていません")
    closed = tiers[:-1]
    if not closed or any(tier.upper is None for tier in closed):
        raise Failure("size の区分の並びが「以内」の後に「を超える」になっていません")
    uppers = [cast(float, tier.upper) for tier in closed]
    if any(upper <= 0 for upper in uppers) or any(
        left >= right for left, right in zip(uppers, uppers[1:], strict=False)
    ):
        raise Failure("size の能動時間の上限が昇順になっていないか、重複しています")
    if tiers[-1].lower != uppers[-1]:
        raise Failure("size の最後の「以内」と「を超える」の境界が連続していません")
    if sorted(tiers, key=lambda tier: tier.upper if tier.upper is not None else cast(float, tier.lower)) != tiers:
        raise Failure("size の区分が能動時間の昇順に並んでいません")
    return tuple(tiers)


def _size_for(tiers: Sequence[SizeTier], active_minutes: float) -> str:
    if not math.isfinite(active_minutes) or active_minutes < 0:
        raise Failure("能動時間が 0 以上の有限の数ではありません")
    for tier in tiers:
        if tier.upper is not None and active_minutes <= tier.upper:
            return tier.value
    final = tiers[-1]
    if final.lower is not None and active_minutes > final.lower:
        return final.value
    raise Failure("能動時間に当てはまる size の区分がありません")


def _check_pr(pr: str | None, repository: str) -> str | None:
    if pr is None:
        return None
    match = PULL_URL.fullmatch(pr)
    if match is None:
        raise Failure("pr は Pull Request の URL で指定してください（PR 番号だけでは指定できません）")
    pr_repository = match["repository"].casefold()
    if pr_repository == repository.casefold():
        return pr
    try:
        entry = _publish_registry().find_repo(repository)
    except WorkspaceError, OSError:
        entry = None
    if entry is not None and entry.upstream is not None and pr_repository == entry.upstream.casefold():
        return pr
    raise Failure("pr が対象のリポジトリまたは宣言された上流の Pull Request ではありません")


_STOP_STAGE_GUIDANCE = "止まった工程を .agents/issue-format.md の 6 章の表から選んでください"


class _StopStageFailure(Failure):
    def __init__(self, locations: tuple[str, ...]) -> None:
        self.locations = locations
        super().__init__(f"{', '.join(locations)} が未指定です。{_STOP_STAGE_GUIDANCE}")


def _stop_stage_rejection(error: _StopStageFailure, request_path: Path) -> dict[str, object]:
    return {
        "scope": "operation",
        "kind": "stop_stage",
        "target": {"kind": "run_record_request", "path": str(request_path)},
        "errors": [
            {"check": "stop_stage", "location": location, "message": _STOP_STAGE_GUIDANCE}
            for location in error.locations
        ],
        "preserved": [],
        "next_operations": [
            {
                "operation": "post",
                "when": "各停止に stage を足した新しい request を用意したとき",
                "effect": "GitHub に何も読み書きしていないので、新しい出力先で 1 回だけ実行し直す",
            }
        ],
        "history": [],
    }


def _controller_tokens(runtime: str, session: str | None, started_at: datetime, ended_at: datetime) -> TokenCounts:
    if runtime != "claude-code":
        return TokenCounts(unmeasured_reason="runtime_unsupported")
    if session is None or re.fullmatch(r"[A-Za-z0-9._-]+", session) is None:
        return TokenCounts(unmeasured_reason="session_unknown")

    unavailable = TokenCounts(unmeasured_reason="log_unavailable")
    try:
        projects = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
        paths = list(projects.glob(f"*/{session}.jsonl"))
        if len(paths) != 1 or not paths[0].is_file():
            return unavailable
    except Exception:
        return unavailable

    unreported = TokenCounts(unmeasured_reason="not_reported")
    latest: dict[str, dict[str, int] | None] = {}
    totals = dict.fromkeys(
        ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"), 0
    )
    try:
        with paths[0].open(encoding="utf-8") as stream:
            for line in stream:
                event: Any = json.loads(line)
                if event.get("type") != "assistant":
                    continue
                raw_message: object = event.get("message")
                if not isinstance(raw_message, dict):
                    continue
                message = cast(dict[str, object], raw_message)
                # Claude Code が API を呼ばずに作った行は数えない。
                if message.get("model") == "<synthetic>":
                    continue
                if (usage := message.get("usage")) is None:
                    continue
                timestamp = datetime.fromisoformat(event["timestamp"])
                if timestamp.utcoffset() is None:
                    return unreported
                if not started_at <= timestamp <= ended_at:
                    continue
                message_id: object = message.get("id")
                if not isinstance(message_id, str) or not message_id:
                    return unreported
                latest.setdefault(message_id, None)
                if not isinstance(usage, dict):
                    continue
                counts = cast(dict[str, object], usage)
                complete: dict[str, int] = {}
                for key in totals:
                    value = counts.get(key)
                    if type(value) is not int or value < 0:
                        break
                    complete[key] = value
                else:
                    latest[message_id] = complete
        if not latest:
            return unreported
        for complete_usage in latest.values():
            if complete_usage is None:
                return unreported
            for key in totals:
                totals[key] += complete_usage[key]
        # 合計がすべて 0 なら、使用量が 1 件も報告されなかった期間。
        if not any(totals.values()):
            return unreported
        cache_read = totals["cache_read_input_tokens"]
        cache_write = totals["cache_creation_input_tokens"]
        return TokenCounts(
            input_tokens=totals["input_tokens"] + cache_read + cache_write,
            output_tokens=totals["output_tokens"],
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
        )
    except OSError, UnicodeError:
        return unavailable
    except Exception:
        # 記録の解析や検証に失敗しても、一部の合計を出したり投稿を止めたりしない。
        return unreported


def _build_record(request: PostRequest, summary: BudgetSummary, actual_size: str) -> Any:
    try:
        tasks = tuple(fmt.TaskTime.model_validate(item) for item in request.tasks)
        stops = tuple(fmt.Stop.model_validate(item) for item in request.stops)
    except ValidationError as error:
        raise Failure(f"tasks か stops が形式に合いません（{_validation_message(error)}）") from None
    missing_stages = tuple(f"stops[{index}].stage" for index, stop in enumerate(stops) if stop.stage is None)
    if missing_stages:
        raise _StopStageFailure(missing_stages)
    ended_at = summary.started_at + timedelta(seconds=summary.wall_seconds)
    payload = {
        "issue": {"repository": request.repository, "number": request.number},
        "skill": "issue-to-pr",
        "session": request.session,
        "runtime": request.runtime,
        "model": request.model,
        "started_at": summary.started_at,
        "ended_at": ended_at,
        "outcome": request.outcome,
        "active_minutes": summary.active_seconds / 60,
        "user_wait_minutes": summary.user_wait_seconds / 60,
        "tasks": tasks,
        "actual_size": actual_size,
        "stops": stops,
        "resumes": request.resumes,
        "review_cycles": request.review_cycles,
        "pr": _check_pr(request.pr, request.repository),
        "controller_tokens": _controller_tokens(request.runtime, request.session, summary.started_at, ended_at),
    }
    try:
        return fmt.RunRecord.model_validate(payload)
    except ValidationError as error:
        raise Failure(f"実行記録が形式に合いません（{_validation_message(error)}）") from None


def _number(value: float) -> str:
    return str(int(value)) if value.is_integer() else repr(value)


def _details(prefix: str, text: str) -> list[str]:
    lines = text.splitlines() or [""]
    return [prefix + lines[0], *(f"  {line}" for line in lines[1:])]


def _human_free(text: str) -> str:
    """Escape free text so that it cannot start a fence or an issue-format block in the human body."""
    return html.escape(text, quote=False).replace("`", "&#96;").replace("~", "&#126;")


def _human_text(record: Any) -> str:
    if record.outcome == "pr_created":
        result = f"PR を作成した（{record.pr}）"
    elif record.outcome == "merged":
        result = f"PR をマージした（{record.pr}）"
    else:
        result = "停止した"
    lines = [
        "## issue-to-pr の実行記録",
        "",
        f"- 結果: {result}",
        f"- 能動時間: {_number(record.active_minutes)} 分（区分 {record.actual_size}）",
    ]
    if record.tasks:
        lines.append("- 主要 Task の内訳:")
        for task in record.tasks:
            task_lines = _details("  - ", _human_free(task.name))
            task_lines[0] += f": {_number(task.minutes)} 分"
            lines.extend(task_lines)
    if record.stops:
        lines.append("- 停止:")
        for stop in record.stops:
            kind = "想定" if stop.kind == "expected" else "予期しない"
            lines.extend(_details(f"  - {kind}（{stop.stage}）: ", _human_free(stop.reason)))
    else:
        lines.append("- 停止: なし")
    lines.append(f"- 再開回数: {record.resumes}")
    lines.append(f"- レビュー修正サイクル数: {'なし' if record.review_cycles is None else record.review_cycles}")
    if (tokens := record.controller_tokens) is not None:
        if tokens.unmeasured_reason is not None:
            lines.append(f"- 司令塔のトークン数: 未計測（{tokens.unmeasured_reason}）")
        else:
            lines.append(
                f"- 司令塔のトークン数: 入力 {tokens.input_tokens}"
                f"（キャッシュの読み出し {tokens.cache_read_tokens}・書き込み {tokens.cache_write_tokens} を含む）、"
                f"出力 {tokens.output_tokens}"
            )
    if record.pr is not None:
        lines.append(f"- PR: {record.pr}")
    return "\n".join(lines)


def _comment_pages(raw: str) -> list[list[object]]:
    try:
        value: object = json.loads(raw)
    except json.JSONDecodeError:
        raise Failure("Issue のコメントの応答を JSON として読めませんでした") from None
    if not isinstance(value, list):
        raise Failure("Issue のコメントの応答が配列ではありません")
    items = cast(list[object], value)
    if not items:
        return []
    if all(isinstance(item, list) for item in items):
        return [cast(list[object], item) for item in items]
    if all(isinstance(item, dict) for item in items):
        return [items]
    raise Failure("Issue のコメントの応答のページの形が不正です")


def _same_run(candidate: Any, record: Any) -> bool:
    if (
        candidate.issue.repository.casefold() != record.issue.repository.casefold()
        or candidate.issue.number != record.issue.number
        or candidate.session != record.session
    ):
        return False
    if record.session is None and (candidate.runtime != record.runtime or candidate.model != record.model):
        return False
    return candidate.started_at == record.started_at


def _find_existing(record: Any) -> tuple[bool, str | None]:
    endpoint = f"repos/{record.issue.repository}/issues/{record.issue.number}/comments"
    raw = _run_gh(["api", "--hostname", "github.com", "--paginate", "--slurp", endpoint])
    for page in _comment_pages(raw):
        for item in page:
            if not isinstance(item, dict):
                raise Failure("Issue のコメントの応答にオブジェクトでない要素があります")
            comment = cast(dict[str, object], item)
            if comment.get("author_association") not in TRUSTED_ASSOCIATIONS:
                continue
            body = comment.get("body")
            if not isinstance(body, str):
                continue
            extracted = fmt.extract_block(body, "run-record")
            if extracted.status != "ok" or not isinstance(extracted.value, fmt.RunRecord):
                continue
            if _same_run(extracted.value, record):
                url = comment.get("html_url")
                return True, url if isinstance(url, str) else None
    return False, None


class _ScanFinding(BaseModel):
    # 検出ルールの ID だけを読み、Secret や Match は保持しない。
    model_config = ConfigDict(extra="ignore", strict=True)

    rule_id: str | None = Field(default=None, alias="RuleID")


_SCAN_REPORT = TypeAdapter(list[_ScanFinding])


class _ScanFailure(Failure):
    def __init__(self, kind: Literal["unavailable", "detected"], findings: Sequence[_ScanFinding] = ()) -> None:
        self.kind = kind
        self.finding_count = len(findings)
        self.rule_ids = sorted({finding.rule_id for finding in findings if finding.rule_id is not None})
        super().__init__("Gitleaks が秘密を検出したか、検査を実行できませんでした")


def _scan_comment(comment: str) -> None:
    """Scan one isolated file. Only a zero exit without findings allows posting."""
    try:
        with tempfile.TemporaryDirectory(prefix="issue-run-record-scan-") as directory:
            work = Path(directory)
            target = work / "comment"
            target.mkdir(mode=0o700)
            (target / "comment.md").write_text(comment, encoding="utf-8", newline="\n")
            ignore = work / "gitleaksignore"
            ignore.write_text("", encoding="utf-8")
            report = work / "report.json"
            env = {key: value for key, value in os.environ.items() if key not in REMOVED_ENV}
            result = subprocess.run(
                [
                    "gitleaks",
                    "dir",
                    str(target),
                    "--redact",
                    "--no-banner",
                    "--ignore-gitleaks-allow",
                    "--gitleaks-ignore-path",
                    str(ignore),
                    "--report-format",
                    "json",
                    "--report-path",
                    str(report),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                timeout=120,
                check=False,
            )
            try:
                findings = _SCAN_REPORT.validate_json(report.read_bytes())
            except FileNotFoundError:
                # 終了コードが 0 のときに報告ファイルが無い場合も、検出なしとして扱う。
                findings = []
    except OSError, subprocess.TimeoutExpired, UnicodeError, ValidationError:
        raise _ScanFailure("unavailable") from None
    if result.returncode == 0 and not findings:
        return
    if result.returncode != 0 and findings:
        raise _ScanFailure("detected", findings)
    raise _ScanFailure("unavailable", findings)


def _scan_error(location: str, error: _ScanFailure) -> dict[str, str]:
    message = "秘密を検出しました" if error.kind == "detected" else "秘密の有無を確かめられませんでした"
    return {"check": "gitleaks", "location": location, "kind": error.kind, "message": message}


def _scan_rejection(error: _ScanFailure, request: PostRequest, output_dir: Path) -> dict[str, object]:
    errors: list[dict[str, str]] = []
    if error.kind == "detected":
        for group, field, entries in (("tasks", "name", request.tasks), ("stops", "reason", request.stops)):
            for index, entry in enumerate(entries):
                # _build_record で確認済みの request の値を、整形せず 1 欄ずつ検査する。
                try:
                    _scan_comment(cast(str, entry[field]))
                except _ScanFailure as field_error:
                    errors.append(_scan_error(f"{group}[{index}].{field}", field_error))
        when = "検出元を特定し、該当する欄から秘密を除いた新しい request を用意したとき"
    else:
        when = "Gitleaks を起動・実行できなかった原因を直したとき"
    if not any(item["kind"] == "detected" for item in errors):
        errors.insert(0, _scan_error("comment.md", error))
    comment_path = str(output_dir / "comment.md")
    return {
        "scope": "operation",
        "kind": error.kind,
        "target": {"kind": "run_record_comment", "path": comment_path},
        "errors": errors,
        "finding_count": error.finding_count,
        "rule_ids": error.rule_ids,
        "preserved": [
            {"kind": "record", "path": str(output_dir / "record.json")},
            {"kind": "comment", "path": comment_path},
        ],
        "next_operations": [{"operation": "post", "when": when, "effect": "新しい出力先で 1 回だけ実行し直す"}],
        "history": [],
    }


def _post_comment(record: Any, comment: str) -> str:
    payload = json.dumps({"body": comment}, ensure_ascii=False)
    raw = _run_gh(
        [
            "api",
            "--hostname",
            "github.com",
            "--method",
            "POST",
            f"repos/{record.issue.repository}/issues/{record.issue.number}/comments",
            "--input",
            "-",
        ],
        input_text=payload,
    )
    try:
        value: object = json.loads(raw)
    except json.JSONDecodeError:
        raise Failure("投稿の応答を JSON として読めませんでした") from None
    if not isinstance(value, dict):
        raise Failure("投稿の応答がオブジェクトではありません")
    url = cast(dict[str, object], value).get("html_url")
    if not isinstance(url, str):
        raise Failure("投稿の応答に html_url がありません")
    return url


def _load_request(path: Path) -> PostRequest:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError, UnicodeError:
        raise _RequestFailure(None, "request を読みませんでした") from None
    try:
        value: object = json.loads(text)
    except json.JSONDecodeError:
        raise _RequestFailure(None, "request を JSON として読めませんでした") from None
    outcome: str | None = None
    if isinstance(value, dict):
        raw_outcome = cast(dict[str, object], value).get("outcome")
        if isinstance(raw_outcome, str) and raw_outcome in ("pr_created", "merged", "stopped"):
            outcome = raw_outcome
    try:
        return PostRequest.model_validate_json(text)
    except ValidationError as error:
        raise _RequestFailure(outcome, f"request が形式に合いません（{_validation_message(error)}）") from None


class _RequestFailure(Failure):
    def __init__(self, outcome: str | None, message: str) -> None:
        self.outcome = outcome
        super().__init__(message)


def _result_payload(
    status: str,
    outcome: str | None,
    url: str | None,
    error: str | None,
    output_dir: Path,
    *,
    record_saved: bool,
    comment_saved: bool,
    stage: str | None,
    rejection: dict[str, object] | None,
) -> dict[str, object]:
    return {
        "status": status,
        "outcome": outcome,
        "url": url,
        "error": error,
        "stage": stage,
        "rejection": rejection,
        "paths": {
            "record": str(output_dir / "record.json") if record_saved else None,
            "comment": str(output_dir / "comment.md") if comment_saved else None,
            "result": str(output_dir / "result.json"),
        },
    }


def _finish(
    output_dir: Path,
    status: str,
    outcome: str | None,
    url: str | None,
    error: str | None,
    *,
    record_saved: bool,
    comment_saved: bool,
    stage: str | None = None,
    rejection: dict[str, object] | None = None,
) -> int:
    payload = _result_payload(
        status,
        outcome,
        url,
        error,
        output_dir,
        record_saved=record_saved,
        comment_saved=comment_saved,
        stage=stage,
        rejection=rejection,
    )
    try:
        _write_new(output_dir / "result.json", json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    except (OSError, UnicodeError) as exc:
        detail = exc.strerror if isinstance(exc, OSError) and exc.strerror else type(exc).__name__
        sys.stderr.write(f"run_record: 結果を保存できませんでした（{detail}）\n")
        return 2
    _print_json(payload)
    return 0 if status in ("posted", "already_posted") else 1


def _run_inspect(args: argparse.Namespace) -> int:
    try:
        registry = load_registry()
    except WorkspaceError as error:
        sys.stderr.write(f"run_record: projects.toml を読めませんでした（{error}）\n")
        return 2
    entry = registry.find_repo(args.repo)
    if entry is None:
        sys.stderr.write(f"run_record: {args.repo} は projects.toml に登録されていません\n")
        return 2
    binding = Binding(repository=entry.repo, number=args.issue)
    state = Path(args.state)
    try:
        _create_binding(state, binding)
    except FileExistsError:
        sys.stderr.write(f"run_record: {state} は既に使われています\n")
        return 2
    except OSError as error:
        sys.stderr.write(f"run_record: state を作成できませんでした（{error.strerror or type(error).__name__}）\n")
        return 2
    try:
        issue = _fetch_issue(entry.repo, args.issue)
    except Failure as error:
        _print_json(
            {
                "ok": False,
                "repository": entry.repo,
                "number": args.issue,
                "warning": str(error),
            }
        )
        return 0
    _print_json(
        {
            "ok": True,
            "repository": entry.repo,
            "number": args.issue,
            "url": issue["html_url"],
            "metadata": _metadata_view(issue),
            "size": _size_view(issue, entry.repo),
        }
    )
    return 0


def _run_post(args: argparse.Namespace) -> int:
    try:
        output_dir = Path(args.output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        sys.stderr.write(f"run_record: {args.output_dir} は既に存在します\n")
        return 2
    except OSError as error:
        sys.stderr.write(f"run_record: 出力先を作成できませんでした（{error.strerror or type(error).__name__}）\n")
        return 2
    outcome: str | None = None
    record_saved = False
    comment_saved = False
    stage = "request"
    rejection: dict[str, object] | None = None
    try:
        request = _load_request(Path(args.request))
        outcome = request.outcome
        stage = "binding"
        binding = _read_binding(Path(request.target))
        if binding.repository.casefold() != request.repository.casefold() or binding.number != request.number:
            raise Failure("inspect の state と request のリポジトリか Issue 番号が一致しません")
        stage = "budget"
        summary = _show_budget(Path(request.ledger))
        tiers = _size_tiers(request.repository)
        actual_size = _size_for(tiers, summary.active_seconds / 60)
        stage = "compose"
        try:
            record = _build_record(request, summary, actual_size)
        except _StopStageFailure as error:
            rejection = _stop_stage_rejection(error, Path(args.request).resolve())
            raise
        try:
            comment = fmt.compose_comment(_human_text(record), record)
        except (ValueError, UnicodeError) as error:
            raise Failure(f"コメントを組み立てられませんでした（{error}）") from None
        _write_new(output_dir / "record.json", record.model_dump_json(indent=2) + "\n")
        record_saved = True
        _write_new(output_dir / "comment.md", comment)
        comment_saved = True
        stage = "lookup"
        _fetch_issue(request.repository, request.number)
        existing, existing_url = _find_existing(record)
        if existing:
            return _finish(
                output_dir,
                "already_posted",
                outcome,
                existing_url,
                None,
                record_saved=record_saved,
                comment_saved=comment_saved,
            )
        stage = "scan"
        try:
            _scan_comment(comment)
        except _ScanFailure as error:
            rejection = _scan_rejection(error, request, output_dir)
            raise
        stage = "post"
        url = _post_comment(record, comment)
        return _finish(
            output_dir,
            "posted",
            outcome,
            url,
            None,
            record_saved=record_saved,
            comment_saved=comment_saved,
        )
    except _RequestFailure as error:
        outcome = error.outcome if outcome is None else outcome
        message = str(error)
    except Failure as error:
        message = str(error)
    except OSError as error:
        message = f"ファイルを読み書きできませんでした（{error.strerror or type(error).__name__}）"
    except Exception as error:  # noqa: BLE001 - the result file must record an unexpected stop without a traceback
        message = f"実行記録を作れませんでした（{type(error).__name__}）"
    return _finish(
        output_dir,
        "failed",
        outcome,
        None,
        message,
        record_saved=record_saved,
        comment_saved=comment_saved,
        stage=stage,
        rejection=rejection,
    )


class _LoopChainFailure(Failure):
    def __init__(self, check: str, location: Path | str, message: str) -> None:
        super().__init__(message)
        self.check = check
        self.location = str(location)


def _read_loop_json[Model: _LoopInput](path: Path, model: type[Model]) -> Model:
    try:
        return model.model_validate_json(path.read_bytes())
    except ValidationError:
        raise _LoopChainFailure("loop_json", path, f"{path} の JSON の形式が正しくありません") from None


def _load_loop_chain(path: Path) -> list[_LoopChainEntry]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    if not text:
        return []
    if not text.endswith("\n"):
        raise _LoopChainFailure("loop_chain", path, f"{path} の末尾の記録が完結していません")
    records: list[_LoopChainEntry] = []
    seen: set[str] = set()
    for number, line in enumerate(text.removesuffix("\n").split("\n"), 1):
        try:
            record = _LoopChainEntry.model_validate_json(line)
        except ValidationError:
            raise _LoopChainFailure(
                "loop_chain", f"{path}:{number}", f"{path}:{number} の記録の形式が正しくありません"
            ) from None
        if record.run_id in seen:
            raise _LoopChainFailure("loop_chain", f"{path}:{number}", f"{path}:{number} の run ID は重複しています")
        seen.add(record.run_id)
        records.append(record)
    return records


def _cycle_count(run_dir: Path) -> int:
    # loop.py の load_cycles と同じく、cycle-1.json から連番で存在する記録だけを数える。
    # cycle-<n>.finalize.json などの結果ファイルはサイクルではない。
    number = 0
    while (run_dir / f"cycle-{number + 1}.json").is_file():
        number += 1
    return number


def _base_merge_reviewed(run_dir: Path, run: _LoopRun) -> bool | None:
    if run.base_merge is None:
        return None
    try:
        cycle = _read_loop_json(run_dir / "cycle-1.json", _LoopCycle)
    except FileNotFoundError:
        return False
    if cycle.run_id is not None and cycle.run_id != run.run_id:
        raise _LoopChainFailure(
            "run_id", run_dir / "cycle-1.json", "cycle-1.json と run.json の run ID が一致しません"
        )
    return (
        cycle.state in ("planning", "ended")
        and cycle.planning is not None
        and cycle.review is not None
        and any(reviewer.verdict == "accepted" for reviewer in cycle.review.reviewers)
    )


def _loop_budget(ledger: Path, now: datetime) -> tuple[list[Any], _LoopBudget]:
    entries = issue_budget.load(ledger)
    summary = issue_budget.summarize(entries, now, issue_budget.current_boot_id())
    return entries, _LoopBudget.model_validate(summary, from_attributes=True)


def _one_line(text: str | None) -> str | None:
    return re.sub(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]", " ", text) if text is not None else None


def _chain_launch(launch: _LoopLaunch, *, cycles_consumed: int | None, location: Path | str) -> _LoopChainLaunch:
    investigations: list[_LoopChainInvestigation] = []
    for raw in launch.investigations:
        try:
            item = _LoopInvestigationInput.model_validate(raw)
        except ValidationError:
            raise _LoopChainFailure("loop_json", location, "launch の調査の記録の形式が正しくありません") from None
        investigations.append(
            _LoopChainInvestigation(
                name=f"{item.kind}-{item.n}",
                role=item.role,
                state=item.state,
                head=item.head,
                recommendation=item.result.recommendation if item.result is not None else None,
                verdict=item.verdict.decision if item.verdict is not None else None,
            )
        )
    pushes: list[str] = []
    for raw in launch.structural_pushes:
        sha = raw.get("sha")
        if not isinstance(sha, str):
            raise _LoopChainFailure("loop_json", location, "launch の構造修正の push の SHA がありません")
        pushes.append(sha)
    return _LoopChainLaunch(
        id=launch.id,
        previous_run_id=launch.previous_run_id,
        valid_reviews=launch.valid_reviews,
        required_streak=launch.required_streak,
        cycles_consumed=cycles_consumed,
        investigations=investigations,
        structural_pushes=pushes,
    )


def _cycle_limit_output(run: _LoopRun | None, records: list[_LoopChainEntry]) -> dict[str, object] | None:
    """記録・出力する cycle_limit のただ 1 つの組み立て。

    今の run があればその run.json の保存した値、無ければ連鎖の末尾の記録の値を、全項目（last_decision を含む）
    そのまま写す。保存の無い旧 run・旧記録は null（推し量らない）。
    """
    limit = run.cycle_limit if run is not None else (records[-1].cycle_limit if records else None)
    return limit.model_dump(mode="json") if limit is not None else None


def _loop_entry(args: argparse.Namespace, status: _LoopStatus, run: _LoopRun, run_dir: Path) -> _LoopChainEntry:
    if run.pending_cycle_end is not None:
        raise _LoopChainFailure(
            "pending_cycle_end",
            run_dir,
            "ループの run の保存が途中で止まっています。loop.py cycle-end --run <run_dir> で完了してください",
        )
    state = status.state
    result = status.result
    if state != run.state:
        raise _LoopChainFailure(
            "state", args.status_file, "status と run.json の state が一致しません。status を取り直してください"
        )
    if state == "ended" and result is not None:
        cycles = result.cycles
    elif state == "abandoned" and result is None:
        cycles = _cycle_count(run_dir)
    else:
        raise _LoopChainFailure("result", args.status_file, "status の state と result が一致しません")

    counted_failure = result is None or result.outcome == "stopped"
    signature: str | None = args.signature
    if signature is None and counted_failure:
        raise _LoopChainFailure("signature", "--signature", "失敗した run の記録には --signature が必要です")
    if signature is not None and re.fullmatch(r"(?!-)[^:\s]+:[^:\s]+:[^:\s]+", signature) is None:
        raise _LoopChainFailure(
            "signature", "--signature", "--signature は改行を含めず <分類>:<対象>:<要点> の形で指定してください"
        )

    recover_output = None
    if args.recover_output is not None:
        recover_path = Path(args.recover_output)
        recover_output = _read_loop_json(recover_path, _RecoverOutput)
        original_result = status.original_result if status.original_result is not None else result
        if (recover_output.run_id, recover_output.state, recover_output.result) != (
            status.run_id,
            state,
            original_result,
        ):
            raise _LoopChainFailure(
                "recover_output", recover_path, "recover の出力の run ID・state・元の result が status と一致しません"
            )

    chain_launch = (
        _chain_launch(status.launch, cycles_consumed=status.launch.cycles_consumed, location=args.status_file)
        if status.launch is not None
        else None
    )
    max_cycles = run.cycle_limit.effective if run.cycle_limit is not None else run.options.max_cycles
    # 記録する run の保存した値を、出力と同じ組み立てで写す（連鎖にはまだこの run の記録が無い）
    cycle_limit = _cycle_limit_output(run, [])
    return _LoopChainEntry(
        run_id=run.run_id,
        run_dir=str(run_dir),
        state=state,
        result=result,
        cycles=cycles,
        max_cycles=max_cycles,
        base_merge=run.base_merge,
        base_merge_reviewed=_base_merge_reviewed(run_dir, run),
        signature=signature,
        applied_means=_one_line(args.applied_means),
        planned_next_means=_one_line(args.next_means),
        counted_failure=counted_failure,
        at=datetime.now(timezone.utc),
        recover_output=recover_output,
        launch=chain_launch,
        cycle_limit=_LoopCycleLimit.model_validate(cycle_limit) if cycle_limit is not None else None,
    )


def _check_launch_link(
    records: list[_LoopChainEntry],
    launch: _LoopChainLaunch | _LoopLaunch | None,
    cycles_used: int | None,
    location: str,
) -> None:
    if launch is None:
        return
    linked = [entry.launch for entry in records if entry.launch is not None]
    if not linked:
        return
    if launch.id != linked[0].id or launch.previous_run_id != records[-1].run_id:
        raise _LoopChainFailure(
            "launch_mismatch",
            location,
            "作り直した run の起動が連鎖の引き継ぎと一致しません（起動の ID か直前の run が違います）",
        )
    if cycles_used is None or not all(entry.launch is not None for entry in records):
        return
    if isinstance(launch, _LoopLaunch):
        current_cycles = cycles_used - sum(entry.cycles for entry in records)
        consumed = launch.cycles_carried + current_cycles
    else:
        consumed = launch.cycles_consumed
    if consumed != cycles_used:
        raise _LoopChainFailure(
            "launch_mismatch",
            location,
            "作り直した run の起動の消費サイクル数が連鎖の合計と一致しません",
        )


def _append_loop_entry(
    chain: Path, ledger: Path, record: _LoopChainEntry
) -> tuple[list[_LoopChainEntry], _LoopBudget]:
    # 最初の記録でも、存在しない連鎖ファイルを作らずに重複確認から追記まで直列化する。
    directory = os.open(chain.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        records = _load_loop_chain(chain)
        if any(entry.run_id == record.run_id for entry in records):
            raise _LoopChainFailure("loop_chain", chain, "同じ run ID がすでに連鎖に記録されています")
        _check_launch_link(records, record.launch, None, str(chain))
        entries, summary = _loop_budget(ledger, record.at)
        if record.counted_failure:
            assert record.signature is not None
            # ledger の追記後に中断した場合も、同じ run の失敗を重ねて数えない。
            if any(entry.event == "failure" and entry.phase == record.run_dir for entry in entries):
                raise _LoopChainFailure(
                    "failure_already_recorded",
                    ledger,
                    "この run の失敗がすでに ledger にあります。連鎖との食い違いを確認してください",
                )
            mark_args = [
                "mark",
                "--ledger",
                str(ledger),
                "--event",
                "failure",
                "--failure-class",
                "reliability",
                "--signature",
                record.signature,
                "--phase",
                record.run_dir,
            ]
            if issue_budget.main(mark_args) != 0:
                raise _LoopChainFailure(
                    "ledger", ledger, "ledger に失敗を追記できなかったため、連鎖は更新していません"
                )
            _, summary = _loop_budget(ledger, datetime.now(timezone.utc))
        if not chain.exists():
            _write_new(chain, "")
        with chain.open("a", encoding="utf-8") as stream:
            stream.write(record.model_dump_json() + "\n")
        records.append(record)
        return records, summary
    finally:
        os.close(directory)


def _loop_operation(operation: str, when: str, effect: str) -> dict[str, str]:
    return {"operation": operation, "when": when, "effect": effect}


def _loop_reject(message: str, *, rejection: dict[str, object] | None = None) -> int:
    _print_json({"status": "rejected", "error": message, "rejection": rejection})
    return 2


def _loop_preserved(args: argparse.Namespace) -> list[dict[str, str]]:
    return [
        {"kind": kind, "path": str(path)}
        for kind, path in (
            ("loop_chain", args.chain),
            ("ledger", args.ledger),
            ("loop_status", getattr(args, "status_file", None)),
        )
        if path is not None and Path(path).is_file()
    ]


def _reject_loop_chain(args: argparse.Namespace, run_dir: Path | None, error: _LoopChainFailure) -> int:
    message = str(error)
    if error.check == "failure_already_recorded":
        next_operation = _loop_operation(
            "loop-chain-status", "同じ run の失敗がすでに ledger にある", "連鎖を読み取り、ledger の記録と照合する"
        )
    elif error.check == "launch_mismatch":
        last_run_dir = "<連鎖の最後の run_dir>"
        try:
            prior = _load_loop_chain(Path(args.chain))
            if prior:
                last_run_dir = prior[-1].run_dir
        except OSError, UnicodeError, _LoopChainFailure:
            pass
        if args.command == "loop-chain-status":
            next_operation = _loop_operation(
                "loop.py finish --abort ・ start --launch-from",
                "作り直した run の起動が連鎖の引き継ぎと一致しない",
                f"新しい run を finish --abort で閉じ、連鎖の最後の run の run_dir（{last_run_dir}）を "
                "--launch-from に渡して start し直す",
            )
        else:
            next_operation = _loop_operation(
                "loop-chain",
                "作り直した run の起動が連鎖の引き継ぎと一致しない",
                "--launch-from で始め直した run か確かめる。違えば連鎖を書き換えずに止まる",
            )
    elif error.check == "pending_cycle_end":
        run_arg = shlex.quote(str(run_dir)) if run_dir is not None else "<run_dir>"
        next_operation = _loop_operation(
            f"loop.py cycle-end --run {run_arg}",
            "ループの run の保存が途中で止まっている",
            "未完了の cycle-end の保存を完了する",
        )
    else:
        next_operation = _loop_operation(
            args.command, "入力や記録の問題を直した", "同じ操作を実行し直す。追記は既存の記録を確認してから行う"
        )
    return _loop_reject(
        message,
        rejection={
            "scope": "operation",
            "target": {"kind": "loop_run", "path": str(run_dir)}
            if run_dir is not None
            else {"kind": "loop_chain", "path": str(args.chain)},
            "errors": [{"check": error.check, "location": error.location, "message": message}],
            "preserved": _loop_preserved(args),
            "next_operations": [next_operation],
            "history": [],
        },
    )


def _unfinished_loop(args: argparse.Namespace, run_dir: Path, status: _LoopStatus) -> int:
    run_arg = shlex.quote(str(run_dir))
    message = "ループの run の終了とロックの解放を確認できません"
    return _loop_reject(
        message,
        rejection={
            "scope": "operation",
            "target": {"kind": "loop_run", "path": str(run_dir), "id": status.run_id},
            "errors": [{"check": "terminal_run", "location": str(run_dir), "message": message}],
            "preserved": _loop_preserved(args),
            "next_operations": [
                _loop_operation(f"loop.py finish --run {run_arg}", "run を通常の手順で終了できる", "run を終了する"),
                _loop_operation(
                    f"loop.py recover --run {run_arg} --operator-confirmed-stopped ...",
                    "残るプロセスの停止を事実で確認した",
                    "記録した資源を回収し、ロックを解放する",
                ),
            ],
            "history": [],
        },
    )


def _loop_decision(
    args: argparse.Namespace, status: _LoopStatus, records: list[_LoopChainEntry], summary: _LoopBudget
) -> dict[str, object]:
    current = records[-1]
    cycles_used = sum(entry.cycles for entry in records)
    budget = summary.minutes()
    blockers: list[str] = []
    errors: list[dict[str, str]] = []
    next_operations: list[dict[str, str]] = []

    def block(check: str, location: str, message: str) -> None:
        blockers.append(check)
        errors.append({"check": check, "location": location, "message": message})

    if current.result is not None and current.result.merged:
        block("merged", "result.merged", "PR はマージ済みです")
        next_operations.append(_loop_operation("マージ後の処理", "マージ済み", "作り直さずマージ後の手順に進む"))
    if cycles_used >= current.max_cycles or (current.result is not None and current.result.ended_by == "cycle_limit"):
        block("cycle_limit", str(args.chain), "ループのサイクルの上限に達しました")
    if budget["remaining_minutes"] < args.min_remaining_minutes:
        block("budget", str(args.ledger), "残り時間が次のサイクルに必要な時間を下回っています")
    if status.lock_owner is not None:
        block("lock_held", "lock_owner", "別の run が PR のロックを持っています")
        pr_arg = shlex.quote(status.pr.url) if status.pr is not None else "<PR>"
        next_operations.append(
            _loop_operation(f"loop.py status {pr_arg}", "別の run がロックを保持している", "ロックの持ち主を確認する")
        )

    same_failure = None
    if current.signature is not None:
        matching = [entry for entry in records if entry.signature == current.signature]
        count = sum(entry.counted_failure for entry in matching)
        same_failure = {
            "signature": current.signature,
            "count": count,
            "retry_limit": summary.retry_limit,
            "mechanical_retry_exhausted": count > summary.retry_limit,
            "history": [
                {
                    "run_id": entry.run_id,
                    "applied_means": entry.applied_means,
                    "result": entry.result.model_dump(mode="json") if entry.result is not None else None,
                }
                for entry in matching
            ],
        }

    return {
        "status": "ok",
        "restart": not blockers,
        "blockers": blockers,
        "cycles_used": cycles_used,
        "max_cycles": current.max_cycles,
        "cycle_limit": _cycle_limit_output(None, records),
        "same_failure": same_failure,
        "carry_base_merge": (
            current.base_merge.commit
            if current.base_merge is not None and current.base_merge_reviewed is False
            else None
        ),
        "budget": budget,
        "runs": [{"run_id": entry.run_id, "run_dir": entry.run_dir} for entry in records],
        "launch": current.launch.model_dump(mode="json") if current.launch is not None else None,
        "rejection": (
            {
                "scope": "recovery_required",
                "target": {"kind": "loop_run", "path": current.run_dir, "id": current.run_id},
                "errors": errors,
                "preserved": [{"kind": "loop_chain", "path": str(args.chain)}],
                "next_operations": next_operations,
                "history": [
                    {
                        "run_id": entry.run_id,
                        "signature": entry.signature,
                        "means": entry.applied_means,
                        "result": entry.result.model_dump(mode="json") if entry.result is not None else None,
                        "at": entry.at.isoformat(),
                    }
                    for entry in records
                ],
            }
            if blockers
            else None
        ),
    }


def _run_loop_chain(args: argparse.Namespace) -> int:
    chain = Path(args.chain)
    ledger = Path(args.ledger)
    run_dir: Path | None = args.current_run if args.command == "loop-chain-status" else args.run_dir
    location = chain
    try:
        if args.command == "loop-chain-status":
            records = _load_loop_chain(chain)
            location = ledger
            _, summary = _loop_budget(ledger, datetime.now(timezone.utc))
            location = run_dir or chain
            current_cycles = _cycle_count(run_dir) if run_dir is not None else 0
            chain_cycles = sum(entry.cycles for entry in records)
            current_launch: _LoopChainLaunch | None = None
            current_run: _LoopRun | None = None
            if run_dir is not None:
                current_run = _read_loop_json(run_dir / "run.json", _LoopRun)
                _check_launch_link(records, current_run.launch, chain_cycles + current_cycles, str(run_dir))
                if current_run.launch is not None:
                    current_launch = _chain_launch(
                        current_run.launch,
                        cycles_consumed=current_run.launch.cycles_carried + current_cycles,
                        location=run_dir / "run.json",
                    )
            launch = current_launch if current_launch is not None else (records[-1].launch if records else None)
            if current_run is not None:
                max_cycles = (
                    current_run.cycle_limit.effective
                    if current_run.cycle_limit is not None
                    else current_run.options.max_cycles
                )
            else:
                max_cycles = records[-1].max_cycles if records else None
            payload: dict[str, object] = {
                "status": "ok",
                "cycles_used": chain_cycles + current_cycles,
                "max_cycles": max_cycles,
                "budget": summary.minutes(),
                "launch": launch.model_dump(mode="json") if launch is not None else None,
                # --current-run の有無にかかわらず、同じ組み立てで保存した cycle_limit を返す
                "cycle_limit": _cycle_limit_output(current_run, records),
            }
            if current_run is not None and current_run.pending_cycle_end is not None:
                payload["pending_cycle_end"] = {"cycle": current_run.pending_cycle_end.get("cycle")}
            _print_json(payload)
            return 0

        if not math.isfinite(args.min_remaining_minutes) or args.min_remaining_minutes < 0:
            raise _LoopChainFailure(
                "min_remaining_minutes",
                "--min-remaining-minutes",
                "--min-remaining-minutes は 0 以上の有限の分数を指定してください",
            )
        assert run_dir is not None
        location = run_dir
        run_dir = run_dir.resolve()
        status_path = Path(args.status_file)
        status = _read_loop_json(status_path, _LoopStatus)
        run = _read_loop_json(run_dir / "run.json", _LoopRun)
        if status.run_id != run.run_id:
            raise _LoopChainFailure("run_id", status_path, "status と run.json の run ID が一致しません")
        if status.owns_lock or status.lock_owner == run.run_id or status.state not in ("ended", "abandoned"):
            return _unfinished_loop(args, run_dir, status)
        record = _loop_entry(args, status, run, run_dir)
        location = chain
        records, summary = _append_loop_entry(chain, ledger, record)
        _print_json(_loop_decision(args, status, records, summary))
    except _LoopChainFailure as error:
        return _reject_loop_chain(args, run_dir, error)
    except issue_budget.LedgerError as error:
        return _reject_loop_chain(
            args, run_dir, _LoopChainFailure("ledger", ledger, f"ledger の形式が正しくありません（{error}）")
        )
    except (OSError, UnicodeError, ValidationError) as error:
        error_location = error.filename if isinstance(error, OSError) and error.filename is not None else location
        return _reject_loop_chain(
            args,
            run_dir,
            _LoopChainFailure(
                "loop_chain_io",
                error_location,
                f"連鎖の入力を読み取るか、記録を保存できませんでした（{type(error).__name__}）",
            ),
        )
    return 0


class _TargetRejected(Failure):
    def __init__(self, check: str, location: str | Path, message: str) -> None:
        self.check = check
        self.location = str(location)
        super().__init__(message)


@dataclass(frozen=True)
class _PrTarget:
    kind: Literal["same_repository", "upstream"]
    repository: str
    head_repository: str
    head_owner: str
    # pr-check は作業 branch を受け取らない。pr-create でだけ head_ref を確定する。
    head_ref: str = ""

    @classmethod
    def from_repositories(cls, repo: str, head_repo: str) -> Self:
        kind = "same_repository" if repo.casefold() == head_repo.casefold() else "upstream"
        return cls(kind, repo, head_repo, head_repo.split("/", 1)[0])

    def with_head(self, branch: str) -> _PrTarget:
        return replace(self, head_ref=f"{self.head_owner}:{branch}" if self.kind == "upstream" else branch)


def _judge_pr_target(repo: str, head_repo: str, base: str, base_info: Path | None) -> _PrTarget:
    try:
        registry = _publish_registry()
    except WorkspaceError, OSError:
        raise _TargetRejected("registry", "projects.toml", "投稿先の一覧を読み取れないか、形式が不正です") from None
    entry = registry.find_repo(head_repo)
    if entry is None:
        raise _TargetRejected("head_not_registered", "--head-repo", "head リポジトリが登録されていません")

    info_remote: str | None = None
    info_repository: str | None = None
    if base_info is not None:
        try:
            info = base_info_module.load_base_info(base_info)
        except base_info_module.Rejected, ValueError:
            raise _TargetRejected("base_info", base_info, "base の情報を読み取れないか、形式が不正です") from None
        if info.branch != base:
            raise _TargetRejected("base_mismatch", base_info, "--base と base の記録の branch が一致しません")
        info_remote = info.remote
        info_repository = info.repository

    target = _PrTarget.from_repositories(repo, head_repo)
    if target.kind == "same_repository":
        if info_remote == "upstream":
            raise _TargetRejected(
                "base_mismatch", "--repo", "上流の base を指定した run は上流に PR を作成してください"
            )
        return target

    if info_remote != "upstream":
        raise _TargetRejected(
            "upstream_base_required", "--base-info", "上流への PR には上流を示す base の記録が必要です"
        )
    if entry.upstream is None:
        raise _TargetRejected("upstream_not_declared", registry.source, "head リポジトリに上流の宣言がありません")
    if (
        info_repository is None
        or entry.upstream.casefold() != repo.casefold()
        or info_repository.casefold() != repo.casefold()
    ):
        raise _TargetRejected("upstream_mismatch", "--repo", "上流の宣言・base の記録・指定した投稿先が一致しません")
    return target


def _check_push_destination(checkout: Path, target: _PrTarget) -> None:
    error = _TargetRejected(
        "push_destination", checkout, "origin の push 先がすべて head リポジトリを指す必要があります"
    )
    try:
        result = subprocess.run(
            ["git", "-C", str(checkout), "remote", "get-url", "--push", "--all", "origin"],
            capture_output=True,
            check=True,
            timeout=60,
        )
        urls = result.stdout.decode("utf-8").removesuffix("\n").split("\n")
    except OSError, subprocess.SubprocessError, ValueError:
        raise error from None
    for url in urls:
        repository = repo_from_url(url)
        if repository is None or repository.casefold() != target.head_repository.casefold():
            raise error


class _PrTargetRequest(_Strict):
    repo: str = Field(pattern=rf"^{REPO_PATTERN}$")
    head_repo: str | None = Field(pattern=rf"^{REPO_PATTERN}$")
    base: str = Field(min_length=1)
    base_info: Path | None


class _PrCheckRequest(_PrTargetRequest):
    checkout: Path


def _argument_errors(error: ValidationError, message: str) -> list[dict[str, str]]:
    return [
        {"check": "arguments", "location": f"--{str(detail['loc'][0]).replace('_', '-')}", "message": message}
        for detail in error.errors(include_url=False, include_context=False, include_input=False)
    ]


def _run_pr_check(args: argparse.Namespace) -> int:
    try:
        request = _PrCheckRequest.model_validate(vars(args), extra="ignore")
        target = _judge_pr_target(request.repo, request.head_repo or request.repo, request.base, request.base_info)
        push_checked = target.kind == "upstream"
        if push_checked:
            _check_push_destination(request.checkout, target)
    except (ValidationError, _TargetRejected) as error:
        message = str(error) if isinstance(error, _TargetRejected) else "PR の投稿先の確認に必要な引数が不正です"
        errors = (
            [{"check": error.check, "location": error.location, "message": message}]
            if isinstance(error, _TargetRejected)
            else _argument_errors(error, message)
        )
        return _loop_reject(
            message,
            rejection={
                "scope": "operation",
                "target": {"kind": "pr_check", "repository": args.repo},
                "errors": errors,
                "preserved": [],
                "next_operations": [_loop_operation("pr-check", "拒否の原因を直した", "投稿先を確認し直す")],
                "history": [],
            },
        )
    _print_json(
        {
            "status": "allowed",
            "kind": target.kind,
            "repository": target.repository,
            "head_repository": target.head_repository,
            "head_owner": target.head_owner,
            "push_checked": push_checked,
        }
    )
    return 0


class _PrRequest(_PrTargetRequest):
    head: str = Field(min_length=1)
    head_sha: str = Field(pattern=GITHUB_SHA_PATTERN)
    title: str = Field(min_length=1)
    body_file: Path
    output: Path
    previous: Path | None
    reread_interval: float = Field(ge=0, allow_inf_nan=False)


class _PrPrevious(BaseModel):
    # Both the checkpoint and the final result contain these fields.
    model_config = ConfigDict(extra="ignore", strict=True)
    create_attempted: bool
    seen_before: list[PositiveInt]


class _PrAuthor(BaseModel):
    model_config = ConfigDict(strict=True)

    login: str


class _ListedPr(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    number: int = Field(gt=0)
    url: str
    state: Literal["OPEN", "CLOSED", "MERGED"]
    base: str = Field(alias="baseRefName")
    head: str = Field(alias="headRefName")
    head_sha: str = Field(alias="headRefOid")
    head_repository: dict[str, object] | None = Field(alias="headRepository", exclude=True)
    head_owner: dict[str, object] | None = Field(alias="headRepositoryOwner", exclude=True)
    cross_repository: bool = Field(alias="isCrossRepository", exclude=True)
    author: _PrAuthor | None = None

    @field_serializer("author")
    def _author_login(self, author: _PrAuthor | None) -> str | None:
        return author.login if author is not None else None


_PR_LIST = TypeAdapter(list[_ListedPr])
_PR_FIELDS = (
    "number,url,state,baseRefName,headRefName,headRefOid,headRepository,headRepositoryOwner,isCrossRepository,author"
)
_PrStatus = Literal["created", "already_exists", "mismatch", "outcome_unknown", "failed"]


def _list_prs(request: _PrRequest, target: _PrTarget) -> list[_ListedPr]:
    raw = _run_gh(
        [
            "pr",
            "list",
            "--repo",
            f"github.com/{target.repository}",
            "--head",
            request.head,
            "--state",
            "all",
            "--json",
            _PR_FIELDS,
        ]
    )
    try:
        listed = _PR_LIST.validate_json(raw)
    except ValidationError:
        raise Failure("PR 一覧の応答の形式が正しくありません") from None

    owner, name = target.head_repository.casefold().split("/")
    cross_repository = target.kind == "upstream"
    matches: list[_ListedPr] = []
    for pr in listed:
        if (
            pr.cross_repository != cross_repository
            or pr.head != request.head
            or pr.head_owner is None
            or pr.head_repository is None
        ):
            continue
        observed_owner = pr.head_owner.get("login")
        observed_name = pr.head_repository.get("name")
        if not isinstance(observed_owner, str) or not isinstance(observed_name, str):
            raise Failure("同じ branch の PR の head リポジトリを確認できません")
        if observed_owner.casefold() != owner or observed_name.casefold() != name:
            continue
        url = PULL_URL.fullmatch(pr.url)
        if (
            url is None
            or url["repository"].casefold() != target.repository.casefold()
            or int(url["number"]) != pr.number
        ):
            raise Failure("PR 一覧の URL と対象リポジトリまたは PR 番号が一致しません")
        matches.append(pr)
    return matches


@dataclass(frozen=True)
class _PrObservation:
    pr: _ListedPr
    differences: tuple[str, ...]


def _compare_prs(request: _PrRequest, candidates: Sequence[_ListedPr]) -> _PrObservation | None:
    first: _PrObservation | None = None
    for pr in candidates:
        differences = tuple(
            field
            for field, expected, observed in (
                ("state", "OPEN", pr.state),
                ("base", request.base, pr.base),
                ("head_sha", request.head_sha.lower(), pr.head_sha.lower()),
            )
            if expected != observed
        )
        observation = _PrObservation(pr, differences)
        if differences:
            return observation
        if first is None:
            first = observation
    if first is not None and len(candidates) > 1:
        return _PrObservation(first.pr, ("unique_pr",))
    return first


def _reconcile_pr_attempt(
    request: _PrRequest, target: _PrTarget, seen_before: set[int], *, initial: list[_ListedPr] | None = None
) -> tuple[_PrObservation | None, str | None]:
    # A resumed call also checks open PRs that were visible before the attempt.
    resumed = initial is not None
    delayed: _PrObservation | None = None
    read_error: str | None = None
    for read in range(3):
        if read:
            time.sleep(request.reread_interval)
        try:
            listed = initial if read == 0 and initial is not None else _list_prs(request, target)
        except Failure as error:
            read_error = str(error)
            continue
        read_error = None
        candidates = [pr for pr in listed if pr.number not in seen_before or (resumed and pr.state == "OPEN")]
        observed = _compare_prs(request, candidates)
        if observed is None:
            continue
        if len(candidates) == 1 and observed.differences == ("head_sha",) and observed.pr.number not in seen_before:
            delayed = observed
            continue
        return observed, None
    return delayed, read_error


def _pr_result(
    request: _PrRequest,
    status: _PrStatus,
    seen_before: set[int],
    *,
    create_attempted: bool,
    observed: _PrObservation | None = None,
    recovered: bool = False,
    read_error: str | None = None,
    create_error: str | None = None,
) -> dict[str, object]:
    pr = observed.pr.model_dump(mode="json") if observed is not None else None
    rejection = None
    if status == "mismatch" and observed is not None and pr is not None:
        rejection = {
            "scope": "recovery_required",
            "target": {"kind": "pr", **pr},
            "errors": [
                {
                    "check": field,
                    "location": f"pr.{field}" if field != "unique_pr" else "PR 一覧",
                    "message": (
                        "照合の対象となる PR が複数あります"
                        if field == "unique_pr"
                        else f"PR の {field} が一致しません"
                    ),
                }
                for field in observed.differences
            ],
            "next_operations": [
                _loop_operation("gh pr view", "反映の遅れなどを再照合できる", "PR を書き換えずに状態を読み直す"),
                _loop_operation(
                    "停止の報告", "不一致が残る", "PR を書き換えずに URL・観測した値・作者を報告して止まる"
                ),
            ],
        }
    elif status in ("failed", "outcome_unknown"):
        unknown = status == "outcome_unknown"
        errors = [
            {
                "check": "pr_list",
                "location": "gh pr list",
                "message": read_error or "今回の作成に対応する PR を確認できません",
            }
        ]
        if create_error is not None:
            command = (
                "gh api"
                if request.repo.casefold() != (request.head_repo or request.repo).casefold()
                else "gh pr create"
            )
            errors.insert(0, {"check": "pr_create", "location": command, "message": create_error})
        rejection = {
            "scope": "recovery_required" if unknown else "operation",
            "target": {"kind": "pr", "repository": request.repo, "base": request.base, "head": request.head},
            "errors": errors,
            "next_operations": [
                {
                    "operation": f"pr-create --previous {shlex.quote(str(request.output))}"
                    if unknown
                    else "pr-create",
                    "when": "新しい出力先を指定した" if unknown else "読み取りの失敗の原因を直した",
                    "effect": "作成を試みずに照合する" if unknown else "作成前の照合からやり直す",
                }
            ],
        }
    if rejection is not None:
        # _finish_pr saves the result here; if replacement fails, the checkpoint remains at the same path.
        preserved = [{"kind": "pr_create_output", "path": str(request.output)}]
        if request.previous is not None:
            preserved.append({"kind": "pr_create_previous", "path": str(request.previous)})
        rejection.update(preserved=preserved, history=[])
    return {
        "status": status,
        "pr": pr,
        "seen_before": sorted(seen_before),
        "recovered": recovered,
        "create_attempted": create_attempted,
        "rejection": rejection,
    }


def _pr_operation_rejection(
    request: _PrRequest | argparse.Namespace,
    errors: list[dict[str, str]],
    next_operation: dict[str, str],
) -> dict[str, object]:
    return {
        "scope": "operation",
        "target": {"kind": "pr_create", "path": str(request.output)},
        "errors": errors,
        "preserved": [
            {"kind": kind, "path": str(path)}
            for kind, path in (("pr_create_output", request.output), ("pr_create_previous", request.previous))
            if path is not None and os.path.lexists(path)
        ],
        "next_operations": [next_operation],
        "history": [],
    }


def _pr_retry(when: str) -> dict[str, str]:
    return _loop_operation("pr-create", when, "実行し直す。--previous を指定していた場合はその記録を引き継ぐ")


def _reject_pr_create(
    request: _PrRequest,
    check: str,
    location: Path | str,
    message: str,
    *,
    when: str,
) -> int:
    return _loop_reject(
        message,
        rejection=_pr_operation_rejection(
            request, [{"check": check, "location": str(location), "message": message}], _pr_retry(when)
        ),
    )


def _finish_pr(request: _PrRequest, payload: dict[str, object], *, replace_checkpoint: bool = False) -> int:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        if replace_checkpoint:
            # Never truncate the checkpoint: if finalization is interrupted it is still usable with --previous.
            with tempfile.TemporaryDirectory(
                prefix=".pr-create-", dir=request.output.parent, ignore_cleanup_errors=True
            ) as directory:
                final = Path(directory) / "result.json"
                _write_new(final, text)
                os.replace(final, request.output)
        else:
            _write_new(request.output, text)
    except OSError:
        message = "PR の結果を保存できませんでした"
        when = "保存先を直し、新しい --output を指定した"
        if not replace_checkpoint:
            return _reject_pr_create(request, "result_write", request.output, message, when=when)
        # 作成を試みた後なので、作成前の記録を使う照合だけを案内する。
        rejection = _pr_operation_rejection(
            request,
            [{"check": "result_write", "location": str(request.output), "message": message}],
            _loop_operation(
                f"pr-create --previous {shlex.quote(str(request.output))}", when, "作成を試みずに照合する"
            ),
        )
        _print_json({**payload, "status": "outcome_unknown", "pr": None, "recovered": False, "rejection": rejection})
        return 1
    _print_json(payload)
    return 0 if payload["status"] in ("created", "already_exists") else 1


def _pr_output_attempted(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        saved = json.loads(path.read_bytes())
    except OSError, ValueError, RecursionError:
        return False
    return isinstance(saved, dict) and cast(dict[str, object], saved).get("create_attempted") is True


@contextmanager
def _pr_create_command(request: _PrRequest, target: _PrTarget) -> Generator[list[str]]:
    if target.kind == "same_repository":
        yield [
            "pr",
            "create",
            "--repo",
            f"github.com/{target.repository}",
            "--base",
            request.base,
            "--head",
            target.head_ref,
            "--title",
            request.title,
            "--body-file",
            str(request.body_file.absolute()),
        ]
        return
    payload = {
        "title": request.title,
        "body": request.body_file.read_bytes().decode("utf-8"),
        "head": target.head_ref,
        "base": request.base,
    }
    if target.repository.split("/", 1)[0].casefold() == target.head_owner.casefold():
        payload["head_repo"] = target.head_repository
    path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=".pr-create-input-",
            suffix=".json",
            dir=request.output.parent,
            delete=False,
        ) as stream:
            path = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False)
        yield [
            "api",
            "--hostname",
            "github.com",
            "--method",
            "POST",
            f"repos/{target.repository}/pulls",
            "--input",
            str(path),
        ]
    finally:
        if path is not None:
            # 一時ファイルの後片付けに失敗しても、作成後の照合は続ける。
            with suppress(OSError):
                path.unlink()


def _check_pr_head_ref(request: _PrRequest, target: _PrTarget) -> None:
    ref = f"refs/heads/{request.head}"
    endpoint = f"repos/{target.head_repository}/git/ref/heads/{quote(request.head, safe='/')}"
    try:
        value: object = json.loads(_run_gh(["api", "--hostname", "github.com", endpoint]))
    except (Failure, ValueError) as error:
        detail = f"（{error}）" if isinstance(error, Failure) else ""
        raise _TargetRejected("head_ref", endpoint, f"GitHub の head branch を読み取れませんでした{detail}") from None

    payload = cast(dict[str, object], value) if isinstance(value, dict) else {}
    target_object = payload.get("object")
    sha = cast(dict[str, object], target_object).get("sha") if isinstance(target_object, dict) else None
    if payload.get("ref") != ref or not isinstance(sha, str) or re.fullmatch(GITHUB_SHA_PATTERN, sha) is None:
        raise _TargetRejected("head_ref", endpoint, "GitHub の応答から head branch の参照名と SHA を確認できません")
    if sha.lower() != request.head_sha.lower():
        raise _TargetRejected(
            "head_ref", endpoint, f"head branch の SHA が一致しません（期待 {request.head_sha}、観測 {sha}）"
        )


def _attempt_pr_create(request: _PrRequest, target: _PrTarget, seen_before: set[int]) -> str | None:
    try:
        with _pr_create_command(request, target) as command:
            checkpoint = {"status": "creating", "create_attempted": True, "seen_before": sorted(seen_before)}
            _judge_pr_target(target.repository, target.head_repository, request.base, request.base_info)
            _check_pr_head_ref(request, target)
            try:
                _write_new(request.output, json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n")
            except OSError:
                raise _TargetRejected(
                    "checkpoint_write", request.output, "PR の作成前の記録を保存できませんでした"
                ) from None
            try:
                _run_gh(command)
            except Failure as error:
                return str(error)
    except OSError, ValueError:
        raise _TargetRejected(
            "create_input", request.body_file, "PR の本文を読めないか、作成用の JSON を保存できません"
        ) from None
    return None


def _run_pr_create(args: argparse.Namespace) -> int:
    try:
        request = _PrRequest.model_validate(vars(args), extra="ignore")
    except ValidationError as error:
        message = "PR の作成に必要な引数を確認できませんでした"
        errors = _argument_errors(error, message)
        return _loop_reject(message, rejection=_pr_operation_rejection(args, errors, _pr_retry("引数を直した")))

    if os.path.lexists(request.output):
        message = "--output には新しいパスを指定してください"
        when = "新しい --output を指定した"
        operation = _pr_retry(when)
        if _pr_output_attempted(request.output):
            operation = _loop_operation(
                f"pr-create --previous {shlex.quote(str(request.output))} --output <新しいパス>",
                when,
                "作成を試みずに照合する",
            )
        return _loop_reject(
            message,
            rejection=_pr_operation_rejection(
                request, [{"check": "output_exists", "location": str(request.output), "message": message}], operation
            ),
        )

    previous = None
    if request.previous is not None:
        try:
            previous = _PrPrevious.model_validate_json(request.previous.read_bytes())
        except OSError, ValidationError:
            return _reject_pr_create(
                request,
                "previous_input",
                request.previous,
                "--previous の記録を読み取れないか、形式が正しくありません",
                when="前回の作成の試行を示す正しい記録を --previous に指定した",
            )
    previously_attempted = previous is not None and previous.create_attempted
    head_repo = request.head_repo or request.repo
    if previously_attempted:
        target = _PrTarget.from_repositories(request.repo, head_repo)
    else:
        try:
            target = _judge_pr_target(request.repo, head_repo, request.base, request.base_info)
        except _TargetRejected as error:
            return _reject_pr_create(request, error.check, error.location, str(error), when="拒否の原因を直した")
        try:
            readable_body = request.body_file.is_file()
            if readable_body:
                with request.body_file.open("rb"):
                    pass
        except OSError:
            readable_body = False
        if not readable_body:
            return _reject_pr_create(
                request,
                "body_file",
                request.body_file,
                "--body-file には読み取り可能なファイルを指定してください",
                when="読み取り可能な本文ファイルを --body-file に指定した",
            )

    target = target.with_head(request.head)
    seen_before: set[int] = set(previous.seen_before) if previous is not None and previously_attempted else set()
    try:
        listed = _list_prs(request, target)
    except Failure as error:
        return _finish_pr(
            request,
            _pr_result(
                request,
                "outcome_unknown" if previously_attempted else "failed",
                seen_before,
                create_attempted=previously_attempted,
                read_error=str(error),
            ),
        )

    attempted_here = False
    create_error: str | None = None
    read_error: str | None = None
    if previously_attempted:
        observed, read_error = _reconcile_pr_attempt(request, target, seen_before, initial=listed)
    else:
        seen_before = {pr.number for pr in listed}
        observed = _compare_prs(request, [pr for pr in listed if pr.state == "OPEN"])
        if observed is None:
            try:
                create_error = _attempt_pr_create(request, target, seen_before)
            except _TargetRejected as error:
                return _reject_pr_create(request, error.check, error.location, str(error), when="拒否の原因を直した")
            attempted_here = True
            observed, read_error = _reconcile_pr_attempt(request, target, seen_before)

    status: _PrStatus
    if observed is None:
        status = "outcome_unknown"
    elif observed.differences:
        status = "mismatch"
    else:
        status = "created" if attempted_here else "already_exists"
    return _finish_pr(
        request,
        _pr_result(
            request,
            status,
            seen_before,
            create_attempted=previously_attempted or attempted_here,
            observed=observed,
            recovered=status == "created" and create_error is not None,
            read_error=read_error,
            create_error=create_error,
        ),
        replace_checkpoint=attempted_here,
    )


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


class _LoopArgumentParser(argparse.ArgumentParser):
    command: str | None = None

    def error(self, message: str) -> Never:
        # argparse のエラーからは、パーサー自身が定義したオプション名だけを取り出す。
        prefix, _, detail = message.partition(":")
        candidates: list[str] = []
        if prefix == "the following arguments are required":
            candidates = detail.strip().split(", ")
        elif prefix.startswith("argument "):
            candidates = [prefix.removeprefix("argument ")]
        locations = [name for name in candidates if name in self._option_string_actions] or ["arguments"]
        diagnostic = "コマンドの引数が正しくありません。--help で指定方法を確認してください"
        help_command = f"{self.command} --help" if self.command else "--help"
        raise SystemExit(
            _loop_reject(
                diagnostic,
                rejection={
                    "scope": "operation",
                    "target": {"kind": "command", "command": self.command},
                    "errors": [
                        {"check": "arguments", "location": location, "message": diagnostic} for location in locations
                    ],
                    "preserved": [],
                    "next_operations": [
                        _loop_operation(help_command, "引数の指定方法を確認する", "引数を直して実行し直す")
                    ],
                    "history": [],
                },
            )
        )


def _build_parser(structured_command: str | None) -> argparse.ArgumentParser:
    parser_class = argparse.ArgumentParser if structured_command is None else _LoopArgumentParser
    parser = parser_class(
        prog="run_record.py", description="issue-to-pr の実行記録を検査し、対象の Issue に 1 回だけ投稿する。"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="対象を state に固定し、見積もりと size ラベルを返す")
    inspect.add_argument("--repo", required=True, metavar="OWNER/NAME", help="projects.toml に登録したリポジトリ")
    inspect.add_argument("--issue", required=True, type=_positive_int, metavar="N")
    inspect.add_argument("--state", required=True, type=Path, metavar="PATH", help="新しく作る state のパス")
    post = commands.add_parser("post", help="ledger と規則から記録を組み立て、検査して投稿する")
    post.add_argument("--request", required=True, type=Path, metavar="PATH")
    post.add_argument("--output-dir", required=True, type=Path, metavar="PATH", help="新しく作る出力先")
    chain = commands.add_parser("loop-chain", help="終わったループを記録し、作り直しの上限を判定する")
    chain_status = commands.add_parser("loop-chain-status", help="連鎖のサイクル数と予算を読む")
    for command in (chain, chain_status):
        command.add_argument("--chain", required=True, type=Path)
        command.add_argument("--ledger", required=True, type=Path)
    chain.add_argument("--run-dir", required=True, type=Path)
    chain.add_argument("--status-file", required=True, type=Path)
    chain.add_argument("--recover-output", type=Path)
    chain.add_argument("--signature")
    chain.add_argument("--applied-means")
    chain.add_argument("--next-means")
    chain.add_argument("--min-remaining-minutes", type=float, default=60.0)
    chain_status.add_argument("--current-run", type=Path)
    pr_check = commands.add_parser("pr-check", help="PR の投稿先と、上流宛ての場合は push 先を確認する")
    create = commands.add_parser("pr-create", help="PR の状態を照合し、必要なときだけ作成する")
    for command in (pr_check, create):
        command.add_argument("--repo", required=True)
        command.add_argument("--head-repo")
        command.add_argument("--base", required=True)
        command.add_argument("--base-info", type=Path)
    pr_check.add_argument("--checkout", required=True, type=Path)
    for option in ("--head", "--head-sha", "--title"):
        create.add_argument(option, required=True)
    create.add_argument("--body-file", required=True, type=Path)
    create.add_argument("--output", required=True, type=Path, help="新しく作る結果のパス")
    create.add_argument("--previous", type=Path, help="前回の記録のパス")
    create.add_argument("--reread-interval", type=float, default=5.0, metavar="SECONDS")
    # 未知の引数は親、必須引数や型のエラーはサブパーサーが受け取る。
    for argument_parser in (parser, chain, chain_status, pr_check, create):
        if isinstance(argument_parser, _LoopArgumentParser):
            argument_parser.command = structured_command
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    command = arguments[0] if arguments else None
    parser = _build_parser(
        command if command in ("loop-chain", "loop-chain-status", "pr-create", "pr-check") else None
    )
    args = parser.parse_args(arguments)
    if args.command == "inspect":
        return _run_inspect(args)
    if args.command == "post":
        return _run_post(args)
    if args.command == "pr-check":
        return _run_pr_check(args)
    if args.command == "pr-create":
        return _run_pr_create(args)
    return _run_loop_chain(args)


if __name__ == "__main__":
    raise SystemExit(main())
