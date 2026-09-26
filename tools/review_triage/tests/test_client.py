"""client（#385）のオフライン試験。外部ネットワークと実キーを使わない。"""

import http.client
import http.server
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import pytest

from tools.review_triage.client import RESPONSE_BYTE_LIMIT, HttpsTransport, TransportError
from tools.review_triage.models import API_ENDPOINT, ErrorKind, HttpRequest, HttpResponse

KEY = "ts-test-key-SENTINEL-7f3a"


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """名前解決を loopback だけに限り、外部への接続を試験の失敗にする。"""
    real_getaddrinfo = socket.getaddrinfo

    def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in ("127.0.0.1", "localhost"):
            raise AssertionError(f"external name resolution attempted: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)


# --- transport 用の偽の接続 ---------------------------------------------------


class FakeHttpResponse:
    """``http.client.HTTPResponse`` の代わり。``read`` の要求量を記録する。"""

    def __init__(self, status: int, headers: list[tuple[str, str]], body: bytes, *, delay_s: float = 0.0) -> None:
        self.status = status
        self._headers = headers
        self._body = body
        self._delay_s = delay_s
        self.reads: list[int | None] = []

    def getheaders(self) -> list[tuple[str, str]]:
        return self._headers

    def read(self, amt: int | None = None) -> bytes:
        self.reads.append(amt)
        if self._delay_s:
            time.sleep(self._delay_s)
        size = len(self._body) if amt is None else amt
        chunk, self._body = self._body[:size], self._body[size:]
        return chunk


class FakeConnection:
    """``http.client.HTTPSConnection`` の代わり。送った内容と ``close`` を記録する。"""

    def __init__(self, host: str, port: int, timeout: float, response: FakeHttpResponse | BaseException) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._response = response
        self.sent: list[tuple[str, str, bytes, dict[str, str]]] = []
        self.closed = False

    def request(self, method: str, url: str, body: bytes, headers: Mapping[str, str]) -> None:
        self.sent.append((method, url, body, dict(headers)))

    def getresponse(self) -> FakeHttpResponse:
        if isinstance(self._response, BaseException):
            raise self._response
        return self._response

    def close(self) -> None:
        self.closed = True


class ConnectionRecorder:
    """``connection_factory`` として渡し、作られた接続を記録する。"""

    def __init__(self, response: FakeHttpResponse | BaseException) -> None:
        self._response = response
        self.connections: list[FakeConnection] = []

    def __call__(self, host: str, port: int, timeout: float) -> FakeConnection:
        connection = FakeConnection(host, port, timeout, self._response)
        self.connections.append(connection)
        return connection


class _QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request: Any, client_address: Any) -> None:
        return None  # 切断済みの接続への書き込み失敗を出力しない


class LoopbackServer:
    """127.0.0.1 で待ち受ける平文 HTTP サーバ。受けた request を記録し、決めた応答を返す。"""

    def __init__(self, status: int, headers: Mapping[str, str], body: bytes, delay_s: float = 0.0) -> None:
        self.received: list[tuple[str, str, str | None, bytes]] = []
        self.requested: list[tuple[str, int]] = []
        received = self.received

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                received.append((self.command, self.path, self.headers.get("Authorization"), self.rfile.read(length)))
                time.sleep(delay_s)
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

    def make(status: int, headers: Mapping[str, str], body: bytes, delay_s: float = 0.0) -> LoopbackServer:
        server = LoopbackServer(status, headers, body, delay_s)
        servers.append(server)
        return server

    yield make
    for server in servers:
        server.close()


def _http_request(url: str = API_ENDPOINT, *, timeout_s: float = 5.0) -> HttpRequest:
    return HttpRequest(
        url=url,
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
        body=b'{"x":1}',
        timeout_s=timeout_s,
    )


# --- transport ------------------------------------------------------------------


