"""issue-to-pr の設計を、--design-review で指定した担当にレビューさせる（Spec レビューより前に行う）。

check・review は --design-review で指定した担当だけを使い、設定だけでは担当を選ばない（設定の fallback は保つ）。
設計レビューは Spec と決定記録を保存した後、Spec レビュー・builder check・Plan の前に行う。
同じ Spec の Spec レビューの記録（<stem>.spec-review/）があれば始めない（その結果が古い版のものになるため）。
review は Spec の写しと依頼文を記録し、外部の担当なら runner で依頼して結果を検証・記録する。
rerequest は Spec 変更失敗を同じ依頼・担当・未使用・開始条件と照合し 1 回だけ依頼し直して rerequest_of を記録する。
self なら依頼文のパスを返し、submit がその結果を外部と同じ形・対応・版の検証を通して記録する。
decide は司令塔の採否と問いへの答えを検証して記録し、次工程（continue・stop）と再確認の要否（recheck）を返す。
changes_what_is_built が真の指摘や ask_user の指摘も、根拠を持って決められれば adopt できる。
stop を返すのは、decisions または answers に needs_judgment があるときだけである。
next が stop のレビューは、同じレビューのディレクトリに 1 回だけ決め直し
（redecision.json、needs_judgment 不可）を記録できる。
設計レビューは 1 回を基本とし、1 回目の実効の採否で recheck が真のときだけ 2 回目を行える
（失敗したレビューは数えない）。利用者が別の担当を指定した場合だけ、その理由を付けて担当を変えられる。
cleanup は runner を片付ける（診断が不足するか、失敗原因を分類できない試行があれば出力先を残す）。
記録は Spec の隣の <stem>.design-review/review-<k>/ に置き、消さない。
"""

from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner import Config, ConfigError, RunnerError  # noqa: E402
from tools.agent_runner.adapters import Adapter, load_adapter  # noqa: E402
from tools.agent_runner.models import Assignment  # noqa: E402
from tools.agent_runner.workspace import CheckoutAuditError  # noqa: E402


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic のモデルが前方参照を自分のモジュールで解決できるように、実行の前に登録する
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# 役割に依らない部分（依頼・runner の起動・結果の検査・記録・後片付け）は review_spec.py と同じ実装を使う
review_spec = _load_module("issue_review_design_review_spec", Path(__file__).with_name("review_spec.py"))

ReviewInputError = review_spec.ReviewInputError
ReviewRequest = review_spec.ReviewRequest


# --- 結果・採否の形 -----------------------------------------------------------------------------------------------


def _text(value: str) -> str:
    if not value.strip() or "\x00" in value:
        raise ValueError("must be nonblank text without NUL")
    return value


Text = Annotated[str, AfterValidator(_text)]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Concern(_Strict):
    id: Identifier
    decision_ref: Text
    problem: Text
    evidence: Text
    alternative: Text
    tradeoffs: Text
    impact: Text
    recommendation: Literal["keep", "change", "ask_user"]
    severity: Literal["blocking", "worth_considering"]


class DesignReviewResult(_Strict):
    """担当が返す JSON。incomplete は未完了（レビュー失敗）で、sound として扱わない。"""

    review_id: str
    spec_sha256: str
    status: Literal["completed", "incomplete"]
    verdict: Literal["sound", "concerns", "wrong_approach"]
    assessment: Text
    concerns: list[Concern]
    questions_for_user: list[Text]
    incomplete: list[Text]

    @model_validator(mode="after")
    def _consistent(self) -> DesignReviewResult:
        identifiers = [concern.id for concern in self.concerns]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("concern ids must be unique")
        if (self.status == "completed") == bool(self.incomplete):
            raise ValueError("incomplete must be empty exactly when status is completed")
        if self.status == "completed" and (self.verdict == "sound") != (
            not self.concerns and not self.questions_for_user
        ):
            raise ValueError("verdict is sound exactly when there are no concerns and no questions")
        return self


