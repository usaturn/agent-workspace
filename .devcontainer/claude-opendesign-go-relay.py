#!/usr/bin/python3
"""Claude Code のツールターンの思考を OpenDesign Go に中継する（#1052）。

OpenDesign Go の Anthropic 互換の窓口は過去の思考ブロックを入力に入れない。
この中継はツールのターンの思考だけを text に変える。Pi の経路の OpenAI 互換の窓口と
同じ範囲で思考を届けるためである（PR #1051）。実キーは中継だけが持ち、子の Claude Code
には使い捨てのトークンを渡す。

OpenDesign Go が問題を直したら、この中継は外せる。外すときは、ランチャーの中継の利用、
install_beforehand.bash の配置、README とテストもまとめて外す。
"""

import argparse
import http.client
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast
from urllib.parse import urlsplit

HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)


def rewrite_request(body: dict[str, Any]) -> bool:
    """ツールを使う assistant の思考だけを同じ位置の text に変える。"""
    messages = body.get("messages")
    if not isinstance(messages, list):
        return False
    changed = False
    for item in cast(list[Any], messages):
        if not isinstance(item, dict):
            continue
        message = cast(dict[str, Any], item)
        if message.get("role") != "assistant":
            continue
        content: Any = message.get("content")
        if not isinstance(content, list):
            continue
        blocks = cast(list[Any], content)
        if not any(
            isinstance(block, dict) and cast(dict[str, Any], block).get("type") == "tool_use" for block in blocks
        ):
            continue
        rewritten: list[Any] = []
        for block in blocks:
            if isinstance(block, dict):
                entry = cast(dict[str, Any], block)
                thinking: Any = entry.get("thinking")
                if entry.get("type") == "thinking" and isinstance(thinking, str):
                    changed = True
                    if thinking:
                        rewritten.append({"type": "text", "text": thinking})
                    continue
            rewritten.append(block)
        message["content"] = rewritten
    return changed


def excluded_headers(headers: Any) -> set[str]:
    """Connection が指定するヘッダーも hop-by-hop として除く。"""
    excluded = set(HOP_BY_HOP)
    for value in headers.get_all("Connection", []):
        excluded.update(part.strip().lower() for part in value.split(","))
    return excluded


class RelayServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, upstream: str, key: str, token: str) -> None:
        super().__init__(("127.0.0.1", 0), RelayHandler)
        self.upstream = urlsplit(upstream)
        self.key = key
        self.token = token

    def handle_error(self, request: Any, client_address: Any) -> None:
        # リクエスト由来の情報や秘密を標準エラーに出さない。
        pass


class RelayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def relay(self) -> RelayServer:
        return cast(RelayServer, self.server)

    def log_message(self, format: str, *args: object) -> None:
        pass

    def error_response(self, status: int, message: str) -> None:
        body = json.dumps({"type": "error", "error": {"type": "api_error", "message": message}}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if self.command != "HEAD":
            self.wfile.write(body)

    def handle_request(self) -> None:
        authorization = self.headers.get("Authorization", "")
        api_key = self.headers.get("x-api-key", "")
        if not (
            secrets.compare_digest(authorization.encode(), ("Bearer " + self.relay.token).encode())
            or secrets.compare_digest(api_key.encode(), self.relay.token.encode())
        ):
            self.error_response(401, "Unauthorized")
            return
        # http.server は chunked の要求本文を復号しないため、黙って切り詰めない。
        if self.headers.get("Transfer-Encoding"):
            self.error_response(501, "Unsupported request transfer encoding")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0:
                raise ValueError
            body = self.rfile.read(length)
        except ValueError:
            self.error_response(400, "Invalid content length")
            return
        if urlsplit(self.path).path.startswith("/v1/messages") and "Content-Encoding" not in self.headers:
            try:
                payload: Any = json.loads(body)
                if isinstance(payload, dict) and rewrite_request(cast(dict[str, Any], payload)):
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            except ValueError, UnicodeError:
                pass
        excluded = excluded_headers(self.headers) | {"host", "content-length", "authorization", "x-api-key"}
        upstream = self.relay.upstream
        connection_class = http.client.HTTPSConnection if upstream.scheme == "https" else http.client.HTTPConnection
        assert upstream.hostname is not None
        conn = connection_class(upstream.hostname, upstream.port, timeout=None)
        started = False
        try:
            conn.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
            conn.putheader("Host", upstream.netloc)
            for key, value in self.headers.items():
                if key.lower() not in excluded:
                    conn.putheader(key, value)
            conn.putheader("Authorization", "Bearer " + self.relay.key)
            conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            response = conn.getresponse()
            self.send_response_only(response.status, response.reason)
            excluded_response = excluded_headers(response.headers)
            if response.chunked:
                excluded_response.add("content-length")
            for key, value in response.getheaders():
                if key.lower() not in excluded_response:
                    self.send_header(key, value)
            # chunked は http.client が復号するため長さが分からない。
            if response.chunked or response.length is None or "content-length" in excluded_response:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            started = True
            while chunk := response.read1(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
        except OSError, http.client.HTTPException:
            if not started:
                try:
                    self.error_response(502, "Upstream connection failed")
                except OSError:
                    pass
            self.close_connection = True
        finally:
            conn.close()

    do_GET = handle_request
    do_POST = handle_request
    do_HEAD = handle_request
    do_PUT = handle_request
    do_PATCH = handle_request
    do_DELETE = handle_request
    do_OPTIONS = handle_request


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream", required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = cast(list[str], args.command)
    if command and command[0] == "--":
        command = command[1:]
    upstream_arg = cast(str, args.upstream)
    upstream = urlsplit(upstream_arg)
    if (
        upstream.scheme not in {"http", "https"}
        or not upstream.hostname
        or upstream.username is not None
        or upstream.password is not None
        or upstream.path not in ("", "/")
        or upstream.query
        or upstream.fragment
    ):
        parser.error("upstream must be an HTTP origin")
    if not command:
        parser.error("command is required")
    key = os.environ.pop("CLAUDE_ODG_RELAY_KEY", "")
    if not key:
        print("relay key is required", file=sys.stderr)
        return 1
    token = secrets.token_urlsafe(32)
    server = RelayServer(upstream_arg, key, token)
    env = os.environ.copy()
    env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
    env["ANTHROPIC_AUTH_TOKEN"] = token
    # 子は端末から SIGINT を受け取る。スレッド開始前なので preexec_fn を使える。
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        child = subprocess.Popen(command, env=env, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
    except OSError:
        server.server_close()
        print("failed to start child", file=sys.stderr)
        return 1

    def forward(signum: int, frame: Any) -> None:
        try:
            child.send_signal(signum)
        except ProcessLookupError:
            pass

    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGHUP, forward)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    code = child.wait()
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