def test_https_transport_sends_once_and_returns_the_raw_response() -> None:
    recorder = ConnectionRecorder(
        FakeHttpResponse(
            200, [("Content-Type", "application/json"), ("X-Multi", "a"), ("x-multi", "b")], b'{"ok":true}'
        )
    )
    response = HttpsTransport(connection_factory=recorder).send(_http_request())
    [connection] = recorder.connections
    assert (connection.host, connection.port, connection.timeout) == ("api.typesafe.ai", 443, 5.0)
    assert connection.sent == [
        ("POST", "/v1/systemone", b'{"x":1}', {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    ]
    assert connection.closed
    assert response == HttpResponse(
        status=200,
        headers={"content-type": "application/json", "x-multi": "a, b"},
        body=b'{"ok":true}',
        final_url=API_ENDPOINT,
    )


def test_https_transport_returns_a_redirect_without_following_it() -> None:
    recorder = ConnectionRecorder(FakeHttpResponse(302, [("Location", "https://evil.example/steal")], b"moved"))
    response = HttpsTransport(connection_factory=recorder).send(_http_request())
    assert (response.status, response.final_url) == (302, API_ENDPOINT)
    assert [(c.host, c.port, len(c.sent)) for c in recorder.connections] == [("api.typesafe.ai", 443, 1)]


def test_https_transport_stops_reading_one_byte_past_the_limit() -> None:
    fake = FakeHttpResponse(200, [], b"x" * 100)
    response = HttpsTransport(max_response_bytes=10, connection_factory=ConnectionRecorder(fake)).send(_http_request())
    assert response.body == b"x" * 11
    assert sum(amt or 0 for amt in fake.reads) == 11


def test_https_transport_reports_an_out_of_range_status() -> None:
    recorder = ConnectionRecorder(FakeHttpResponse(999, [], b""))
    with pytest.raises(TransportError) as caught:
        HttpsTransport(connection_factory=recorder).send(_http_request())
    assert caught.value.kind is ErrorKind.UNEXPECTED_STATUS
    assert caught.value.safe_message == "HTTP status 999 is out of range"
    assert recorder.connections[0].closed


def test_https_transport_closes_the_connection_when_the_peer_fails() -> None:
    recorder = ConnectionRecorder(ConnectionResetError("reset"))
    with pytest.raises(ConnectionResetError):
        HttpsTransport(connection_factory=recorder).send(_http_request())
    assert recorder.connections[0].closed


def test_https_transport_times_out_while_reading_a_slow_body() -> None:
    recorder = ConnectionRecorder(FakeHttpResponse(200, [], b"x" * 400_000, delay_s=0.05))
    with pytest.raises(TimeoutError):
        HttpsTransport(connection_factory=recorder).send(_http_request(timeout_s=0.08))
    assert recorder.connections[0].closed


@pytest.mark.parametrize(
    "url",
    [
        "http://api.typesafe.ai/v1/systemone",
        "https://user:pw@api.typesafe.ai/v1/systemone",
        "https://api.typesafe.ai/v1/systemone?debug=1",
        "https://api.typesafe.ai/v1/systemone#frag",
        "https:///v1/systemone",
    ],
)
def test_https_transport_rejects_anything_but_a_plain_https_url(url: str) -> None:
    recorder = ConnectionRecorder(FakeHttpResponse(200, [], b""))
    with pytest.raises(ValueError):
        HttpsTransport(connection_factory=recorder).send(_http_request(url))
    assert recorder.connections == []


@pytest.mark.parametrize("limit", [0, -1, True])
def test_https_transport_rejects_a_non_positive_limit(limit: int) -> None:
    with pytest.raises(ValueError):
        HttpsTransport(max_response_bytes=limit)


def test_https_transport_default_limit_is_the_module_limit() -> None:
    fake = FakeHttpResponse(200, [], b"x" * (RESPONSE_BYTE_LIMIT + 50))
    response = HttpsTransport(connection_factory=ConnectionRecorder(fake)).send(_http_request())
    assert len(response.body) == RESPONSE_BYTE_LIMIT + 1


def test_transport_error_truncates_its_message() -> None:
    error = TransportError(ErrorKind.CONNECTION, "x" * 500)
    assert error.safe_message == "x" * 200
    assert str(error) == "x" * 200


def test_https_transport_over_loopback_does_not_follow_a_redirect(
    make_server: Callable[..., LoopbackServer],
) -> None:
    server = make_server(302, {"Location": "http://127.0.0.1:9/steal"}, b"moved")
    response = HttpsTransport(connection_factory=server.connection_factory).send(_http_request())
    assert response.status == 302
    assert response.headers["location"] == "http://127.0.0.1:9/steal"
    assert server.requested == [("api.typesafe.ai", 443)]
    assert server.received == [("POST", "/v1/systemone", f"Bearer {KEY}", b'{"x":1}')]


def test_https_transport_over_loopback_times_out(make_server: Callable[..., LoopbackServer]) -> None:
    server = make_server(200, {}, b"{}", delay_s=0.5)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        HttpsTransport(connection_factory=server.connection_factory).send(_http_request(timeout_s=0.1))
    assert time.monotonic() - started < 0.5
