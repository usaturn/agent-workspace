import math

import pytest

from tools.review_triage.models import (
    ClientError,
    ClientOutcome,
    ErrorKind,
    FindingStatus,
    Marker,
    Proposal,
    ReportStatus,
    ReviewBatch,
    ReviewFile,
    ReviewFinding,
    Severity,
    SystemOneResponse,
    Thresholds,
    TriageDecision,
    TriageReport,
    finding_key,
)
from tools.review_triage.policy import EscalationCode, triage
from tools.review_triage.questions import applies_question_id, proposal_question_id, same_question_id

TARGET = "fdfc294f57fb773d9024d041d834e7ede1c7cd78"
OTHER_HEAD = "4f5ac57f0b22"
MODEL = "jev-latest"
RESPONDED = "jev-1.13.0"
REVIEW_DIR = "reviews/#999-feature-example"
THRESHOLDS = Thresholds(model_id=MODEL)
# 既定値より厳しい閾値。既定値で読むと、各閾値のすぐ内側の回答が助言に通る
CUSTOM = Thresholds(model_id=MODEL, choice_min_confidence=0.97, noul_yes_min=0.99, noul_no_max=0.01)
GENERATED_AT = "2026-09-26T00:00:00Z"


def _finding(
    model_name: str = "alpha",
    code: str = "H-1",
    *,
    severity: Severity = Severity.LOW,
    status: FindingStatus = FindingStatus.ACTIVE,
    marker: Marker = Marker.NONE,
    reviewed_head: str | None = TARGET[:12],
    detected_head: str | None = TARGET[:12],
    evidence: str | None = "根拠の抜粋",
) -> ReviewFinding:
    finding_id = f"{model_name}/{status.value}/{code}"
    return ReviewFinding(
        finding_id=finding_id,
        finding_key=finding_key("usaturn/maatlog-poc", REVIEW_DIR, finding_id),
        repository="usaturn/maatlog-poc",
        review_dir=REVIEW_DIR,
        source_file=f"{model_name}.md",
        model_name=model_name,
        line_start=10,
        line_end=16,
        reviewed_head=reviewed_head,
        detected_head=detected_head,
        severity=severity,
        status=status,
        code=code,
        title=f"{code} の見出し",
        marker=marker,
        body=f"### {code}: 見出し",
        location="tools/example.py:10",
        content="内容",
        evidence=evidence,
        recommendation="推奨対応",
    )


def _batch(*findings: ReviewFinding) -> ReviewBatch:
    files = {finding.source_file: finding.model_name for finding in findings}
    return ReviewBatch(
        repository="usaturn/maatlog-poc",
        review_dir=REVIEW_DIR,
        reviewed_head=TARGET,
        files=tuple(ReviewFile(source_file=name, model_name=model) for name, model in sorted(files.items())),
        findings=findings,
    )


def _noul(value: float) -> dict[str, object]:
    return {"type": "noul", "noul": value}


def _choice(choice: str, confidence: float) -> dict[str, object]:
    return {"type": "choice", "choice": choice, "confidence": confidence}


def _response(answers: dict[str, dict[str, object]]) -> SystemOneResponse:
    return SystemOneResponse.model_validate(
        {"model": RESPONDED, "answers": answers, "usage": {"input_tokens": 10, "output_tokens": 0}}
    )


def _finding_outcome(
    finding: ReviewFinding,
    *,
    applies: float = 1.0,
    proposal: str = "fix_now",
    confidence: float = 1.0,
    answers: dict[str, dict[str, object]] | None = None,
) -> ClientOutcome:
    key = finding.finding_key
    if answers is None:
        answers = {applies_question_id(key): _noul(applies), proposal_question_id(key): _choice(proposal, confidence)}
    return ClientOutcome(
        ok=True,
        response=_response(answers),
        model_requested=MODEL,
        request_sha256="1" * 64,
        purpose="finding",
        finding_ids=(finding.finding_id,),
        calls_made=1,
    )


def _pair_outcome(first: ReviewFinding, second: ReviewFinding, noul: float) -> ClientOutcome:
    return ClientOutcome(
        ok=True,
        response=_response({same_question_id(first.finding_key, second.finding_key): _noul(noul)}),
        model_requested=MODEL,
        request_sha256="2" * 64,
        purpose="pair",
        finding_ids=(first.finding_id, second.finding_id),
        calls_made=1,
    )


def _failed(finding: ReviewFinding, kind: ErrorKind) -> ClientOutcome:
    return ClientOutcome(
        ok=False,
        error=ClientError(kind=kind, message="sanitized reason", retryable=False),
        model_requested=MODEL,
        request_sha256="3" * 64,
        purpose="finding",
        finding_ids=(finding.finding_id,),
        calls_made=0,
    )


def _run(batch: ReviewBatch, outcomes: list[ClientOutcome], thresholds: Thresholds = THRESHOLDS) -> TriageReport:
    return triage(batch, outcomes, thresholds=thresholds, generated_at=GENERATED_AT)


def _decision(report: TriageReport, finding: ReviewFinding) -> TriageDecision:
    matches = [decision for decision in report.decisions if decision.finding_id == finding.finding_id]
    assert len(matches) == 1
    return matches[0]


