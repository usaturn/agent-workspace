"""Jev のふるいの送信の入口（#1467）。

#1464 の判定が「送信可」のケースだけを既存の秘密検査（``tools.review_eval.scanner.scan``）に通し、
通ったものだけを呼び出し側の ``SystemOneClient`` に 1 回渡して、結果レコード 1 件を返す。
公開名とシグネチャの説明は ``screening-send.rst`` にある。
"""

import hashlib
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from tools.review_eval import scanner
from tools.review_triage.client import SystemOneClient
from tools.review_triage.experiments import payload_bytes
from tools.review_triage.models import ErrorKind, NoulAnswer, SystemOneRequest, state_digest
from tools.review_triage.screening import (
    Case,
    Eligibility,
    JevAnswer,
    PhaseTime,
    ProcessState,
    Reason,
    ResultRecord,
    Timings,
    TokenUsage,
    Verdict,
    case_sha256,
)

SCAN_TIMEOUT_S = 60.0
_NO_RESPONSE = frozenset({ErrorKind.TIMEOUT, ErrorKind.CONNECTION, ErrorKind.TLS})
_NOT_CHECKED = PhaseTime(missing_reason="not checked")
_NOT_SENT = PhaseTime(missing_reason="not sent")


class RequestHashMismatch(RuntimeError):
    """検査したバイト列の SHA-256 と client の ``request_sha256`` が食い違った。呼び出し側は以降の送信を止める。"""


def _strings(value: object) -> Iterator[str]:
    """payload の中の文字列の値を、出てくる順に返す。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in cast(dict[str, object], value).values():
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in cast(list[object] | tuple[object, ...], value):
            yield from _strings(item)


def send_case(
    case: Case,
    eligibility: Eligibility,
    client: SystemOneClient,
    *,
    model: str,
    run_id: str,
    prepare: PhaseTime,
    workdir: Path | None = None,
) -> ResultRecord:
    """ケースを検査してから client に 1 回渡し、結果レコードを返す。送らなかった理由は ``not_sent`` で返す。"""
    case = case.model_copy(deep=True)  # 呼び出し側と辞書を共有しない（検査した内容のまま送る）

    def record(
        state: ProcessState,
        *,
        request_sha256: str | None,
        reason: tuple[str, str] | None = None,
        answer: JevAnswer | None = None,
        check: PhaseTime = _NOT_CHECKED,
        transport: PhaseTime = _NOT_SENT,
    ) -> ResultRecord:
        return ResultRecord(
            definition=case.definition,
            run_id=run_id,
            case_id=case.case_id,
            source=case.source,
            source_group=case.source_group,
            case_sha256=case_sha256(case),
            request_sha256=request_sha256,
            state=state,
            reason=None if reason is None else Reason(code=reason[0], detail=reason[1]),
            answer=answer,
            timings=Timings(prepare=prepare, check=check, transport=transport),
        )

    if eligibility.verdict is not Verdict.SENDABLE or eligibility.definition != case.definition:
        return record(
            ProcessState.NOT_SENT,
            request_sha256=None,
            reason=("not_sendable", f"eligibility is {eligibility.verdict}, or it is for another definition"),
        )

    question_id = case.definition.candidate_id
    try:
        case.case_id.encode("utf-8")
        request = SystemOneRequest(
            model=model,
            state=case.state,
            questions={question_id: case.question},
            state_sha256=state_digest(case.state)[0],
            question_set_version=f"{case.definition.candidate_id}@{case.definition.candidate_version}",
            purpose="finding",
            finding_ids=(case.case_id,),
        )
        payload = payload_bytes(request)
        unescaped = "\n".join(_strings(request.to_api_payload())).encode("utf-8")
    except (ValidationError, UnicodeEncodeError) as exc:
        return record(
            ProcessState.NOT_SENT,
            request_sha256=None,
            reason=("request_invalid", f"cannot build the request ({type(exc).__name__})"),
        )
    payload_sha256 = hashlib.sha256(payload).hexdigest()

    started = time.monotonic()
    result = scanner.scan(
        [payload, unescaped],
        workdir=Path(tempfile.gettempdir()) if workdir is None else workdir,
        argv=None,
        timeout=SCAN_TIMEOUT_S,
    )
    check = PhaseTime(ms=max(0, round((time.monotonic() - started) * 1000)))
    if result.failed is not None:
        return record(
            ProcessState.NOT_SENT,
            request_sha256=payload_sha256,
            reason=("scan_failed", f"secret scan could not run: {result.failed}"),
            check=check,
        )
    if result.flagged:
        return record(
            ProcessState.NOT_SENT,
            request_sha256=payload_sha256,
            reason=("secret_detected", "secret scan found a secret; not sent"),
            check=check,
        )

    outcome = client.evaluate(request)
    if outcome.request_sha256 != payload_sha256:
        raise RequestHashMismatch("the scanned request bytes differ from the bytes the client sent")

    if outcome.calls_made == 0:
        kind = outcome.error.kind if outcome.error is not None else "unknown"
        return record(
            ProcessState.NOT_SENT,
            request_sha256=payload_sha256,
            reason=("client_refused", f"client refused before sending: {kind}"),
            check=check,
        )
    transport = (
        PhaseTime(ms=outcome.elapsed_ms)
        if outcome.elapsed_ms is not None
        else PhaseTime(missing_reason="no elapsed time")
    )
    if outcome.response is not None:
        answer = outcome.response.answers.get(question_id)
        if isinstance(answer, NoulAnswer):
            usage = outcome.response.usage
            return record(
                ProcessState.SENT,
                request_sha256=payload_sha256,
                answer=JevAnswer(
                    noul=answer.noul,
                    model=outcome.response.model,
                    usage=TokenUsage(input_tokens=usage.input_tokens, output_tokens=usage.output_tokens),
                ),
                check=check,
                transport=transport,
            )
        return record(
            ProcessState.FAILED,
            request_sha256=payload_sha256,
            reason=("answer_unusable", "the response has no noul answer for the question"),
            check=check,
            transport=transport,
        )
    error = outcome.error
    kind = error.kind if error is not None else "unknown"
    status = f", http {error.http_status}" if error is not None and error.http_status is not None else ""
    if error is not None and error.kind in _NO_RESPONSE:
        return record(
            ProcessState.RESPONSE_UNKNOWN,
            request_sha256=payload_sha256,
            reason=("no_response", f"sent but no response: {kind}"),
            check=check,
            transport=transport,
        )
    return record(
        ProcessState.FAILED,
        request_sha256=payload_sha256,
        reason=("client_error", f"client error after sending: {kind}{status}"),
        check=check,
        transport=transport,
    )
