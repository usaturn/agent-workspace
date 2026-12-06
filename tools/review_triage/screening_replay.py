"""Jev のふるいを過去の fix_check の記録で再生し、結果を出力ディレクトリに保存する CLI。

段階（prepare → replay calibration → freeze → replay held_out）と出力の形式は ``screening-replay.rst`` にある。
"""

import argparse
import hashlib
import json
import sys
import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from tools.review_triage.client import SystemOneClient, api_key_from_env
from tools.review_triage.models import API_ENDPOINT, DEFAULT_MODEL_ID, HttpRequest, HttpResponse, Transport
from tools.review_triage.screening import (
    CandidateDefinition,
    Case,
    CaseCounts,
    CaseTruth,
    PhaseTime,
    ProcessState,
    Reason,
    ResultRecord,
    Split,
    Timings,
    Truth,
    Verdict,
    append_record,
    case_sha256,
    definition_ref,
    definition_sha256,
    judge_eligibility,
    load_definition,
)
from tools.review_triage.screening_fix_check import (
    Conversion,
    Unconverted,
    UnconvertedKind,
    convert_record,
    convert_review_dir,
)
from tools.review_triage.screening_send import RequestHashMismatch, send_case

EXIT_OK = 0
EXIT_MISMATCH = 1
EXIT_USAGE = 2
FREEZE_VERSION = 1
SPLIT_METHOD = "sha256-prefix/v1"
RECORDED_KEY = "recorded-responses"
_SPLIT_SALT = "screening-replay/split/v1\0"
_PREPARE_TIME = PhaseTime(missing_reason="measured per review directory in prepare.json")
_NOT_SENT_TIME = PhaseTime(missing_reason="not sent")


class UsageError(Exception):
    """利用方法・入力の誤り。終了コード 2 で 1 行の理由を出す。"""


class NoRecordedResponse(Exception):
    """保存済みの応答に、送信本文のハッシュに対応する行が無い（``TransportError`` ではない）。"""

    def __init__(self, request_sha256: str) -> None:
        super().__init__(f"no recorded response for request {request_sha256}")
        self.request_sha256 = request_sha256


class RecordedTransport:
    """送信本文の SHA-256 で保存済みの応答を引き当てる transport。外部へ通信しない。"""

    def __init__(self, responses: Mapping[str, tuple[int, bytes]]) -> None:
        self._responses = responses

    def send(self, request: HttpRequest) -> HttpResponse:
        digest = hashlib.sha256(request.body).hexdigest()
        if digest not in self._responses:
            raise NoRecordedResponse(digest)
        status, body = self._responses[digest]
        return HttpResponse(
            status=status, headers={"content-type": "application/json"}, body=body, final_url=API_ENDPOINT
        )


def _write_new(path: Path, text: str) -> None:
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError:
        raise UsageError(f"refusing to overwrite {path}") from None


