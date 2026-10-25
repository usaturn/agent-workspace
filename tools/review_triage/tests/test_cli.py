"""cli（#389）のオフライン試験。外部ネットワーク・実キー・実データ（reviews/）を使わない。"""

import hashlib
import json
import os
import shutil
import socket
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

import pytest
from pydantic import TypeAdapter

from tools.review_triage.cli import (
    EXIT_OK,
    EXIT_USAGE,
    GitSource,
    LocationRef,
    RunRecord,
    StateRecord,
    build_evidence,
    location_refs,
    main,
)
from tools.review_triage.client import API_KEY_ENV
from tools.review_triage.inputs import load_reviews
from tools.review_triage.models import (
    API_ENDPOINT,
    DEFAULT_MODEL_ID,
    ClientOutcome,
    ErrorKind,
    HttpRequest,
    HttpResponse,
    Proposal,
    ReportStatus,
    ReviewBatch,
    ReviewFinding,
    Thresholds,
    Transport,
    TriageReport,
    state_digest,
)
from tools.review_triage.policy import EscalationCode
from tools.test_support.registry import write_registry

FIXTURES = Path(__file__).parent / "fixtures" / "cli"
SOURCE = FIXTURES / "source"
REVIEWS = FIXTURES / "reviews" / "pr-9001-synthetic"
# 実データのディレクトリ名（reviews/#NNN-branch）と同じく `#` を含む名前で試す
REVIEW_DIR_NAME = "#9001-feat-synthetic"
KEY = "ts-cli-test-key-SENTINEL-5c1e"  # gitleaks:allow
SECRET_LINE = "-----BEGIN TEST PRIVATE KEY-----"
FIXED_NOW = datetime(2026, 9, 29, 0, 0, 0, tzinfo=UTC)


def _render_reviews(tmp_path: Path, head: str, *, name: str = REVIEW_DIR_NAME) -> Path:
    """fixture のレビューの ``{{HEAD}}`` を ``head`` の先頭 12 桁に置き換えて tmp へ書く。"""
    target = tmp_path / "reviews" / name
    target.mkdir(parents=True)
    for source in sorted(REVIEWS.iterdir()):
        text = source.read_text(encoding="utf-8").replace("{{HEAD}}", head[:12])
        target.joinpath(source.name).write_text(text, encoding="utf-8")
    return target


_FIXTURE_DATE = "2026-09-01T00:00:00Z"


