import re

import pytest

from tools.review_triage.models import (
    Proposal,
    ReportStatus,
    Severity,
    Thresholds,
    TriageDecision,
    TriageReport,
    summarize_severity,
)
from tools.review_triage.report import render_report

HEAD = "fdfc294f57fb773d9024d041d834e7ede1c7cd78"
_CELL_SEPARATOR = re.compile(r"(?<!\\)\|")


def _decision(
    finding_id: str,
    proposal: Proposal,
    *,
    candidates: tuple[str, ...] = (),
    reasons: tuple[str, ...] = (),
) -> TriageDecision:
    return TriageDecision(
        finding_id=finding_id,
        proposal=proposal,
        duplicate_candidates=candidates,
        severity_summary=summarize_severity({finding_id: Severity.LOW}),
        evidence_refs=("review:alpha.md#L1-L5",),
        escalation_reasons=reasons,
    )


def _report(
    *decisions: TriageDecision, responded: str = "jev-1.13.0", reason: str = "advisory: synthetic"
) -> TriageReport:
    return TriageReport(
        repository="usaturn/maatlog-poc",
        review_dir="reviews/#999-feature-example",
        reviewed_head=HEAD,
        model_id_requested="jev-latest",
        model_id_responded=responded,
        question_set_version="1",
        thresholds=Thresholds(model_id="jev-latest"),
        status=ReportStatus.ADVISORY,
        reason=reason,
        decisions=decisions,
        unparsed_count=0,
        generated_at="2026-09-26T00:00:00Z",
    )


def _table_cells(row: str) -> list[str]:
    """GFM の表の行を、直前が `\\` でない `|` で区切ったセルにする（cmark-gfm と同じく `\\|` はセルの中に入る）。"""
    return [piece.strip() for piece in _CELL_SEPARATOR.split(row)[1:-1]]


def _row(markdown: str, finding_id: str) -> list[str]:
    """finding_id を含む表の行のセル。"""
    return _table_cells(next(line for line in markdown.splitlines() if line.startswith("|") and finding_id in line))


def _detail(markdown: str, finding_id: str) -> str:
    """見出しに finding_id を含む節の本文（次の見出しの前まで）。"""
    lines = markdown.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith("#") and finding_id in line)
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith("#")), len(lines))
    return "\n".join(lines[start + 1 : end])


def test_markdown_shows_each_decision_with_its_proposal_candidates_and_reasons() -> None:
    # 提案の値が、ほかの指摘の節や同じ節の理由・候補に現れないようにする
    report = _report(
        _decision("alpha/active/H-1", Proposal.FIX_NOW, candidates=("beta/active/M-1",)),
        _decision(
            "beta/active/M-1",
            Proposal.HUMAN_REVIEW,
            candidates=("alpha/active/H-1",),
            reasons=("duplicate_uncertain: partner=alpha/active/H-1 noul=0.5", "head_unknown"),
        ),
        _decision("gamma/active/L-1", Proposal.REJECT),
        _decision("delta/active/I-1", Proposal.SEPARATE_ISSUE),
    )
    markdown = render_report(report)
    for decision in report.model_dump(mode="json")["decisions"]:
        assert any(decision["proposal"] in cell for cell in _row(markdown, decision["finding_id"]))
        body = _detail(markdown, decision["finding_id"])
        for value in (decision["proposal"], *decision["duplicate_candidates"], *decision["escalation_reasons"]):
            assert value in body


@pytest.mark.parametrize("separator", ["|", "\r\n"], ids=["pipe", "line-break"])
def test_values_cannot_add_table_cells_or_rows(separator: str) -> None:
    def shape(value: str) -> list[int | None]:
        """行ごとの、表の行の区切りの `|` の数（表の行でなければ None）。"""
        report = _report(
            _decision(f"a{value}b/active/L-1", Proposal.HUMAN_REVIEW, reasons=("head_unknown",)),
            responded=f"jev{value}x",
            reason=f"advisory: {value}",
        )
        lines = render_report(report).splitlines()
        return [len(_CELL_SEPARATOR.findall(line)) if line.startswith("|") else None for line in lines]

    assert shape(separator) == shape("")