def _write_json(path: Path, data: object) -> None:
    _write_new(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _split_of(case: Case) -> Split:
    """リポジトリ名の大文字・小文字によらず、PR ごとに決まる分割。"""
    key = f"{case.source.repository.casefold()}#{case.source.pr}"
    digest = hashlib.sha256((_SPLIT_SALT + key).encode("utf-8")).hexdigest()
    return Split.CALIBRATION if int(digest[:8], 16) < 2**31 else Split.HELD_OUT


def _parse_checkouts(values: Sequence[str]) -> dict[str, Path]:
    checkouts: dict[str, Path] = {}
    for value in values:
        repository, sep, path = value.partition("=")
        if not sep or not repository or not path:
            raise UsageError(f"--checkout must be OWNER/REPO=PATH: {value}")
        key = repository.casefold()
        if key in checkouts:
            raise UsageError(f"duplicate --checkout for {repository}")
        checkouts[key] = Path(path).resolve()
    return checkouts


def _record_repository(review_dir: Path, head12: str) -> str | None:
    try:
        data = json.loads((review_dir / "verified" / f"{head12}.fix-check.json").read_text(encoding="utf-8"))
        repository = data["pr"]["repository"]
    except OSError, ValueError, KeyError, TypeError:
        return None
    return repository if isinstance(repository, str) and repository else None


def _convert(
    definition: CandidateDefinition, review_dir: Path, checkouts: Mapping[str, Path], no_checkout: Path
) -> Conversion:
    """存在しない checkout で変換し、Git の段で止まった記録だけを、その記録のリポジトリの checkout で変換し直す。"""
    first = convert_review_dir(definition, review_dir, no_checkout)
    cases: list[Case] = list(first.cases)
    truths: list[CaseTruth] = list(first.truths)
    unconverted: list[Unconverted] = []
    verified = review_dir / "verified"
    for item in first.unconverted:
        if item.kind is not UnconvertedKind.INSUFFICIENT_INPUT:
            unconverted.append(item)
            continue
        repository = _record_repository(review_dir, item.head12)
        checkout = checkouts.get(repository.casefold()) if repository else None
        if checkout is None:
            reason = f"no checkout for repository {repository}" if repository else "no checkout: repository unknown"
            unconverted.append(item.model_copy(update={"reason": reason}))
            continue
        result = convert_record(
            definition,
            verified / f"{item.head12}.statement-candidates.json",
            verified / f"{item.head12}.fix-check.json",
            checkout,
        )
        cases.extend(result.cases)
        truths.extend(result.truths)
        unconverted.extend(result.unconverted)
    return Conversion(cases=tuple(cases), truths=tuple(truths), unconverted=tuple(unconverted))


def _counts(cases: Sequence[tuple[Split, Case]], truths: Mapping[str, Truth]) -> dict[Split, CaseCounts]:
    """正解が分かっているケースだけを数える（正解不明は数えない）。"""
    tally = {split: [0, 0] for split in Split}
    for split, case in cases:
        truth = truths[case.case_id]
        if truth is Truth.NEEDED:
            tally[split][0] += 1
        elif truth is Truth.NOT_NEEDED:
            tally[split][1] += 1
    return {split: CaseCounts(positive=positive, negative=negative) for split, (positive, negative) in tally.items()}


def _cases_sha256(cases: Sequence[Case]) -> str:
    pairs = sorted([case.case_id, case_sha256(case)] for case in cases)
    text = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def _prepare(args: argparse.Namespace) -> int:
    out: Path = args.output_dir
    if out.exists():
        raise UsageError(f"output directory already exists: {out}")
    definition = load_definition(args.definition)
    checkouts = _parse_checkouts(args.checkout)
    review_dirs = sorted({Path(path).resolve() for path in args.review_dir})
    no_checkout = out.resolve() / "no-checkout"  # 作らない。Git の段まで進んだ記録は「入力不足」になる
    cases: list[Case] = []
    truths: list[CaseTruth] = []
    unconverted: list[Unconverted] = []
    prepare_ms: dict[str, int] = {}
    for review_dir in review_dirs:
        started = time.monotonic()
        try:
            conversion = _convert(definition, review_dir, checkouts, no_checkout)
        except FileNotFoundError as error:
            raise UsageError(str(error)) from None
        prepare_ms[str(review_dir)] = round((time.monotonic() - started) * 1000)
        cases.extend(conversion.cases)
        truths.extend(conversion.truths)
        unconverted.extend(conversion.unconverted)
    seen: set[tuple[str, int, str, str]] = set()
    for case in cases:
        source = case.source
        key = (source.repository.casefold(), source.pr, source.sha, source.source_candidate_id)
        if key in seen:
            raise UsageError(f"duplicate case: {case.case_id}")
        seen.add(key)
    cases.sort(key=lambda case: case.case_id)
    split_of = {case.case_id: _split_of(case) for case in cases}
    truth_of = {truth.case_id: truth for truth in truths}
    counts = _counts([(split_of[case.case_id], case) for case in cases], {k: v.truth for k, v in truth_of.items()})
    eligibility = judge_eligibility(definition, counts)

    out.mkdir(parents=True)
    _write_json(
        out / "prepare.json",
        {
            "version": 1,
            "definition": definition_ref(definition).model_dump(mode="json"),
            "review_dirs": [str(path) for path in review_dirs],
            "checkouts": {key: str(path) for key, path in sorted(checkouts.items())},
            "prepare_ms": prepare_ms,
        },
    )
    groups = dict(sorted({case.source_group: str(split_of[case.case_id]) for case in cases}.items()))
    _write_json(out / "split.json", {"version": 1, "method": SPLIT_METHOD, "groups": groups})
    _write_new(
        out / "cases.jsonl",
        "".join(
            json.dumps({"split": str(split_of[c.case_id]), "case": c.model_dump(mode="json")}, ensure_ascii=False)
            + "\n"
            for c in cases
        ),
    )
    _write_new(
        out / "truths.jsonl",
        "".join(
            json.dumps(
                {"split": str(split_of[c.case_id]), "truth": truth_of[c.case_id].model_dump(mode="json")},
                ensure_ascii=False,
            )
            + "\n"
            for c in cases
        ),
    )
    _write_new(out / "unconverted.jsonl", "".join(item.model_dump_json() + "\n" for item in unconverted))
    _write_new(out / "eligibility-prepare.json", eligibility.model_dump_json(indent=2) + "\n")
    print(eligibility.model_dump_json())
    return EXIT_OK


def _load_stored(out: Path, definition: CandidateDefinition) -> tuple[list[tuple[Split, Case]], dict[str, Truth]]:
    """prepare が保存したケースを、定義と質問だけ現在の定義に置き換えて読む。"""
    try:
        case_text = (out / "cases.jsonl").read_text(encoding="utf-8")
        truth_text = (out / "truths.jsonl").read_text(encoding="utf-8")
    except FileNotFoundError:
        raise UsageError(f"run prepare first: {out}") from None
    ref = definition_ref(definition)
    cases: list[tuple[Split, Case]] = []
    for line in case_text.split("\n"):
        if line.strip():
            item = json.loads(line)
            case = Case.model_validate(item["case"]).model_copy(
                update={"definition": ref, "question": definition.question}
            )
            cases.append((Split(item["split"]), case))
    truths: dict[str, Truth] = {}
    for line in truth_text.split("\n"):
        if line.strip():
            truth = CaseTruth.model_validate(json.loads(line)["truth"])
            truths[truth.case_id] = truth.truth
    return cases, truths


def _load_responses(path: Path) -> dict[str, tuple[int, bytes]]:
    responses: dict[str, tuple[int, bytes]] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict) or not {"request_sha256", "status", "body"} <= item.keys():
            raise UsageError(f"--responses line {number}: needs request_sha256, status and body")
        row = cast(dict[str, object], item)
        digest, status = row["request_sha256"], row["status"]
        if not isinstance(digest, str) or not isinstance(status, int) or isinstance(status, bool):
            raise UsageError(f"--responses line {number}: request_sha256 must be a string and status an int")
        responses.setdefault(digest, (status, json.dumps(row["body"], ensure_ascii=False).encode("utf-8")))
    return responses


