"""--plan-review で指定した担当に、Plan と Spec の組のレビューを依頼する。

記録は Plan の隣の <stem>.plan-review/review-<k>/ に置く。共通の記録では spec_path が Plan のパス、
spec_sha256 が組の SHA-256 を指す。decide は採否を記録し、再レビュー・実装・判断待ちのいずれかを返す。
"""

# review_design.py と同様、同じディレクトリの review_spec.py の内部処理を共有する。
# pyright: reportPrivateUsage=false

from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import ValidationError, field_validator, model_validator

if TYPE_CHECKING:
    from . import review_spec

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner import Config, ConfigError, RunnerError, liveness  # noqa: E402
from tools.agent_runner.adapters import Adapter, load_adapter  # noqa: E402
from tools.agent_runner.models import Assignment  # noqa: E402
from tools.agent_runner.workspace import CheckoutAuditError, require_auditable_checkouts  # noqa: E402


def _load_review_spec() -> Any:
    spec = importlib.util.spec_from_file_location(
        "issue_review_plan_review_spec", Path(__file__).with_name("review_spec.py")
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic のモデルが型注釈を解決できるよう、実行前に登録する。
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


if not TYPE_CHECKING:
    review_spec = _load_review_spec()

ReviewInputError = review_spec.ReviewInputError

PLAN_REVIEW = review_spec.Kind(
    role=review_spec.PLAN_REVIEW_ROLE,
    suffix=review_spec.PLAN_REVIEW_SUFFIX,
    result=review_spec.ReviewResult,
    counted="findings",
    text_response=True,
    paired=True,
    copy_name="pair.json",
)


class PlanReviewRequest(review_spec._Strict):
    plan_path: str
    spec_path: str
    repository: str
    revision: str
    issue: review_spec.IssueRef
    context: review_spec.Text

    @model_validator(mode="after")
    def _validate_request(self) -> PlanReviewRequest:
        self.to_review_request()  # 絶対パスと revision は共通の依頼モデルで検査する。
        if os.path.realpath(self.plan_path) == os.path.realpath(self.spec_path):
            raise ValueError("plan_path and spec_path must refer to different files")
        return self

    def to_review_request(self) -> review_spec.ReviewRequest:
        return review_spec.ReviewRequest(
            spec_path=self.plan_path,
            paired_spec_path=self.spec_path,
            repository=self.repository,
            revision=self.revision,
            issue=self.issue,
            context=self.context,
        )


class PlanDecision(review_spec._Strict):
    id: review_spec.Identifier
    decision: Literal["adopt", "reject", "needs_judgment"]
    changes_spec_meaning: bool
    reason: review_spec.Text
    reflected_in: review_spec.Text | None

    @model_validator(mode="after")
    def _consistent(self) -> PlanDecision:
        if self.decision == "adopt" and self.reflected_in is None:
            raise ValueError("an adopted finding needs reflected_in")
        if self.decision != "adopt" and self.changes_spec_meaning:
            raise ValueError("only an adopted finding can change the meaning of the Spec")
        return self


class PlanDecisions(review_spec._Strict):
    decisions: list[PlanDecision]
    unexplained_changes: review_spec.Text | None = None

    @field_validator("unexplained_changes")
    @classmethod
    def _one_line(cls, value: str | None) -> str | None:
        if value is not None and value.splitlines() != [value]:
            raise ValueError("unexplained_changes must be one line")
        return value


class StageImpact(review_spec._Strict):
    affected: bool
    reason: review_spec.Text


class ReconfirmImpact(review_spec._Strict):
    design: StageImpact
    spec: StageImpact


class StageRecord(review_spec._Strict):
    outcome: Literal["reused", "builder", "unavailable", "budget"]
    input_spec_sha256: str
    reason: review_spec.Text


class RecoveryItem(review_spec._Strict):
    means: review_spec.Text
    result: review_spec.Text


class SkipRecord(review_spec._Strict):
    cause: Literal["reviewer_failed", "second_round_unavailable", "record_unreadable", "budget", "pair_changed"]
    reason: review_spec.Text
    recovery: list[RecoveryItem]
    not_checked: list[review_spec.Text]


def read_request(path: Path) -> review_spec.ReviewRequest:
    try:
        return PlanReviewRequest.model_validate_json(path.read_bytes()).to_review_request()
    except ValidationError as error:
        raise ReviewInputError(f"invalid request: {review_spec._fields(error)}") from None
    except OSError as error:
        raise ReviewInputError(type(error).__name__) from None


def ledger_dir(plan_path: Path) -> Path:
    return review_spec.ledger_dir(plan_path, PLAN_REVIEW)


def load(template: Path, agent: str) -> Config:
    return review_spec.load(template, agent, PLAN_REVIEW)


def check(template: Path, agent: str) -> dict[str, Any]:
    return review_spec.check(template, agent, PLAN_REVIEW)


RESULT_SHAPE = review_spec.RESULT_SHAPE.replace("<Spec section>", "<Plan section or Spec: section>").replace(
    "<concrete change to the Spec>", "<concrete change to the Plan or Spec>"
)


def compose_prompt(
    request: review_spec.ReviewRequest,
    *,
    review_id: str,
    round_: int,
    pair_text: str,
    pair_sha256: str,
    previous: dict[str, Any] | None,
) -> str:
    """外部の担当と self に共通の依頼文。文書の本文は改行を変えずに渡す。"""
    pair: dict[str, str] = json.loads(pair_text)
    lines = [
        "You are reviewing an implementation Plan against its Spec before implementation. Do not modify any file, "
        "do not start other agents or subagents, and do not write to GitHub.",
        "",
        review_spec.implement.shell_command_rules("read_only"),
        "",
        "The Spec and Plan are NOT in this worktree. Their full text is between the BEGIN/END lines below, "
        "Spec first, then Plan. Their paths are for the record only. Read the worktree at the revision below "
        "to check the existing code and repository rules.",
        "",
        "Report only problems that matter for implementation. Check:",
        "- Fit to the Spec: do tasks cover the requirements and acceptance criteria without adding out-of-scope work?",
        "- Task boundaries and order: do prerequisites come first, do file assignments agree, are tasks too large?",
        "- Assigned files and verification entry points: does the Plan distinguish existing files from new ones and "
        "use the verification procedure for the registered repository?",
        "- Need for tests: does each task follow the test selection rules in AGENTS.md and name an alternative check "
        "when it doesn't need a test?",
        "- Required sections and feasibility: are there acceptance criteria, an execution budget, and a contingency "
        "plan? Can the tasks be implemented without unclear or conflicting instructions?",
        "Do not report wording or style preferences.",
        "",
        "severity: important = following the Plan would lead to a wrong implementation or force the implementer to "
        "make a guess that matters; minor = worth fixing, but the implementer could decide it.",
        "For section, name the Plan section. For a Spec section, use `Spec: <section>`.",
        "",
        'If you could not finish, return "status": "incomplete" and explain why in "incomplete". '
        'If you finished, return "status": "completed" and an empty "incomplete". '
        "Leave findings empty if there is nothing to report.",
        "",
        "Return exactly one JSON object with exactly these keys (write problem, evidence, impact and suggestion in "
        "Japanese):",
        RESULT_SHAPE,
        "",
        "spec_sha256 は Plan と Spec の組の識別子。そのまま写す。",
        f"review_id: {review_id}",
        f"spec_sha256: {pair_sha256}",
        f"round: {round_}",
        f"repository: {request.issue.repo}",
        f"issue: #{request.issue.number} {request.issue.url}",
        f"issue title: {request.issue.title}",
        f"revision: {request.revision}",
        f"spec path (record only): {request.paired_spec_path}",
        f"plan path (record only): {request.spec_path}",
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
            "This is a re-review. Report only problems that remain or that the changes introduced. "
            "Report a rejected finding again only if the reason for rejecting it is wrong.",
            "Previous findings and decisions:",
            json.dumps(previous["decisions"], ensure_ascii=False),
            "Spec changes since the previous review (unified diff):",
            previous["spec_diff"],
            "Plan changes since the previous review (unified diff):",
            previous["plan_diff"],
        ]
    lines += [
        "",
        f"----- BEGIN SPEC {review_id} -----",
        pair["spec"],
        f"----- END SPEC {review_id} -----",
        "",
        f"----- BEGIN PLAN {review_id} -----",
        pair["plan"],
        f"----- END PLAN {review_id} -----",
    ]
    return "\n".join(lines)


def _reviewed_pair(review_dir: Path, reviewed_sha256: str) -> dict[str, str]:
    pair_bytes = review_spec._read_spec(review_dir / PLAN_REVIEW.copy_name)
    if review_spec._sha256(pair_bytes) != reviewed_sha256:
        raise ReviewInputError("pair.json does not match the review request")
    return json.loads(pair_bytes)


def _previous(ledger: Path, pair_text: str) -> dict[str, Any]:
    review_dir = review_spec._last_decided(ledger)
    state, result = review_spec.effective(review_dir)
    if state != "completed" or result is None or result.status != "completed":
        raise ReviewInputError("the previous review is not completed")
    decisions_record = review_spec.effective_decisions(review_dir)
    if decisions_record is None:
        raise ReviewInputError("the previous review has no effective decisions")
    decisions = {item["id"]: item for item in decisions_record["decisions"]}
    reviewed = _reviewed_pair(review_dir, result.spec_sha256)
    current: dict[str, str] = json.loads(pair_text)

    def diff(document: str) -> str:
        return "".join(
            difflib.unified_diff(
                reviewed[document].splitlines(keepends=True),
                current[document].splitlines(keepends=True),
                fromfile=f"{document} (previously reviewed)",
                tofile=f"{document} (current)",
            )
        )

    return {
        "decisions": [
            {"finding": finding.model_dump(mode="json"), "decision": decisions[finding.id]}
            for finding in result.findings
        ],
        "spec_diff": diff("spec"),
        "plan_diff": diff("plan"),
    }


def _plan_composer(request: review_spec.ReviewRequest) -> review_spec.Composer:
    def compose(review_id: str, round_: int, pair_text: str, pair_sha256: str) -> str:
        return compose_prompt(
            request,
            review_id=review_id,
            round_=round_,
            pair_text=pair_text,
            pair_sha256=pair_sha256,
            previous=_previous(ledger_dir(Path(request.spec_path)), pair_text) if round_ > 1 else None,
        )

    return compose


def review(
    config: Config,
    request: review_spec.ReviewRequest,
    runner_dir: Path | None,
    *,
    assignment_change_reason: str | None = None,
    continue_from: Path | None = None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    def admit(_plan_path: Path, assignment: Assignment) -> tuple[int, dict[str, Any] | None]:
        return review_spec._review_admission(PLAN_REVIEW, request, assignment, assignment_change_reason)

    payload = review_spec.start(
        PLAN_REVIEW,
        config,
        request,
        runner_dir,
        admit=admit,
        compose=_plan_composer(request),
        resubmit_of=lambda assignment, round_: review_spec._resubmit_source(
            PLAN_REVIEW, request, assignment, round_=round_
        ),
        continue_from=continue_from,
        adapter_loader=adapter_loader,
    )
    return _with_recorded_skip(payload)


def retry(
    config: Config,
    review_dir: Path,
    runner_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    payload = review_spec.retry_review(
        PLAN_REVIEW, config, review_dir, runner_dir, compose=_plan_composer, adapter_loader=adapter_loader
    )
    return _with_recorded_skip(payload)


def rerequest(
    config: Config,
    review_dir: Path,
    request: review_spec.ReviewRequest,
    runner_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    def admit(plan_path: Path, _assignment: Assignment, _reason: str | None) -> int:
        return review_spec.next_round(ledger_dir(plan_path), plan=True, current=request)

    payload = review_spec.rerequest_review(
        PLAN_REVIEW,
        config,
        review_dir,
        request,
        runner_dir,
        admit=admit,
        compose=_plan_composer(request),
        adapter_loader=adapter_loader,
    )
    return _with_recorded_skip(payload)


def submit(review_dir: Path, result_path: Path) -> dict[str, Any]:
    return _with_recorded_skip(review_spec.submit(review_dir, result_path, PLAN_REVIEW))


def explain(review_dir: Path) -> dict[str, Any]:
    return _with_recorded_skip(review_spec.explain(review_dir, PLAN_REVIEW))


def _decision_target(review_dir: Path) -> tuple[Path, dict[str, Any] | None, list[Path]]:
    """書き込み先、停止時の採否、退避する壊れた記録を返す。この時点では書き換えない。"""
    first = review_dir / "decisions.json"
    second = review_dir / "redecision.json"
    for path in (first, second):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ReviewInputError(f"{path.name} must be a regular file")
    if not first.exists():
        if second.exists():
            raise ReviewInputError("redecision.json requires decisions.json")
        return first, None, []
    try:
        stopped = review_spec._read_object(first)
    except review_spec._UnreadableJSON:
        # 実効の採否から先に退避する。途中で失敗しても、元の採否なしに決め直しだけを残さない。
        return first, None, [second, first] if second.exists() else [first]
    if stopped.get("next") == "stop":
        if not second.exists():
            return second, stopped, []
        try:
            review_spec._read(second)
        except review_spec._UnreadableJSON:
            return second, stopped, [second]
    raise ReviewInputError("this review already has decisions")


def _accepted_decisions(
    review_dir: Path, decisions_path: Path
) -> tuple[dict[str, Any], review_spec.ReviewRequest, review_spec.ReviewResult, PlanDecisions]:
    stored = review_spec._request_of(review_dir)
    request = review_spec._stored_request(stored)
    if (
        request.paired_spec_path is None
        or review_dir.parent.resolve() != ledger_dir(Path(request.spec_path)).resolve()
    ):
        raise ReviewInputError("the review does not belong to this Plan ledger")
    state, result = review_spec.effective(review_dir)
    if state != "completed" or result is None or result.status != "completed":
        raise ReviewInputError("decisions need a completed review")
    review_id, reviewed_sha256 = review_spec._expected(stored)
    if (result.review_id, result.spec_sha256) != (review_id, reviewed_sha256):
        raise ReviewInputError("the result does not match the review request")
    try:
        submitted = PlanDecisions.model_validate_json(decisions_path.read_bytes())
    except ValidationError as error:
        raise ReviewInputError(f"invalid decisions: {review_spec._fields(error)}") from None
    decisions = submitted.decisions
    findings = {finding.id: finding for finding in result.findings}
    identifiers = [decision.id for decision in decisions]
    if len(identifiers) != len(set(identifiers)) or set(identifiers) != set(findings):
        raise ReviewInputError("decisions must cover every finding exactly once")

    return stored, request, result, submitted


def prepare_reconfirm(review_dir: Path, decisions_path: Path, impact_path: Path) -> dict[str, Any]:
    """採用に伴う変更を、レビューした組・採用 ID・反映直後の版に結び付ける。"""
    with review_spec.reconfirm_lock(review_dir):
        stored, request, result, submitted = _accepted_decisions(review_dir, decisions_path)
        assert request.paired_spec_path is not None
        _, stopped, _ = _decision_target(review_dir)
        if review_spec._reviews(review_dir.parent)[-1:] != [review_dir]:
            raise ReviewInputError("prepare the latest Plan review")
        try:
            impact = ReconfirmImpact.model_validate_json(impact_path.read_bytes())
        except ValidationError as error:
            raise ReviewInputError(f"invalid impact: {review_spec._fields(error)}") from None
        if any(item.decision == "needs_judgment" for item in submitted.decisions):
            raise ReviewInputError("resolve the Plan findings before reconfirming")
        finding_by_id = {finding.id: finding for finding in result.findings}
        adopted = {
            item.id: {
                "decision": item.model_dump(mode="json"),
                "finding": finding_by_id[item.id].model_dump(mode="json"),
            }
            for item in submitted.decisions
            if item.decision == "adopt"
        }
        if not adopted:
            raise ReviewInputError("reconfirmation needs adopted Plan findings")
        path = review_dir / "reconfirm.json"
        stages = {
            name: {
                **stage_impact.model_dump(),
                "source": review_spec.original_stage(request, name, stored["created_at"]),
            }
            for name, stage_impact in (("design", impact.design), ("spec", impact.spec))
        }
        common = {
            "review_id": result.review_id,
            "reviewed_sha256": result.spec_sha256,
            "plan_path": request.spec_path,
            "spec_path": request.paired_spec_path,
            "adopted": adopted,
            "stages": stages,
        }
        if path.exists():
            saved = review_spec.reconfirm_plan(review_dir)
            if any(saved.get(key) != value for key, value in common.items()):
                raise ReviewInputError("this Plan round was prepared for different findings or impact")
            return saved
        reviewed = _reviewed_pair(review_dir, result.spec_sha256)
        if (reviewed["plan_path"], reviewed["spec_path"]) != (request.spec_path, request.paired_spec_path):
            raise ReviewInputError("the accepted pair has different document paths")
        current = review_spec.read_document(request)
        reflected: dict[str, str] = json.loads(current)
        hashes = {
            f"{prefix}{doc}_sha256": review_spec._sha256(pair[doc].encode())
            for prefix, pair in (("reviewed_", reviewed), ("", reflected))
            for doc in ("plan", "spec")
        }
        if hashes["spec_sha256"] == hashes["reviewed_spec_sha256"]:
            raise ReviewInputError("reconfirmation needs a change to the Spec")
        reflected_sha256 = review_spec._sha256(current)
        review_spec.check_redecision_reflection(
            {"decisions": [item.model_dump(mode="json") for item in submitted.decisions]},
            stopped,
            reflected_sha256,
            baseline_key="reflected_sha256",
        )
        manifest = {**common, **hashes, "reflected_sha256": reflected_sha256}
        review_spec._write_new(path, manifest)
        return manifest


def record_reconfirm(review_dir: Path, stage: str, record_path: Path) -> dict[str, Any]:
    """実施した builder check、再利用や見送りの判断を該当する工程の入力版に記録する。"""
    with review_spec.reconfirm_lock(review_dir):
        manifest = review_spec.reconfirm_plan(review_dir)
        _decision_target(review_dir)
        try:
            item = StageRecord.model_validate_json(record_path.read_bytes())
        except ValidationError as error:
            raise ReviewInputError(f"invalid stage record: {review_spec._fields(error)}") from None
        digest, progress = review_spec.reconfirm_input(review_dir, manifest, stage)
        info = manifest["stages"][stage]
        if item.input_spec_sha256 != digest or progress["outcome"] != "pending":
            raise ReviewInputError("this record does not match the pending stage and input")
        if item.outcome == "builder" and info["source"]["kind"] != "builder":
            raise ReviewInputError("only the original builder check can record a builder result")
        if item.outcome == "reused" and not review_spec.stage_reusable(info):
            raise ReviewInputError("reuse requires an unaffected stage with an original result")
        if review_spec._sha256(review_spec._read_spec(Path(manifest["plan_path"]))) != manifest["plan_sha256"]:
            raise ReviewInputError("the Plan changed during reconfirmation")
        current = review_spec._sha256(review_spec._read_spec(Path(manifest["spec_path"])))
        if current != digest and item.outcome != "builder":
            raise ReviewInputError("the Spec changed without a stage decision")
        saved = {
            **item.model_dump(mode="json"),
            "review_id": manifest["review_id"],
            "stage": stage,
            "output_spec_sha256": current,
            "attempts": progress["attempts"],
        }
        review_spec._write_new(review_dir / f"reconfirm-{stage}.json", saved)
        return saved


def _reconfirmed(review_dir: Path, adopted: list[PlanDecision], hashes: dict[str, str]) -> dict[str, Any]:
    manifest = review_spec.reconfirm_plan(review_dir)
    if {item.id: item.model_dump(mode="json") for item in adopted} != {
        key: value["decision"] for key, value in manifest["adopted"].items()
    }:
        raise ReviewInputError("the adopted findings differ from the prepared review")
    digest = manifest["spec_sha256"]
    stages: dict[str, Any] = {}
    for stage in review_spec.STAGES:
        progress = review_spec.stage_progress(review_dir, manifest, stage, digest)
        if progress["outcome"] == "pending":
            raise ReviewInputError(f"the {stage} reconfirmation is pending")
        stages[stage] = progress
        digest = progress["output_spec_sha256"]
    if digest != hashes["reflected_spec_sha256"]:
        raise ReviewInputError("the final Spec differs from the reconfirmed version")
    return stages


def decide(review_dir: Path, decisions_path: Path) -> dict[str, Any]:
    """反映後の版を照合し、採否を記録して次工程を返す。"""
    with review_spec.reconfirm_lock(review_dir):
        return _decide(review_dir, decisions_path)


def _decide(review_dir: Path, decisions_path: Path) -> dict[str, Any]:
    stored, request, result, submitted = _accepted_decisions(review_dir, decisions_path)
    assert request.paired_spec_path is not None
    reviewed_sha256 = result.spec_sha256
    target, stopped, broken = _decision_target(review_dir)
    decisions = submitted.decisions
    findings = {finding.id: finding for finding in result.findings}
    unexplained_changes = submitted.unexplained_changes
    if unexplained_changes is None and stopped is not None:
        unexplained_changes = stopped.get("unexplained_changes")

    reviewed = _reviewed_pair(review_dir, reviewed_sha256)
    try:
        Path(request.paired_spec_path).lstat()
    except FileNotFoundError:
        if unexplained_changes is None:
            raise ReviewInputError("decisions for a missing Spec need unexplained_changes") from None
        # 旧 Spec は依頼時の写しを使い、採否だけを残す。今の組を覆う根拠にはしない。
        current = review_spec.pair_document(
            request.spec_path,
            review_spec._read_spec(Path(request.spec_path)),
            request.paired_spec_path,
            reviewed["spec"].encode("utf-8"),
        )
    else:
        current = review_spec.read_document(request)
    reflected: dict[str, str] = json.loads(current)
    hashes = {
        "reviewed_sha256": reviewed_sha256,
        "reflected_sha256": review_spec._sha256(current),
        **{f"reviewed_{doc}_sha256": review_spec._sha256(reviewed[doc].encode("utf-8")) for doc in ("plan", "spec")},
        **{f"reflected_{doc}_sha256": review_spec._sha256(reflected[doc].encode("utf-8")) for doc in ("plan", "spec")},
    }
    adopted = [decision for decision in decisions if decision.decision == "adopt"]
    meaning_changes = [decision.id for decision in adopted if decision.changes_spec_meaning]
    if adopted and hashes["reflected_sha256"] == hashes["reviewed_sha256"]:
        raise ReviewInputError("adopted findings are not reflected in the Plan or Spec")
    if meaning_changes and hashes["reflected_spec_sha256"] == hashes["reviewed_spec_sha256"]:
        raise ReviewInputError("adopted changes to the meaning of the Spec are not reflected in the Spec")
    decision_data = [decision.model_dump(mode="json") for decision in decisions]
    review_spec.check_redecision_reflection(
        {"decisions": decision_data}, stopped, hashes["reflected_sha256"], baseline_key="reflected_sha256"
    )
    is_redecision = stopped is not None
    judgment = [decision.id for decision in decisions if decision.decision == "needs_judgment"]
    if is_redecision and judgment:
        raise ReviewInputError("redecision cannot leave any finding as needs_judgment")
    important = [decision.id for decision in adopted if findings[decision.id].severity == "important"]
    reasons: list[str] = []
    if judgment:
        next_step = "stop"
        reasons.append(f"needs_judgment: {', '.join(judgment)}")
    elif stored["round"] == 1 and (important or meaning_changes):
        next_step = "rereview"
        if important:
            reasons.append(f"important findings adopted: {', '.join(important)}")
        if meaning_changes:
            reasons.append(f"changes to the meaning of the Spec adopted: {', '.join(meaning_changes)}")
    else:
        next_step = "implement"

    reconfirmed = None
    if (review_dir / "reconfirm.json").exists() or (
        adopted and not judgment and hashes["reviewed_spec_sha256"] != hashes["reflected_spec_sha256"]
    ):
        if not (review_dir / "reconfirm.json").is_file():
            raise ReviewInputError("prepare and complete the upstream reconfirmation before deciding")
        reconfirmed = _reconfirmed(review_dir, adopted, hashes)
    snapshot = review_dir / "reflected.json"
    if not is_redecision and (snapshot.is_symlink() or (snapshot.exists() and not snapshot.is_file())):
        raise ReviewInputError("reflected.json must be a regular file")
    for path in broken:
        review_spec._keep_record(path, "broken")
    if not is_redecision:
        snapshot.write_bytes(current)
    outcome = {
        "next": next_step,
        "reasons": reasons,
        "review_dir": str(review_dir),
        "redecision": is_redecision,
        **hashes,
        **({"reconfirmation": reconfirmed} if reconfirmed is not None else {}),
        "unexplained_changes": unexplained_changes,
        "unreviewed_reflection": next_step == "implement" and bool(adopted),
    }
    review_spec._write_new(target, {**outcome, "decisions": decision_data, "decided_at": review_spec._now()})
    return {**outcome, **review_spec.redecision_guidance(next_step)}


_RECORD_ERRORS = (OSError, ValueError, RecursionError, KeyError, TypeError)


def _read_record(path: Path) -> dict[str, Any] | None:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise ReviewInputError(f"{path.name} must be a regular file")
    return review_spec._read_object(path)


def _ledger_reviews(ledger: Path) -> list[Path]:
    try:
        mode = ledger.lstat().st_mode
    except FileNotFoundError:
        return []
    if not stat.S_ISDIR(mode):
        raise ReviewInputError("the Plan review ledger must be a real directory")
    return review_spec._reviews(ledger)


_SKIP_RECORD_NAME = re.compile(r"skip-([1-9][0-9]*)\.json")


def _latest_skip(ledger: Path) -> tuple[int, Path] | None:
    """レビューの回とは別の連番で、読めない記録も含めて最新の名前を選ぶ。"""
    try:
        return max(
            (
                (int(match[1]), path)
                for path in ledger.iterdir()
                if (match := _SKIP_RECORD_NAME.fullmatch(path.name)) is not None
            ),
            default=None,
        )
    except FileNotFoundError:
        return None


def _plan_decision_record(review_dir: Path) -> dict[str, Any] | None:
    # 決め直しがあっても、両方を読んで壊れた採否を見逃さない。
    first = _read_record(review_dir / "decisions.json")
    second = _read_record(review_dir / "redecision.json")
    effective = second if second is not None else first
    if effective is not None and effective.get("next") not in ("implement", "rereview", "stop"):
        raise ReviewInputError("the Plan review decisions have no valid next step")
    return effective


def _check_unreadable_stop(review_dir: Path, stored: dict[str, Any]) -> liveness.StopCheck:
    existing = review_spec._read_close_record(review_dir)
    if existing is not None:
        check = existing.check
    else:
        runner_dir = review_spec._runner_directory(stored)
        owner = liveness.ProcessStamp.model_validate(stored.get("owner"))
        check = review_spec._check_close_stop(runner_dir, owner, "unconfirmed_stop")
    if check is None or check.state != "stopped":
        raise ReviewInputError(review_spec.STOP_UNRESOLVED)
    return check


def _skip_result(review_dir: Path, unreadable: list[str], stop_checks: list[dict[str, Any]]) -> dict[str, Any] | None:
    try:
        stored = review_spec._request_of(review_dir)
        mode = stored.get("mode")
        if mode not in ("self", "external"):
            raise ReviewInputError("the Plan review has no valid mode")
    except _RECORD_ERRORS as error:
        raise review_spec.AdmissionRejected(
            review_spec.failure_reason(error), check="invalid_record", target_dir=review_dir
        ) from None

    path = review_dir / "review.json"
    try:
        record = _read_record(path)
    except _RECORD_ERRORS:
        if mode == "external":
            try:
                check = _check_unreadable_stop(review_dir, stored)
            except _RECORD_ERRORS:
                raise review_spec._unresolved(review_spec.STOP_UNRESOLVED, review_dir, close_only=True) from None
            stop_checks.append({"review_dir": str(review_dir), "check": check.model_dump(mode="json")})
        record = None
    else:
        if record is None and mode == "external":
            raise review_spec._unresolved("the external review has no result: run close", review_dir, close_only=True)
    if record is None:
        unreadable.append(str(path))
    else:
        try:
            # 停止判定は結果の mode を読むので、依頼と食い違う結果は使わない。
            if record.get("mode") != mode:
                raise ReviewInputError("the result has a different mode from the request")
            unresolved = review_spec._stop_unresolved(review_dir, record)
        except _RECORD_ERRORS as error:
            raise review_spec.AdmissionRejected(
                review_spec.failure_reason(error), check="invalid_record", target_dir=review_dir
            ) from None
        if unresolved:
            raise review_spec._unresolved(review_spec.STOP_UNRESOLVED, review_dir, close_only=True)
    return record


def skip_admission(plan_path: Path, spec_path: Path, repository: Path, *, cause: str | None) -> dict[str, Any]:
    """見送りの条件を、起動の条件とは別に検査する。"""
    try:
        require_auditable_checkouts(repository)
    except CheckoutAuditError as error:
        raise review_spec.AdmissionRejected(
            "checkout_audit: registered checkouts cannot be audited before skipping",
            check="checkout_audit",
            findings=[review_spec._format_error("checkout_audit", item.path, item.reason) for item in error.findings],
            operations=[
                review_spec._operation(
                    "cleanup", "パスの所有と停止を確認できる", "この run の停止済みの資源だけを保全して監査を復旧する"
                )
            ],
        ) from None
    try:
        reviews = _ledger_reviews(ledger_dir(plan_path))
    except _RECORD_ERRORS as error:
        raise review_spec.AdmissionRejected(review_spec.failure_reason(error), check="invalid_record") from None
    unreadable: list[str] = []
    stop_checks: list[dict[str, Any]] = []
    records = [_skip_result(path, unreadable, stop_checks) for path in reviews]
    round_ = 1
    for review_dir, record in zip(reviews, records, strict=True):
        try:
            reason, decisions, _ = _review_state(review_dir)
        except _RECORD_ERRORS as error:
            raise review_spec.AdmissionRejected(
                review_spec.failure_reason(error),
                check="invalid_record",
                target_dir=review_dir,
                operations=[
                    review_spec._operation("decide", "採否を判断できる", "壊れた記録を退避して採否を記録する")
                ],
            ) from None
        if reason == _NEEDS_JUDGMENT:
            raise review_spec.AdmissionRejected(
                "the stopped Plan review must be redecided before skipping",
                check="redecide",
                target_dir=review_dir,
                operations=review_spec.redecision_guidance("stop")["next_operations"],
            )
        if reason == _UNDECIDED:
            raise review_spec._undecided(review_dir)
        if record is None:
            continue
        if reason == _UNREADABLE:
            unreadable.append(str(review_dir / "review.json"))
        elif reason == _REREVIEW_PENDING:
            round_ = 2
        elif reason is None:
            assert decisions is not None
            if not review_spec.plan_decision_superseded(reviews, review_dir, decisions, plan_path, spec_path):
                raise review_spec._gate_closed("the Plan review already permits implementation", review_dir, plan=True)
            round_ = 1
    last_review = reviews[-1] if reviews else None
    if last_review is not None and (last := records[-1]) is not None and last.get("state") == "failed":
        try:
            guidance = review_spec.failure_guidance(last_review, last, PLAN_REVIEW)
        except (*_RECORD_ERRORS, subprocess.SubprocessError) as error:
            raise review_spec.AdmissionRejected(
                review_spec.failure_reason(error), check="invalid_record", target_dir=last_review
            ) from None
        if guidance is not None and guidance["stop"]["condition"] == 3:
            raise review_spec.AdmissionRejected(guidance["stop"]["because"], check="safety", target_dir=last_review)
    if stop_checks and cause not in (None, "record_unreadable"):
        raise review_spec.AdmissionRejected(
            "an unreadable external result requires cause=record_unreadable",
            check="invalid_record",
            target_dir=last_review,
        )
    return {
        "round": round_,
        "last_review": last_review.name if last_review is not None else None,
        "unreadable": unreadable,
        "stop_checks": stop_checks,
    }


def _document_hashes(plan_path: Path, spec_path: Path) -> dict[str, str]:
    return {
        f"{doc}_sha256": review_spec._sha256(review_spec._read_spec(path))
        for doc, path in (("plan", plan_path), ("spec", spec_path))
    }


def skip(plan_path: Path, spec_path: Path, repository: Path, record_path: Path) -> dict[str, Any]:
    try:
        record = SkipRecord.model_validate_json(record_path.read_bytes())
    except ValidationError as error:
        raise ReviewInputError(f"invalid skip record: {review_spec._fields(error)}") from None
    plan_path = plan_path.absolute()
    spec_path = spec_path.absolute()
    admission = skip_admission(plan_path, spec_path, repository, cause=record.cause)
    hashes = _document_hashes(plan_path, spec_path)
    ledger = ledger_dir(plan_path)
    ledger.mkdir(parents=True, exist_ok=True)
    latest = _latest_skip(ledger)
    sequence = latest[0] + 1 if latest is not None else 1
    path = ledger / f"skip-{sequence}.json"
    review_spec._write_new(
        path,
        {
            **record.model_dump(mode="json"),
            **admission,
            **hashes,
            "by": "controller",
            "plan_path": os.path.realpath(plan_path),
            "spec_path": os.path.realpath(spec_path),
            "skipped_at": review_spec._now(),
        },
    )
    return {
        "state": "skipped",
        "path": str(path),
        "round": admission["round"],
        "last_review": admission["last_review"],
    }


_UNDECIDED = "the completed review has no decisions"
_NEEDS_JUDGMENT = "the decisions require judgment"
_REREVIEW_PENDING = "a re-review is pending"
_UNREADABLE = "the Plan review record is unreadable"
_UNCOVERED = "the Plan or Spec has changes the record does not cover"


def _review_state(review_dir: Path) -> tuple[str | None, dict[str, Any] | None, str | None]:
    decisions = _plan_decision_record(review_dir)
    if decisions is not None and decisions["next"] == "stop":
        return _NEEDS_JUDGMENT, decisions, None
    if (review_dir / "reconfirm.json").exists() and (decisions is None or "reconfirmation" not in decisions):
        return _UNDECIDED, decisions, None
    try:
        try:
            (review_dir / "review.json").lstat()
        except FileNotFoundError:
            return "the review has no result", decisions, None
        state, result = review_spec.effective(review_dir)
        stored = review_spec._request_of(review_dir)
        recorded_spec = review_spec._stored_request(stored).paired_spec_path
        if recorded_spec is None:
            return _UNREADABLE, decisions, None
        if state != "completed" or result is None or result.status != "completed":
            return "the review has no accepted result", decisions, recorded_spec
        if (result.review_id, result.spec_sha256) != review_spec._expected(stored):
            return _UNREADABLE, decisions, recorded_spec
    except _RECORD_ERRORS:
        return _UNREADABLE, decisions, None
    if decisions is None:
        return _UNDECIDED, None, recorded_spec
    if decisions["next"] == "rereview":
        return _REREVIEW_PENDING, decisions, recorded_spec
    return None, decisions, recorded_spec


def _skip_still_applies(reason: str | None, record: dict[str, Any], *, decided_at: object) -> bool:
    """見送りの後にその回の結果・採否が記録されたら、古い見送りは使わない。"""
    if reason in (_UNDECIDED, _NEEDS_JUDGMENT):
        return False
    if reason == _REREVIEW_PENDING:
        return record.get("round") == 2
    if reason == _UNCOVERED:
        skipped_at = record.get("skipped_at")
        # どちらも _now() が記録する UTC の ISO 8601 形式なので、文字列の順序で比べる。
        return isinstance(skipped_at, str) and isinstance(decided_at, str) and skipped_at > decided_at
    return True


def _status_basis(
    outcome: dict[str, Any],
    plan_path: Path,
    spec_path: Path,
    recorded_spec: str,
    record: dict[str, Any],
    *,
    prefix: str,
    covered: bool,
) -> dict[str, Any]:
    return {
        **outcome,
        "proceed": covered,
        "reviewed": outcome["reviewed"] and covered,
        "reason": None if covered else _UNCOVERED,
        "pair_matches": recorded_spec == os.path.realpath(spec_path),
        "unchanged_since_record": not review_spec.plan_record_changed(record, plan_path, spec_path, prefix=prefix),
    }


def _reconfirm_status(review_dir: Path) -> dict[str, Any]:
    manifest = review_spec.reconfirm_plan(review_dir)
    digest = manifest["spec_sha256"]
    stages: dict[str, Any] = {}
    for stage in review_spec.STAGES:
        try:
            progress = review_spec.stage_progress(review_dir, manifest, stage, digest)
        except review_spec.AdmissionRejected as error:
            stages[stage] = {
                "outcome": error.check,
                "input_spec_sha256": digest,
                "reason": str(error),
                "review_dir": str(error.target_dir) if error.target_dir else None,
                "next_operations": error.operations,
            }
            break
        stages[stage] = progress
        if progress["outcome"] == "pending":
            break
        digest = progress["output_spec_sha256"]
    return stages


def status(plan_path: Path, spec_path: Path) -> dict[str, Any]:
    """Plan 単位で実装へ進めるかを読み、今の組と版がその根拠に一致するかも返す。"""
    outcome: dict[str, Any] = dict.fromkeys(
        ("basis", "review_dir", "skip_path", "reason", "pair_matches", "unchanged_since_record")
    )
    outcome.update(proceed=False, reviewed=False)
    ledger = ledger_dir(plan_path)
    uncovered = None
    uncovered_decided_at: object = None
    try:
        reviews = _ledger_reviews(ledger)
        for review_dir in reversed(reviews):
            try:
                reason, decisions, recorded_spec = _review_state(review_dir)
            except _RECORD_ERRORS:
                reason, decisions, recorded_spec = _UNREADABLE, None, None
            if reason in (_UNDECIDED, _NEEDS_JUDGMENT) and (review_dir / "reconfirm.json").exists():
                return {
                    **outcome,
                    "reason": reason,
                    "review_dir": str(review_dir),
                    "reconfirmation": _reconfirm_status(review_dir),
                }
            if reason is None:
                assert decisions is not None and recorded_spec is not None
                covered = not review_spec.plan_decision_superseded(
                    reviews, review_dir, decisions, plan_path, spec_path
                )
                if covered or outcome["reason"] is None:
                    basis = _status_basis(
                        {**outcome, "basis": "decided", "reviewed": True, "review_dir": str(review_dir)},
                        plan_path,
                        spec_path,
                        recorded_spec,
                        decisions,
                        prefix="reflected_",
                        covered=covered,
                    )
                    if covered:
                        return basis
                    uncovered = basis
                    uncovered_decided_at = decisions.get("decided_at")
                    outcome["reason"] = _UNCOVERED
                break
            if outcome["reason"] is None:
                outcome["reason"] = reason
        last_review = reviews[-1].name if reviews else None
        latest = _latest_skip(ledger)
        if latest is not None:
            _, path = latest
            record = _read_record(path)
            if (
                record is not None
                and record["last_review"] == last_review
                and _skip_still_applies(outcome["reason"], record, decided_at=uncovered_decided_at)
            ):
                recorded_spec = record["spec_path"]
                if not isinstance(recorded_spec, str) or record.get("by") != "controller":
                    raise ReviewInputError("invalid Plan review skip record")
                return _status_basis(
                    {**outcome, "basis": "skipped", "skip_path": str(path)},
                    plan_path,
                    spec_path,
                    recorded_spec,
                    record,
                    prefix="",
                    covered=not review_spec.plan_record_changed(record, plan_path, spec_path, prefix=""),
                )
    except _RECORD_ERRORS:
        outcome["reason"] = _UNREADABLE
    if uncovered is not None:
        return uncovered
    if outcome["reason"] is None:
        outcome["reason"] = "there is no Plan review record"
    return outcome


def with_skip_operation(payload: dict[str, Any], plan_path: Path, spec_path: Path, repository: Path) -> dict[str, Any]:
    """保存済みの記録を変えず、出力の操作にだけ見送りを加える。"""
    try:
        skip_admission(plan_path, spec_path, repository, cause=None)
    except (*_RECORD_ERRORS, subprocess.SubprocessError):
        return payload
    operation = review_spec._operation(
        "skip", "同じ担当への復旧を上限まで試した、または Plan レビューを続けられない", "見送りを記録して実装へ進む"
    )
    output = payload.copy()
    for key in ("failure", "rejection"):
        section = payload.get(key)
        if not isinstance(section, dict):
            continue
        section = cast(dict[str, Any], section)
        operations = section.get("next_operations")
        if isinstance(operations, list) and operation not in operations:
            output[key] = {**section, "next_operations": [*cast(list[Any], operations), operation]}
    return output


def _with_request_skip(payload: dict[str, Any], request: review_spec.ReviewRequest) -> dict[str, Any]:
    if request.paired_spec_path is None:
        return payload
    return with_skip_operation(
        payload, Path(request.spec_path), Path(request.paired_spec_path), Path(request.repository)
    )


def _with_recorded_skip(payload: dict[str, Any], review_dir: Path | None = None) -> dict[str, Any]:
    if review_dir is None:
        if payload.get("state") != "failed":
            return payload
        review_dir = Path(payload["review_dir"])
    try:
        request = review_spec._stored_request(review_spec._request_of(review_dir))
    except _RECORD_ERRORS:
        return payload
    return _with_request_skip(payload, request)


def cleanup(review_dir: Path) -> dict[str, Any]:
    return review_spec.cleanup(review_dir)


def _add_config_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--plan-review",
        metavar="AGENT",
        required=True,
        help="その run の Plan レビューの担当（agent-runner の agent 名か self）",
    )
    parser.add_argument("--template", type=Path, default=review_spec.implement.DEFAULT_TEMPLATE)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="review_plan.py", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    _add_config_arguments(commands.add_parser("check", help="設定だけを検査する（worktree・runner に触れない）"))
    launch = commands.add_parser("review", help="Plan と Spec の組をレビューする")
    launch.add_argument("--request", type=Path, required=True, help="PlanReviewRequest の JSON")
    launch.add_argument("--runner-dir", type=Path, help="runner の出力先（外部の担当のとき。存在しないパス）")
    launch.add_argument("--assignment-change-reason", help="再レビューで利用者が別の担当を指定した理由")
    launch.add_argument("--continue-from", type=Path, help="context に補足を足して再依頼する元のレビュー記録")
    _add_config_arguments(launch)
    retried = commands.add_parser("retry", help="形式だけの失敗を同じ担当に 1 回だけ再試行する")
    retried.add_argument("--review-dir", type=Path, required=True)
    retried.add_argument("--runner-dir", type=Path, required=True)
    _add_config_arguments(retried)
    rerequested = commands.add_parser("rerequest", help="組の版の変化だけの失敗を同じ担当に 1 回だけ依頼し直す")
    rerequested.add_argument("--review-dir", type=Path, required=True)
    rerequested.add_argument("--request", type=Path, required=True, help="PlanReviewRequest の JSON")
    rerequested.add_argument("--runner-dir", type=Path, required=True)
    _add_config_arguments(rerequested)
    submitted = commands.add_parser("submit", help="self のレビューの結果を検証して記録する")
    submitted.add_argument("--review-dir", type=Path, required=True)
    submitted.add_argument("--result", type=Path, required=True, help="ReviewResult の JSON")
    decided = commands.add_parser("decide", help="採否を検証して記録し、次工程を返す")
    decided.add_argument("--review-dir", type=Path, required=True)
    decided.add_argument("--decisions", type=Path, required=True, help="PlanDecisions の JSON")
    prepared = commands.add_parser("prepare-reconfirm", help="先行工程への影響と反映した組を記録する")
    prepared.add_argument("--review-dir", type=Path, required=True)
    prepared.add_argument("--decisions", type=Path, required=True)
    prepared.add_argument("--impact", type=Path, required=True)
    recorded = commands.add_parser("record-reconfirm", help="先行工程の builder check・再利用・見送りを記録する")
    recorded.add_argument("--review-dir", type=Path, required=True)
    recorded.add_argument("--stage", choices=review_spec.STAGES, required=True)
    recorded.add_argument("--record", type=Path, required=True)
    skipped = commands.add_parser("skip", help="レビューを完了できなかった理由と復旧の結果を記録する")
    skipped.add_argument("--repository", type=Path, required=True)
    skipped.add_argument("--record", type=Path, required=True, help="SkipRecord の JSON")
    progress = commands.add_parser("status", help="実装へ進めるかを Plan の記録から読む")
    for command in (skipped, progress):
        command.add_argument("--plan", type=Path, required=True)
        command.add_argument("--spec", type=Path, required=True)
    for command, help_text in (
        ("close", "runner の停止を確かめ、外部レビューの記録を閉じる"),
        ("explain", "記録を変更せず、今の失敗の分類と次の操作を返す"),
        ("cleanup", "runner の worktree の登録を外し、出力先を片付ける"),
    ):
        commands.add_parser(command, help=help_text).add_argument("--review-dir", type=Path, required=True)
    return root


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    request: review_spec.ReviewRequest | None = None
    try:
        if args.command == "check":
            payload = check(args.template.resolve(), args.plan_review)
            code = 0
        elif args.command == "review":
            config = load(args.template.resolve(), args.plan_review)
            request = read_request(args.request)
            payload = review(
                config,
                request,
                args.runner_dir.absolute() if args.runner_dir else None,
                assignment_change_reason=args.assignment_change_reason,
                continue_from=args.continue_from,
            )
            code = 0 if payload["state"] in {"self", "completed"} else 1
        elif args.command == "retry":
            payload = retry(
                load(args.template.resolve(), args.plan_review), args.review_dir.absolute(), args.runner_dir.absolute()
            )
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "rerequest":
            config = load(args.template.resolve(), args.plan_review)
            request = read_request(args.request)
            payload = rerequest(config, args.review_dir.absolute(), request, args.runner_dir.absolute())
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "submit":
            payload = submit(args.review_dir.absolute(), args.result)
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "decide":
            payload = decide(args.review_dir.absolute(), args.decisions)
            code = 1 if payload["next"] == "stop" else 0
        elif args.command == "prepare-reconfirm":
            payload = prepare_reconfirm(args.review_dir.absolute(), args.decisions, args.impact)
            code = 0
        elif args.command == "record-reconfirm":
            payload = record_reconfirm(args.review_dir.absolute(), args.stage, args.record)
            code = 0
        elif args.command == "skip":
            payload = skip(args.plan, args.spec, args.repository.absolute(), args.record)
            code = 0
        elif args.command == "status":
            payload = status(args.plan, args.spec)
            code = 0
        elif args.command == "close":
            payload = review_spec.close(args.review_dir.absolute(), PLAN_REVIEW)
            code = 0 if payload["state"] == "closed" else 1
        elif args.command == "explain":
            payload = explain(args.review_dir.absolute())
            code = 0
        elif args.command == "cleanup":
            payload = cleanup(args.review_dir.absolute())
            code = 1 if payload["retained"] else 0
        else:
            raise AssertionError(args.command)
    except review_spec.ReviewRejected as error:
        payload = {"status": "error", "reason": str(error), "rejection": error.rejection}
        if args.command == "retry":
            payload = _with_recorded_skip(payload, args.review_dir.absolute())
        print(json.dumps(payload, ensure_ascii=False))
        return 2
    except (
        CheckoutAuditError,
        ConfigError,
        ReviewInputError,
        RunnerError,
        OSError,
        subprocess.SubprocessError,
    ) as error:
        if args.command in {"review", "rerequest"} and isinstance(
            error, (CheckoutAuditError, ConfigError, ReviewInputError)
        ):
            source_dir = review_spec._cli_source_dir(args)
            payload = review_spec.admission_error_payload(PLAN_REVIEW, args.command, error, request, source_dir)
            if not isinstance(error, CheckoutAuditError):
                target_dir = error.target_dir if isinstance(error, review_spec.AdmissionRejected) else None
                if (recorded_dir := target_dir or source_dir) is not None:
                    payload = _with_recorded_skip(payload, recorded_dir)
                else:
                    # 設定の拒否が先でも、依頼を読めれば見送りの条件を検査する。
                    with suppress(*_RECORD_ERRORS):
                        payload = _with_request_skip(
                            payload, request if request is not None else read_request(args.request)
                        )
            print(json.dumps(payload, ensure_ascii=False))
            return 2
        if args.command == "skip":
            rejection = (
                error
                if isinstance(error, (CheckoutAuditError, ReviewInputError))
                else ReviewInputError(review_spec.failure_reason(error))
            )
            payload = review_spec.admission_error_payload(PLAN_REVIEW, "skip", rejection, None)
            print(json.dumps(payload, ensure_ascii=False))
            return 2
        reason = review_spec.failure_reason(error)
        extra: dict[str, object] = {}
        if isinstance(error, CheckoutAuditError):
            reason = "checkout_audit: registered checkouts cannot be audited before launch"
            extra["checkout_audit"] = [finding.model_dump(mode="json") for finding in error.findings]
        if args.command == "retry":
            rejected = review_spec._operation_rejection(
                PLAN_REVIEW, args.review_dir.absolute(), "retry", ReviewInputError(reason)
            )
            payload = {"status": "error", "reason": reason, **extra, "rejection": rejected.rejection}
            if not isinstance(error, CheckoutAuditError):
                payload = _with_recorded_skip(payload, args.review_dir.absolute())
            print(json.dumps(payload, ensure_ascii=False))
            return 2
        return review_spec._error(reason, **extra)
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
