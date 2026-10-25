"""client（#385）のオフライン試験。外部ネットワークと実キーを使わない。

壊れてもエラーにならない失敗だけを確かめる: キー・本文・エラー本文の漏れ、TLS の検証の外れ、redirect でキーを別の
ホストへ送ること、許可した state と違う本文を送ること、上限を超えて送ること、壊れた応答を確信のある回答として通すこと。
"""

import hashlib
import http.client
import http.server
import json
import logging
import socket
import ssl
import threading
import urllib.parse
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import pytest

from tools.review_triage.client import API_KEY_ENV, HttpsTransport, SystemOneClient, api_key_from_env
from tools.review_triage.models import (
    API_ENDPOINT,
    DEFAULT_MODEL_ID,
    ChoiceQuestion,
    ClientError,
    ClientOutcome,
    ErrorKind,
    HttpRequest,
    HttpResponse,
    NoulQuestion,
    Question,
    SystemOneRequest,
    Transport,
    state_digest,
)

KEY = "ts-test-key-SENTINEL-7f3a"  # gitleaks:allow
STATE_TEXT = "STATE-SENTINEL private finding text"
ERROR_BODY_SENTINEL = "ERROR-BODY-SENTINEL"
EXC_SENTINEL = "EXCEPTION-SENTINEL"
ENDPOINT_HOST = urllib.parse.urlsplit(API_ENDPOINT).hostname
NOUL_QUESTION = NoulQuestion(instructions="Is `finding` urgent?")
CHOICE_QUESTION = ChoiceQuestion(
    instructions="Which handling does `finding` deserve?", criteria={"fix_now": None, "reject": None}
)


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """名前解決を loopback だけに限り、外部への接続を試験の失敗にする。"""
    real_getaddrinfo = socket.getaddrinfo

    def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in ("127.0.0.1", "localhost"):
            raise AssertionError(f"external name resolution attempted: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)


# --- loopback のサーバ -----------------------------------------------------------


class _QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request: Any, client_address: Any) -> None:
        return None  # 切断済みの接続への書き込み失敗を出力しない


