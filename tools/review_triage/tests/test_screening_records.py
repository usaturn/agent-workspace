import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from tools.review_triage.screening_records import ShadowRecord


def _shadow(run_id: str, noul: float, transport_ms: int) -> ShadowRecord:
    from tools.review_triage.screening import (
        CaseSource,
        DefinitionRef,
        JevAnswer,
        PhaseTime,
        Prediction,
        ProcessState,
        ResultRecord,
        Timings,
    )
    from tools.review_triage.screening_records import FixCheckRef, ShadowRecord

    record = ResultRecord(
        definition=DefinitionRef(candidate_id="fix_check_doc", candidate_version=1, definition_sha256="0" * 64),
        run_id=run_id,
        case_id="case-1",
        source=CaseSource(repository="usaturn/agent-workspace", pr=1, sha="a" * 40, source_candidate_id="S-1"),
        source_group="g1",
        case_sha256="1" * 64,
        request_sha256="2" * 64,
        state=ProcessState.SENT,
        answer=JevAnswer(noul=noul),
        timings=Timings(
            prepare=PhaseTime(ms=1),
            check=PhaseTime(ms=2),
            transport=PhaseTime(ms=transport_ms),
        ),
    )
    return ShadowRecord(
        record=record,
        fix_check=FixCheckRef(
            path="/reviews/usaturn/agent-workspace/#1-x/verified/aaaaaaaaaaaa.fix-check.json",
            sha256="3" * 64,
            source_candidate_id="S-1",
        ),
        predicted_skip=Prediction.SKIP if noul < 0.5 else Prediction.READ,
        save_time=PhaseTime(missing_reason="保存を終えるまで分からない。\n記録の中では値を持たない"),
    )


def test_same_key_is_kept_once_and_other_runs_stay_separate(tmp_path: Path) -> None:
    from tools.review_triage.screening_records import WriteStatus, read_shadow_records, write_record

    first = _shadow("run-1", noul=0.1, transport_ms=10)
    again = _shadow("run-1", noul=0.9, transport_ms=99)  # 受け取り直しで答えと時間が変わった
    other_run = _shadow("run-2", noul=0.9, transport_ms=99)

    assert write_record(first, directory=tmp_path).status is WriteStatus.SAVED
    assert write_record(again, directory=tmp_path).status is WriteStatus.EXISTS
    assert write_record(other_run, directory=tmp_path).status is WriteStatus.SAVED

    records = read_shadow_records(tmp_path)
    assert sorted(r.record.run_id for r in records) == ["run-1", "run-2"]
    assert next(r for r in records if r.record.run_id == "run-1") == first


def test_default_dir_follows_the_code_not_the_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.review_triage import screening_records
    from tools.review_triage.screening_records import RECORDS_DIRNAME, default_records_dir

    other = tmp_path / "other-repo"
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    monkeypatch.chdir(other)

    module_file = screening_records.__file__
    assert module_file is not None
    common = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=Path(module_file).resolve().parent,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    expected = Path(common).resolve().parent / "tmp" / "agents" / RECORDS_DIRNAME

    assert default_records_dir() == expected
