"""評価（#391）の CLI と入出力・送信。

純粋な処理（型・hash・出典・凍結・payload の照合・応答の照合・助言）は ``experiments.py`` が持つ。
このモジュールはサブコマンド ``prepare`` / ``init-ledger`` / ``collect`` と既定の評価（オフライン）を実装する。
台帳の予約と settle は ``fcntl.flock`` の排他ロックの下で追記・flush・fsync する。
キーは ``client.api_key_from_env`` で ``TYPESAFE_API_KEY`` だけから読み、出力・ログ・例外の文に出さない。
終了コード: 0 = 完了、1 = 安全違反か上限で停止、2 = 入力の誤り。
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, NoReturn, TypeGuard

from tools.review_triage import experiments
from tools.review_triage.client import SystemOneClient, api_key_from_env
from tools.review_triage.models import ClientOutcome, SystemOneRequest, Transport

EXIT_OK = 0
EXIT_STOPPED = 1
EXIT_USAGE = 2

Attempt = Literal[1, 2]
_ATTEMPTS: tuple[Attempt, ...] = (1, 2)
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_CaseResult = Literal["next", "stop", "budget"]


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
    client: SystemOneClient, request: SystemOneRequest, *, before_attempt: Callable[[int], bool]
) -> list[ClientOutcome]:
    """各試行の前に ``before_attempt(attempt)``（attempt は 1 か 2）を呼び、偽なら送らずに終える。

    1 回送り、retryable の失敗なら 1 回だけ送り直す（attempt 2 まで）。再試行の規則はこの関数だけに置く。
    台帳の予約は呼び出し側が ``before_attempt`` の中で行う（台帳の無い自己確認では常に真を返す関数を渡す）。
    試行ごとの outcome を返す。
    """
    outcomes: list[ClientOutcome] = []
    for attempt in _ATTEMPTS:
        if not before_attempt(attempt):
            break
        outcome = client.evaluate(request)
        outcomes.append(outcome)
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
    return _default_evaluation(args, transport=transport, environ=environ)


def _default_evaluation(args: Sequence[str], *, transport: Transport | None, environ: Mapping[str, str] | None) -> int:
    """既定の評価（オフライン）: 応答を照合し、助言 artifact と J の対象の一覧を書く。通信しない。

    この段階では ``O/advice/<request key>.json`` と ``O/j-targets.json`` を書く。
    ``--freeze`` / ``--approved`` は受け付けるが、凍結の照合の結果（``freeze_match``）と
    秘密送信の集計は判定を持つ後段の工程で使う。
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

    matched = experiments.match_responses(dataset, records)
    question_sha = experiments.question_sha256(dataset.config)
    rows = sorted((row for row in dataset.states if row.eligible), key=lambda row: row.case_id)
    j_targets: list[dict[str, object]] = []
    try:
        (out / "advice").mkdir(parents=True)
        for row in rows:
            key = experiments.request_key(row.case_id, row.state_sha256, question_sha, dataset.config.requested_model)
            artifact = experiments.build_advice(row, matched.by_case.get(row.case_id), dataset.config)
            experiments.write_artifact(out / "advice" / f"{key}.json", artifact)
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
    return experiments.freeze_problems(freeze, dataset, split)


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
        reserved_attempts: list[Attempt] = []

        def before_attempt(attempt: int) -> bool:
            nonlocal stop_reason, budget_hit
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

        outcomes = send_with_retry(self.client, request, before_attempt=before_attempt)
        for index, outcome in enumerate(outcomes):
            attempt = _ATTEMPTS[index]
            if outcome.calls_made == 0:
                # 通信せずに client が拒否した試行は送っていない。予約を取り消して not_sent に記録する。
                # sent にしないので done に入らず、sent_this_run も増やさないので、キーを設定した再開で送り直せる
                reason = outcome.error.kind.value if outcome.error is not None else "client_refusal"
                try:
                    self.ledger.release(key, attempt)
                except (OSError, ValueError) as exc:
                    _say(f"error: ledger release failed: {exc}")
                    return "stop"
                self._not_sent(row, key, reason)
                return "next"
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
                return "stop"
            self.sent_this_run += 1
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


if __name__ == "__main__":
    raise SystemExit(main())