def _codes(decision: TriageDecision) -> list[str]:
    return [reason.split(":", 1)[0] for reason in decision.escalation_reasons]


def _escalated(finding: ReviewFinding, outcome: ClientOutcome, thresholds: Thresholds = THRESHOLDS) -> list[str]:
    """1 指摘の回答を判定し、人間確認に回ったことを確かめて理由コードを返す。"""
    decision = _decision(_run(_batch(finding), [outcome], thresholds), finding)
    assert decision.proposal is Proposal.HUMAN_REVIEW
    return _codes(decision)


# --- 閾値 -----------------------------------------------------------------------


def test_choice_confidence_below_the_threshold_is_escalated() -> None:
    finding = _finding()
    outcome = _finding_outcome(finding, confidence=math.nextafter(CUSTOM.choice_min_confidence, 0.0))
    assert _escalated(finding, outcome, CUSTOM) == [EscalationCode.PROPOSAL_LOW_CONFIDENCE]


@pytest.mark.parametrize(
    ("applies", "proposal", "code"),
    [
        (math.nextafter(CUSTOM.noul_yes_min, 0.0), "fix_now", EscalationCode.APPLIES_UNCERTAIN),
        (math.nextafter(CUSTOM.noul_no_max, 1.0), "reject", EscalationCode.APPLIES_UNCERTAIN),
        (1.0, "reject", EscalationCode.APPLIES_PROPOSAL_CONFLICT),
        (0.0, "separate_issue", EscalationCode.APPLIES_PROPOSAL_CONFLICT),
    ],
    ids=["below-yes", "above-no", "yes-reject", "no-separate-issue"],
)
def test_noul_is_read_with_separate_yes_and_no_thresholds(applies: float, proposal: str, code: str) -> None:
    finding = _finding()
    assert _escalated(finding, _finding_outcome(finding, applies=applies, proposal=proposal), CUSTOM) == [code]


# --- 使えない回答・重複した回答 -------------------------------------------------


@pytest.mark.parametrize(
    ("applies", "code"),
    [(None, EscalationCode.ANSWER_MISSING), (_choice("fix_now", 1.0), EscalationCode.ANSWER_TYPE_MISMATCH)],
    ids=["missing", "wrong-type"],
)
def test_finding_without_an_applies_answer_is_escalated(applies: dict[str, object] | None, code: str) -> None:
    # 回答が無い分岐と型が違う分岐は別の条件。どちらを外しても proposal の回答だけで助言に通る
    finding = _finding()
    answers = {proposal_question_id(finding.finding_key): _choice("fix_now", 1.0)}
    if applies is not None:
        answers[applies_question_id(finding.finding_key)] = applies
    assert _escalated(finding, _finding_outcome(finding, answers=answers)) == [code]


def test_duplicate_outcomes_for_one_finding_are_not_used() -> None:
    finding = _finding()
    outcomes = [_finding_outcome(finding), _finding_outcome(finding, applies=0.0, proposal="reject")]
    decision = _decision(_run(_batch(finding), outcomes), finding)
    assert decision.proposal is Proposal.HUMAN_REVIEW
    assert _codes(decision) == [EscalationCode.DUPLICATE_OUTCOME]


# --- 障害・未校正 ---------------------------------------------------------------


def test_fallback_returns_every_finding_to_human_review() -> None:
    sent, failed = _finding("alpha"), _finding("beta")
    resolved = _finding("gamma", status=FindingStatus.RESOLVED)
    unverified = _finding("delta", status=FindingStatus.UNVERIFIED)
    batch = _batch(sent, failed, resolved, unverified)
    assert _run(batch, [_finding_outcome(sent), _finding_outcome(failed)]).status is ReportStatus.ADVISORY
    # fallback の理由は client の失敗と、送らなかったこと（dry-run・許可した state が無い live）の 2 つ
    client_failure = _run(batch, [_finding_outcome(sent), _failed(failed, ErrorKind.TIMEOUT)])
    nothing_sent = _run(batch, [])
    for report in (client_failure, nothing_sent):
        assert report.status is ReportStatus.FALLBACK
        # decided 以外の指摘は、回答の有無・失敗にかかわらず判断一覧に残る。欠けても終了コードは 0 のまま
        assert [decision.finding_id for decision in report.decisions] == [
            finding.finding_id for finding in batch.findings
        ]
        assert all(decision.proposal is Proposal.HUMAN_REVIEW for decision in report.decisions)


def test_uncalibrated_thresholds_return_every_finding_to_human_review() -> None:
    # 閾値の model を実応答の model にそろえる。request の model で照合しないと助言に通る
    finding = _finding()
    batch, outcomes = _batch(finding), [_finding_outcome(finding)]
    assert _run(batch, outcomes, Thresholds(model_id=MODEL)).status is ReportStatus.ADVISORY
    report = _run(batch, outcomes, Thresholds(model_id=RESPONDED))
    assert report.status is ReportStatus.UNCALIBRATED
    assert _decision(report, finding).proposal is Proposal.HUMAN_REVIEW