def _fixture_git(*args: str, cwd: Path) -> str:
    """試験の準備用の git。利用者の設定と GIT_ 変数を読まず、作者と日時を固定する。"""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env |= {
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": _FIXTURE_DATE,
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_DATE": _FIXTURE_DATE,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    completed = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return completed.stdout.strip()


def _commit(repo: Path, message: str = "fixture") -> str:
    _fixture_git("add", "-A", cwd=repo)
    _fixture_git("commit", "-q", "--allow-empty", "-m", message, cwd=repo)
    return _fixture_git("rev-parse", "HEAD", cwd=repo)


@dataclass(frozen=True)
class Workspace:
    """合成ソースの git リポジトリと、その HEAD を指すレビューディレクトリ。"""

    tmp: Path
    repo: Path
    head: str
    reviews: Path
    registry: Path


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    repo = tmp_path / "repo"
    shutil.copytree(SOURCE, repo)
    _fixture_git("init", "-q", "-b", "main", cwd=repo)
    head = _commit(repo)
    # 一覧はレビュー対象の repo とは別のリポジトリに置く（load_registry は main worktree を git で求める）
    registry_root = tmp_path / "registry"
    registry_root.mkdir()
    _fixture_git("init", "-q", cwd=registry_root)
    registry = write_registry(registry_root / "projects.toml", workspace_repo="usaturn/maatlog-poc")
    return Workspace(tmp=tmp_path, repo=repo, head=head, reviews=_render_reviews(tmp_path, head), registry=registry)


@pytest.fixture
def odd_ws(ws: Workspace) -> Workspace:
    """symlink・同名のファイル・長いファイルを足した commit。"""
    src = ws.repo / "src"
    os.symlink("calc.js", src / "link.js")
    for name in ("a", "b"):
        (ws.repo / name).mkdir()
        (ws.repo / name / "x.js").write_text("one\ntwo\nthree\n", encoding="utf-8")
    (ws.repo / "docs").mkdir()
    long_text = "".join(f"line {number}\n" for number in range(1, 201))
    (ws.repo / "docs" / "long.txt").write_text(long_text, encoding="utf-8")
    head = _commit(ws.repo, "odd files")
    return Workspace(tmp=ws.tmp, repo=ws.repo, head=head, reviews=ws.reviews, registry=ws.registry)


def _batch(ws: Workspace) -> ReviewBatch:
    return load_reviews(ws.reviews, repository="usaturn/maatlog-poc", reviewed_head=ws.head)


def _with_location(ws: Workspace, location: str) -> ReviewFinding:
    """fixture の指摘の ``location`` だけを差し替える。"""
    return _batch(ws).finding("alpha-model/active/L-1").model_copy(update={"location": location})


def _shown_lines(context: Mapping[str, str]) -> dict[tuple[str, int], str]:
    """抜粋（``blob:`` の節）の各行を、(パス, 行頭の行番号) → 行番号の後ろの本文（前後の空白を除く）にする。"""
    shown: dict[tuple[str, int], str] = {}
    for key, text in context.items():
        if not key.startswith("blob:"):
            continue
        path = key.removeprefix("blob:").partition("#")[0]
        for line in text.split("\n"):
            number, _, rest = line.strip().partition(" ")
            shown[(path, int(number))] = rest.strip()
    return shown


# --- location_refs と build_evidence ------------------------------------------------


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        # 行番号の前の L と、ハイフン以外の範囲の区切り
        ("`src/calc.js:L10–L20`", [("src/calc.js", 10, 20)]),
        # 終わりの行が別のバッククォートにある範囲
        ("`docs/configuration.rst:481`–`483`", [("docs/configuration.rst", 481, 483)]),
        # 終わりが始まりより前の範囲と 0 行目は、無関係な行を指すので読まない
        ("`src/calc.js:12-3`", []),
        ("`src/calc.js:0`", []),
    ],
)
def test_location_refs(location: str, expected: list[tuple[str, int, int]]) -> None:
    assert location_refs(location) == tuple(LocationRef(*ref) for ref in expected)


def test_evidence_shows_each_cited_line_with_its_number(ws: Workspace) -> None:
    """範囲・直前のパスを指す `:N`・別のファイルの参照で、引用した各行がそのファイルの抜粋に正しい行番号で入る。"""
    location = "`src/calc.js:3-12`、`:30`、`src/util.js:4`"
    evidence = build_evidence(_with_location(ws, location), GitSource(ws.repo), head=ws.head)
    paths = ("src/calc.js", "src/util.js")
    files = {path: (ws.repo / path).read_text(encoding="utf-8").splitlines() for path in paths}
    shown = _shown_lines(evidence.context)
    cited = {("src/calc.js", number) for number in (*range(3, 13), 30)} | {("src/util.js", 4)}
    assert cited <= shown.keys()
    for (path, number), text in shown.items():
        assert 1 <= number <= len(files[path]), (path, number)
        assert text == files[path][number - 1].strip(), (path, number)


def test_ambiguous_short_path_is_not_excerpted(odd_ws: Workspace) -> None:
    """後方一致が 2 件ある短いパスは、どちらのファイルにも結び付けない。"""
    location = "`a/x.js:1`、`b/x.js:1`、`x.js:2`"
    evidence = build_evidence(_with_location(odd_ws, location), GitSource(odd_ws.repo), head=odd_ws.head)
    assert evidence.anchors == (LocationRef("a/x.js", 1, 1), LocationRef("b/x.js", 1, 1))


def test_bare_line_after_an_unresolved_path_is_not_excerpted(odd_ws: Workspace) -> None:
    """`:N` は解決できなかった直前のパスを飛ばして、それより前の別ファイルに結び付かない。"""
    location = "`src/calc.js:3`、`src/link.js:20`、`:25`"
    evidence = build_evidence(_with_location(odd_ws, location), GitSource(odd_ws.repo), head=odd_ws.head)
    assert evidence.anchors == (LocationRef("src/calc.js", 3, 3),)


