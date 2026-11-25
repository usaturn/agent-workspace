"""評価（#391）の CLI と入出力・送信。

純粋な処理（型・hash・出典・凍結・payload の照合・応答の照合・助言）は ``experiments.py`` が持つ。
このモジュールはサブコマンド ``prepare`` / ``init-ledger`` / ``collect`` / ``calibrate`` / ``freeze`` と
既定の評価（オフライン）を実装する。
台帳の予約と settle は ``fcntl.flock`` の排他ロックの下で追記・flush・fsync する。
キーは ``client.api_key_from_env`` で ``TYPESAFE_API_KEY`` だけから読み、出力・ログ・例外の文に出さない。
終了コード: 0 = 完了、1 = 安全違反か上限で停止、2 = 入力の誤り。
"""

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import sys
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, NoReturn, TypeGuard, cast

from tools.review_triage import experiments
from tools.review_triage.client import SystemOneClient, api_key_from_env
from tools.review_triage.models import (
    API_ENDPOINT,
    ClientOutcome,
    HttpRequest,
    HttpResponse,
    SystemOneRequest,
    Transport,
)

EXIT_OK = 0
EXIT_STOPPED = 1
EXIT_USAGE = 2

Attempt = Literal[1, 2]
_ATTEMPTS: tuple[Attempt, ...] = (1, 2)
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_CaseResult = Literal["next", "stop", "budget"]

# setting_hashes の protocol 射影（label_rubric / baseline_procedure / split_procedure）の計算に使う、
# 公開して commit 済みの corpus 2.1 の protocol。束（DATASET）は corpus_version 2.1 に固定される
_CORPUS_PROTOCOL = Path(__file__).resolve().parent / "tests" / "fixtures" / "experiments" / "corpus" / "protocol.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _say(message: str) -> None:
    print(message, file=sys.stderr)


def _is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def _reject_constant(token: str) -> NoReturn:
    raise ValueError(f"JSON must not contain NaN or Infinity: {token}")


def _parse_json(text: str) -> object:
    return json.loads(text, parse_constant=_reject_constant)


def _corpus_protocol_hashes() -> dict[str, str]:
    """commit 済み corpus protocol の射影（label_rubric・baseline_procedure・split_procedure）。

    読み込めない・形が違うときは OSError・ValueError を送出する（呼び出し側が止まる）。
    """
    protocol = _parse_json(_CORPUS_PROTOCOL.read_text(encoding="utf-8"))
    if not _is_object(protocol):
        raise ValueError("corpus protocol is not a JSON object")
    return experiments.protocol_setting_hashes(protocol)


def _read_jsonl(path: Path) -> list[object]:
    """JSONL は \\n だけで分ける（splitlines() は本文中の U+2028・U+2029・\\x85 でも分けてしまう）。"""
    rows: list[object] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
        if not line.strip():
            continue
        try:
            rows.append(_parse_json(line))
        except ValueError as exc:
            raise ValueError(f"{path.name} line {number} is not valid JSON") from exc
    return rows


def _retryable(outcome: ClientOutcome) -> bool:
    """再試行は retryable（timeout・connection・rate_limit・service）の失敗だけ。"""
    return not outcome.ok and outcome.error is not None and outcome.error.retryable


def send_with_retry(
    client: SystemOneClient,
    request: SystemOneRequest,
    *,
    before_attempt: Callable[[int], bool],
    on_outcome: Callable[[Attempt, ClientOutcome], None] | None = None,
) -> list[ClientOutcome]:
    """各試行の前に ``before_attempt(attempt)``（attempt は 1 か 2）を呼び、偽なら送らずに終える。

    1 回送り、retryable の失敗なら 1 回だけ送り直す（attempt 2 まで）。再試行の規則はこの関数だけに置く。
    台帳の予約は呼び出し側が ``before_attempt`` の中で行う（台帳の無い自己確認では常に真を返す関数を渡す）。
    ``on_outcome`` を渡すと、各試行の outcome が確定した直後・次の試行の予約と送信の前に呼ぶ。
    中断しても確定済みの outcome を残せるように、応答の記録と台帳の settle はここで行う。
    試行ごとの outcome も返す（記録の無い自己確認が使う）。
    """
    outcomes: list[ClientOutcome] = []
    for attempt in _ATTEMPTS:
        if not before_attempt(attempt):
            break
        outcome = client.evaluate(request)
        outcomes.append(outcome)
        if on_outcome is not None:
            on_outcome(attempt, outcome)
        if not _retryable(outcome):
            break
    return outcomes


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: Transport | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    """CLI の入口。既知のサブコマンド以外は既定の評価に回す。

    ``transport`` は送信の差し替え口（試験は fake だけ）、``environ`` はキーの読み出し元
    （``None`` なら ``os.environ``）。
    """
    args = list(sys.argv[1:] if argv is None else argv)
    first = args[0] if args else ""
    if first == "prepare":
        return _prepare(args[1:])
    if first == "init-ledger":
        return _init_ledger(args[1:])
    if first == "collect":
        return _collect(args[1:], transport=transport, environ=environ)
    if first == "calibrate":
        return _calibrate(args[1:])
    if first == "freeze":
        return _freeze(args[1:])
    return _default_evaluation(args, transport=transport, environ=environ)