class DesignDecision(_Strict):
    id: Identifier
    decision: Literal["adopt", "reject", "needs_judgment"]
    changes_what_is_built: bool
    reason: Text
    reflected_in: Text | None

    @model_validator(mode="after")
    def _consistent(self) -> DesignDecision:
        if self.decision == "adopt" and self.reflected_in is None:
            raise ValueError("an adopted concern needs reflected_in")
        return self


class QuestionAnswer(_Strict):
    question: Annotated[int, Field(ge=1)]
    decision: Literal["answered", "needs_judgment"]
    answer: Text | None
    reason: Text
    reflected_in: Text | None

    @model_validator(mode="after")
    def _consistent(self) -> QuestionAnswer:
        if self.decision == "answered" and self.answer is None:
            raise ValueError("an answered question needs answer")
        if self.decision == "needs_judgment" and self.answer is not None:
            raise ValueError("needs_judgment must leave answer null")
        return self


class DesignDecisions(_Strict):
    decisions: list[DesignDecision]
    answers: list[QuestionAnswer] = Field(default_factory=list[QuestionAnswer])


DESIGN_REVIEW = review_spec.Kind(
    role=review_spec.DESIGN_REVIEW_ROLE,
    suffix=review_spec.DESIGN_REVIEW_SUFFIX,
    result=DesignReviewResult,
    counted="concerns",
    scalars=("verdict",),
    text_response=True,
)


def load(template: Path, agent: str) -> Config:
    loaded: Config = review_spec.load(template, agent, DESIGN_REVIEW)
    return loaded


def check(template: Path, agent: str) -> dict[str, Any]:
    payload: dict[str, Any] = review_spec.check(template, agent, DESIGN_REVIEW)
    return payload


def ledger_dir(spec_path: Path) -> Path:
    path: Path = review_spec.ledger_dir(spec_path, DESIGN_REVIEW)
    return path


# --- 依頼文 -------------------------------------------------------------------------------------------------------

RESULT_SHAPE = json.dumps(
    {
        "review_id": "<the review_id below>",
        "spec_sha256": "<the spec_sha256 below>",
        "status": "completed | incomplete",
        "verdict": "sound | concerns | wrong_approach",
        "assessment": "<overall assessment of the design>",
        "concerns": [
            {
                "id": "D1",
                "decision_ref": "<decision-record item: identifier or heading>",
                "problem": "<problem>",
                "evidence": "<evidence: Issue text, repository file:line, or Spec text>",
                "alternative": "<the better alternative>",
                "tradeoffs": "<trade-offs between the current design and the alternative>",
                "impact": "<effect on scope, acceptance criteria and user-visible behavior>",
                "recommendation": "keep | change | ask_user",
                "severity": "blocking | worth_considering",
            }
        ],
        "questions_for_user": ["<question only the user can answer>"],
        "incomplete": ["<why you could not finish>"],
    },
    ensure_ascii=False,
)