def test_bare_line_after_an_out_of_range_line_uses_that_path(odd_ws: Workspace) -> None:
    """行番号だけが範囲外のパスは直前のパスになり、続く `:N` はそのファイルの行として抜粋する。"""
    location = "`src/calc.js:3`、`docs/long.txt:999`、`:25`"
    evidence = build_evidence(_with_location(odd_ws, location), GitSource(odd_ws.repo), head=odd_ws.head)
    assert evidence.anchors == (LocationRef("src/calc.js", 3, 3), LocationRef("docs/long.txt", 25, 25))


def test_diff_base_adds_a_diff_from_base_to_head_for_the_excerpted_path(ws: Workspace) -> None:
    calc = ws.repo / "src" / "calc.js"
    lines = calc.read_text(encoding="utf-8").split("\n")
    removed, lines[13] = lines[13], "    return high;"
    calc.write_text("\n".join(lines), encoding="utf-8")
    new_head = _commit(ws.repo, "fix clamp")
    source = GitSource(ws.repo)
    batch = _batch(ws)
    changed = build_evidence(batch.finding("alpha-model/active/M-1"), source, head=new_head, diff_base=ws.head)
    diff_lines = changed.context["diff:src/calc.js"].split("\n")
    assert "+    return high;" in diff_lines
    assert f"-{removed}" in diff_lines
    untouched = build_evidence(batch.finding("beta-model/active/I-1"), source, head=new_head, diff_base=ws.head)
    assert not any(key.startswith("diff:") for key in untouched.context)


# --- main ----------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI の試験では、名前解決と接続をすべて試験の失敗にする。"""

    def refuse(*args: Any, **kwargs: Any) -> NoReturn:
        raise AssertionError("network access attempted in a CLI test")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)


class RefusingTransport:
    """呼ばれたら試験を失敗させる transport（replay が client を使わないことの確認）。"""

    def send(self, request: HttpRequest) -> HttpResponse:
        raise AssertionError("the transport must not be used")


class FakeTransport:
    """質問の型に応じた確信のある回答を返す transport。受け取った request 本文を記録する。

    ``failure`` を渡すと、送信のたびにその例外を送出する（ネットワーク障害の再現）。
    """

    def __init__(self, *, failure: BaseException | None = None) -> None:
        self.bodies: list[bytes] = []
        self._failure = failure

    def send(self, request: HttpRequest) -> HttpResponse:
        self.bodies.append(request.body)
        if self._failure is not None:
            raise self._failure
        payload: dict[str, Any] = json.loads(request.body)
        answers: dict[str, object] = {}
        for question_id, question in payload["questions"].items():
            if question["type"] == "choice":
                answers[question_id] = {"type": "choice", "choice": "fix_now", "confidence": 0.97}
            else:
                answers[question_id] = {"type": "noul", "noul": 0.99}
        body = json.dumps(
            {"model": "jev-2026-09-01", "answers": answers, "usage": {"input_tokens": 10, "output_tokens": 0}}
        ).encode()
        headers = {
            "content-type": "application/json",
            "x-typesafe-request-id": "req-" + hashlib.sha256(request.body).hexdigest()[:12],
        }
        return HttpResponse(status=200, headers=headers, body=body, final_url=API_ENDPOINT)


def _args(ws: Workspace, out: str, *extra: str) -> list[str]:
    return [
        "--review-dir",
        os.fspath(ws.reviews),
        "--repository",
        "usaturn/maatlog-poc",
        "--registry",
        os.fspath(ws.registry),
        "--reviewed-head",
        ws.head[:12],
        "--output-dir",
        os.fspath(ws.tmp / out),
        "--source-repo",
        os.fspath(ws.repo),
        *extra,
    ]


def _run(argv: Sequence[str], *, environ: Mapping[str, str] | None = None, transport: Transport | None = None) -> int:
    return main(argv, environ={} if environ is None else environ, transport=transport, now=lambda: FIXED_NOW)


def _replace(argv: list[str], option: str, value: str) -> list[str]:
    result = list(argv)
    result[result.index(option) + 1] = value
    return result


def _write_input(ws: Workspace, name: str, data: bytes) -> str:
    path = ws.tmp / name
    path.write_bytes(data)
    return os.fspath(path)


def _records(out: Path) -> list[StateRecord]:
    return TypeAdapter(list[StateRecord]).validate_json((out / "states.json").read_bytes())


def _outcomes(out: Path) -> list[ClientOutcome]:
    return TypeAdapter(list[ClientOutcome]).validate_json((out / "outcomes.json").read_bytes())