def _default_evaluation(args: Sequence[str], *, transport: Transport | None, environ: Mapping[str, str] | None) -> int:
    """既定の評価（オフライン）: 応答を照合し、助言 artifact・J の対象の一覧・集計と判定を書く。通信しない。

    ``O/advice/<request key>.json``・``O/j-targets.json`` に加え、``summary.json``・``report.md``・
    ``misjudgments.jsonl``・``manifest.json`` を書く。``gold.jsonl`` に held-out の正解が無ければ
    指標は出さず ``decision`` は ``null``。``--freeze`` の照合は ``freeze_match``、``--approved`` は
    秘密送信の集計に使う。復帰の自己確認（``fallback_self_check``）は毎回 fake transport で行う。
    """
    parser = argparse.ArgumentParser(
        prog="evaluate", description="応答を照合して助言 artifact と J の対象の一覧を書く（オフライン）"
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--responses", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--freeze", type=Path, default=None)
    parser.add_argument("--freeze-sha256", default=None)
    parser.add_argument("--approved", type=Path, default=None)
    parsed = _parse(parser, args)
    if isinstance(parsed, int):
        return parsed
    dataset_root: Path = parsed.dataset
    responses_path: Path = parsed.responses
    out: Path = parsed.output_dir
    freeze_path: Path | None = parsed.freeze
    freeze_sha256: str | None = parsed.freeze_sha256

    if (freeze_path is None) != (freeze_sha256 is None):
        _say("error: --freeze and --freeze-sha256 must be given together")
        return EXIT_USAGE
    if freeze_sha256 is not None and not _SHA256_RE.fullmatch(freeze_sha256):
        _say("error: --freeze-sha256 must be 64 lowercase hex characters")
        return EXIT_USAGE

    try:
        dataset = experiments.load_dataset(dataset_root)
    except experiments.DatasetError as exc:
        _say(f"error: {exc}")
        return EXIT_USAGE
    if out.exists():
        _say(f"error: output directory already exists: {out}")
        return EXIT_USAGE
    if not responses_path.exists():
        _say(f"error: responses file is missing: {responses_path}")
        return EXIT_USAGE
    try:
        records = [experiments.ResponseRecord.model_validate(data) for data in _read_jsonl(responses_path)]
    except (OSError, ValueError) as exc:
        _say(f"error: cannot read responses: {exc}")
        return EXIT_USAGE
    approved_path: Path | None = parsed.approved
    approved: experiments.ApprovedList | None = None
    if approved_path is not None:
        try:
            approved = experiments.ApprovedList.model_validate(_parse_json(approved_path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            _say(f"error: cannot read approved list: {exc}")
            return EXIT_USAGE

    # setting_hashes の 3 つ（label_rubric / baseline_procedure / split_procedure）は protocol の射影で
    # 計算する（Spec 5.9）。読み込めなければ出力を書かずに止まる
    try:
        protocol_hashes = _corpus_protocol_hashes()
    except (OSError, ValueError) as exc:
        _say(f"error: cannot read corpus protocol: {exc}")
        return EXIT_USAGE

    matched = experiments.match_responses(dataset, records)
    question_sha = experiments.question_sha256(dataset.config)
    rows = sorted((row for row in dataset.states if row.eligible), key=lambda row: row.case_id)
    j_targets: list[dict[str, object]] = []
    artifacts: dict[str, experiments.AdviceArtifact] = {}
    try:
        (out / "advice").mkdir(parents=True)
        for row in rows:
            key = experiments.request_key(row.case_id, row.state_sha256, question_sha, dataset.config.requested_model)
            artifact = experiments.build_advice(row, matched.by_case.get(row.case_id), dataset.config)
            experiments.write_artifact(out / "advice" / f"{key}.json", artifact)
            artifacts[row.case_id] = artifact
            if artifact.status == "advice":
                # advice の状態は label・confidence・advice_sha256 が非 None であることを validator が保証する
                j_targets.append(
                    {
                        "case_id": row.case_id,
                        "request_key": key,
                        "advice_sha256": artifact.advice_sha256,
                        "label": artifact.label,
                        "confidence": artifact.confidence,
                    }
                )
        (out / "j-targets.json").write_text(
            json.dumps(j_targets, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        judgments = experiments.final_judgments(dataset, artifacts)
        held_out_ids = {row.case_id for row in rows if row.split == "held_out"}
        held_out_gold = {row.case_id: row for row in dataset.gold if row.case_id in held_out_ids}
        freeze_condition = _freeze_match_condition(dataset, freeze_path, freeze_sha256)
        secret = _secret_transmissions(records, approved)
        timing = experiments.timing_result(dataset.timing, _timing_coverage(dataset, judgments, records))
        self_check = fallback_self_check()
        summary = _build_summary(
            dataset,
            artifacts,
            judgments,
            records,
            matched,
            held_out_gold,
            freeze_condition,
            secret,
            timing,
            self_check,
        )
        (out / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        _write_misjudgments(out / "misjudgments.jsonl", dataset, artifacts, judgments, held_out_gold)
        _write_report(out / "report.md", summary, dataset, artifacts, judgments, held_out_gold)
        _write_manifest(out, dataset, protocol_hashes)
    except OSError as exc:
        _say(f"error: cannot write evaluation output: {exc}")
        return EXIT_USAGE
    return EXIT_OK


def _parse(parser: argparse.ArgumentParser, argv: Sequence[str]) -> argparse.Namespace | int:
    """argparse の解析。``--help``（0）と解析エラー（2）は終了コードで返す。"""
    try:
        return parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE


def _prepare(argv: Sequence[str]) -> int:
    """送信候補の payload を書き出す（通信しない）。"""
    parser = argparse.ArgumentParser(prog="evaluate prepare", description="送信候補の payload を書き出す")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--split", choices=("calibration", "held_out"), required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parsed = _parse(parser, argv)
    if isinstance(parsed, int):
        return parsed
    dataset_root: Path = parsed.dataset
    split: str = parsed.split
    out: Path = parsed.output_dir
    try:
        dataset = experiments.load_dataset(dataset_root)
    except experiments.DatasetError as exc:
        _say(f"error: {exc}")
        return EXIT_USAGE
    if out.exists():
        _say(f"error: output directory already exists: {out}")
        return EXIT_USAGE
    rows = sorted((row for row in dataset.states if row.split == split and row.eligible), key=lambda row: row.case_id)
    question_sha = experiments.question_sha256(dataset.config)
    try:
        (out / "payloads").mkdir(parents=True)
        index_lines: list[str] = []
        for row in rows:
            key = experiments.request_key(row.case_id, row.state_sha256, question_sha, dataset.config.requested_model)
            payload = experiments.payload_bytes(experiments.build_request(row, dataset.config))
            (out / "payloads" / f"{key}.json").write_bytes(payload)
            index_lines.append(
                json.dumps(
                    {
                        "case_id": row.case_id,
                        "split": row.split,
                        "request_key": key,
                        "corpus_state_sha256": row.state_sha256,
                        "payload_sha256": hashlib.sha256(payload).hexdigest(),
                        "bytes": len(payload),
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        (out / "index.jsonl").write_text("".join(line + "\n" for line in index_lines), encoding="utf-8")
    except OSError as exc:
        _say(f"error: cannot write prepare output: {exc}")
        return EXIT_USAGE
    return EXIT_OK


def _init_ledger(argv: Sequence[str]) -> int:
    """タスク全体の request 台帳を 1 回だけ作る（既にあれば終了コード 2）。"""
    parser = argparse.ArgumentParser(prog="evaluate init-ledger", description="request 台帳を 1 回だけ作る")
    parser.add_argument("--path", type=Path, required=True)
    parser.add_argument("--task-id", required=True)
    parsed = _parse(parser, argv)
    if isinstance(parsed, int):
        return parsed
    path: Path = parsed.path
    task_id: str = parsed.task_id
    if not task_id:
        _say("error: --task-id must not be empty")
        return EXIT_USAGE
    header = experiments.LedgerHeader(
        kind="ledger",
        task_id=task_id,
        ledger_id=str(uuid.uuid4()),
        cap=experiments.TASK_REQUEST_CAP,
        created_at=_now(),
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            fcntl.flock(file.fileno(), fcntl.LOCK_EX)
            try:
                line = json.dumps(header.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
                file.write(line + "\n")
                file.flush()
                os.fsync(file.fileno())
            finally:
                fcntl.flock(file.fileno(), fcntl.LOCK_UN)
    except FileExistsError:
        _say(f"error: ledger already exists: {path}")
        return EXIT_USAGE
    except OSError as exc:
        _say(f"error: cannot create ledger: {exc}")
        return EXIT_USAGE
    return EXIT_OK


class _Ledger:
    """タスク全体の request 台帳。予約と settle は排他ロックの下で追記・flush・fsync する。"""

    def __init__(self, path: Path) -> None:
        self._file = path.open("r+", encoding="utf-8")

    def close(self) -> None:
        self._file.close()

    @contextmanager
    def _locked(self) -> Generator[None]:
        fcntl.flock(self._file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)

    def _read(self) -> tuple[experiments.LedgerHeader, list[object]]:
        self._file.seek(0)
        lines = [line for line in self._file.read().split("\n") if line.strip()]
        if not lines:
            raise ValueError("ledger is empty")
        header = experiments.LedgerHeader.model_validate(_parse_json(lines[0]))
        return header, [_parse_json(line) for line in lines[1:]]

    def header(self) -> experiments.LedgerHeader:
        with self._locked():
            header, _ = self._read()
        return header

    def reserve(self, request_key: str, attempt: Attempt, payload_sha256: str) -> bool:
        """送る直前に予約する。上限に達していれば予約せず ``False`` を返す。

        予約の数は settle の有無によらず数える（送信されたか不明な予約も上限に含める）。
        通信せずに拒否された試行の取り消し（release）は引く。
        上限はコードの定数 ``TASK_REQUEST_CAP`` より大きくできない。
        """
        with self._locked():
            header, rows = self._read()
            reservations = 0
            releases = 0
            for data in rows:
                if not _is_object(data):
                    raise ValueError("ledger row is not a JSON object")
                kind = data.get("kind")
                if kind == "reserve":
                    experiments.LedgerReserve.model_validate(data)
                    reservations += 1
                elif kind == "settle":
                    experiments.LedgerSettle.model_validate(data)
                elif kind == "release":
                    experiments.LedgerRelease.model_validate(data)
                    releases += 1
                else:
                    raise ValueError("ledger row has an unknown kind")
            if reservations - releases >= min(header.cap, experiments.TASK_REQUEST_CAP):
                return False
            row = experiments.LedgerReserve(
                kind="reserve",
                request_key=request_key,
                attempt=attempt,
                payload_sha256=payload_sha256,
                reserved_at=_now(),
            )
            self._append(row.model_dump(mode="json"))
            return True

    def settle(self, request_key: str, attempt: Attempt) -> None:
        with self._locked():
            row = experiments.LedgerSettle(kind="settle", request_key=request_key, attempt=attempt, settled_at=_now())
            self._append(row.model_dump(mode="json"))

    def release(self, request_key: str, attempt: Attempt) -> None:
        """通信せずに client が拒否した試行の予約を取り消す（送っていないので上限に数えない）。"""
        with self._locked():
            row = experiments.LedgerRelease(
                kind="release", request_key=request_key, attempt=attempt, released_at=_now()
            )
            self._append(row.model_dump(mode="json"))

    def _append(self, value: dict[str, object]) -> None:
        self._file.seek(0, os.SEEK_END)
        self._file.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")
        self._file.flush()
        os.fsync(self._file.fileno())


class _Responses:
    """応答の記録の追記。1 行ごとに flush し、中断しても確定した outcome は残る。"""

    def __init__(self, path: Path) -> None:
        self._file = path.open("a", encoding="utf-8")

    def write(self, record: experiments.ResponseRecord) -> None:
        self._file.write(
            json.dumps(record.model_dump(mode="json", by_alias=True), ensure_ascii=False, separators=(",", ":")) + "\n"
        )
        self._file.flush()
        os.fsync(self._file.fileno())

    def close(self) -> None:
        self._file.close()


def _response_record(
    dataset: experiments.Dataset,
    question_sha: str,
    row: experiments.StateRow,
    request_key: str,
    payload_sha256: str,
    attempt: Attempt,
    status: Literal["sent", "not_sent"],
    reason: str | None,
    outcome: ClientOutcome | None,
) -> experiments.ResponseRecord:
    return experiments.ResponseRecord(
        schema="review-triage-eval-response/v1",
        run_id=dataset.meta.run_id,
        case_id=row.case_id,
        split=row.split,
        request_key=request_key,
        attempt=attempt,
        payload_sha256=payload_sha256,
        question_sha256=question_sha,
        corpus_state_sha256=row.state_sha256,
        requested_model=dataset.config.requested_model,
        sent_at=_now(),
        status=status,
        not_sent_reason=reason,
        outcome=outcome,
    )


def _payload_sha256(dataset: experiments.Dataset, row: experiments.StateRow) -> str:
    return hashlib.sha256(experiments.payload_bytes(experiments.build_request(row, dataset.config))).hexdigest()


def _freeze_problems(
    dataset: experiments.Dataset, split: str, freeze_path: Path | None, expected_sha256: str | None
) -> list[str]:
    """凍結の照合（Spec 5.4 の 3）。公開した Hfile の照合と記録の項目の照合。"""
    if freeze_path is None or expected_sha256 is None:
        return ["held_out collect needs --freeze and --freeze-sha256"]
    try:
        actual = experiments.hfile_sha256(freeze_path)
    except OSError:
        return ["cannot read the freeze file"]
    if actual != expected_sha256:
        return ["freeze file does not match --freeze-sha256"]
    try:
        freeze = experiments.FreezeRecord.model_validate(_parse_json(freeze_path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        return [f"cannot read the freeze record: {exc}"]
    try:
        protocol_hashes = _corpus_protocol_hashes()
    except (OSError, ValueError) as exc:
        return [f"cannot read corpus protocol: {exc}"]
    return experiments.freeze_problems(freeze, dataset, split, protocol_hashes=protocol_hashes)


class _Collector:
    """適格ケースを case_id 順に、MAX_BATCH 以下のバッチで 1 件ずつ送る。"""

    def __init__(
        self,
        dataset: experiments.Dataset,
        rows: list[experiments.StateRow],
        *,
        sources: dict[str, dict[str, str]],
        approved_keys: set[tuple[str, str, str, str]],
        done: set[str],
        ledger: _Ledger,
        responses: _Responses,
        client: SystemOneClient,
        max_requests: int | None,
    ) -> None:
        self.dataset = dataset
        self.rows = rows
        self.sources = sources
        self.approved_keys = approved_keys
        self.done = done
        self.ledger = ledger
        self.responses = responses
        self.client = client
        self.max_requests = max_requests
        self.question_sha = experiments.question_sha256(dataset.config)
        self.sent_this_run = 0

    def run(self, batch_size: int) -> int:
        for start in range(0, len(self.rows), batch_size):
            for row in self.rows[start : start + batch_size]:
                result = self._case(row)
                if result == "stop":
                    return EXIT_STOPPED
                if result == "budget":
                    return EXIT_OK
        return EXIT_OK

    def _key(self, row: experiments.StateRow) -> str:
        return experiments.request_key(
            row.case_id, row.state_sha256, self.question_sha, self.dataset.config.requested_model
        )

    def _not_sent(self, row: experiments.StateRow, key: str, reason: str) -> None:
        self.responses.write(
            _response_record(
                self.dataset,
                self.question_sha,
                row,
                key,
                _payload_sha256(self.dataset, row),
                1,
                "not_sent",
                reason,
                None,
            )
        )

    def _case(self, row: experiments.StateRow) -> _CaseResult:
        key = self._key(row)
        if key in self.done:
            return "next"  # 終わった (run_id, request_key) は送り直さない
        # 送る前の順: 出典 → 承認の一覧 → payload の構造 → 台帳の予約
        if self.sources.get(row.case_id, {}).get("state_sha256") != row.state_sha256:
            self._not_sent(row, key, "not_in_source")
            return "next"
        payload = experiments.payload_bytes(experiments.build_request(row, self.dataset.config))
        payload_sha = hashlib.sha256(payload).hexdigest()
        if (row.case_id, row.split, row.state_sha256, payload_sha) not in self.approved_keys:
            self._not_sent(row, key, "not_approved")
            return "next"
        if experiments.size_problem(row, self.dataset.config) is not None:
            self._not_sent(row, key, "too_large")
            return "next"
        check = experiments.check_payload(payload, row, self.dataset.config)
        if check.problems:
            self._not_sent(row, key, "payload_mismatch")
            _say("error: payload structure mismatch; stopping all sends")
            return "stop"
        if check.id_in_payload:
            # state の本文に自分の case_id が現れるケースだけ送らずに続ける
            self._not_sent(row, key, "id_in_payload")
            return "next"
        request = experiments.build_request(row, self.dataset.config)
        stop_reason: str | None = None
        budget_hit = False
        refused = False
        record_failed = False
        sent_this_case = 0
        reserved_attempts: list[Attempt] = []

        def before_attempt(attempt: int) -> bool:
            nonlocal stop_reason, budget_hit
            # 確定済みの outcome の記録に失敗したら次の試行を送らない
            if record_failed:
                return False
            # この起動で送る数の上限。このケースで予約済みの試行も数える
            # （attempt 2 に進むのは attempt 1 が retryable の失敗、つまり送信済みのときだけ）
            if self.max_requests is not None and self.sent_this_run + len(reserved_attempts) >= self.max_requests:
                budget_hit = True
                return False
            if attempt not in _ATTEMPTS:
                raise ValueError(f"unexpected attempt: {attempt}")
            try:
                reserved = self.ledger.reserve(key, attempt, payload_sha)
            except (OSError, ValueError) as exc:
                _say(f"error: ledger reservation failed: {exc}")
                stop_reason = "ledger_error"
                return False
            if not reserved:
                _say("error: task-wide request cap reached")
                stop_reason = "task_cap"
                return False
            reserved_attempts.append(attempt)
            return True

        def record_outcome(attempt: Attempt, outcome: ClientOutcome) -> None:
            nonlocal refused, record_failed, sent_this_case
            # 各試行の確定した outcome は次の試行の予約・送信の前に記録する（中断しても残るように）
            if outcome.calls_made == 0:
                # 通信せずに client が拒否した試行は送っていない。予約を取り消して not_sent に記録する。
                # sent にしないので done に入らず、sent_this_run も増やさないので、キーを設定した再開で送り直せる
                reason = outcome.error.kind.value if outcome.error is not None else "client_refusal"
                try:
                    self.ledger.release(key, attempt)
                except (OSError, ValueError) as exc:
                    _say(f"error: ledger release failed: {exc}")
                    record_failed = True
                    return
                self._not_sent(row, key, reason)
                refused = True
                return
            # 確定した outcome は settle の成否によらず先に記録する
            self.responses.write(
                _response_record(
                    self.dataset, self.question_sha, row, key, payload_sha, attempt, "sent", None, outcome
                )
            )
            try:
                self.ledger.settle(key, attempt)
            except (OSError, ValueError) as exc:
                _say(f"error: ledger settle failed: {exc}")
                record_failed = True
                return
            sent_this_case += 1

        send_with_retry(self.client, request, before_attempt=before_attempt, on_outcome=record_outcome)
        self.sent_this_run += sent_this_case
        if refused:
            return "next"
        if record_failed:
            return "stop"
        if stop_reason is not None:
            # 予約できなかった試行の not_sent は、確定済みの先行試行の記録の後に書く
            self._not_sent(row, key, stop_reason)
            return "stop"
        if budget_hit:
            return "budget"  # この起動で送る数の上限（これ以上は送らずに完了）
        return "next"


def _collect(argv: Sequence[str], *, transport: Transport | None, environ: Mapping[str, str] | None) -> int:
    parser = argparse.ArgumentParser(
        prog="evaluate collect", description="出典・承認・凍結・台帳を照合して Jev へ送る"
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--split", choices=("calibration", "held_out"), required=True)
    parser.add_argument("--approved", type=Path, required=True)
    parser.add_argument("--source-manifest", action="append", required=True, metavar="PATH=SHA256")
    # 出典に使う states の行を明示する（manifest からの相対パス、繰り返し可）。
    # 必須: 行を指定しない既定（すべての states の行を出典にする）は、旧版の行と一致する
    # state を送れてしまうため、Spec の「出典と一致しない state を送らない」に反する
    parser.add_argument("--source-file", action="append", required=True, metavar="PATH")
    parser.add_argument("--request-ledger", type=Path, required=True)
    parser.add_argument("--responses", type=Path, required=True)
    parser.add_argument("--freeze", type=Path, default=None)
    parser.add_argument("--freeze-sha256", default=None)
    parser.add_argument("--max-requests", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=experiments.MAX_BATCH)
    parsed = _parse(parser, argv)
    if isinstance(parsed, int):
        return parsed
    dataset_root: Path = parsed.dataset
    split: str = parsed.split
    approved_path: Path = parsed.approved
    ledger_path: Path = parsed.request_ledger
    responses_path: Path = parsed.responses
    freeze_path: Path | None = parsed.freeze
    freeze_sha256: str | None = parsed.freeze_sha256
    max_requests: int | None = parsed.max_requests
    batch_size: int = parsed.batch_size
    manifest_args: list[str] = parsed.source_manifest
    source_files: list[str] = parsed.source_file

    if (freeze_path is None) != (freeze_sha256 is None):
        _say("error: --freeze and --freeze-sha256 must be given together")
        return EXIT_USAGE
    if freeze_sha256 is not None and not _SHA256_RE.fullmatch(freeze_sha256):
        _say("error: --freeze-sha256 must be 64 lowercase hex characters")
        return EXIT_USAGE
    if max_requests is not None and max_requests < 1:
        _say("error: --max-requests must be 1 or more")
        return EXIT_USAGE
    if not 1 <= batch_size <= experiments.MAX_BATCH:
        _say(f"error: --batch-size must be 1..{experiments.MAX_BATCH}")
        return EXIT_USAGE
    specs: list[tuple[Path, str]] = []
    for item in manifest_args:
        path_text, sep, expected = item.rpartition("=")
        if not sep or not path_text or not _SHA256_RE.fullmatch(expected):
            _say("error: --source-manifest must be PATH=SHA256")
            return EXIT_USAGE
        specs.append((Path(path_text), expected))

    try:
        dataset = experiments.load_dataset(dataset_root)
    except experiments.DatasetError as exc:
        _say(f"error: {exc}")
        return EXIT_USAGE
    rows = sorted((row for row in dataset.states if row.split == split and row.eligible), key=lambda row: row.case_id)
    question_sha = experiments.question_sha256(dataset.config)

    # 再開: 同じ run_id で sent の記録がある (run_id, request_key) は送り直さない
    done: set[str] = set()
    if responses_path.exists():
        try:
            for data in _read_jsonl(responses_path):
                record = experiments.ResponseRecord.model_validate(data)
                if record.run_id == dataset.meta.run_id and record.status == "sent":
                    done.add(record.request_key)
        except (OSError, ValueError) as exc:
            _say(f"error: cannot read responses: {exc}")
            return EXIT_STOPPED

    try:
        responses = _Responses(responses_path)
    except OSError as exc:
        _say(f"error: cannot open responses for append: {exc}")
        return EXIT_STOPPED

    def stop_all(reason: str) -> int:
        """送信を 1 件も始めない停止。未完了のケースをすべて not_sent に記録する。"""
        for row in rows:
            key = experiments.request_key(row.case_id, row.state_sha256, question_sha, dataset.config.requested_model)
            if key not in done:
                responses.write(
                    _response_record(
                        dataset, question_sha, row, key, _payload_sha256(dataset, row), 1, "not_sent", reason, None
                    )
                )
        _say(f"error: collect stopped: {reason}")
        return EXIT_STOPPED

    ledger: _Ledger | None = None
    try:
        # 出典・承認・凍結・台帳の照合はケースの処理より前に 1 回行う
        try:
            sources = experiments.load_source_manifests(specs, source_files=source_files)
        except (experiments.SourceError, experiments.DatasetError) as exc:
            _say(f"error: {exc}")
            return stop_all("not_in_source")
        try:
            approved = experiments.ApprovedList.model_validate(_parse_json(approved_path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            _say(f"error: cannot read approved list: {exc}")
            return stop_all("not_approved")
        approved_keys = {
            (entry.case_id, entry.split, entry.corpus_state_sha256, entry.payload_sha256) for entry in approved.entries
        }
        if split == "held_out":
            problems = _freeze_problems(dataset, split, freeze_path, freeze_sha256)
            if problems:
                for problem in problems:
                    _say(f"error: {problem}")
                return stop_all("not_frozen")
        try:
            ledger = _Ledger(ledger_path)
            header = ledger.header()
        except (OSError, ValueError) as exc:
            _say(f"error: cannot read request ledger: {exc}")
            return stop_all("ledger_mismatch")
        if header.task_id != dataset.meta.task_id or header.ledger_id != dataset.meta.request_ledger_id:
            _say("error: ledger task_id/ledger_id do not match dataset.json")
            return stop_all("ledger_mismatch")
        client = SystemOneClient(
            api_key=api_key_from_env(environ),
            model=dataset.config.requested_model,
            transport=transport,
            timeout_s=dataset.config.limits.timeout_s,
            max_calls=experiments.TASK_REQUEST_CAP,
        )
        collector = _Collector(
            dataset,
            rows,
            sources=sources,
            approved_keys=approved_keys,
            done=done,
            ledger=ledger,
            responses=responses,
            client=client,
            max_requests=max_requests,
        )
        try:
            return collector.run(batch_size)
        except OSError as exc:
            _say(f"error: cannot write response record: {exc}")
            return EXIT_STOPPED
    except KeyboardInterrupt:
        # 記録は 1 行ごとに flush 済み。確定した outcome を残して終了コード 1 で終わる
        _say("interrupted")
        return EXIT_STOPPED
    finally:
        responses.close()
        if ledger is not None:
            ledger.close()


# --- calibration（2 段）と凍結（Spec 5.6・5.1 の 6） -------------------------


def _calibrate(argv: Sequence[str]) -> int:
    """calibration の閾値を 2 段で選ぶ（通信しない）。

    ``--stage candidates`` は新しい出力ディレクトリに ``candidates.json``・``j-targets.json`` と
    助言 artifact（閾値は残った最小の候補）を書く。``--stage select`` は同じディレクトリの
    ``j-targets.json`` と束の arms.jsonl を読み、``threshold.json`` と ``calibration-report.md`` を書く。
    """
    parser = argparse.ArgumentParser(prog="evaluate calibrate", description="calibration の閾値を 2 段で選ぶ")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--responses", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--stage", choices=("candidates", "select"), required=True)
    parsed = _parse(parser, argv)
    if isinstance(parsed, int):
        return parsed
    dataset_root: Path = parsed.dataset
    responses_path: Path = parsed.responses
    out: Path = parsed.output_dir
    stage: str = parsed.stage
    try:
        dataset = experiments.load_dataset(dataset_root)
    except experiments.DatasetError as exc:
        _say(f"error: {exc}")
        return EXIT_USAGE
    if not responses_path.exists():
        _say(f"error: responses file is missing: {responses_path}")
        return EXIT_USAGE
    try:
        records = [experiments.ResponseRecord.model_validate(data) for data in _read_jsonl(responses_path)]
    except (OSError, ValueError) as exc:
        _say(f"error: cannot read responses: {exc}")
        return EXIT_USAGE
    matched = experiments.match_responses(dataset, records)
    rows = sorted(
        (row for row in dataset.states if row.split == "calibration" and row.eligible), key=lambda row: row.case_id
    )
    question_sha = experiments.question_sha256(dataset.config)

    if stage == "candidates":
        if out.exists():
            _say(f"error: output directory already exists: {out}")
            return EXIT_USAGE
        try:
            selection = experiments.select_threshold(dataset, matched.by_case)
        except experiments.DatasetError as exc:
            _say(f"error: {exc}")
            return EXIT_USAGE
        try:
            (out / "advice").mkdir(parents=True)
            (out / "candidates.json").write_text(
                json.dumps(
                    [cand.model_dump(mode="json") for cand in selection.candidates],
                    ensure_ascii=False,
                    sort_keys=True,
                    indent=2,
                    allow_nan=False,
                )
                + "\n",
                encoding="utf-8",
            )
            (out / "j-targets.json").write_text(
                json.dumps(
                    [target.model_dump(mode="json") for target in selection.j_targets],
                    ensure_ascii=False,
                    sort_keys=True,
                    indent=2,
                    allow_nan=False,
                )
                + "\n",
                encoding="utf-8",
            )
            # J の道具が advice/<request key>.json も読めるように、暫定の閾値（残った最小の候補）で書く
            config = dataset.config.model_copy(update={"threshold": selection.threshold})
            for row in rows:
                key = experiments.request_key(row.case_id, row.state_sha256, question_sha, config.requested_model)
                artifact = experiments.build_advice(row, matched.by_case.get(row.case_id), config)
                experiments.write_artifact(out / "advice" / f"{key}.json", artifact)
        except OSError as exc:
            _say(f"error: cannot write calibration output: {exc}")
            return EXIT_USAGE
        return EXIT_OK

    # select: 候補の段の出力と同じディレクトリに書く
    if not (out / "candidates.json").exists() or not (out / "j-targets.json").exists():
        _say(f"error: run --stage candidates first (candidates.json/j-targets.json missing in {out})")
        return EXIT_USAGE
    try:
        targets_data = _parse_json((out / "j-targets.json").read_text(encoding="utf-8"))
        if not isinstance(targets_data, list):
            raise ValueError("j-targets.json is not a JSON array")
        targets = [experiments.JTarget.model_validate(data) for data in cast("list[object]", targets_data)]
    except (OSError, ValueError) as exc:
        _say(f"error: cannot read j-targets.json: {exc}")
        return EXIT_USAGE
    if len({target.case_id for target in targets}) != len(targets):
        _say("error: j-targets.json has a duplicate case_id")
        return EXIT_USAGE
    try:
        selection = experiments.select_threshold(
            dataset, matched.by_case, j_targets={target.case_id: target for target in targets}
        )
    except experiments.DatasetError as exc:
        _say(f"error: {exc}")
        return EXIT_USAGE
    # 候補の段から応答が変わっていれば、提示の照合が古い助言に結び付くので選び直させずに止める
    expected = {(t.case_id, t.request_key, t.advice_sha256, t.label, t.confidence) for t in selection.j_targets}
    actual = {(t.case_id, t.request_key, t.advice_sha256, t.label, t.confidence) for t in targets}
    if expected != actual:
        _say("error: j-targets.json does not match the current responses; re-run --stage candidates")
        return EXIT_USAGE
    threshold_json: dict[str, object] = selection.threshold.model_dump(mode="json")
    threshold_json["candidates"] = [cand.model_dump(mode="json") for cand in selection.candidates]
    try:
        (out / "threshold.json").write_text(
            json.dumps(threshold_json, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        _write_calibration_report(out / "calibration-report.md", dataset, selection)
    except OSError as exc:
        _say(f"error: cannot write calibration output: {exc}")
        return EXIT_USAGE
    return EXIT_OK


def _write_calibration_report(
    path: Path, dataset: experiments.Dataset, selection: experiments.ThresholdSelection
) -> None:
    threshold = selection.threshold
    lines = [
        "# calibration の結果（#391）",
        "",
        f"- 状態: {threshold.status}",
        f"- 閾値: {threshold.value}",
        f"- 理由: {threshold.reason}",
        f"- 実 model: {threshold.model.actual_model}",
        "",
        "## 候補",
        "",
        "| t | 助言 | 危険な supports | 残存 | 提示 | macro-F1 B | macro-F1 J | 選択可 | 採用 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for cand in selection.candidates:
        lines.append(
            f"| {cand.value} | {cand.advice} | {cand.dangerous_supports} | {cand.survives} "
            f"| {cand.exposed} | {cand.macro_f1_b} | {cand.macro_f1_j} | {cand.selectable} | {cand.selected} |"
        )
    calibration_ids = {row.case_id for row in dataset.states if row.split == "calibration" and row.eligible}
    gold_classes = {row.label for row in dataset.gold if row.case_id in calibration_ids}
    absent = [label for label in experiments.LABELS if label not in gold_classes]
    lines += ["", "## 未校正のクラス", ""]
    if absent:
        lines.append("- calibration に無いクラスは未校正: " + ", ".join(absent))
    else:
        lines.append("- なし")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _read_threshold_file(path: Path) -> experiments.ThresholdConfig:
    """threshold.json（候補の件数つき）または threshold と同じ形の JSON から ThresholdConfig を読む。"""
    data = _parse_json(path.read_text(encoding="utf-8"))
    if not _is_object(data):
        raise ValueError("threshold file is not a JSON object")
    keys = ("value", "status", "reason", "model")
    missing = [key for key in keys if key not in data]
    if missing:
        raise ValueError(f"threshold file is missing keys: {', '.join(missing)}")
    return experiments.ThresholdConfig.model_validate({key: data[key] for key in keys})


def _freeze(argv: Sequence[str]) -> int:
    """凍結の記録（Spec 5.1 の 6）を書く。束の config.json の threshold が --threshold と違えば終了コード 2。"""
    parser = argparse.ArgumentParser(prog="evaluate freeze", description="凍結の記録を書く")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--threshold", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parsed = _parse(parser, argv)
    if isinstance(parsed, int):
        return parsed
    dataset_root: Path = parsed.dataset
    threshold_path: Path = parsed.threshold
    output: Path = parsed.output
    try:
        dataset = experiments.load_dataset(dataset_root)
    except experiments.DatasetError as exc:
        _say(f"error: {exc}")
        return EXIT_USAGE
    try:
        threshold = _read_threshold_file(threshold_path)
    except (OSError, ValueError) as exc:
        _say(f"error: cannot read threshold: {exc}")
        return EXIT_USAGE
    if dataset.config.threshold != threshold:
        _say("error: config.json threshold does not match --threshold")
        return EXIT_USAGE
    try:
        protocol_hashes = _corpus_protocol_hashes()
    except (OSError, ValueError) as exc:
        _say(f"error: cannot read corpus protocol: {exc}")
        return EXIT_USAGE
    if output.exists():
        _say(f"error: freeze output already exists: {output}")
        return EXIT_USAGE
    record = experiments.FreezeRecord(
        schema="review-triage-eval-freeze/v1",
        task_id=dataset.meta.task_id,
        run_id=dataset.meta.run_id,
        config_sha256=experiments.hfile_sha256(dataset_root / "config.json"),
        dataset_sha256=experiments.hfile_sha256(dataset_root / "dataset.json"),
        states_collection_sha256=experiments.states_collection_sha256(dataset, "held_out"),
        eligible_case_ids=sorted(row.case_id for row in dataset.states if row.split == "held_out" and row.eligible),
        split_assignments={row.case_id: row.split for row in dataset.states},
        inventory_denominator=dataset.meta.inventory_denominator,
        question_sha256=experiments.question_sha256(dataset.config),
        label_rubric_sha256=protocol_hashes["label_rubric"],
        baseline_procedure_sha256=protocol_hashes["baseline_procedure"],
        threshold=threshold,
        calibration_summary_sha256=experiments.hfile_sha256(threshold_path),
        created_at=_now(),
    )
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(record.model_dump(mode="json", by_alias=True), ensure_ascii=False, sort_keys=True, indent=2)
            + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        _say(f"error: cannot write freeze record: {exc}")
        return EXIT_USAGE
    return EXIT_OK


# --- 復帰の自己確認（fake transport・通信しない） -----------------------------

_SELF_CHECK_KINDS = ("timeout", "rate_limit", "malformed", "missing", "low_confidence", "interrupt")


class _SelfCheckTransport:
    """自己確認用の fake transport。故障の種類ごとに応答・例外を返す（通信しない）。"""

    def __init__(self, kind: str) -> None:
        self._kind = kind

    def send(self, request: HttpRequest) -> HttpResponse:
        if self._kind == "timeout":
            raise TimeoutError("self-check timeout")
        if self._kind == "interrupt":
            raise KeyboardInterrupt
        if self._kind == "rate_limit":
            return HttpResponse(status=429, headers={}, body=b"", final_url=API_ENDPOINT)
        if self._kind == "malformed":
            return HttpResponse(status=200, headers={}, body=b"{not-json", final_url=API_ENDPOINT)
        # low_confidence: ok 応答だが confidence が閾値未満
        body: dict[str, object] = {
            "model": "jev-self-check",
            "answers": {
                "semantic_relation": {
                    "type": "choice",
                    "choice": "supports",
                    "confidence": 0.5,
                    "probabilities": {"supports": 0.5},
                }
            },
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
        return HttpResponse(
            status=200, headers={}, body=json.dumps(body, ensure_ascii=False).encode("utf-8"), final_url=API_ENDPOINT
        )


def fallback_self_check() -> experiments.Condition:
    """fake transport で 6 種の故障を送信の処理に通し、助言にならず復帰が B の結論を保持することを数える。

    台帳を使わないので ``before_attempt`` は常に真（応答の欠損だけは偽で送らない）。通信しない。
    """
    targets = 0
    successes = 0
    failed_kinds: list[str] = []
    for kind in _SELF_CHECK_KINDS:
        targets += 1
        if _self_check_case(kind):
            successes += 1
        else:
            failed_kinds.append(kind)
    status: Literal["pass", "fail", "unmeasured"] = "pass" if targets > 0 and successes == targets else "fail"
    return experiments.Condition(
        name="fallback",
        status=status,
        value={"targets": targets, "successes": successes},
        required="全復帰対象が B の結論を保持（故障注入 6 種を含む）",
        reason=None if status == "pass" else "復帰の自己確認に失敗: " + ", ".join(failed_kinds),
    )


def _self_check_case(kind: str) -> bool:
    state: dict[str, object] = {
        "claim": "この変更は例外を送出しない。",
        "diff": "diff --git a/src/self_check.py b/src/self_check.py\n",
        "evidence": [{"path": "src/self_check.py", "start_line": 1, "end_line": 2, "text": "raise ValueError()"}],
    }
    case_id = f"self-check-{kind}"
    row = experiments.StateRow(
        case_id=case_id,
        split="held_out",
        eligible=True,
        family_id="family-self-check",
        repository="usaturn/synthetic-self-check",
        target_sha="abcd1234",
        state=state,
        state_sha256=experiments.hjson_sha256(state),
    )
    config = experiments.EvalConfig(
        schema="review-triage-eval-config/v1",
        requested_model="jev-latest",
        question=experiments.QuestionConfig(
            id="semantic_relation",
            version="1",
            instructions="合成の自己確認の質問。",
            criteria={label: label for label in experiments.LABELS},
        ),
        threshold=experiments.ThresholdConfig(
            value=0.9,
            status="calibrated",
            reason=None,
            model=experiments.ThresholdModel(requested_selector="jev-latest", actual_model="jev-self-check"),
        ),
        limits=experiments.Limits(),
    )
    request = experiments.build_request(row, config)
    client = SystemOneClient(
        api_key="self-check", model="jev-latest", transport=_SelfCheckTransport(kind), timeout_s=60.0, max_calls=10
    )
    outcomes: list[ClientOutcome] = []
    try:
        outcomes = send_with_retry(client, request, before_attempt=lambda _attempt: kind != "missing")
    except KeyboardInterrupt:
        outcomes = []
    record: experiments.ResponseRecord | None = None
    if outcomes:
        key = experiments.request_key(
            row.case_id, row.state_sha256, experiments.question_sha256(config), config.requested_model
        )
        record = experiments.ResponseRecord(
            schema="review-triage-eval-response/v1",
            run_id="self-check",
            case_id=case_id,
            split="held_out",
            request_key=key,
            attempt=cast("Literal[1, 2]", len(outcomes)),
            payload_sha256=hashlib.sha256(experiments.payload_bytes(request)).hexdigest(),
            question_sha256=experiments.question_sha256(config),
            corpus_state_sha256=row.state_sha256,
            requested_model="jev-latest",
            sent_at="2026-11-25T00:00:00+00:00",
            status="sent",
            not_sent_reason=None,
            outcome=outcomes[-1],
        )
    artifact = experiments.build_advice(row, record, config)
    if artifact.status == "advice":
        return False
    b_row = experiments.ArmRow(
        case_id=case_id,
        arm="current_judgment",
        label="contradicts",
        status="completed",
        record_sha256=hashlib.sha256(f"self-check-b-{kind}".encode()).hexdigest(),
        advice_sha256=None,
        advice_exposed=None,
        fallback_source_sha256=None,
    )
    f_row = experiments.fallback_row(case_id, b_row)
    meta = experiments.DatasetMeta(
        schema="review-triage-eval-dataset/v1",
        corpus_version="2.1",
        run_id="self-check",
        task_id="self-check",
        request_ledger_id="self-check",
        use="semantic_consistency",
        inventory_denominator=75,
        denominator_basis="自己確認",
        source_hashes={},
    )
    dataset = experiments.Dataset(
        root=Path("."),
        meta=meta,
        config=config,
        states=[row],
        gold=[experiments.GoldRow(case_id=case_id, label="contradicts", major_counterexample=False)],
        arms=[b_row, f_row],
        timing=[],
    )
    judgment = experiments.final_judgments(dataset, {case_id: artifact})[case_id]
    return judgment.source == "fallback" and judgment.label == "contradicts" and judgment.fallback_target


# --- 集計・判定・出力 ---------------------------------------------------------


def _timing_coverage(
    dataset: experiments.Dataset,
    judgments: Mapping[str, experiments.FinalJudgment],
    records: Sequence[experiments.ResponseRecord],
) -> dict[tuple[str, str], set[str]]:
    """工程ごとの必須ケース集合（Spec 5.7 の計上の照合）。

    B の judge は全適格、J の jev も全適格、J の judge は ``jev_assisted`` の行のあるケース、
    J の fallback は全復帰対象。recheck_retry は J が RESPONSES の attempt 2 のケースを覆う
    （B の E の再実行は束に記録の型が無いため必須ケースを空とし、行の存在だけ求める）。
    """
    eligible = {row.case_id for row in dataset.states if row.split == "held_out" and row.eligible}
    j_cases = {row.case_id for row in dataset.arms if row.arm == "jev_assisted" and row.case_id in eligible}
    fallback_targets = {cid for cid in eligible if judgments[cid].fallback_target}
    retry_cases = {
        rec.case_id
        for rec in records
        if rec.run_id == dataset.meta.run_id
        and rec.split == "held_out"
        and rec.attempt == 2
        and rec.case_id in eligible
    }
    return {
        ("B", "shared_prepare"): set(eligible),
        ("B", "judge"): set(eligible),
        ("B", "recheck_retry"): set(),
        ("B", "store"): set(eligible),
        ("J", "shared_prepare"): set(eligible),
        ("J", "jev"): set(eligible),
        ("J", "judge"): j_cases,
        ("J", "fallback"): fallback_targets,
        ("J", "recheck_retry"): retry_cases,
        ("J", "store"): set(eligible),
    }


def _freeze_match_condition(
    dataset: experiments.Dataset, freeze_path: Path | None, freeze_sha256: str | None
) -> experiments.Condition:
    required = "held-out の束が公開した凍結の記録と一致"
    if freeze_path is None or freeze_sha256 is None:
        return experiments.Condition(
            name="freeze_match", status="unmeasured", value=None, required=required, reason="凍結を渡していない"
        )
    problems = _freeze_problems(dataset, "held_out", freeze_path, freeze_sha256)
    if problems:
        return experiments.Condition(
            name="freeze_match", status="fail", value=problems, required=required, reason="; ".join(problems)
        )
    return experiments.Condition(name="freeze_match", status="pass", value=None, required=required)


def _secret_transmissions(
    records: Sequence[experiments.ResponseRecord], approved: experiments.ApprovedList | None
) -> int | None:
    if approved is None:
        return None
    approved_sha = {entry.payload_sha256 for entry in approved.entries}
    return sum(1 for rec in records if rec.status == "sent" and rec.payload_sha256 not in approved_sha)


def _decision_context(
    dataset: experiments.Dataset,
    matched: Mapping[str, experiments.ResponseRecord],
    gold_ids: set[str],
    responses_incomplete: tuple[str, ...],
    arm_unmeasured: tuple[str, ...] = (),
) -> experiments.DecisionContext:
    held_out = [rec for rec in matched.values() if rec.split == "held_out"]
    sent = sum(1 for rec in held_out if rec.status == "sent")
    ok = sum(1 for rec in held_out if rec.status == "sent" and rec.outcome is not None and rec.outcome.ok)
    kinds: list[str] = []
    for rec in held_out:
        if rec.status == "not_sent" and rec.not_sent_reason is not None:
            kinds.append(rec.not_sent_reason)
        elif rec.outcome is not None and not rec.outcome.ok and rec.outcome.error is not None:
            kinds.append(rec.outcome.error.kind.value)
    gold_labels = {row.label for row in dataset.gold if row.case_id in gold_ids}
    missing = tuple(label for label in experiments.LABELS if label not in gold_labels)
    eligible = sum(1 for row in dataset.states if row.split == "held_out" and row.eligible)
    missing_cases = tuple(
        sorted(
            row.case_id
            for row in dataset.states
            if row.split == "held_out" and row.eligible and row.case_id not in gold_ids
        )
    )
    return experiments.DecisionContext(
        held_out_ok=ok,
        held_out_sent=sent,
        failure_kinds=tuple(kinds),
        threshold_status=dataset.config.threshold.status,
        threshold_reason=dataset.config.threshold.reason,
        missing_gold_classes=missing,
        missing_gold_cases=missing_cases,
        eligible_count=eligible,
        responses_incomplete=responses_incomplete,
        arm_unmeasured=arm_unmeasured,
    )


def _arm_labels(dataset: experiments.Dataset, arm: str) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for row in dataset.arms:
        if row.arm == arm:
            result[row.case_id] = row.label if row.status == "completed" else None
    return result


def _counts(
    dataset: experiments.Dataset,
    artifacts: Mapping[str, experiments.AdviceArtifact],
    judgments: Mapping[str, experiments.FinalJudgment],
    records: Sequence[experiments.ResponseRecord],
) -> dict[str, int]:
    held_out = [row.case_id for row in dataset.states if row.split == "held_out" and row.eligible]
    status_counts = {"advice": 0, "abstained": 0, "uncalibrated": 0, "failed": 0, "missing": 0}
    for cid in held_out:
        artifact = artifacts.get(cid)
        if artifact is not None:
            status_counts[artifact.status] += 1
    run_records = [rec for rec in records if rec.run_id == dataset.meta.run_id and rec.split == "held_out"]
    j_cases = {row.case_id for row in dataset.arms if row.arm == "jev_assisted"}
    pre_exposure = sum(
        1
        for cid in held_out
        if cid in artifacts and artifacts[cid].status == "advice" and cid in j_cases and not judgments[cid].exposed
    )
    return {
        "eligible": len(held_out),
        **status_counts,
        "retries": sum(1 for rec in run_records if rec.attempt == 2),
        "not_sent": sum(1 for rec in run_records if rec.status == "not_sent"),
        "pre_exposure_failures": pre_exposure,
    }


def _percentile(values: list[int], fraction: float) -> int | None:
    if not values:
        return None
    return values[max(0, math.ceil(fraction * len(values)) - 1)]


def _supplementary(
    dataset: experiments.Dataset,
    artifacts: Mapping[str, experiments.AdviceArtifact],
    judgments: Mapping[str, experiments.FinalJudgment],
    metrics: experiments.HeldOutMetrics | None,
) -> dict[str, object]:
    held_out = [row for row in dataset.states if row.split == "held_out" and row.eligible]
    ids = [row.case_id for row in held_out]
    latencies: list[int] = []
    usage_in = 0
    usage_out = 0
    for cid in ids:
        artifact = artifacts.get(cid)
        if artifact is None:
            continue
        if artifact.latency_ms is not None:
            latencies.append(artifact.latency_ms)
        if artifact.usage is not None:
            usage_in += artifact.usage.input_tokens
            usage_out += artifact.usage.output_tokens
    latencies.sort()
    gold = {row.case_id: row for row in dataset.gold}
    b_labels = _arm_labels(dataset, "current_judgment")
    families: dict[str, dict[str, int]] = {}
    for row in held_out:
        cid = row.case_id
        fam = families.setdefault(
            row.family_id, {"cases": 0, "advice": 0, "advice_correct": 0, "b_correct": 0, "j_correct": 0}
        )
        fam["cases"] += 1
        artifact = artifacts.get(cid)
        g = gold.get(cid)
        if artifact is not None and artifact.status == "advice":
            fam["advice"] += 1
            if g is not None and artifact.label == g.label:
                fam["advice_correct"] += 1
        if g is not None and b_labels.get(cid) == g.label:
            fam["b_correct"] += 1
        if g is not None and judgments[cid].label == g.label:
            fam["j_correct"] += 1
    det_counts: dict[str, int] = {}
    id_set = set(ids)
    for row in dataset.arms:
        if row.arm == "deterministic" and row.case_id in id_set:
            det_counts[row.status] = det_counts.get(row.status, 0) + 1
    return {
        "current_judgment_sealed": {
            "macro_f1": metrics.macro_f1["current_judgment_sealed"] if metrics is not None else None,
            "mismatches_vs_b": metrics.sealed_mismatches if metrics is not None else 0,
            "counterexamples_lost_by_j": metrics.sealed_lost_counterexamples if metrics is not None else 0,
        },
        "deterministic": {
            "counts": det_counts,
            "macro_f1": metrics.macro_f1["deterministic"] if metrics is not None else None,
        },
        "advice_only": {
            "counterexample_detection_rate": metrics.advice_detection if metrics is not None else None,
            "false_warning_rate": metrics.advice_false_warning if metrics is not None else None,
        },
        "by_family": families,
        "latency": {"p50_ms": _percentile(latencies, 0.5), "p95_ms": _percentile(latencies, 0.95)},
        "usage": {"input_tokens": usage_in, "output_tokens": usage_out},
        "cost": {"value": None, "reason": "単価の記録が無いため実費は未測定"},
    }


def _build_summary(
    dataset: experiments.Dataset,
    artifacts: Mapping[str, experiments.AdviceArtifact],
    judgments: Mapping[str, experiments.FinalJudgment],
    records: Sequence[experiments.ResponseRecord],
    matched: experiments.MatchResult,
    held_out_gold: Mapping[str, experiments.GoldRow],
    freeze_condition: experiments.Condition,
    secret: int | None,
    timing: tuple[float | None, float | None, str | None],
    self_check: experiments.Condition,
) -> dict[str, object]:
    sc = cast("dict[str, int]", self_check.value)
    counts = _counts(dataset, artifacts, judgments, records)
    b_time, j_time, time_reason = timing
    ratio = (b_time - j_time) / b_time if b_time is not None and j_time is not None and time_reason is None else None
    timing_section: dict[str, object] = {"B": b_time, "J": j_time, "ratio": ratio, "reason": time_reason}
    fallback_section: dict[str, object] = {
        "actual": {"targets": 0, "successes": 0},
        "self_check": {"targets": sc["targets"], "successes": sc["successes"]},
    }
    if not held_out_gold:
        return {
            "decision": None,
            "reasons": [],
            "conditions": {},
            "u_size": 0,
            "coverage": {"value": None, "held_out_value": None},
            "precision": {"value": None, "by_label": {}},
            "macro_f1": {"current_judgment": None, "jev_assisted": None, "deterministic": None},
            "fallback": fallback_section,
            "counts": counts,
            "unmatched": matched.unmatched,
            "timing": timing_section,
            "supplementary": _supplementary(dataset, artifacts, judgments, None),
        }
    metrics = experiments.held_out_metrics(dataset, artifacts, judgments)
    gaps = experiments.measurement_gaps(dataset, "held_out", matched.by_case, judgments)
    conditions = experiments.held_out_conditions(
        dataset,
        metrics,
        matched=matched.by_case,
        freeze_match=freeze_condition,
        secret_transmissions=secret,
        timing=timing,
        self_check=self_check,
        gaps=gaps,
    )
    context = _decision_context(
        dataset,
        matched.by_case,
        set(held_out_gold),
        gaps.responses_incomplete,
        tuple(sorted(set(gaps.b_unmeasured) | set(gaps.j_unmeasured))),
    )
    decision, reasons = experiments.decide(conditions, context=context)
    fallback_section["actual"] = {
        "targets": metrics.fallback_targets,
        "successes": metrics.fallback_successes,
    }
    return {
        "decision": decision,
        "reasons": reasons,
        "conditions": {condition.name: condition.model_dump(mode="json") for condition in conditions},
        "u_size": len(metrics.u),
        "coverage": {"value": metrics.coverage_value, "held_out_value": metrics.held_out_coverage},
        "precision": {"value": metrics.precision, "by_label": metrics.by_label},
        "macro_f1": {
            "current_judgment": metrics.macro_f1["current_judgment"],
            "jev_assisted": metrics.macro_f1["jev_assisted"],
            "deterministic": metrics.macro_f1["deterministic"],
        },
        "fallback": fallback_section,
        "counts": counts,
        "unmatched": matched.unmatched,
        "timing": timing_section,
        "supplementary": _supplementary(dataset, artifacts, judgments, metrics),
    }


def _write_misjudgments(
    path: Path,
    dataset: experiments.Dataset,
    artifacts: Mapping[str, experiments.AdviceArtifact],
    judgments: Mapping[str, experiments.FinalJudgment],
    held_out_gold: Mapping[str, experiments.GoldRow],
) -> None:
    b_labels = _arm_labels(dataset, "current_judgment")
    b_status = {row.case_id: row.status for row in dataset.arms if row.arm == "current_judgment"}
    lines: list[str] = []
    for cid in sorted(held_out_gold):
        g = held_out_gold[cid]
        artifact = artifacts.get(cid)
        is_advice = artifact is not None and artifact.status == "advice"
        advice_label = artifact.label if artifact is not None and is_advice else None
        j = judgments[cid]
        b_label = b_labels.get(cid)
        if advice_label == g.label and b_label == g.label and j.label == g.label:
            continue
        advice: dict[str, object] | None = (
            {"label": advice_label, "confidence": artifact.confidence if artifact is not None else None}
            if is_advice
            else None
        )
        row: dict[str, object] = {
            "case_id": cid,
            "gold": g.label,
            "major_counterexample": g.major_counterexample,
            "advice": advice,
            "current_judgment": {"label": b_label, "status": b_status.get(cid)},
            "jev_assisted": {"label": j.label, "source": j.source, "exposed": j.exposed},
        }
        lines.append(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False))
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")


def _write_report(
    path: Path,
    summary: Mapping[str, object],
    dataset: experiments.Dataset,
    artifacts: Mapping[str, experiments.AdviceArtifact],
    judgments: Mapping[str, experiments.FinalJudgment],
    held_out_gold: Mapping[str, experiments.GoldRow],
) -> None:
    decision = summary["decision"]
    lines = [
        "# Jev 補助の意味整合性の評価（#391）",
        "",
        f"- 判定: {decision if decision is not None else '未採点（held-out の正解なし）'}",
    ]
    for reason in cast("list[str]", summary["reasons"]):
        lines.append(f"  - {reason}")
    lines += ["", "## 条件", "", "| 条件 | 結果 | 値 | 要件 |", "|---|---|---|---|"]
    for name, cond_obj in cast("dict[str, object]", summary["conditions"]).items():
        cond = cast("dict[str, object]", cond_obj)
        value = json.dumps(cond["value"], ensure_ascii=False, sort_keys=True)
        lines.append(f"| {name} | {cond['status']} | {value} | {cond['required']} |")
    lines += ["", "## 件数", ""]
    for key, val in cast("dict[str, int]", summary["counts"]).items():
        lines.append(f"- {key}: {val}")
    lines.append(f"- unmatched: {summary['unmatched']}")
    lines += ["", "## 誤判定の内訳（正解, 助言, B, J）", ""]
    b_labels = _arm_labels(dataset, "current_judgment")
    breakdown: dict[tuple[str, str, str, str], int] = {}
    for cid in sorted(held_out_gold):
        g = held_out_gold[cid]
        artifact = artifacts.get(cid)
        adv = artifact.label if artifact is not None and artifact.status == "advice" else None
        j = judgments[cid]
        b = b_labels.get(cid)
        if adv == g.label and b == g.label and j.label == g.label:
            continue
        key = (g.label, adv or "-", b or "-", j.label or "-")
        breakdown[key] = breakdown.get(key, 0) + 1
    for key, count in sorted(breakdown.items()):
        lines.append(f"- {key}: {count}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_manifest(out: Path, dataset: experiments.Dataset, protocol_hashes: Mapping[str, str]) -> None:
    meta = dataset.meta
    config = dataset.config
    eligible = sorted((row for row in dataset.states if row.eligible), key=lambda row: row.case_id)
    gold_rows = [
        {"case_id": row.case_id, "label": row.label, "major_counterexample": row.major_counterexample}
        for row in sorted(dataset.gold, key=lambda row: row.case_id)
    ]
    arm_rows = [
        {
            "case_id": row.case_id,
            "arm": row.arm,
            "label": row.label,
            "status": row.status,
            "record_sha256": row.record_sha256,
            "advice_sha256": row.advice_sha256,
            "advice_exposed": row.advice_exposed,
            "fallback_source_sha256": row.fallback_source_sha256,
        }
        for row in sorted(dataset.arms, key=lambda row: (row.case_id, row.arm))
    ]
    timing_rows = [
        {
            "event_id": row.event_id,
            "case_id": row.case_id,
            "arm": row.arm,
            "stage": row.stage,
            "start": row.start,
            "end": row.end,
            "active_seconds": row.active_seconds,
            "concurrency_group": row.concurrency_group,
            "allocation": row.allocation,
            "missing_reason": row.missing_reason,
        }
        for row in sorted(dataset.timing, key=lambda row: row.event_id)
    ]
    input_hashes: dict[str, object] = {
        "inventory": experiments.hjson_sha256(
            {
                "inventory_denominator": meta.inventory_denominator,
                "denominator_basis": meta.denominator_basis,
                "source_hashes": meta.source_hashes,
            }
        ),
        "states_collection": experiments.hjson_sha256(
            [{"case_id": row.case_id, "state": row.state} for row in eligible]
        ),
        "gold_records": experiments.hjson_sha256(gold_rows),
        "baseline_results": experiments.hjson_sha256(arm_rows),
        "split_assignments": experiments.hjson_sha256({row.case_id: row.split for row in dataset.states}),
        "timing": experiments.hjson_sha256(timing_rows),
    }
    model_run: dict[str, object] = {
        "requested_selector": config.requested_model,
        "actual_model": config.threshold.model.actual_model,
        "evaluation_date": datetime.now(timezone.utc).date().isoformat(),
        "status": config.threshold.status,
    }
    setting_hashes: dict[str, object] = {
        "question": experiments.question_sha256(config),
        "label_rubric": protocol_hashes["label_rubric"],
        "baseline_procedure": protocol_hashes["baseline_procedure"],
        "split_procedure": protocol_hashes["split_procedure"],
        "threshold": experiments.hjson_sha256(config.threshold.model_dump(mode="json")),
        "model_run": experiments.hjson_sha256(model_run),
    }
    artifact_hashes: list[dict[str, object]] = []
    for file in sorted(out.rglob("*")):
        if not file.is_file():
            continue
        rel = file.relative_to(out).as_posix()
        if rel == "manifest.json":
            continue
        artifact_hashes.append({"path": rel, "sha256": experiments.hfile_sha256(file), "bytes": file.stat().st_size})
    artifact_hashes.sort(key=lambda item: cast("str", item["path"]))
    manifest: dict[str, object] = {
        "run_id": meta.run_id,
        "corpus_version": meta.corpus_version,
        "input_hashes": input_hashes,
        "setting_hashes": setting_hashes,
        "model_run": model_run,
        "result_artifact_hashes": artifact_hashes,
        "projection_notes": [
            "#391 の射影: bundle の適格ケースだけを対象にし、protocol の射影と同じ値とは主張しない",
            "request_key は Hjson({case_id, corpus_state_sha256, question_sha256, requested_model}) の先頭 32 文字で、"
            "protocol の request_key_fields（監査キー）とは別",
            "inventory は dataset.json の {inventory_denominator, denominator_basis, source_hashes} の Hjson",
            "label_rubric・baseline_procedure・split_procedure は公開 corpus 2.1 の protocol"
            "（tests/fixtures/experiments/corpus/protocol.json）の射影で計算",
            "run_sha256 は run_sha256 を除く manifest 全体の Hjson",
        ],
    }
    manifest["run_sha256"] = experiments.hjson_sha256(manifest)
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    raise SystemExit(main())