def _check_freeze(out: Path, definition: CandidateDefinition, held_out: Sequence[Case]) -> None:
    try:
        record = json.loads((out / "freeze.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise UsageError("freeze.json not found: run freeze before replaying held_out") from None
    frozen = (record["definition"]["definition_sha256"], record["held_out_cases_sha256"])
    if frozen != (definition_sha256(definition), _cases_sha256(held_out)):
        raise UsageError("the definition or the held-out cases differ from freeze.json; nothing was sent")


def _not_sent(case: Case, run_id: str, code: str, detail: str, request_sha256: str | None = None) -> ResultRecord:
    return ResultRecord(
        definition=case.definition,
        run_id=run_id,
        case_id=case.case_id,
        source=case.source,
        source_group=case.source_group,
        case_sha256=case_sha256(case),
        request_sha256=request_sha256,
        state=ProcessState.NOT_SENT,
        reason=Reason(code=code, detail=detail),
        timings=Timings(prepare=_PREPARE_TIME, check=_NOT_SENT_TIME, transport=_NOT_SENT_TIME),
    )


def _replay(args: argparse.Namespace, *, environ: Mapping[str, str] | None, transport: Transport | None) -> int:
    out: Path = args.output_dir
    split = Split(args.split)
    results = out / f"results-{split}.jsonl"
    if results.exists():
        raise UsageError(f"refusing to overwrite {results}")
    if args.max_calls < 0:
        raise UsageError("--max-calls must be 0 or more")
    if (args.responses is not None) != (args.send == "recorded"):
        raise UsageError("--responses is required with --send recorded and allowed only with it")
    definition = load_definition(args.definition)
    stored, truths = _load_stored(out, definition)
    eligibility = judge_eligibility(definition, _counts(stored, truths))
    sendable = eligibility.verdict is Verdict.SENDABLE
    cases = [case for case_split, case in stored if case_split is split]
    if split is Split.HELD_OUT and sendable:
        _check_freeze(out, definition, [case for case_split, case in stored if case_split is Split.HELD_OUT])

    # 事前検査（何も書かない）。直して同じ出力ディレクトリでやり直せる
    api_key: str | None = None
    responses: dict[str, tuple[int, bytes]] = {}
    if args.send == "live":
        api_key = api_key_from_env(environ)
        if api_key is None:
            raise UsageError("TYPESAFE_API_KEY is not set")
    elif args.send == "recorded":
        responses = _load_responses(args.responses)
    targets = [case for case in cases if truths[case.case_id] is not Truth.UNKNOWN] if sendable else []
    if args.send != "none" and len(targets) > args.max_calls:
        raise UsageError(f"{len(targets)} cases to send exceed --max-calls {args.max_calls}")

    _write_new(out / f"eligibility-{split}.json", eligibility.model_dump_json(indent=2) + "\n")
    _write_new(results, "")
    run_id = f"{split}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    print(eligibility.model_dump_json())
    if not sendable:
        for case in cases:
            append_record(results, _not_sent(case, run_id, str(eligibility.verdict), "the candidate is not sendable"))
        return EXIT_OK

    client: SystemOneClient | None = None
    if args.send == "live":
        client = SystemOneClient(
            api_key=api_key, model=DEFAULT_MODEL_ID, transport=transport, max_calls=args.max_calls
        )
    elif args.send == "recorded":
        client = SystemOneClient(
            api_key=RECORDED_KEY,
            model=DEFAULT_MODEL_ID,
            transport=RecordedTransport(responses),
            max_calls=args.max_calls,
        )
    for case in cases:
        if truths[case.case_id] is Truth.UNKNOWN:
            record = _not_sent(case, run_id, "truth_unknown", "the truth of this case is unknown")
        elif client is None:
            record = _not_sent(case, run_id, "not_requested", "sending was not requested (--send none)")
        else:
            try:
                record = send_case(
                    case, eligibility, client, model=DEFAULT_MODEL_ID, run_id=run_id, prepare=_PREPARE_TIME
                )
            except NoRecordedResponse as error:
                record = _not_sent(
                    case,
                    run_id,
                    "no_recorded_response",
                    "no recorded response for this request",
                    request_sha256=error.request_sha256,
                )
            except RequestHashMismatch as error:
                print(f"error: {error}", file=sys.stderr)
                return EXIT_MISMATCH
        append_record(results, record)
    return EXIT_OK


def _freeze(args: argparse.Namespace) -> int:
    out: Path = args.output_dir
    if (out / "freeze.json").exists():
        raise UsageError(f"refusing to overwrite {out / 'freeze.json'}")
    definition = load_definition(args.definition)
    stored, truths = _load_stored(out, definition)
    eligibility = judge_eligibility(definition, _counts(stored, truths))
    _write_new(out / "eligibility-freeze.json", eligibility.model_dump_json(indent=2) + "\n")
    print(eligibility.model_dump_json())
    if eligibility.verdict is not Verdict.SENDABLE:
        return EXIT_OK
    held_out = [case for split, case in stored if split is Split.HELD_OUT]
    _write_json(
        out / "freeze.json",
        {
            "version": FREEZE_VERSION,
            "definition": definition_ref(definition).model_dump(mode="json"),
            "definition_content": definition.model_dump(mode="json"),
            "held_out_cases_sha256": _cases_sha256(held_out),
            "held_out_case_count": len(held_out),
        },
    )
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.review_triage.screening_replay",
        description="Jev のふるいを過去の fix_check の記録で再生し、結果を保存する",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="記録を変換し、分割と適格性の判定を保存する")
    prepare.add_argument("--definition", type=Path, required=True)
    prepare.add_argument("--output-dir", type=Path, required=True)
    prepare.add_argument("--review-dir", action="append", required=True)
    prepare.add_argument("--checkout", action="append", default=[], metavar="OWNER/REPO=PATH")
    replay = commands.add_parser("replay", help="1 つの分割を再生して結果を保存する")
    replay.add_argument("--definition", type=Path, required=True)
    replay.add_argument("--output-dir", type=Path, required=True)
    replay.add_argument("--split", choices=[str(split) for split in Split], required=True)
    replay.add_argument("--send", choices=["none", "recorded", "live"], default="none")
    replay.add_argument("--responses", type=Path)
    replay.add_argument("--max-calls", type=int, default=50)
    freeze = commands.add_parser("freeze", help="held-out の評価条件を凍結する")
    freeze.add_argument("--definition", type=Path, required=True)
    freeze.add_argument("--output-dir", type=Path, required=True)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    transport: Transport | None = None,
) -> int:
    """CLI の入口。

    ``environ`` は ``--send live`` の API キーの読み出し元、``transport`` は live の差し替え口（試験用）。
    """
    args = _parser().parse_args(argv)
    try:
        if args.command == "prepare":
            return _prepare(args)
        if args.command == "freeze":
            return _freeze(args)
        return _replay(args, environ=environ, transport=transport)
    except (UsageError, OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