def _report(out: Path) -> TriageReport:
    return TriageReport.model_validate_json((out / "report.json").read_bytes())


def _run_record(out: Path) -> RunRecord:
    return RunRecord.model_validate_json((out / "run.json").read_bytes())


def _allow_file(ws: Workspace, dry_out: Path, *, name: str = "allow.txt") -> Path:
    """dry-run の states.json から、許可待ちの state のハッシュを許可ファイルに書く。"""
    lines = ["# 許可した state"]
    for record in _records(dry_out):
        if record.awaiting_approval:
            lines.append(f"{record.content_sha256}  # {', '.join(record.finding_ids)}")
    path = ws.tmp / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _dry_and_allow(ws: Workspace) -> Path:
    """dry-run を ``dry`` へ出し、許可待ちの state をすべて許可したファイルを返す。"""
    assert _run(_args(ws, "dry")) == EXIT_OK
    return _allow_file(ws, ws.tmp / "dry")


def _snapshot(*roots: Path) -> dict[str, tuple[int, int, str]]:
    """ディレクトリ配下の全エントリの (サイズ, mtime_ns, 内容の SHA-256)。"""
    state: dict[str, tuple[int, int, str]] = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            info = path.lstat()
            regular = path.is_file() and not path.is_symlink()
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if regular else ""
            state[os.fspath(path)] = (info.st_size, info.st_mtime_ns, digest)
    return state


