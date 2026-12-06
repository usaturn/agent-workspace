"""Jev のふるいの事後比較（screening_shadow）のテスト。外部へ送信しない。"""

import json
from pathlib import Path

import pytest

from tools.review_eval import scanner
from tools.review_triage.client import SystemOneClient, TransportError
from tools.review_triage.models import ErrorKind, HttpRequest, HttpResponse
from tools.review_triage.screening import Case, CaseSource, ProcessState, definition_ref, load_definition
from tools.review_triage.screening_fix_check import Conversion
from tools.review_triage.screening_records import read_shadow_records

DEFINITION_TOML = """\
format_version = 1
candidate_id = "fix_check_doc"
candidate_version = 1
skipped_work = "修正の確認で、文書だけの差分を LLM が読む作業"
truth_source = "existing_records"
threshold = 0.2
evaluation = "件数を数える"
acceptance = "見逃し 0 件"

[question]
instructions = "この差分を読む必要がありますか。"

[required.calibration]
positive = 1
negative = 1

[required.held_out]
positive = 1
negative = 1
"""


class FailingTransport:
    """呼ばれた回数を数え、サービスの失敗を返す偽の transport。"""

    def __init__(self) -> None:
        self.calls = 0

    def send(self, request: HttpRequest) -> HttpResponse:
        self.calls += 1
        raise TransportError(ErrorKind.SERVICE, "service unavailable")


def test_cases_over_the_limit_or_after_a_failed_send_are_still_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.review_triage import screening_shadow

    definition_path = tmp_path / "definition.toml"
    definition_path.write_text(DEFINITION_TOML, encoding="utf-8")
    definition = load_definition(definition_path)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "dispatch.json").write_text(
        json.dumps({"request": {"repository": str(tmp_path)}, "batch": {"run_id": "run-1"}}), encoding="utf-8"
    )
    cases = tuple(
        Case(
            case_id=f"case-{n}",
            definition=definition_ref(definition),
            source=CaseSource(repository="usaturn/agent-workspace", pr=1, sha="a" * 40, source_candidate_id=f"S-{n}"),
            source_group="pr-1",
            state={"diff": f"説明 {n}\n```text\n差分\n```\n"},
            question=definition.question,
        )
        for n in range(1, 4)
    )

    def convert(*_args: object) -> Conversion:
        return Conversion(cases=cases)

    def scan_clean(*_args: object, **_kwargs: object) -> scanner.ScanResult:
        return scanner.ScanResult(frozenset(), None)

    monkeypatch.setattr(screening_shadow, "convert_record", convert)
    monkeypatch.setattr(screening_shadow, "MAX_CASES", 1)
    monkeypatch.setattr(scanner, "scan", scan_clean)
    transport = FailingTransport()
    records_dir = tmp_path / "records"

    screening_shadow.run_shadow(
        definition_path=definition_path,
        run_dir=run_dir,
        candidates_path=tmp_path / "candidates.json",
        fix_check_path=tmp_path / "fix-check.json",
        fix_check_sha256="b" * 64,
        client=SystemOneClient(api_key="test-key-not-secret", model="jev-latest", transport=transport),
        records_dir=records_dir,
    )

    records = read_shadow_records(records_dir)
    assert transport.calls == 1
    assert len(records) == len(cases)
    states = {r.record.case_id: r.record.state for r in records}
    assert states["case-1"] is not ProcessState.NOT_SENT
    assert states["case-2"] is ProcessState.NOT_SENT
    assert states["case-3"] is ProcessState.NOT_SENT
