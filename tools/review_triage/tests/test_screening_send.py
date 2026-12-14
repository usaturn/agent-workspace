"""送信の入口（screening_send）のテスト。外部へ送信せず、偽の transport で確かめる。"""

import random
import secrets
import string
from pathlib import Path

import pytest

from tools.review_eval import scanner
from tools.review_triage.client import SystemOneClient
from tools.review_triage.models import HttpRequest, HttpResponse
from tools.review_triage.screening import (
    CandidateDefinition,
    Case,
    CaseCounts,
    CaseSource,
    PhaseTime,
    ProcessState,
    Split,
    definition_ref,
    judge_eligibility,
)

MODEL = "jev-latest"


class CountingTransport:
    """呼ばれた回数だけを数える偽の transport。呼ばれたら失敗の応答を返す。"""

    def __init__(self) -> None:
        self.calls = 0

    def send(self, request: HttpRequest) -> HttpResponse:
        self.calls += 1
        return HttpResponse(status=500, headers={}, body=b"", final_url=request.url)


def _definition() -> CandidateDefinition:
    return CandidateDefinition.model_validate(
        {
            "format_version": 1,
            "candidate_id": "fix_check_doc",
            "candidate_version": 1,
            "question": {"instructions": "この差分を読む必要がありますか。\n\n```text\n例\n```\n"},
            "skipped_work": "修正の確認で、文書だけの差分を LLM が読む作業",
            "truth_source": "existing_records",
            "required": {
                "calibration": {"positive": 1, "negative": 1},
                "held_out": {"positive": 1, "negative": 1},
            },
            "threshold": 0.2,
            "evaluation": "件数を数える",
            "acceptance": "見逃し 0 件",
        }
    )


def _case(definition: CandidateDefinition, diff: str) -> Case:
    return Case(
        case_id="case-1",
        definition=definition_ref(definition),
        source=CaseSource(repository="usaturn/agent-workspace", pr=1, sha="a" * 40, source_candidate_id="L-1"),
        source_group="pr-1",
        state={"diff": diff},
        question=definition.question,
    )


def _client(transport: CountingTransport) -> SystemOneClient:
    return SystemOneClient(api_key="test-key-not-secret", model=MODEL, transport=transport)


def _detected_secret_diff(workdir: Path) -> str:
    # 英数字 40 文字の乱数のうち約 1% は、stopword を含むか英字だけのため、Gitleaks が検出しない。
    # 値によってテストの成否が変わらないよう、固定の seed で毎回同じ候補を作り、
    # 実際に Gitleaks が検出した候補だけを使う。
    rng = random.Random(1578)
    alphabet = string.ascii_letters + string.digits
    diffs = []
    for _ in range(8):
        value = "".join(rng.choice(alphabet) for _ in range(40))
        diffs.append(f'設定を直した。\n\n```python\nclient_secret = "{value}"\n```\n')

    result = scanner.scan([diff.encode("utf-8") for diff in diffs], workdir=workdir, argv=None, timeout=60)
    if result.failed is not None:
        pytest.fail(f"候補の検査に失敗したため、送信前の検査を確認できない: {result.failed}")
    if not result.flagged:
        pytest.fail("Gitleaks が候補を 1 件も検出せず、テストの前提が成り立たない。")
    return secrets.choice([diffs[index] for index in sorted(result.flagged)])


def test_quoted_assignment_secret_in_code_block_is_not_sent(tmp_path: Path) -> None:
    from tools.review_triage.screening_send import send_case

    # 二重引用符で囲んだ代入は、JSON で引用符がエスケープされると検出されない。
    diff = _detected_secret_diff(tmp_path)
    definition = _definition()
    transport = CountingTransport()

    record = send_case(
        _case(definition, diff),
        judge_eligibility(definition, None),
        _client(transport),
        model=MODEL,
        run_id="run-1",
        prepare=PhaseTime(ms=1),
        workdir=tmp_path,
    )

    assert transport.calls == 0
    assert record.state is ProcessState.NOT_SENT
    assert record.reason is not None and record.reason.code == "secret_detected"


def test_scanner_that_cannot_run_blocks_sending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.review_eval import scanner
    from tools.review_triage.screening_send import send_case

    monkeypatch.setattr(scanner, "DEFAULT_SCANNER", ("agent-workspace-no-such-scanner",))
    definition = _definition()
    transport = CountingTransport()

    record = send_case(
        _case(definition, "説明\n```text\n普通の差分\n```\n"),
        judge_eligibility(definition, None),
        _client(transport),
        model=MODEL,
        run_id="run-1",
        prepare=PhaseTime(ms=1),
        workdir=tmp_path,
    )

    assert transport.calls == 0
    assert record.state is ProcessState.NOT_SENT
    assert record.reason is not None and record.reason.code == "scan_failed"


def test_case_that_is_not_sendable_is_not_sent(tmp_path: Path) -> None:
    from tools.review_triage.screening_send import send_case

    definition = _definition()
    eligibility = judge_eligibility(definition, {Split.CALIBRATION: CaseCounts(positive=0, negative=0)})
    transport = CountingTransport()

    record = send_case(
        _case(definition, "説明\n```text\n普通の差分\n```\n"),
        eligibility,
        _client(transport),
        model=MODEL,
        run_id="run-1",
        prepare=PhaseTime(ms=1),
        workdir=tmp_path,
    )

    assert transport.calls == 0
    assert record.state is ProcessState.NOT_SENT
    assert record.reason is not None and record.reason.code == "not_sendable"
