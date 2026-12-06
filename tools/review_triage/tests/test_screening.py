from pathlib import Path

# 新しいモジュールの import は各テストの本体に置く（実装の前でも収集でき、本体で失敗する）

# 質問に改行・日本語・コードブロックを含む、合成の候補定義
DEFINITION = '''
format_version = 1
candidate_id = "fix_check_doc"
candidate_version = 1
skipped_work = "修正の確認で、文書だけの差分を LLM が読む作業"
truth_source = "{truth_source}"
threshold = 0.2
evaluation = "held-out の正例・負例で、省いた件数と見逃しを数える"
acceptance = """{acceptance}"""

[question]
instructions = """
この差分を読む必要がありますか。「はい」は読む必要があることを表します。

```python
print("例")
```
"""

[required.calibration]
positive = 2
negative = 2

[required.held_out]
positive = 3
negative = 3
'''


def _write(
    tmp_path: Path, name: str, *, truth_source: str = "existing_records", acceptance: str = "見逃し 0 件"
) -> Path:
    path = tmp_path / name
    path.write_text(DEFINITION.format(truth_source=truth_source, acceptance=acceptance), encoding="utf-8")
    return path


def test_short_counts_wait_for_data_with_shortfalls(tmp_path: Path) -> None:
    from tools.review_triage.screening import (
        CaseCounts,
        Polarity,
        Shortfall,
        Split,
        Verdict,
        judge_eligibility,
        load_definition,
    )

    definition = load_definition(_write(tmp_path, "candidate.toml"))
    counts = {
        Split.CALIBRATION: CaseCounts(positive=2, negative=2),
        Split.HELD_OUT: CaseCounts(positive=1, negative=3),
    }

    eligibility = judge_eligibility(definition, counts)

    assert eligibility.verdict is Verdict.AWAITING_DATA
    assert eligibility.counts_checked is True
    assert eligibility.shortfalls == (
        Shortfall(split=Split.HELD_OUT, polarity=Polarity.POSITIVE, required=3, given=1),
    )


def test_changing_acceptance_changes_definition_hash(tmp_path: Path) -> None:
    from tools.review_triage.screening import definition_sha256, load_definition

    before = load_definition(_write(tmp_path, "before.toml", acceptance="見逃し 0 件"))
    after = load_definition(_write(tmp_path, "after.toml", acceptance="見逃し 1 件まで"))

    assert definition_sha256(before) != definition_sha256(after)


def test_case_hash_changes_when_state_sections_are_reordered() -> None:
    from tools.review_triage.models import NoulQuestion
    from tools.review_triage.screening import Case, CaseSource, DefinitionRef, case_sha256

    def make(state: dict[str, str]) -> Case:
        return Case(
            case_id="c1",
            definition=DefinitionRef(candidate_id="fix_check_doc", candidate_version=1, definition_sha256="0" * 64),
            source=CaseSource(repository="usaturn/agent-workspace", pr=1, sha="a" * 40, source_candidate_id="L-1"),
            source_group="g1",
            state=state,
            question=NoulQuestion(instructions="読む必要がありますか"),
        )

    state = {"diff": "差分", "spec": "仕様"}

    assert case_sha256(make(state)) != case_sha256(make(dict(reversed(list(state.items())))))


def test_prediction_skips_below_threshold_and_reads_above() -> None:
    from tools.review_triage.screening import Prediction, predict_skip

    assert predict_skip(0.2, 0.1) is Prediction.SKIP
    assert predict_skip(0.2, 0.3) is Prediction.READ


def test_without_counts_manual_truth_is_not_sendable(tmp_path: Path) -> None:
    from tools.review_triage.screening import NotSendableReason, Verdict, judge_eligibility, load_definition

    manual = load_definition(_write(tmp_path, "manual.toml", truth_source="manual"))
    mechanical = load_definition(_write(tmp_path, "mechanical.toml"))

    blocked = judge_eligibility(manual, None)
    allowed = judge_eligibility(mechanical, None)

    assert blocked.verdict is Verdict.NOT_SENDABLE
    assert blocked.reasons == (NotSendableReason.TRUTH_NOT_MECHANICAL,)
    assert allowed.verdict is Verdict.SENDABLE
    assert allowed.counts_checked is False


def test_append_keeps_records_when_file_lacks_final_newline(tmp_path: Path) -> None:
    from tools.review_triage.screening import (
        CaseSource,
        DefinitionRef,
        PhaseTime,
        ProcessState,
        Reason,
        ResultRecord,
        Timings,
        append_record,
        read_records,
    )

    record = ResultRecord(
        definition=DefinitionRef(candidate_id="fix_check_doc", candidate_version=1, definition_sha256="0" * 64),
        run_id="run-1",
        case_id="c1",
        source=CaseSource(repository="usaturn/agent-workspace", pr=1, sha="a" * 40, source_candidate_id="L-1"),
        source_group="g1",
        case_sha256="1" * 64,
        request_sha256=None,
        state=ProcessState.NOT_SENT,
        reason=Reason(code="awaiting_data", detail="件数が足りない"),
        timings=Timings(
            prepare=PhaseTime(ms=1), check=PhaseTime(ms=1), transport=PhaseTime(missing_reason="通信していない")
        ),
    )
    path = tmp_path / "records.jsonl"
    path.write_text(record.model_dump_json(), encoding="utf-8")  # 最後の行に改行が無い

    append_record(path, record)

    assert read_records(path) == [record, record]
