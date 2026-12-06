"""Jev のふるいの事後比較（Issue #1466）。

外部の fix_check を初めて受け取ったときに、同じ候補を Jev に聞いて比較記録に残す。
``accept`` の結果には使わない。有効化の判定は呼び出し側の ``dispatch.py`` が行う。
"""

from __future__ import annotations

import json
import sys
import time
from contextlib import suppress
from pathlib import Path

from tools.review_triage.client import SystemOneClient, api_key_from_env
from tools.review_triage.models import DEFAULT_MODEL_ID
from tools.review_triage.screening import (
    Case,
    PhaseTime,
    ProcessState,
    Reason,
    ResultRecord,
    Timings,
    case_sha256,
    judge_eligibility,
    load_definition,
    predict_skip,
)
from tools.review_triage.screening_fix_check import convert_record
from tools.review_triage.screening_records import FixCheckRef, ShadowRecord, WriteStatus, write_record
from tools.review_triage.screening_send import send_case

SHADOW_ENV = "JEV_SCREENING_SHADOW_DEFINITION"
MAX_CASES = 20  # 1 回の受け取りで send_case に渡すケース数の上限
TIME_LIMIT_S = 60.0  # ループの開始から、新しいケースの処理を始めてよい時間


def _say(message: str) -> None:
    # 標準エラー出力に書けなくても、受け取りは止めない。
    with suppress(OSError, ValueError):
        print(f"screening-shadow: {message}", file=sys.stderr)


def _new_client(api_key: str) -> SystemOneClient:
    return SystemOneClient(api_key=api_key, model=DEFAULT_MODEL_ID, max_calls=MAX_CASES)


def _unsent(case: Case, run_id: str, prepare: PhaseTime, state: ProcessState, code: str, detail: str) -> ResultRecord:
    transport = "not sent" if state is ProcessState.NOT_SENT else "unknown after send error"
    return ResultRecord(
        definition=case.definition,
        run_id=run_id,
        case_id=case.case_id,
        source=case.source,
        source_group=case.source_group,
        case_sha256=case_sha256(case),
        request_sha256=None,
        state=state,
        reason=Reason(code=code, detail=detail),
        timings=Timings(
            prepare=prepare,
            check=PhaseTime(missing_reason="not checked"),
            transport=PhaseTime(missing_reason=transport),
        ),
    )


def run_shadow(
    *,
    definition_path: Path,
    run_dir: Path,
    candidates_path: Path,
    fix_check_path: Path,
    fix_check_sha256: str,
    client: SystemOneClient | None = None,
    records_dir: Path | None = None,
) -> None:
    """受け取った fix_check の候補を Jev に聞き、ケースごとに比較記録を 1 件残す。"""
    try:
        start = time.monotonic()
        definition = load_definition(definition_path)
        dispatched = json.loads((run_dir / "dispatch.json").read_text(encoding="utf-8"))
        checkout = Path(dispatched["request"]["repository"])
        run_id = str(dispatched["batch"]["run_id"])
        conversion = convert_record(definition, candidates_path, fix_check_path, checkout)
        if conversion.unconverted:
            _say(f"skipped: {conversion.unconverted[0].kind}")
            return
        if not conversion.cases:
            return
        prepare = PhaseTime(ms=max(0, int((time.monotonic() - start) * 1000)))
        eligibility = judge_eligibility(definition, None)
        if client is None:
            api_key = api_key_from_env()
            client = _new_client(api_key) if api_key else None
    except Exception as error:  # 比較の準備に失敗しても受け取りは止めない。
        _say(f"skipped during preparation ({type(error).__name__})")
        return

    loop_start = time.monotonic()
    handed = 0
    stopped = False
    for case in conversion.cases:
        try:
            if client is None:
                record = _unsent(
                    case, run_id, prepare, ProcessState.NOT_SENT, "no_api_key", "TYPESAFE_API_KEY is not set"
                )
            elif handed >= MAX_CASES or time.monotonic() - loop_start > TIME_LIMIT_S:
                record = _unsent(
                    case, run_id, prepare, ProcessState.NOT_SENT, "over_limit", "case or time limit reached"
                )
            elif stopped:
                record = _unsent(
                    case, run_id, prepare, ProcessState.NOT_SENT, "sending_stopped", "an earlier send raised"
                )
            else:
                handed += 1
                try:
                    record = send_case(
                        case, eligibility, client, model=DEFAULT_MODEL_ID, run_id=run_id, prepare=prepare
                    )
                except Exception as error:  # RequestHashMismatch などの例外が出たら、以降は送信しない。
                    stopped = True
                    record = _unsent(case, run_id, prepare, ProcessState.FAILED, "send_error", type(error).__name__)
            noul = record.answer.noul if record.answer is not None else None
            shadow = ShadowRecord(
                record=record,
                fix_check=FixCheckRef(
                    path=str(fix_check_path),
                    sha256=fix_check_sha256,
                    source_candidate_id=case.source.source_candidate_id,
                ),
                predicted_skip=predict_skip(definition.threshold, noul),
                save_time=PhaseTime(missing_reason="not known until the record is written"),
            )
            result = write_record(shadow, directory=records_dir)
        except Exception as error:  # このケースの記録を残せなくても、次のケースへ進む。
            _say(f"record not saved for {case.case_id!r} ({type(error).__name__})")
            continue
        if result.status is WriteStatus.FAILED:
            _say(f"record not saved for {case.case_id!r} ({result.reason!r})")