def compose_prompt(
    request: Any,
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
        "You are reviewing the design chosen in a Spec before an implementation plan is written from it. You will "
        "not be able to talk to the person who wrote it. Do not modify any file, do not start other agents or "
        "subagents, and do not write to GitHub.",
        "",
        review_spec.implement.shell_command_rules("read_only"),
        "",
        "The Spec is NOT in this worktree: its full text is between the BEGIN/END lines below. Its path is only a "
        "record of where it is kept. The worktree is the target repository at the revision below; read it to check "
        "what the Spec says about the existing code and rules. The Spec contains a decision record (chosen option, "
        "alternatives considered, reasons); check the design against it.",
        "",
        "Judge whether the design is right for the problem in the Issue and whether a better alternative exists. "
        "Look at:",
        "- fit to the problem: does the design solve what the Issue asks",
        "- comparison of alternatives: is there an alternative that is clearly better, and were the rejected "
        "alternatives dismissed for sound reasons",
        "- fit to the existing structure of the repository",
        "- scope: is it larger or smaller than the Issue needs",
        "- risk and reversibility: what is hard to undo, what breaks existing users",
        "- sufficiency of the evidence behind the decisions",
        "- simplicity of the implementation the design leads to; the purpose is to make implementation mistakes and "
        "regressions in later fixes less likely: does the design add state, branches, abstractions or a mechanism of "
        "its own that the requirements do not need; does it keep the same decision or the same information in more "
        "than one place, where the copies can disagree or a fix can miss one; could reusing an existing function, "
        "removing or merging steps, or deciding in one place meet the same requirements",
        "- design causes of repeated fixes; the purpose is to avoid a review-and-fix loop that does not converge "
        "because the design is wrong: does the design make requirements, acceptance criteria or the defended scope "
        "(the cases it guards against and the cases it leaves out) incompatible, so that fixing one breaks another; "
        "is the definition of one decision or the responsibility for it spread over several places, so that a fix in "
        "one place makes it disagree with another; does the design depend on telling apart conditions that the input "
        "and information actually available cannot distinguish, so that it holds only by adding one exception after "
        "another",
        "",
        "Report a concern only when an alternative is substantially better, or when the current design cannot meet "
        "the requirements. Do not report design taste, wording, or details the Spec explicitly leaves to the "
        "builder. Defects such as missing requirements, contradictions and missing acceptance criteria belong to a "
        "later Spec review; do not report them unless they come from the design itself.",
        "The simplicity and repeated-fix points are judged by the same rule; having them on the list is not a "
        "reason to ask for a change. Report such a concern only when concrete evidence shows the cause, for example "
        "facts you can check in the Issue, the Spec, the code, rules or documents of the repository, or the context "
        "from the caller: say in problem and evidence which complexity or design cause leads to which defect or "
        "repeated fix, and in alternative why the simpler or changed design avoids it. When you find such a cause of "
        "repeated fixes, compare a simpler or changed design that still meets the Issue, not only a design that keeps "
        "adding branches or exceptions. Do not treat fewer lines or avoiding abstraction as a goal, and do not use "
        "simplicity as a reason to drop a requirement, a safety property or an existing guard. Do not report a worry "
        "about the future that has no such evidence, and do not ask the design to cover every unknown input or state "
        "or to guarantee that fixes converge.",
        "",
        "severity: blocking = the current design cannot meet the requirements of the Issue; worth_considering = a "
        "substantially better alternative exists.",
        "recommendation: keep = keep the current design; change = switch to the alternative; ask_user = the user "
        "should decide.",
        "questions_for_user: only questions that only the user can answer and whose answer changes what is built. "
        "Otherwise leave it empty.",
        "verdict: sound = nothing to report (concerns and questions_for_user are empty); concerns = there are "
        "concerns or questions; wrong_approach = the approach itself is wrong; report why as at least one concern "
        "(usually blocking) or question. concerns and wrong_approach are valid only with at least one concern or "
        "question.",
        "",
        'If you could not finish (missing context, unreadable input), return "status": "incomplete" with the '
        'reasons in "incomplete"; never return "sound" for an unfinished review. If you finished, return '
        '"status": "completed" and an empty "incomplete".',
        "",
        "Return exactly one JSON object with exactly these keys (write assessment, problem, evidence, alternative, "
        "tradeoffs, impact and questions_for_user in Japanese):",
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
            f"This is round {round_}: a design recheck after the caller applied its decisions on the previous review. "
            "Report only problems that remain or that the changes introduced. Report a concern that was rejected "
            "with a reason again only when that reason is wrong.",
            f"Previous verdict: {previous['verdict']}",
            "Previous concerns and decisions:",
            json.dumps(previous["decisions"], ensure_ascii=False),
            "Previous questions_for_user and answers:",
            json.dumps(previous["answers"], ensure_ascii=False),
            "Changes from the previously reviewed version to this version (unified diff):",
            previous["diff"],
        ]
    lines += ["", begin, spec_text, end]
    return "\n".join(lines)


# --- review・submit -----------------------------------------------------------------------------------------------