def _record_subprocess(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """``subprocess.run`` の呼び出しの argv を記録する（実行はそのまま行う）。"""
    calls: list[list[str]] = []
    real_run: Callable[..., subprocess.CompletedProcess[Any]] = subprocess.run

    def recording(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        calls.append(list(args))
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", recording)
    return calls


def test_output_dir_inside_the_review_dir_is_refused(ws: Workspace) -> None:
    """出力をレビューディレクトリ（他のスキルが読む入力）の中に作らない。外なら同じ引数で成功する。"""
    inside = ws.reviews / "out"
    assert _run(_replace(_args(ws, "out"), "--output-dir", os.fspath(inside))) == EXIT_USAGE
    assert not inside.exists()
    assert _run(_args(ws, "out")) == EXIT_OK


def test_thresholds_file_is_validated_and_used(ws: Workspace) -> None:
    """noul の yes と no の閾値が逆転した閾値ファイルは拒否し、正しい閾値ファイルの値で助言を作る。"""
    inverted = json.dumps({"model_id": DEFAULT_MODEL_ID, "noul_yes_min": 0.6, "noul_no_max": 0.7}).encode()
    assert _run(_args(ws, "inverted", "--thresholds", _write_input(ws, "inverted.json", inverted))) == EXIT_USAGE
    confidence = Thresholds(model_id=DEFAULT_MODEL_ID).choice_min_confidence / 2
    valid = json.dumps({"model_id": DEFAULT_MODEL_ID, "choice_min_confidence": confidence}).encode()
    assert _run(_args(ws, "valid", "--thresholds", _write_input(ws, "valid.json", valid))) == EXIT_OK
    assert _report(ws.tmp / "valid").thresholds.choice_min_confidence == confidence


def test_diff_base_shadowed_by_a_ref_is_refused(ws: Workspace) -> None:
    """``--diff-base`` は review header との照合が無いため、同名の ref が別の commit を指す短縮 SHA を解決しない。"""
    other = _commit(ws.repo, "other")
    _fixture_git("branch", other[:7], ws.head, cwd=ws.repo)
    assert _run(_args(ws, "short", "--diff-base", other[:7])) == EXIT_USAGE
    assert _run(_args(ws, "full", "--diff-base", other)) == EXIT_OK


def test_states_show_the_text_of_each_content_sha256(ws: Workspace) -> None:
    """許可に使う content_sha256 ごとに、states.json と states.md がその hash の本文をそのまま示す。"""
    assert _run(_args(ws, "out")) == EXIT_OK
    out = ws.tmp / "out"
    records = _records(out)
    markdown = (out / "states.md").read_text(encoding="utf-8")
    starts = [markdown.index(record.content_sha256) for record in records]
    assert starts == sorted(starts)
    ends = [*starts[1:], len(markdown)]
    shown = 0
    for record, start, end in zip(records, starts, ends, strict=True):
        if record.sections is None:
            continue
        shown += 1
        assert state_digest(record.sections) == (record.content_sha256, record.char_count, record.byte_count)
        for text in record.sections.values():
            assert text in markdown[start:end], record.finding_ids
    assert shown


def test_secret_state_body_is_never_written(ws: Workspace, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(_args(ws, "out")) == EXIT_OK
    out = ws.tmp / "out"
    record = next(record for record in _records(out) if record.finding_ids == ("beta-model/active/I-1",))
    assert record.withheld and record.sections is None
    for path in out.iterdir():
        assert SECRET_LINE not in path.read_text(encoding="utf-8"), path.name
    assert SECRET_LINE not in capsys.readouterr().err


def test_dry_run_with_allow_file_and_key_sends_nothing(ws: Workspace) -> None:
    allow = _dry_and_allow(ws)
    transport = FakeTransport()
    argv = _args(ws, "second", "--allow-file", os.fspath(allow))
    assert _run(argv, environ={API_KEY_ENV: KEY}, transport=transport) == EXIT_OK
    approved = sum(record.awaiting_approval for record in _records(ws.tmp / "dry"))
    assert approved > 0
    assert _run_record(ws.tmp / "second").counts.requests == approved
    assert transport.bodies == []


def test_control_characters_are_escaped_in_states_md_and_stderr(
    ws: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    """ディレクトリ名と指摘の本文の制御文字・書式文字を、許可する人が読む states.md と端末へ出さない。"""
    # ESC（制御文字 Cc）と RIGHT-TO-LEFT OVERRIDE（双方向制御の書式文字 Cf）
    hidden = ("\x1b", "\u202e")
    target = _render_reviews(ws.tmp, ws.head, name="pr-\x1b[31m-\u202e-escape")
    beta = target / "beta-model.md"
    text = beta.read_text(encoding="utf-8").replace("上限を超えた", "上限を\x1b[8m超え\u202eた")
    beta.write_text(text, encoding="utf-8")
    assert _run(_replace(_args(ws, "out"), "--review-dir", os.fspath(target))) == EXIT_OK
    out = ws.tmp / "out"
    bodies = [body for record in _records(out) for body in (record.sections or {}).values()]
    markdown = (out / "states.md").read_text(encoding="utf-8")
    err = capsys.readouterr().err
    for char in hidden:
        assert any(char in body for body in bodies), ascii(char)
        assert char not in markdown, ascii(char)
        assert char not in err, ascii(char)


def test_run_writes_only_the_output_directory(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _snapshot(ws.reviews, ws.repo)
    calls = _record_subprocess(monkeypatch)
    assert _run(_args(ws, "out", "--diff-base", ws.head[:7])) == EXIT_OK
    assert _snapshot(ws.reviews, ws.repo) == before
    for argv in calls:
        assert Path(argv[0]).name == "git" and argv[1] == "-C", argv
        assert argv[3] in {"rev-parse", "ls-tree", "cat-file", "diff"}, argv
    # 一覧の読み込み（tools.workspace）の git だけで通らないよう、
    # GitSource の呼び出し（-C の先が対象の作業ツリー）が記録されたことも確かめる
    assert [argv for argv in calls if Path(argv[2]).resolve() == ws.repo.resolve()]


def test_live_sends_only_approved_states_that_are_not_blocked(
    ws: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    """許可しなかった state と、許可しても送信不可（秘密の疑い・根拠なし）の state を送らず、キーを出力に残さない。"""
    assert _run(_args(ws, "dry")) == EXIT_OK
    records = _records(ws.tmp / "dry")
    skipped = "gamma-model/active/L-1"
    approved = [record for record in records if skipped not in record.finding_ids]
    assert any(record.withheld for record in approved)
    allow = ws.tmp / "allow.txt"
    allow.write_text("".join(f"{record.content_sha256}\n" for record in approved), encoding="utf-8")
    transport = FakeTransport()
    argv = _args(ws, "live", "--live", "--allow-file", os.fspath(allow))
    assert _run(argv, environ={API_KEY_ENV: KEY}, transport=transport) == EXIT_OK
    sent = [state_digest(json.loads(body)["state"])[0] for body in transport.bodies]
    assert sent
    assert sorted(sent) == sorted(record.content_sha256 for record in approved if record.awaiting_approval)
    decisions = {decision.finding_id: decision for decision in _report(ws.tmp / "live").decisions}
    assert decisions["alpha-model/active/M-1"].duplicate_candidates == ("beta-model/active/M-1",)
    assert KEY not in capsys.readouterr().err
    for path in (ws.tmp / "live").iterdir():
        assert KEY not in path.read_text(encoding="utf-8"), path.name


def test_live_over_max_calls_sends_nothing(ws: Workspace) -> None:
    """送る request が --max-calls を超えたら 1 件も送らない。上限ちょうどなら全件を送る。"""
    allow = _dry_and_allow(ws)
    approved = sum(record.awaiting_approval for record in _records(ws.tmp / "dry"))
    transport = FakeTransport()
    over = _args(ws, "over", "--live", "--allow-file", os.fspath(allow), "--max-calls", str(approved - 1))
    assert _run(over, environ={API_KEY_ENV: KEY}, transport=transport) == EXIT_USAGE
    assert transport.bodies == []
    at_limit = _args(ws, "at-limit", "--live", "--allow-file", os.fspath(allow), "--max-calls", str(approved))
    assert _run(at_limit, environ={API_KEY_ENV: KEY}, transport=transport) == EXIT_OK
    assert len(transport.bodies) == approved


def test_live_network_failure_falls_back(ws: Workspace) -> None:
    """全件の送信が失敗したら、失敗の outcome を残し、助言を出さない fallback にする。"""
    allow = _dry_and_allow(ws)
    approved = sum(record.awaiting_approval for record in _records(ws.tmp / "dry"))
    transport = FakeTransport(failure=ConnectionRefusedError())
    argv = _args(ws, "live", "--live", "--allow-file", os.fspath(allow))
    assert _run(argv, environ={API_KEY_ENV: KEY}, transport=transport) == EXIT_OK
    out = ws.tmp / "live"
    outcomes = _outcomes(out)
    assert outcomes
    assert len(outcomes) == approved
    assert all(outcome.error is not None and outcome.error.kind is ErrorKind.CONNECTION for outcome in outcomes)
    assert _report(out).status is ReportStatus.FALLBACK


def test_replay_uses_outcomes_only_for_requests_with_the_same_content(ws: Workspace) -> None:
    """live の後に本文が変わった指摘には保存した回答を使わず、同じ request の回答が 2 件あれば両方を判定に渡す。

    ほかの指摘は live と同じ判定になる。
    """
    allow = _dry_and_allow(ws)
    live = _args(ws, "live", "--live", "--allow-file", os.fspath(allow))
    assert _run(live, environ={API_KEY_ENV: KEY}, transport=FakeTransport()) == EXIT_OK
    changed, repeated = "gamma-model/active/L-1", "alpha-model/active/L-1"
    gamma = ws.reviews / "gamma-model.md"
    gamma.write_text(gamma.read_text(encoding="utf-8").replace("空白が 1 つ残る", "空白が 2 つ残る"), encoding="utf-8")
    assert _run(_args(ws, "dry-changed")) == EXIT_OK
    allow_changed = _allow_file(ws, ws.tmp / "dry-changed", name="allow-changed.txt")
    recorded = _outcomes(ws.tmp / "live")
    recorded += [outcome for outcome in recorded if outcome.finding_ids == (repeated,)]
    responses = ws.tmp / "responses.json"
    responses.write_bytes(TypeAdapter(list[ClientOutcome]).dump_json(recorded))
    replay = _args(ws, "replay", "--response-file", os.fspath(responses), "--allow-file", os.fspath(allow_changed))
    assert _run(replay, transport=RefusingTransport()) == EXIT_OK
    before = {decision.finding_id: decision for decision in _report(ws.tmp / "live").decisions}
    after = {decision.finding_id: decision for decision in _report(ws.tmp / "replay").decisions}
    for finding_id, code in ((changed, EscalationCode.MISSING_OUTCOME), (repeated, EscalationCode.DUPLICATE_OUTCOME)):
        assert before[finding_id].proposal is not Proposal.HUMAN_REVIEW
        assert after[finding_id].proposal is Proposal.HUMAN_REVIEW
        assert any(reason.startswith(code.value) for reason in after[finding_id].escalation_reasons)
    others = set(before) - {changed, repeated}
    assert {fid: after[fid] for fid in others} == {fid: before[fid] for fid in others}