class LoopbackServer:
    """127.0.0.1 で待ち受ける平文 HTTP サーバ。受けた request を記録し、決めた応答を返す。"""

    def __init__(self, status: int, headers: Mapping[str, str], body: bytes) -> None:
        self.received: list[tuple[str, str, str | None, bytes]] = []
        self.requested: list[tuple[str, int]] = []
        received = self.received

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                received.append((self.command, self.path, self.headers.get("Authorization"), self.rfile.read(length)))
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:
                return None

        self._httpd = _QuietServer(("127.0.0.1", 0), Handler)
        self.port: int = self._httpd.socket.getsockname()[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def connection_factory(self, host: str, port: int, timeout: float) -> http.client.HTTPConnection:
        self.requested.append((host, port))
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture
def make_server() -> Iterator[Callable[..., LoopbackServer]]:
    servers: list[LoopbackServer] = []

    def make(status: int, headers: Mapping[str, str], body: bytes) -> LoopbackServer:
        server = LoopbackServer(status, headers, body)
        servers.append(server)
        return server

    yield make
    for server in servers:
        server.close()


# --- client 用の fake と helper -------------------------------------------------


class FakeTransport:
    """渡された HttpRequest を記録し、用意した結果を順に返す（例外なら送出する）。"""

    def __init__(self, *results: HttpResponse | BaseException) -> None:
        self._results = list(results)
        self.requests: list[HttpRequest] = []

    def send(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        result = self._results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


def _json(value: object) -> bytes:
    return json.dumps(value).encode("utf-8")


def _response(status: int = 200, body: bytes = b"") -> HttpResponse:
    return HttpResponse(status=status, headers={}, body=body, final_url=API_ENDPOINT)


def _ok_body(**overrides: object) -> bytes:
    """``_request()`` の質問に対応する正常な応答本文。``overrides`` で最上位の項目を差し替える。"""
    body: dict[str, object] = {
        "model": "jev-latest",
        "answers": {"is_urgent": {"type": "noul", "noul": 0.9}},
        "usage": {"input_tokens": 10, "output_tokens": 2},
    }
    body.update(overrides)
    return _json(body)


def _request(
    *,
    questions: Mapping[str, Question] | None = None,
    state: Mapping[str, str] | None = None,
    state_sha256: str | None = None,
) -> SystemOneRequest:
    sections = dict(state) if state is not None else {"finding": STATE_TEXT}
    return SystemOneRequest(
        model=DEFAULT_MODEL_ID,
        state=sections,
        questions=dict(questions) if questions is not None else {"is_urgent": NOUL_QUESTION},
        state_sha256=state_sha256 or state_digest(sections)[0],
        question_set_version="test-1",
        purpose="finding",
        finding_ids=("F-1",),
    )


def _client(transport: Transport | None = None, *, api_key: str | None = KEY, max_calls: int = 50) -> SystemOneClient:
    return SystemOneClient(api_key=api_key, model=DEFAULT_MODEL_ID, transport=transport, max_calls=max_calls)


def _refused(outcome: ClientOutcome, kind: ErrorKind) -> ClientError:
    """通信 0 回で kind の失敗になったことを確かめ、ClientError を返す。"""
    assert outcome.ok is False and outcome.response is None
    assert outcome.error is not None and outcome.error.kind is kind
    assert outcome.calls_made == 0
    return outcome.error


def _failed(outcome: ClientOutcome, kind: ErrorKind) -> ClientError:
    """1 回送って kind の失敗になったことを確かめ、ClientError を返す。"""
    assert outcome.ok is False and outcome.response is None
    assert outcome.error is not None and outcome.error.kind is kind
    assert outcome.calls_made == 1
    return outcome.error


def _error_body() -> bytes:
    """サーバがキーや state を反射したと仮定したエラー本文。"""
    return _json({"error": {"message": f"{ERROR_BODY_SENTINEL} rejected key {KEY} for {STATE_TEXT}"}})


def _assert_no_secrets(*texts: str) -> None:
    for text in texts:
        for secret in (KEY, STATE_TEXT, ERROR_BODY_SENTINEL, EXC_SENTINEL):
            assert secret not in text


# --- transport ------------------------------------------------------------------


def test_default_connection_checks_the_certificate_and_the_host_name(monkeypatch: pytest.MonkeyPatch) -> None:
    # 既定の factory で接続を作る。HTTPSConnection は構築しただけでは名前解決も接続もしない。
    # プロセス全体の debuglevel が 1 でも、送信ヘッダ（Authorization）を標準出力へ書かない
    monkeypatch.setattr(http.client.HTTPConnection, "debuglevel", 1)
    connection = HttpsTransport()._connect(ENDPOINT_HOST or "", 443, 1.5)  # pyright: ignore[reportPrivateUsage]
    assert isinstance(connection, http.client.HTTPSConnection)
    assert connection.debuglevel == 0
    context = vars(connection)["_context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname is True
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_loopback_redirect_is_not_followed(make_server: Callable[..., LoopbackServer]) -> None:
    server = make_server(302, {"Location": "http://127.0.0.1:9/steal"}, b"moved")
    outcome = _client(HttpsTransport(connection_factory=server.connection_factory)).evaluate(_request())
    _failed(outcome, ErrorKind.REDIRECT)
    assert [host for host, _ in server.requested] == [ENDPOINT_HOST]
    assert len(server.received) == 1


# --- client: 送信前の検査 ----------------------------------------------------------


def test_state_that_does_not_match_its_hash_is_not_sent() -> None:
    transport = FakeTransport()
    _refused(_client(transport).evaluate(_request(state_sha256="0" * 64)), ErrorKind.NOT_ALLOWED)
    assert transport.requests == []


def test_call_budget_counts_every_attempt() -> None:
    transport = FakeTransport(_response(503), _response(200, _ok_body()))
    client = _client(transport, max_calls=1)
    assert client.evaluate(_request()).ok is False  # 失敗した送信も budget を消費する
    _refused(client.evaluate(_request()), ErrorKind.CALL_BUDGET)
    assert len(transport.requests) == 1


# --- client: 送信内容 ----------------------------------------------------------------


def test_sends_only_the_approved_state_and_records_the_hash_of_the_sent_body(
    make_server: Callable[..., LoopbackServer],
) -> None:
    # 節の順序も許可の hash に入るため、辞書順でない 2 節にする
    request = _request(state={"finding": STATE_TEXT, "evidence": "--- blob:src/a.py#L1\n     1  a = 1"})
    server = make_server(200, {}, _ok_body())
    outcome = _client(HttpsTransport(connection_factory=server.connection_factory)).evaluate(request)
    assert outcome.ok
    [(_, _, _, body)] = server.received
    payload = json.loads(body)
    assert payload == request.to_api_payload()
    assert state_digest(payload["state"])[0] == request.state_sha256
    assert outcome.request_sha256 == hashlib.sha256(body).hexdigest()


# --- client: 200 応答 ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "broken", "valid"),
    [
        (NOUL_QUESTION, {"type": "noul", "noul": True}, {"type": "noul", "noul": 1.0}),
        (NOUL_QUESTION, {"type": "noul", "noul": 1.5}, {"type": "noul", "noul": 1.0}),
        (NOUL_QUESTION, {"type": "noul", "noul": -0.5}, {"type": "noul", "noul": 0.0}),
        (
            CHOICE_QUESTION,
            {"type": "choice", "choice": "fix_now", "confidence": 1.5},
            {"type": "choice", "choice": "fix_now", "confidence": 1.0},
        ),
    ],
    ids=["bool", "above-range", "below-range", "confidence-above-range"],
)
def test_broken_answer_is_not_a_confident_success(
    question: NoulQuestion | ChoiceQuestion, broken: dict[str, object], valid: dict[str, object]
) -> None:
    # true を 1.0 と読む（strict の外れ）、範囲の外の値を受け取る（le・ge の外れ）と、確信ありの回答（noul の yes・no、
    # 確信のある choice の提案）として助言に通る。同じ形の範囲の内の値は ok になる（対照）
    def evaluate(answer: dict[str, object]) -> ClientOutcome:
        body = _ok_body(answers={"answer": answer})
        return _client(FakeTransport(_response(200, body))).evaluate(_request(questions={"answer": question}))

    assert evaluate(valid).ok
    _failed(evaluate(broken), ErrorKind.MALFORMED_RESPONSE)


# --- 漏れ --------------------------------------------------------------------------------


def test_no_secret_reaches_repr_logs_or_output(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    transport = FakeTransport(
        _response(401, _error_body()),
        _response(500, _error_body()),
        TimeoutError(EXC_SENTINEL),
        ssl.SSLError(EXC_SENTINEL),
        ConnectionRefusedError(EXC_SENTINEL),
        _response(200, _error_body()),
        _response(200, _ok_body()),
    )
    client = _client(transport)
    outcomes = [client.evaluate(_request()) for _ in range(7)]
    outcomes.append(_client(api_key=None).evaluate(_request()))
    captured = capsys.readouterr()
    assert [outcome.ok for outcome in outcomes] == [False, False, False, False, False, False, True, False]
    _assert_no_secrets(
        repr(client), caplog.text, captured.out, captured.err, *(outcome.model_dump_json() for outcome in outcomes)
    )


def test_api_key_is_read_only_from_its_variable() -> None:
    others = {"OTHER_API_KEY": "x", "TYPESAFE_TOKEN": "y"}
    # 渡した environ を読んでいることの対照（引数を無視して os.environ を読むと、ほかの変数の確認が空振りする）
    assert api_key_from_env({**others, API_KEY_ENV: "mine"}) == "mine"
    assert api_key_from_env(others) is None