def _last_decided(ledger: Path) -> tuple[Path, dict[str, Any]]:
    """実効の採否を記録した最後のレビューと、その採否を返す。無ければ ReviewInputError。"""
    for review_dir in reversed(review_spec._reviews(ledger)):
        decisions = review_spec.effective_decisions(review_dir)
        if decisions is not None:
            return review_dir, decisions
    raise ReviewInputError("a design recheck needs a decided previous review")


def _previous(ledger: Path, spec_bytes: bytes) -> dict[str, Any]:
    """2 回目の再確認に渡す、1 回目の判定・指摘と実効の採否・問いと答え・Spec の差分。"""
    review_dir, decisions_record = _last_decided(ledger)
    review_path = review_dir / "review.json"
    if not review_path.is_file():
        raise ReviewInputError("the previous review has no result")
    record: dict[str, Any] = review_spec._read(review_path)
    if record.get("state") != "completed" or record.get("result") is None:
        raise ReviewInputError("the previous review has no completed result")
    result = DesignReviewResult.model_validate(record["result"])
    decided: dict[str, Any] = {item["id"]: item for item in decisions_record["decisions"]}
    answered: dict[int, Any] = {item["question"]: item for item in decisions_record.get("answers", [])}
    concerns = [concern.model_dump(mode="json") for concern in result.concerns]
    reviewed = (review_dir / "spec.md").read_bytes().decode("utf-8")
    diff = difflib.unified_diff(
        reviewed.splitlines(keepends=True),
        spec_bytes.decode("utf-8").splitlines(keepends=True),
        fromfile="previously reviewed",
        tofile="current",
    )
    return {
        "verdict": result.verdict,
        "decisions": [{"concern": concern, "decision": decided[concern["id"]]} for concern in concerns],
        "answers": [
            {"question": index, "question_text": text, "answer": answered.get(index)}
            for index, text in enumerate(result.questions_for_user, start=1)
        ],
        "diff": "".join(diff),
    }


def _design_composer(request: Any) -> Callable[[str, int, str, str], str]:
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


