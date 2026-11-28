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
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError, model_validator

if TYPE_CHECKING:
    from . import review_spec

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner import Config, ConfigError, RunnerError  # noqa: E402
from tools.agent_runner.adapters import Adapter, load_adapter  # noqa: E402
from tools.agent_runner.models import Assignment  # noqa: E402
from tools.agent_runner.workspace import CheckoutAuditError  # noqa: E402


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


def _completed_result(review_dir: Path) -> review_spec.ReviewResult:
    record = review_spec._result_record(review_dir)
    if record.get("state") != "completed":
        raise ReviewInputError("decisions need a completed review")
    try:
        result = review_spec.ReviewResult.model_validate(record.get("result"))
    except ValidationError as error:
        raise ReviewInputError(f"invalid result: {review_spec._fields(error)}") from None
    if result.status != "completed":
        raise ReviewInputError("decisions need a completed review")
    return result


def _reviewed_pair(review_dir: Path, reviewed_sha256: str) -> dict[str, str]:
    pair_bytes = review_spec._read_spec(review_dir / PLAN_REVIEW.copy_name)
    if review_spec._sha256(pair_bytes) != reviewed_sha256:
        raise ReviewInputError("pair.json does not match the review request")
    return json.loads(pair_bytes)


def _previous(ledger: Path, pair_text: str) -> dict[str, Any]:
    review_dir = review_spec._last_decided(ledger)
    result = _completed_result(review_dir)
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

    return review_spec.start(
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


def retry(
    config: Config,
    review_dir: Path,
    runner_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    return review_spec.retry_review(
        PLAN_REVIEW, config, review_dir, runner_dir, compose=_plan_composer, adapter_loader=adapter_loader
    )


def rerequest(
    config: Config,
    review_dir: Path,
    request: review_spec.ReviewRequest,
    runner_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    def admit(plan_path: Path, _assignment: Assignment, _reason: str | None) -> int:
        return review_spec.next_round(ledger_dir(plan_path), plan=True)

    return review_spec.rerequest_review(
        PLAN_REVIEW,
        config,
        review_dir,
        request,
        runner_dir,
        admit=admit,
        compose=_plan_composer(request),
        adapter_loader=adapter_loader,
    )


def submit(review_dir: Path, result_path: Path) -> dict[str, Any]:
    return review_spec.submit(review_dir, result_path, PLAN_REVIEW)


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


def decide(review_dir: Path, decisions_path: Path) -> dict[str, Any]:
    """反映後の Plan と Spec を読み、採否を記録して次工程を返す。"""
    stored = review_spec._request_of(review_dir)
    request = review_spec._stored_request(stored)
    if (
        request.paired_spec_path is None
        or review_dir.parent.resolve() != ledger_dir(Path(request.spec_path)).resolve()
    ):
        raise ReviewInputError("the review does not belong to this Plan ledger")
    result = _completed_result(review_dir)
    review_id, reviewed_sha256 = review_spec._expected(stored)
    if (result.review_id, result.spec_sha256) != (review_id, reviewed_sha256):
        raise ReviewInputError("the result does not match the review request")
    target, stopped, broken = _decision_target(review_dir)
    try:
        decisions = PlanDecisions.model_validate_json(decisions_path.read_bytes()).decisions
    except ValidationError as error:
        raise ReviewInputError(f"invalid decisions: {review_spec._fields(error)}") from None
    findings = {finding.id: finding for finding in result.findings}
    identifiers = [decision.id for decision in decisions]
    if len(identifiers) != len(set(identifiers)) or set(identifiers) != set(findings):
        raise ReviewInputError("decisions must cover every finding exactly once")

    reviewed = _reviewed_pair(review_dir, reviewed_sha256)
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
        "unreviewed_reflection": next_step == "implement" and bool(adopted),
    }
    review_spec._write_new(target, {**outcome, "decisions": decision_data, "decided_at": review_spec._now()})
    return {**outcome, **review_spec.redecision_guidance(next_step)}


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
        elif args.command == "close":
            payload = review_spec.close(args.review_dir.absolute(), PLAN_REVIEW)
            code = 0 if payload["state"] == "closed" else 1
        elif args.command == "explain":
            payload = review_spec.explain(args.review_dir.absolute(), PLAN_REVIEW)
            code = 0
        elif args.command == "cleanup":
            payload = cleanup(args.review_dir.absolute())
            code = 1 if payload["retained"] else 0
        else:
            raise AssertionError(args.command)
    except review_spec.ReviewRejected as error:
        return review_spec._error(str(error), rejection=error.rejection)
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
            print(
                json.dumps(
                    review_spec.admission_error_payload(
                        PLAN_REVIEW, args.command, error, request, review_spec._cli_source_dir(args)
                    ),
                    ensure_ascii=False,
                )
            )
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
            extra["rejection"] = rejected.rejection
        return review_spec._error(reason, **extra)
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
