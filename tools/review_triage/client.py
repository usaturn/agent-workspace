"""TypeSafe System One（Jev）の REST クライアント（#385）。

標準ライブラリの ``http.client`` で request を 1 回だけ送り、
どの失敗でも例外を投げずに ``ClientOutcome`` を返す。
redirect を追わず、自動 retry をしない。
キーは ``TYPESAFE_API_KEY`` だけから読み、outcome・message・repr に出さない。
仕様の定義元: ``interfaces.rst`` の「client の振る舞い」「エラー種別と意味」。
"""

import http.client
import ssl
import time
import urllib.parse
from collections.abc import Callable, Mapping
from typing import Protocol

from tools.review_triage.models import ErrorKind, HttpRequest, HttpResponse

RESPONSE_BYTE_LIMIT = 1_000_000  # 応答本文の上限。v1 の応答は数 KB
_MESSAGE_LIMIT = 200  # ClientError.message の上限と同じ
_READ_CHUNK = 65_536


class TransportError(Exception):
    """transport が失敗種別を明示するときに送出する。``safe_message`` にキー・state・応答本文を入れない。"""

    def __init__(self, kind: ErrorKind, safe_message: str) -> None:
        self.kind = kind
        self.safe_message = safe_message[:_MESSAGE_LIMIT]
        super().__init__(self.safe_message)


class ResponseLike(Protocol):
    """``http.client.HTTPResponse`` のうち transport が使う部分。"""

    status: int

    def getheaders(self) -> list[tuple[str, str]]: ...

    def read(self, amt: int | None = None, /) -> bytes: ...


class ConnectionLike(Protocol):
    """``http.client.HTTPConnection`` のうち transport が使う部分。"""

    def request(self, method: str, url: str, body: bytes, headers: Mapping[str, str]) -> None: ...

    def getresponse(self) -> ResponseLike: ...

    def close(self) -> None: ...


ConnectionFactory = Callable[[str, int, float], ConnectionLike]


def _https_connection(host: str, port: int, timeout: float) -> ConnectionLike:
    """証明書とホスト名を検証する HTTPS 接続。proxy の環境変数は読まない。"""
    return http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())


def _merge_headers(pairs: list[tuple[str, str]]) -> dict[str, str]:
    """ヘッダ名を小文字にし、同名のヘッダは ``", "`` で連結する。"""
    merged: dict[str, str] = {}
    for name, value in pairs:
        key = name.lower()
        merged[key] = f"{merged[key]}, {value}" if key in merged else value
    return merged


def _read_body(response: ResponseLike, limit: int, deadline: float) -> bytes:
    """締切までに最大 ``limit`` バイトを読む。締切を過ぎたら ``TimeoutError``。"""
    chunks: list[bytes] = []
    size = 0
    while size < limit:
        if time.monotonic() > deadline:
            raise TimeoutError("response body was not read before the deadline")
        chunk = response.read(min(_READ_CHUNK, limit - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


class HttpsTransport:
    """``http.client`` による既定の transport。

    1 回だけ送り、redirect を追わず 3xx をそのまま返す。
    本文は ``max_response_bytes + 1`` バイトで打ち切り、上限を超えたかの判定は client に任せる。
    """

    def __init__(
        self,
        *,
        max_response_bytes: int = RESPONSE_BYTE_LIMIT,
        connection_factory: ConnectionFactory | None = None,
    ) -> None:
        if isinstance(max_response_bytes, bool) or max_response_bytes < 1:
            raise ValueError("max_response_bytes must be a positive int")
        self._max_response_bytes = max_response_bytes
        self._connect: ConnectionFactory = connection_factory or _https_connection

    def send(self, request: HttpRequest) -> HttpResponse:
        parts = urllib.parse.urlsplit(request.url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.query
            or parts.fragment
        ):
            raise ValueError("HttpsTransport sends only to a plain https URL")
        deadline = time.monotonic() + request.timeout_s
        connection = self._connect(parts.hostname, parts.port or 443, request.timeout_s)
        try:
            connection.request(request.method, parts.path or "/", request.body, request.headers)
            response = connection.getresponse()
            status = response.status
            if not 100 <= status <= 599:
                raise TransportError(ErrorKind.UNEXPECTED_STATUS, f"HTTP status {status} is out of range")
            headers = _merge_headers(response.getheaders())
            body = _read_body(response, self._max_response_bytes + 1, deadline)
        finally:
            connection.close()
        return HttpResponse(status=status, headers=headers, body=body, final_url=request.url)