def review(
    config: Config,
    request: Any,
    runner_dir: Path | None,
    *,
    assignment_change_reason: str | None = None,
    continue_from: Path | None = None,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    """設計レビューを始める。再確認が要るときだけ 2 回目を行う。"""

    def admit(_spec_path: Path, assignment: Assignment) -> tuple[int, dict[str, Any] | None]:
        admitted: tuple[int, dict[str, Any] | None] = review_spec._review_admission(
            DESIGN_REVIEW, request, assignment, assignment_change_reason
        )
        return admitted

    def resubmit_of(assignment: Assignment, round_: int) -> Path | None:
        source: Path | None = review_spec._resubmit_source(DESIGN_REVIEW, request, assignment, round_=round_)
        return source

    summary: dict[str, Any] = review_spec.start(
        DESIGN_REVIEW,
        config,
        request,
        runner_dir,
        admit=admit,
        compose=_design_composer(request),
        resubmit_of=resubmit_of,
        continue_from=continue_from,
        adapter_loader=adapter_loader,
    )
    return summary


def reconfirm(
    config: Config,
    plan_dir: Path,
    runner_dir: Path | None,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    payload: dict[str, Any] = review_spec.reconfirm(
        config, plan_dir, runner_dir, kind=DESIGN_REVIEW, shape=RESULT_SHAPE, adapter_loader=adapter_loader
    )
    return payload


def retry(
    config: Config,
    review_dir: Path,
    runner_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    recovered: dict[str, Any] | None = review_spec.recover_reconfirm(
        DESIGN_REVIEW, RESULT_SHAPE, config, review_dir, runner_dir, adapter_loader
    )
    if recovered is not None:
        return recovered
    summary: dict[str, Any] = review_spec.retry_review(
        DESIGN_REVIEW,
        config,
        review_dir,
        runner_dir,
        compose=_design_composer,
        admit_extra=review_spec._require_before_spec_review,
        adapter_loader=adapter_loader,
    )
    return summary


def rerequest(
    config: Config,
    review_dir: Path,
    request: Any,
    runner_dir: Path,
    *,
    adapter_loader: Callable[[str], Adapter] = load_adapter,
) -> dict[str, Any]:
    """レビュー中の Spec 変更だけで失敗した外部設計レビューを、同じ依頼・担当で 1 回だけ依頼し直す。"""

    def admit(spec_path: Path, assignment: Assignment, reason: str | None) -> int:
        round_, _ = review_spec._admit_design(spec_path, assignment, reason)
        return round_

    recovered: dict[str, Any] | None = review_spec.recover_reconfirm(
        DESIGN_REVIEW, RESULT_SHAPE, config, review_dir, runner_dir, adapter_loader, rerequest=request
    )
    if recovered is not None:
        return recovered
    summary: dict[str, Any] = review_spec.rerequest_review(
        DESIGN_REVIEW,
        config,
        review_dir,
        request,
        runner_dir,
        admit=admit,
        compose=_design_composer(request),
        adapter_loader=adapter_loader,
    )
    return summary


def submit(review_dir: Path, result_path: Path) -> dict[str, Any]:
    summary: dict[str, Any] = review_spec.submit(review_dir, result_path, DESIGN_REVIEW)
    return summary


# --- decide・cleanup ----------------------------------------------------------------------------------------------


def needs_recheck(
    result: DesignReviewResult,
    decisions: list[DesignDecision],
    answers: list[QuestionAnswer],
) -> bool:
    """1 回目の設計レビューで next が continue のとき、再確認が要るかを返す。"""
    concerns = {concern.id: concern for concern in result.concerns}
    adopted = [decision for decision in decisions if decision.decision == "adopt"]
    if any(concerns[decision.id].severity == "blocking" for decision in adopted):
        return True
    if any(decision.changes_what_is_built for decision in adopted):
        return True
    if result.verdict == "wrong_approach" and (
        bool(adopted) or any(answer.decision == "answered" and answer.reflected_in is not None for answer in answers)
    ):
        return True
    return False


def decide(review_dir: Path, decisions_path: Path) -> dict[str, Any]:
    """司令塔の採否と問いへの答えを検証して記録し、次工程（continue・stop）を返す。拒否のときは何も記録しない。

    採用した指摘や問いへの答えを Spec に反映した後（決定記録の設計レビューの節を書くならそれも済ませた後）に呼ぶ。
    この時点の Spec を反映後の版として記録する。next が stop のレビューは、同じディレクトリに
    1 回だけ決め直し（redecision.json、needs_judgment 不可、reflected.md は書かない）を記録できる。
    """
    with review_spec.reconfirm_attempt(DESIGN_REVIEW, review_dir):
        return _decide(review_dir, decisions_path)


def _decide(review_dir: Path, decisions_path: Path) -> dict[str, Any]:
    request = review_spec._request_of(review_dir)
    review_path = review_dir / "review.json"
    if not review_path.is_file() or review_spec._read(review_path)["state"] != "completed":
        raise ReviewInputError("decisions need a completed review")
    target = review_spec.decision_target(review_dir)
    is_redecision = target.name == "redecision.json"
    try:
        parsed = DesignDecisions.model_validate_json(decisions_path.read_bytes())
    except ValidationError as error:
        raise ReviewInputError(f"invalid decisions: {review_spec._fields(error)}") from None
    decisions = parsed.decisions
    answers = parsed.answers
    result = DesignReviewResult.model_validate(review_spec._read(review_path)["result"])
    concerns = {concern.id: concern for concern in result.concerns}
    identifiers = [decision.id for decision in decisions]
    if len(identifiers) != len(set(identifiers)) or set(identifiers) != set(concerns):
        raise ReviewInputError("decisions must cover every concern exactly once")
    question_positions = [answer.question for answer in answers]
    expected_questions = set(range(1, len(result.questions_for_user) + 1))
    if len(question_positions) != len(set(question_positions)) or set(question_positions) != expected_questions:
        raise ReviewInputError("answers must cover every question_for_user exactly once")
    current: bytes = review_spec._read_spec(Path(request["request"]["spec_path"]))
    reflected_sha256: str = review_spec._sha256(current)
    adopted = [decision.id for decision in decisions if decision.decision == "adopt"]
    reflected_answers = [
        answer.question for answer in answers if answer.decision == "answered" and answer.reflected_in is not None
    ]
    if (adopted or reflected_answers) and reflected_sha256 == request["spec_sha256"]:
        raise ReviewInputError("adopted concerns or reflected answers are not reflected in the Spec")
    stopped = review_spec.stopped_decisions(review_dir) if is_redecision else None
    review_spec.check_redecision_reflection(
        {
            "decisions": [decision.model_dump(mode="json") for decision in decisions],
            "answers": [answer.model_dump(mode="json") for answer in answers],
        },
        stopped,
        reflected_sha256,
    )
    judgment = [decision.id for decision in decisions if decision.decision == "needs_judgment"]
    judgment_questions = [answer.question for answer in answers if answer.decision == "needs_judgment"]
    if is_redecision and (judgment or judgment_questions):
        raise ReviewInputError("redecision cannot leave any concern or question as needs_judgment")
    reasons: list[str] = []
    if judgment:
        reasons.append(f"needs_judgment: {', '.join(judgment)}")
    if judgment_questions:
        reasons.append(f"needs_judgment_questions: {', '.join(str(position) for position in judgment_questions)}")
    next_step = "stop" if reasons else "continue"
    recheck = (
        next_step == "continue"
        and "plan_review_dir" not in request
        and request["round"] == 1
        and needs_recheck(result, decisions, answers)
    )
    if not is_redecision:
        (review_dir / "reflected.md").write_bytes(current)
    review_spec._write_new(
        target,
        {
            "decisions": [decision.model_dump(mode="json") for decision in decisions],
            "answers": [answer.model_dump(mode="json") for answer in answers],
            "reviewed_spec_sha256": request["spec_sha256"],
            "reflected_spec_sha256": reflected_sha256,
            "decided_at": review_spec._now(),
            "next": next_step,
            "reasons": reasons,
            "recheck": recheck,
        },
    )
    return {
        "next": next_step,
        "reasons": reasons,
        "recheck": recheck,
        "redecision": is_redecision,
        "review_dir": str(review_dir),
        "reviewed_spec_sha256": request["spec_sha256"],
        "reflected_spec_sha256": reflected_sha256,
        **review_spec.redecision_guidance(next_step),
    }


def cleanup(review_dir: Path) -> dict[str, Any]:
    payload: dict[str, Any] = review_spec.cleanup(review_dir)
    return payload


# --- CLI ----------------------------------------------------------------------------------------------------------


def _add_config_arguments(parser: argparse.ArgumentParser) -> None:
    """check と review が同じ定義で受け付ける設定の引数。"""
    parser.add_argument(
        "--design-review",
        metavar="AGENT",
        required=True,
        help="その run の設計レビューの担当（agent-runner の agent 名か self）。設定だけでは担当を選ばない",
    )
    parser.add_argument("--template", type=Path, default=review_spec.implement.DEFAULT_TEMPLATE)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="review_design.py", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    _add_config_arguments(commands.add_parser("check", help="設定だけを検査する（worktree・runner に触れない）"))
    launch = commands.add_parser("review", help="設計のレビューを記録し、外部の担当なら runner で依頼する")
    launch.add_argument("--request", type=Path, required=True, help="ReviewRequest の JSON")
    launch.add_argument("--runner-dir", type=Path, help="runner の出力先（外部の担当のとき。存在しないパス）")
    launch.add_argument("--assignment-change-reason", help="再確認で利用者が別の担当を指定した理由")
    launch.add_argument("--continue-from", type=Path, help="context に補足を足して再依頼する元のレビュー記録")
    _add_config_arguments(launch)
    reconfirmed = commands.add_parser("reconfirm", help="Plan の指摘を反映した Spec を同じ担当に再確認する")
    reconfirmed.add_argument("--plan-review-dir", type=Path, required=True)
    reconfirmed.add_argument("--runner-dir", type=Path)
    _add_config_arguments(reconfirmed)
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
    submitted = commands.add_parser("submit", help="self のレビューの結果を検証して記録する")
    submitted.add_argument("--review-dir", type=Path, required=True)
    submitted.add_argument("--result", type=Path, required=True, help="DesignReviewResult の JSON")
    decided = commands.add_parser("decide", help="採否を検証して記録し、次工程を返す")
    decided.add_argument("--review-dir", type=Path, required=True)
    decided.add_argument("--decisions", type=Path, required=True, help="DesignDecisions の JSON")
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


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    request: Any = None
    try:
        if args.command == "check":
            payload = check(args.template.resolve(), args.design_review)
            code = 0
        elif args.command == "reconfirm":
            config = load(args.template.resolve(), args.design_review)
            payload = reconfirm(
                config, args.plan_review_dir.absolute(), args.runner_dir.absolute() if args.runner_dir else None
            )
            code = 0 if payload["state"] in {"self", "completed"} else 1
        elif args.command == "review":
            runner_dir = args.runner_dir.absolute() if args.runner_dir else None
            config = load(args.template.resolve(), args.design_review)
            request = review_spec.read_request(args.request)
            payload = review(
                config,
                request,
                runner_dir,
                assignment_change_reason=args.assignment_change_reason,
                continue_from=args.continue_from,
            )
            code = 0 if payload["state"] in {"self", "completed"} else 1
        elif args.command == "retry":
            payload = retry(
                load(args.template.resolve(), args.design_review),
                args.review_dir.absolute(),
                args.runner_dir.absolute(),
            )
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "rerequest":
            config = load(args.template.resolve(), args.design_review)
            request = review_spec.read_request(args.request)
            payload = rerequest(config, args.review_dir.absolute(), request, args.runner_dir.absolute())
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "submit":
            payload = submit(args.review_dir.absolute(), args.result)
            code = 0 if payload["state"] == "completed" else 1
        elif args.command == "decide":
            payload = decide(args.review_dir.absolute(), args.decisions)
            code = 1 if payload["next"] == "stop" else 0
        elif args.command == "close":
            payload = review_spec.close(args.review_dir.absolute(), DESIGN_REVIEW)
            code = 0 if payload["state"] == "closed" else 1
        elif args.command == "explain":
            payload = review_spec.explain(args.review_dir.absolute(), DESIGN_REVIEW)
            code = 0
        else:
            payload = cleanup(args.review_dir.absolute())
            code = 1 if payload["retained"] else 0
    except review_spec.ReviewRejected as error:
        return int(review_spec._error(str(error), rejection=error.rejection))
    except CheckoutAuditError as error:
        if args.command in {"review", "rerequest"}:
            return int(
                review_spec._admission_error(
                    DESIGN_REVIEW, args.command, error, request, review_spec._cli_source_dir(args)
                )
            )
        reason = "checkout_audit: registered checkouts cannot be audited before launch"
        extra: dict[str, object] = {"checkout_audit": [finding.model_dump(mode="json") for finding in error.findings]}
        if args.command == "retry":
            extra["rejection"] = review_spec._operation_rejection(
                DESIGN_REVIEW, args.review_dir.absolute(), "retry", ReviewInputError(reason)
            ).rejection
        return int(review_spec._error(reason, **extra))
    except (ConfigError, ReviewInputError, RunnerError, OSError, subprocess.SubprocessError) as error:
        if args.command in {"review", "rerequest"} and isinstance(error, (ReviewInputError, ConfigError)):
            return int(
                review_spec._admission_error(
                    DESIGN_REVIEW, args.command, error, request, review_spec._cli_source_dir(args)
                )
            )
        if args.command == "retry":
            rejected = review_spec._operation_rejection(DESIGN_REVIEW, args.review_dir.absolute(), "retry", error)
            return int(review_spec._error(str(rejected), rejection=rejected.rejection))
        return int(review_spec._error(review_spec.failure_reason(error)))
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