# --- 構造検査（HEAD・根拠・マーカー・状態）--------------------------------------


@pytest.mark.parametrize(
    ("reviewed_head", "detected_head", "code"),
    [(OTHER_HEAD, TARGET[:12], EscalationCode.HEAD_MISMATCH), (None, None, EscalationCode.HEAD_UNKNOWN)],
    ids=["reviewed-elsewhere", "unknown"],
)
def test_head_is_compared_with_the_target(reviewed_head: str | None, detected_head: str | None, code: str) -> None:
    finding = _finding(reviewed_head=reviewed_head, detected_head=detected_head)
    assert _escalated(finding, _finding_outcome(finding)) == [code]


def test_finding_without_evidence_is_escalated() -> None:
    finding = _finding(evidence=None)
    assert _escalated(finding, _finding_outcome(finding)) == [EscalationCode.INSUFFICIENT_EVIDENCE]


def test_design_judgment_marker_is_always_escalated() -> None:
    finding = _finding(marker=Marker.DESIGN_JUDGMENT)
    assert _escalated(finding, _finding_outcome(finding)) == [EscalationCode.DESIGN_JUDGMENT_MARKER]


def test_verified_finding_is_not_rejected_by_the_model() -> None:
    finding = _finding(marker=Marker.VERIFIED)
    outcome = _finding_outcome(finding, applies=0.0, proposal="reject")
    assert _escalated(finding, outcome) == [EscalationCode.VERIFIED_FINDING_REJECTED]


def test_pending_finding_is_kept_but_not_triaged() -> None:
    finding = _finding(status=FindingStatus.PENDING)
    assert _escalated(finding, _finding_outcome(finding)) == [EscalationCode.STATUS_PENDING]


# --- severity 保護 --------------------------------------------------------------


@pytest.mark.parametrize(
    ("severity", "applies", "proposal"),
    [(Severity.CRITICAL, 0.0, "reject"), (Severity.HIGH, 1.0, "separate_issue")],
    ids=["critical-reject", "high-separate-issue"],
)
def test_severe_findings_are_never_rejected_or_deferred_by_the_model(
    severity: Severity, applies: float, proposal: str
) -> None:
    finding = _finding(severity=severity)
    outcome = _finding_outcome(finding, applies=applies, proposal=proposal)
    assert _escalated(finding, outcome) == [EscalationCode.SEVERE_NOT_FIX_NOW]


# --- 重複候補と横断検査 -------------------------------------------------------


def test_severity_protection_follows_the_duplicate_group() -> None:
    low, high = _finding("alpha", "L-1", severity=Severity.LOW), _finding("beta", "H-1", severity=Severity.HIGH)
    outcomes = [
        _finding_outcome(low, applies=0.0, proposal="reject"),
        _finding_outcome(high, applies=0.0, proposal="reject"),
        _pair_outcome(low, high, 1.0),
    ]
    decision = _decision(_run(_batch(low, high), outcomes), low)
    assert decision.proposal is Proposal.HUMAN_REVIEW
    assert _codes(decision) == [EscalationCode.SEVERE_NOT_FIX_NOW]


@pytest.mark.parametrize(
    "noul",
    [math.nextafter(CUSTOM.noul_yes_min, 0.0), math.nextafter(CUSTOM.noul_no_max, 1.0)],
    ids=["below-yes", "above-no"],
)
def test_uncertain_duplicate_pair_escalates_both_findings(noul: float) -> None:
    first, second = _finding("alpha"), _finding("beta")
    outcomes = [_finding_outcome(first), _finding_outcome(second), _pair_outcome(first, second, noul)]
    report = _run(_batch(first, second), outcomes, CUSTOM)
    for finding in (first, second):
        decision = _decision(report, finding)
        assert decision.proposal is Proposal.HUMAN_REVIEW
        assert _codes(decision) == [EscalationCode.DUPLICATE_UNCERTAIN]


def test_confident_duplicates_with_different_proposals_are_escalated() -> None:
    first, second = _finding("alpha"), _finding("beta")
    outcomes = [
        _finding_outcome(first, proposal="fix_now"),
        _finding_outcome(second, proposal="separate_issue"),
        _pair_outcome(first, second, 1.0),
    ]
    report = _run(_batch(first, second), outcomes)
    for finding in (first, second):
        decision = _decision(report, finding)
        assert decision.proposal is Proposal.HUMAN_REVIEW
        assert _codes(decision) == [EscalationCode.DUPLICATE_PROPOSAL_CONFLICT]


def test_the_same_pair_answered_twice_is_not_used() -> None:
    first, second = _finding("alpha"), _finding("beta")
    outcomes = [
        _finding_outcome(first),
        _finding_outcome(second),
        _pair_outcome(first, second, 0.0),
        _pair_outcome(first, second, 1.0),
    ]
    report = _run(_batch(first, second), outcomes)
    for finding in (first, second):
        decision = _decision(report, finding)
        assert decision.proposal is Proposal.HUMAN_REVIEW
        assert _codes(decision) == [EscalationCode.PAIR_INVALID]
